"""Read-through projection of legacy 02 claim events; no second L0 or database."""
from ...contracts.models import ContextError
from ..invalidation import revision_state


def project_ledger(events):
    revisions = revision_state(events)
    by_id = {e.event_id: e for e in events}
    claims = {}
    for event in events:
        p = event.payload
        if event.event_type == "claim.proposed":
            c = p.get("claim")
            if not isinstance(c, dict):
                raise ContextError("Malformed claim proposal")
            if c.get("evidence_level") == "L3_insight":
                continue
            cid, sources = c.get("claim_id"), c.get("evidence_event_ids")
            if (not isinstance(cid, str) or not cid or cid in claims
                    or c.get("session_id") != event.session_id
                    or not isinstance(c.get("text"), str)
                    or not isinstance(sources, list) or not sources
                    or not all(isinstance(s, str) and s in by_id and
                               by_id[s].sequence_no < event.sequence_no and
                               by_id[s].event_type != "participant.utterance.partial" for s in sources)):
                raise ContextError("Claim identity or provenance is invalid")
            level = {"L1_supported_claim": "L1", "L2_hypothesis": "L2"}.get(c.get("evidence_level"))
            if not level:
                continue  # L3 is researcher-owned and never becomes an 01 fact.
            if level == "L1" and (c.get("claim_origin") != "participant_report" or any(
                by_id[s].actor != "participant" or by_id[s].event_type not in (
                    "participant.utterance.final", "participant.utterance.corrected", "card.selected", "image.reference"
                ) for s in sources
            )):
                raise ContextError("L1 requires participant provenance")
            status = c.get("claim_status")
            if status not in ("proposed", "confirmed", "rejected", "uncertain"):
                raise ContextError("Unknown claim status")
            claims[cid] = {
                "claim_id": cid, "text": c["text"], "level": level,
                "status": status, "source_event_ids": list(dict.fromkeys(sources)),
                "locator": [{"event_id": s, "modality": by_id[s].modality} for s in dict.fromkeys(sources)],
                "source_type": "SESSION_EVIDENCE", "review_event_ids": [],
                "revision_event_ids": [],
            }
        elif event.event_type == "claim.reviewed" and p.get("claim_id") in claims:
            claim = claims[p["claim_id"]]
            if p.get("status") not in ("confirmed", "rejected", "uncertain"):
                raise ContextError("Unknown claim review status")
            # A review cannot silently rewrite a proposition or its provenance.
            if p.get("text") is not None and p["text"] != claim["text"]:
                raise ContextError("Claim edit requires a source correction")
            claim["status"] = p["status"]
            claim["review_event_ids"].append(event.event_id)
    for claim in claims.values():
        sources = claim["source_event_ids"]
        claim["revision_event_ids"] = list(dict.fromkeys(
            revision for source in sources for revision in revisions.revisions.get(source, [])))
        if claim["claim_id"] in revisions.invalid_claim_ids:
            claim["status"] = "rejected"
        elif set(sources) & revisions.invalid_event_ids:
            claim["status"] = "superseded"
        claim["quarantined"] = revisions.quarantine_all or bool(
            set(sources) & revisions.quarantined_event_ids)
        claim["evidence_role"] = (
            "unverified_hypothesis" if claim["level"] == "L2" else
            "participant_report" if claim["status"] == "confirmed" else "unconfirmed_candidate")
        claim["confirmation_scope"] = "faithful_to_participant_intent_only"
    return list(claims.values())
