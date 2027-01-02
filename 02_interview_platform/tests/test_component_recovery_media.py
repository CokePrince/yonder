"""Synthetic interruption tests through real HTTP and SQLite."""
import json
import pytest

from test_local_loop import native, internal
from test_recovery import seed


def append_events(client, api, participant, rows):
    prefix, headers = participant
    sid = prefix.split('/')[-1]
    async def write():
        async with api.locks.setdefault(sid, __import__('asyncio').Lock()), api.Session() as db:
            row = await api.auth(db, sid, headers['Authorization'])
            api.current_study.set(row.study or api.STUDY)
            events = await api.get_events(db, sid)
            start = len(events)
            for typ, payload in rows:
                api.append(events, sid, typ, payload, 'participant', 'card')
            for event in events[start:]:
                db.add(api.Event(id=event['event_id'], session_id=sid, sequence_no=event['sequence_no'], body=event))
            await db.commit()
    client.portal.call(write)


def test_fallback_after_media_revoked_omits_component_locator(client, api_module, consented, native, monkeypatch):
    from interview_intelligence.adapters.platform02 import Platform02Reader
    async def failed(*args, **kwargs):
        raise RuntimeError('synthetic 05 failure')
    monkeypatch.setattr(Platform02Reader, 'buildLocalContext', failed)
    append_events(client, api_module, consented, [
        ('component.action', {'decision_id': 'd', 'component_instance_id': 'i', 'component_id': 'C11',
            'component_version': '0.1', 'status': 'submitted', 'source_event_ids': ['source'], 'input_contract_result': 'confirmed_intent', 'data': {'asset_id': 'private-audio', 'start_seconds': 1, 'end_seconds': 3}}),
        ('media.deleted', {'asset_id': 'private-audio'}),
    ])
    prefix, headers = consented
    result = client.post(prefix + '/recover', headers=headers)
    assert result.status_code == 200
    assert len(native.messages) == 1
    visible = json.dumps(native.messages[0], ensure_ascii=False)
    assert 'private-audio' not in visible and 'start_seconds' not in visible
    assert 'C11' in visible


@pytest.mark.parametrize('event', [
    ('media.deleted', {'asset_id': 'private-audio'}),
    ('consent.recorded', {'accepted': True, 'third_party_model': True, 'audio_storage': False, 'image_upload': True}),
])
def test_recovery_does_not_replay_tool_history_after_media_revocation(client, api_module, consented, native, researcher, event):
    seed(client, api_module, consented, tool=True, traced=True, receipt=True)
    append_events(client, api_module, consented, [event])
    prefix, headers = consented
    response = client.post(prefix + '/recover', headers=headers)
    assert response.status_code == 200
    assert not native.messages
    events = internal(client, consented, researcher)
    assert any(e['event_type'] == 'system.error' and e['payload'].get('code') == 'interrupted_tool_continuation' for e in events)
    assert len([e for e in events if e['event_type'] == 'tool.receipt']) == 1


def test_c12_finishes_without_model_authorization_after_interruption(client, api_module, consented, native, researcher):
    native.external = True
    append_events(client, api_module, consented, [
        ('component.action', {'decision_id': 'd', 'component_instance_id': 'i', 'component_id': 'C12',
            'component_version': '0.1', 'status': 'submitted', 'source_event_ids': ['source'], 'input_contract_result': 'confirmed_intent', 'data': {'summary': 'summary'}}),
        ('consent.recorded', {'accepted': True, 'third_party_model': False, 'audio_storage': False, 'image_upload': True}),
    ])
    prefix, headers = consented
    for _ in range(2):
        response = client.post(prefix + '/recover', headers=headers)
        assert response.status_code == 200 and response.json()['status'] == 'ended'
    assert not native.messages
    assert len([e for e in internal(client, consented, researcher) if e['event_type'] == 'session.ended']) == 1
