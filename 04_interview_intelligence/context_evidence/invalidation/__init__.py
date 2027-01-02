"""Synchronous revision/dependency rules, independent of Curator."""
from dataclasses import dataclass, field

from ...contracts.models import ContextError


@dataclass
class RevisionState:
    invalid_event_ids: set[str] = field(default_factory=set)
    invalid_claim_ids: set[str] = field(default_factory=set)
    quarantined_event_ids: set[str] = field(default_factory=set)
    revisions: dict[str, list[str]] = field(default_factory=dict)
    quarantine_all: bool = False

    def blocks(self, event_ids):
        return self.quarantine_all or bool(set(event_ids) & (
            self.invalid_event_ids | self.quarantined_event_ids))


def revision_state(events):
    state = RevisionState()
    known = {e.event_id: e for e in events}
    claim_sources = {}
    for event in events:
        if event.event_type == "claim.proposed":
            claim = event.payload.get("claim", {})
            if not isinstance(claim, dict):
                raise ContextError("Malformed claim proposal")
            if claim.get("evidence_level") == "L3_insight":
                continue
            cid, sources = claim.get("claim_id"), claim.get("evidence_event_ids")
            if (not isinstance(cid, str) or not cid or not isinstance(sources, list)
                    or not sources or not all(isinstance(x, str) and x for x in sources)):
                raise ContextError("Malformed claim source references")
            claim_sources[cid] = sources
    for event in events:
        p = event.payload
        if event.event_type == "claim.reviewed" and p.get("status") == "rejected":
            cid = p.get("claim_id")
            if isinstance(cid, str):
                state.invalid_claim_ids.add(cid)
                state.invalid_event_ids.update(claim_sources.get(cid, []))
        component_revision = event.event_type == "component.action" and p.get("supersedes_event_id")
        if event.event_type not in ("participant.utterance.corrected", "evidence.corrected") and not component_revision:
            continue
        targets = p.get("target_event_ids", [])
        claims = p.get("target_claim_ids", [])
        possible = p.get("possible_event_ids", [])
        if not all(isinstance(xs, list) and all(isinstance(x, str) for x in xs)
                   for xs in (targets, claims, possible)):
            raise ContextError("Malformed correction references")
        targets = list(targets)
        if component_revision:
            targets.append(p["supersedes_event_id"])
        if p.get("correction_of"):
            if not isinstance(p["correction_of"], str):
                raise ContextError("Malformed correction target")
            corr_target = p["correction_of"]
            targets.append(corr_target)
            target_ev = known.get(corr_target)
            if target_ev and target_ev.sequence_no < event.sequence_no:
                for inter in events:
                    if target_ev.sequence_no < inter.sequence_no < event.sequence_no:
                        if inter.event_type in ("assistant.question.approved", "decision.requested", "component.dispatched", "card.shown"):
                            targets.append(inter.event_id)
        for cid in claims:
            if cid not in claim_sources:
                state.quarantine_all = True
            else:
                state.invalid_claim_ids.add(cid)
                targets.extend(claim_sources[cid])
        if p.get("correction_scope") == "unresolved" or not (targets or claims):
            if possible and all(x in known for x in possible):
                state.quarantined_event_ids.update(possible)
            else:
                state.quarantine_all = True
        for target in targets:
            if target not in known or known[target].sequence_no >= event.sequence_no:
                state.quarantine_all = True
                continue
            state.invalid_event_ids.add(target)
            state.revisions.setdefault(target, []).append(event.event_id)
    # Strategies can cite the claim proposal/review event rather than the original
    # utterance. Carry source invalidation through those explicit dependency edges.
    changed = True
    while changed:
        changed = False
        for event in events:
            if event.event_type == "claim.proposed":
                refs = claim_sources.get(event.payload["claim"]["claim_id"], [])
            elif event.event_type == "claim.reviewed":
                refs = claim_sources.get(event.payload.get("claim_id"), [])
            else:
                continue
            for affected in (state.invalid_event_ids, state.quarantined_event_ids):
                if event.event_id not in affected and set(refs) & affected:
                    affected.add(event.event_id)
                    changed = True
    return state
