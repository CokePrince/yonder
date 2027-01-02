"""Real HTTP/SQLite/01/05, synthetic native model; no prompt modifications."""
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from local_policy.policy import ModelTurn, NativeChatAdapter
from test_local_loop import native, send, internal
from test_curator_runtime import configured


@pytest.fixture(autouse=True)
def adaptive_closure(monkeypatch):
    monkeypatch.setenv('ADAPTIVE_CLOSURE_ENABLED', 'true')


def retain_record(client, participant, researcher, name):
    base = participant[0].replace('/api/', '/api/research/') + '/record'
    response = client.get(base, headers=researcher)
    assert response.status_code == 200, response.text
    record = response.json()
    directory = os.getenv('VALIDATION_RECORD_DIR')
    if directory:
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        (target / (name + '.json')).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding='utf-8')
        html = client.get(base + '?format=html', headers=researcher)
        assert html.status_code == 200
        (target / (name + '.html')).write_text(html.text, encoding='utf-8')
    return record


def request(messages, action, **extra):
    context = json.loads(messages[1]['content'])
    args = {'action': action, 'trigger_event_id': context['current_input']['event_id'],
            'text': '还有想补充或纠正的吗？没有的话，可以结束吗？', **extra}
    return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{
        'id': str(uuid4()), 'type': 'function', 'function': {'name': 'session_control', 'arguments': json.dumps(args)}}]})


def offer(native, client, participant):
    native.response = lambda messages, tools: request(messages, 'offer_wrap_up')
    result = send(client, participant, '我觉得主要情况说完了')
    assert result.status_code == 200, result.text
    assert result.json()['lifecycle'] == 'WRAPPING_UP'
    context = json.loads(native.messages[-1][1]['content'])
    return result.json()


def end_response(messages, tools):
    if messages[-1]['role'] == 'tool':
        return ModelTurn({'role': 'assistant', 'content': '我们可以继续，您也可以随时结束。'})
    context = json.loads(messages[1]['content'])
    return request(messages, 'end', reason='participant_accepted_wrap_up',
                   acceptance_quote=context['current_input']['text'],
                   wrap_up_event_id=context['session_control']['wrap_up_event_id'], text='谢谢您的分享。')


def test_offer_explicit_acceptance_and_single_termination(client, consented, native, researcher):
    offer(native, client, consented)
    native.response = end_response
    result = send(client, consented, '没有补充了，可以结束')
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'ended'
    assert result.json()['lifecycle'] == 'ENDED'
    events = internal(client, consented, researcher)
    ended = [e for e in events if e['event_type'] == 'session.ended']
    assert len(ended) == 1
    assert ended[0]['payload']['trigger_event_id']
    assert send(client, consented, '重试结束').status_code == 409
    retain_record(client, consented, researcher, 'explicit-end')


def test_accuracy_confirmation_is_not_end_agreement(client, consented, native, researcher):
    offer(native, client, consented)
    native.response = end_response
    for phrase in ('准确', '你前面总结得挺准确的。'):
        result = send(client, consented, phrase)
        assert result.status_code == 200, result.text
        assert result.json()['status'] == 'active'
        assert result.json()['lifecycle'] == 'WRAPPING_UP'
        assert not any(e['event_type'] == 'session.ended' for e in internal(client, consented, researcher))
        assert json.loads(native.messages[-1][-1]['content'])['status'] == 'denied'


def test_new_disclosure_resumes_and_record_exports_progress(client, consented, native, researcher):
    offer(native, client, consented)
    def resume(messages, tools):
        if messages[-1]['role'] == 'tool':
            return ModelTurn({'role': 'assistant', 'content': '那次发生了什么？'})
        return request(messages, 'resume')
    native.response = resume
    result = send(client, consented, '还有一次设备停转的经历')
    assert result.status_code == 200, result.text
    assert result.json()['lifecycle'] == 'ACTIVE'
    prefix = consented[0].replace('/api/', '/api/research/')
    record = client.get(prefix + '/record', headers=researcher)
    assert record.status_code == 200, record.text
    assert record.json()['progress']['recent_gain_band'] == 'unknown'
    assert record.json()['progress']['offline_veu_validated'] is None
    assert client.get(prefix + '/record?format=html', headers=researcher).status_code == 200


