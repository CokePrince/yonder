"""Capability exposure and native argument repair; synthetic models, real 02/05."""
import json
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from local_policy.policy import ModelTurn

from backend.app.local_loop import tools_for
from test_local_loop import internal, native, send


def display_tool(state, **options):
    return next(t['function'] for t in tools_for(state, **options) if t['function']['name'] == 'show_component')


def test_assets_follow_consent_and_exclude_recording_fragments():
    state = {'images': [{'asset_id': 'image'}], 'media': [
        {'asset_id': 'recording', 'session_recording': True, 'consent_scope': 'audio_storage'},
        {'asset_id': 'audio', 'consent_scope': 'audio_storage'}], 'consent': {}}
    assert not {'C04', 'C07a', 'C11'} & set(display_tool(state)['parameters']['properties']['component_id']['enum'])
    state['consent'] = {'image_upload': True, 'audio_storage': True}
    display = display_tool(state)
    assert {'C04', 'C07a', 'C11'} <= set(display['parameters']['properties']['component_id']['enum'])
    branches = {b['properties']['component_id']['const']: b for b in display['parameters']['oneOf']}
    assert branches['C11']['properties']['config']['properties']['asset_id']['enum'] == ['audio']
    assert branches['C04']['properties']['config']['properties']['asset_id']['enum'] == ['image']
    assert 'C03' not in display_tool(state, review_available=False)['parameters']['properties']['component_id']['enum']
    assert 'C07m' not in display_tool(state)['parameters']['properties']['component_id']['enum']
    assert 'C07m' in display_tool(state, families_available=True)['parameters']['properties']['component_id']['enum']
    assert 'C07m' not in display_tool(
        {**state, 'study': {'knowledge_binding': {'status': 'bound'}}},
        families_available=False,
    )['parameters']['properties']['component_id']['enum']
    assert 'C07m' not in display_tool(
        {**state, 'components': [{'component_id': 'C07m', 'status': 'submitted',
                                  'actions': [{'status': 'submitted', 'data': {'confirmed': True}}]}]},
        families_available=True,
    )['parameters']['properties']['component_id']['enum']


