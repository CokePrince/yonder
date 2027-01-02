import pytest

from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.decision_projection import project_decisions
from interview_intelligence.contracts import ContextError


def requested(event_factory, seq=2, did="synthetic-C06"):
    return event_factory(seq, "decision.requested", {
        "decision_id": did, "trigger_event_ids": [],
        "requested_tool_calls": [{"name": "show_component", "component_id": "C06", "component_version": "synthetic-v1"}],
    }, actor="system")


def test_it02_c06_failed_or_skipped_never_means_completed(events, event_factory, make_snapshot):
    events.append(requested(event_factory))
    events.append(event_factory(3, "tool.receipt", {"decision_id": "synthetic-C06", "status": "failed"}, actor="system"))
    result = buildLocalContext(make_snapshot(events), 3)
    decision = result.model_context.recent_decisions[-1]
    assert decision.outcome == "failed" and not decision.user_followup_event_ids
    assert decision.execution_receipts[-1].status == "failed"
    events[2] = event_factory(3, "tool.receipt", {"decision_id": "synthetic-C06", "status": "rendered"}, actor="system")
    events.append(event_factory(4, "component.action", {"decision_id": "synthetic-C06", "status": "skipped"}))
    assert buildLocalContext(make_snapshot(events), 4).model_context.recent_decisions[-1].outcome == "skipped"


def test_it08_replay_distinguishes_edited_submit_and_shown_skip(events, event_factory, make_snapshot):
    events.extend([
        requested(event_factory),
        event_factory(3, "tool.receipt", {"decision_id": "synthetic-C06", "status": "rendered"}, actor="system"),
        event_factory(4, "component.action", {"decision_id": "synthetic-C06", "status": "edited"}),
        event_factory(5, "component.action", {"decision_id": "synthetic-C06", "status": "submitted"}),
        event_factory(6, "card.shown", {"card_id": "synthetic-card"}, actor="assistant"),
        event_factory(7, "card.selected", {"card_id": "synthetic-card", "control": "skip"}),
    ])
    expected = project_decisions(make_snapshot(events).events)
    assert [r.outcome for r in expected] == ["user_edited_then_submitted", "skipped"]
    assert project_decisions(make_snapshot([*events, *events]).events) == expected


def test_submission_without_successful_render_is_rejected(events, event_factory, make_snapshot):
    events.extend([requested(event_factory), event_factory(3, "component.action", {"decision_id": "synthetic-C06", "status": "submitted"})])
    with pytest.raises(ContextError, match="no rendered"):
        project_decisions(make_snapshot(events).events)


def test_request_never_implies_rendered(events, event_factory, make_snapshot):
    events.append(requested(event_factory))
    assert project_decisions(make_snapshot(events).events)[0].outcome == "requested"


def test_native_dispatch_merges_legacy_exposure_without_inventing_ack(events, event_factory, make_snapshot, local_policy_schema):
    from jsonschema import Draft202012Validator
    request = requested(event_factory)
    request["schema_version"] = "0.3"
    request["payload"]["requested_tool_calls"][0]["tool_call_id"] = "call-1"
    events.extend([
        request,
        event_factory(3, "card.shown", {"card_id": "card-1"}, actor="assistant"),
        {**event_factory(4, "tool.receipt", {
            "decision_id": "synthetic-C06", "tool_call_id": "call-1", "name": "show_component",
            "status": "dispatched", "result": {"card_id": "card-1"},
        }, actor="system"), "schema_version": "0.3"},
    ])
    context = buildLocalContext(make_snapshot(events), 4)
    Draft202012Validator(local_policy_schema).validate(context.for_model())
    records = context.model_context.recent_decisions
    assert len(records) == 1
    assert [r.status for r in records[0].execution_receipts] == ["requested", "exposed", "dispatched"]
    assert records[0].execution_receipts[-1].tool_call_id == "call-1"
    events.append(event_factory(5, "card.selected", {"card_id": "card-1", "choice": "原话"}))
    record = project_decisions(make_snapshot(events).events)[0]
    assert record.outcome == "submitted"
    assert record.user_followup_event_ids == ["synthetic-event-5"]


def test_native_receipt_must_match_requested_call(events, event_factory, make_snapshot):
    request = requested(event_factory)
    request["payload"]["requested_tool_calls"][0]["tool_call_id"] = "call-1"
    events.extend([request, event_factory(3, "tool.receipt", {
        "decision_id": "synthetic-C06", "tool_call_id": "other-call", "name": "show_component", "status": "succeeded",
    }, actor="system")])
    with pytest.raises(ContextError, match="matching requested call"):
        project_decisions(make_snapshot(events).events)


def test_late_user_submit_after_failure_cannot_become_success(events, event_factory, make_snapshot):
    events.extend([
        requested(event_factory),
        event_factory(3, "tool.receipt", {"decision_id": "synthetic-C06", "status": "rendered"}, actor="system"),
        event_factory(4, "tool.receipt", {"decision_id": "synthetic-C06", "status": "failed"}, actor="system"),
        event_factory(5, "component.action", {"decision_id": "synthetic-C06", "status": "submitted"}),
    ])
    with pytest.raises(ContextError, match="no rendered"):
        project_decisions(make_snapshot(events).events)


def test_proxy_submission_requires_matching_utterance_and_real_receipt(events, event_factory, make_snapshot):
    events.extend([
        requested(event_factory),
        event_factory(3, "tool.receipt", {"decision_id": "synthetic-C06", "status": "dispatched"}, actor="system"),
        event_factory(4, "participant.utterance.final", {"text": "save this"}, modality="voice"),
        event_factory(5, "decision.requested", {"decision_id": "proxy", "trigger_event_ids": ["synthetic-event-4"],
            "requested_tool_calls": [{"name": "submit_component", "tool_call_id": "call"}]}, actor="assistant"),
        event_factory(6, "component.action", {"decision_id": "synthetic-C06", "component_instance_id": "i",
            "component_id": "C12", "status": "submitted", "source_event_id": "synthetic-event-4",
            "input_modality": "voice", "data": {"summary": "summary"}}),
        event_factory(7, "tool.receipt", {"decision_id": "proxy", "tool_call_id": "call", "name": "submit_component",
            "status": "succeeded", "result": {"event_id": "synthetic-event-6", "component_instance_id": "i"}}, actor="system"),
    ])
    snapshot = make_snapshot(events)
    envelope = buildLocalContext(snapshot, 6)
    assert not envelope.metadata.degraded
    original = envelope.model_context.recent_decisions[0]
    assert original.outcome == "submitted"
    assert "rendered" not in [r.status for r in original.execution_receipts]
    for change in ("missing_receipt", "wrong_source", "wrong_modality", "wrong_action", "failed"):
        altered = [dict(row, payload=dict(row["payload"])) for row in events]
        if change == "missing_receipt":
            altered.pop()
        elif change == "wrong_source":
            altered[5]["payload"]["source_event_id"] = "synthetic-event-1"
        elif change == "wrong_modality":
            altered[5]["payload"]["input_modality"] = "text"
        elif change == "wrong_action":
            altered[6]["payload"]["result"] = {"event_id": "other", "component_instance_id": "i"}
        else:
            altered[6]["payload"]["status"] = "failed"
        snapshot = make_snapshot(altered)
        assert buildLocalContext(snapshot, 6).metadata.degraded, change
