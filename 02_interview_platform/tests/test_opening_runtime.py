"""Initial planning must be committed, nonblocking and visible to first policy input."""
import json
import threading
from uuid import uuid4

from sqlalchemy import select

from test_curator_runtime import configured
from test_local_loop import send


def test_consent_initial_plan_is_consumed_on_first_input(api_module, client, participant, configured):
    from interview_intelligence.scheduler.store import PlannerTask
    prefix, headers = participant
    sid = prefix.split('/')[-1]
    response = client.post(prefix + '/consent', headers=headers,
        json={'idempotency_key':str(uuid4()), 'accepted':True})
    assert response.status_code == 200
    topic = response.json()['study']['title']
    assert topic in response.json()['next_action']['question']
    client.portal.call(configured.wait_idle, sid)
    async def initial_tasks():
        async with api_module.Session() as db:
            return [(t.reason, t.status) for t in (await db.scalars(select(PlannerTask).where(
                PlannerTask.session_id == sid))).all()]
    assert client.portal.call(initial_tasks) == [('initial_plan', 'succeeded')]
    adapter = api_module.app.state.local_policy_adapter
    original = adapter.complete
    inputs = []
    def capture(messages, tools):
        inputs.append(json.loads(messages[1]['content']))
        return original(messages, tools)
    adapter.complete = capture
    assert send(client, participant, 'A synthetic first experience').status_code == 200
    assert inputs[0]['study_context']['topic'] == topic
    assert inputs[0]['strategy']['status'] == 'valid'
    assert inputs[0]['strategy']['research_focus']
    assert 'covered_topics' not in inputs[0]['strategy']


def test_initial_planning_does_not_block_consent_or_first_reply(api_module, client, participant, configured):
    prefix, headers = participant
    sid = prefix.split('/')[-1]
    original = configured.planner.transport
    started, release = threading.Event(), threading.Event()
    def slow(body):
        started.set()
        assert release.wait(8)
        return original(body)
    configured.planner.transport = slow
    try:
        response = client.post(prefix + '/consent', headers=headers,
            json={'idempotency_key':str(uuid4()), 'accepted':True})
        assert response.status_code == 200
        assert started.wait(2)
        assert not release.is_set()
        assert send(client, participant, 'Reply while the initial plan is pending').status_code == 200
        assert not release.is_set()
    finally:
        release.set()
    client.portal.call(configured.wait_idle, sid)


def test_consent_opening_respects_model_consent_override_and_fallback(api_module, client, configured, researcher):
    from local_policy.policy import ModelTurn

    class ExternalRecorderAdapter:
        external = True
        model = 'fake-external-opening'

        def __init__(self, fail=False):
            self.fail = fail
            self.calls = 0

        def complete(self, messages, tools):
            self.calls += 1
            assert tools == []
            ctx = json.loads(messages[1]['content'])
            assert ctx['current_input']['kind'] == 'session_opening'
            if self.fail:
                raise RuntimeError('model down')
            return ModelTurn({'role': 'assistant', 'content': f"欢迎聊聊「{ctx['study_context']['topic']}」，平时多久做一次？"})

    original_study = client.get('/api/studies/current').json()
    try:
        # 1. External adapter with third_party_model=True uses LLM for seq=2
        adapter = ExternalRecorderAdapter()
        api_module.app.state.local_policy_adapter = adapter
        s1 = client.post('/api/sessions', json={'idempotency_key': str(uuid4()), 'topic': '手工咖啡冲泡习惯'}).json()
        h1 = {'Authorization': 'Bearer ' + s1['token']}
        r1 = client.post(f"/api/sessions/{s1['session_id']}/consent", headers=h1,
            json={'idempotency_key': str(uuid4()), 'accepted': True, 'third_party_model': True})
        assert r1.status_code == 200
        assert adapter.calls == 1
        assert '手工咖啡冲泡习惯' in r1.json()['next_action']['question']
        assert '平时多久做一次' in r1.json()['next_action']['question']
        client.portal.call(configured.wait_idle, s1['session_id'])

        # 2. External adapter with third_party_model=False falls back to neutral() without calling LLM
        adapter_no_consent = ExternalRecorderAdapter()
        api_module.app.state.local_policy_adapter = adapter_no_consent
        s2 = client.post('/api/sessions', json={'idempotency_key': str(uuid4()), 'topic': '户外徒步习惯'}).json()
        h2 = {'Authorization': 'Bearer ' + s2['token']}
        r2 = client.post(f"/api/sessions/{s2['session_id']}/consent", headers=h2,
            json={'idempotency_key': str(uuid4()), 'accepted': True, 'third_party_model': False})
        assert r2.status_code == 200
        assert adapter_no_consent.calls == 0
        assert '户外徒步习惯' in r2.json()['next_action']['question']

        # 3. LLM failure falls back to neutral() and logs system.error(opening_fallback)
        failing = ExternalRecorderAdapter(fail=True)
        api_module.app.state.local_policy_adapter = failing
        s3 = client.post('/api/sessions', json={'idempotency_key': str(uuid4()), 'topic': '远程协作'}).json()
        h3 = {'Authorization': 'Bearer ' + s3['token']}
        r3 = client.post(f"/api/sessions/{s3['session_id']}/consent", headers=h3,
            json={'idempotency_key': str(uuid4()), 'accepted': True, 'third_party_model': True})
        assert r3.status_code == 200
        assert failing.calls == 1
        assert '远程协作' in r3.json()['next_action']['question']
        research = client.get(f"/api/research/sessions/{s3['session_id']}", headers=researcher).json()
        assert any(e['event_type'] == 'system.error' and e['payload'].get('code') == 'opening_fallback' for e in research['events'])
        client.portal.call(configured.wait_idle, s3['session_id'])

        # 4. Configured opening_question overrides LLM call
        adapter_override = ExternalRecorderAdapter()
        api_module.app.state.local_policy_adapter = adapter_override
        updated_study = {**original_study, 'title': '定制研究', 'purpose': '测试预设开场', 'opening_question': '这是研究团队指定的固定开场白。'}
        assert client.put('/api/research/study', headers=researcher, json=updated_study).status_code == 200
        s4 = client.post('/api/sessions', json={'idempotency_key': str(uuid4())}).json()
        h4 = {'Authorization': 'Bearer ' + s4['token']}
        r4 = client.post(f"/api/sessions/{s4['session_id']}/consent", headers=h4,
            json={'idempotency_key': str(uuid4()), 'accepted': True, 'third_party_model': True})
        assert r4.status_code == 200
        assert adapter_override.calls == 0
        assert r4.json()['next_action']['question'] == '这是研究团队指定的固定开场白。'
    finally:
        assert client.put('/api/research/study', headers=researcher, json=original_study).status_code == 200