def test_c07m_reads_kb_families_and_skips_component_directly(client, api_module, monkeypatch, native):
    from uuid import uuid4
    from backend.app.knowledge_provider import KnowledgeCatalog

    monkeypatch.delenv('KNOWLEDGE_TOPICS_PATH', raising=False)
    monkeypatch.setenv('KNOWLEDGE_AUTO_TOPICS', 'true')
    monkeypatch.setitem(api_module.app.state._state, 'knowledge_catalog', KnowledgeCatalog())

    created = client.post('/api/sessions', json={'idempotency_key': str(uuid4()), 'topic': '涡旋振荡器'})
    assert created.status_code == 200, created.text
    body = created.json()
    participant = (f"/api/sessions/{body['session_id']}", {'Authorization': f"Bearer {body['token']}"})
    prefix, headers = participant
    try:
        consent = client.post(prefix + '/consent', headers=headers, json={
            'idempotency_key': str(uuid4()), 'accepted': True,
            'audio_processing': False, 'audio_storage': False, 'image_upload': True,
        })
        assert consent.status_code == 200, consent.text

        families_res = client.get(f"{prefix}/knowledge/resources/families", headers=headers)
        assert families_res.status_code == 200, families_res.text
        families = families_res.json()['data']
        by_id = {item['id']: item for item in families}
        assert {'FAM-DESKTOP', 'FAM-MINI', 'FAM-MULTI'} <= set(by_id)
        photo_id = by_id['FAM-DESKTOP']['photo_id']
        asset_res = client.get(f"{prefix}/knowledge/assets/{photo_id}", headers=headers)
        assert asset_res.status_code == 200
        assert asset_res.headers['content-type'].startswith('image/')

        def dispatch_c07m(messages, tools):
            ctx = json.loads(messages[1]['content'])
            display = next(t['function'] for t in tools if t['function']['name'] == 'show_component')
            assert 'C07m' in display['parameters']['properties']['component_id']['enum']
            args = {
                'component_id': 'C07m', 'trigger_type': 'T2', 'reason': '确认机型类别',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
                'config': {'title': '平时用的是这款机型吗？', 'prompt': '点击右上角可切换不同机型'},
            }
            return ModelTurn({'role': 'assistant', 'content': '我调出了常见机型，您看平时用的是这款吗？', 'tool_calls': [{
                'id': 'c07m-1', 'type': 'function',
                'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)}}]})

        native.response = dispatch_c07m
        res = send(client, participant, '我平时在实验室用涡旋振荡器混匀样本。')
        assert res.status_code == 200, res.text
        snap = res.json()
        instance_id = snap['active_component_id']
        assert instance_id

        native.response = lambda messages, tools: ModelTurn({'role': 'assistant', 'content': '没关系，那您直接说说平时怎么操作的吧？'})
        skip_res = client.post(
            f"{prefix}/components/{instance_id}/actions",
            headers=headers,
            json={'idempotency_key': 'skip-c07m-1', 'component_version': '0.1', 'status': 'skipped'},
        )
        assert skip_res.status_code == 200, skip_res.text
        after = skip_res.json()
        assert after['active_component_id'] is None
        comp = next(c for c in after['components'] if c['component_instance_id'] == instance_id)
        assert comp['status'] == 'skipped'
    finally:
        client.delete(prefix, headers=headers)


@pytest.mark.parametrize('invalid', ['trigger', 'config'])
def test_wrong_comparison_arguments_receive_specific_feedback_and_retry(
        client, consented, native, researcher, invalid):
    observed = []

    def response(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {'component_id': 'C09', 'trigger_type': 'T1', 'reason': '用户要求左右对比',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
                'config': {'left': '点动', 'right': '连续'}}
        prior = [m for m in messages if m['role'] == 'tool']
        if prior:
            feedback = json.loads(prior[-1]['content'])
            observed.append(feedback)
            assert feedback['result']['allowed_trigger_types'] == ['T1']
            assert feedback['result']['config_schema']['properties']['left']['type'] == 'string'
        elif invalid == 'trigger':
            args['trigger_type'] = 'T2'
        else:
            args['config']['left'] = {'title': '点动'}
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{
            'id': 'fixed' if prior else 'invalid', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args)}}]})

    native.response = response
    result = send(client, consented, '我想把点动和连续两种方式放在左右两栏比较。')
    assert result.status_code == 200, result.text
    assert len(observed) == 1 and observed[0]['status'] == 'denied'
    events = internal(client, consented, researcher)
    assert [e['payload']['status'] for e in events if e['event_type'] == 'tool.receipt'] == ['denied', 'dispatched']
    component = next(c for c in result.json()['components'] if c['component_instance_id'] == result.json()['active_component_id'])
    assert component['component_id'] == 'C09' and component['config'] == {'left': '点动', 'right': '连续'}


def test_empty_candidate_options_are_rejected_by_model_contract():
    schema = display_tool({})['parameters']
    args = {'component_id': 'C05', 'trigger_type': 'T1', 'reason': '选择',
            'source_event_ids': ['e1'], 'skippable': True, 'config': {'options': []}}
    assert not Draft202012Validator(schema).is_valid(args)
    args['config']['options'] = ['点动', '连续']
    assert Draft202012Validator(schema).is_valid(args)


def test_missing_curator_candidate_schedules_without_claiming_display(
        client, consented, native, api_module, monkeypatch, researcher):
    scheduled = []

    async def schedule(*args, **kwargs):
        scheduled.append(kwargs)
        return True

    monkeypatch.setitem(api_module.app.state._state, 'planner_scheduler', SimpleNamespace(schedule_curator=schedule))

    def response(messages, tools):
        ctx = json.loads(messages[1]['content'])
        display = next(t['function'] for t in tools if t['function']['name'] == 'show_component')
        assert '候选尚未就绪' in display['description']
        args = {'component_id': 'C06', 'trigger_type': 'T2', 'reason': '用户要求整理核对',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True}
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{
            'id': 'prepare-review', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args)}}]})

    native.response = response
    result = send(client, consented, '我手会累，请整理一下供我核对。')
    assert result.status_code == 200, result.text
    assert scheduled and not result.json()['active_component_id']
    assert '可以继续说' in result.json()['next_action']['question']
    receipt = next(e['payload'] for e in internal(client, consented, researcher) if e['event_type'] == 'tool.receipt')
    assert receipt['status'] == 'denied' and receipt['result']['error'] == 'curator_candidate_unavailable'