def test_voice_end_waits_for_authenticated_playout_and_deduplicates(client, consented, native, researcher, monkeypatch):
    prefix, headers = consented
    monkeypatch.setenv('VOICE_WORKER_TOKEN', 'synthetic-worker')
    voice_headers = {**headers, 'X-Voice-Worker-Token': 'synthetic-worker'}
    enabled = client.post(prefix + '/consent', headers=headers, json={
        'idempotency_key': str(uuid4()), 'accepted': True, 'audio_processing': True,
        'audio_storage': False, 'image_upload': True})
    assert enabled.status_code == 200
    offer(native, client, consented)
    native.response = end_response
    result = send(client, (prefix, voice_headers), '没有补充，可以结束', modality='voice')
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'active'
    action_id = result.json()['action_id']
    body = {'idempotency_key': str(uuid4()), 'action_id': action_id}
    assert client.post(prefix + '/voice/completion', headers=headers, json=body).status_code == 403
    monkeypatch.setenv('VOICE_WORKER_TOKEN', 'synthetic-worker')
    voice_headers = {**headers, 'X-Voice-Worker-Token': 'synthetic-worker'}
    for _ in range(2):
        response = client.post(prefix + '/voice/completion', headers=voice_headers, json=body)
        assert response.status_code == 200, response.text
        assert response.json()['status'] == 'ended'
    assert len([e for e in internal(client, consented, researcher) if e['event_type'] == 'session.ended']) == 1


def test_new_voice_input_cancels_pending_end(client, consented, native, monkeypatch):
    prefix, headers = consented
    monkeypatch.setenv('VOICE_WORKER_TOKEN', 'synthetic-worker')
    voice_participant = (prefix, {**headers, 'X-Voice-Worker-Token': 'synthetic-worker'})
    client.post(prefix + '/consent', headers=headers, json={'idempotency_key': str(uuid4()),
        'accepted': True, 'audio_processing': True, 'audio_storage': False, 'image_upload': True})
    offer(native, client, consented)
    native.response = end_response
    pending = send(client, voice_participant, '可以结束了', modality='voice').json()
    native.response = lambda messages, tools: request(messages, 'resume') if messages[-1]['role'] != 'tool' else ModelTurn({'role': 'assistant', 'content': '请继续。'})
    assert send(client, voice_participant, '等等还有件事', modality='voice').json()['status'] == 'active'
    monkeypatch.setenv('VOICE_WORKER_TOKEN', 'synthetic-worker')
    result = client.post(prefix + '/voice/completion', headers={**headers, 'X-Voice-Worker-Token': 'synthetic-worker'},
                         json={'idempotency_key': str(uuid4()), 'action_id': pending['action_id']})
    assert result.status_code == 409


def test_native_transport_can_request_control_without_adapter_annotations(client, consented, native, api_module, monkeypatch):
    def transport(body):
        turn = request(body['messages'], 'offer_wrap_up')
        return {'choices': [{'finish_reason': 'tool_calls', 'message': turn.message}]}
    adapter = NativeChatAdapter('synthetic', transport)
    adapter.external = False
    monkeypatch.setattr(api_module.app.state, 'local_policy_adapter', adapter)
    result = send(client, consented, '主要情况已经说完')
    assert result.status_code == 200, result.text
    assert result.json()['lifecycle'] == 'WRAPPING_UP'


def test_control_is_opt_in_and_direct_exit_survives(client, consented, native, monkeypatch):
    monkeypatch.delenv('ADAPTIVE_CLOSURE_ENABLED')
    def response(messages, tools):
        assert 'session_control' not in [t['function']['name'] for t in tools]
        return ModelTurn({'role': 'assistant', 'content': '您想继续谈些什么？'})
    native.response = response
    assert send(client, consented, '还想补充一点').json()['status'] == 'active'
    assert send(client, consented, '结束访谈').json()['status'] == 'ended'


