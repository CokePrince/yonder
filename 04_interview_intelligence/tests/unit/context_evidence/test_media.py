import json

import pytest

from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail
from interview_intelligence.contracts import EvidenceUnavailable


def test_it06_media_withdrawal_hides_locator_description_and_claim(events, event_factory, make_snapshot):
    events.append(event_factory(2, "image.reference", {
        "asset_id": "synthetic-private-asset", "description": "PRIVATE-MEDIA-DESCRIPTION",
        "x": 0.2, "y": 0.3, "path": "PRIVATE-STORAGE-PATH",
    }, modality="image"))
    allowed = buildLocalContext(make_snapshot(events), 2).for_model()
    assert "synthetic-private-asset" in json.dumps(allowed)
    assert "PRIVATE-STORAGE-PATH" not in json.dumps(allowed)
    events.append(event_factory(3, "claim.proposed", {"claim": {
        "claim_id": "synthetic-media-claim", "session_id": "synthetic-session",
        "text": "PRIVATE-MEDIA-CLAIM", "evidence_level": "L2_hypothesis",
        "claim_origin": "participant_report", "claim_status": "proposed",
        "evidence_event_ids": ["synthetic-event-2"],
    }}, actor="system"))
    events.append(event_factory(4, "consent.recorded", {
        "accepted": True, "third_party_model": True, "image_upload": False,
    }))
    snapshot = make_snapshot(events)
    view = buildLocalContext(snapshot, 2).for_model()
    assert "synthetic-private-asset" not in json.dumps(view)
    assert "PRIVATE-MEDIA-DESCRIPTION" not in json.dumps(view)
    assert "PRIVATE-MEDIA-CLAIM" not in json.dumps(buildLocalContext(snapshot, 4).for_model())
    with pytest.raises(EvidenceUnavailable):
        fetch_evidence_detail(snapshot, event_id="synthetic-event-2")


def test_media_revocation_applies_to_transitive_hypothesis_sources(events, event_factory, make_snapshot):
    events.append(event_factory(2, "image.reference", {"asset_id": "private-asset"}, modality="image"))
    for seq, source in [(3, "synthetic-event-2"), (4, "synthetic-event-3")]:
        events.append(event_factory(seq, "claim.proposed", {"claim": {
            "claim_id": f"synthetic-claim-{seq}", "session_id": "synthetic-session",
            "text": f"PRIVATE-MEDIA-INFERENCE-{seq}", "evidence_level": "L2_hypothesis",
            "claim_origin": "researcher_interpretation", "claim_status": "proposed",
            "evidence_event_ids": [source],
        }}, actor="system"))
    events.append(event_factory(5, "consent.recorded", {
        "accepted": True, "third_party_model": True, "image_upload": False,
    }))
    snapshot = make_snapshot(events)
    assert not buildLocalContext(snapshot, 5).model_context.effective_evidence
    with pytest.raises(EvidenceUnavailable):
        fetch_evidence_detail(snapshot, claim_id="synthetic-claim-4")


def test_deleted_media_never_reappears_in_old_context(events, event_factory, make_snapshot):
    events.append(event_factory(2, "image.reference", {"asset_id": "private-asset", "description": "PRIVATE-DESCRIPTION"}, modality="image"))
    events.append(event_factory(3, "image.reference", {"asset_id": "private-asset", "deleted": True}, actor="system", modality="image"))
    assert "PRIVATE-DESCRIPTION" not in json.dumps(buildLocalContext(make_snapshot(events), 2).for_model())
