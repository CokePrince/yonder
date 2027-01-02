"""Real host HTTP/SQLite and 05 task store; bounded synthetic model responses."""
import asyncio
import json
import threading
from uuid import uuid4

import pytest
from sqlalchemy import select

from test_local_loop import native, send
from interview_intelligence.global_planner import GlobalPlanner
from interview_intelligence.scheduler import TaskScheduler
from interview_intelligence.scheduler.store import PlannerTask, PublishedStrategy, now


def candidate_response(body):
    snapshot = json.loads(body['messages'][1]['content'])['snapshot']
    source = next(e for e in reversed(snapshot['timeline']) if e['event_type'] in (
        'participant.utterance.final', 'participant.utterance.corrected'))
    candidate = {'schema_version': '0.1', 'session_id': snapshot['session_id'],
        'based_on_event_seq': snapshot['based_on_event_seq'],
        'depends_on_event_ids': [source['event_id']], 'goals': ['理解用户自主描述'],
        'covered_topics': [], 'open_gaps': [], 'proposed_next_directions': ['允许自由补充'],
        'anti_leading_constraints': ['不将市场先验当用户事实'],
        'planner_version': snapshot['planner_version']}
    return {'model': 'synthetic-planner', 'choices': [{'finish_reason': 'stop',
        'message': {'content': json.dumps(candidate)}}]}


@pytest.fixture
def planning(api_module, client, native, monkeypatch):
    from backend.app.local_loop import make_reader
    reader = make_reader(api_module)
    planner = GlobalPlanner('synthetic-planner', candidate_response, external_model=False)
    scheduler = TaskScheduler(reader, planner,
        authorization_for_session=lambda sid: 'Bearer ' + api_module.token_for(sid))
    client.portal.call(scheduler.initialize, api_module.engine)
    monkeypatch.setattr(api_module.app.state, 'context_reader', reader, raising=False)
    monkeypatch.setattr(api_module.app.state, 'planner_scheduler', scheduler, raising=False)
    yield scheduler, planner
    client.portal.call(scheduler.close)


def tasks(api_module, client, sid):
    async def read():
        async with api_module.Session() as db:
            rows = (await db.scalars(select(PlannerTask).where(PlannerTask.session_id == sid))).all()
            strategy = await db.get(PublishedStrategy, sid)
            return [(r.id, r.status, r.attempts, r.error_code) for r in rows], strategy.body if strategy else None
    return client.portal.call(read)


def four_turns(client, participant):
    for index in range(4):
        response = send(client, participant, f'合成使用情境 {index}')
        assert response.status_code == 200, response.text


def test_end_preserves_published_strategy_for_recording(api_module, client, consented, native, planning, researcher):
    scheduler, _ = planning
    prefix, headers = consented
    sid = prefix.split('/')[-1]
    four_turns(client, consented)
    client.portal.call(scheduler.wait_idle, sid)
    published = tasks(api_module, client, sid)[1]
    assert published is not None
    response = client.post(prefix + '/control', headers=headers,
        json={'idempotency_key': str(uuid4()), 'action': 'end'})
    assert response.status_code == 200, response.text
    assert tasks(api_module, client, sid)[1] == published
    record = client.get('/api/research/sessions/' + sid + '/record', headers=researcher).json()
    assert record['session']['status'] == 'ended'
    assert record['intelligence_strategies'][0]['body'] == published


def test_close_waits_for_worker_completion_callback(client, consented, planning, monkeypatch):
    scheduler, _ = planning
    sid = consented[0].split('/')[-1]

    async def exercise():
        started, release = asyncio.Event(), asyncio.Event()

        async def pending_database_read(_sid):
            started.set()
            await release.wait()

        monkeypatch.setattr(scheduler, '_kick_if_pending', pending_database_read)
        scheduler._start(sid)
        await asyncio.wait_for(started.wait(), 2)
        closing = asyncio.create_task(scheduler.close())
        try:
            await asyncio.sleep(0.01)
            assert not closing.done(), 'Shutdown left a completion callback running'
        finally:
            release.set()
            await closing

    client.portal.call(exercise)


