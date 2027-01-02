"""Topic bindings through real 02 HTTP/SQLite and 03/04/05 clients."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from uuid import uuid4

import pytest

domain = pytest.importorskip("domain_knowledge")
pytest.importorskip("interview_intelligence")
from test_local_loop import native, send
from backend.app.knowledge_provider import KnowledgeCatalog
from backend.app.local_loop import make_reader, mock_planner_transport, mock_curator_transport

COFFEE = Path(__file__).resolve().parents[2] / "03_domain_knowledge/examples/coffee_knowledge"


def create(client, topic):
    result = client.post("/api/sessions", json={"idempotency_key": str(uuid4()), "topic": topic})
    assert result.status_code == 200, result.text
    body = result.json()
    participant = ("/api/sessions/" + body["session_id"], {"Authorization": "Bearer " + body["token"]})
    consent = client.post(participant[0] + "/consent", headers=participant[1], json={
        "idempotency_key": str(uuid4()), "accepted": True, "audio_processing": True})
    assert consent.status_code == 200, consent.text
    return participant


def test_catalog_defaults_opt_out_and_external_mapping(monkeypatch, tmp_path):
    monkeypatch.delenv("KNOWLEDGE_AUTO_TOPICS", raising=False)
    monkeypatch.delenv("KNOWLEDGE_TOPICS_PATH", raising=False)
    catalog = KnowledgeCatalog()
    assert catalog.bind("涡旋振荡器")["kb_id"] == "vortex-example"
    assert catalog.bind("unknown topic") == {"status": "none"}
    monkeypatch.setenv("KNOWLEDGE_AUTO_TOPICS", "false")
    assert KnowledgeCatalog().bind("涡旋振荡器") == {"status": "none"}
    mapping = tmp_path / "topics.json"
    mapping.write_text(json.dumps([{"kb_path": str(COFFEE), "topics": ["Coffee custom"]}]), encoding="utf-8")
    monkeypatch.setenv("KNOWLEDGE_TOPICS_PATH", str(mapping))
    external = KnowledgeCatalog()
    assert external.bind("coffee CUSTOM")["kb_id"] == "coffee-demo"
    assert external.bind("涡旋振荡器") == {"status": "none"}


def test_frozen_binding_and_missing_old_version(client, api_module, monkeypatch):
    monkeypatch.delenv("KNOWLEDGE_TOPICS_PATH", raising=False)
    monkeypatch.setenv("KNOWLEDGE_AUTO_TOPICS", "true")
    catalog = KnowledgeCatalog()
    monkeypatch.setitem(api_module.app.state._state, "knowledge_catalog", catalog)
    vortex = create(client, "涡旋振荡器")
    unknown = create(client, "无此主题")
    try:
        state = client.get(vortex[0], headers=vortex[1]).json()
        binding = state["study"]["knowledge_binding"]
        assert binding["status"] == "bound" and binding["kb_id"] == "vortex-example"
        assert client.get(vortex[0] + "/knowledge/resources/asr_hotwords", headers=vortex[1]).json()["kb_version"] == binding["kb_version"]
        assert client.get(vortex[0] + "/knowledge").status_code in (401, 404)
        assert client.get(unknown[0] + "/knowledge", headers=unknown[1]).json()["binding"] == {"status": "none"}
        assert client.get(unknown[0] + "/knowledge/resources/asr_hotwords", headers=unknown[1]).status_code == 404
        replacement = KnowledgeCatalog()
        old = replacement.providers.pop((binding["kb_id"], binding["kb_version"]))
        class NewVersion:
            def describe(self): return {**old.describe(), "kb_version": "new-version"}
        replacement.register(NewVersion())
        monkeypatch.setitem(api_module.app.state._state, "knowledge_catalog", replacement)
        view = client.get(vortex[0] + "/knowledge", headers=vortex[1]).json()
        assert view["binding"] == binding and not view["available"]
        assert client.get(vortex[0] + "/knowledge/resources/asr_hotwords", headers=vortex[1]).status_code == 404
        fresh = create(client, "涡旋振荡器")
        try:
            assert client.get(fresh[0] + "/knowledge", headers=fresh[1]).json()["binding"]["kb_version"] == "new-version"
        finally:
            client.delete(fresh[0], headers=fresh[1])
    finally:
        for item in (vortex, unknown): client.delete(item[0], headers=item[1])


def test_concurrent_sessions_and_background_workers_use_bound_provider(client, api_module, native, monkeypatch):
    from interview_intelligence.global_planner import GlobalPlanner
    from interview_intelligence.context_evidence.curator import EvidenceCurator
    from interview_intelligence.scheduler import TaskScheduler
    from interview_intelligence.scheduler.store import PlannerTask, now
    monkeypatch.setenv("KNOWLEDGE_AUTO_TOPICS", "true")
    monkeypatch.delenv("KNOWLEDGE_TOPICS_PATH", raising=False)
    catalog = KnowledgeCatalog()
    catalog.register(domain.RetrievalClient(kb_path=COFFEE), ["coffee"])
    monkeypatch.setitem(api_module.app.state._state, "knowledge_catalog", catalog)
    reader = make_reader(api_module, session_knowledge=True)
    monkeypatch.setitem(api_module.app.state._state, "context_reader", reader)
    observed = []
    def transport(kind, handler):
        def call(body):
            view = json.loads(body["messages"][1]["content"])["snapshot"]
            observed.append((kind, view["session_id"], view["knowledge_profile"]["kb_id"]))
            return handler(body)
        return call
    planner = GlobalPlanner("mock", transport("planner", mock_planner_transport), external_model=False)
    curator = EvidenceCurator("mock", transport("curator", mock_curator_transport), external_model=False)
    scheduler = TaskScheduler(reader, planner, curator=curator, authorization_for_session=lambda sid: "Bearer " + api_module.token_for(sid))
    client.portal.call(scheduler.initialize, api_module.engine)
    people = [create(client, "涡旋振荡器"), create(client, "coffee")]
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda p: send(client, p, "涡旋振荡器 coffee grinder"), people))
        assert all(r.status_code == 200 for r in responses)
        contexts = [json.loads(msg[1]["content"]) for msg in native.messages]
        assert {c["knowledge_profile"]["kb_id"] for c in contexts} == {"vortex-example", "coffee-demo"}
        sids = [p[0].split("/")[-1] for p in people]
        async def execute():
            async with api_module.Session() as db:
                for sid in sids:
                    for kind in ("global_planner", "evidence_curator"):
                        db.add(PlannerTask(id=f"{sid}-{kind}", session_id=sid, task_type=kind,
                            through_event_seq=1, reason="test", status="queued", attempts=0, run_metadata={}, updated_at=now()))
                await db.commit()
            await asyncio.gather(*(scheduler._execute(f"{sid}-{kind}", sid) for sid in sids for kind in ("global_planner", "evidence_curator")))
        client.portal.call(execute)
        assert set(observed) == {(kind, sid, kb) for sid, kb in zip(sids, ("vortex-example", "coffee-demo")) for kind in ("planner", "curator")}
        assert planner.retrieval_client is None and curator.retrieval_client is None
    finally:
        client.portal.call(scheduler.close)
        for item in people: client.delete(item[0], headers=item[1])
