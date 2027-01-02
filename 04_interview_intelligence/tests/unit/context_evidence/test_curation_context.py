"""Published curation is optional, sourced, and rechecked on every read."""
import pytest
from jsonschema import Draft202012Validator

from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.curator import validate_curator_candidate
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail
from interview_intelligence.contracts import ContextError, EvidenceUnavailable


def curation(claims, *, through=3, session_id="synthetic-session"):
    return {"session_id": session_id, "based_on_event_seq": through,
            "candidate_claims": claims, "curator_version": "synthetic-curator"}


def claim(cid, source, *, level="L1", status="proposed"):
    return {"claim_id": cid, "text": "合成候选：" + cid, "level": level,
            "status": status, "source_event_ids": [source]}


def test_curated_candidates_enter_01_view_without_model_confirmation(events, event_factory, make_snapshot, local_policy_schema):
    events.extend([event_factory(2, "participant.utterance.final", {"text": "按钮顺手"}),
                   event_factory(3, "participant.utterance.final", {"text": "可能与位置有关"})])
    candidate = curation([claim("fact", "synthetic-event-2", status="confirmed"),
                          claim("guess", "synthetic-event-3", level="L2")])
    view = buildLocalContext(make_snapshot(events), 3, curator_candidate=candidate).for_model()
    Draft202012Validator(local_policy_schema).validate(view)
    evidence = view["effective_evidence"]
    assert [c["claim_id"] for c in evidence] == ["curator:fact", "curator:guess"]
    assert all(c["status"] == "proposed" and c["locator"] for c in evidence)
    assert [c["evidence_role"] for c in evidence] == ["unconfirmed_candidate", "unverified_hypothesis"]
    assert not buildLocalContext(make_snapshot(events), 2, curator_candidate=candidate).model_context.effective_evidence


def test_curated_claims_recheck_corrections_and_detail_access(events, event_factory, make_snapshot):
    events.extend([event_factory(2, "participant.utterance.final", {"text": "机器移动了"}),
                   event_factory(3, "participant.utterance.final", {"text": "按钮顺手"})])
    candidate = curation([claim("old", "synthetic-event-2"), claim("unrelated", "synthetic-event-3")])
    detail = fetch_evidence_detail(make_snapshot(events), claim_id="curator:old", curator_candidate=candidate)
    assert detail["historical"] is False and detail["status"] == "proposed"
    events.append(event_factory(4, "participant.utterance.corrected",
                               {"text": "移动的是试管架", "correction_of": "synthetic-event-2"}))
    snapshot = make_snapshot(events)
    # Latest correction applies even when requesting an older N.
    evidence = buildLocalContext(snapshot, 3, curator_candidate=candidate).model_context.effective_evidence
    assert [c["claim_id"] for c in evidence] == ["curator:unrelated"]
    with pytest.raises(EvidenceUnavailable):
        fetch_evidence_detail(snapshot, claim_id="curator:old", curator_candidate=candidate)
    events.append(event_factory(5, "participant.utterance.corrected",
                               {"text": "前面还有不准确的", "correction_scope": "unresolved"}))
    assert not buildLocalContext(make_snapshot(events), 5, curator_candidate=candidate).model_context.effective_evidence


def test_curated_media_and_cross_session_candidates_never_leak(events, event_factory, make_snapshot):
    events.extend([event_factory(2, "image.reference", {"asset_id": "private-image"}, modality="image"),
                   event_factory(3, "participant.utterance.final", {"text": "其他原话"})])
    candidate = curation([claim("image-detail", "synthetic-event-2")])
    assert buildLocalContext(make_snapshot(events), 3, curator_candidate=candidate).model_context.effective_evidence
    events.append(event_factory(4, "consent.recorded", {"accepted": True, "third_party_model": True, "image_upload": False}))
    snapshot = make_snapshot(events)
    assert not buildLocalContext(snapshot, 3, curator_candidate=candidate).model_context.effective_evidence
    with pytest.raises(EvidenceUnavailable):
        fetch_evidence_detail(snapshot, claim_id="curator:image-detail", curator_candidate=candidate)
    wrong = curation([claim("private-other-session", "synthetic-event-3")], session_id="other-session")
    assert not buildLocalContext(snapshot, 4, curator_candidate=wrong).model_context.effective_evidence


@pytest.mark.parametrize("status,review", [("rendered", None), ("skipped", None), ("submitted", "rejected")])
def test_curator_cannot_promote_ack_skip_or_rejection_to_l1(events, event_factory, make_snapshot, status, review):
    events.append(event_factory(2, "participant.utterance.final", {"text": "原话"}))
    events.append(event_factory(3, "component.action", {"decision_id": "d", "status": status,
                                                       "data": {"review_status": review} if review else {}}))
    with pytest.raises(ContextError, match="substantive participant submission"):
        validate_curator_candidate(curation([claim("bad", "synthetic-event-3")]), make_snapshot(events))
