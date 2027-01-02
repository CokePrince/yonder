"""03 provenance mapping and optional lookup failure use synthetic inputs."""
import importlib
from pathlib import Path

import pytest

from interview_intelligence import buildLocalContext


def test_lookup_is_optional_and_filters_unsafe_source_and_model(events, event_factory, make_snapshot):
    events.append(event_factory(2, "participant.utterance.final", {"text": "合成数据：试管架"}))
    class Client:
        def retrieve(self, query, **options):
            assert query == "合成数据：试管架"
            assert options == {"purpose": "local_context", "model_id": None, "limit": 3}
            common = {"text": "支撑材料", "source_locator": {"source_id": "synthetic"}, "kb_version": "synthetic-1"}
            return [
                {**common, "source_type": "field_context", "model_scope": None},
                {**common, "source_type": "MARKET_HYPOTHESIS", "model_scope": None},
                {**common, "source_type": "DEVICE_VERIFIED", "model_scope": "unmatched-model"},
            ]
    view = buildLocalContext(make_snapshot(events), 2, retrieval_client=Client()).for_model()
    assert len(view["domain_knowledge"]) == 1
    hit = view["domain_knowledge"][0]
    assert hit["source_type"] == "FIELD_CONTEXT"
    assert hit["locator"] == hit["source_locator"]
    class Broken:
        def retrieve(self, *_args, **_options):
            raise OSError("synthetic lookup unavailable")
    fallback = buildLocalContext(make_snapshot(events), 2, retrieval_client=Broken())
    assert fallback.model_context.current_input.text == events[-1]["payload"]["text"]
    assert not fallback.model_context.domain_knowledge


def test_actual_03_client_survives_05_to_01_prepare_context(events, event_factory, make_snapshot, monkeypatch):
    root = Path(__file__).resolve().parents[4]
    monkeypatch.syspath_prepend(str(root / "01_local_policy/src"))
    # Use installed public package; do not hardcode the data directory as a module.
    domain = pytest.importorskip("domain_knowledge")
    policy = importlib.import_module("local_policy.policy")
    events.append(event_factory(2, "participant.utterance.final", {"text": "涡旋混匀仪的试管架和速度旋钮"}))
    envelope = buildLocalContext(make_snapshot(events), 2, retrieval_client=domain.RetrievalClient())
    view = policy.prepare_context(envelope.for_model())
    assert view["domain_knowledge"]
    assert all(hit["locator"] and hit["kb_version"] for hit in view["domain_knowledge"])
    assert all(hit["source_type"] in ("FIELD_CONTEXT", "DEVICE_VERIFIED", "INTERVIEW_METHOD")
               for hit in view["domain_knowledge"])


def test_long_profile_dropped_before_raw_input(events, event_factory, make_snapshot):
    events.append(event_factory(2, "participant.utterance.final", {"text": "coffee"}))
    class Provider:
        def describe(self): return {"kb_id": "coffee", "kb_version": "1", "description": "x" * 100000}
        def retrieve(self, *args, **kwargs): return []
    context = buildLocalContext(make_snapshot(events), 2, retrieval_client=Provider()).for_model()
    assert context["current_input"]["text"] == "coffee"
    assert "knowledge_profile" not in context


def test_platform02_study_interview_guide_reaches_context_planner_and_01(events, event_factory, monkeypatch):
    import asyncio
    from contextlib import asynccontextmanager
    from types import SimpleNamespace
    from interview_intelligence.adapters.platform02 import Platform02Reader
    from interview_intelligence.global_planner import planner_input

    root = Path(__file__).resolve().parents[4]
    monkeypatch.syspath_prepend(str(root / "01_local_policy/src"))
    policy = importlib.import_module("local_policy.policy")

    events.append(event_factory(2, "participant.utterance.final", {"text": "平时混匀EP管"}))
    sid = events[0]["session_id"]

    class FakeEventModel:
        session_id = sid
        sequence_no = 1

    class FakeScalars:
        def __init__(self, rows): self._rows = rows
        def all(self): return self._rows

    class FakeDB:
        def __init__(self, rows): self._rows = rows
        async def scalars(self, _stmt): return FakeScalars(self._rows)

    rows = [SimpleNamespace(id=e["event_id"], session_id=e["session_id"], sequence_no=e["sequence_no"], body=e) for e in events]

    @asynccontextmanager
    async def session_factory():
        yield FakeDB(rows)

    @asynccontextmanager
    async def session_lock(_sid):
        yield

    monkeypatch.setattr("interview_intelligence.adapters.platform02.select", lambda _m: SimpleNamespace(where=lambda *_a, **_kw: SimpleNamespace(order_by=lambda *_b: None)))

    async def run_with_study(study):
        async def authenticate(_db, _sid, _auth):
            return SimpleNamespace(study=study)
        reader = Platform02Reader(session_factory, FakeEventModel, authenticate, session_lock)
        async with reader.authorized_snapshot(sid, "Bearer tok") as snap:
            return snap

    snap_with_guide = asyncio.run(run_with_study({
        "title": "涡旋振荡器体验",
        "purpose": "了解真实使用场景",
        "interview_guide": "开场自然确认机型类别。",
    }))
    assert snap_with_guide.study_context["interview_guide"] == "开场自然确认机型类别。"
    envelope = buildLocalContext(snap_with_guide, 2)
    prepared = policy.prepare_context(envelope.for_model())
    assert prepared["study_context"]["interview_guide"] == "开场自然确认机型类别。"
    p_input = planner_input(snap_with_guide)
    assert p_input["study_context"]["interview_guide"] == "开场自然确认机型类别。"

    snap_blank_guide = asyncio.run(run_with_study({
        "title": "涡旋振荡器体验",
        "purpose": "了解真实使用场景",
        "interview_guide": "   ",
    }))
    assert "interview_guide" not in snap_blank_guide.study_context

