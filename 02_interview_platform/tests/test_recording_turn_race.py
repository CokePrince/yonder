"""Real host SQLite: passive recording receipts must not discard a model answer."""
from concurrent.futures import ThreadPoolExecutor
import asyncio
import threading

import pytest

from local_policy import ModelTurn
from test_local_loop import native, send, internal


@pytest.mark.parametrize('kind,payload,should_deliver', [
    ('media.uploaded', {'asset_id': 'synthetic-chunk', 'session_recording': True,
                        'content_type': 'audio/webm', 'consent_scope': 'audio_storage'}, True),
    ('assistant.speech.completed', {'action_id': 'synthetic-previous-question',
                                    'scope': 'worker_playout_completed_not_proof_of_attention'}, True),
    ('media.uploaded', {'asset_id': 'synthetic-user-upload', 'content_type': 'audio/webm',
                        'consent_scope': 'audio_storage'}, False),
    ('participant.utterance.final', {'text': 'A newer participant turn'}, False),
])
def test_generation_keeps_passive_receipts_but_discards_new_content(
    api_module, client, consented, native, researcher, kind, payload, should_deliver,
):
    started, finish = threading.Event(), threading.Event()
    reply = 'Synthetic generated answer'

    def response(messages, tools):
        started.set()
        assert finish.wait(8)
        return ModelTurn({'role': 'assistant', 'content': reply})

    async def append_event():
        sid = consented[0].split('/')[-1]
        async with api_module.locks.setdefault(sid, asyncio.Lock()), api_module.Session() as db:
            events = await api_module.get_events(db, sid)
            item = api_module.append(events, sid, kind, payload, 'participant' if kind != 'assistant.speech.completed' else 'assistant', 'text')
            db.add(api_module.Event(id=item['event_id'], session_id=sid, sequence_no=item['sequence_no'], body=item))
            await db.commit()

    native.response = response
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(send, client, consented, 'Synthetic preceding answer')
        try:
            assert started.wait(5)
            client.portal.call(append_event)
        finally:
            finish.set()
        result = pending.result(timeout=8)
    assert result.status_code == 200
    approved = [e for e in internal(client, consented, researcher)
                if e['event_type'] == 'assistant.question.approved' and e['payload']['action']['question'] == reply]
    assert bool(approved) is should_deliver
