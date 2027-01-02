"""Optional SDK construction test; no room, microphone, model or API call."""
import os
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

try:
    from livekit.agents import AgentSession, UserInputTranscribedEvent
    from voice.worker import start_session, ApprovedSpeech
except ImportError:
    AgentSession = None


@unittest.skipIf(AgentSession is None, "optional LiveKit Agents SDK not installed")
class SDKConstructionTests(unittest.IsolatedAsyncioTestCase):
    async def test_pending_opening_plays_once_without_transcript(self):
        class Backend:
            async def audio_allowed(self): return True
            async def approved_current(self, action_id): return True
            async def pending_speech(self): return ApprovedSpeech('opening', 'opening question')
            async def playback_completed(self, action_id, key): pass
            async def fallback(self, reason): raise AssertionError(reason)
        class Handle:
            interrupted = False
            async def wait_for_playout(self): pass
            def exception(self): return None
        with patch.dict(os.environ, {'DASHSCOPE_API_KEY': 'synthetic', 'DASHSCOPE_WORKSPACE_ID': 'test', 'DASHSCOPE_TTS_VOICE': 'test'}):
            with patch.object(AgentSession, 'start', new_callable=AsyncMock), patch.object(AgentSession, 'say', return_value=Handle()) as say:
                session = await start_session(object(), Backend(), 'participant-test')
                await asyncio.sleep(.5)
                say.assert_called_once_with('opening question', allow_interruptions=True, add_to_chat_ctx=False)
                await session.aclose()

    async def test_explicit_provider_pair_does_not_require_bailian_env(self):
        from voice.bailian import BailianConfig, CosyVoice, FunASR
        class Backend:
            async def audio_allowed(self): return True
        config = BailianConfig(api_key="synthetic", workspace_id="test", voice="synthetic")
        with patch.dict(os.environ, {}, clear=True), patch.object(AgentSession, "start", new_callable=AsyncMock):
            session = await start_session(object(), Backend(), "participant-test", stt_provider=FunASR(config), tts_provider=CosyVoice(config))
            await session.aclose()
            with self.assertRaises(ValueError):
                await start_session(object(), Backend(), "participant-test", stt_provider=FunASR(config))

    async def test_local_construction_and_explicit_no_recording(self):
        class Backend:
            async def audio_allowed(self): return True
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "synthetic", "DASHSCOPE_WORKSPACE_ID": "workspace-test", "DASHSCOPE_TTS_VOICE": "voice-test"}):
            with patch.object(AgentSession, "start", new_callable=AsyncMock) as mocked:
                session = await start_session(object(), Backend(), "participant-test")
                options = mocked.await_args.kwargs
                self.assertFalse(options["record"])
                self.assertFalse(options["session_host"])
                self.assertEqual(options["room_options"].participant_identity, "participant-test")
                self.assertFalse(options["room_options"].text_input)
                await session.aclose()

    async def test_session_vocabulary_is_scoped_to_knowledge(self):
        from voice.bailian import FunASR
        class Backend:
            async def audio_allowed(self): return True
            async def asr_hotwords(self): return None
        env = {"DASHSCOPE_API_KEY": "key", "DASHSCOPE_WORKSPACE_ID": "workspace", "DASHSCOPE_TTS_VOICE": "voice", "DASHSCOPE_VOCABULARY_ID": "unrelated-global"}
        with patch.dict(os.environ, env, clear=True), patch.object(AgentSession, "start", new_callable=AsyncMock), patch("voice.bailian.FunASR", wraps=FunASR) as factory:
            with patch("voice.hotwords.resolve_vocabulary", new_callable=AsyncMock, return_value=None):
                session = await start_session(object(), Backend(), "participant-test")
                self.assertEqual(factory.call_args.args[0].vocabulary_id, "")
                await session.aclose()
            with patch("voice.hotwords.resolve_vocabulary", new_callable=AsyncMock, return_value="vocab-bound"):
                session = await start_session(object(), Backend(), "participant-test")
                self.assertEqual(factory.call_args.args[0].vocabulary_id, "vocab-bound")
                await session.aclose()

    async def test_partial_and_final_route_to_adapter_and_approved_speech(self):
        class Backend:
            def __init__(self): self.partials, self.finals, self.loading = [], [], []
            async def audio_allowed(self): return True
            async def approved_current(self, action_id): return action_id == "a1"
            async def caption(self, text): self.partials.append(text)
            async def generating(self, active, text=None): self.loading.append((active, text))
            async def submit_final(self, text, key):
                self.finals.append((text, key))
                return ApprovedSpeech("a1", "approved question")
            async def fallback(self, reason): raise AssertionError(reason)
            async def interruption_unknown(self, action_id, key): raise AssertionError("unexpected interruption")
        class Handle:
            interrupted = False
            async def wait_for_playout(self): pass
            def exception(self): return None
        backend = Backend()
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "synthetic", "DASHSCOPE_WORKSPACE_ID": "workspace-test", "DASHSCOPE_TTS_VOICE": "voice-test"}):
            with patch.object(AgentSession, "start", new_callable=AsyncMock), patch.object(AgentSession, "say", return_value=Handle()) as say:
                session = await start_session(object(), backend, "participant-test")
                session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="partial", is_final=False))
                await asyncio.sleep(0.01)
                self.assertEqual(backend.partials, ["partial"])
                self.assertEqual(backend.finals, [])
                session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="final", is_final=True))
                await asyncio.sleep(0.01)
                self.assertEqual(backend.finals[0][0], "final")
                self.assertTrue(backend.finals[0][1])
                self.assertEqual(backend.loading, [(True, "final"), (False, None)])
                say.assert_called_once_with("approved question", allow_interruptions=True, add_to_chat_ctx=False)
                await session.aclose()

    async def test_speech_interrupts_before_slow_authorization(self):
        for is_final in (False, True):
            with self.subTest(is_final=is_final):
                authorization = asyncio.Event()
                authorization.set()
                spoken = asyncio.Event()
                stopped = asyncio.Event()

                class Backend:
                    async def audio_allowed(self):
                        await authorization.wait()
                        return True
                    async def approved_current(self, action_id): return True
                    async def caption(self, text): pass
                    async def submit_final(self, text, key): return ApprovedSpeech("a1", "approved")
                    async def interruption_unknown(self, action_id, key): pass
                    async def fallback(self, reason): pass

                class Handle:
                    interrupted = False
                    def done(self): return stopped.is_set()
                    async def wait_for_playout(self):
                        spoken.set()
                        await stopped.wait()
                    def exception(self): return None
                    def interrupt(self):
                        self.interrupted = True
                        stopped.set()

                handle = Handle()
                with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "synthetic", "DASHSCOPE_WORKSPACE_ID": "workspace-test", "DASHSCOPE_TTS_VOICE": "voice-test"}):
                    with patch.object(AgentSession, "start", new_callable=AsyncMock), patch.object(AgentSession, "say", return_value=handle):
                        session = await start_session(object(), Backend(), "participant-test")
                        session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="first", is_final=True, item_id="one"))
                        await asyncio.wait_for(spoken.wait(), 1)
                        authorization.clear()
                        with patch.object(session, "interrupt", side_effect=handle.interrupt) as interrupt:
                            session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="new speech", is_final=is_final, item_id="two"))
                            interrupt.assert_called_once()
                            self.assertTrue(stopped.is_set())
                        authorization.set()
                        await asyncio.sleep(0.05)
                        await session.aclose()

    async def test_final_ids_deduplicate_without_merging_repeated_words(self):
        class Backend:
            def __init__(self): self.finals = []
            async def audio_allowed(self): return True
            async def submit_final(self, text, key):
                self.finals.append((text, key))
                return None
            async def fallback(self, reason): raise AssertionError(reason)
        backend = Backend()
        with patch.dict(os.environ, {"DASHSCOPE_API_KEY": "synthetic", "DASHSCOPE_WORKSPACE_ID": "workspace-test", "DASHSCOPE_TTS_VOICE": "voice-test"}):
            with patch.object(AgentSession, "start", new_callable=AsyncMock):
                session = await start_session(object(), backend, "participant-test")
                for item_id in ("one", "one", "two"):
                    session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="same words", is_final=True, item_id=item_id))
                no_id = UserInputTranscribedEvent(transcript="same words", is_final=True)
                session.emit("user_input_transcribed", no_id)
                session.emit("user_input_transcribed", no_id)
                session.emit("user_input_transcribed", UserInputTranscribedEvent(transcript="same words", is_final=True))
                await asyncio.sleep(0.05)
                self.assertEqual(len(backend.finals), 4)
                self.assertEqual(len({key for _, key in backend.finals}), 4)
                await session.aclose()

    async def test_load_worker_env_prioritizes_dotenv_tts_config(self):
        import tempfile
        from pathlib import Path
        from voice.local_worker import load_worker_env

        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "DASHSCOPE_TTS_MODEL=cosyvoice-v3.5-flash\n"
                "DASHSCOPE_TTS_VOICE=voice-from-dotenv\n"
                "VOICE_WORKER_TOKEN=token-from-dotenv\n",
                encoding="utf-8",
            )
            stale = {
                "DASHSCOPE_TTS_MODEL": "stale-model",
                "DASHSCOPE_TTS_VOICE": "stale-voice",
                "VOICE_WORKER_TOKEN": "token-from-process",
            }
            with patch.dict(os.environ, stale, clear=True):
                load_worker_env(env_file)
                self.assertEqual(os.environ["DASHSCOPE_TTS_MODEL"], "cosyvoice-v3.5-flash")
                self.assertEqual(os.environ["DASHSCOPE_TTS_VOICE"], "voice-from-dotenv")
                self.assertEqual(os.environ["VOICE_WORKER_TOKEN"], "token-from-process")
