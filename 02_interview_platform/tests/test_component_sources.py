"""Display tools cite valid utterances rather than participant controls."""
import json
from uuid import uuid4

import pytest
from local_policy.policy import ModelTurn
from test_local_loop import internal, native, send


@pytest.mark.parametrize("corrected", [False, True])
def test_request_aids_offers_only_valid_utterance_sources(client, consented, native, researcher, corrected):
    first = send(client, consented, "我常用试管混匀样本")
    assert first.status_code == 200, first.text
    original = next(event["event_id"] for event in first.json()["events"]
                    if event["event_type"] == "participant.utterance.final")
    source = original
    if corrected:
        revision = send(client, consented, "更正：我偶尔混匀样本", correction_of=original)
        assert revision.status_code == 200, revision.text
        source = next(event["event_id"] for event in revision.json()["events"]
                      if event["event_type"] == "participant.utterance.corrected")

    observed = []
    def response(messages, tools):
        if any(message["role"] == "tool" for message in messages):
            return ModelTurn({"role": "assistant", "content": "您可以选择，也可以继续描述。"})
        context = json.loads(messages[1]["content"])
        show = next(tool for tool in tools if tool["function"]["name"] == "show_component")
        candidates = show["function"]["parameters"]["properties"]["source_event_ids"]["items"]["enum"]
        observed.append((context["current_input"], candidates))
        args = {"component_id": "C03", "trigger_type": "T1", "reason": "受访者请求辅助选项",
                "source_event_ids": [source], "skippable": True}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "show-aid",
            "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args)}}]})

    native.response = response
    prefix, headers = consented
    result = client.post(prefix + "/control", headers=headers,
        json={"idempotency_key": str(uuid4()), "action": "request_aids"})
    assert result.status_code == 200, result.text
    assert len(observed) == 1
    current, candidates = observed[0]
    assert current["kind"] == "component_action"
    assert source in candidates
    assert current["event_id"] not in candidates
    if corrected:
        assert original not in candidates
    events = internal(client, consented, researcher)
    control = next(event for event in events if event["event_id"] == current["event_id"])
    assert control["event_type"] == "card.selected"
    receipt = next(event for event in events if event["event_type"] == "tool.receipt"
                   and event["payload"].get("tool_call_id") == "show-aid")
    assert receipt["payload"]["status"] == "dispatched"
    assert result.json()["active_card_id"]


@pytest.mark.parametrize("invalid_source", ["control", "unknown"])
def test_invalid_source_receipt_allows_native_retry(client, consented, native, researcher, semantic_candidates, invalid_source):
    utterance = "我偶尔会用试管混匀样本。"
    first = send(client, consented, utterance)
    assert first.status_code == 200, first.text
    source = next(event["event_id"] for event in first.json()["events"]
                  if event["event_type"] == "participant.utterance.final")
    observed = []

    def response(messages, tools):
        tool_messages = [message for message in messages if message["role"] == "tool"]
        if len(tool_messages) == 2:
            return ModelTurn({"role": "assistant", "content": "请核对原话。"})
        if not tool_messages:
            current = json.loads(messages[1]["content"])["current_input"]
            cite = current["event_id"] if invalid_source == "control" else "unknown-event-id"
            call_id = "invalid-source"
        else:
            receipt = json.loads(tool_messages[-1]["content"])
            observed.append(receipt)
            cite = receipt["result"]["allowed_source_event_ids"][0]
            call_id = "retry-source"
        args = {"component_id": "C06", "trigger_type": "T2", "reason": "核对受访者原话",
                "source_event_ids": [cite], "skippable": True}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": call_id,
            "type": "function", "function": {"name": "show_component", "arguments": json.dumps(args)}}]})

    native.response = response
    prefix, headers = consented
    result = client.post(prefix + "/control", headers=headers,
        json={"idempotency_key": str(uuid4()), "action": "request_aids"})
    assert result.status_code == 200, result.text
    assert result.json()["next_action"]["question"] == "这是我根据您的描述整理的理解，您可以修改、确认或跳过。"
    assert len(observed) == 1 and observed[0]["status"] == "denied"
    assert observed[0]["result"]["allowed_source_event_ids"] == [source]
    events = internal(client, consented, researcher)
    receipts = [event["payload"] for event in events if event["event_type"] == "tool.receipt"
                and event["payload"].get("tool_call_id") in ("invalid-source", "retry-source")]
    assert [(receipt["tool_call_id"], receipt["status"]) for receipt in receipts] == [
        ("invalid-source", "denied"), ("retry-source", "dispatched")]
    assert not any(event["event_type"] == "system.error" for event in events)
    component = next(component for component in result.json()["components"]
                     if component["component_instance_id"] == result.json()["active_component_id"])
    assert component["component_id"] == "C06"
    assert component["source_event_ids"] == [source]
    assert component["candidate_text"] == "整理后的理解：" + utterance
    assert component["candidate_claim_id"] == "curator:synthetic"
