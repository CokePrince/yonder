"""Real HTTP and SQLite, real 01/05 modules, synthetic native model responses."""
from concurrent.futures import ThreadPoolExecutor
import json
import threading
from uuid import uuid4

import pytest

pytest.importorskip("local_policy")
pytest.importorskip("interview_intelligence")
from local_policy.policy import ModelTurn


class Adapter:
    external = False

    def __init__(self, response=None):
        self.messages = []
        self.response = response

    def complete(self, messages, tools):
        self.messages.append(messages)
        if self.response:
            return self.response(messages, tools)
        return ModelTurn({"role": "assistant", "content": "您想先聊哪一部分？"})


@pytest.fixture
def native(api_module, monkeypatch):
    adapter = Adapter()
    monkeypatch.setitem(api_module.app.state._state, "interview_policy", "local_policy")
    monkeypatch.setitem(api_module.app.state._state, "local_policy_adapter", adapter)
    return adapter


def send(client, participant, text="我用过涡旋振荡器", **kwargs):
    prefix, headers = participant
    return client.post(prefix + "/messages", headers=headers,
        json={"idempotency_key": str(uuid4()), "text": text, **kwargs})


def internal(client, participant, researcher):
    prefix, _ = participant
    return client.get(prefix.replace("/api/", "/api/research/"), headers=researcher).json()["events"]


def test_committed_context_and_retry(client, consented, native, researcher):
    prefix, headers = consented
    body = {"idempotency_key": str(uuid4()), "text": "我每天用来混匀试管"}
    response = client.post(prefix + "/messages", headers=headers, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["next_action"]["question"] == "您想先聊哪一部分？"
    context = json.loads(native.messages[0][1]["content"])
    assert context["current_input"]["text"] == body["text"]
    assert not context["context_warnings"]  # real 05 assembly, no safe fallback
    assert context["current_input"]["event_id"] not in [e["event_id"] for e in context["recent_dialogue"]]
    retry = client.post(prefix + "/messages", headers=headers, json=body)
    assert retry.status_code == 200
    assert len(native.messages) == 1
    assert len([e for e in internal(client, consented, researcher) if e["event_type"] == "decision.requested"]) == 1
    assert send(client, consented, "还会用来混匀小样本").status_code == 200
    assert len(native.messages) == 2


def test_native_read_tool_continuation(client, consented, native, researcher):
    def response(messages, tools):
        if len(native.messages) == 1:
            context = json.loads(messages[1]["content"])
            return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "call-read", "type": "function", "function": {"name": "fetch_evidence_detail", "arguments": json.dumps({"event_id": context["current_input"]["event_id"]})}}]})
        assert messages[-1]["role"] == "tool"
        assert messages[-1]["tool_call_id"] == "call-read"
        assert json.loads(messages[-1]["content"])["status"] == "succeeded"
        return ModelTurn({"role": "assistant", "content": "刚才的记录已取回，您可以继续。"})
    native.response = response
    result = send(client, consented)
    assert result.status_code == 200, result.text
    receipts = [e for e in internal(client, consented, researcher) if e["event_type"] == "tool.receipt"]
    assert len(receipts) == 1 and receipts[0]["schema_version"] == "0.4"
    assert receipts[0]["payload"]["status"] == "succeeded"
    assert not any(e["event_type"] == "tool.receipt" for e in result.json()["events"])


def test_correction_uses_new_raw_context(client, consented, native):
    first = send(client, consented).json()
    event = next(e for e in first["events"] if e["event_type"] == "participant.utterance.final")
    result = send(client, consented, "刚才说错了，我还没有用过", correction_of=event["event_id"])
    assert result.status_code == 200
    context = json.loads(native.messages[-1][1]["content"])
    assert context["current_input"]["supersedes_event_id"] == event["event_id"]
    assert context["effective_evidence"] == []
    assert context["context_warnings"]


def test_component_dispatch_is_not_render_ack(client, consented, native, researcher):
    assert send(client, consented, "我每天混匀试管").status_code == 200
    native.messages.clear()
    def response(messages, tools):
        if len(native.messages) > 1:
            return ModelTurn({"role": "assistant", "content": "您可以选择，也可以继续自由描述。"})
        context = json.loads(messages[1]["content"])
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "card-call", "type": "function", "function": {"name": "show_component", "arguments": json.dumps({"component_id": "C03", "trigger_type": "T1", "reason": "表达瓶颈且愿意继续", "source_event_ids": [context["current_input"]["event_id"]], "skippable": True})}}]})
    native.response = response
    result = send(client, consented, "我每天混匀试管，暂时想到这些，可以继续问")
    assert result.status_code == 200, result.text
    assert result.json()["active_card_id"]
    receipt = next(e["payload"] for e in internal(client, consented, researcher) if e["event_type"] == "tool.receipt")
    assert receipt["status"] == "dispatched" and receipt["result"]["rendered"] is False
    assert receipt["result"]["card_id"] == result.json()["active_card_id"]
    prefix, headers = consented
    selected = client.post(prefix + "/cards/select", headers=headers, json={"idempotency_key": str(uuid4()),
        "card_id": result.json()["active_card_id"], "choice": result.json()["cards"][-1]["choices"][0]})
    assert selected.status_code == 200
    context = json.loads(native.messages[-1][1]["content"])
    assert context["current_input"]["kind"] == "component_action"
    assert not context["context_warnings"]
    assert any(d["outcome"] == "submitted" for d in context["recent_decisions"])


