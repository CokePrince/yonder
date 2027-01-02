"""Stateless LLM evidence curation; 05 alone validates and stores candidate claims."""
from dataclasses import dataclass
import json
from pathlib import Path
import time

from ...contracts.knowledge import knowledge_profile
from ...contracts.models import (
    CandidateClaim, ConflictRef, ContextError, CuratorCandidate, TopicSummary,
    checked, require_access,
)
from ..context_builder import is_recording_chunk, media_allowed, render_event, component_data
from ..invalidation import revision_state
from ..ledger import project_ledger

CURATOR_VERSION = "evidence-curator-0.2"


class StaleCurator(ContextError):
    pass


@dataclass(frozen=True)
class CuratorRun:
    candidate: CuratorCandidate
    metadata: dict


def validate_curator_candidate(candidate, snapshot, *, current_candidate=None, external_model=True):
    require_access(snapshot, external_model=external_model)
    candidate = checked(CuratorCandidate, candidate)
    events = {e.event_id: e for e in snapshot.events}

    if candidate.session_id != snapshot.session_id:
        raise StaleCurator("Curator session mismatch")
    if candidate.based_on_event_seq not in {e.sequence_no for e in snapshot.events}:
        raise StaleCurator("Curator snapshot is not committed")

    claim_sources = []
    for claim in candidate.candidate_claims:
        claim_sources.extend(claim.source_event_ids)
    claim_and_topic_sources = list(dict.fromkeys(
        claim_sources +
        [ref for t in candidate.topic_summaries for ref in t.source_event_ids]
    ))
    all_sources = list(dict.fromkeys(
        claim_and_topic_sources +
        [ref for c in candidate.conflicts for ref in c.source_event_ids]
    ))

    # 1. 来源存在 & 2. sequence_no 顺序
    for ref in all_sources:
        if ref not in events:
            raise ContextError(f"Curator source event '{ref}' does not exist")
        e = events[ref]
        if e.sequence_no > candidate.based_on_event_seq:
            raise ContextError(f"Curator source event '{ref}' is outside snapshot range")
        if e.event_type == "participant.utterance.partial":
            raise ContextError("Curator cannot cite partial utterance")
        if not media_allowed(e, snapshot):
            raise StaleCurator("Curator source media is no longer authorized")

    # 3. 候选命题无更正失效 (revisions / quarantine)
    # 候选命题 (claims) 不得依赖已被更正或隔离的失效事件；主题摘要与冲突引用可记录讨论过的话题与前后矛盾
    if revision_state(snapshot.events).blocks(claim_sources):
        raise StaleCurator("Curator dependencies were revised or quarantined")

    # 4. L1 参与者来源 (L1 participant provenance)
    for claim in candidate.candidate_claims:
        if claim.level in ("L1", "L1_supported_claim"):
            for ref in claim.source_event_ids:
                e = events[ref]
                if e.actor != "participant":
                    raise ContextError(f"L1 requires participant provenance, but '{ref}' actor is '{e.actor}'")
                if e.event_type not in (
                    "participant.utterance.final",
                    "participant.utterance.corrected",
                    "card.selected",
                    "image.reference",
                    "component.action",
                ):
                    raise ContextError(f"L1 requires participant event type, but '{ref}' is '{e.event_type}'")
                if e.event_type == "component.action" and (
                    e.payload.get("status") != "submitted"
                    or e.payload.get("data", {}).get("review_status") == "rejected"
                ):
                    raise ContextError("L1 requires a substantive participant submission")
                if e.event_type == "card.selected" and (
                    e.payload.get("control") or e.payload.get("choice") in ("skip", "跳过")
                ):
                    raise ContextError("L1 cannot use a skipped card as factual evidence")

    if current_candidate is not None:
        current = checked(CuratorCandidate, current_candidate)
        if current.session_id != snapshot.session_id:
            raise StaleCurator("Current curator session mismatch")
        if current.based_on_event_seq > candidate.based_on_event_seq:
            raise StaleCurator("Older curation cannot replace a newer publication")
        if current.based_on_event_seq == candidate.based_on_event_seq and current != candidate:
            raise StaleCurator("Conflicting curation for the same snapshot")

    return candidate


def _curator_claim_id(raw_id):
    cleaned = raw_id
    while cleaned.startswith("curator:"):
        cleaned = cleaned[len("curator:"):]
    return "curator:" + (cleaned or raw_id)


