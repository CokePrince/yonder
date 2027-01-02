import asyncio
import os
import sys
import types
from datetime import timedelta
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from backend.app.voice import (ApprovedQuestion, SpeechInterruption, Transcript,
                               VoiceBridge, VoiceConsent, VoiceUnavailable,
                               issue_livekit_token)


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.messages, self.captions, self.interruptions, self.fallbacks = [], [], [], []
        async def message(*x): self.messages.append(x)
        async def caption(*x): self.captions.append(x)
        async def approved(session, action):
            if session == "s1" and action == "a1":
                return ApprovedQuestion(action_id="a1", text="请说说经历。")
            return None
        async def interrupted(*x): self.interruptions.append(x)
        async def fallback(*x): self.fallbacks.append(x)
        self.bridge = VoiceBridge(message, caption, approved, interrupted, fallback)
        self.consent = VoiceConsent(audio_processing=True, audio_storage=False)

    async def test_partial_only_caption_and_final_uses_message_sink(self):
        await self.bridge.transcript("s1", self.consent, Transcript(text="点", is_final=False, idempotency_key="t1"))
        self.assertEqual(self.messages, [])
        await self.bridge.transcript("s1", self.consent, Transcript(text="点动", is_final=True, idempotency_key="t1"))
        self.assertEqual(self.messages, [("s1", "点动", "t1")])
        self.assertEqual(self.captions, [("s1", "点")])

    async def test_consent_and_session_approval(self):
        with self.assertRaises(PermissionError):
            await self.bridge.transcript("s1", VoiceConsent(audio_processing=False), Transcript(text="x", is_final=True, idempotency_key="t"))
        class TTS:
            async def synthesize(self, text): return text.encode()
        self.assertEqual(await self.bridge.synthesize_approved("s1", "a1", self.consent, TTS()), "请说说经历。".encode())
        with self.assertRaises(PermissionError):
            await self.bridge.synthesize_approved("s2", "a1", self.consent, TTS())
        with self.assertRaises(ValidationError):
            VoiceConsent(audio_processing=False, audio_storage=True)

    async def test_interruption_and_fallback(self):
        event = SpeechInterruption(action_id="a1", played_text="请说", unplayed_text="说经历。", idempotency_key="i1")
        await self.bridge.interrupted("s1", event)
        self.assertEqual(self.interruptions, [("s1", event)])
        with self.assertRaises(ValueError):
            await self.bridge.interrupted("s1", event.model_copy(update={"unplayed_text": "错误"}))
        class BrokenTTS:
            async def synthesize(self, text): raise RuntimeError("provider error")
        with self.assertRaises(VoiceUnavailable):
            await self.bridge.synthesize_approved("s1", "a1", self.consent, BrokenTTS())
        await self.bridge.stt_failed("s1")
        self.assertEqual(self.fallbacks, [("s1", "tts"), ("s1", "stt")])

    async def test_mocked_token_grants_are_room_and_microphone_scoped(self):
        captured = {}
        class Grants:
            def __init__(self, **values): captured["grants"] = values
        class Token:
            def __init__(self, key, secret): pass
            def with_identity(self, value): captured["identity"] = value; return self
            def with_grants(self, value): return self
            def with_ttl(self, value): captured["ttl"] = value; return self
            def to_jwt(self): return "mock-token"
        fake = types.ModuleType("livekit")
        fake.api = types.SimpleNamespace(AccessToken=Token, VideoGrants=Grants)
        with patch.dict(sys.modules, {"livekit": fake}):
            self.assertEqual(issue_livekit_token(room="s1", identity="p1", consent=self.consent,
                                                 api_key="key", api_secret="secret"), "mock-token")
        self.assertEqual(captured["identity"], "p1")
        self.assertEqual(captured["ttl"], timedelta(minutes=10))
        self.assertEqual(captured["grants"]["room"], "s1")
        self.assertEqual(captured["grants"]["can_publish_sources"], ["microphone"])
        self.assertFalse(captured["grants"]["can_publish_data"])

    async def test_missing_credentials_fail_closed(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(VoiceUnavailable):
                issue_livekit_token(room="s1", identity="p1", consent=self.consent)
            with self.assertRaises(PermissionError):
                issue_livekit_token(room="s1", identity="p1", consent=VoiceConsent(audio_processing=False))

    async def test_dotenv_tts_overrides_prioritize_dotenv(self):
        import tempfile
        from pathlib import Path
        from backend.app.voice import _dotenv_tts_overrides

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "DASHSCOPE_TTS_MODEL=cosyvoice-v3.5-flash\n"
                "DASHSCOPE_TTS_VOICE=dotenv-voice-id\n"
                "VOICE_WORKER_TOKEN=dotenv-worker-token\n",
                encoding="utf-8",
            )
            self.assertEqual(
                _dotenv_tts_overrides(root),
                {"DASHSCOPE_TTS_MODEL": "cosyvoice-v3.5-flash", "DASHSCOPE_TTS_VOICE": "dotenv-voice-id"},
            )


if __name__ == "__main__":
    unittest.main()
