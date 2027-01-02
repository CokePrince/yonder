"""Loopback fake provider tests; no external network or real credentials."""
import asyncio
import os
import unittest
from dataclasses import replace
from unittest.mock import PropertyMock, patch

try:
    from aiohttp import WSMsgType, web
    from livekit import rtc
    from livekit.agents import APIConnectionError, stt
    from voice.bailian import BailianConfig, CosyVoice, FunASR
except ImportError:
    web = None


@unittest.skipIf(web is None, "optional voice SDK not installed")
class BailianSDKTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.commands = []
        self.cancelled = asyncio.Event()
        self.hold_tts = False
        self.fail_asr = False
        app = web.Application()
        app.router.add_get("/", self.provider)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        self.site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await self.site.start()
        port = self.site._server.sockets[0].getsockname()[1]
        self.url_patch = patch.object(BailianConfig, "url", new_callable=PropertyMock, return_value=f"http://127.0.0.1:{port}/")
        self.url_patch.start()
        self.config = BailianConfig(api_key="synthetic", workspace_id="test", voice="synthetic-voice")

    async def asyncTearDown(self):
        self.url_patch.stop()
        await self.runner.cleanup()

    async def provider(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        start = await ws.receive_json()
        self.commands.append(start)
        task_id = start["header"]["task_id"]
        is_asr = start["payload"]["task"] == "asr"
        async def emit(event, payload=None):
            await ws.send_json({"header": {"event": event, "task_id": task_id}, "payload": payload or {}})
        await emit("task-started")
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                if self.fail_asr:
                    await emit("task-failed")
                    break
                for text, final in (("点", False), ("点动", True)):
                    await emit("result-generated", {"output": {"sentence": {"text": text, "sentence_id": 1, "sentence_end": final, "begin_time": 0, "end_time": 100 if final else None}}})
                # A duplicate delivery must not create a second participant event.
                await emit("result-generated", {"output": {"sentence": {"text": "点动", "sentence_id": 1, "sentence_end": True}}})
                # The same words spoken again as a distinct sentence must survive.
                await emit("result-generated", {"output": {"sentence": {"text": "点动", "sentence_id": 2, "sentence_end": True}}})
            elif msg.type == WSMsgType.TEXT:
                command = msg.json()
                self.commands.append(command)
                action = command["header"]["action"]
                if action == "continue-task":
                    await ws.send_bytes(bytes(4800))
                elif action == "finish-task":
                    if command["payload"]["input"].get("directive") == "cancel":
                        self.cancelled.set()
                        break
                    if is_asr or not self.hold_tts:
                        await emit("task-finished")
                        break
        await ws.close()
        return ws

    async def test_asr_streams_partial_and_final_with_stable_sentence_identity(self):
        stream = FunASR(self.config).stream()
        stream.push_frame(rtc.AudioFrame(data=bytes(3200), sample_rate=16000, num_channels=1, samples_per_channel=1600))
        stream.end_input()
        events = [event async for event in stream]
        await stream.aclose()
        self.assertEqual([e.type for e in events], [stt.SpeechEventType.INTERIM_TRANSCRIPT, stt.SpeechEventType.FINAL_TRANSCRIPT, stt.SpeechEventType.FINAL_TRANSCRIPT])
        self.assertEqual([e.alternatives[0].text for e in events], ["点", "点动", "点动"])
        self.assertEqual(events[0].request_id, events[1].request_id)
        self.assertNotEqual(events[1].request_id, events[2].request_id)
        self.assertEqual(self.commands[0]["payload"]["model"], "fun-asr-realtime-2026-02-28")
        self.assertEqual(self.commands[-1]["header"]["action"], "finish-task")

    async def test_asr_sends_resolved_vocabulary_id(self):
        stream = FunASR(replace(self.config, vocabulary_id="vocab-session-123")).stream()
        stream.push_frame(rtc.AudioFrame(data=bytes(3200), sample_rate=16000, num_channels=1, samples_per_channel=1600))
        stream.end_input()
        _ = [event async for event in stream]
        await stream.aclose()
        self.assertEqual(self.commands[0]["payload"]["parameters"]["vocabulary_id"], "vocab-session-123")

    async def test_tts_streams_pcm_and_uses_configured_voice(self):
        stream = CosyVoice(self.config).synthesize("合成测试问题")
        frames = [event.frame async for event in stream]
        await stream.aclose()
        self.assertTrue(frames)
        self.assertEqual(frames[0].sample_rate, 24000)
        self.assertEqual(self.commands[0]["payload"]["parameters"]["voice"], "synthetic-voice")
        self.assertEqual([c["header"]["action"] for c in self.commands], ["run-task", "continue-task", "finish-task"])

    async def test_tts_emits_audio_before_input_finished(self):
        provider = CosyVoice(self.config)
        self.assertTrue(provider.capabilities.streaming)
        stream = provider.stream()
        stream.push_text("first chunk")
        first = await asyncio.wait_for(stream.__anext__(), 2)
        self.assertGreater(first.frame.samples_per_channel, 0)
        self.assertNotIn("finish-task", [c["header"]["action"] for c in self.commands])
        stream.push_text(" second chunk")
        stream.end_input()
        rest = [event async for event in stream]
        await stream.aclose()
        self.assertTrue(rest)
        self.assertEqual(len([c for c in self.commands if c["header"]["action"] == "run-task"]), 1)
        self.assertEqual([c["payload"]["input"]["text"] for c in self.commands if c["header"]["action"] == "continue-task"], ["first chunk", " second chunk"])

    async def test_tts_cancel_sends_cancel_directive(self):
        self.hold_tts = True
        stream = CosyVoice(self.config).synthesize("测试")
        await asyncio.wait_for(stream.__anext__(), 2)
        await stream.aclose()
        await asyncio.wait_for(self.cancelled.wait(), 2)

    async def test_provider_failure_does_not_contain_provider_payload(self):
        self.fail_asr = True
        stream = FunASR(self.config).stream()
        stream.push_frame(rtc.AudioFrame(data=bytes(3200), sample_rate=16000, num_channels=1, samples_per_channel=1600))
        with self.assertRaises(APIConnectionError):
            async for _ in stream:
                pass
        await stream.aclose()

    async def test_environment_requires_voice_and_valid_workspace(self):
        values = {"DASHSCOPE_API_KEY": "synthetic", "DASHSCOPE_WORKSPACE_ID": "test-workspace", "DASHSCOPE_TTS_VOICE": "voice-id"}
        with patch.dict(os.environ, values, clear=True):
            config = BailianConfig.from_env()
            self.assertEqual(config.asr_model, "fun-asr-realtime-2026-02-28")
            self.assertEqual(config.tts_model, "cosyvoice-v3.5-flash")
        with patch.dict(os.environ, {**values, "DASHSCOPE_WORKSPACE_ID": "evil.example/path"}, clear=True):
            with self.assertRaises(ValueError): BailianConfig.from_env()
        with patch.dict(os.environ, {**values, "DASHSCOPE_TTS_VOICE": ""}, clear=True):
            with self.assertRaises(ValueError): BailianConfig.from_env()
