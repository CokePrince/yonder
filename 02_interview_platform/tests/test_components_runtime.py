"""Actual 02 API, 01 tool validation and 05 projections; synthetic model."""
import json
from uuid import uuid4

import pytest

from test_local_loop import native, send, internal
from local_policy.policy import ModelTurn


def dispatch_review(client, participant, adapter):
    def response(messages, tools):
        context = json.loads(messages[1]["content"])
        if context["current_input"]["kind"] == "text" and not any(m["role"] == "tool" for m in messages):
            args = {"component_id": "C06", "trigger_type": "T2", "reason": "用户要求核对关键表述",
                "source_event_ids": [context["current_input"]["event_id"]], "skippable": True}
            return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "review-call", "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args)}}]})
        return ModelTurn({"role": "assistant", "content": "您的核对选择已记录，可以继续自由表达。"})
    adapter.response = response
    result = send(client, participant, "有时声音比较明显，请核对这句话")
    assert result.status_code == 200, result.text
    data = result.json()
    component = next(c for c in data["components"] if c["component_instance_id"] == data["active_component_id"])
    return component


def action(client, participant, component, status, **data):
    prefix, headers = participant
    return client.post(prefix + f"/components/{component['component_instance_id']}/actions", headers=headers,
        json={"idempotency_key": str(uuid4()), "component_version": "0.1", "status": status, **data})


@pytest.mark.parametrize("component_id,trigger,expected", [
    ("C03", "T1", "这里是您刚才说过的内容，可以选一项继续，也可以直接说别的或跳过。"),
    ("C06", "T2", "这是我根据您的描述整理的理解，您可以修改、确认或跳过。"),
])
def test_duplicate_display_is_denied_and_intro_matches_real_card(client, consented, native, researcher, semantic_candidates, component_id, trigger, expected):
    def response(messages, tools):
        assert not any(m["role"] == "tool" for m in messages), "successful display must end the tool round"
        context = json.loads(messages[1]["content"])
        args = {"component_id": component_id, "trigger_type": trigger, "reason": "受访者请求辅助",
                "source_event_ids": [context["current_input"]["event_id"]], "skippable": True}
        calls = [{"id": name, "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args)}}
                 for name in ("first", "duplicate")]
        return ModelTurn({"role": "assistant", "content": "我已经整理好了完全不同的四个选项。", "tool_calls": calls})

    native.response = response
    result = send(client, consented, "我想核对这次具体的经历。")
    assert result.status_code == 200, result.text
    assert result.json()["next_action"]["question"] == expected
    events = internal(client, consented, researcher)
    receipts = [e["payload"] for e in events if e["event_type"] == "tool.receipt"]
    assert [(r["tool_call_id"], r["status"]) for r in receipts] == [("first", "dispatched"), ("duplicate", "denied")]
    assert receipts[-1]["result"]["error"] == "component_already_dispatched"
    assert not any("完全不同的四个选项" in e["payload"].get("action", {}).get("question", "") for e in events)
    assert len(native.messages) == 1
    prefix, headers = consented
    restored = client.post(prefix + '/recover', headers=headers, json={})
    assert restored.status_code == 200
    assert len(native.messages) == 1  # a completed component turn is not replayed
    after = internal(client, consented, researcher)
    assert len([e for e in after if e['event_type'] == 'tool.receipt']) == 2
    assert not any(e['event_type'] == 'system.error' for e in after)


def test_semantic_review_ack_submit_and_correct(client, consented, native, researcher, semantic_candidates):
    component = dispatch_review(client, consented, native)
    early = action(client, consented, component, "submitted", review_status="confirmed", text="有时声音明显")
    assert early.status_code == 409
    calls_before = len(native.messages)
    assert action(client, consented, component, "rendered").status_code == 200
    assert action(client, consented, component, "rendered").status_code == 200
    assert len(native.messages) == calls_before  # render ACK is not another model turn
    result = action(client, consented, component, "submitted", review_status="confirmed", text="只有偶尔声音明显")
    assert result.status_code == 200, result.text
    assert result.json()["active_component_id"] is None
    context = json.loads(native.messages[-1][1]["content"])
    assert context["current_input"]["kind"] == "component_action"
    assert "只有偶尔声音明显" in context["current_input"]["text"]
    assert "confirmed_intent" in context["current_input"]["text"]
    assert not context["context_warnings"]
    events = internal(client, consented, researcher)
    actions = [e for e in events if e["event_type"] == "component.action"]
    assert [e["payload"]["status"] for e in actions] == ["rendered", "submitted"]
    submitted = actions[-1]
    revised = action(client, consented, component, "submitted", review_status="uncertain",
        text="我还不确定是否频繁", supersedes_event_id=submitted["event_id"])
    assert revised.status_code == 200, revised.text
    context = json.loads(native.messages[-1][1]["content"])
    assert "我还不确定是否频繁" in context["current_input"]["text"]
    assert "unresolved" in context["current_input"]["text"]
    assert submitted["event_id"] in context["current_input"]["text"]
    assert not revised.json()["claims"]  # structured L0, no new parallel evidence writer
    assert action(client, consented, component, "submitted", review_status="confirmed",
        text="旧的更正分支不能覆盖", supersedes_event_id=submitted["event_id"]).status_code == 409


def test_review_skip_and_source_correction(client, consented, native, semantic_candidates):
    component = dispatch_review(client, consented, native)
    skipped = action(client, consented, component, "skipped")
    assert skipped.status_code == 200
    assert skipped.json()["active_component_id"] is None
    context = json.loads(native.messages[-1][1]["content"])
    assert "skipped" in context["current_input"]["text"]
    component = dispatch_review(client, consented, native)
    assert action(client, consented, component, "rendered").status_code == 200
    source_id = component["source_event_ids"][0]
    corrected = send(client, consented, "刚才说错了，我认为声音很轻", correction_of=source_id)
    assert corrected.status_code == 200
    assert action(client, consented, component, "submitted", review_status="confirmed", text="声音明显").status_code == 409