def test_show_component_persists_non_empty_companion_text_only(client, consented, native):
    companion = '您先看下我整理的这段经历，有不准的地方直接改就行。'

    def dispatch_c02_with_text(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {
            'component_id': 'C02', 'trigger_type': 'T2', 'reason': '整理关键经历',
            'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
            'config': {'title': '混匀漏液经历', 'text': '离心管盖子没压紧时高速混匀会溅出。'},
        }
        return ModelTurn({'role': 'assistant', 'content': companion, 'tool_calls': [{
            'id': 'c02-with-text', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
        }]})

    native.response = dispatch_c02_with_text
    res1 = send(client, consented, '上次高速混匀时管盖没盖紧，液体溅出来了。')
    assert res1.status_code == 200, res1.text
    snap1 = res1.json()
    inst1 = snap1['active_component_id']
    assert inst1
    dispatched1 = next(e for e in snap1['events']
                       if e['event_type'] == 'component.dispatched'
                       and e['payload']['component_instance_id'] == inst1)
    decision_id_1 = dispatched1['payload']['decision_id']
    approved1 = [e for e in snap1['events']
                 if e['event_type'] == 'assistant.question.approved'
                 and e['payload'].get('decision_id') == decision_id_1]
    assert len(approved1) == 1
    assert approved1[0]['payload']['action']['question'] == companion
    assert snap1['next_action']['question'] == companion

    # Skip first component, then dispatch C02 with empty companion text -> no new assistant.question.approved.
    prefix, headers = consented
    native.response = lambda messages, tools: ModelTurn({'role': 'assistant', 'content': '好的，我们继续聊。'})
    skip_res = client.post(
        f"{prefix}/components/{inst1}/actions",
        headers=headers,
        json={'idempotency_key': 'skip-c02-companion', 'component_version': '0.1', 'status': 'skipped'},
    )
    assert skip_res.status_code == 200, skip_res.text
    approved_before = sum(1 for e in skip_res.json()['events'] if e['event_type'] == 'assistant.question.approved')

    def dispatch_c02_empty_text(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {
            'component_id': 'C02', 'trigger_type': 'T2', 'reason': '整理另一段经历',
            'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
            'config': {'title': '点动振动经历', 'text': '手按久了会发麻。'},
        }
        return ModelTurn({'role': 'assistant', 'content': '', 'tool_calls': [{
            'id': 'c02-empty-text', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
        }]})

    native.response = dispatch_c02_empty_text
    res2 = send(client, consented, '点动按久了手腕会发麻。')
    assert res2.status_code == 200, res2.text
    snap2 = res2.json()
    inst2 = snap2['active_component_id']
    assert inst2 and inst2 != inst1
    dispatched2 = next(e for e in snap2['events']
                       if e['event_type'] == 'component.dispatched'
                       and e['payload']['component_instance_id'] == inst2)
    decision_id_2 = dispatched2['payload']['decision_id']
    approved2 = [e for e in snap2['events']
                 if e['event_type'] == 'assistant.question.approved'
                 and e['payload'].get('decision_id') == decision_id_2]
    assert approved2 == []
    assert sum(1 for e in snap2['events'] if e['event_type'] == 'assistant.question.approved') == approved_before


def test_show_component_with_empty_companion_uses_config_prompt(client, consented, native):
    prompt_text = '对照一下两侧感受，哪边更贴近您的实际体验？'

    def dispatch_c09_empty_companion(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {
            'component_id': 'C09', 'trigger_type': 'T1', 'reason': '观点对比',
            'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
            'config': {'title': '宣传 vs 实际', 'prompt': prompt_text, 'left': '宣传半个月见效', 'right': '实际较慢'},
        }
        return ModelTurn({'role': 'assistant', 'content': '', 'tool_calls': [{
            'id': 'c09-empty-content', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
        }]})

    native.response = dispatch_c09_empty_companion
    res = send(client, consented, '宣传上说半个月出效果，但实际上没那么快。')
    assert res.status_code == 200, res.text
    snap = res.json()
    inst = snap['active_component_id']
    assert inst
    dispatched = next(e for e in snap['events'] if e['event_type'] == 'component.dispatched' and e['payload']['component_instance_id'] == inst)
    decision_id = dispatched['payload']['decision_id']
    approved = [e for e in snap['events'] if e['event_type'] == 'assistant.question.approved' and e['payload'].get('decision_id') == decision_id]
    assert len(approved) == 1
    assert approved[0]['payload']['action']['question'] == prompt_text



def test_c07a_auto_backfills_asset_id_from_confirmed_c07m_family(client, api_module, monkeypatch, native):
    from uuid import uuid4
    from backend.app.knowledge_provider import KnowledgeCatalog

    monkeypatch.delenv('KNOWLEDGE_TOPICS_PATH', raising=False)
    monkeypatch.setenv('KNOWLEDGE_AUTO_TOPICS', 'true')
    monkeypatch.setitem(api_module.app.state._state, 'knowledge_catalog', KnowledgeCatalog())

    created = client.post('/api/sessions', json={'idempotency_key': str(uuid4()), 'topic': '涡旋振荡器'})
    assert created.status_code == 200, created.text
    body = created.json()
    participant = (f"/api/sessions/{body['session_id']}", {'Authorization': f"Bearer {body['token']}"})
    prefix, headers = participant
    try:
        consent = client.post(prefix + '/consent', headers=headers, json={
            'idempotency_key': str(uuid4()), 'accepted': True,
            'audio_processing': False, 'audio_storage': False, 'image_upload': True,
        })
        assert consent.status_code == 200, consent.text

        def dispatch_c07m(messages, tools):
            ctx = json.loads(messages[1]['content'])
            args = {
                'component_id': 'C07m', 'trigger_type': 'T2', 'reason': '确认机型类别',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
                'config': {'title': '平时用的是这款机型吗？', 'prompt': '确认或切换机型'},
            }
            return ModelTurn({'role': 'assistant', 'content': '先确认一下您常用的机型。', 'tool_calls': [{
                'id': 'c07m-confirm-1', 'type': 'function',
                'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
            }]})

        native.response = dispatch_c07m
        res_m = send(client, participant, '我平时用台式旋钮那款涡旋振荡器。')
        assert res_m.status_code == 200, res_m.text
        c07m_id = res_m.json()['active_component_id']
        assert c07m_id

        render_res = client.post(
            f"{prefix}/components/{c07m_id}/actions",
            headers=headers,
            json={'idempotency_key': 'render-c07m-1', 'component_version': '0.1', 'status': 'rendered'},
        )
        assert render_res.status_code == 200, render_res.text

        native.response = lambda messages, tools: ModelTurn({'role': 'assistant', 'content': '明白了，您具体觉得哪个部位不顺手？'})
        submit_m = client.post(
            f"{prefix}/components/{c07m_id}/actions",
            headers=headers,
            json={
                'idempotency_key': 'submit-c07m-1', 'component_version': '0.1', 'status': 'submitted',
                'data': {'machine_type': 'FAM-DESKTOP', 'confirmed': True},
            },
        )
        assert submit_m.status_code == 200, submit_m.text

        def dispatch_c07a_without_asset(messages, tools):
            ctx = json.loads(messages[1]['content'])
            args = {
                'component_id': 'C07a', 'trigger_type': 'T2', 'reason': '圈出不顺手部位',
                'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
                'config': {'title': '标出容易晃动的位置', 'prompt': '在图上画一下'},
            }
            return ModelTurn({'role': 'assistant', 'content': '您可以在图上直接标出来。', 'tool_calls': [{
                'id': 'c07a-auto-1', 'type': 'function',
                'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
            }]})

        native.response = dispatch_c07a_without_asset
        res_a = send(client, participant, '就是上面那个橡皮头和底座边上容易晃。')
        assert res_a.status_code == 200, res_a.text
        snap_a = res_a.json()
        c07a_id = snap_a['active_component_id']
        assert c07a_id
        c07a_comp = next(c for c in snap_a['components'] if c['component_instance_id'] == c07a_id)
        assert c07a_comp['component_id'] == 'C07a'
        assert c07a_comp['config']['asset_id'] == 'PHOTO-003'
    finally:
        client.delete(prefix, headers=headers)


def test_c07a_vision_attaches_overlay_and_falls_back_on_http_400(client, consented, native):
    import io
    from uuid import uuid4
    from PIL import Image
    from backend.app.api_trace import _redact_wire_for_trace

    prefix, headers = consented
    assert client.post(prefix + '/consent', headers=headers, json={
        'idempotency_key': str(uuid4()), 'accepted': True, 'image_upload': True, 'third_party_model': True,
    }).status_code == 200

    buf = io.BytesIO()
    Image.new('RGB', (160, 120), 'white').save(buf, format='PNG')
    up = client.post(prefix + '/images/upload', headers=headers,
        data={'idempotency_key': str(uuid4())}, files={'file': ('overlay.png', buf.getvalue(), 'image/png')})
    assert up.status_code == 200, up.text
    asset_id = up.json()['images'][-1]['asset_id']

    def dispatch_c07a(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {
            'component_id': 'C07a', 'trigger_type': 'T2', 'reason': '圈出部位',
            'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
            'config': {'title': '圈出易出问题部位', 'prompt': '在图上圈出'},
        }
        return ModelTurn({'role': 'assistant', 'content': '请圈出位置。', 'tool_calls': [{
            'id': 'c07a-vis-1', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
        }]})

    native.response = dispatch_c07a
    dispatched = send(client, consented, '我标一下容易出问题的地方。')
    assert dispatched.status_code == 200, dispatched.text
    comp_id = dispatched.json()['active_component_id']
    assert client.post(f"{prefix}/components/{comp_id}/actions", headers=headers,
        json={'idempotency_key': str(uuid4()), 'component_version': '0.1', 'status': 'rendered'}).status_code == 200

    # 1) Vision-capable adapter receives multimodal image_url block
    native.supports_vision = True
    native.response = lambda messages, tools: ModelTurn({'role': 'assistant', 'content': '我看到图上圈出的2处位置了。'})
    submitted = client.post(f"{prefix}/components/{comp_id}/actions", headers=headers, json={
        'idempotency_key': str(uuid4()), 'component_version': '0.1', 'status': 'submitted',
        'data': {
            'asset_id': asset_id, 'annotation_asset_id': asset_id,
            'source_asset_id': asset_id, 'source_kind': 'session',
            'strokes': [[{'x': 0.4, 'y': 0.3}, {'x': 0.5, 'y': 0.35}], [{'x': 0.6, 'y': 0.6}, {'x': 0.65, 'y': 0.65}]],
        },
    })
    assert submitted.status_code == 200, submitted.text
    user_content = native.messages[-1][1]['content']
    assert isinstance(user_content, list)
    assert user_content[0]['type'] == 'text'
    assert user_content[1]['type'] == 'image_url'
    assert user_content[1]['image_url']['url'].startswith('data:image/png;base64,')
    assert user_content[1]['image_url']['detail'] == 'high'

    # 2) Trace redaction replaces inline base64 payload with compact placeholder
    redacted = _redact_wire_for_trace({'messages': [{'role': 'user', 'content': [
        user_content[0],
        {'type': 'image_url', 'image_url': {'url': user_content[1]['image_url']['url'], 'detail': 'high'}},
    ]}]})
    assert redacted['messages'][0]['content'][1]['image_url']['url'].startswith('data:image/png;base64,<omitted ')

    # 3) Non-vision model rejecting with HTTP 400 automatically retries text-only
    native.supports_vision = False
    native.response = dispatch_c07a
    dispatched2 = send(client, consented, '我再标一次。')
    comp_id2 = dispatched2.json()['active_component_id']
    assert client.post(f"{prefix}/components/{comp_id2}/actions", headers=headers,
        json={'idempotency_key': str(uuid4()), 'component_version': '0.1', 'status': 'rendered'}).status_code == 200
    native.supports_vision = True
    seen_contents = []
    def reject_vision_then_accept_text(messages, tools):
        seen_contents.append(messages[1]['content'])
        if isinstance(messages[1]['content'], list):
            raise ValueError('Model HTTP 400')
        return ModelTurn({'role': 'assistant', 'content': '收到，你圈出的这几处分别对应什么问题？'})
    native.response = reject_vision_then_accept_text
    submitted2 = client.post(f"{prefix}/components/{comp_id2}/actions", headers=headers, json={
        'idempotency_key': str(uuid4()), 'component_version': '0.1', 'status': 'submitted',
        'data': {
            'asset_id': asset_id, 'annotation_asset_id': asset_id,
            'source_asset_id': asset_id, 'source_kind': 'session',
            'strokes': [[{'x': 0.2, 'y': 0.2}, {'x': 0.3, 'y': 0.3}]],
        },
    })
    assert submitted2.status_code == 200, submitted2.text
    assert len(seen_contents) == 2
    assert isinstance(seen_contents[0], list) and isinstance(seen_contents[1], str)
    assert submitted2.json()['next_action']['question'] == '收到，你圈出的这几处分别对应什么问题？'


def test_topic_slots_intersect_available_assets_and_allow_removing_last_component():
    state = {"study": {"enabled_components": ["C09", "C11"]}}
    params = display_tool(state)["parameters"]
    assert params["properties"]["component_id"]["enum"] == ["C09"]
    assert [branch["properties"]["component_id"]["const"] for branch in params["oneOf"]] == ["C09"]
    for mounted in ([], ["C11"], ["C03"]):
        state["study"]["enabled_components"] = mounted
        assert "show_component" not in [t["function"]["name"] for t in tools_for(state, review_available=False)]
