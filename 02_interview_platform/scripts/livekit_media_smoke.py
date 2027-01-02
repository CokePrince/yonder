"""Real local LiveKit two-participant PCM transport; no external providers.

Start scripts/start-livekit.ps1 first. Synthetic sine waves are generated only
in memory. Tokens, audio and participant content are never written to disk.
"""
import asyncio
from array import array
from datetime import timedelta
import json
import math
import os
from pathlib import Path
import sys
from uuid import uuid4

from dotenv import load_dotenv
from livekit import api, rtc


async def run():
    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
    url = os.getenv("LIVEKIT_URL", "ws://127.0.0.1:7880")
    from urllib.parse import urlsplit
    if urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("This smoke test requires a local LiveKit server")
    room_name = "synthetic-media-" + str(uuid4())
    rooms = [rtc.Room(), rtc.Room()]
    received = [asyncio.Event(), asyncio.Event()]
    counts = [0, 0]
    energy = [0, 0]
    consumers = []

    def install(index):
        @rooms[index].on("track_subscribed")
        def subscribed(track, _publication, _participant):
            if track.kind != rtc.TrackKind.KIND_AUDIO:
                return
            async def consume():
                stream = rtc.AudioStream(track, sample_rate=16000, num_channels=1)
                try:
                    async for packet in stream:
                        values = array("h", packet.frame.data.tobytes())
                        counts[index] += len(values)
                        energy[index] += sum(abs(x) for x in values)
                        if counts[index] >= 8000 and energy[index] > 1000:
                            received[index].set()
                            break
                finally:
                    await stream.aclose()
            consumers.append(asyncio.create_task(consume()))

    try:
        for index in range(2):
            install(index)
            token = (api.AccessToken(os.environ["LIVEKIT_API_KEY"], os.environ["LIVEKIT_API_SECRET"])
                     .with_identity("synthetic-" + str(index))
                     .with_grants(api.VideoGrants(room_join=True, room=room_name,
                         can_publish=True, can_subscribe=True, can_publish_sources=["microphone"]))
                     .with_ttl(timedelta(minutes=2)).to_jwt())
            await rooms[index].connect(url, token)
        sources = [rtc.AudioSource(16000, 1) for _ in rooms]
        for index, source in enumerate(sources):
            track = rtc.LocalAudioTrack.create_audio_track("synthetic-tone", source)
            await rooms[index].local_participant.publish_track(track,
                rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE))
        async def publish(index):
            for frame_no in range(120):
                pcm = array("h", (int(8000 * math.sin(2 * math.pi * (440 + index * 110)
                      * (frame_no * 320 + n) / 16000)) for n in range(320)))
                await sources[index].capture_frame(rtc.AudioFrame(pcm.tobytes(), 16000, 1, 320))
        await asyncio.wait_for(asyncio.gather(*(publish(i) for i in range(2)),
            *(event.wait() for event in received)), timeout=25)
        return {"result": "pass", "transport": "real_local_livekit", "participants": 2,
                "bidirectional_audio": True, "received_samples": counts,
                "non_silent_pcm": [x > 1000 for x in energy], "external_asr_tts": "not_tested"}
    finally:
        for consumer in consumers:
            if not consumer.done(): consumer.cancel()
        await asyncio.gather(*consumers, return_exceptions=True)
        for room in rooms:
            await room.disconnect()


if __name__ == "__main__":
    try:
        print(json.dumps(asyncio.run(run())))
    except Exception as exc:
        print(json.dumps({"result": "failed", "error_type": type(exc).__name__}))
        sys.exit(1)
