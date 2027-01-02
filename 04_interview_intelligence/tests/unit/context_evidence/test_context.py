import json

import pytest
from jsonschema import Draft202012Validator

from interview_intelligence import buildLocalContext
from interview_intelligence.adapters.platform02 import committed_snapshot
from interview_intelligence.contracts import ContextError, SafetyError


def test_it01_current_event_exactly_once_without_curator(events, event_factory, make_snapshot, local_policy_schema):
    current = event_factory(2, "participant.utterance.final", {"text": "合成事件：试管架移动了。"})
    events.extend([current, current.copy()])
    envelope = buildLocalContext(make_snapshot(events), 2)
    view = envelope.for_model()
    assert view["current_input"]["event_id"] == current["event_id"]
    assert all(turn["event_id"] != current["event_id"] for turn in view["recent_dialogue"])
    assert not view["effective_evidence"] and "strategy" not in view
    Draft202012Validator(local_policy_schema).validate(view)
    assert "through_event_seq" not in json.dumps(view)
    assert "sequence_no" not in json.dumps(view)
    assert envelope.metadata.committed_head_seq == 2


def test_current_event_must_be_committed(events, make_snapshot):
    with pytest.raises(ContextError, match="not committed"):
        buildLocalContext(make_snapshot(events), 2)


def test_conflicting_duplicates_gaps_and_cross_session_are_rejected(events, event_factory, make_snapshot):
    with pytest.raises(ContextError, match="Conflicting duplicate"):
        make_snapshot([*events, {**events[0], "payload": {}}])
    with pytest.raises(ContextError, match="incomplete"):
        make_snapshot([*events, event_factory(3, "participant.utterance.final", {"text": "gap"})])
    with pytest.raises(ContextError, match="Cross-session"):
        make_snapshot([*events, event_factory(2, "participant.utterance.final", {"text": "private"}, session_id="another-session")])


def test_safe_fallback_never_reuses_derived_state(claim_events, make_snapshot, candidate):
    normal = buildLocalContext(make_snapshot(claim_events), 3, strategy_candidate=candidate)
    assert normal.model_context.effective_evidence
    fallback = buildLocalContext(make_snapshot(claim_events), 3, strategy_candidate=candidate, force_safe_fallback=True)
    assert fallback.metadata.degraded
    assert not fallback.model_context.effective_evidence and fallback.model_context.strategy is None
    assert fallback.model_context.current_input.event_id == "synthetic-event-3"
    assert fallback.model_context.context_warnings


def test_bad_derived_provenance_degrades_without_echoing_private_text(claim_events, make_snapshot):
    claim_events[-1]["payload"]["claim"]["evidence_event_ids"] = ["private-unknown-reference"]
    result = buildLocalContext(make_snapshot(claim_events), 3)
    assert result.metadata.degraded and not result.model_context.effective_evidence
    assert "private-unknown-reference" not in json.dumps(result.for_model())


def test_budget_keeps_current_and_drops_complete_old_turns(events, event_factory, make_snapshot):
    for seq in range(2, 10):
        events.append(event_factory(seq, "participant.utterance.final", {"text": "合成原话" * 100}))
    result = buildLocalContext(make_snapshot(events), 9, max_context_chars=1000)
    assert result.model_context.current_input.text == events[-1]["payload"]["text"]
    assert result.metadata.omitted_dialogue_events > 0
    assert len(json.dumps(result.for_model(), ensure_ascii=False)) <= 1000
    with pytest.raises(ContextError, match="budget"):
        buildLocalContext(make_snapshot(events), 9, max_context_chars=100)


@pytest.mark.parametrize("event_type,payload", [
    ("session.ended", {}), ("session.paused", {}), ("session.handoff", {"active": True}),
    ("consent.recorded", {"accepted": False}),
    ("consent.recorded", {"accepted": True, "third_party_model": False}),
])
def test_latest_exit_withdrawal_and_pause_override_historical_read(events, event_factory, make_snapshot, event_type, payload):
    events.append(event_factory(2, "participant.utterance.final", {"text": "合成私有原话"}))
    events.append(event_factory(3, event_type, payload))
    with pytest.raises(SafetyError):
        buildLocalContext(make_snapshot(events), 2)


