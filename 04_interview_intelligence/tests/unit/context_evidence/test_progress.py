import pytest

from interview_intelligence.context_evidence.progress import project_progress
from interview_intelligence.context_evidence.strategy import StaleStrategy, validate_strategy_candidate
from interview_intelligence import buildLocalContext
from interview_intelligence.global_planner import planner_input


def fact(cid, ref, **extra):
    return {'claim_id': cid, 'source_event_ids': [ref], 'text': '机器移动了', 'level': 'L1',
            'status': 'proposed', 'unresolved_critical_ambiguity': False, **extra}


def test_units_merge_restatements_and_incident_fields(events, event_factory, make_snapshot):
    events += [event_factory(2, 'participant.utterance.final', {'text': '机器移动了'}),
               event_factory(3, 'participant.utterance.final', {'text': '机器移动了，后来扶住它'})]
    claims = [fact('a', 'synthetic-event-2', incident_id='one'),
              fact('b', 'synthetic-event-3', incident_id='one', text='后来扶住它')]
    result = project_progress(make_snapshot(events), claims)
    assert len(result['units']) == 1
    assert len(result['provisional_veu_ids']) == 1
    assert result['units'][0]['claim_ids'] == ['a', 'b']
    assert result['offline_veu_validated'] is None
    assert project_progress(make_snapshot(events), claims[:1])['units'][0]['unit_id'] == result['units'][0]['unit_id']


def test_hypotheses_ambiguity_and_correction_do_not_qualify(events, event_factory, make_snapshot):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '机器移动了'}))
    snapshot = make_snapshot(events)
    assert not project_progress(snapshot, [fact('a', 'synthetic-event-2', level='L2')])['provisional_veu_ids']
    assert not project_progress(snapshot, [fact('a', 'synthetic-event-2', unresolved_critical_ambiguity=True)])['provisional_veu_ids']
    assert not project_progress(snapshot, [fact('a', 'synthetic-event-2', text='机器严重损坏')])['provisional_veu_ids']
    events.append(event_factory(3, 'participant.utterance.corrected', {'text': '是架子移动', 'correction_of': 'synthetic-event-2'}))
    result = project_progress(make_snapshot(events), [fact('a', 'synthetic-event-2')])
    assert result['units'][0]['online_status'] == 'excluded'


def test_no_curator_is_unknown_and_context_is_compact(events, event_factory, make_snapshot):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '一段有丰富细节的经历'}))
    snapshot = make_snapshot(events)
    result = project_progress(snapshot)
    assert result['recent_gain_band'] == 'unknown'
    assert result['unprocessed_event_ids'] == ['synthetic-event-2']
    context = buildLocalContext(snapshot, 2).for_model()
    assert context['progress']['evidence_status'] == 'pending'
    assert 'marginal_gain' not in context['progress']
    assert 'units' not in context['progress']
    assert planner_input(snapshot)['progress']['unprocessed_event_ids']


def test_wrap_up_late_result_and_rationale_refs(events, event_factory, make_snapshot, candidate):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '用起来方便'}))
    candidate.update(phase_hint='WRAP_UP', recommended_move='WRAP_UP_INVITE', close_advice='OFFER_WRAP_UP',
                     decision_rationale_event_ids=['synthetic-event-2'], one_information_goal='邀请最后补充')
    view = buildLocalContext(make_snapshot(events), 2, strategy_candidate=candidate).for_model()
    assert view['strategy']['phase_hint'] == 'WRAP_UP'
    events.append(event_factory(3, 'participant.utterance.final', {'text': '还有一次新的情况'}))
    with pytest.raises(StaleStrategy):
        validate_strategy_candidate(candidate, make_snapshot(events))
    assert buildLocalContext(make_snapshot(events), 3, strategy_candidate=candidate).for_model().get('strategy') is None
    candidate.update(close_advice='CONTINUE', phase_hint='FOCUSED', decision_rationale_event_ids=['missing'])
    with pytest.raises(StaleStrategy):
        validate_strategy_candidate(candidate, make_snapshot(events))


def test_progress_does_not_repeat_planner_scores_with_unprocessed_events(events, event_factory, make_snapshot, candidate):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '已经聊得差不多了'}))
    events.append(event_factory(3, 'participant.utterance.final', {'text': '没有别的新内容'}))
    snapshot = make_snapshot(events)
    candidate.update(based_on_event_seq=2, depends_on_event_ids=['synthetic-event-2'],
                     phase_hint='EXPLORATION', recommended_move='PIVOT', gain_band='low')
    view = buildLocalContext(snapshot, 3, strategy_candidate=candidate).for_model()
    assert view['progress']['evidence_status'] == 'pending'
    assert 'marginal_gain' not in view['progress']
    assert view['strategy']['freshness'] == 'predates_recent_turns'
    assert 'open_gaps' not in view['strategy']
    assert 'priority_gap' not in view['progress']


def test_current_strategy_keeps_current_freshness_without_duplicating_priority_gap(events, event_factory, make_snapshot, candidate):
    events.append(event_factory(2, 'participant.utterance.final', {'text': '先讲点动'}))
    candidate.update(based_on_event_seq=2, depends_on_event_ids=['synthetic-event-2'],
                     phase_hint='FOCUSED', recommended_move='PROBE', one_information_goal='了解点动情景')
    view = buildLocalContext(make_snapshot(events), 2, strategy_candidate=candidate).for_model()
    assert view['strategy']['freshness'] == 'current'
    assert view['strategy']['research_focus'] == '了解点动情景'
    assert 'priority_gap' not in view['progress']


