"""Real HTTP/SQLite and 01/05 packages; explicitly synthetic native model.

These checks verify the architecture path, not interview or model quality.
"""
import io
import json
import wave
from uuid import uuid4

import pytest
from PIL import Image

from local_policy.policy import ModelTurn
from test_local_loop import native, send, internal
from test_components_runtime import action


CASES = [
    ('C02', 'T2', {'title': '一次混匀', 'text': '先放管再按压'}, {'title': '补充经历', 'text': '先确认盖子再按压'}),
    ('C05', 'T1', {'options': ['声音', '摆放']}, {'choice': '声音', 'other_text': ''}),
    ('C07b', 'T2', {'reference': '面向设备'}, {'reference': '面向设备', 'dx': .3, 'dy': -.4, 'unknown': False}),
    ('C08', 'T2', {'items': ['放管', '按压']}, {'items': ['检查盖子', '放管', '按压']}),
    ('C09', 'T1', {'left': '小管', 'right': '大管'}, {'left': '小管容易握住', 'right': '大管要扶稳'}),
    ('C09', 'T1', {'left': '价格更低', 'right': '价格相近'}, {'left': '价格更低', 'right': '价格相近', 'selected_side': 'right', 'explanation': '最近几次没有感到优惠'}),
    ('C10', 'T1', {'items': ['放管', '按压', '观察']}, {'groups': [{'name': '准备', 'items': ['放管']}, {'name': '操作', 'items': ['按压']}], 'ungrouped': ['观察']}),
]


@pytest.mark.parametrize('component_id', ['C04', 'C07a', 'C07b'])
def test_freehand_overlay_reaches_next_context(client, consented, native, component_id):
    prefix, headers = consented
    assert client.post(prefix+'/consent', headers=headers, json={'idempotency_key':str(uuid4()),'accepted':True,'image_upload':True}).status_code == 200
    image=io.BytesIO()
    Image.new('RGB',(200,120),'white').save(image,format='PNG')
    uploaded=client.post(prefix+'/images/upload',headers=headers,data={'idempotency_key':str(uuid4())},files={'file':('overlay.png',image.getvalue(),'image/png')})
    asset=uploaded.json()['images'][-1]['asset_id']
    component=display(client,consented,native,component_id,'T2',{})
    assert action(client,consented,component,'rendered').status_code == 200
    data={'asset_id':asset,'annotation_asset_id':asset,'source_asset_id':asset,'source_kind':'session','strokes':[[{'x':.1,'y':.2},{'x':.7,'y':.6}]]}
    result=action(client,consented,component,'submitted',data=data)
    assert result.status_code==200,result.text
    context=json.loads(native.messages[-1][1]['content'])
    assert not context['context_warnings']
    assert json.loads(context['current_input']['text'])['data']==data


def test_knowledge_video_import_records_system_source(client, consented, api_module, monkeypatch):
    from types import SimpleNamespace
    prefix,headers=consented
    assert client.post(prefix+'/consent',headers=headers,json={'idempotency_key':str(uuid4()),'accepted':True,'image_upload':True}).status_code==200
    source={'data':b'synthetic-container','media_type':'video/mp4','metadata':{'source_page':'https://example.test/reference'}}
    monkeypatch.setattr(api_module.app.state.knowledge_catalog,'for_study',lambda _:SimpleNamespace(asset=lambda _:source))
    monkeypatch.setattr(api_module,'probe_media',lambda *_:{'duration_seconds':4,'container':'mp4','streams':[]})
    body={'idempotency_key':str(uuid4())}
    path=prefix+'/knowledge/media/VIDEO-001'
    result=client.post(path,headers=headers,json=body)
    assert result.status_code==200,result.text
    media=result.json()['media'][-1]
    assert media['origin_type']=='knowledge_reference' and media['source_asset_id']=='VIDEO-001'
    event=next(e for e in result.json()['events'] if e['event_type']=='media.uploaded')
    assert event['actor']=='system'
    assert client.post(path,headers=headers,json=body).json()['media']==result.json()['media']


