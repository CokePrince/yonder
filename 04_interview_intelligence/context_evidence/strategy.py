"""05 candidate dependency validation and model-facing strategy projection."""
from ..contracts.models import ContextError, StrategyNoteCandidate, checked, require_access
from .invalidation import revision_state


class StaleStrategy(ContextError):
    pass


def validate_strategy_candidate(candidate, snapshot, *, current_candidate=None, external_model=True):
    require_access(snapshot, external_model=external_model)
    candidate = checked(StrategyNoteCandidate, candidate)
    events = {e.event_id: e for e in snapshot.events}
    if candidate.session_id != snapshot.session_id:
        raise StaleStrategy("Strategy session mismatch")
    if candidate.based_on_event_seq not in {e.sequence_no for e in snapshot.events}:
        raise StaleStrategy("Strategy snapshot is not committed")
    dependencies = list(dict.fromkeys(candidate.depends_on_event_ids + candidate.decision_rationale_event_ids))
    if any(ref not in events or events[ref].sequence_no > candidate.based_on_event_seq for ref in dependencies):
        raise StaleStrategy("Strategy references are outside its snapshot")
    if revision_state(snapshot.events).blocks(dependencies):
        raise StaleStrategy("Strategy dependencies were revised or quarantined")
    if (candidate.close_advice == "OFFER_WRAP_UP" or candidate.phase_hint == "WRAP_UP") and any(
        e.sequence_no > candidate.based_on_event_seq and e.actor == "participant"
        and (e.event_type in ("participant.utterance.final", "participant.utterance.corrected", "card.selected")
             or e.event_type == "component.action" and e.payload.get("status") in ("submitted", "skipped"))
        for e in snapshot.events
    ):
        raise StaleStrategy("Wrap-up advice needs reassessment after new participant input")
    if current_candidate is not None:
        current = checked(StrategyNoteCandidate, current_candidate)
        if current.session_id != snapshot.session_id:
            raise StaleStrategy("Current strategy session mismatch")
        if current.based_on_event_seq > candidate.based_on_event_seq:
            raise StaleStrategy("Older strategy cannot replace a newer publication")
        if current.based_on_event_seq == candidate.based_on_event_seq and current != candidate:
            raise StaleStrategy("Conflicting strategy for the same snapshot")
    return candidate


def strategy_view(candidate, *, through_events=None):
    newer_inputs = sum(
        e.sequence_no > candidate.based_on_event_seq and e.actor == "participant"
        and (e.event_type in ("participant.utterance.final", "participant.utterance.corrected", "card.selected")
             or e.event_type == "component.action" and e.payload.get("status") in ("submitted", "skipped"))
        for e in through_events
    ) if through_events else 0
    anchors = list(dict.fromkeys(candidate.decision_rationale_event_ids or candidate.depends_on_event_ids))[:2]
    # Keep full navigation active across the 4-turn planning cycle (up to 3 newer inputs)
    # so fast participant replies never cause a freshly computed plan to expire unseen.
    # After 3 newer inputs, drop directional focus/suggestions but retain covered_topics
    # and deprioritized_directions as a persistent anti-repetition guard.
    if newer_inputs > 3:
        if not candidate.deprioritized_directions and not candidate.covered_topics:
            return None
        return {
            "status": "valid",
            "freshness": "guard_only",
            "research_focus": "",
            "suggested_directions": [],
            "deprioritized_directions": candidate.deprioritized_directions[:4],
            "covered_topics": candidate.covered_topics[:8],
            "evidence_anchors": anchors,
        }
    predates = newer_inputs > 0
    view = {
        **candidate.model_dump(include={"phase_hint", "close_advice", "rationale"}, exclude_none=True),
        "status": "valid",
        "freshness": "predates_recent_turns" if predates else "current",
        "research_focus": candidate.research_focus or candidate.one_information_goal or next(iter(candidate.goals), ""),
        "suggested_directions": candidate.proposed_next_directions[:2],
        "deprioritized_directions": candidate.deprioritized_directions[:4],
        "evidence_anchors": anchors,
    }
    if candidate.covered_topics:
        view["covered_topics"] = candidate.covered_topics[:8]
    return view
