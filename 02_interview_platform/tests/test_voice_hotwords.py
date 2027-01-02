"""Session-bound hotwords: fake backend and fake Bailian HTTP protocol."""
import unittest
from unittest.mock import AsyncMock, patch

try:
    from voice.bailian import BailianConfig
    from voice.hotwords import resolve_vocabulary
    from voice.local_worker import LocalBackend
except ImportError:
    BailianConfig = None


@unittest.skipIf(BailianConfig is None, "optional voice SDK not installed")
class HotwordTests(unittest.IsolatedAsyncioTestCase):
    async def test_resource_authentication_and_unknown_topic(self):
        class Response:
            status = 404
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
        class Client:
            def get(self, url, headers):
                self.url, self.headers = url, headers
                return Response()
        client = Client()
        backend = LocalBackend(client, "http://localhost", "session", "participant", "worker")
        self.assertIsNone(await backend.asr_hotwords())
        self.assertEqual(client.headers["Authorization"], "Bearer participant")
        self.assertTrue(client.url.endswith("/knowledge/resources/asr_hotwords"))
        with patch("voice.hotwords.aiohttp.ClientSession") as remote:
            self.assertIsNone(await resolve_vocabulary(backend, BailianConfig("key", "workspace", "voice")))
            remote.assert_not_called()

    async def test_create_then_reuse_verified_model_version_and_terms(self):
        class Backend:
            version = "v1"
            async def asr_hotwords(self):
                return {"kb_id": "kb", "kb_version": self.version, "data": [
                    {"term": "涡旋振荡器", "boost_hint": "5"},
                    {"term": "品牌", "trigger_context": "conditional_brand_mention"}]}
        class Provider:
            def __init__(self): self.entries, self.calls = {}, []
            async def __aenter__(self): return self
            async def __aexit__(self, *args): pass
            def post(self, url, headers, json):
                self.calls.append(json["input"])
                inp = json["input"]
                self.assert_auth = headers["Authorization"]
                if inp["action"] == "list_vocabulary":
                    output = {"vocabulary_list": [{"vocabulary_id": key, "status": "OK"} for key in self.entries if key.startswith("vocab-" + inp["prefix"] + "-")]}
                elif inp["action"] == "create_vocabulary":
                    key = "vocab-" + inp["prefix"] + "-123"
                    self.entries[key] = {"target_model": inp["target_model"], "vocabulary": inp["vocabulary"], "status": "OK"}
                    output = {"vocabulary_id": key}
                else:
                    output = self.entries[inp["vocabulary_id"]]
                class Response:
                    async def __aenter__(self): return self
                    async def __aexit__(self, *args): pass
                    def raise_for_status(self): pass
                    async def json(self): return {"output": output}
                return Response()
        provider = Provider()
        config = BailianConfig("secret", "workspace", "voice")
        with patch("voice.hotwords.aiohttp.ClientSession", return_value=provider):
            first = await resolve_vocabulary(Backend(), config)
            second = await resolve_vocabulary(Backend(), config)
            other = Backend()
            other.version = "v2"
            third = await resolve_vocabulary(other, config)
        self.assertEqual(first, second)
        self.assertNotEqual(first, third)
        self.assertEqual(provider.assert_auth, "Bearer secret")
        creates = [call for call in provider.calls if call["action"] == "create_vocabulary"]
        self.assertEqual(len(creates), 2)
        self.assertEqual(creates[0]["target_model"], config.asr_model)
        self.assertEqual(creates[0]["vocabulary"], [{"text": "涡旋振荡器", "weight": 5}])

    async def test_failure_is_not_a_success(self):
        backend = AsyncMock()
        backend.asr_hotwords.return_value = {"kb_id": "kb", "kb_version": "v1", "data": [{"term": "测试"}]}
        with patch("voice.hotwords.aiohttp.ClientSession", side_effect=RuntimeError("secret")):
            with self.assertLogs("voice.hotwords", level="WARNING") as logs:
                self.assertIsNone(await resolve_vocabulary(backend, BailianConfig("secret", "workspace", "voice")))
        self.assertNotIn("secret", str(logs.output))