@pytest.mark.parametrize('with_knowledge', [False, True])
def test_scheduler_veu_phase_context_and_export(api_module, client, consented, configured, researcher, monkeypatch, with_knowledge):
    from test_local_loop import Adapter
    from backend.app.local_loop import mock_curator_transport, mock_planner_transport
    adapter = Adapter()
    monkeypatch.setattr(api_module.app.state, 'local_policy_adapter', adapter)
    provider = None
    if with_knowledge:
        from domain_knowledge import RetrievalClient
        provider = RetrievalClient()
    async def resolve(sid):
        return provider
    monkeypatch.setattr(configured.reader, 'retrieval_resolver', resolve)
    def curator(body):
        response = mock_curator_transport(body)
        raw = json.loads(response['choices'][0]['message']['content'])
        source = next(e for e in reversed(json.loads(body['messages'][1]['content'])['snapshot']['timeline']) if e['event_type'] == 'participant.utterance.final')
        raw['candidate_claims'][0].update(text=source['text'], unit_key='knob-experience',
            incident_id='daily-mixing', topic_ids=['knob'], unresolved_critical_ambiguity=False)
        response['choices'][0]['message']['content'] = json.dumps(raw)
        return response
    def planner(body):
        response = mock_planner_transport(body)
        raw = json.loads(response['choices'][0]['message']['content'])
        raw.update(phase_hint='FOCUSED', recommended_move='PROBE', one_information_goal='具体操作情境', gain_band='medium')
        response['choices'][0]['message']['content'] = json.dumps(raw)
        return response
    configured.curator.transport, configured.planner.transport = curator, planner
    sid = consented[0].split('/')[-1]
    for _ in range(4):
        assert send(client, consented, '涡旋混匀仪的速度旋钮用起来顺手').status_code == 200
    client.portal.call(configured.wait_idle, sid)
    assert send(client, consented, '我每天混匀样本').status_code == 200
    context = json.loads(adapter.messages[-1][1]['content'])
    assert context['strategy']['phase_hint'] == 'FOCUSED'
    assert context['strategy']['research_focus'] == '具体操作情境'
    assert 'recommended_move' not in context['strategy']
    assert set(context['progress']) == {'evidence_status', 'evidence_anchors'}
    assert bool(context.get('knowledge_profile')) == with_knowledge
    offer(adapter, client, consented)
    adapter.response = end_response
    assert send(client, consented, '没有补充，可以结束了').json()['status'] == 'ended'
    record = retain_record(client, consented, researcher, 'with-kb' if with_knowledge else 'no-kb')
    assert len(record['progress']['provisional_veu_ids']) == 1
    assert record['progress']['units'][0]['source_event_ids']
    assert record['progress']['offline_veu_validated'] is None


def test_end_without_prior_wrap_up_returns_concise_instruction(client, consented, native, researcher):
    def premature_then_wrap(messages, tools):
        context = json.loads(messages[1]['content'])
        if messages[-1]['role'] == 'tool':
            receipt = json.loads(messages[-1]['content'])
            assert receipt['status'] == 'denied'
            assert receipt['result']['error'] == 'wrap_up_invitation_required'
            assert 'offer_wrap_up' in receipt['result']['instruction']
            return request(messages, 'offer_wrap_up', text='好的，没有补充的话咱们现在结束可以吗？')
        return request(messages, 'end', reason='participant_accepted_wrap_up',
                       acceptance_quote=context['current_input']['text'],
                       wrap_up_event_id='missing', text='再见')

    native.response = premature_then_wrap
    result = send(client, consented, '没有其他要补充的了，可以结束了')
    assert result.status_code == 200, result.text
    assert result.json()['lifecycle'] == 'WRAPPING_UP'
    assert result.json()['next_action']['question'] == '好的，没有补充的话咱们现在结束可以吗？'


def test_missing_trigger_event_id_guides_same_turn_self_correction(client, consented, native, researcher):
    offer(native, client, consented)

    def missing_trigger_then_fix(messages, tools):
        context = json.loads(messages[1]['content'])
        if messages[-1]['role'] == 'tool':
            receipt = json.loads(messages[-1]['content'])
            assert receipt['status'] == 'denied'
            assert receipt['result']['error'] == 'invalid_control_arguments'
            assert receipt['result']['expected_trigger_event_id'] == context['current_input']['event_id']
            assert receipt['result']['expected_wrap_up_event_id'] == context['session_control']['wrap_up_event_id']
            return request(messages, 'end', reason='participant_accepted_wrap_up',
                           acceptance_quote=context['current_input']['text'],
                           wrap_up_event_id=context['session_control']['wrap_up_event_id'], text='谢谢您的分享。')
        bad_args = {
            'action': 'end',
            'reason': 'participant_accepted_wrap_up',
            'wrap_up_event_id': context['session_control']['wrap_up_event_id'],
            'acceptance_quote': context['current_input']['text'],
            'text': '谢谢分享，再见！',
        }
        return ModelTurn({'role': 'assistant', 'content': None, 'tool_calls': [{
            'id': str(uuid4()), 'type': 'function',
            'function': {'name': 'session_control', 'arguments': json.dumps(bad_args)}}]})

    native.response = missing_trigger_then_fix
    result = send(client, consented, '没有补充，可以结束了')
    assert result.status_code == 200, result.text
    assert result.json()['status'] == 'ended'
    assert result.json()['lifecycle'] == 'ENDED'


