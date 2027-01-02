"""Server-side media inspection for uploads and legacy C11 assets."""
import json
import math
import os
import subprocess
from functools import lru_cache
from pathlib import Path


class MediaProbeError(ValueError):
    pass


class MediaProbeUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=256)
def _probe(path, size, mtime_ns):
    try:
        result = subprocess.run(
            [os.environ.get("FFPROBE_PATH", "ffprobe"), "-v", "error", "-show_entries",
             "format=format_name,duration:stream=codec_type,codec_name,pix_fmt", "-of", "json", path],
            capture_output=True, text=True, timeout=20, check=False,
        )
    except (FileNotFoundError, OSError) as exc:
        raise MediaProbeUnavailable("ffprobe is required for media uploads") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaProbeError("Media inspection timed out") from exc
    try:
        if result.returncode:
            raise ValueError()
        info = json.loads(result.stdout)
        fmt = info["format"]
        duration = float(fmt["duration"])
        streams = [{"type": s["codec_type"], "codec": s["codec_name"],
                    **({"pixel_format": s.get("pix_fmt")} if s["codec_type"] == "video" else {})}
                   for s in info["streams"] if s.get("codec_type") in ("audio", "video") and s.get("codec_name")]
        if not math.isfinite(duration) or duration <= 0 or not streams:
            raise ValueError()
        return {"duration_seconds": duration, "container": fmt["format_name"], "streams": streams}
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise MediaProbeError("Unable to parse media duration or streams") from exc


def probe_media(path, content_type):
    path = Path(path)
    try:
        stat = path.stat()
    except OSError as exc:
        raise MediaProbeError("Media file unavailable") from exc
    metadata = _probe(str(path), stat.st_size, stat.st_mtime_ns)
    formats = set(metadata["container"].split(","))
    expected = {"audio/mpeg": "mp3", "audio/wav": "wav", "audio/webm": "webm",
                "video/webm": "webm", "audio/ogg": "ogg", "video/ogg": "ogg",
                "audio/mp4": "mp4", "video/mp4": "mp4"}
    kind = content_type.split("/", 1)[0]
    if expected.get(content_type) not in formats or not any(s["type"] == kind for s in metadata["streams"]):
        raise MediaProbeError("Media content does not match its declared type")
    if content_type == "video/ogg":
        raise MediaProbeError("Ogg video is unsupported; use MP4 or WebM")
    codecs = {
        "audio/mpeg": {"audio": {"mp3"}},
        "audio/wav": {"audio": {"pcm_u8", "pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le"}},
        "audio/mp4": {"audio": {"aac"}},
        "audio/webm": {"audio": {"opus", "vorbis"}},
        "audio/ogg": {"audio": {"opus", "vorbis"}},
        "video/mp4": {"video": {"h264"}, "audio": {"aac"}},
        "video/webm": {"video": {"vp8", "vp9"}, "audio": {"opus", "vorbis"}},
    }
    if any(stream["codec"] not in codecs[content_type].get(stream["type"], set()) for stream in metadata["streams"]):
        raise MediaProbeError("Unsupported media codec; use a browser-compatible MP4 or WebM")
    if any(stream["type"] == "video" and stream.get("pixel_format") != "yuv420p" for stream in metadata["streams"]):
        raise MediaProbeError("Unsupported video pixel format; use 8-bit yuv420p")
    return metadata


def asset_duration(asset, directory):
    duration = asset.get("duration_seconds")
    if duration is None:
        duration = probe_media(Path(directory) / asset["asset_id"], asset["content_type"])["duration_seconds"]
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise MediaProbeError("Invalid media duration")
    return duration
