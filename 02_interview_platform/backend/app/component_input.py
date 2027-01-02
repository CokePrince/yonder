"""Deterministic execution of a participant's model-interpreted component input."""

from copy import deepcopy

from .component_contracts import DATA, validate_data, contract_result

TOOL = {"type": "function", "function": {
    "name": "submit_component",
    "description": "将受访者本轮明确的口述/文字指令实际提交给活动组件。C03选择须由本轮选项文字、唯一描述或序号指明，多选项下只说那个/这个必须先澄清，不得按最近话题猜选项。C06支持确认、修改确认、拒绝、不确定或跳过。原话是待执行请求，必须取得本工具成功回执才能说已选择/保存。",
    "parameters": {"type": "object", "additionalProperties": False,
        "required": ["component_instance_id", "action"],
        "properties": {"component_instance_id": {"type": "string", "minLength": 1},
            "action": {"enum": ["select", "skip", "confirm", "reject", "uncertain"],
                "description": "C03: select or skip. C06: confirm, reject, uncertain, or skip. Only submit when the participant intent is clear."},
            "choice": {"type": "string", "minLength": 1, "description": "For C03 select only: copy exactly one value from active_component.choices."},
            "text": {"type": "string", "minLength": 1, "maxLength": 10000, "description": "For C06 only: the participant-edited review text; omit to retain candidate_text. Never invent an edit."}}}}}


def active_before(api, sid, state, trigger):
    if trigger['event_type'] not in ('participant.utterance.final', 'participant.utterance.corrected'):
        return None
    events = state['events']
    index = next((i for i, e in enumerate(events) if e['event_id'] == trigger['event_id']), None)
    if index is None:
        return None
    before = api.snapshot(sid, events[:index], state['study'])
    instance = before['active_component_id']
    component = next((c for c in before['components'] if c['component_instance_id'] == instance), None)
    if not component or component['component_id'] not in ('C03', 'C06', *DATA):
        return None
    if any(e['event_type'] in ('card.selected', 'component.action', 'card.shown', 'component.dispatched',
                                'participant.utterance.final', 'participant.utterance.corrected', 'session.ended')
           and not (e['event_type'] == 'component.action' and e['payload'].get('status') == 'rendered')
           for e in events[index + 1:]):
        return None
    if any(e['event_type'] == 'participant.utterance.corrected' and
           e['payload'].get('correction_of') in component.get('source_event_ids', []) for e in events):
        return None
    return component


def model_view(component):
    return {k: component[k] for k in ('component_instance_id', 'component_id', 'choices', 'candidate_text', 'config') if k in component}


def tool_for(component):
    tool = deepcopy(TOOL)
    component_id = component['component_id']
    if component_id in DATA:
        function = tool['function']
        function['description'] = (
            "受访者通过口述或文字直接表达对当前活动组件的内容填写、修改或跳过时，调用本工具代其提交或跳过，代替手动点击操作。"
            "action为submit时必填data（按组件结构填入受访者所述内容）；若受访者明确跳过或放弃填写则action为skip。"
        )
        properties = function['parameters']['properties']
        properties['component_instance_id'] = {'const': component['component_instance_id']}
        properties['action'] = {'enum': ['submit', 'skip']}
        properties['data'] = deepcopy(DATA[component_id])
        properties.pop('text', None)
        properties.pop('choice', None)
    return tool


def execute(api, sid, events, component, trigger, args):
    if not component or args['component_instance_id'] != component['component_instance_id']:
        raise ValueError('component unavailable')
    action = args['action']
    source = {'source_event_id': trigger['event_id'], 'input_modality': trigger.get('modality', 'text')}
    if component['component_id'] == 'C03':
        if action == 'skip' and 'choice' not in args and 'text' not in args and 'data' not in args:
            payload = {'control': 'skip', 'stage': component['stage'], 'card_id': component['card_id'],
                       'exposure_id': component['dispatch_event_id'], 'trigger_type': component.get('trigger_type'), **source}
        elif action == 'select' and args.get('choice') in component['choices'] and 'text' not in args:
            choice = args['choice']
            payload = {'card_id': component['card_id'], 'choice': choice, 'stage': component['stage'],
                       'source_knowledge_ids': component['source_knowledge_ids'], 'trigger_type': component.get('trigger_type'),
                       'prompt_origin': 'aided_recognition', 'exposure_id': component['dispatch_event_id'],
                       'choice_sources': [v for v in component.get('choice_sources', []) if v['text'] == choice], **source}
        else:
            raise ValueError('invalid selection')
        event = api.append(events, sid, 'card.selected', payload, 'participant', source['input_modality'])
    elif component['component_id'] == 'C06':
        if 'choice' in args or action not in ('skip', 'confirm', 'reject', 'uncertain') or (action == 'skip' and 'text' in args):
            raise ValueError('invalid review')
        payload = {'component_instance_id': component['component_instance_id'], 'decision_id': component['decision_id'],
                   'component_id': 'C06', 'component_version': component['component_version'],
                   'status': 'skipped' if action == 'skip' else 'submitted',
                   'source_event_ids': component['source_event_ids'], **source}
        if component.get('candidate_claim_id'):
            payload['candidate_claim_id'] = component['candidate_claim_id']
        if action != 'skip':
            review = {'confirm': 'confirmed', 'reject': 'rejected', 'uncertain': 'uncertain'}[action]
            text = args.get('text', component['candidate_text']).strip()
            if not text:
                raise ValueError('empty review')
            payload.update(data={'review_status': review, 'text': text},
                           input_contract_result={'confirmed': 'confirmed_intent', 'rejected': 'rejected', 'uncertain': 'unresolved'}[review])
            if component.get('candidate_claim_id') and text == component.get('candidate_text'):
                api.append(events, sid, 'claim.reviewed', {'claim_id': component['candidate_claim_id'],
                    'status': review, 'text': text}, 'participant', source['input_modality'])
            elif component.get('candidate_claim_id'):
                prior_actions = [a for a in component.get('actions', []) if a.get('status') == 'submitted']
                latest = prior_actions[-1] if prior_actions else None
                if latest and latest.get('data', {}).get('review_status') == 'confirmed' and latest.get('data', {}).get('text') == component.get('candidate_text'):
                    api.append(events, sid, 'claim.reviewed', {'claim_id': component['candidate_claim_id'],
                        'status': 'uncertain', 'text': component['candidate_text']}, 'participant', source['input_modality'])
        event = api.append(events, sid, 'component.action', payload, 'participant', source['input_modality'])
    else:
        if action not in ('submit', 'skip') or (action == 'skip' and 'data' in args) or (action == 'submit' and 'data' not in args):
            raise ValueError('invalid component action')
        payload = {'component_instance_id': component['component_instance_id'], 'decision_id': component['decision_id'],
                   'component_id': component['component_id'], 'component_version': component['component_version'],
                   'status': 'skipped' if action == 'skip' else 'submitted',
                   'source_event_ids': component['source_event_ids'], **source}
        if action == 'submit':
            try:
                state = api.snapshot(sid, events)
                validate_data(component['component_id'], args['data'], component.get('config', {}), state, lambda asset: api.asset_duration(asset, api.MEDIA))
            except Exception as exc:
                raise ValueError('invalid component data') from exc
            data = args['data']
            payload.update(data=data, input_contract_result=contract_result(component['component_id'], data))
        event = api.append(events, sid, 'component.action', payload, 'participant', source['input_modality'])
    return {'component_instance_id': component['component_instance_id'], 'event_id': event['event_id'], 'status': 'skipped' if action == 'skip' else 'submitted'}
