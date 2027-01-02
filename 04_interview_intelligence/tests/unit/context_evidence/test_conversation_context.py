"""Synthetic regressions for conversation memory, navigation and audit separation."""
import json

import pytest

from interview_intelligence import buildLocalContext
from interview_intelligence.context_evidence.curator.curator import curator_input
from interview_intelligence.context_evidence.evidence_query import fetch_evidence_detail
from interview_intelligence.global_planner import planner_input


def test_recording_chunks_do_not_evict_conversation_or_enter_semantic_timelines(events, event_factory, make_snapshot):
    events[0]['payload']['audio_storage'] = True
    events.append(event_factory(2, 'participant.utterance.final', {'text': 'I use it after training.'}))
    for seq in range(3, 33):
        events.append(event_factory(seq, 'media.uploaded', {
            'asset_id': f'recording-{seq}', 'content_type': 'audio/webm',
            'consent_scope': 'audio_storage', 'session_recording': True,
        }, modality='voice'))
    events.append(event_factory(33, 'assistant.question.approved', {
        'action': {'question': 'How has the experience been?'}}, actor='assistant'))
    events.append(event_factory(34, 'participant.utterance.final', {'text': 'It feels comfortable.'}))
    snapshot = make_snapshot(events)
    result = buildLocalContext(snapshot, 34)
    assert [t.event_id for t in result.model_context.recent_dialogue] == ['synthetic-event-2', 'synthetic-event-33']
    assert result.metadata.omitted_recording_events == 30
    assert result.metadata.omitted_dialogue_events == 0
    for timeline in (planner_input(snapshot)['timeline'], curator_input(snapshot)['timeline']):
        assert 'recording-' not in json.dumps(timeline)
        assert timeline[-1]['event_id'] == 'synthetic-event-34'
    assert len(snapshot.events) == 34  # No mutation of the L0 audit record.


def test_participant_media_submissions_still_reach_all_consumers(events, event_factory, make_snapshot):
    events[0]['payload']['audio_storage'] = True
    events.extend([
        event_factory(2, 'media.uploaded', {'asset_id': 'participant-clip', 'content_type': 'audio/webm',
                      'consent_scope': 'audio_storage', 'duration_seconds': 7.5}, modality='voice'),
        event_factory(3, 'participant.utterance.final', {'text': 'This is the sound I mean.'}),
    ])
    snapshot = make_snapshot(events)
    for view in (buildLocalContext(snapshot, 3).for_model(), planner_input(snapshot), curator_input(snapshot)):
        assert 'participant-clip' in json.dumps(view)


def test_speaking_memory_is_bounded_but_ledger_progress_and_lookup_remain_complete(events, event_factory, make_snapshot):
    prepare_context = pytest.importorskip('local_policy').prepare_context
    claims = []
    for seq in range(2, 22):
        events.append(event_factory(seq, 'participant.utterance.final', {'text': f'Synthetic detail {seq}'}))
        claims.append({'claim_id': str(seq), 'text': f'Synthetic detail {seq}', 'level': 'L1',
                       'status': 'proposed', 'source_event_ids': [f'synthetic-event-{seq}']})
    candidate = {'session_id': 'synthetic-session', 'based_on_event_seq': 21,
                 'candidate_claims': claims, 'curator_version': 'synthetic-curator'}
    snapshot = make_snapshot(events)
    result = buildLocalContext(snapshot, 21, curator_candidate=candidate)
    memory = result.for_model()['effective_evidence']
    assert len(memory) == 16
    assert result.metadata.omitted_evidence_claims == 4
    assert all('review_event_ids' not in c and c['confirmation_scope'] == 'faithful_to_participant_intent_only' for c in memory)
    assert len(prepare_context(result.for_model())['effective_evidence']) == 16
    assert result.for_model()['progress']['evidence_status'] == 'available'
    detail = fetch_evidence_detail(snapshot, claim_id='curator:6', curator_candidate=candidate)
    assert detail['text'] == 'Synthetic detail 6'


