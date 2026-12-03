"""Audio helpers built on ffmpeg/ffprobe."""
import json
import subprocess

SAMPLE_RATE = 16000


def duration_seconds(path: str) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
            capture_output=True, text=True, timeout=60, check=True,
        )
        return float(json.loads(out.stdout)["format"]["duration"])
    except Exception:
        return None


def to_pcm16_mono(path: str, sample_rate: int = SAMPLE_RATE) -> bytes:
    """Decode any audio/video file to raw signed 16-bit little-endian mono PCM."""
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sample_rate),
         "-f", "s16le", "-acodec", "pcm_s16le", "-"],
        capture_output=True, timeout=600,
    )
    if out.returncode != 0:
        raise ValueError("Could not decode audio: " + out.stderr.decode(errors="replace")[-400:])
    return out.stdout
