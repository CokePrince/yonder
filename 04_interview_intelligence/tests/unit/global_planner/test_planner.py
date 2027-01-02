import json

import pytest

from interview_intelligence.contracts import ContextError, SafetyError
from interview_intelligence.global_planner import GlobalPlanner, PLANNER_VERSION
from interview_intelligence.scheduler import planning_trigger


def response_for(body):
    snapshot = json.loads(body["messages"][1]["content"])["snapshot"]
    sources = [e["event_id"] for e in snapshot["timeline"] if e["event_type"] == "participant.utterance.final"]
    candidate = {"schema_version": "0.1", "session_id": snapshot["session_id"],
        "based_on_event_seq": snapshot["based_on_event_seq"], "depends_on_event_ids": sources[-1:],
        "goals": ["了解自主报告的操作情境"], "covered_topics": [], "open_gaps": ["具体使用情境"],
        "proposed_next_directions": ["中性询问参与者希望补充的内容"],
        "anti_leading_constraints": ["不将市场假设或原因猜测当作受访者事实"], "planner_version": PLANNER_VERSION}
    return {"model": "synthetic-planner", "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(candidate)}}]}


def test_planner_full_timeline_keeps_events_and_hides_storage_paths(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "合成数据：操作旋钮"}),
        event_factory(3, "image.uploaded", {"asset_id": "synthetic-image", "path": "PRIVATE-STORAGE-PATH"}),
        event_factory(4, "consent.recorded", {"accepted": True, "third_party_model": True, "image_upload": False}),
    ])
    seen = []
    def transport(body):
        seen.append(body)
        return response_for(body)
    result = GlobalPlanner("synthetic-planner", transport).plan_with_metadata(make_snapshot(events))
    snapshot = json.loads(seen[0]["messages"][1]["content"])["snapshot"]
    assert [e["event_id"] for e in snapshot["timeline"]] == [e["event_id"] for e in events]
    assert "PRIVATE-STORAGE-PATH" not in json.dumps(seen)
    assert "synthetic-image" not in json.dumps(seen)
    assert result.candidate.depends_on_event_ids == ["synthetic-event-2"]
    assert result.metadata["usage"] == {"prompt_tokens": 1, "completion_tokens": 1}


@pytest.mark.parametrize("failure", ["truncated", "bad_source", "bad_schema"])
def test_invalid_planner_output_rejected(events, event_factory, make_snapshot, failure):
    events.append(event_factory(2, "participant.utterance.final", {"text": "合成数据"}))
    def transport(body):
        response = response_for(body)
        if failure == "truncated":
            response["choices"][0]["finish_reason"] = "length"
        else:
            value = json.loads(response["choices"][0]["message"]["content"])
            value["depends_on_event_ids"] = ["absent"] if failure == "bad_source" else []
            response["choices"][0]["message"]["content"] = json.dumps(value)
        return response
    with pytest.raises(ContextError):
        GlobalPlanner("synthetic", transport).plan(make_snapshot(events))


def test_trigger_counts_completed_inputs_once_and_component_revisions(events, event_factory, make_snapshot):
    for turn in range(4):
        events.append(event_factory(len(events) + 1, "participant.utterance.final", {"text": "合成轮次"}))
        for _tool_round in range(3):
            events.append(event_factory(len(events) + 1, "assistant.question.approved", {"action": {"question": "合成回答"}}, actor="assistant"))
    snapshot = make_snapshot(events)
    seq, reason = planning_trigger(snapshot.events)
    assert reason == "four_completed_turns"
    assert seq == len(events) - 2  # First actual response of the fourth input.
    events.append(event_factory(len(events) + 1, "component.action", {
        "decision_id": "synthetic-decision", "status": "submitted", "supersedes_event_id": "old-component-input",
    }))
    assert planning_trigger(make_snapshot(events).events)[1] == "correction"


def test_initial_plan_only_before_participant_input(events, event_factory, make_snapshot):
    assert planning_trigger(make_snapshot(events).events) == (1, "initial_plan")
    events.append(event_factory(2, "consent.recorded", {"accepted": True, "third_party_model": True}))
    assert planning_trigger(make_snapshot(events).events) == (1, "initial_plan")
    events.append(event_factory(3, "participant.utterance.final", {"text": "你好"}))
    assert planning_trigger(make_snapshot(events).events) is None
    rejected = [event_factory(1, "consent.recorded", {"accepted": False})]
    assert planning_trigger(make_snapshot(rejected).events) is None


def test_initial_plan_uses_study_topic_and_consent_source(events, make_snapshot):
    seen = []
    class Knowledge:
        def retrieve(self, query, **kwargs):
            seen.append((query, kwargs))
            return []
    def transport(body):
        snapshot = json.loads(body["messages"][1]["content"])["snapshot"]
        assert "covered_topics必须为空" in body["messages"][0]["content"]
        value = {"schema_version": "0.1", "session_id": snapshot["session_id"],
                 "based_on_event_seq": snapshot["based_on_event_seq"],
                 "depends_on_event_ids": [snapshot["timeline"][0]["event_id"]],
                 "goals": ["了解主题"], "covered_topics": [], "open_gaps": ["使用情境"],
                 "proposed_next_directions": ["开放了解使用情境"],
                 "anti_leading_constraints": ["不预设困难"], "planner_version": PLANNER_VERSION}
        return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(value)}}]}
    snapshot = make_snapshot(events).model_copy(update={"study_context": {"topic": "咖啡", "purpose": "了解习惯"}})
    result = GlobalPlanner("synthetic", transport, retrieval_client=Knowledge()).plan(snapshot)
    assert result.covered_topics == []
    assert result.depends_on_event_ids == ["synthetic-event-1"]
    assert seen == [("咖啡 了解习惯", {"purpose": "planner", "limit": 3})]

    def invented_coverage(body):
        response = transport(body)
        value = json.loads(response["choices"][0]["message"]["content"])
        value["covered_topics"] = ["已经讨论的困难"]
        response["choices"][0]["message"]["content"] = json.dumps(value)
        return response
    with pytest.raises(ContextError, match="covered topics"):
        GlobalPlanner("synthetic", invented_coverage).plan(snapshot)


def test_component_revision_invalidates_only_related_strategy(events, event_factory, make_snapshot, candidate):
    from interview_intelligence.context_evidence.strategy import StaleStrategy, validate_strategy_candidate

    events.append(event_factory(2, "component.action", {"decision_id": "d", "status": "submitted"}))
    events.append(event_factory(3, "participant.utterance.final", {"text": "独立输入"}))
    original = make_snapshot(events)
    assert validate_strategy_candidate(candidate, original).depends_on_event_ids == ["synthetic-event-2"]
    events.append(event_factory(4, "component.action", {"decision_id": "d", "status": "submitted",
                                                         "supersedes_event_id": "synthetic-event-2"}))
    revised = make_snapshot(events)
    with pytest.raises(StaleStrategy):
        validate_strategy_candidate(candidate, revised)
    unrelated = {**candidate, "based_on_event_seq": 3, "depends_on_event_ids": ["synthetic-event-3"]}
    assert validate_strategy_candidate(unrelated, revised).depends_on_event_ids == ["synthetic-event-3"]
