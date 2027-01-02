"""Opt-in real TTS -> ASR smoke using one synthetic sentence, memory only."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from livekit import rtc
from livekit.agents import stt
from voice.bailian import BailianConfig, CosyVoice, FunASR
from voice.local_worker import load_worker_env


async def run():
    load_worker_env()
    config = BailianConfig.from_env()
    started = time.monotonic()
    synthesis = CosyVoice(config).synthesize("这是语音连接测试。")
    frames = []
    try:
        async for event in synthesis:
            frames.append(event.frame)
    finally:
        await synthesis.aclose()
    if not frames:
        raise RuntimeError("No synthetic audio returned")
    tts_ms = round((time.monotonic() - started) * 1000)
    recognition = FunASR(config).stream()
    resampler = rtc.AudioResampler(24000, 16000, num_channels=1)
    for frame in frames:
        for converted in resampler.push(frame):
            recognition.push_frame(converted)
    for converted in resampler.flush():
        recognition.push_frame(converted)
    # A short silence gives the real sentence-end detector a natural boundary.
    recognition.push_frame(rtc.AudioFrame(bytes(32000), 16000, 1, 16000))
    recognition.end_input()
    finals = []
    try:
        async for event in recognition:
            if event.type == stt.SpeechEventType.FINAL_TRANSCRIPT:
                finals.extend(item.text for item in event.alternatives)
    finally:
        await recognition.aclose()
    text = "".join(finals)
    return {"result": "pass" if text else "failed", "providers": "real_bailian_websocket",
            "tts_model": config.tts_model, "asr_model": config.asr_model,
            "tts_ms": tts_ms, "total_ms": round((time.monotonic() - started) * 1000),
            "audio_samples": sum(frame.samples_per_channel for frame in frames),
            "asr_final_count": len(finals), "synthetic_phrase_recognized": "语音连接测试" in text,
            "real_participant": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true", required=True)
    parser.parse_args()
    try:
        result = asyncio.run(asyncio.wait_for(run(), timeout=35))
        print(json.dumps(result))
        sys.exit(0 if result["result"] == "pass" else 1)
    except Exception as exc:
        print(json.dumps({"result": "failed", "error_type": type(exc).__name__,
                          "providers": "real_bailian_websocket", "real_participant": False}))
        sys.exit(1)