def display(client, participant, adapter, component_id, trigger, config):
    def response(messages, tools):
        current = json.loads(messages[1]['content'])['current_input']
        if current['kind'] == 'text' and not any(m['role'] == 'tool' for m in messages):
            arguments = {'component_id': component_id, 'trigger_type': trigger,
                'reason': '合成受访者明确请求该辅助', 'source_event_ids': [current['event_id']],
                'skippable': True, 'config': config}
            return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{
                'id': 'synthetic-display-' + current['event_id'], 'type': 'function',
                'function': {'name': 'show_component', 'arguments': json.dumps(arguments, ensure_ascii=False)}}]})
        return ModelTurn({'role': 'assistant', 'content': '这次操作已记录，您可以继续补充。'})
    adapter.response = response
    result = send(client, participant, '我想用辅助界面补充这次操作。')
    assert result.status_code == 200, result.text
    state = result.json()
    component = next((c for c in state['components'] if c['component_instance_id'] == state['active_component_id']), None)
    assert component and component['component_id'] == component_id, state
    return component


@pytest.mark.parametrize('component_id,trigger,config,data', CASES)
def test_structured_components_commit_before_context_and_survive_retry(
        client, consented, native, researcher, component_id, trigger, config, data):
    component = display(client, consented, native, component_id, trigger, config)
    assert component['config'] == config
    assert action(client, consented, component, 'submitted', data=data).status_code == 409
    count = len(native.messages)
    assert action(client, consented, component, 'rendered').status_code == 200
    assert action(client, consented, component, 'rendered').status_code == 200
    assert len(native.messages) == count
    prefix, headers = consented
    body = {'idempotency_key': str(uuid4()), 'component_version': '0.1', 'status': 'submitted', 'data': data}
    path = prefix + f"/components/{component['component_instance_id']}/actions"
    submitted = client.post(path, headers=headers, json=body)
    assert submitted.status_code == 200, submitted.text
    assert submitted.json()['active_component_id'] is None
    context = json.loads(native.messages[-1][1]['content'])
    assert context['current_input']['kind'] == 'component_action'
    assert not context['context_warnings'], context  # proves actual 05, not the fallback
    current = json.loads(context['current_input']['text'])
    assert current['data'] == data
    events = internal(client, consented, researcher)
    operation = next(e for e in events if e['event_id'] == context['current_input']['event_id'])
    assert operation['payload']['data'] == data
    assert operation['payload']['source_event_ids'] == component['source_event_ids']
    assert any(d['outcome'] == 'submitted' for d in context['recent_decisions'])
    count = len(native.messages)
    assert client.post(path, headers=headers, json=body).status_code == 200
    assert len(native.messages) == count
    recovered = client.post(prefix + '/recover', headers=headers, json={})
    assert recovered.status_code == 200
    restored = next(c for c in recovered.json()['components'] if c['component_instance_id'] == component['component_instance_id'])
    assert [a['status'] for a in restored['actions']] == ['rendered', 'submitted']
    revised = action(client, consented, component, 'submitted', data=data, supersedes_event_id=operation['event_id'])
    assert revised.status_code == 200, revised.text
    assert operation['event_id'] in json.loads(native.messages[-1][1]['content'])['current_input']['text']
    assert action(client, consented, component, 'submitted', data=data, supersedes_event_id=operation['event_id']).status_code == 409


@pytest.mark.parametrize('component_id', ['C04', 'C07a'])
def test_real_image_locator_flows_to_policy(client, consented, native, researcher, component_id):
    prefix, headers = consented
    image = io.BytesIO()
    Image.new('RGB', (80, 60), 'white').save(image, format='PNG')
    uploaded = client.post(prefix + '/images/upload', headers=headers,
        data={'idempotency_key': str(uuid4())}, files={'file': ('synthetic.png', image.getvalue(), 'image/png')})
    assert uploaded.status_code == 200, uploaded.text
    asset_id = uploaded.json()['images'][-1]['asset_id']
    component = display(client, consented, native, component_id, 'T2', {'asset_id': asset_id})
    assert action(client, consented, component, 'rendered').status_code == 200
    data = {'asset_id': asset_id, 'shape': 'box', 'x': .1, 'y': .2, 'width': .4, 'height': .3}
    result = action(client, consented, component, 'submitted', data=data)
    assert result.status_code == 200, result.text
    context = json.loads(native.messages[-1][1]['content'])
    assert not context['context_warnings']
    assert asset_id in context['current_input']['text']
    assert json.loads(context['current_input']['text'])['data'] == data
    assert action(client, consented, component, 'submitted', data={**data, 'x': .9},
        supersedes_event_id=context['current_input']['event_id']).status_code == 422


