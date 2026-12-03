"""Ask AWS directly which languages work, in batch and in streaming.

Streaming: opens a short stream per language with half a second of silence.
Batch: starts a job per language on a 1 s silent file. AWS rejects unsupported
languages when the job is started; each accepted job is billed AWS's minimum
(15 s), so a full check of ~15 languages costs about $0.10.
"""
import asyncio
import io
import time
import uuid
import wave

from . import audio, config

SILENCE_PCM = b"\x00\x00" * (audio.SAMPLE_RATE // 2)  # 0.5 s


def _err(e: Exception) -> str:
    msg = str(e) or type(e).__name__
    return f"{type(e).__name__}: {msg}"[:300]


async def _stream_once(kwargs: dict) -> tuple[bool, str]:
    from amazon_transcribe.client import TranscribeStreamingClient

    async def run():
        client = TranscribeStreamingClient(region=config.REGION)
        stream = await client.start_stream_transcription(
            media_sample_rate_hz=audio.SAMPLE_RATE, media_encoding="pcm", **kwargs)
        await stream.input_stream.send_audio_event(audio_chunk=SILENCE_PCM)
        await stream.input_stream.end_stream()
        async for _ in stream.output_stream:
            pass

    try:
        await asyncio.wait_for(run(), timeout=25)
        return True, ""
    except Exception as e:
        return False, _err(e)


def _silent_wav() -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(audio.SAMPLE_RATE)
        w.writeframes(b"\x00\x00" * audio.SAMPLE_RATE)
    return buf.getvalue()


def _batch_checks(languages: list[str], options: list[str]) -> dict:
    import boto3

    s3 = boto3.client("s3", region_name=config.REGION)
    tx = boto3.client("transcribe", region_name=config.REGION)
    key = f"{config.S3_PREFIX}langcheck/silence.wav"
    s3.put_object(Bucket=config.S3_BUCKET, Key=key, Body=_silent_wav())
    media = {"MediaFileUri": f"s3://{config.S3_BUCKET}/{key}"}
    tag = uuid.uuid4().hex[:6]

    def start(name: str, **kw) -> tuple[bool, str]:
        try:
            tx.start_transcription_job(TranscriptionJobName=f"langcheck-{tag}-{name}", Media=media, MediaFormat="wav", **kw)
            return True, ""
        except Exception as e:
            return False, _err(e)

    out = {"per_language": {}}
    for lang in languages:
        out["per_language"][lang] = start(lang, LanguageCode=lang)
        time.sleep(0.25)  # stay well under the API rate limit
    out["auto_detect"] = start("auto", IdentifyLanguage=True, LanguageOptions=options) if len(options) >= 2 else (False, "Need 2+ languages")
    return out


async def check(languages: list[str]) -> dict:
    # one dialect per language is allowed in a single auto-detect request
    seen, options = set(), []
    for l in languages:
        if l.split("-")[0] not in seen:
            seen.add(l.split("-")[0])
            options.append(l)

    if config.MOCK:
        await asyncio.sleep(1)
        ok = (True, "demo mode - AWS not called")
        return {"mock": True, "options_used_for_auto_detect": options,
                "languages": {l: {"batch": ok, "streaming": ok} for l in languages},
                "batch_auto_detect": ok, "streaming_auto_detect": ok}

    sem = asyncio.Semaphore(5)

    async def one(kwargs):
        async with sem:
            return await _stream_once(kwargs)

    stream_tasks = [one({"language_code": l}) for l in languages]
    stream_auto = one({"language_code": None, "identify_language": True, "language_options": options})
    batch_task = asyncio.to_thread(_batch_checks, languages, options) if config.S3_BUCKET else None

    results = await asyncio.gather(*stream_tasks, stream_auto, *( [batch_task] if batch_task else []))
    stream_res = results[:len(languages)]
    stream_auto_res = results[len(languages)]
    batch = results[-1] if batch_task else {"per_language": {}, "auto_detect": (False, "TRANSCRIBE_S3_BUCKET not set")}
    return {
        "mock": False,
        "options_used_for_auto_detect": options,
        "languages": {l: {"batch": batch["per_language"].get(l, (False, "not checked")), "streaming": stream_res[i]}
                      for i, l in enumerate(languages)},
        "batch_auto_detect": batch["auto_detect"],
        "streaming_auto_detect": stream_auto_res,
    }