def project_curated_claims(snapshot, candidate, *, through_event_seq=None, external_model=True):
    """Read-only unconfirmed candidates; legacy L0 claim IDs remain authoritative."""
    if candidate is None:
        return []
    if isinstance(candidate, list):
        claims = {}
        for publication in candidate:
            try:
                for claim in project_curated_claims(snapshot, publication, through_event_seq=through_event_seq, external_model=external_model):
                    claims[claim["claim_id"]] = claim
            except StaleCurator:
                continue
        return list(claims.values())
    candidate = checked(CuratorCandidate, candidate)
    through = snapshot.head if through_event_seq is None else through_event_seq
    # Check publication identity/range once; validate each claim independently so
    # a correction only removes the claims that depend on its source.
    empty = candidate.model_copy(update={"candidate_claims": [], "topic_summaries": [], "conflicts": []})
    validate_curator_candidate(empty, snapshot, external_model=external_model)
    if candidate.based_on_event_seq > through:
        return []
    events = {e.event_id: e for e in snapshot.events}
    revisions = revision_state(snapshot.events)
    claims = []
    for claim in candidate.candidate_claims:
        claim_id = _curator_claim_id(claim.claim_id)
        if claim_id in revisions.invalid_claim_ids:
            continue
        try:
            validate_curator_candidate(empty.model_copy(update={"candidate_claims": [claim]}),
                                      snapshot, external_model=external_model)
        except StaleCurator:
            continue
        claims.append({
            **claim.model_dump(include={"unit_key", "incident_id", "topic_ids", "unresolved_critical_ambiguity", "unresolved_conflict", "source_quote", "ambiguity_reason", "context_note"}),
            "claim_id": claim_id, "text": claim.text, "level": claim.level,
            "status": "proposed", "source_event_ids": list(claim.source_event_ids),
            "locator": [{"event_id": ref, "modality": events[ref].modality}
                        for ref in claim.source_event_ids],
            "source_type": "SESSION_EVIDENCE", "review_event_ids": [],
            "revision_event_ids": [], "quarantined": False,
            "evidence_role": "unverified_hypothesis" if claim.level == "L2" else "unconfirmed_candidate",
            "confirmation_scope": "faithful_to_participant_intent_only",
        })
    statuses = {c["claim_id"]: c for c in project_curator_history(snapshot, [candidate.model_dump()])}
    for claim in claims:
        projected = statuses[claim["claim_id"]]
        claim.update({key: projected[key] for key in ("status", "review_event_ids", "revision_event_ids", "quarantined", "evidence_role", "unresolved_critical_ambiguity", "ambiguity_reason")})
        claim['unresolved_conflict'] = projected['unresolved_conflict']
    return [c for c in claims if c["status"] != "rejected" and not c["quarantined"]]


def project_curator_history(snapshot, publications):
    """Project published candidates and L0 reviews/corrections without writing a second ledger."""
    events = {e.event_id: e for e in snapshot.events}
    revisions = revision_state(snapshot.events)
    claims = {}
    conflict_seq = {}
    for publication in publications:
        candidate = checked(CuratorCandidate, publication)
        if candidate.session_id != snapshot.session_id or candidate.based_on_event_seq > snapshot.head:
            continue
        for item in candidate.candidate_claims:
            cid = _curator_claim_id(item.claim_id)
            if any(ref not in events for ref in item.source_event_ids):
                continue
            if any(not media_allowed(events[ref], snapshot) for ref in item.source_event_ids):
                continue
            claims[cid] = {"claim_id": cid, "text": item.text, "level": item.level,
                **item.model_dump(include={"unit_key", "incident_id", "topic_ids", "unresolved_critical_ambiguity", "unresolved_conflict", "source_quote", "ambiguity_reason", "context_note"}),
                "status": "proposed", "source_event_ids": list(item.source_event_ids),
                "locator": [{"event_id": ref, "modality": events[ref].modality} for ref in item.source_event_ids],
                "source_type": "SESSION_EVIDENCE", "review_event_ids": [], "revision_event_ids": [],
                "curator_version": candidate.curator_version, "based_on_event_seq": candidate.based_on_event_seq,
                "model_claim_id": item.model_claim_id or item.claim_id}
            # Respect explicit conflict.claim_ids when provided; only fall back to
            # source_event_ids overlap when a ConflictRef does not name specific claims.
            matched_conflict = False
            for conflict in candidate.conflicts:
                if conflict.claim_ids:
                    if item.claim_id in conflict.claim_ids or cid in conflict.claim_ids:
                        matched_conflict = True
                        break
                elif set(item.source_event_ids) & set(conflict.source_event_ids):
                    matched_conflict = True
                    break
            if matched_conflict:
                claims[cid]["unresolved_conflict"] = True
            if claims[cid]["unresolved_conflict"]:
                conflict_seq[cid] = max(conflict_seq.get(cid, 0), candidate.based_on_event_seq)
            elif candidate.based_on_event_seq > conflict_seq.get(cid, 0):
                conflict_seq.pop(cid, None)
    for event in snapshot.events:
        if event.event_type == "claim.reviewed" and event.payload.get("claim_id") in claims:
            cid = event.payload["claim_id"]
            claim = claims[cid]
            claim["status"] = event.payload["status"]
            claim["review_event_ids"].append(event.event_id)
            if event.payload["status"] == "confirmed":
                claim["unresolved_critical_ambiguity"] = False
                claim["ambiguity_reason"] = None
                if event.sequence_no >= conflict_seq.get(cid, 0):
                    claim["unresolved_conflict"] = False
    for claim in claims.values():
        sources = claim["source_event_ids"]
        claim["revision_event_ids"] = list(dict.fromkeys(
            revision for source in sources for revision in revisions.revisions.get(source, [])))
        if claim["claim_id"] in revisions.invalid_claim_ids or set(sources) & revisions.invalid_event_ids:
            claim["status"] = "rejected"
        claim["quarantined"] = revisions.quarantine_all or bool(set(sources) & revisions.quarantined_event_ids)
        claim["evidence_role"] = ("unverified_hypothesis" if claim["level"] == "L2" else
            "participant_report" if claim["status"] == "confirmed" else "unconfirmed_candidate")
        claim["confirmation_scope"] = "faithful_to_participant_intent_only"
    return list(claims.values())


