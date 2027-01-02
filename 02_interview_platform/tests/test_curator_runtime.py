"""Configured 02 HTTP/SQLite loop and 04/05 workers with synthetic models."""
import asyncio
import json
import threading
from uuid import uuid4

import pytest
from sqlalchemy import select

from test_local_loop import send
from test_components_runtime import action
from interview_intelligence.scheduler.store import PlannerTask, PublishedCurator


@pytest.fixture
def configured(api_module, client, monkeypatch):
    from backend.app.local_loop import configure
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setitem(api_module.app.state._state, "interview_policy", "local_policy")
    for name in ("local_policy_adapter", "context_reader", "planner_scheduler"):
        monkeypatch.setitem(api_module.app.state._state, name, getattr(api_module.app.state, name, None))
    client.portal.call(configure, api_module.app, api_module)
    scheduler = api_module.app.state.planner_scheduler
    yield scheduler
    client.portal.call(scheduler.close)


def read_state(api_module, client, sid):
    async def read():
        async with api_module.Session() as db:
            tasks = (await db.scalars(select(PlannerTask).where(
                PlannerTask.session_id == sid, PlannerTask.task_type == "evidence_curator"))).all()
            row = await db.get(PublishedCurator, sid)
            return [(t.status, t.error_code) for t in tasks], row.body if row else None
    return client.portal.call(read)


def test_c06_uses_published_curator_semantics_and_keeps_lineage(api_module, client, consented, configured, researcher):
    sid = consented[0].split('/')[-1]
    original = configured.curator.transport
    def semantic_transport(body):
        response = original(body)
        message = response['choices'][0]['message']
        candidate = json.loads(message['content'])
        for claim in candidate['candidate_claims']:
            claim['text'] = '长时间夹管会让受访者手部疲劳。'
        message['content'] = json.dumps(candidate, ensure_ascii=False)
        return response
    configured.curator.transport = semantic_transport
    try:
        first = send(client, consented, '一排管夹久了手会累，请核对')
        assert first.status_code == 200 and first.json()['active_component_id'] is None
        assert '稍后' in first.json()['next_action']['question']
        source = next(e for e in first.json()['events'] if e['event_type'] == 'participant.utterance.final')
        client.portal.call(configured.wait_idle, sid)
        tasks, published = read_state(api_module, client, sid)
        assert tasks and tasks[-1] == ('succeeded', None)
        claim = published['candidate_claims'][0]
        assert claim['text'] == '长时间夹管会让受访者手部疲劳。'
        assert claim['source_event_ids'] == [source['event_id']]
        second = send(client, consented, '请核对刚才的描述')
        component = next(c for c in second.json()['components'] if c['component_instance_id'] == second.json()['active_component_id'])
        assert component['candidate_text'] == claim['text'] != source['payload']['text']
        assert component['candidate_claim_id'] == 'curator:' + claim['claim_id']
        assert component['source_event_ids'] == [source['event_id']]
        assert action(client, consented, component, 'rendered').status_code == 200
        edited = '手有时会累，但不是每次都累。'
        assert action(client, consented, component, 'submitted', review_status='confirmed', text=edited).status_code == 200
        events = client.get(consented[0].replace('/api/', '/api/research/'), headers=researcher).json()['events']
        submission = next(e['payload'] for e in events if e['event_type'] == 'component.action' and e['payload']['status'] == 'submitted')
        assert submission['candidate_claim_id'] == component['candidate_claim_id']
        assert submission['source_event_ids'] == component['source_event_ids']
        assert submission['data']['text'] == edited and submission['input_contract_result'] == 'confirmed_intent'
        assert not any(e['event_type'] == 'claim.reviewed' and e['payload']['claim_id'] == component['candidate_claim_id'] for e in events)
    finally:
        configured.curator.transport = original


def test_c06_unchanged_confirmation_updates_the_curator_claim(api_module, client, consented, configured):
    component = review(client, consented)
    response = action(client, consented, component, 'submitted', review_status='confirmed', text=component['candidate_text'])
    assert response.status_code == 200
    claim = next(c for c in response.json()['claims'] if c['claim_id'] == component['candidate_claim_id'])
    assert claim['claim_status'] == 'confirmed' and claim['review_event_ids']


