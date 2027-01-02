"""Optional LiveKit Agents integration, not a stand-alone worker service.

A trusted host must bind one authenticated participant and session, supply the
adapter below, and close this session on consent withdrawal or disconnect.
This module does not start a worker, connect a room, record, or load VAD models.
"""
from __future__ import annotations

import asyncio
import uuid
import weakref
from dataclasses import dataclass, replace
from typing import Protocol


@dataclass(frozen=True)
class ApprovedSpeech:
    action_id: str
    text: str


class BackendAdapter(Protocol):
    async def audio_allowed(self) -> bool: ...
    async def approved_current(self, action_id: str) -> bool: ...
    async def caption(self, text: str) -> None: ...  # ephemeral; never log/store
    async def submit_final(self, text: str, key: str) -> ApprovedSpeech | None:
        """Use the text message state machine and return a server-approved question."""
        ...
    async def interruption_unknown(self, action_id: str, key: str) -> None:
        """Persist interruption with unknown playback boundary; never invent text."""
        ...
    async def fallback(self, reason: str) -> None: ...


async def start_session(room, adapter: BackendAdapter, participant_identity: str, *,
                        stt_provider=None, tts_provider=None):
    """Attach Bailian STT/TTS to an already authorized room; no agent LLM.

    This is integration code, not yet wired to a job dispatcher or backend
    adapter. The event key survives retries inside submit_final only; recovery
    across worker crashes requires a durable turn/outbox identifier upstream.
    """
    if not await adapter.audio_allowed():
        raise PermissionError("temporary audio processing not consented")
    from livekit.agents import Agent, AgentSession, room_io
    from voice.bailian import BailianConfig, CosyVoice, FunASR

    if (stt_provider is None) != (tts_provider is None):
        raise ValueError("STT and TTS providers must be supplied together")
    if stt_provider is None:
        config = BailianConfig.from_env()
        # A global vocabulary may belong to another interview topic.
        config = replace(config, vocabulary_id="")
        if hasattr(adapter, "asr_hotwords"):
            from voice.hotwords import resolve_vocabulary
            vocabulary_id = await resolve_vocabulary(adapter, config)
            config = replace(config, vocabulary_id=vocabulary_id or "")
        stt_provider, tts_provider = FunASR(config), CosyVoice(config)

    # Manual turn mode prevents autonomous LLM responses and local model loads.
    # It requires real-provider validation of final segmentation and interruption.
    session = AgentSession(stt=stt_provider,
                           tts=tts_provider,
                           turn_handling={"turn_detection": "manual"})
    tasks: set[asyncio.Task] = set()
    lock = asyncio.Lock()
    current = {"handle": None, "action": None}
    # Scoped to this connection; SDK STT finals may not carry a provider ID.
    seen_item_ids: set[str] = set()
    seen_events: dict[int, weakref.ReferenceType] = {}
    current_turn_key: str | None = None
    spoken: set[str] = set()

    async def speak(approved):
        if approved.action_id in spoken or not await adapter.audio_allowed() or not await adapter.approved_current(approved.action_id):
            return
        spoken.add(approved.action_id)
        current["action"] = approved.action_id
        if hasattr(adapter, 'speech_starting'):
            await adapter.speech_starting(approved.action_id)
        handle = session.say(approved.text, allow_interruptions=True, add_to_chat_ctx=False)
        current["handle"] = handle
        try:
            await handle.wait_for_playout()
            if handle.interrupted:
                await adapter.interruption_unknown(approved.action_id, str(uuid.uuid4()))
            if handle.exception() is not None:
                await adapter.fallback("tts")
            elif not handle.interrupted and hasattr(adapter, 'playback_completed'):
                try:
                    await adapter.playback_completed(approved.action_id, str(uuid.uuid4()))
                except Exception:
                    # Stale receipt or reporting failure must never terminate the voice session.
                    pass
        finally:
            current["handle"] = None
            current["action"] = None

    async def on_transcript(event, key):
        if not await adapter.audio_allowed():
            await session.aclose()
            return
        if not event.transcript or not event.transcript.strip():
            return
        if not event.is_final:
            await adapter.caption(event.transcript)
            return
        async with lock:
            if not await adapter.audio_allowed():
                return
            try:
                if hasattr(adapter, 'generating'):
                    await adapter.generating(True, event.transcript)
                try:
                    approved = await adapter.submit_final(event.transcript, key)
                finally:
                    if hasattr(adapter, 'generating'):
                        await adapter.generating(False)
                if approved is not None:
                    await speak(approved)
            except Exception:
                # Never log participant text, provider exceptions or secrets.
                await adapter.fallback("voice")
            finally:
                current["handle"] = None
                current["action"] = None

    @session.on("user_input_transcribed")
    def transcription(event):
        nonlocal current_turn_key
        if not event.transcript or not event.transcript.strip():
            return
        key = None
        if event.is_final:
            # item_id is provider-specific and may be absent from the STT path in
            # SDK 1.8.10. Never infer identity from transcript text.
            item_id = getattr(event, "item_id", None)
            if item_id:
                if item_id in seen_item_ids:
                    return
                seen_item_ids.add(item_id)
            else:
                event_id = id(event)
                old = seen_events.get(event_id)
                if old is not None and old() is event:
                    return
                def forget(ref, event_id=event_id):
                    if seen_events.get(event_id) is ref:
                        seen_events.pop(event_id, None)
                seen_events[event_id] = weakref.ref(event, forget)
            key = current_turn_key or str(uuid.uuid4())
            current_turn_key = None
        elif current_turn_key is None:
            current_turn_key = str(uuid.uuid4())

        # Interrupt in the synchronous SDK callback, before authorization or
        # the playback lock can wait on network I/O. Includes final-only STT.
        handle = current["handle"]
        if handle is not None and not handle.done():
            try:
                session.interrupt()
            except RuntimeError:
                # The handle may finish concurrently with the callback.
                pass
        task = asyncio.create_task(on_transcript(event, key))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    @session.on("error")
    def provider_error(_event):
        task = asyncio.create_task(adapter.fallback("voice"))
        tasks.add(task)
        task.add_done_callback(tasks.discard)

    await session.start(agent=Agent(instructions=""), room=room, record=False,
                        session_host=False, room_options=room_io.RoomOptions(
                            participant_identity=participant_identity,
                            audio_input=room_io.AudioInputOptions(num_channels=1),
                            text_input=False, video_input=False))
    if hasattr(adapter, 'pending_speech'):
        async def pending_speech():
            try:
                while True:
                    # Also play the opening and questions generated by keyboard input.
                    async with lock:
                        approved = await adapter.pending_speech()
                        if approved is not None:
                            await speak(approved)
                    await asyncio.sleep(.4)
            except asyncio.CancelledError:
                raise
            except Exception:
                await adapter.fallback('voice')
        pending = asyncio.create_task(pending_speech())
        tasks.add(pending)
        pending.add_done_callback(tasks.discard)

        @session.on('close')
        def closed(_event):
            for task in list(tasks):
                task.cancel()
    return session
