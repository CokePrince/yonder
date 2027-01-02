"""Stateless full-timeline planning; 05 alone schedules and publishes results."""
from dataclasses import dataclass
import json
from pathlib import Path
import time

from ..contracts.knowledge import knowledge_profile
from ..contracts.models import ContextError, StrategyNoteCandidate, require_access
from ..context_evidence.context_builder import is_recording_chunk, render_event
from ..context_evidence.strategy import validate_strategy_candidate
from ..context_evidence.progress import project_progress
from ..context_evidence.ledger import project_ledger

PLANNER_VERSION = "global-planner-0.2"


@dataclass(frozen=True)
class PlannerRun:
    candidate: StrategyNoteCandidate
    metadata: dict


def planner_input(snapshot, retrieval_client=None):
    """Keep the semantic L0 timeline; recording chunks remain in the audit store."""
    timeline = []
    for event in snapshot.events:
        if is_recording_chunk(event):
            continue
        item = {"event_id": event.event_id, "sequence_no": event.sequence_no,
                "event_type": event.event_type, "actor": event.actor,
                "modality": event.modality, "text": render_event(event, snapshot)}
        p = event.payload
        keys = {
            "decision.requested": ("decision_id", "trigger_event_ids", "requested_tool_calls", "control"),
            "tool.receipt": ("decision_id", "tool_call_id", "name", "status"),
            "participant.utterance.corrected": ("correction_of", "target_event_ids", "target_claim_ids", "correction_scope"),
            "claim.reviewed": ("claim_id", "status"),
            "session.handoff": ("active",),
        }.get(event.event_type, ())
        item.update({k: p[k] for k in keys if k in p})
        timeline.append(item)
    knowledge = []
    if retrieval_client is not None:
        query = " ".join(e.payload.get("text", "") for e in snapshot.events
                         if e.event_type in ("participant.utterance.final", "participant.utterance.corrected"))
        if not query.strip():
            query = " ".join(snapshot.study_context.get(k, "") for k in ("topic", "purpose"))
        try:
            knowledge = retrieval_client.retrieve(query, purpose="planner", limit=3)
        except Exception:
            pass
    return {"session_id": snapshot.session_id, "based_on_event_seq": snapshot.head,
            "study_context": snapshot.study_context,
            "progress": project_progress(snapshot, [*project_ledger(snapshot.events), *snapshot.evidence_context]),
            "planner_version": PLANNER_VERSION, "timeline": timeline,
            "domain_knowledge": knowledge, "knowledge_profile": knowledge_profile(retrieval_client)}


class GlobalPlanner:
    def __init__(self, model, transport, *, retrieval_client=None, external_model=True):
        self.model, self.transport = model, transport
        self.retrieval_client, self.external_model = retrieval_client, external_model

    def plan(self, snapshot):
        return self.plan_with_metadata(snapshot).candidate

    def plan_with_metadata(self, snapshot):
        require_access(snapshot, external_model=self.external_model)
        start = time.monotonic()
        prompt = Path(__file__).with_name("prompts").joinpath("system.txt").read_text(encoding="utf-8")
        request = {"model": self.model, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": json.dumps({
                "snapshot": planner_input(snapshot, self.retrieval_client),
                "output_schema": StrategyNoteCandidate.model_json_schema(),
            }, ensure_ascii=False)}]}
        raw = self.transport(request)
        try:
            choice = raw["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise ValueError()
            candidate = json.loads(choice["message"]["content"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise ContextError("Planner response is not a complete JSON candidate") from None
        candidate = validate_strategy_candidate(candidate, snapshot, external_model=self.external_model)
        if candidate.based_on_event_seq != snapshot.head or candidate.planner_version != PLANNER_VERSION:
            raise ContextError("Planner candidate metadata does not match its input")
        if candidate.covered_topics and not any(
            e.actor == "participant" and (e.event_type in (
                "participant.utterance.final", "participant.utterance.corrected", "card.selected")
                or e.event_type == "component.action" and e.payload.get("status") in ("submitted", "skipped"))
            for e in snapshot.events
        ):
            raise ContextError("Initial planner candidate cannot claim covered topics")
        usage = raw.get("usage", {})
        return PlannerRun(candidate, {"model": raw.get("model", self.model),
            "planner_version": PLANNER_VERSION,
            "elapsed_ms": round((time.monotonic() - start) * 1000),
            "usage": {k: usage[k] for k in ("prompt_tokens", "completion_tokens", "total_tokens")
                      if type(usage.get(k)) is int}})
