import json

import pytest

from interview_intelligence.context_evidence.curator import (
    CURATOR_VERSION, EvidenceCurator, StaleCurator, curator_input,
    validate_curator_candidate,
)
from interview_intelligence.contracts import ContextError, SafetyError
from interview_intelligence.scheduler import curator_trigger


def curator_response_for(body):
    snapshot = json.loads(body["messages"][1]["content"])["snapshot"]
    sources = [e["event_id"] for e in snapshot["timeline"] if e["event_type"] == "participant.utterance.final"]
    candidate = {
        "schema_version": "0.1",
        "session_id": snapshot["session_id"],
        "based_on_event_seq": snapshot["based_on_event_seq"],
        "candidate_claims": [
            {
                "claim_id": "synthetic-curator-claim-1",
                "text": "参与者报告旋钮阻尼合适。",
                "level": "L1",
                "source_event_ids": sources[-1:],
                "status": "proposed",
            }
        ],
        "topic_summaries": [
            {
                "topic": "旋钮操作",
                "summary": "受访者讲述了旋钮的手感与使用体验",
                "source_event_ids": sources[-1:],
            }
        ],
        "conflicts": [],
        "curator_version": CURATOR_VERSION,
    }
    return {
        "model": "synthetic-curator",
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(candidate)}}],
    }


def test_curator_input_renders_timeline_and_hides_private_paths(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "合成数据：旋钮阻尼合适"}),
        event_factory(3, "image.uploaded", {"asset_id": "synthetic-asset", "path": "PRIVATE/STORAGE/PATH"}),
        event_factory(4, "consent.recorded", {"accepted": True, "third_party_model": True, "image_upload": False}),
    ])
    seen = []

    def transport(body):
        seen.append(body)
        return curator_response_for(body)

    curator = EvidenceCurator("synthetic-curator", transport)
    result = curator.curate_with_metadata(make_snapshot(events))
    req = json.loads(seen[0]["messages"][1]["content"])["snapshot"]

    assert [e["event_id"] for e in req["timeline"]] == [e["event_id"] for e in events]
    assert "PRIVATE/STORAGE/PATH" not in json.dumps(seen)
    assert "synthetic-asset" not in json.dumps(seen)
    assert result.candidate.candidate_claims[0].claim_id == "synthetic-curator-claim-1"
    assert result.candidate.candidate_claims[0].level == "L1"
    assert result.metadata["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


def test_curator_normalizes_aliases_and_levels(events, event_factory, make_snapshot):
    events.append(event_factory(2, "participant.utterance.final", {"text": "合成输入"}))
    snapshot = make_snapshot(events)

    candidate_data = {
        "schema_version": "0.1",
        "session_id": snapshot.session_id,
        "based_on_event_seq": 2,
        "candidate_claims": [
            {
                "claim_id": "c1",
                "text": "测试别名归一化",
                "level": "L1_supported_claim",
                "evidence_event_ids": ["synthetic-event-2"],
            },
            {
                "claim_id": "c2",
                "text": "测试假设归一化",
                "level": "L2_hypothesis",
                "source_event_ids": ["synthetic-event-2"],
            },
        ],
        "topic_summaries": [],
        "conflicts": [],
        "curator_version": CURATOR_VERSION,
    }
    validated = validate_curator_candidate(candidate_data, snapshot)
    assert validated.candidate_claims[0].level == "L1"
    assert validated.candidate_claims[0].source_event_ids == ["synthetic-event-2"]
    assert validated.candidate_claims[1].level == "L2"


def test_curator_rejects_non_participant_source_for_l1(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, "assistant.question.approved", {"action": {"question": "机器震动大吗？"}}, actor="assistant"),
        event_factory(3, "participant.utterance.final", {"text": "还行"}),
    ])
    snapshot = make_snapshot(events)

    # L1 claim citing assistant question must fail
    candidate_data = {
        "schema_version": "0.1",
        "session_id": snapshot.session_id,
        "based_on_event_seq": 3,
        "candidate_claims": [
            {
                "claim_id": "c1",
                "text": "机器震动大（错误归因主持人之问）",
                "level": "L1",
                "source_event_ids": ["synthetic-event-2"],
            }
        ],
        "topic_summaries": [],
        "conflicts": [],
        "curator_version": CURATOR_VERSION,
    }
    with pytest.raises(ContextError, match="participant provenance"):
        validate_curator_candidate(candidate_data, snapshot)


