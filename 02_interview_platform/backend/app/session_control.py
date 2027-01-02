"""02 owns wrap-up and termination. Semantic choices arrive as native requests."""


def view(events, *, accepted=True, ended=False):
    wrap = None
    pending = None
    for e in events:
        if e['event_type'] == 'tool.receipt' and e['payload'].get('name') == 'session_control' and e['payload'].get('status') == 'succeeded':
            result = e['payload'].get('result', {})
            action = result.get('action')
            if action == 'offer_wrap_up':
                wrap = e['event_id']
            elif action == 'resume':
                wrap, pending = None, None
            elif action == 'end':
                pending = result
        if e['event_type'] in ('participant.utterance.final', 'participant.utterance.corrected', 'card.selected', 'component.action') and e['actor'] == 'participant' and e['payload'].get('status') != 'rendered':
            pending = None
    prior_consent = any(e['event_type'] == 'consent.recorded' and e['payload'].get('accepted') for e in events)
    return {'lifecycle': ('WITHDRAWN' if prior_consent else 'PRE_SESSION') if not accepted else 'ENDED' if ended else 'WRAPPING_UP' if wrap else 'ACTIVE',
            'wrap_up_event_id': wrap, 'pending_end': pending}


def tool(trigger_event_id):
    return {'type': 'function', 'function': {'name': 'session_control',
        'description': (
            'Manage wrap-up invitation, resuming active exploration, or ending on explicit participant consent. '
            'Use offer_wrap_up when topics are saturated or participant indicates nothing more to add (text = brief 1-3 point summary + ask for corrections/additions/consent to end, never a new detail probe). '
            'When lifecycle is WRAPPING_UP and participant adds new facts or corrections, call resume BEFORE asking follow-up questions. '
            'Confirmation of summary accuracy alone is NOT consent to end.'
        ),
        'parameters': {'type': 'object', 'additionalProperties': False,
            'required': ['action', 'trigger_event_id', 'text'],
            'properties': {
                'action': {'enum': ['offer_wrap_up', 'resume', 'end'],
                    'description': 'offer_wrap_up=summarize & invite wrap-up; resume=return WRAPPING_UP to ACTIVE on new facts/corrections; end=terminate after explicit agreement.'},
                'trigger_event_id': {'const': trigger_event_id},
                'text': {'type': 'string', 'minLength': 1, 'maxLength': 1200,
                    'description': 'For offer_wrap_up: brief 1-3 point summary + invite correction/addition/end (NO factual probe). For end: brief goodbye. For resume: short control note like "恢复探索".'},
                'wrap_up_event_id': {'type': 'string',
                    'description': 'Required with reason=participant_accepted_wrap_up: copy session_control.wrap_up_event_id from context.'},
                'acceptance_quote': {'type': 'string', 'minLength': 1,
                    'description': 'Verbatim substring from current_input.text expressing clear agreement to end.'},
                'reason': {'enum': ['participant_accepted_wrap_up', 'participant_immediate_stop'],
                    'description': 'Use participant_accepted_wrap_up after offer_wrap_up; use participant_immediate_stop only for explicit immediate stop phrases.'}},
            'allOf': [{'if': {'properties': {'action': {'const': 'end'}}},
                       'then': {'required': ['acceptance_quote', 'reason']}}]}}}


_BARE_CONFIRMATIONS = (
    '对', '是', '是的', '没错', '准确', '对的', '嗯', '好的', '好',
    '挺准确的', '很准确', '都准确', '都对', '对啊', '准确吧',
)
_ACCURACY_WORDS = ('准确', '没错', '记对了', '没记错', '说对了', '挺准', '很准', '对的')
_CLOSURE_CUES = (
    '结束', '收尾', '到这', '到这里', '可以了', '行了', '好了',
    '没有补充', '无补充', '没有其他', '没有别的', '没别的', '没补充',
    '没啥', '不用补', '不需要补', '不补', '差不多了', '就这样', '先这样',
    '拜拜', '再见', '没有了', '没了',
)


def _is_accuracy_only_quote(quote):
    normalized = quote.strip('。！! ，,、 ')
    if normalized in _BARE_CONFIRMATIONS:
        return True
    if any(word in normalized for word in _ACCURACY_WORDS):
        has_closure = any(cue in normalized for cue in _CLOSURE_CUES)
        has_bare_no = ('没有' in normalized and '没有错' not in normalized)
        if not has_closure and not has_bare_no:
            return True
    return False