def review(client, participant):
    response = send(client, participant, "有时声音比较明显，请核对")
    assert response.status_code == 200, response.text
    body = response.json()
    if not body["active_component_id"]:
        sid = participant[0].split('/')[-1]
        client.portal.call(client.app.state.planner_scheduler.wait_idle, sid)
        response = send(client, participant, "请核对刚才的描述")
        assert response.status_code == 200, response.text
        body = response.json()
    component = next(c for c in body["components"] if c["component_instance_id"] == body["active_component_id"])
    assert action(client, participant, component, "rendered").status_code == 200
    return component


def test_configured_curator_publication_and_withdrawal(api_module, client, consented, configured):
    sid = consented[0].split("/")[-1]
    assert configured.curator.retrieval_client is configured.reader.retrieval_client
    assert send(client, consented, "普通合成原话").status_code == 200
    client.portal.call(configured.wait_idle, sid)
    assert read_state(api_module, client, sid) == ([], None)
    component = review(client, consented)
    assert read_state(api_module, client, sid)[0] == [("succeeded", None)]
    response = action(client, consented, component, "submitted", review_status="confirmed", text="有时声音比较明显")
    assert response.status_code == 200, response.text
    client.portal.call(configured.wait_idle, sid)
    tasks, candidate = read_state(api_module, client, sid)
    assert len(tasks) >= 2 and all(task == ("succeeded", None) for task in tasks)
    claim = candidate["candidate_claims"][0]
    assert claim["status"] == "proposed" and claim["source_event_ids"]
    assert claim["text"] == "请核对刚才的描述"
    # Capture actual native 01 messages after prepare_context, not just a DB row.
    adapter = api_module.app.state.local_policy_adapter
    original = adapter.complete
    messages = []
    def capture(value, tools):
        from local_policy.policy import ModelTurn
        messages.append(value)
        if not any(m["role"] == "tool" for m in value):
            return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{
                "id": "curated-read", "type": "function", "function": {
                    "name": "fetch_evidence_detail",
                    "arguments": json.dumps({"claim_id": "curator:" + claim["claim_id"]})}}]})
        receipt = json.loads(value[-1]["content"])
        assert receipt["status"] == "succeeded"
        assert receipt["result"]["source_event_ids"] == claim["source_event_ids"]
        return original(value, tools)
    adapter.complete = capture
    assert send(client, consented, "下一轮继续交流").status_code == 200
    view = json.loads(messages[-1][1]["content"])
    evidence = view["effective_evidence"]
    assert any(c["claim_id"] == "curator:" + claim["claim_id"] and
               c["status"] == "proposed" and c["locator"] for c in evidence)
    assert len(messages) == 2 and messages[-1][-1]["tool_call_id"] == "curated-read"
    receipt = json.loads(messages[-1][-1]["content"])
    assert receipt["status"] == "succeeded"
    assert receipt["result"]["source_event_ids"] == claim["source_event_ids"]
    async def detail():
        return await configured.reader.fetch_evidence_detail(sid, consented[1]["Authorization"],
            claim_id="curator:" + claim["claim_id"], available_tools=("fetch_evidence_detail",), external_model=False)
    assert client.portal.call(detail)["source_event_ids"] == claim["source_event_ids"]
    prefix, headers = consented
    response = client.post(prefix + "/consent", headers=headers,
        json={"idempotency_key": str(uuid4()), "accepted": False})
    assert response.status_code == 200
    assert read_state(api_module, client, sid)[1] is None


def test_configured_curator_does_not_block_answer(api_module, client, consented, configured):
    sid = consented[0].split("/")[-1]
    component = review(client, consented)
    original = configured.curator.transport
    started, release = threading.Event(), threading.Event()
    def slow(body):
        started.set()
        assert release.wait(8)
        return original(body)
    configured.curator.transport = slow
    try:
        assert action(client, consented, component, "submitted", review_status="confirmed", text="声音明显").status_code == 200
        assert started.wait(3)
        assert send(client, consented, "后台整理时继续对话").status_code == 200
        assert not release.is_set()
    finally:
        release.set()
    client.portal.call(configured.wait_idle, sid)
    assert all(task == ("succeeded", None) for task in read_state(api_module, client, sid)[0])


@pytest.mark.parametrize("worker_name", ["planner", "curator"])
def test_third_party_denial_releases_host_lock(api_module, client, consented, configured, worker_name):
    sid = consented[0].split("/")[-1]
    component = review(client, consented)
    assert action(client, consented, component, "submitted", review_status="confirmed", text="声音明显").status_code == 200
    client.portal.call(configured.wait_idle, sid)
    assert read_state(api_module, client, sid)[1] is not None
    # This session authorizes local processing only. Switching one worker to an
    # external model used to reacquire the same host lock during invalidation.
    getattr(configured, worker_name).external_model = True
    async def notify():
        return await asyncio.wait_for(configured.notify_committed(sid), timeout=1)
    assert client.portal.call(notify) is None
    assert read_state(api_module, client, sid)[1] is None
    assert send(client, consented, "拒绝外部模型后仍可本地对话").status_code == 200