def test_boundary_schema_error_does_not_copy_private_payload(events, make_snapshot):
    events[0]["sequence_no"] = "PRIVATE-RAW-TEXT"
    with pytest.raises(ContextError) as error:
        make_snapshot(events)
    assert "PRIVATE-RAW-TEXT" not in str(error.value)


def test_it09_no_market_prior_or_arbitrary_payload_enters_context(events, event_factory, make_snapshot):
    events.append(event_factory(2, "kb.retrieved", {
        "source_type": "market_hypotheses", "content": "SYNTHETIC-MARKET-PAIN", "path": "PRIVATE-PATH",
    }, actor="system"))
    events.append(event_factory(3, "participant.utterance.final", {"text": "我喜欢这个按钮。"}))
    view = buildLocalContext(make_snapshot(events), 3).for_model()
    assert view["domain_knowledge"] == []
    assert "SYNTHETIC-MARKET-PAIN" not in json.dumps(view)
    assert "PRIVATE-PATH" not in json.dumps(view)


def test_untyped_nested_payload_cannot_bypass_media_filter(events, event_factory, make_snapshot):
    events.append(event_factory(2, "card.selected", {"card_id": "synthetic-card", "choice": {"asset_id": "PRIVATE-ASSET"}}))
    with pytest.raises(ContextError, match="schema validation") as error:
        buildLocalContext(make_snapshot(events), 2)
    assert "PRIVATE-ASSET" not in str(error.value)


def test_structured_component_submission_correction_and_media_permissions(events, event_factory, make_snapshot):
    from interview_intelligence.global_planner import planner_input
    from interview_intelligence.context_evidence.curator.curator import curator_input

    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "??????"}),
        event_factory(3, "image.uploaded", {"asset_id": "img", "path": "SECRET"}, modality="image"),
        event_factory(4, "component.action", {"decision_id": "d", "component_id": "C07a", "status": "submitted",
            "source_event_ids": ["synthetic-event-2"], "data": {"asset_id": "img", "x": 0.3, "y": 0.4, "path": "SECRET"}}),
        event_factory(5, "component.action", {"decision_id": "d", "component_id": "C07a", "status": "submitted",
            "supersedes_event_id": "synthetic-event-4", "source_event_ids": ["synthetic-event-2"],
            "data": {"asset_id": "img", "x": 0.5, "y": 0.6}}),
    ])
    snapshot = make_snapshot(events)
    current = json.loads(buildLocalContext(snapshot, 5).for_model()["current_input"]["text"])
    assert current["data"] == {"asset_id": "img", "x": 0.5, "y": 0.6}
    assert current["source_event_ids"] == ["synthetic-event-2"]
    assert current["supersedes_event_id"] == "synthetic-event-4"
    assert "SECRET" not in json.dumps(planner_input(snapshot))
    assert curator_input(snapshot)["timeline"][-1]["data"] == current["data"]
    events.append(event_factory(6, "image.reference", {"asset_id": "img", "deleted": True}, actor="system", modality="image"))
    revoked = make_snapshot(events)
    assert json.loads(buildLocalContext(revoked, 5).for_model()["current_input"]["text"])["data"] == {}
    assert curator_input(revoked)["timeline"][4]["data"] == {}


def test_audio_media_requires_storage_consent_and_live_asset(events, event_factory, make_snapshot):
    from interview_intelligence.context_evidence.curator.curator import curator_input
    events[0]["payload"]["audio_storage"] = True
    events.extend([
        event_factory(2, "media.uploaded", {"asset_id": "audio", "content_type": "audio/wav", "consent_scope": "audio_storage", "duration_seconds": 4.5}, actor="system"),
        event_factory(3, "component.action", {"decision_id": "d", "component_id": "C11", "status": "submitted",
            "data": {"asset_id": "audio", "start_seconds": 1, "end_seconds": 4}}),
    ])
    authorized = curator_input(make_snapshot(events))["timeline"]
    assert authorized[-1]["data"]["asset_id"] == "audio"
    assert json.loads(authorized[1]["text"])["duration_seconds"] == 4.5
    events.append(event_factory(4, "consent.recorded", {"accepted": True, "third_party_model": True, "image_upload": True, "audio_storage": False}))
    assert curator_input(make_snapshot(events))["timeline"][2]["data"] == {}


