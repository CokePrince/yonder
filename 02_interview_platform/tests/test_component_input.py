"""Synthetic native model requests through the real local-loop and event store."""
import json

import pytest
from local_policy.policy import ModelTurn
from test_local_loop import native, send, internal
from test_components_runtime import dispatch_review


def request_for(args):
    def response(messages, tools):
        if any(m['role'] == 'tool' for m in messages):
            return ModelTurn({'role': 'assistant', 'content': '好的，我们继续。'})
        context = json.loads(messages[1]['content'])
        assert context['active_component']['component_instance_id'] == args['component_instance_id']
        assert 'submit_component' in [t['function']['name'] for t in tools]
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'submit', 'type': 'function',
            'function': {'name': 'submit_component', 'arguments': json.dumps(args, ensure_ascii=False)}}]})
    return response


def test_oral_review_submission_has_original_source_no_fake_render(client, consented, native, researcher, semantic_candidates):
    component = dispatch_review(client, consented, native)
    native.response = request_for({'component_instance_id': component['component_instance_id'], 'action': 'confirm', 'text': '只有偶尔声音明显'})
    result = send(client, consented, '改成只有偶尔声音明显，对的')
    assert result.status_code == 200
    events = internal(client, consented, researcher)
    source = next(e for e in events if e['event_type'] == 'participant.utterance.final' and e['payload']['text'] == '改成只有偶尔声音明显，对的')
    actions = [e for e in events if e['event_type'] == 'component.action']
    assert len(actions) == 1
    assert actions[0]['payload']['source_event_id'] == source['event_id']
    assert actions[0]['payload']['input_modality'] == 'text'
    assert actions[0]['payload']['data'] == {'review_status': 'confirmed', 'text': '只有偶尔声音明显'}
    assert actions[0]['payload']['status'] == 'submitted'
    assert next(e for e in events if e['event_type'] == 'tool.receipt' and e['payload']['name'] == 'submit_component')['payload']['status'] == 'succeeded'


def test_invalid_selection_is_denied(client, consented, native, researcher, semantic_candidates):
    component = dispatch_review(client, consented, native)
    native.response = request_for({'component_instance_id': component['component_instance_id'], 'action': 'select', 'choice': '随意'})
    assert send(client, consented, '这个').status_code == 200
    events = internal(client, consented, researcher)
    assert not [e for e in events if e['event_type'] == 'component.action']
    assert next(e for e in events if e['event_type'] == 'tool.receipt' and e['payload']['name'] == 'submit_component')['payload']['status'] == 'denied'


def test_topic_selection_from_text(client, consented, native, researcher):
    assert send(client, consented, '我每天混匀试管').status_code == 200
    def show(messages, tools):
        if any(m['role'] == 'tool' for m in messages):
            return ModelTurn({'role': 'assistant', 'content': '可以选择或继续说。'})
        ctx = json.loads(messages[1]['content'])
        args = {'component_id': 'C03', 'trigger_type': 'T1', 'reason': '用户请求提示',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True}
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{'id': 'show', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args)}}]})
    native.response = show
    shown = send(client, consented, '我想看回顾').json()
    component = next(c for c in shown['components'] if c['component_instance_id'] == shown['active_component_id'])
    choice = component['choices'][0]
    native.response = request_for({'component_instance_id': component['component_instance_id'], 'action': 'select', 'choice': choice})
    assert send(client, consented, '第一项').status_code == 200
    events = internal(client, consented, researcher)
    selected = next(e for e in events if e['event_type'] == 'card.selected' and e['payload'].get('choice') == choice)
    source = next(e for e in events if e['event_type'] == 'participant.utterance.final' and e['payload']['text'] == '第一项')
    assert selected['payload']['source_event_id'] == source['event_id']
    assert selected['payload']['input_modality'] == 'text'


def test_ambiguous_review_can_be_clarified_next_turn(client, consented, native, researcher, semantic_candidates):
    component = dispatch_review(client, consented, native)
    def clarify(messages, tools):
        assert json.loads(messages[1]['content'])['active_component']['component_instance_id'] == component['component_instance_id']
        return ModelTurn({'role': 'assistant', 'content': '您是想确认还是修改？'})
    native.response = clarify
    assert send(client, consented, '这个').status_code == 200
    native.response = request_for({'component_instance_id': component['component_instance_id'], 'action': 'reject'})
    assert send(client, consented, '我不认可').status_code == 200
    events = internal(client, consented, researcher)
    review = next(e for e in events if e['event_type'] == 'component.action')
    assert review['payload']['data']['review_status'] == 'rejected'
