"""Failure injection at committed turn boundaries, using HTTP and SQLite."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from local_policy.policy import ModelTurn
from test_local_loop import native, send, internal  # noqa: F401


def seed(client, api, participant, *, tool=False, traced=False, receipt=False, component=False, lead=False):
    prefix, headers = participant
    sid = prefix.split('/')[-1]
    async def write():
        from backend.app.api_trace import ApiTrace
        async with api.locks.setdefault(sid, __import__('asyncio').Lock()), api.Session() as db:
            row = await api.auth(db, sid, headers['Authorization'])
            api.current_study.set(row.study or api.STUDY)
            events = await api.get_events(db, sid)
            start = len(events)
            trigger = api.append(events, sid, 'participant.utterance.final',
                                 {'text': 'synthetic interrupted turn', 'prompt_origin': 'user_spontaneous'}, 'participant', 'text')
            if tool:
                name = 'show_component' if component else 'fetch_evidence_detail'
                api.append(events, sid, 'decision.requested', {'decision_id': 'synthetic-decision',
                    'trigger_event_ids': [trigger['event_id']], 'local_decision_ref': 'synthetic-decision',
                    'requested_tool_calls': [{'tool_call_id': 'synthetic-call', 'name': name}],
                    'control': {}, 'context_degraded': False, 'model_version': 'synthetic',
                    'policy_version': 'local-policy-0.1'}, 'assistant')
                if lead:
                    api.append(events, sid, 'assistant.question.approved', {'stage': 'unprompted_recall',
                        'decision_id': 'synthetic-decision', 'action': api.neutral('unprompted_recall')}, 'assistant', 'text')
                if receipt:
                    if component:
                        api.append(events, sid, 'component.dispatched', {'component_instance_id': 'synthetic-component',
                            'decision_id': 'synthetic-decision', 'component_id': 'C06', 'component_version': '0.1',
                            'trigger_type': 'T2', 'source_event_ids': [trigger['event_id']], 'candidate_text': 'synthetic interrupted turn',
                            'input_contract': {'id': 'semantic_review.v0.1', 'required_fields': ['source_event_ids', 'text', 'review_status'], 'requires_confirmation': True},
                            'skippable': True}, 'assistant', 'card')
                    api.append(events, sid, 'tool.receipt', {'decision_id': 'synthetic-decision',
                        'tool_call_id': 'synthetic-call', 'name': name,
                        'status': 'dispatched' if component else 'succeeded',
                        'result': {'component_instance_id': 'synthetic-component'} if component else {'text': 'actual stored evidence'}}, 'system')
            for event in events[start:]:
                db.add(api.Event(id=event['event_id'], session_id=sid, sequence_no=event['sequence_no'], body=event))
            if traced:
                message = {'role': 'assistant', 'content': 'Please wait.' if lead else None, 'tool_calls': [{'id': 'synthetic-call',
                    'type': 'function', 'function': {'name': name,
                    'arguments': json.dumps({'event_id': trigger['event_id']})}}]}
                db.add(ApiTrace(id=str(uuid4()), session_id=sid, kind='local_policy', trigger_event_id=trigger['event_id'],
                    through_event_seq=trigger['sequence_no'], started_at='2026-01-01', completed_at='2026-01-01',
                    status='succeeded', duration_ms=1, request={'messages': [{}, {}]},
                    response={'choices': [{'message': message}]}, provider='mock', model='synthetic', endpoint='mock'))
            await db.commit()
    client.portal.call(write)


def test_recover_unanswered_input_once(client, api_module, consented, native, researcher):
    seed(client, api_module, consented)
    prefix, headers = consented
    for _ in range(2):
        result = client.post(prefix + '/recover', headers=headers)
        assert result.status_code == 200 and result.json()['next_action']['question'] == '您想先聊哪一部分？'
    events = internal(client, consented, researcher)
    assert len([e for e in events if e['event_type'] == 'participant.utterance.final']) == 1
    assert len(native.messages) == 1


def test_recover_interrupted_tool_with_actual_receipt(client, api_module, consented, native, researcher):
    seed(client, api_module, consented, tool=True, traced=True, lead=True)
    def response(messages, tools):
        assert messages[-1]['role'] == 'tool'
        assert json.loads(messages[-1]['content']) == {'status': 'failed', 'result': {'error': 'interrupted_before_receipt'}}
        assert all(t['function']['name'] not in ('show_component', 'submit_component') for t in tools)
        return ModelTurn({'role': 'assistant', 'content': '请继续说。'})
    native.response = response
    prefix, headers = consented
    result = client.post(prefix + '/recover', headers=headers)
    assert result.status_code == 200 and result.json()['next_action']['question'] == '请继续说。'
    events = internal(client, consented, researcher)
    receipts = [e for e in events if e['event_type'] == 'tool.receipt']
    assert len(receipts) == 1 and receipts[0]['payload']['result']['error'] == 'interrupted_before_receipt'
    assert client.post(prefix + '/recover', headers=headers).status_code == 200
    assert len(native.messages) == 1


def test_recovery_does_not_duplicate_inflight_model(client, consented, native):
    started, release = threading.Event(), threading.Event()
    def response(messages, tools):
        started.set()
        assert release.wait(8)
        return ModelTurn({'role': 'assistant', 'content': '完成。'})
    native.response = response
    prefix, headers = consented
    with ThreadPoolExecutor() as pool:
        future = pool.submit(send, client, consented)
        try:
            assert started.wait(5)
            result = client.post(prefix + '/recover', headers=headers)
            assert result.status_code == 200 and result.json()['recovery_processing'] is True
        finally:
            release.set()
        assert future.result(timeout=8).status_code == 200
    assert len(native.messages) == 1


def test_recover_uses_stored_success_without_reexecuting(client, api_module, consented, native, researcher):
    seed(client, api_module, consented, tool=True, traced=True, receipt=True)
    def response(messages, tools):
        assert json.loads(messages[-1]['content']) == {'status': 'succeeded', 'result': {'text': 'actual stored evidence'}}
        return ModelTurn({'role': 'assistant', 'content': 'Receipt received.'})
    native.response = response
    prefix, headers = consented
    result = client.post(prefix + '/recover', headers=headers)
    assert result.status_code == 200 and result.json()['next_action']['question'] == 'Receipt received.'
    assert len([e for e in internal(client, consented, researcher) if e['event_type'] == 'tool.receipt']) == 1


def test_missing_trace_falls_back_and_ended_session_does_not_resume(client, api_module, consented, native, researcher):
    seed(client, api_module, consented, tool=True)
    prefix, headers = consented
    result = client.post(prefix + '/recover', headers=headers)
    assert result.status_code == 200 and result.json()['next_action']
    assert not native.messages
    events = internal(client, consented, researcher)
    assert any(e['event_type'] == 'system.error' and e['payload'].get('code') == 'interrupted_tool_continuation' for e in events)
    assert client.post(prefix + '/control', headers=headers, json={'idempotency_key': str(uuid4()), 'action': 'end'}).status_code == 200
    assert client.post(prefix + '/recover', headers=headers).json()['status'] == 'ended'
    assert not native.messages


def test_recovery_keeps_dispatched_component_without_replay(client, api_module, consented, native, researcher):
    seed(client, api_module, consented, tool=True, traced=True, receipt=True, component=True)
    def response(messages, tools):
        assert json.loads(messages[-1]['content'])['status'] == 'dispatched'
        return ModelTurn({'role': 'assistant', 'content': 'Please review or skip.'})
    native.response = response
    prefix, headers = consented
    for _ in range(2):
        result = client.post(prefix + '/recover', headers=headers)
        assert result.status_code == 200
        assert result.json()['active_component_id'] == 'synthetic-component'
    events = internal(client, consented, researcher)
    assert len([e for e in events if e['event_type'] == 'component.dispatched']) == 1
    assert len([e for e in events if e['event_type'] == 'tool.receipt']) == 1
    assert len(native.messages) == 1


def test_recovery_requires_auth_and_respects_withdrawal(client, api_module, consented, native):
    seed(client, api_module, consented)
    prefix, headers = consented
    assert client.post(prefix + '/recover', headers={'Authorization': 'Bearer invalid'}).status_code == 404
    assert client.post(prefix + '/consent', headers=headers,
        json={'idempotency_key': str(uuid4()), 'accepted': False}).status_code == 200
    assert client.post(prefix + '/recover', headers=headers).json()['consent']['accepted'] is False
    assert not native.messages


def test_resume_greeting_uses_latest_correction_once(client, consented, native, researcher):
    prefix, headers = consented
    first = send(client, consented, 'original synthetic statement').json()
    original = next(e['event_id'] for e in first['events'] if e['event_type'] == 'participant.utterance.final')
    corrected = send(client, consented, 'corrected synthetic statement', correction_of=original).json()
    source = next(e['event_id'] for e in corrected['events'] if e['event_type'] == 'participant.utterance.corrected')
    for _ in range(2):
        result = client.post(prefix + '/recover', headers=headers, json={'resume_greeting': True})
        assert result.status_code == 200
        assert 'corrected synthetic statement' in result.json()['next_action']['question']
    events = internal(client, consented, researcher)
    greetings = [e for e in events if e['event_type'] == 'assistant.question.approved'
                 and e['payload']['action']['reason'] == 'resume_after_interruption']
    assert len(greetings) == 1 and greetings[0]['payload']['source_event_ids'] == [source]
    assert len(native.messages) == 2


def test_greeting_not_added_without_input_or_while_paused_or_pending(client, api_module, consented, native, researcher):
    prefix, headers = consented
    assert client.post(prefix + '/recover', headers=headers, json={'resume_greeting': True}).status_code == 200
    assert not any(e['payload'].get('resume_input_event_id') for e in internal(client, consented, researcher))
    seed(client, api_module, consented)
    result = client.post(prefix + '/recover', headers=headers, json={'resume_greeting': True})
    assert result.status_code == 200 and result.json()['next_action']['question'] == '您想先聊哪一部分？'
    assert not any(e['payload'].get('resume_input_event_id') for e in internal(client, consented, researcher))
    assert client.post(prefix + '/control', headers=headers,
        json={'idempotency_key': str(uuid4()), 'action': 'pause'}).status_code == 200
    assert client.post(prefix + '/recover', headers=headers, json={'resume_greeting': True}).json()['status'] == 'paused'
    assert not any(e['payload'].get('resume_input_event_id') for e in internal(client, consented, researcher))
