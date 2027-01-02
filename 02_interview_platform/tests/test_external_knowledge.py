"""Synthetic external package through real host, context and policy schema."""
import json
from pathlib import Path

import pytest
from test_local_loop import native, send


def test_configuration(monkeypatch):
    from backend.app.knowledge_provider import load_provider
    monkeypatch.delenv("KNOWLEDGE_PROVIDER", raising=False)
    assert load_provider() is None
    monkeypatch.setenv("KNOWLEDGE_PROVIDER", "missing_provider_xyz:factory")
    assert load_provider() is None


def test_external_research_api_auth_and_failure(client, api_module, researcher, monkeypatch):
    class Provider:
        def describe(self): return {"kb_id": "coffee", "domain": "coffee"}
        def retrieve(self, query, **kwargs): return [{"text": query}]
        def resource(self, name):
            if name != "visual_index": raise KeyError(name)
            return {"images": []}
    monkeypatch.setitem(api_module.app.state._state, "knowledge_provider", Provider())
    path = "/api/research/external-knowledge"
    assert client.get(path).status_code == 401
    assert client.post(path + "/search", json={"query":"coffee"}).status_code == 401
    assert client.get(path + "/resources/visual_index").status_code == 401
    assert client.get(path, headers=researcher).json()["description"]["domain"] == "coffee"
    assert client.post(path + "/search", headers=researcher, json={"query":"coffee"}).json()["items"][0]["text"] == "coffee"
    assert client.get(path + "/resources/visual_index", headers=researcher).json()["data"] == {"images": []}
    assert client.get(path + "/resources/missing", headers=researcher).status_code == 404
    monkeypatch.setitem(api_module.app.state._state, "knowledge_provider", None)
    assert not client.get(path, headers=researcher).json()["available"]
    assert client.post(path + "/search", headers=researcher, json={"query":"coffee"}).status_code == 503


def test_real_coffee_package_to_local_policy(client, api_module, consented, native, monkeypatch):
    domain = pytest.importorskip("domain_knowledge")
    from backend.app.local_loop import make_reader
    from interview_intelligence.global_planner import GlobalPlanner, planner_input
    from interview_intelligence.scheduler import TaskScheduler
    package = Path(__file__).resolve().parents[2] / "03_domain_knowledge/examples/coffee_knowledge"
    provider = domain.RetrievalClient(kb_path=package)
    reader = make_reader(api_module, provider)
    planner = GlobalPlanner("mock", lambda _: None, retrieval_client=provider, external_model=False)
    scheduler = TaskScheduler(reader, planner, authorization_for_session=lambda sid: "Bearer " + api_module.token_for(sid))
    assert scheduler.reader.retrieval_client is scheduler.planner.retrieval_client is provider
    client.portal.call(scheduler.initialize, api_module.engine)
    monkeypatch.setattr(api_module.app.state, "context_reader", reader, raising=False)
    assert send(client, consented, "I adjust my coffee grinder and grind size").status_code == 200
    context = json.loads(native.messages[-1][1]["content"])
    assert context["knowledge_profile"]["domain"] == "coffee brewing"
    assert context["domain_knowledge"] and "grind" in context["domain_knowledge"][0]["text"]
    assert "涡旋" not in json.dumps(context, ensure_ascii=False)
    prefix, headers = consented
    async def planning_view():
        async with reader.authorized_snapshot(prefix.split("/")[-1], headers["Authorization"]) as snapshot:
            return planner_input(snapshot, provider)
    view = client.portal.call(planning_view)
    assert view["knowledge_profile"]["domain"] == "coffee brewing"
    assert view["domain_knowledge"]


def test_published_strategy_tracks_provider_identity(client, api_module):
    from interview_intelligence.scheduler.store import Base, PlannerTask, PublishedStrategy, StrategyStore, now
    async def exercise():
        async with api_module.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with api_module.Session() as db:
            db.add(PlannerTask(id="kb-switch-task", session_id="kb-switch", through_event_seq=1, reason="test", status="succeeded", attempts=1, run_metadata={"knowledge_identity": {"kb_id": "coffee", "kb_version": "1"}}, updated_at=now()))
            db.add(PublishedStrategy(session_id="kb-switch", task_id="kb-switch-task", body={"test": True}, published_at=now()))
            await db.commit()
            store = StrategyStore()
            assert await store.candidate(db, "kb-switch", knowledge_identity={"kb_id": "coffee", "kb_version": "1"}) == {"test": True}
            assert await store.candidate(db, "kb-switch", knowledge_identity={"kb_id": "tea", "kb_version": "1"}) is None
            assert await store.candidate(db, "kb-switch", knowledge_identity={"disabled": True}) is None
            await store.delete_session(db, "kb-switch")
            await db.commit()
    client.portal.call(exercise)


def test_broken_external_knowledge_does_not_interrupt_interview(client, api_module, consented, native, monkeypatch):
    from backend.app.local_loop import make_reader
    class Broken:
        def describe(self): raise RuntimeError("unavailable")
        def retrieve(self, *args, **kwargs): raise RuntimeError("unavailable")
    monkeypatch.setattr(api_module.app.state, "context_reader", make_reader(api_module, Broken()), raising=False)
    result = send(client, consented, "A normal interview can continue")
    assert result.status_code == 200
    context = json.loads(native.messages[-1][1]["content"])
    assert context["current_input"]["text"] == "A normal interview can continue"
    assert not context["domain_knowledge"]
    assert not context.get("knowledge_profile")