def test_assistant_closing_statement_auto_ends_session(client, consented, native):
    native.response = lambda messages, tools: ModelTurn({
        'role': 'assistant',
        'content': '好，那今天就聊到这儿。谢谢你把这些真实的体验分享给我，辛苦啦！',
        'tool_calls': []
    })
    result = send(client, consented, '没有了。')
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['status'] == 'ended'
    events = data['events']
    assert any(e['event_type'] == 'session.ended' and e['payload'].get('reason') == 'assistant_closing_statement' for e in events)


def test_offer_wrap_up_dismisses_active_component(client, consented, native):
    # 1. Dispatch C09 component
    def dispatch_c09(messages, tools):
        ctx = json.loads(messages[1]['content'])
        args = {
            'component_id': 'C09', 'trigger_type': 'T1', 'reason': '预期对照',
            'source_event_ids': [ctx['current_input']['event_id']], 'skippable': True,
            'config': {'title': '预期 vs 实际', 'prompt': '哪边更符合感受', 'left': '预期', 'right': '实际'},
        }
        return ModelTurn({'role': 'assistant', 'content': '您看下这两边对比。', 'tool_calls': [{
            'id': 'call-c09', 'type': 'function',
            'function': {'name': 'show_component', 'arguments': json.dumps(args, ensure_ascii=False)},
        }]})

    native.response = dispatch_c09
    res1 = send(client, consented, '宣传和实际有点出入。')
    assert res1.status_code == 200, res1.text
    snap1 = res1.json()
    inst_id = snap1['active_component_id']
    assert inst_id

    # 2. Trigger offer_wrap_up while C09 is still active
    def wrap_up(messages, tools):
        ctx = json.loads(messages[1]['content'])
        call_args = {
            'action': 'offer_wrap_up',
            'trigger_event_id': ctx['current_input']['event_id'],
            'text': '好的，今天聊得差不多了，您看还有补充吗？',
        }
        return ModelTurn({'role': 'assistant', 'content': '', 'tool_calls': [{
            'id': 'call-wrap', 'type': 'function',
            'function': {'name': 'session_control', 'arguments': json.dumps(call_args, ensure_ascii=False)},
        }]})

    native.response = wrap_up
    res2 = send(client, consented, '差不多都讲完了。')
    assert res2.status_code == 200, res2.text
    snap2 = res2.json()
    # Active component must be dismissed/closed
    assert snap2['active_component_id'] is None
    skip_event = next((e for e in snap2['events'] if e['event_type'] == 'component.action'
                       and e['payload'].get('component_instance_id') == inst_id), None)
    assert skip_event is not None
    assert skip_event['payload']['status'] == 'skipped'


def test_playback_completed_handles_stale_409_gracefully():
    import asyncio
    from voice.local_worker import LocalBackend

    class MockResponse:
        def __init__(self, status):
            self.status = status
        async def __aenter__(self):
            return self
        async def __aexit__(self, *args):
            pass
        def raise_for_status(self):
            if self.status >= 400:
                raise RuntimeError(f"HTTP {self.status}")

    class MockClient:
        def __init__(self, status):
            self.status = status
        def post(self, url, headers=None, json=None):
            return MockResponse(self.status)

    backend_409 = LocalBackend(MockClient(409), "http://localhost", "sid", "token", "wtoken")
    # Must not raise error
    asyncio.run(backend_409.playback_completed("action-1", "key-1"))

    backend_404 = LocalBackend(MockClient(404), "http://localhost", "sid", "token", "wtoken")
    # Must not raise error
    asyncio.run(backend_404.playback_completed("action-2", "key-2"))

