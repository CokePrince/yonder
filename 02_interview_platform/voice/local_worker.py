"""Controlled, single-session local LiveKit proof of concept.

Requires a separately installed voice environment and a trusted participant
session. No data is sent until the operator explicitly enables this entrypoint.
The backend must support voice message and interruption routes before use.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from urllib.parse import urlsplit
from uuid import UUID
from pathlib import Path

import aiohttp
from livekit import api
from voice.worker import ApprovedSpeech, start_session


def loopback_url(value: str, schemes: tuple[str, ...]) -> str:
    u = urlsplit(value)
    if u.scheme not in schemes or u.hostname not in ("localhost", "127.0.0.1", "::1") or u.username or u.password or u.query or u.fragment:
        raise ValueError("only explicit local endpoints are permitted")
    return value.rstrip("/")


class LocalBackend:
    def __init__(self, client: aiohttp.ClientSession, url: str, sid: str, token: str, worker_token: str):
        self.client, self.url, self.sid = client, url, sid
        self.headers = {"Authorization": f"Bearer {token}", "X-Voice-Worker-Token": worker_token}
        self.failed = asyncio.Event()

    async def asr_hotwords(self):
        async with self.client.get(f"{self.url}/api/sessions/{self.sid}/knowledge/resources/asr_hotwords", headers=self.headers) as response:
            if response.status == 404:
                return None
            response.raise_for_status()
            return await response.json()

    async def snapshot(self):
        async with self.client.get(f"{self.url}/api/sessions/{self.sid}", headers=self.headers) as response:
            response.raise_for_status()
            data = await response.json()
            if data.get("session_id") != self.sid:
                raise ValueError("session mismatch")
            return data

    async def audio_allowed(self):
        try:
            data = await self.snapshot()
            return bool(data.get("status") == "active" and not data.get("handoff")
                        and data.get("consent", {}).get("accepted")
                        and data.get("consent", {}).get("audio_processing"))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return False

    async def approved_current(self, action_id: str):
        try:
            data = await self.snapshot()
            latest = next((e for e in reversed(data.get("events", [])) if e.get("event_type") == "assistant.question.approved"), None)
            return bool(data.get("status") == "active" and not data.get("handoff")
                        and data.get("consent", {}).get("audio_processing") and latest
                        and latest.get("event_id") == action_id
                        and latest.get("payload", {}).get("action") == data.get("next_action"))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
            return False

    async def caption(self, text: str):
        # LiveKit publishes transcriptions; never persist partial captions here.
        pass

    async def generating(self, active, text=None):
        await self.room.local_participant.publish_data(
            json.dumps({'type': 'assistant.generating', 'active': active, 'text': text}).encode(),
            reliable=True, topic='interview-state')

    async def speech_starting(self, action_id):
        await self.room.local_participant.publish_data(
            json.dumps({'type': 'assistant.speech.starting', 'action_id': action_id}).encode(),
            reliable=True, topic='interview-state')

    async def pending_speech(self):
        data = await self.snapshot()
        if data.get('status') != 'active' or data.get('handoff'):
            return None
        events = data.get('events', [])
        latest = next((e for e in reversed(events) if e['event_type'] == 'assistant.question.approved'), None)
        if not latest or latest['payload'].get('action') != data.get('next_action'):
            return None
        if any(e['event_type'] in ('assistant.speech.completed', 'assistant.speech.interrupted')
               and e['payload'].get('action_id') == latest['event_id'] for e in events):
            return None
        if not any(p.identity == 'participant-' + self.sid for p in self.room.remote_participants.values()):
            return None
        return ApprovedSpeech(action_id=latest['event_id'], text=latest['payload']['action']['question'])

    async def submit_final(self, text: str, key: str):
        body = {"idempotency_key": key, "text": text, "modality": "voice"}
        # A retry uses the exact same key and body. No replay after process exit.
        for attempt in range(2):
            try:
                async with self.client.post(f"{self.url}/api/sessions/{self.sid}/messages", headers=self.headers, json=body) as response:
                    response.raise_for_status()
                    data = await response.json()
                break
            except (aiohttp.ClientConnectionError, asyncio.TimeoutError):
                if attempt: raise
        if data.get("session_id") != self.sid or data.get("status") != "active" or data.get("handoff") or not data.get("consent", {}).get("audio_processing"):
            return None
        action = data.get("next_action")
        if not action or action.get("action_type") != "ask" or not action.get("question"):
            return None
        latest = next((e for e in reversed(data.get("events", [])) if e.get("event_type") == "assistant.question.approved"), None)
        if not latest or latest.get("payload", {}).get("action") != action:
            return None
        return ApprovedSpeech(action_id=latest["event_id"], text=action["question"])

    async def interruption_unknown(self, action_id: str, key: str):
        # A backend route is required. Unknown playback is never asserted as heard.
        body = {"idempotency_key": key, "action_id": action_id, "playback_known": False}
        async with self.client.post(f"{self.url}/api/sessions/{self.sid}/voice/interruption", headers=self.headers, json=body) as response:
            response.raise_for_status()

    async def playback_completed(self, action_id: str, key: str):
        async with self.client.post(f"{self.url}/api/sessions/{self.sid}/voice/completion", headers=self.headers,
                                    json={'idempotency_key': key, 'action_id': action_id}) as response:
            if response.status in (404, 409):
                # Stale receipt: action was superseded or session moved on, expected race condition.
                return
            response.raise_for_status()

    async def fallback(self, reason: str):
        self.failed.set()


async def run():
    if os.getenv("VOICE_EXPERIMENTAL_LOCAL") != "true":
        raise ValueError("VOICE_EXPERIMENTAL_LOCAL=true required for synthetic local testing")
    sid = str(UUID(os.environ["VOICE_SESSION_ID"]))
    token = os.environ["VOICE_PARTICIPANT_TOKEN"]
    worker_token = os.environ["VOICE_WORKER_TOKEN"]
    if not token or not worker_token: raise ValueError("participant and worker tokens required")
    base = loopback_url(os.getenv("VOICE_API_URL", "http://127.0.0.1:8000"), ("http", "https"))
    lk_url = loopback_url(os.environ["LIVEKIT_URL"], ("ws", "wss"))
    key, secret = os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"]
    if not key or not secret: raise ValueError("LiveKit credentials required")
    from voice.bailian import BailianConfig
    BailianConfig.from_env()  # Fail before joining a room when configuration is incomplete.
    room_name = "interview-" + sid
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as client:
        backend = LocalBackend(client, base, sid, token, worker_token)
        if not await backend.audio_allowed(): raise PermissionError("active voice consent required")
        access = (api.AccessToken(key, secret).with_identity("voice-worker-" + sid)
                  .with_grants(api.VideoGrants(room_join=True, room=room_name,
                                              can_publish=True, can_subscribe=True,
                                              can_publish_data=True,
                                              can_publish_sources=["microphone"]))
                  .to_jwt())
        from livekit import rtc
        room = rtc.Room()
        backend.room = room
        @room.on("participant_disconnected")
        def participant_disconnected(participant):
            if participant.identity == "participant-" + sid:
                backend.failed.set()
        try:
            await room.connect(lk_url, access)
            voice = await start_session(room, backend, "participant-" + sid)
            try:
                while not backend.failed.is_set() and await backend.audio_allowed():
                    try:
                        await asyncio.wait_for(backend.failed.wait(), timeout=1.0)
                    except asyncio.TimeoutError:
                        pass
            finally:
                await voice.aclose()
        finally:
            await room.disconnect()


TTS_DOTENV_KEYS = ("DASHSCOPE_TTS_MODEL", "DASHSCOPE_TTS_VOICE")


def load_worker_env(env_path: Path | None = None) -> None:
    """Load .env at worker startup; TTS model/voice in .env always take precedence."""
    from dotenv import dotenv_values, load_dotenv

    path = env_path or (Path(__file__).resolve().parents[1] / ".env")
    load_dotenv(path, override=False)
    values = dotenv_values(path)
    for key in TTS_DOTENV_KEYS:
        if key in values and values[key] is not None:
            os.environ[key] = values[key].strip()


def main():
    try:
        load_worker_env()
        asyncio.run(run())
    except (Exception, KeyboardInterrupt):
        # Exception messages may include authorization headers or participant data.
        print("Voice unavailable; continue in text. Check local configuration.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