def test_component_confirmations_and_contextual_quote_qualify_without_sibling_dragdown(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, 'assistant.question.approved', {'action': {'question': '一次大概混匀几管？'}}, actor='assistant'),
        event_factory(3, 'participant.utterance.final', {'text': '3-4'}),
        event_factory(4, 'participant.utterance.final', {'text': '不太清楚，可能很少擦'}),
        event_factory(5, 'component.action', {
            'decision_id': 'd-c07m', 'component_instance_id': 'inst-c07m', 'component_id': 'C07m',
            'status': 'submitted',
            'data': {'machine_type': 'FAM-DESKTOP', 'type_title': '标准台式振荡器', 'model_id': 'FAM-DESKTOP', 'model_title': '标准台式振荡器', 'confirmed': True},
        }),
        event_factory(6, 'component.action', {
            'decision_id': 'd-c09', 'component_instance_id': 'inst-c09', 'component_id': 'C09',
            'status': 'submitted',
            'data': {'left': '宣传太夸张', 'right': '实际有效果'},
        }),
        event_factory(7, 'component.action', {
            'decision_id': 'd-c09b', 'component_instance_id': 'inst-c09b', 'component_id': 'C09',
            'status': 'submitted',
            'data': {'left': '手拿管子晃', 'right': '放上去自己震', 'selected_side': 'left'},
        }),
    ])
    claims = [
        fact('short-ctx', 'synthetic-event-3', incident_id='ep1', text='受访者一次大约混匀3-4管',
             source_quote='3-4', context_note='结合上一轮管数提问'),
        fact('ambig-sibling', 'synthetic-event-4', incident_id='ep1', text='不太清楚，可能很少擦',
             unresolved_critical_ambiguity=True, ambiguity_reason='受访者明确表示不清楚'),
        fact('c07m-ok', 'synthetic-event-5', incident_id='ep1', text='标准台式振荡器'),
        fact('c09-missing-side', 'synthetic-event-6', text='宣传太夸张'),
        fact('c09-ok', 'synthetic-event-7', text='手拿管子晃'),
    ]
    prog = project_progress(make_snapshot(events), claims)
    ep1 = next(u for u in prog['units'] if u['incident_id'] == 'ep1')
    assert ep1['online_status'] == 'provisionally_qualified'
    assert ep1['qualified_claim_ids'] == ['c07m-ok', 'short-ctx']
    assert ep1['candidate_claim_ids'] == ['ambig-sibling']
    assert ep1['origin'] == 'participant_confirmed_paraphrase'
    c09_miss = next(u for u in prog['units'] if 'c09-missing-side' in u['claim_ids'])
    assert c09_miss['online_status'] == 'candidate'
    c09_ok = next(u for u in prog['units'] if 'c09-ok' in u['claim_ids'])
    assert c09_ok['online_status'] == 'provisionally_qualified'


def test_reviewed_confirmation_overrides_prior_ambiguity_and_older_conflict(events, event_factory, make_snapshot):
    from interview_intelligence.context_evidence.curator.curator import project_curator_history

    events.extend([
        event_factory(2, 'participant.utterance.final', {'text': '平时用点动款'}),
        event_factory(3, 'participant.utterance.final', {'text': '好像也是台式'}),
        event_factory(4, 'claim.reviewed', {'claim_id': 'curator:c1', 'status': 'confirmed', 'text': '平时用点动款'}),
    ])
    pub = {
        'schema_version': '0.1', 'session_id': 'synthetic-session', 'based_on_event_seq': 3,
        'curator_version': 'evidence-curator-0.2',
        'candidate_claims': [
            {'claim_id': 'c1', 'text': '平时用点动款', 'level': 'L1', 'source_event_ids': ['synthetic-event-2'],
             'unresolved_critical_ambiguity': True, 'ambiguity_reason': '待核实'},
            {'claim_id': 'c2', 'text': '好像也是台式', 'level': 'L1', 'source_event_ids': ['synthetic-event-2'],
             'unresolved_critical_ambiguity': False},
        ],
        'topic_summaries': [],
        'conflicts': [
            {'description': 'c1 需确认', 'source_event_ids': ['synthetic-event-2'], 'claim_ids': ['c1']},
        ],
    }
    projected = {c['claim_id']: c for c in project_curator_history(make_snapshot(events), [pub])}
    # Explicit conflict.claim_ids must NOT contaminate unrelated sibling c2 sharing source_event_2.
    assert projected['curator:c2']['unresolved_conflict'] is False
    # Subsequent participant claim.reviewed(confirmed) overrides prior ambiguity and older conflict.
    assert projected['curator:c1']['unresolved_critical_ambiguity'] is False
    assert projected['curator:c1']['unresolved_conflict'] is False
    prog = project_progress(make_snapshot(events), list(projected.values()))
    assert all(u['online_status'] == 'provisionally_qualified' for u in prog['units'])


def test_segmented_quote_matches_across_ellipsis_and_component_list(events, event_factory, make_snapshot):
    events.extend([
        event_factory(2, 'participant.utterance.final', {'text': '去其他实验室借用'}),
        event_factory(3, 'participant.utterance.final', {'text': '一般也就几分钟，并不耗时'}),
        event_factory(4, 'component.action', {
            'decision_id': 'd-c08', 'component_instance_id': 'inst-c08', 'component_id': 'C08',
            'status': 'submitted', 'data': {'items': ['定时模式', '数字显示', '海绵底座']},
        }),
    ])
    claims = [
        fact('seg', 'synthetic-event-2', text='坏了会去借用且等待不久',
             source_quote='去其他实验室借用……一般也就几分钟'),
        fact('c08', 'synthetic-event-4', text='排序改进项',
             source_quote='定时模式；数字显示；海绵底座'),
    ]
    claims[0]['source_event_ids'] = ['synthetic-event-2', 'synthetic-event-3']
    prog = project_progress(make_snapshot(events), claims)
    assert all(u['online_status'] == 'provisionally_qualified' for u in prog['units'])
