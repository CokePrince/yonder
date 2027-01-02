"""Read-only detail handler, invoked only through 02's authorized tool path."""
from ..contracts.models import ContextError, EvidenceUnavailable, require_access
from .context_builder import media_allowed, render_event
from .ledger import project_ledger


def fetch_evidence_detail(snapshot, *, event_id=None, claim_id=None, external_model=True, curator_candidate=None):
    require_access(snapshot, external_model=external_model, tool="fetch_evidence_detail")
    if (event_id is None) == (claim_id is None):
        raise ContextError("Exactly one evidence identifier is required")
    ref = event_id if event_id is not None else claim_id
    if not isinstance(ref, str) or not ref:
        raise ContextError("Invalid evidence identifier")
    if event_id is not None:
        event = next((e for e in snapshot.events if e.event_id == event_id), None)
        if event is None or not media_allowed(event, snapshot):
            raise EvidenceUnavailable("Evidence is not available in this session")
        # Unknown/system/claim events must not expose arbitrary nested raw payloads.
        return {"event_id": event.event_id, "text": render_event(event, snapshot), "historical": True}
    claim = next((c for c in project_ledger(snapshot.events) if c["claim_id"] == claim_id), None)
    if claim is None and curator_candidate is not None:
        from .curator.curator import project_curated_claims
        claim = next((c for c in project_curated_claims(snapshot, curator_candidate,
                      external_model=external_model) if c["claim_id"] == claim_id), None)
    if claim is None or any(not media_allowed(next(e for e in snapshot.events if e.event_id == s), snapshot)
                            for s in claim["source_event_ids"]):
        raise EvidenceUnavailable("Evidence is not available in this session")
    return {**claim, "historical": claim["status"] in ("rejected", "superseded") or claim["quarantined"]}