def test_grouping_preserves_unassigned_items_in_all_consumers(events, event_factory, make_snapshot):
    from interview_intelligence.global_planner import planner_input
    from interview_intelligence.context_evidence.curator.curator import curator_input
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "I want to group these steps."}),
        event_factory(3, "component.action", {"decision_id": "d", "component_id": "C10", "status": "submitted",
            "data": {"groups": [{"name": "Preparation", "items": ["filter"]}], "ungrouped": ["rinse"], "private_path": "SECRET"}}),
    ])
    snapshot = make_snapshot(events)
    expected = {"groups": [{"name": "Preparation", "items": ["filter"]}], "ungrouped": ["rinse"]}
    assert json.loads(buildLocalContext(snapshot, 3).for_model()["current_input"]["text"])["data"] == expected
    assert curator_input(snapshot)["timeline"][-1]["data"] == expected
    timeline = planner_input(snapshot)["timeline"]
    assert "rinse" in json.dumps(timeline) and "SECRET" not in json.dumps(timeline)


def test_session_opening_builds_valid_context_and_queries_knowledge(events, make_snapshot, local_policy_schema):
    queries = []

    class FakeKnowledgeClient:
        def retrieve(self, query, *, purpose="local_context", model_id=None, limit=3):
            queries.append((query, purpose, limit))
            return [
                {"id": "k-field", "source_type": "FIELD_CONTEXT", "source_locator": "field:1", "kb_version": "v1", "text": "常见使用场景参考"},
                {"id": "k-hyp", "source_type": "market_hypotheses", "source_locator": "hyp:1", "kb_version": "v1", "text": "MARKET-HYP-SECRET"},
            ]

    snapshot = make_snapshot(events).model_copy(update={"study_context": {"topic": "咖啡冲泡", "purpose": "了解日常冲泡方式"}})
    envelope = buildLocalContext(snapshot, 1, retrieval_client=FakeKnowledgeClient())
    view = envelope.for_model()
    assert view["current_input"]["kind"] == "session_opening"
    assert view["current_input"]["event_id"] == events[0]["event_id"]
    assert queries and view["study_context"]["topic"] in queries[0][0]
    assert len(view["domain_knowledge"]) == 1
    assert view["domain_knowledge"][0]["locator"] == "field:1"
    assert "MARKET-HYP-SECRET" not in json.dumps(view)
    Draft202012Validator(local_policy_schema).validate(view)


def test_c07a_freehand_annotation_summary_preserves_data(events, event_factory, make_snapshot):
    strokes = [
        [{"x": 0.1, "y": 0.15}, {"x": 0.2, "y": 0.25}],
        [{"x": 0.8, "y": 0.75}, {"x": 0.85, "y": 0.85}],
    ]
    submitted_data = {
        "asset_id": "img-1",
        "annotation_asset_id": "img-1",
        "source_asset_id": "img-1",
        "source_kind": "session",
        "strokes": strokes,
    }
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "我想标两个地方"}),
        event_factory(3, "image.uploaded", {"asset_id": "img-1"}, modality="image"),
        event_factory(4, "component.action", {
            "decision_id": "d-anno",
            "component_id": "C07a",
            "status": "submitted",
            "source_event_ids": ["synthetic-event-2"],
            "data": submitted_data,
        }),
    ])
    current = json.loads(buildLocalContext(make_snapshot(events), 4).for_model()["current_input"]["text"])
    assert current["data"] == submitted_data
    summary = current["annotation_summary"]
    assert summary["stroke_count"] == 2
    assert summary["regions"] == ["左上", "右下"]
    assert "2 处" in summary["note"]
    assert "左上、右下" in summary["note"]


def test_c07m_preserves_photo_id(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "标准台式机"}),
        event_factory(3, "component.action", {
            "decision_id": "d-model",
            "component_id": "C07m",
            "status": "submitted",
            "data": {
                "machine_type": "tabletop",
                "type_title": "标准台式机",
                "model_id": "DLAB-MX-S",
                "model_title": "标准台式涡旋振荡器（正面）",
                "photo_id": "PHOTO-003",
                "confirmed": True,
            },
        }),
    ])
    current = json.loads(buildLocalContext(make_snapshot(events), 3).for_model()["current_input"]["text"])
    assert current["data"]["photo_id"] == "PHOTO-003"
    assert "annotation_summary" not in current
