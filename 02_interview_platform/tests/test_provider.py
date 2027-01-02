"""Provider provenance tests use a fake SDK; no provider requests are made."""
import asyncio
import json
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.app import llm


class FakeSDK:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls, self.clients = result, error, [], []

    def __call__(self, **options):
        sdk = self
        class Client:
            def __init__(self):
                self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
                self.closed = False

            async def create(self, **kwargs):
                sdk.calls.append(kwargs)
                if sdk.error:
                    raise sdk.error
                return sdk.result

            async def close(self): self.closed = True
        sdk.options = options
        client = Client()
        self.clients.append(client)
        return client


def response(content):
    return SimpleNamespace(_request_id="req-synthetic", model="deepseek-returned", usage=SimpleNamespace(prompt_tokens=31, completion_tokens=9), choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def configure(monkeypatch, sdk):
    import openai
    monkeypatch.setattr(openai, "AsyncOpenAI", sdk)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key-never-sent")
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-test-alias")


def test_fake_deepseek_captures_parameters_and_usage(monkeypatch):
    sdk = FakeSDK(response(json.dumps({"action_type": "ask"})))
    configure(monkeypatch, sdk)
    async def run():
        result = await llm.DeepSeekProvider().candidate("合成输入", "event_probing", [])
        return result, llm.LAST_RUN.get()
    candidate, run = asyncio.run(run())
    assert candidate == {"action_type": "ask"}
    assert sdk.calls[0]["model"] == "deepseek-test-alias"
    assert sdk.calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert sdk.options["timeout"] == 8.0 and sdk.options["max_retries"] == 0
    assert run["request_id"] == "req-synthetic"
    assert run["model"] == "deepseek-returned"
    assert (run["input_tokens"], run["output_tokens"]) == (31, 9)
    assert run["duration_ms"] >= 0 and run["cost"] is None and run["mocked"] is False
    assert run["status"] == "success" and sdk.clients[0].closed
    assert "合成输入" not in json.dumps(run, ensure_ascii=False)


@pytest.mark.parametrize("sdk,expected", [(FakeSDK(response("not json")), "invalid_json"), (FakeSDK(error=TimeoutError("sensitive detail")), "timeout")])
def test_fake_deepseek_failure_categories_are_safe(monkeypatch, sdk, expected):
    configure(monkeypatch, sdk)
    async def run():
        try:
            await llm.DeepSeekProvider().candidate("private", "event_probing", [])
        except llm.ProviderFailure as exc:
            return exc.code, llm.LAST_RUN.get()
        raise AssertionError("expected provider failure")
    code, provenance = asyncio.run(run())
    assert code == expected == provenance["status"]
    assert "private" not in str(provenance) and "sensitive detail" not in str(provenance)
    assert provenance["duration_ms"] >= 0 and provenance["cost"] is None
    assert sdk.clients[0].closed


def test_mock_run_provenance_is_persisted_with_action(client, consented):
    path, headers = consented
    result = client.post(path + "/messages", headers=headers, json={"idempotency_key": str(uuid4()), "text": "请帮我准确记录这个位置"})
    assert result.status_code == 200
    payload = [e["payload"] for e in result.json()["events"] if e["event_type"] == "assistant.question.approved"][-1]
    run = payload["provider_run"]
    assert run["provider"] == "mock" and run["mocked"] is True
    assert run["model"] == "deterministic-mock-v1" and run["cost"] is None
    assert result.json()["versions"]["taxonomy_version"]


def test_concurrent_injected_runs_do_not_share_provenance(api_module, client):
    class Injected:
        external = False
        async def candidate(self, text, stage, knowledge):
            run = llm.new_run("injected", "model", False)
            run["request_id"] = text
            llm.LAST_RUN.set(run)
            await asyncio.sleep(0.01)
            return api_module.neutral(stage)
    previous = api_module.app.state.provider
    api_module.app.state.provider = Injected()
    async def run():
        return await asyncio.gather(*(api_module.approved_action(name, "event_probing", {}, "中性追问", []) for name in ("first", "second")))
    try:
        results = asyncio.run(run())
    finally:
        api_module.app.state.provider = previous
    assert [item[2]["request_id"] for item in results] == ["first", "second"]
    assert results[0][2]["run_id"] != results[1][2]["run_id"]
