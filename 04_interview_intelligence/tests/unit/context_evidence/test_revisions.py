import pytest

from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail
from interview_intelligence.context_evidence.ledger import project_ledger
from interview_intelligence.context_evidence.strategy import StaleStrategy, validate_strategy_candidate
from interview_intelligence.contracts import ContextError, EvidenceUnavailable, SafetyError


def test_it03_correction_immediately_invalidates_claim_and_strategy(claim_events, event_factory, make_snapshot, candidate):
    before = make_snapshot(claim_events)
    assert buildLocalContext(before, 3, strategy_candidate=candidate).model_context.strategy
    claim_events.append(event_factory(4, "participant.utterance.corrected", {
        "text": "移动的是试管架，机器没动。", "correction_of": "synthetic-event-2",
    }))
    after = make_snapshot(claim_events)
    view = buildLocalContext(after, 4, strategy_candidate=candidate).model_context
    assert not view.effective_evidence and view.strategy is None
    assert view.current_input.supersedes_event_id == "synthetic-event-2"
    assert view.recent_dialogue[0].superseded
    claim = project_ledger(after.events)[0]
    assert claim["status"] == "superseded" and claim["revision_event_ids"] == ["synthetic-event-4"]
    # Even a historical read cannot resurrect the known-invalid derived proposition.
    assert not buildLocalContext(after, 3).model_context.effective_evidence
    assert claim_events[1]["payload"]["text"] == "机器移动了。"


def test_unresolved_correction_quarantines_before_any_worker(claim_events, event_factory, make_snapshot, candidate):
    claim_events.append(event_factory(4, "participant.utterance.corrected", {
        "text": "刚才那部分不对。", "correction_scope": "unresolved",
    }))
    result = buildLocalContext(make_snapshot(claim_events), 4, strategy_candidate=candidate)
    assert not result.model_context.effective_evidence and result.model_context.strategy is None
    assert any("中性" in w for w in result.model_context.context_warnings)


def test_it04_late_candidate_rejected_but_unrelated_new_event_preserves_strategy(claim_events, event_factory, make_snapshot, candidate):
    claim_events.append(event_factory(4, "participant.utterance.final", {"text": "按钮很方便。"}))
    assert validate_strategy_candidate(candidate, make_snapshot(claim_events)).based_on_event_seq == 2
    newer = {**candidate, "based_on_event_seq": 4, "depends_on_event_ids": ["synthetic-event-4"]}
    with pytest.raises(StaleStrategy, match="Older"):
        validate_strategy_candidate(candidate, make_snapshot(claim_events), current_candidate=newer)
    claim_events.append(event_factory(5, "participant.utterance.corrected", {
        "text": "机器没动。", "correction_of": "synthetic-event-2",
    }))
    with pytest.raises(StaleStrategy, match="revised"):
        validate_strategy_candidate(candidate, make_snapshot(claim_events))
    assert validate_strategy_candidate(newer, make_snapshot(claim_events))


def test_correction_invalidates_strategy_citing_claim_proposal(claim_events, event_factory, make_snapshot, candidate):
    candidate = {**candidate, "based_on_event_seq": 3, "depends_on_event_ids": ["synthetic-event-3"]}
    claim_events.append(event_factory(4, "participant.utterance.corrected", {
        "text": "机器没动。", "correction_of": "synthetic-event-2",
    }))
    with pytest.raises(StaleStrategy, match="revised"):
        validate_strategy_candidate(candidate, make_snapshot(claim_events))


def test_strategy_identity_snapshot_and_references_checked(claim_events, make_snapshot, candidate):
    snapshot = make_snapshot(claim_events)
    for changes in ({"session_id": "other"}, {"based_on_event_seq": 9},
                    {"depends_on_event_ids": ["missing"]},
                    {"depends_on_event_ids": ["synthetic-event-3"]}):
        with pytest.raises(StaleStrategy):
            validate_strategy_candidate({**candidate, **changes}, snapshot)


def test_user_confirmation_of_l2_never_upgrades_to_l1(claim_events, event_factory, make_snapshot):
    claim_events[-1]["payload"]["claim"]["evidence_level"] = "L2_hypothesis"
    claim_events.append(event_factory(4, "claim.reviewed", {"claim_id": "synthetic-claim", "status": "confirmed"}))
    claim = buildLocalContext(make_snapshot(claim_events), 4).model_context.effective_evidence[0]
    assert claim["level"] == "L2" and claim["evidence_role"] == "unverified_hypothesis"
    assert claim["confirmation_scope"] == "faithful_to_participant_intent_only"


def test_rejection_cannot_be_undone_by_late_confirm(claim_events, event_factory, make_snapshot, candidate):
    for seq, status in [(4, "rejected"), (5, "confirmed")]:
        claim_events.append(event_factory(seq, "claim.reviewed", {"claim_id": "synthetic-claim", "status": status}))
    assert not buildLocalContext(make_snapshot(claim_events), 5, strategy_candidate=candidate).model_context.effective_evidence


def test_it07_query_requires_current_tool_authorization_and_session_scope(claim_events, make_snapshot):
    snapshot = make_snapshot(claim_events)
    detail = fetch_evidence_detail(snapshot, claim_id="synthetic-claim")
    assert detail["source_event_ids"] == ["synthetic-event-2"]
    with pytest.raises(EvidenceUnavailable):
        fetch_evidence_detail(snapshot, event_id="another-session-event")
    with pytest.raises(ContextError, match="Exactly one"):
        fetch_evidence_detail(snapshot, event_id="synthetic-event-2", claim_id="synthetic-claim")
    no_tools = snapshot.model_copy(update={"safety": snapshot.safety.model_copy(update={"available_tools": ()})})
    with pytest.raises(SafetyError):
        fetch_evidence_detail(no_tools, event_id="synthetic-event-2")


def test_replanned_strategy_survives_01_after_resolved_correction(events, event_factory, make_snapshot, candidate, monkeypatch):
    import sys
    from pathlib import Path
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[4] / "01_local_policy" / "src"))
    from local_policy import prepare_context

    events.append(event_factory(2, "participant.utterance.final", {"text": "旧描述"}))
    events.append(event_factory(3, "participant.utterance.corrected", {"text": "新描述", "correction_of": "synthetic-event-2"}))
    new_candidate = {**candidate, "based_on_event_seq": 3, "depends_on_event_ids": ["synthetic-event-3"]}
    view = buildLocalContext(make_snapshot(events), 3, strategy_candidate=new_candidate).for_model()
    assert view["derived_context_status"] == "validated" and view["context_warnings"]
    assert prepare_context(view)["strategy"] is not None
    events.append(event_factory(4, "participant.utterance.corrected", {"text": "不明确的更正", "correction_scope": "unresolved"}))
    uncertain = buildLocalContext(make_snapshot(events), 4, strategy_candidate=new_candidate).for_model()
    assert uncertain["derived_context_status"] == "quarantined"
    assert prepare_context(uncertain)["strategy"] is None
    view["effective_evidence"] = [{"level": "L1", "status": "confirmed", "text": "无来源"}]
    assert prepare_context(view)["strategy"] is None
