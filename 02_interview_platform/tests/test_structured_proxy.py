"""Proxy submissions exercise 02 -> 05 -> 01 with a synthetic model."""
import json
import pytest
from local_policy.policy import ModelTurn
from test_local_loop import native, send, internal
from test_all_components_flow import display

@pytest.mark.parametrize("component_id,trigger,config,data", [
    ("C02", "T2", {"title": "example", "text": "first step"}, {"title": "example", "text": "edited step"}),
    ("C05", "T1", {"options": ["sound", "position"]}, {"choice": "sound"}),
    ("C07b", "T2", {"reference": "front"}, {"reference": "front", "dx": .1, "dy": .2, "unknown": False}),
    ("C08", "T2", {"items": ["first"]}, {"items": ["first", "second"]}),
    ("C09", "T1", {"left": "one", "right": "two"}, {"left": "one", "right": "two"}),
    ("C10", "T1", {"items": ["one"]}, {"groups": [{"name": "group", "items": ["one"]}]}),
    ("C12", "T2", {"summary": "one"}, {"summary": "one"}),
])
def test_proxy_submit_commits_and_reenters_context(client, consented, native, researcher, component_id, trigger, config, data):
    component = display(client, consented, native, component_id, trigger, config)
    def response(messages, tools):
        ctx = json.loads(messages[1]["content"])
        if ctx["current_input"]["kind"] == "component_action":
            assert json.loads(ctx["current_input"]["text"])["data"] == data
            assert not ctx["context_warnings"]
            return ModelTurn({"role": "assistant", "content": "Recorded."})
        assert ctx["active_component"]["config"] == config
        tool = next(t for t in tools if t["function"]["name"] == "submit_component")
        assert tool["function"]["parameters"]["properties"]["data"]["type"] == "object"
        args = {"component_instance_id": component["component_instance_id"], "action": "submit", "data": data}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "submit", "type": "function", "function": {"name": "submit_component", "arguments": json.dumps(args)}}]})
    native.response = response
    result = send(client, consented, "Please save the values I confirmed.")
    assert result.status_code == 200
    events = internal(client, consented, researcher)
    submitted = next(e for e in events if e["event_type"] == "component.action" and e["payload"]["status"] == "submitted")
    assert submitted["payload"]["data"] == data
    assert submitted["payload"]["source_event_id"]
    assert any(e["event_type"] == "tool.receipt" and e["payload"]["name"] == "submit_component" and e["payload"]["status"] == "succeeded" for e in events)
    assert any(e["event_type"] == "decision.requested" and submitted["event_id"] in e["payload"]["trigger_event_ids"] for e in events)
    if component_id == "C12":
        end = next(e for e in events if e["event_type"] == "session.ended")
        assert any(e["event_type"] == "decision.requested" and submitted["event_id"] in e["payload"]["trigger_event_ids"] and submitted["sequence_no"] < e["sequence_no"] < end["sequence_no"] for e in events)
        assert result.json()["status"] == "ended"

@pytest.mark.parametrize("action", ["submit", "skip"])
def test_invalid_proxy_or_skip(client, consented, native, researcher, action):
    component = display(client, consented, native, "C08", "T2", {"items": ["one"]})
    def response(messages, tools):
        ctx = json.loads(messages[1]["content"])
        if any(m["role"] == "tool" for m in messages) or ctx["current_input"]["kind"] == "component_action":
            return ModelTurn({"role": "assistant", "content": "Okay."})
        args = {"component_instance_id": component["component_instance_id"], "action": action}
        if action == "submit": args["data"] = {"items": [42]}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "submit", "type": "function", "function": {"name": "submit_component", "arguments": json.dumps(args)}}]})
    native.response = response
    result = send(client, consented, "Skip." if action == "skip" else "Save.")
    assert result.status_code == 200
    events = internal(client, consented, researcher)
    actions = [e for e in events if e["event_type"] == "component.action" and e["payload"]["status"] != "rendered"]
    assert [e["payload"]["status"] for e in actions] == (["skipped"] if action == "skip" else [])


