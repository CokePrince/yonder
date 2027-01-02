"""Voice boundaries. This module does not connect to a media or model provider.

Callers must authenticate and authorize the session before using these functions.
"""
from __future__ import annotations

import os
import asyncio
from pathlib import Path
import socket
import subprocess
from urllib.parse import urlsplit
from datetime import timedelta
from typing import Awaitable, Callable, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator


class VoiceUnavailable(RuntimeError):
    pass


class VoiceConsent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio_processing: bool
    audio_storage: bool = False

    @model_validator(mode="after")
    def storage_requires_processing(self):
        if self.audio_storage and not self.audio_processing:
            raise ValueError("audio storage requires audio processing consent")
        return self


class Transcript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=20000)
    is_final: bool
    # Stable provider/worker turn identifier, reused on retry.
    idempotency_key: str = Field(min_length=1, max_length=200)


class ApprovedQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=20000)


class SpeechInterruption(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action_id: str = Field(min_length=1)
    # Supplied by playback acknowledgement, never inferred from generated audio.
    played_text: str
    unplayed_text: str
    idempotency_key: str = Field(min_length=1, max_length=200)


class STTProvider(Protocol):
    async def transcribe(self, audio: bytes) -> Transcript: ...


class TTSProvider(Protocol):
    async def synthesize(self, text: str) -> bytes: ...


# Persist through the same authenticated orchestrator service as text messages.
MessageSink = Callable[[str, str, str], Awaitable[object]]
CaptionSink = Callable[[str, str], Awaitable[None]]
# Must read an approved action belonging to session_id from trusted storage.
ApprovedLookup = Callable[[str, str], Awaitable[ApprovedQuestion | None]]
InterruptionSink = Callable[[str, SpeechInterruption], Awaitable[None]]
FallbackSink = Callable[[str, Literal["stt", "tts"]], Awaitable[None]]


class VoiceBridge:
    def __init__(self, messages: MessageSink, captions: CaptionSink,
                 approved: ApprovedLookup, interruptions: InterruptionSink,
                 fallback: FallbackSink):
        self._messages = messages
        self._captions = captions
        self._approved = approved
        self._interruptions = interruptions
        self._fallback = fallback

    async def transcript(self, session_id: str, consent: VoiceConsent, result: Transcript):
        if not consent.audio_processing:
            raise PermissionError("temporary audio processing not consented")
        if not result.text.strip():
            raise ValueError("empty transcript")
        if not result.is_final:
            # Ephemeral display only; caption transport must not persist or log it.
            await self._captions(session_id, result.text)
            return None
        return await self._messages(session_id, result.text, result.idempotency_key)

    async def synthesize_approved(self, session_id: str, action_id: str,
                                  consent: VoiceConsent, provider: TTSProvider) -> bytes:
        if not consent.audio_processing:
            raise PermissionError("temporary audio processing not consented")
        question = await self._approved(session_id, action_id)
        if question is None or question.action_id != action_id:
            raise PermissionError("approved question unavailable")
        try:
            return await provider.synthesize(question.text)
        except Exception as exc:
            await self._fallback(session_id, "tts")
            raise VoiceUnavailable("speech unavailable; continue in text") from exc

    async def interrupted(self, session_id: str, event: SpeechInterruption):
        question = await self._approved(session_id, event.action_id)
        if question is None or question.action_id != event.action_id:
            raise PermissionError("approved question unavailable")
        if event.played_text + event.unplayed_text != question.text:
            raise ValueError("playback segments must partition approved text")
        await self._interruptions(session_id, event)

    async def stt_failed(self, session_id: str):
        await self._fallback(session_id, "stt")


def issue_livekit_token(*, room: str, identity: str, consent: VoiceConsent,
                        api_key: str | None = None, api_secret: str | None = None) -> str:
    """Issue only after session authorization and voice-processing consent.

    The caller determines room and identity from server-side session data. Never log
    the result. The short-lived token is not a media connectivity test.
    """
    if not consent.audio_processing:
        raise PermissionError("temporary audio processing not consented")
    if not room.strip() or not identity.strip():
        raise ValueError("room and identity are required")
    api_key = api_key or os.environ.get("LIVEKIT_API_KEY")
    api_secret = api_secret or os.environ.get("LIVEKIT_API_SECRET")
    if not api_key or not api_secret:
        raise VoiceUnavailable("LiveKit credentials unavailable")
    try:
        from livekit import api
    except ImportError as exc:
        raise VoiceUnavailable("optional livekit-api dependency unavailable") from exc
    return (api.AccessToken(api_key, api_secret)
            .with_identity(identity)
            .with_grants(api.VideoGrants(room_join=True, room=room,
                                         can_publish=True, can_subscribe=True,
                                         can_publish_data=False,
                                         can_publish_sources=["microphone"]))
            .with_ttl(timedelta(minutes=10)).to_jwt())


_workers: dict[str, subprocess.Popen] = {}
_worker_lock = asyncio.Lock()
_TTS_DOTENV_KEYS = ("DASHSCOPE_TTS_MODEL", "DASHSCOPE_TTS_VOICE")


def _dotenv_tts_overrides(root: Path) -> dict[str, str]:
    """Read CosyVoice model/voice directly from .env so edits take effect without stale env."""
    env_path = root / ".env"
    if not env_path.is_file():
        return {}
    try:
        from dotenv import dotenv_values
        values = dotenv_values(env_path)
    except ImportError:
        values = {}
        for raw in env_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            values[key.strip()] = val.strip().strip("\"'")
    return {k: values[k].strip() for k in _TTS_DOTENV_KEYS if k in values and values[k] is not None}


def voice_status() -> dict:
    """Local availability only; provider quality is validated separately."""
    root = Path(__file__).resolve().parents[2]
    interpreter = Path(os.getenv("VOICE_PYTHON", str(root / ".venv-voice/Scripts/python.exe")))
    endpoint = urlsplit(os.getenv("LIVEKIT_URL", ""))
    configured = bool(os.getenv("LIVEKIT_API_KEY") and os.getenv("LIVEKIT_API_SECRET")
                      and endpoint.scheme in ("ws", "wss")
                      and endpoint.hostname in ("localhost", "127.0.0.1", "::1"))
    reachable = False
    if configured:
        try:
            with socket.create_connection((endpoint.hostname, endpoint.port or (443 if endpoint.scheme == "wss" else 80)), timeout=0.15):
                reachable = True
        except (OSError, ValueError):
            pass
    tts_overrides = _dotenv_tts_overrides(root)
    worker_configured = interpreter.is_file() and all(
        (tts_overrides[name] if name in tts_overrides else os.getenv(name))
        for name in ("VOICE_WORKER_TOKEN", "DASHSCOPE_API_KEY", "DASHSCOPE_WORKSPACE_ID", "DASHSCOPE_TTS_VOICE"))
    try:
        from livekit import api  # noqa: F401
        token_support = True
    except ImportError:
        token_support = False
    return {"voice_available": os.getenv("VOICE_ENABLED", "false").lower() == "true" and configured and reachable and worker_configured and token_support,
            "configured": configured, "server_reachable": reachable,
            "worker_configured": worker_configured}


async def open_local_voice(session_id: str, participant_token: str, backend_url: str) -> dict:
    """Host authenticates the session and consent before calling this function.

    The existing worker rechecks live authorization before every provider action.
    Its participant token is inherited through environment, never command arguments.
    """
    from uuid import UUID
    session_id = str(UUID(session_id))
    if not voice_status()["voice_available"]:
        raise VoiceUnavailable("Local voice service is unavailable")
    endpoint = urlsplit(backend_url)
    if endpoint.scheme not in ("http", "https") or endpoint.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise VoiceUnavailable("The local voice worker requires a loopback backend")
    room = "interview-" + session_id
    identity = "participant-" + session_id
    token = issue_livekit_token(room=room, identity=identity, consent=VoiceConsent(audio_processing=True))
    async with _worker_lock:
        worker = _workers.get(session_id)
        if worker is None or worker.poll() is not None:
            root = Path(__file__).resolve().parents[2]
            interpreter = os.getenv("VOICE_PYTHON", str(root / ".venv-voice/Scripts/python.exe"))
            environment = {**os.environ, **_dotenv_tts_overrides(root),
                           "VOICE_EXPERIMENTAL_LOCAL": "true", "VOICE_SESSION_ID": session_id,
                           "VOICE_PARTICIPANT_TOKEN": participant_token, "VOICE_API_URL": backend_url}
            # Dynamically resolve admin custom DashScope voice configuration if bound
            try:
                from .admin import get_effective_api_config
                cfg = await get_effective_api_config(session_id=session_id)
                if cfg.get("dashscope_api_key"):
                    environment["DASHSCOPE_API_KEY"] = cfg["dashscope_api_key"]
                if cfg.get("ai_voice"):
                    environment["DASHSCOPE_TTS_VOICE"] = cfg["ai_voice"]
            except Exception:
                pass
            worker = subprocess.Popen([interpreter, "-m", "voice.local_worker"], cwd=root,
                                      env=environment, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                      creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _workers[session_id] = worker
        # The worker joins before its AgentSession waits for participant media.
        # Avoid handing the microphone token to a browser before that join.
        from livekit import api
        async with api.LiveKitAPI(os.environ["LIVEKIT_URL"], os.environ["LIVEKIT_API_KEY"],
                                  os.environ["LIVEKIT_API_SECRET"]) as client:
            for _ in range(80):
                if worker.poll() is not None:
                    raise VoiceUnavailable("The local voice worker could not start")
                try:
                    participants = await client.room.list_participants(api.ListParticipantsRequest(room=room))
                    if any(p.identity == "voice-worker-" + session_id for p in participants.participants):
                        break
                except Exception:
                    pass
                await asyncio.sleep(.15)
            else:
                worker.terminate()
                raise VoiceUnavailable("The local voice worker did not join in time")
    return {"url": os.getenv("LIVEKIT_PUBLIC_URL") or os.environ["LIVEKIT_URL"],
            "token": token, "room": room, "identity": identity}


def close_session_voice_worker(session_id: str) -> None:
    worker = _workers.pop(session_id, None)
    if worker is not None and worker.poll() is None:
        try:
            worker.terminate()
        except Exception:
            pass


def close_local_voice_workers() -> None:
    for worker in _workers.values():
        if worker.poll() is None:
            worker.terminate()
    _workers.clear()