def curator_input(snapshot, *, since_event_seq=0, retrieval_client=None):
    """Keep events in order; omit storage paths; include current claims and knowledge."""
    revisions = revision_state(snapshot.events)
    timeline = []
    for event in snapshot.events:
        if event.sequence_no <= since_event_seq or is_recording_chunk(event):
            continue
        item = {
            "event_id": event.event_id,
            "sequence_no": event.sequence_no,
            "event_type": event.event_type,
            "actor": event.actor,
            "modality": event.modality,
            "text": render_event(event, snapshot),
            "superseded": event.event_id in revisions.invalid_event_ids,
        }
        p = event.payload
        keys = {
            "decision.requested": ("decision_id", "trigger_event_ids", "requested_tool_calls", "control"),
            "tool.receipt": ("decision_id", "tool_call_id", "name", "status"),
            "participant.utterance.corrected": ("correction_of", "target_event_ids", "target_claim_ids", "correction_scope"),
            "claim.reviewed": ("claim_id", "status"),
            "card.selected": ("card_id", "choice"),
            "component.action": ("component_instance_id", "component_id", "status", "candidate_claim_id", "source_event_ids", "supersedes_event_id"),
        }.get(event.event_type, ())
        item.update({k: p[k] for k in keys if k in p})
        if event.event_type == "component.action":
            item["data"] = component_data(event, snapshot)
        timeline.append(item)

    current_claims = []
    try:
        current_claims = [
            {
                "claim_id": c["claim_id"],
                "text": c["text"],
                "level": c["level"],
                "status": c["status"],
                "source_event_ids": c["source_event_ids"],
            }
            for c in project_ledger(snapshot.events)
            if not c.get("quarantined") and c["status"] in ("proposed", "confirmed", "uncertain")
        ]
    except Exception:
        pass

    knowledge = []
    if retrieval_client is not None:
        query = " ".join(e.payload.get("text", "") for e in snapshot.events
                         if e.event_type in ("participant.utterance.final", "participant.utterance.corrected"))
        try:
            knowledge = retrieval_client.retrieve(query, purpose="research", limit=3)
        except Exception:
            pass

    return {
        "session_id": snapshot.session_id,
        "based_on_event_seq": snapshot.head,
        "since_event_seq": since_event_seq,
        "curator_version": CURATOR_VERSION,
        "timeline": timeline,
        "current_claims": current_claims,
        "published_claims": snapshot.evidence_context,
        "domain_knowledge": knowledge,
        "study_context": snapshot.study_context,
        "knowledge_profile": knowledge_profile(retrieval_client),
    }


class EvidenceCurator:
    def __init__(self, model, transport, *, retrieval_client=None, external_model=True):
        self.model, self.transport = model, transport
        self.retrieval_client, self.external_model = retrieval_client, external_model

    def curate(self, snapshot, *, since_event_seq=0):
        return self.curate_with_metadata(snapshot, since_event_seq=since_event_seq).candidate

    def curate_with_metadata(self, snapshot, *, since_event_seq=0):
        require_access(snapshot, external_model=self.external_model)
        start = time.monotonic()
        prompt_path = Path(__file__).resolve().parent / "prompts" / "system.txt"
        prompt = prompt_path.read_text(encoding="utf-8")
        request = {
            "model": self.model,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "snapshot": curator_input(
                                snapshot,
                                since_event_seq=since_event_seq,
                                retrieval_client=self.retrieval_client,
                            ),
                            "output_schema": CuratorCandidate.model_json_schema(),
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
        }
        raw = self.transport(request)
        try:
            choice = raw["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError("Model finish_reason is not stop")
            candidate_raw = json.loads(choice["message"]["content"])
        except (KeyError, IndexError, TypeError, ValueError) as err:
            raise ContextError(f"Curator response is not a complete JSON candidate: {err}") from None
        candidate = validate_curator_candidate(candidate_raw, snapshot, external_model=self.external_model)
        if candidate.based_on_event_seq != snapshot.head or candidate.curator_version != CURATOR_VERSION:
            raise ContextError("Curator candidate metadata does not match its input")
        usage = raw.get("usage", {})
        return CuratorRun(
            candidate,
            {
                "model": raw.get("model", self.model),
                "curator_version": CURATOR_VERSION,
                "elapsed_ms": round((time.monotonic() - start) * 1000),
                "usage": {
                    k: usage[k]
                    for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                    if type(usage.get(k)) is int
                },
            },
        )