def test_dispatch_recover_does_not_replay_model(client, consented, native):
    component = display(client, consented, native, "C02", "T2", {"title": "title"})
    before = len(native.messages)
    prefix, headers = consented
    recovered = client.post(prefix + "/recover", headers=headers, json={})
    assert recovered.status_code == 200
    assert recovered.json()["active_component_id"] == component["component_instance_id"]
    assert len(native.messages) == before


def test_direction_and_empty_sequence_contract():
    from backend.app.component_contracts import validate_data, contract_result
    with pytest.raises(ValueError):
        validate_data("C07b", {"reference": "front", "dx": 0, "dy": 0, "unknown": False}, {}, {})
    assert contract_result("C08", {"items": []}) == "unresolved"


def test_c12_proxy_skip_then_ends(client, consented, native, researcher):
    component = display(client, consented, native, "C12", "T2", {"summary": "one"})
    def response(messages, tools):
        ctx = json.loads(messages[1]["content"])
        if ctx["current_input"]["kind"] == "component_action":
            return ModelTurn({"role": "assistant", "content": "Done."})
        args = {"component_instance_id": component["component_instance_id"], "action": "skip"}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "skip", "type": "function", "function": {"name": "submit_component", "arguments": json.dumps(args)}}]})
    native.response = response
    result = send(client, consented, "Skip and end.")
    assert result.json()["status"] == "ended"
    events = internal(client, consented, researcher)
    operation = next(e for e in events if e["event_type"] == "component.action" and e["payload"]["status"] == "skipped")
    end = next(e for e in events if e["event_type"] == "session.ended")
    assert any(e["event_type"] == "decision.requested" and operation["event_id"] in e["payload"]["trigger_event_ids"] and operation["sequence_no"] < e["sequence_no"] < end["sequence_no"] for e in events)


@pytest.mark.parametrize("component_id", ["C04", "C07a", "C11"])
def test_proxy_requires_actual_session_asset(client, consented, native, researcher, component_id):
    import io
    import wave
    from uuid import uuid4
    from PIL import Image
    prefix, headers = consented
    if component_id == "C11":
        grant = client.post(prefix + "/consent", headers=headers, json={"idempotency_key": str(uuid4()), "accepted": True, "audio_processing": True, "audio_storage": True, "image_upload": True})
        assert grant.status_code == 200
        content = io.BytesIO()
        with wave.open(content, "wb") as audio:
            audio.setnchannels(1); audio.setsampwidth(2); audio.setframerate(8000); audio.writeframes(bytes(32000))
        upload = client.post(prefix + "/media/upload", headers=headers, data={"idempotency_key": str(uuid4())}, files={"file": ("sample.wav", content.getvalue(), "audio/wav")})
        asset = upload.json()["media"][-1]["asset_id"]
        data = {"asset_id": asset, "start_seconds": 0.1, "end_seconds": 0.5}
    else:
        content = io.BytesIO(); Image.new("RGB", (20, 20)).save(content, format="PNG")
        upload = client.post(prefix + "/images/upload", headers=headers, data={"idempotency_key": str(uuid4())}, files={"file": ("sample.png", content.getvalue(), "image/png")})
        asset = upload.json()["images"][-1]["asset_id"]
        data = {"asset_id": asset, "shape": "point", "x": .2, "y": .3, "width": 0, "height": 0}
    component = display(client, consented, native, component_id, "T2", {"asset_id": asset})
    def response(messages, tools):
        ctx = json.loads(messages[1]["content"])
        if ctx["current_input"]["kind"] == "component_action":
            assert json.loads(ctx["current_input"]["text"])["data"] == data
            return ModelTurn({"role": "assistant", "content": "Saved."})
        args = {"component_instance_id": component["component_instance_id"], "action": "submit", "data": data}
        return ModelTurn({"role": "assistant", "content": None, "tool_calls": [{"id": "submit", "type": "function", "function": {"name": "submit_component", "arguments": json.dumps(args)}}]})
    native.response = response
    assert send(client, consented, "Save this selection.").status_code == 200
    events = internal(client, consented, researcher)
    event = next(e for e in events if e["event_type"] == "component.action" and e["payload"]["status"] == "submitted")
    assert event["payload"]["data"] == data
    assert any(e["event_type"] == "decision.requested" and event["event_id"] in e["payload"]["trigger_event_ids"] for e in events)