def test_media_is_playable_authorized_and_deleted_with_session(client, consented, native, api_module):
    prefix, headers = consented
    granted = client.post(prefix + '/consent', headers=headers, json={'idempotency_key': str(uuid4()),
        'accepted': True, 'audio_processing': True, 'audio_storage': True, 'image_upload': True})
    assert granted.status_code == 200, granted.text
    audio = io.BytesIO()
    with wave.open(audio, 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(8000)
        stream.writeframes(bytes(8000 * 2 * 2))
    uploaded = client.post(prefix + '/media/upload', headers=headers,
        data={'idempotency_key': str(uuid4())}, files={'file': ('synthetic.wav', audio.getvalue(), 'audio/wav')})
    assert uploaded.status_code == 200, uploaded.text
    asset_id = uploaded.json()['media'][-1]['asset_id']
    assert client.get(prefix + '/media/' + asset_id, headers=headers).content == audio.getvalue()
    assert client.get(prefix + '/media/' + asset_id).status_code in (401, 403, 404)
    component = display(client, consented, native, 'C11', 'T2', {'asset_id': asset_id})
    assert action(client, consented, component, 'rendered').status_code == 200
    data = {'asset_id': asset_id, 'start_seconds': .25, 'end_seconds': 1.5}
    result = action(client, consented, component, 'submitted', data=data)
    assert result.status_code == 200, result.text
    context = json.loads(native.messages[-1][1]['content'])
    assert not context['context_warnings']
    assert json.loads(context['current_input']['text'])['data'] == data
    assert client.delete(prefix, headers=headers).status_code == 200
    assert not (api_module.MEDIA / asset_id).exists()


def test_overview_commits_and_reaches_policy_before_session_end(client, consented, native, researcher):
    component = display(client, consented, native, 'C12', 'T2', {'summary': '需要保持试管稳定'})
    assert action(client, consented, component, 'rendered').status_code == 200
    result = action(client, consented, component, 'submitted', data={'summary': '混匀时需要扶稳试管'})
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'ended'
    context = json.loads(native.messages[-1][1]['content'])
    assert not context['context_warnings']
    assert json.loads(context['current_input']['text'])['data'] == {'summary': '混匀时需要扶稳试管'}
    events = internal(client, consented, researcher)
    operation = next(e for e in events if e['event_id'] == context['current_input']['event_id'])
    ended = next(e for e in events if e['event_type'] == 'session.ended')
    assert ended['sequence_no'] > operation['sequence_no']
    assert any(e['event_type'] == 'decision.requested' and operation['event_id'] in e['payload']['trigger_event_ids']
        and e['sequence_no'] < ended['sequence_no'] for e in events)


def test_invalid_payload_and_skip_do_not_forge_submission(client, consented, native, researcher):
    component = display(client, consented, native, 'C08', 'T2', {'items': ['放管']})
    assert action(client, consented, component, 'rendered').status_code == 200
    assert action(client, consented, component, 'submitted', data={'items': [123]}).status_code == 422
    assert action(client, consented, component, 'skipped').status_code == 200
    context = json.loads(native.messages[-1][1]['content'])
    assert 'skipped' in context['current_input']['text']
    assert not any(e['event_type'] == 'component.action' and e['payload'].get('status') == 'submitted'
        for e in internal(client, consented, researcher))


@pytest.mark.parametrize('data', [
    {'groups': [{'name': 'same', 'items': []}, {'name': 'same', 'items': []}]},
    {'groups': [{'name': 'steps', 'items': ['filter']}], 'ungrouped': ['filter']},
])
def test_grouping_does_not_accept_ambiguous_item_ownership(client, consented, native, data):
    component = display(client, consented, native, 'C10', 'T1', {'items': ['filter']})
    assert action(client, consented, component, 'rendered').status_code == 200
    assert action(client, consented, component, 'submitted', data=data).status_code == 422