def execute(api, events, state, trigger, args, decision_id):
    current = view(events, accepted=state['consent']['accepted'], ended=state['status'] == 'ended')
    if args['trigger_event_id'] != trigger['event_id'] or trigger['actor'] != 'participant':
        return {'error': 'invalid_control_source'}, 'denied'
    action = args['action']
    if action == 'end':
        quote = args['acceptance_quote'].strip()
        if (trigger['event_type'] not in ('participant.utterance.final', 'participant.utterance.corrected')
                or not quote or quote not in trigger['payload'].get('text', '')
                or _is_accuracy_only_quote(quote)):
            return {'error': 'explicit_end_agreement_required',
                    'instruction': '受访者仅确认准确而未明确同意结束或无补充。请直接口头询问是否还有补充或可以结束，勿调用 end。'}, 'denied'
        if args['reason'] == 'participant_immediate_stop' and quote.strip('。！! ') not in (
                '结束访谈', '结束', '我想结束', '不想继续', '我不想继续', '今天就到这里吧'):
            return {'error': 'immediate_stop_source_required'}, 'denied'
        if args['reason'] == 'participant_accepted_wrap_up' and (
                not current['wrap_up_event_id'] or args.get('wrap_up_event_id') != current['wrap_up_event_id']):
            return {
                'error': 'wrap_up_invitation_required',
                'instruction': '尚未完成正式 offer_wrap_up 工具邀请。请改调 session_control(action="offer_wrap_up")；若上一轮已口头总结过要点，text 只需简短一句请对方最终确认结束，严禁重念一遍长总结。',
            }, 'denied'
        # A closing speech is approved before ending; voice waits for actual
        # playout acknowledgement. Text delivery commits with the response.
    result = {'action': action, 'trigger_event_id': trigger['event_id'], 'decision_id': decision_id}
    if action in ('offer_wrap_up', 'end'):
        if state.get('active_component_id'):
            comp = next((c for c in state.get('components', []) if c['component_instance_id'] == state['active_component_id']), None)
            if comp:
                api.append(events, state['session_id'], 'component.action', {
                    'component_instance_id': comp['component_instance_id'],
                    'decision_id': comp.get('decision_id', decision_id),
                    'component_id': comp.get('component_id', 'C09'),
                    'component_version': comp.get('component_version', '0.1'),
                    'status': 'skipped',
                    'source_event_ids': comp.get('source_event_ids', [trigger['event_id']])
                }, 'participant', 'card')
        approved = api.append(events, state['session_id'], 'assistant.question.approved', {
            'stage': state['stage'], 'decision_id': decision_id, 'policy': 'local_policy',
            'action': api.NextAction(action_type='ask', reason='Session control', question=args['text'], evidence_gap='自由补充与结束意愿').model_dump()}, 'assistant', 'text')
        result['action_id'] = approved['event_id']
    if action == 'end':
        result.update(reason=args['reason'], wait_for_playout=trigger['modality'] == 'voice')
    return result, 'succeeded'


def finish(api, events, sid, result):
    if result.get('action') == 'end' and not result.get('wait_for_playout') and not any(e['event_type'] == 'session.ended' for e in events):
        api.append(events, sid, 'session.ended', {'reason': result['reason'],
            'trigger_event_id': result['trigger_event_id'], 'local_decision_id': result['decision_id']})


def register_routes(app, api):
    from fastapi import Header, HTTPException
    from pydantic import BaseModel, ConfigDict

    class Completion(BaseModel):
        model_config = ConfigDict(extra='forbid')
        idempotency_key: str
        action_id: str

    @app.post('/api/sessions/{sid}/voice/completion')
    async def completion(sid: str, req: Completion, authorization: str | None = Header(None), x_voice_worker_token: str | None = Header(None)):
        import hmac
        import os
        expected = os.getenv('VOICE_WORKER_TOKEN', '')
        if not expected or not x_voice_worker_token or not hmac.compare_digest(expected, x_voice_worker_token):
            raise HTTPException(403, 'Voice worker authentication required')
        async def run(db, events, state):
            if any(e['event_type'] == 'assistant.speech.completed' and e['payload']['action_id'] == req.action_id for e in events):
                return
            api.ensure_active(state)
            if not state['consent'].get('audio_processing') or state['action_id'] != req.action_id:
                raise HTTPException(409, 'Approved speech is no longer available')
            control = view(events)
            pending = control['pending_end']
            api.append(events, sid, 'assistant.speech.completed', {'action_id': req.action_id,
                'scope': 'worker_playout_completed_not_proof_of_attention'}, 'system', 'voice')
            if pending and pending['action_id'] == req.action_id:
                finish(api, events, sid, {**pending, 'wait_for_playout': False})
        return await api.mutate(sid, authorization, req, 'voice.completion', run)
