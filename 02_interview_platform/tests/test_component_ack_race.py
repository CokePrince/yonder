"""A browser render ACK must not discard an in-flight tool batch."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from uuid import uuid4

from local_policy.policy import ModelTurn
from test_local_loop import internal, native, send


def test_render_ack_during_tool_batch_preserves_reply(client, consented, native, researcher, monkeypatch, semantic_candidates):
    waiting = threading.Event()
    release = threading.Event()
    answer = "这是我根据您的描述整理的理解，您可以修改、确认或跳过。"

    from interview_intelligence.adapters.platform02 import Platform02Reader
    async def fetch(*args, **kwargs):
        waiting.set()
        assert await asyncio.to_thread(release.wait, 10)
        return {"text": "synthetic detail"}
    monkeypatch.setattr(Platform02Reader, "fetch_evidence_detail", fetch)

    def response(messages, tools):
        context = json.loads(messages[1]["content"])
        event_id = context["current_input"]["event_id"]
        args = {"component_id": "C06", "trigger_type": "T2", "reason": "受访者请求核对",
                "source_event_ids": [event_id], "skippable": True}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [
            {"id": "review-call", "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args)}},
            {"id": "read-call", "type": "function", "function": {"name": "fetch_evidence_detail", "arguments": json.dumps({"event_id": event_id})}}]})

    native.response = response
    prefix, headers = consented
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending = pool.submit(send, client, consented, "有时声音明显，请核对这句话")
        try:
            assert waiting.wait(10), "read-only tool did not start"
            state = client.get(prefix, headers=headers)
            assert state.status_code == 200, state.text
            component_id = state.json()["active_component_id"]
            assert component_id
            ack = client.post(prefix + f"/components/{component_id}/actions", headers=headers,
                json={"idempotency_key": str(uuid4()), "component_version": "0.1", "status": "rendered"})
            assert ack.status_code == 200, ack.text
        finally:
            release.set()
        result = pending.result(timeout=10)

    assert result.status_code == 200, result.text
    assert result.json()["next_action"]["question"] == answer
    events = internal(client, consented, researcher)
    assert sum(e["event_type"] == "component.action" and e["payload"]["status"] == "rendered" for e in events) == 1
    questions = [e for e in events if e["event_type"] == "assistant.question.approved"
                 and e["payload"]["action"]["question"] == answer]
    assert len(questions) == 1