def test_background_nonblocking_publish_next_context_and_dedup(api_module, client, consented, native, planning):
    scheduler, planner = planning
    sid = consented[0].split('/')[-1]
    started, release = threading.Event(), threading.Event()
    def transport(body):
        started.set()
        assert release.wait(6)
        return candidate_response(body)
    planner.transport = transport
    try:
        four_turns(client, consented)
        assert started.wait(2)
        assert send(client, consented, '无关的新话题仍可实时回答').status_code == 200
        assert not release.is_set()
    finally:
        release.set()
    client.portal.call(scheduler.wait_idle, sid)
    rows, strategy = tasks(api_module, client, sid)
    assert len(rows) == 1 and rows[0][1] == 'succeeded'
    assert strategy is not None  # An unrelated later input did not invalidate it.
    client.portal.call(scheduler.notify_committed, sid)
    assert len(tasks(api_module, client, sid)[0]) == 1
    assert send(client, consented, '下一轮读取保存的策略').status_code == 200
    # Two newer inputs leave the publication valid for audit, but its direction
    # no longer steers the live speaker while a later replan is pending.
    assert json.loads(native.messages[-1][1]['content'])['strategy'] is None
    assert tasks(api_module, client, sid)[1] == strategy


def test_related_correction_rejects_late_plan(api_module, client, consented, native, planning):
    scheduler, planner = planning
    sid = consented[0].split('/')[-1]
    started, release = threading.Event(), threading.Event()
    calls = []
    def transport(body):
        calls.append(body)
        if len(calls) == 1:
            started.set()
            assert release.wait(6)
        return candidate_response(body)
    planner.transport = transport
    try:
        four_turns(client, consented)
        assert started.wait(2)
        prefix, headers = consented
        state = client.get(prefix, headers=headers).json()
        original = [e for e in state['events'] if e['event_type'] == 'participant.utterance.final'][-1]
        assert send(client, consented, '更正：刚才描述的对象是试管架', correction_of=original['event_id']).status_code == 200
    finally:
        release.set()
    client.portal.call(scheduler.wait_idle, sid)
    rows, strategy = tasks(api_module, client, sid)
    assert {r[1] for r in rows} == {'stale', 'succeeded'}
    assert original['event_id'] not in strategy['depends_on_event_ids']


def test_timeout_does_not_block_response_or_publish_late_result(api_module, client, consented, native, planning):
    scheduler, planner = planning
    scheduler.timeout_seconds = .05
    sid = consented[0].split('/')[-1]
    started, release = threading.Event(), threading.Event()
    def transport(body):
        started.set()
        assert release.wait(6)
        return candidate_response(body)
    planner.transport = transport
    try:
        four_turns(client, consented)
        assert started.wait(2)
        client.portal.call(asyncio.sleep, .1)
        assert tasks(api_module, client, sid)[0][0][1:] == ('failed', 1, 'planner_timeout')
        assert send(client, consented, '后台超时仍可继续').status_code == 200
    finally:
        release.set()
    client.portal.call(scheduler.wait_idle, sid)
    assert tasks(api_module, client, sid)[1] is None


def test_restart_recovers_durable_task_and_withdrawal_removes_strategy(api_module, client, consented, native, planning):
    scheduler, planner = planning
    sid = consented[0].split('/')[-1]
    assert send(client, consented, '重启恢复的合成原话').status_code == 200
    client.portal.call(scheduler.close)
    async def interrupted_task():
        async with api_module.Session() as db:
            db.add(PlannerTask(id='synthetic-restart-' + sid, session_id=sid,
                through_event_seq=1, reason='replan_hint', status='running', attempts=1,
                run_metadata={}, updated_at=now()))
            await db.commit()
    client.portal.call(interrupted_task)
    replacement = TaskScheduler(scheduler.reader, planner,
        authorization_for_session=scheduler.authorization_for_session)
    api_module.app.state.planner_scheduler = replacement
    try:
        client.portal.call(replacement.initialize, api_module.engine)
        client.portal.call(replacement.wait_idle, sid)
        rows, strategy = tasks(api_module, client, sid)
        assert rows[0][1:3] == ('succeeded', 2) and strategy
        prefix, headers = consented
        response = client.post(prefix + '/consent', headers=headers,
            json={'idempotency_key': str(uuid4()), 'accepted': False})
        assert response.status_code == 200
        assert tasks(api_module, client, sid)[1] is None
        assert client.delete(prefix, headers=headers).status_code == 200
        assert tasks(api_module, client, sid) == ([], None)
    finally:
        client.portal.call(replacement.close)
