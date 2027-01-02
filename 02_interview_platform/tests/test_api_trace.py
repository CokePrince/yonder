"""Trace actual transport input/output and failure, without network or secrets."""
import asyncio
import json
from types import SimpleNamespace
import pytest

from sqlalchemy import select


def test_native_trace_wire_body_failure_and_delete(api_module, client, consented):
    from backend.app.api_trace import ApiTrace, RecordedTransport, Recorder, scope
    sid = consented[0].split('/')[-1]
    class Transport:
        config = SimpleNamespace(base_url='https://example.invalid/v1', api_key='must-not-be-stored')
        temperature, max_tokens = .3, 640
        def __call__(self, body):
            if body.get('fail'):
                raise ValueError('must-not-be-stored')
            return {'id':'synthetic-provider-response', 'choices':[{'message':{'content':'hello'}}],
                    'usage':{'prompt_tokens':12, 'completion_tokens':1}}
    async def invoke():
        transport = RecordedTransport(Transport(), Recorder(api_module), 'local_policy')
        token = scope.set({'session_id':sid, 'trigger_event_id':'synthetic-event', 'through_event_seq':3})
        try:
            await asyncio.to_thread(transport, {'model':'synthetic', 'messages':[{'role':'user','content':'raw request'}]})
            try:
                await asyncio.to_thread(transport, {'model':'synthetic', 'fail':True})
            except ValueError:
                pass
        finally:
            scope.reset(token)
        async with api_module.Session() as db:
            rows = (await db.scalars(select(ApiTrace).where(ApiTrace.session_id == sid,
                ApiTrace.kind == 'local_policy').order_by(ApiTrace.started_at))).all()
            return [{c.name:getattr(row,c.name) for c in ApiTrace.__table__.columns} for row in rows]
    rows = client.portal.call(invoke)
    assert len(rows) == 2
    assert rows[0]['request']['messages'][0]['content'] == 'raw request'
    assert rows[0]['request']['max_tokens'] == 640
    assert rows[0]['request']['thinking'] == {'type':'disabled'}
    assert rows[0]['response']['usage']['prompt_tokens'] == 12
    assert rows[0]['trigger_event_id'] == 'synthetic-event'
    assert rows[0]['started_at'] <= rows[0]['completed_at']
    assert rows[1]['status'] == 'failed' and rows[1]['error'] == {'type':'ValueError'}
    assert 'must-not-be-stored' not in json.dumps(rows)
    assert client.delete(consented[0], headers=consented[1]).status_code == 200
    async def remaining():
        async with api_module.Session() as db:
            return await db.scalar(select(ApiTrace.id).where(ApiTrace.session_id == sid))
    assert client.portal.call(remaining) is None


def test_platform_mutation_raw_request_recorded(client, consented, researcher):
    from uuid import uuid4
    prefix, headers = consented
    raw = {'idempotency_key':str(uuid4()), 'text':'synthetic recording check'}
    assert client.post(prefix + '/messages', headers=headers, json=raw).status_code == 200
    record = client.get(prefix.replace('/api/sessions/', '/api/research/sessions/') + '/record', headers=researcher).json()
    call = next(row for row in record['api_traces'] if row['endpoint'].endswith('/messages'))
    assert call['request'] == {'method':'POST','body':raw}
    assert call['response'] == {'status_code':200}
    assert call['duration_ms'] >= 0


@pytest.mark.parametrize('message,expected', [
    ('Model HTTP 502', {'code':'http_error', 'status_code':502}),
    ('Model transport unavailable or timed out', {'code':'transport_unavailable_or_timeout'}),
    ('Invalid model response JSON', {'code':'invalid_response_json'}),
])
def test_trace_keeps_known_failure_category(api_module, client, consented, message, expected):
    from backend.app.api_trace import ApiTrace, RecordedTransport, Recorder, scope
    sid = consented[0].split('/')[-1]
    async def invoke():
        def fail(body):
            raise ValueError(message)
        token = scope.set({'session_id':sid})
        try:
            with pytest.raises(ValueError):
                await asyncio.to_thread(RecordedTransport(fail, Recorder(api_module), 'local_policy'), {'model':'mock'})
        finally:
            scope.reset(token)
        async with api_module.Session() as db:
            row = await db.scalar(select(ApiTrace).where(ApiTrace.session_id == sid, ApiTrace.kind == 'local_policy'))
            return row.error
    assert client.portal.call(invoke) == {'type':'ValueError', **expected}


def test_restart_marks_orphan_call_without_inventing_response(api_module, client, consented):
    from backend.app.api_trace import ApiTrace, Recorder, initialize, now
    from uuid import uuid4
    sid = consented[0].split('/')[-1]
    trace_id = str(uuid4())
    async def restart():
        await Recorder(api_module).save(dict(id=trace_id, session_id=sid, kind='local_policy',
            trigger_event_id='saved-input', through_event_seq=3, task_id=None,
            started_at=now(), completed_at=None, status='started', duration_ms=None,
            request={'messages':[{'role':'user','content':'saved original'}]}, response=None,
            error=None, provider='synthetic', model='synthetic', endpoint='https://example.invalid'))
        await initialize(api_module)
        async with api_module.Session() as db:
            row = await db.get(ApiTrace, trace_id)
            return row.status, row.request, row.response, row.error, row.completed_at, row.duration_ms
    status, request, response, error, completed, duration = client.portal.call(restart)
    assert status == 'interrupted' and request['messages'][0]['content'] == 'saved original'
    assert response is None and duration is None and completed
    assert error['code'] == 'process_restarted'
    assert error['completion_time_source'] == 'recovery_observed'