def test_model_has_no_external_consent(client, consented, native):
    native.external = True
    assert send(client, consented).status_code == 200
    assert native.messages == []


def test_withdrawal_during_generation_discards_output(client, consented, native):
    started, finish = threading.Event(), threading.Event()
    def response(messages, tools):
        started.set()
        assert finish.wait(8)
        return ModelTurn({"role": "assistant", "content": "这条输出不应交付"})
    native.response = response
    prefix, headers = consented
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(send, client, consented)
        try:
            assert started.wait(5)
            changed = client.post(prefix + "/consent", headers=headers,
                json={"idempotency_key": str(uuid4()), "accepted": False})
            assert changed.status_code == 200
        finally:
            finish.set()
        result = pending.result(timeout=8)
    assert result.status_code == 200
    assert result.json()["consent"]["accepted"] is False
    assert not any(e["event_type"] == "assistant.question.approved" and e["payload"]["action"]["question"] == "这条输出不应交付" for e in result.json()["events"])


def test_context_failure_uses_only_current_input(client, consented, native, monkeypatch):
    from interview_intelligence.adapters.platform02 import Platform02Reader
    async def fail(*args, **kwargs):
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(Platform02Reader, "buildLocalContext", fail)
    result = send(client, consented)
    assert result.status_code == 200
    context = json.loads(native.messages[0][1]["content"])
    assert context["recent_dialogue"] == [] and context["effective_evidence"] == []
    assert context["context_warnings"]


def test_optional_domain_failure_keeps_main_loop(client, consented, native, monkeypatch):
    import sys
    from types import SimpleNamespace
    def fail():
        raise ValueError("synthetic broken assets")
    monkeypatch.setitem(sys.modules, "domain_knowledge", SimpleNamespace(RetrievalClient=fail))
    assert send(client, consented).status_code == 200
    context = json.loads(native.messages[0][1]["content"])
    assert not context["context_warnings"]
    assert context["domain_knowledge"] == []


def test_request_aids_and_skip_are_new_committed_inputs(client, consented, native):
    assert send(client, consented).status_code == 200
    prefix, headers = consented
    for action in ("request_aids", "skip"):
        result = client.post(prefix + "/control", headers=headers,
            json={"idempotency_key": str(uuid4()), "action": action})
        assert result.status_code == 200
        context = json.loads(native.messages[-1][1]["content"])
        assert context["current_input"]["kind"] == "component_action"
        assert action in context["current_input"]["text"]


def test_mid_interview_fallback_preserves_continuity(client, consented, native, monkeypatch):
    monkeypatch.setenv("ADAPTIVE_CLOSURE_ENABLED", "true")
    phase = {"mode": "ask"}

    def response(messages, tools):
        if phase["mode"] == "fail":
            raise RuntimeError("schema mismatch")
        if phase["mode"] == "wrap":
            context = json.loads(messages[1]["content"])
            return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{
                "id": "call-wrap", "type": "function",
                "function": {"name": "session_control", "arguments": json.dumps({
                    "action": "offer_wrap_up",
                    "trigger_event_id": context["current_input"]["event_id"],
                    "text": "前面主要聊了地铁降噪，看还有没有补充？",
                })},
            }]})
        return ModelTurn({"role": "assistant", "content": "您平时主要在什么场景戴它？"})

    native.response = response
    assert send(client, consented, "平时主要是地铁通勤戴").status_code == 200

    phase["mode"] = "fail"
    fallback_open = send(client, consented, "早上坐地铁戴大概半小时")
    assert fallback_open.status_code == 200
    q_open = fallback_open.json()["next_action"]["question"]
    assert "最想先聊" not in q_open
    assert "刚才响应稍有延迟" in q_open

    phase["mode"] = "wrap"
    wrapped = send(client, consented, "基本就这些情况")
    assert wrapped.status_code == 200
    assert wrapped.json()["lifecycle"] == "WRAPPING_UP"

    phase["mode"] = "fail"
    fallback_wrap = send(client, consented, "让我想想")
    assert fallback_wrap.status_code == 200
    q_wrap = fallback_wrap.json()["next_action"]["question"]
    assert "最想先聊" not in q_wrap
    assert "前面总结的要点" in q_wrap


def test_transient_transport_error_retries_once(client, consented, native, researcher, monkeypatch):
    import asyncio
    sleeps = []

    async def no_sleep(seconds):
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    assert send(client, consented, "平时通勤会戴耳机").status_code == 200

    attempts = {"count": 0}

    def flaky(messages, tools):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise ValueError("Model transport unavailable or timed out")
        return ModelTurn({"role": "assistant", "content": "刚才那段通勤经历能再多说说吗？"})

    native.response = flaky
    recovered = send(client, consented, "主要是降噪效果还不错")
    assert recovered.status_code == 200
    assert attempts["count"] == 2
    assert sleeps == [0.3]
    assert recovered.json()["next_action"]["question"] == "刚才那段通勤经历能再多说说吗？"
    assert not any(e["event_type"] == "system.error" for e in internal(client, consented, researcher))

    always_down = {"count": 0}

    def broken(messages, tools):
        always_down["count"] += 1
        raise ValueError("Model transport unavailable or timed out")

    native.response = broken
    exhausted = send(client, consented, "还有个问题想补充")
    assert exhausted.status_code == 200
    assert always_down["count"] == 2
    assert sleeps == [0.3, 0.3]
    assert "最想先聊" not in exhausted.json()["next_action"]["question"]
    assert any(e["event_type"] == "system.error" for e in internal(client, consented, researcher))
