"""Model Studio WebSocket adapters for the experimental LiveKit worker.

Only backend-approved questions are synthesized. Never log provider payloads,
audio, transcript text, or credentials.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import re
import uuid
from dataclasses import dataclass, replace

import aiohttp
from livekit import rtc
from livekit.agents import APIConnectOptions, APIConnectionError, stt, tts
from livekit.agents.types import DEFAULT_API_CONNECT_OPTIONS, NOT_GIVEN


@dataclass(frozen=True, repr=False)
class BailianConfig:
    api_key: str
    workspace_id: str
    voice: str
    asr_model: str = "fun-asr-realtime-2026-02-28"
    tts_model: str = "cosyvoice-v3.5-flash"
    vocabulary_id: str = ""

    @classmethod
    def from_env(cls) -> BailianConfig:
        config = cls(
            api_key=os.getenv("DASHSCOPE_API_KEY", "").strip(),
            workspace_id=os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip(),
            voice=os.getenv("DASHSCOPE_TTS_VOICE", "").strip(),
            asr_model=os.getenv("DASHSCOPE_ASR_MODEL", "fun-asr-realtime-2026-02-28").strip(),
            tts_model=os.getenv("DASHSCOPE_TTS_MODEL", "cosyvoice-v3.5-flash").strip(),
            vocabulary_id=os.getenv("DASHSCOPE_VOCABULARY_ID", "").strip(),
        )
        if not config.api_key or not config.voice or not config.asr_model or not config.tts_model:
            raise ValueError("Bailian API key, model names and TTS voice ID are required")
        if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", config.workspace_id):
            raise ValueError("A valid Beijing workspace ID is required")
        return config

    @property
    def url(self) -> str:
        return f"wss://{self.workspace_id}.cn-beijing.maas.aliyuncs.com/api-ws/v1/inference"


def command(action: str, task_id: str, payload: dict) -> dict:
    return {"header": {"action": action, "task_id": task_id, "streaming": "duplex"}, "payload": payload}


async def receive_event(ws, task_id: str):
    msg = await ws.receive()
    if msg.type == aiohttp.WSMsgType.BINARY:
        return "audio", msg.data
    if msg.type != aiohttp.WSMsgType.TEXT:
        raise APIConnectionError("Bailian WebSocket closed unexpectedly")
    try:
        obj = msg.json()
        header = obj["header"]
        if header["task_id"] != task_id:
            raise ValueError("task ID mismatch")
        event = header["event"]
        payload = obj.get("payload") or {}
        if not isinstance(payload, dict):
            raise ValueError("invalid payload")
    except (ValueError, KeyError, TypeError):
        raise APIConnectionError("Invalid Bailian event") from None
    if event == "task-failed":
        raise APIConnectionError("Bailian task failed")
    return event, payload


async def wait_started(ws, task_id: str, timeout: float) -> None:
    event, _ = await asyncio.wait_for(receive_event(ws, task_id), timeout)
    if event != "task-started":
        raise APIConnectionError("Bailian task did not start")


class FunASR(stt.STT):
    def __init__(self, config: BailianConfig):
        super().__init__(capabilities=stt.STTCapabilities(streaming=True, interim_results=True, offline_recognize=False))
        self.config = config

    @property
    def model(self): return self.config.asr_model

    @property
    def provider(self): return "alibaba-cloud-model-studio"

    async def _recognize_impl(self, buffer, *, language=NOT_GIVEN, conn_options):
        raise NotImplementedError("Fun-ASR adapter supports streaming only")

    def stream(self, *, language=NOT_GIVEN, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return FunASRStream(self, replace(conn_options, max_retry=0))


class FunASRStream(stt.SpeechStream):
    def __init__(self, provider: FunASR, options: APIConnectOptions):
        self.config = provider.config
        super().__init__(stt=provider, conn_options=options, sample_rate=16000)

    async def _run(self):
        task_id = str(uuid.uuid4())
        params = {"format": "pcm", "sample_rate": 16000, "language_hints": ["zh"]}
        if self.config.vocabulary_id:
            params["vocabulary_id"] = self.config.vocabulary_id
        payload = {"task_group": "audio", "task": "asr", "function": "recognition",
                   "model": self.config.asr_model, "parameters": params, "input": {}}
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=self._conn_options.timeout)) as client:
                async with client.ws_connect(self.config.url, headers={"Authorization": f"Bearer {self.config.api_key}"}) as ws:
                    await ws.send_json(command("run-task", task_id, payload))
                    await wait_started(ws, task_id, self._conn_options.timeout)
                    finishing = asyncio.Event()

                    async def send_audio():
                        async for frame in self._input_ch:
                            if isinstance(frame, rtc.AudioFrame):
                                if frame.num_channels != 1:
                                    raise APIConnectionError("Fun-ASR requires mono audio")
                                await ws.send_bytes(frame.data.tobytes())
                        finishing.set()
                        await ws.send_json(command("finish-task", task_id, {"input": {}}))

                    async def receive_transcripts():
                        finalized_sentence_ids = set()
                        while True:
                            event, data = await receive_event(ws, task_id)
                            if event == "task-finished":
                                return
                            if event != "result-generated":
                                continue
                            sentence = data.get("output", {}).get("sentence") or {}
                            if sentence.get("heartbeat") or not sentence.get("text"):
                                continue
                            sentence_id = sentence.get("sentence_id")
                            if sentence_id is not None and sentence_id in finalized_sentence_ids:
                                continue
                            final = sentence.get("sentence_end") is True
                            if final and sentence_id is not None:
                                finalized_sentence_ids.add(sentence_id)
                            speech = stt.SpeechData(language="zh", text=sentence["text"],
                                start_time=(sentence.get("begin_time") or 0) / 1000,
                                end_time=(sentence.get("end_time") or 0) / 1000)
                            self._event_ch.send_nowait(stt.SpeechEvent(
                                type=stt.SpeechEventType.FINAL_TRANSCRIPT if final else stt.SpeechEventType.INTERIM_TRANSCRIPT,
                                request_id=f"{task_id}:{sentence_id if sentence_id is not None else ''}", alternatives=[speech]))

                    sender = asyncio.create_task(send_audio())
                    receiver = asyncio.create_task(receive_transcripts())
                    try:
                        done, _ = await asyncio.wait((sender, receiver), return_when=asyncio.FIRST_COMPLETED)
                        for task in done: task.result()
                        if receiver in done and not sender.done():
                            if not finishing.is_set():
                                raise APIConnectionError("Bailian ASR ended before audio input")
                            await asyncio.wait_for(sender, self._conn_options.timeout)
                        if not receiver.done():
                            await asyncio.wait_for(receiver, self._conn_options.timeout)
                    finally:
                        for task in (sender, receiver):
                            if not task.done(): task.cancel()
                        await asyncio.gather(sender, receiver, return_exceptions=True)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise APIConnectionError("Bailian ASR unavailable") from None


class CosyVoice(tts.TTS):
    def __init__(self, config: BailianConfig):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=True), sample_rate=24000, num_channels=1)
        self.config = config

    @property
    def model(self): return self.config.tts_model

    @property
    def provider(self): return "alibaba-cloud-model-studio"

    def synthesize(self, text, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return self._synthesize_with_stream(text, conn_options=replace(conn_options, max_retry=0))

    def stream(self, *, conn_options=DEFAULT_API_CONNECT_OPTIONS):
        return CosyVoiceStream(self, replace(conn_options, max_retry=0))


class CosyVoiceStream(tts.SynthesizeStream):
    def __init__(self, provider: CosyVoice, options: APIConnectOptions):
        self.config = provider.config
        super().__init__(tts=provider, conn_options=options)

    async def _run(self, output_emitter: tts.AudioEmitter):
        output_emitter.initialize(request_id=str(uuid.uuid4()), sample_rate=24000,
                                  num_channels=1, mime_type="audio/pcm", frame_size_ms=20, stream=True)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=self._conn_options.timeout)) as client:
                async for first in self._input_ch:
                    if not isinstance(first, str) or not first:
                        continue
                    task_id = str(uuid.uuid4())
                    payload = {"task_group": "audio", "task": "tts", "function": "SpeechSynthesizer",
                               "model": self.config.tts_model, "input": {}, "parameters": {
                                   "text_type": "PlainText", "voice": self.config.voice,
                                   "format": "pcm", "sample_rate": 24000}}
                    finished = False
                    output_emitter.start_segment(segment_id=task_id)
                    async with client.ws_connect(self.config.url, headers={"Authorization": f"Bearer {self.config.api_key}"}) as ws:
                        sender = None
                        try:
                            await ws.send_json(command("run-task", task_id, payload))
                            await wait_started(ws, task_id, self._conn_options.timeout)

                            async def send_text():
                                await ws.send_json(command("continue-task", task_id, {"input": {"text": first}}))
                                async for chunk in self._input_ch:
                                    if isinstance(chunk, self._FlushSentinel):
                                        break
                                    if chunk:
                                        await ws.send_json(command("continue-task", task_id, {"input": {"text": chunk}}))
                                await ws.send_json(command("finish-task", task_id, {"input": {}}))

                            sender = asyncio.create_task(send_text())
                            while True:
                                event, data = await asyncio.wait_for(receive_event(ws, task_id), self._conn_options.timeout)
                                if event == "audio":
                                    output_emitter.push(data)
                                elif event == "task-finished":
                                    finished = True
                                    await sender
                                    break
                            output_emitter.end_segment()
                        finally:
                            if sender is not None:
                                if not sender.done(): sender.cancel()
                                await asyncio.gather(sender, return_exceptions=True)
                            if not finished and not ws.closed:
                                with contextlib.suppress(Exception, asyncio.CancelledError):
                                    await asyncio.wait_for(ws.send_json(command("finish-task", task_id, {"input": {"directive": "cancel"}})), 1)
        except asyncio.CancelledError:
            raise
        except Exception:
            raise APIConnectionError("Bailian TTS unavailable") from None