def test_research_navigation_has_no_turn_directive_or_repeated_score(events, event_factory, make_snapshot, candidate):
    prepare_context = pytest.importorskip('local_policy').prepare_context
    events.append(event_factory(2, 'participant.utterance.final', {'text': 'Convenience matters more to me.'}))
    candidate.update(research_focus='Understand convenience and value', rationale='The participant introduced this tradeoff',
                     deprioritized_directions=['Already answered usage frequency'],
                     recommended_move='PROBE', one_information_goal='Ask about posture', gain_band='high')
    view = buildLocalContext(make_snapshot(events), 2, strategy_candidate=candidate).for_model()
    assert view['strategy']['research_focus'] == candidate['research_focus']
    assert view['strategy']['rationale'] == candidate['rationale']
    assert view['strategy']['deprioritized_directions'] == candidate['deprioritized_directions']
    for key in ('recommended_move', 'one_information_goal', 'goals', 'open_gaps', 'covered_topics', 'gain_band'):
        assert key not in view['strategy']
    assert set(view['progress']) == {'evidence_status', 'evidence_anchors'}
    assert prepare_context(view)['strategy'] == view['strategy']


def test_navigation_yields_to_further_participant_answers_without_erasing_publication(events, event_factory, make_snapshot, candidate):
    events.append(event_factory(2, 'participant.utterance.final', {'text': 'A tradeoff worth exploring'}))
    candidate.update(research_focus='Understand that tradeoff')
    for seq in (3, 4, 5):
        events.append(event_factory(seq, 'participant.utterance.final', {'text': f'Answer {seq}'}))
        assert buildLocalContext(make_snapshot(events), seq, strategy_candidate=candidate).for_model()['strategy']['research_focus'] == 'Understand that tradeoff'
    events.append(event_factory(6, 'participant.utterance.final', {'text': 'That explains my choice; another topic matters now'}))
    view = buildLocalContext(make_snapshot(events), 6, strategy_candidate=candidate).for_model()
    assert 'strategy' not in view
    assert candidate['research_focus'] == 'Understand that tradeoff'
    assert view['current_input']['event_id'] == 'synthetic-event-6'


def test_deprioritized_directions_persist_as_guard_only_after_navigation_expires(events, event_factory, make_snapshot, candidate):
    events.append(event_factory(2, 'participant.utterance.final', {'text': 'Manual loading is slow'}))
    candidate.update(
        research_focus='Explore throughput',
        deprioritized_directions=['Already answered manual tube loading'],
        covered_topics=['loading_method'],
    )
    for seq in range(3, 7):
        events.append(event_factory(seq, 'participant.utterance.final', {'text': f'Turn {seq}'}))
    view = buildLocalContext(make_snapshot(events), 6, strategy_candidate=candidate).for_model()
    assert view['strategy']['freshness'] == 'guard_only'
    assert view['strategy']['research_focus'] == ''
    assert view['strategy']['suggested_directions'] == []
    assert view['strategy']['deprioritized_directions'] == ['Already answered manual tube loading']
    assert view['strategy']['covered_topics'] == ['loading_method']


def test_covered_summary_and_completed_components_surface_in_context(events, event_factory, make_snapshot):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '我用多管振荡器'}))
    events.append(event_factory(3, 'decision.requested', {
        'decision_id': 'dec-1', 'trigger_event_ids': ['synthetic-event-2'],
        'requested_tool_calls': [{'tool_call_id': 'tc-1', 'name': 'show_component', 'component_id': 'C07m', 'component_version': '0.1'}],
    }, actor='assistant'))
    events.append(event_factory(4, 'component.action', {
        'component_instance_id': 'inst-1', 'decision_id': 'dec-1', 'component_id': 'C07m',
        'component_version': '0.1', 'status': 'rendered',
    }, modality='card'))
    events.append(event_factory(5, 'component.action', {
        'component_instance_id': 'inst-1', 'decision_id': 'dec-1', 'component_id': 'C07m',
        'component_version': '0.1', 'status': 'submitted',
        'data': {'machine_type': 'FAM-MULTI', 'type_title': '多管/大容量振荡器', 'confirmed': True},
    }, modality='card'))
    events.append(event_factory(6, 'participant.utterance.final', {'text': '下一步'}))
    curator_pub = {
        'session_id': 'synthetic-session', 'based_on_event_seq': 5,
        'curator_version': 'evidence-curator-0.2',
        'candidate_claims': [],
        'topic_summaries': [{'topic': '机型确认', 'summary': '受访者主力使用多管/大容量振荡器。', 'source_event_ids': ['synthetic-event-2']}],
        'conflicts': [],
    }
    view = buildLocalContext(make_snapshot(events), 6, curator_candidate=[curator_pub]).for_model()
    assert view['covered_summary'] == [{'topic': '机型确认', 'summary': '受访者主力使用多管/大容量振荡器。'}]
    assert view['completed_components'] == ['C07m(已确认: 多管/大容量振荡器)']