def test_curator_evidence_review_survives_later_publication(api_module, client, consented, configured, researcher):
    sid = consented[0].split("/")[-1]
    component = review(client, consented)
    assert action(client, consented, component, "submitted", review_status="confirmed", text="synthetic reviewed statement").status_code == 200
    client.portal.call(configured.wait_idle, sid)
    candidate = read_state(api_module, client, sid)[1]["candidate_claims"][0]
    cid = "curator:" + candidate["claim_id"]
    prefix, headers = consented
    state = client.get(prefix, headers=headers).json()
    assert any(c["claim_id"] == cid and c["claim_status"] == "proposed" for c in state["claims"])
    response = client.post(prefix + "/claims/" + cid + "/review", headers=headers,
        json={"idempotency_key": str(uuid4()), "status": "confirmed"})
    assert response.status_code == 200, response.text
    reviewed = next(c for c in response.json()["claims"] if c["claim_id"] == cid)
    assert reviewed["claim_status"] == "confirmed" and reviewed["review_event_ids"]
    component = review(client, consented)
    assert action(client, consented, component, "submitted", review_status="confirmed", text="synthetic reviewed statement").status_code == 200
    client.portal.call(configured.wait_idle, sid)
    report = client.get(prefix + "/report", headers=headers).json()
    old = next(c for c in report["claims"] if c["claim_id"] == cid)
    assert old["claim_status"] == "confirmed" and old["evidence_event_ids"] == candidate["source_event_ids"]
    assert old["review_event_ids"] == reviewed["review_event_ids"]
    async def context():
        async with api_module.Session() as db:
            events = await api_module.get_events(db, sid)
        return await configured.reader.buildLocalContext(sid, len(events), headers["Authorization"], external_model=False)
    model_evidence = client.portal.call(context).model_context.effective_evidence
    assert any(c["claim_id"] == cid and c["status"] == "confirmed" for c in model_evidence)
    assert any(c["claim_id"] == cid for c in client.get("/api/research/sessions/" + sid + "/report", headers=researcher).json()["claims"])

    source = candidate["source_event_ids"][0]
    response = send(client, consented, "corrected synthetic statement", correction_of=source)
    assert response.status_code == 200, response.text
    old = next(c for c in client.get(prefix + "/report", headers=headers).json()["claims"] if c["claim_id"] == cid)
    assert old["claim_status"] == "rejected" and old["revision_event_ids"]
    response = client.post(prefix + "/claims/" + cid + "/review", headers=headers,
        json={"idempotency_key": str(uuid4()), "status": "confirmed"})
    assert response.status_code == 409


def test_curator_review_survives_pause_resume_and_ended_reports(api_module, client, consented, configured, researcher):
    prefix, headers = consented
    sid = prefix.split('/')[-1]
    component = review(client, consented)
    assert action(client, consented, component, 'submitted', review_status='confirmed', text='synthetic review').status_code == 200
    client.portal.call(configured.wait_idle, sid)
    candidate = read_state(api_module, client, sid)[1]['candidate_claims'][0]
    cid = 'curator:' + candidate['claim_id']
    assert client.post(prefix + '/claims/' + cid + '/review', headers=headers,
        json={'idempotency_key': str(uuid4()), 'status': 'confirmed'}).status_code == 200
    for control in ('pause', 'resume', 'end'):
        result = client.post(prefix + '/control', headers=headers,
            json={'idempotency_key': str(uuid4()), 'action': control})
        assert result.status_code == 200, result.text
        client.portal.call(configured.wait_idle, sid)
        assert read_state(api_module, client, sid)[1] is not None
        report = client.get(prefix + '/report', headers=headers).json()
        claim = next(c for c in report['claims'] if c['claim_id'] == cid)
        assert claim['claim_status'] == 'confirmed' and claim['review_event_ids']
    record = client.get('/api/research/sessions/' + sid + '/record', headers=researcher)
    assert record.status_code == 200, record.text
    assert record.json()['intelligence_curations'] and record.json()['intelligence_curation_history']
    assert any(c['claim_id'] == cid and c['claim_status'] == 'confirmed' for c in record.json()['evidence'])