def test_curator_rejects_missing_or_future_or_partial_sources(events, event_factory, make_snapshot):
    events.append(event_factory(2, "participant.utterance.final", {"text": "原话"}))
    snapshot = make_snapshot(events)

    base = {
        "schema_version": "0.1",
        "session_id": snapshot.session_id,
        "based_on_event_seq": 2,
        "candidate_claims": [],
        "topic_summaries": [],
        "conflicts": [],
        "curator_version": CURATOR_VERSION,
    }

    # Missing source
    c_missing = {
        **base,
        "candidate_claims": [{"claim_id": "c1", "text": "t", "level": "L1", "source_event_ids": ["non-existent"]}],
    }
    with pytest.raises(ContextError, match="does not exist"):
        validate_curator_candidate(c_missing, snapshot)

    # Future source
    events_future = list(events)
    events_future.append(event_factory(3, "participant.utterance.final", {"text": "未来原话"}))
    snapshot_at_2 = make_snapshot(events_future)
    c_future = {
        **base,
        "based_on_event_seq": 2,
        "candidate_claims": [{"claim_id": "c1", "text": "t", "level": "L1", "source_event_ids": ["synthetic-event-3"]}],
    }
    with pytest.raises(ContextError, match="outside snapshot range"):
        validate_curator_candidate(c_future, snapshot_at_2)


def test_curator_rejects_revised_or_quarantined_sources(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, "participant.utterance.final", {"text": "原话：机器移动了"}),
        event_factory(3, "participant.utterance.corrected", {"text": "更正：试管架移动，机器没动", "correction_of": "synthetic-event-2"}),
    ])
    snapshot = make_snapshot(events)

    candidate_data = {
        "schema_version": "0.1",
        "session_id": snapshot.session_id,
        "based_on_event_seq": 3,
        "candidate_claims": [
            {
                "claim_id": "c1",
                "text": "机器移动了",
                "level": "L1",
                "source_event_ids": ["synthetic-event-2"],  # invalid/revised
            }
        ],
        "topic_summaries": [],
        "conflicts": [],
        "curator_version": CURATOR_VERSION,
    }
    with pytest.raises(StaleCurator, match="revised or quarantined"):
        validate_curator_candidate(candidate_data, snapshot)


def test_curator_triggers(events, event_factory, make_snapshot):
    # Empty triggers
    assert curator_trigger(make_snapshot(events).events) is None

    # Trigger on evidence_hint
    events.append(event_factory(2, "decision.requested", {
        "decision_id": "d1",
        "requested_tool_calls": [],
        "control": {"evidence_hint": True},
    }, actor="system"))
    seq, reason = curator_trigger(make_snapshot(events).events)
    assert seq == 2 and "evidence_hint" in reason

    # Trigger on structured card selection
    events.append(event_factory(3, "card.selected", {"card_id": "card_1", "choice": "option_a"}))
    seq, reason = curator_trigger(make_snapshot(events).events)
    assert seq == 3 and "structured_input" in reason

    # Trigger on session end
    events.append(event_factory(4, "session.ended", {}))
    seq, reason = curator_trigger(make_snapshot(events).events)
    assert seq == 4 and "session_ended" in reason


def test_curator_periodically_processes_completed_conversation(events, event_factory, make_snapshot):
    for turn in range(4):
        events.append(event_factory(len(events) + 1, 'participant.utterance.final', {'text': '合成回答'}))
        events.append(event_factory(len(events) + 1, 'assistant.question.approved',
                                    {'action': {'question': '继续？'}}, actor='assistant'))
        if turn < 3:
            assert curator_trigger(make_snapshot(events).events) is None
    assert curator_trigger(make_snapshot(events).events) == (len(events), 'four_completed_turns')


def test_curator_receives_semantic_review_lineage(events, event_factory, make_snapshot):
    events.append(event_factory(2, 'component.action', {
        'decision_id': 'decision', 'component_instance_id': 'component', 'status': 'submitted',
        'candidate_claim_id': 'curator:claim', 'source_event_ids': ['source'],
        'data': {'review_status': 'confirmed', 'text': '受访者修改后的表述'},
    }))
    row = curator_input(make_snapshot(events))['timeline'][-1]
    assert row['candidate_claim_id'] == 'curator:claim'
    assert row['source_event_ids'] == ['source']
    assert row['data']['text'] == '受访者修改后的表述'


def test_curator_normalizes_duplicate_prefix_and_triggers_on_wrap_up(events, event_factory, make_snapshot):
    from interview_intelligence.context_evidence.curator.curator import project_curated_claims, project_curator_history

    events.append(event_factory(2, 'participant.utterance.final', {'text': '先温水冲一下'}))
    events.append(event_factory(3, 'tool.receipt', {
        'decision_id': 'd1', 'tool_call_id': 'c1', 'name': 'session_control',
        'status': 'succeeded', 'result': {'action': 'offer_wrap_up'},
    }))
    snapshot = make_snapshot(events)
    assert curator_trigger(snapshot.events) == (3, 'offer_wrap_up')

    candidate = {
        'schema_version': '0.1', 'session_id': snapshot.session_id,
        'based_on_event_seq': 2, 'curator_version': CURATOR_VERSION,
        'candidate_claims': [{
            'claim_id': 'curator:prefixed-id', 'text': '先温水冲一下',
            'level': 'L1', 'source_event_ids': ['synthetic-event-2'], 'status': 'proposed',
        }],
        'topic_summaries': [], 'conflicts': [],
    }
    assert [c['claim_id'] for c in project_curated_claims(snapshot, candidate)] == ['curator:prefixed-id']
    assert [c['claim_id'] for c in project_curator_history(snapshot, [candidate])] == ['curator:prefixed-id']
