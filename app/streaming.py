"""Streaming transcription over a browser WebSocket.

Browser -> server: first a JSON "start" message with options, then (mic mode)
binary 16 kHz mono PCM16 chunks and a JSON {"type": "stop"}. In file mode the
server decodes the uploaded file and streams it to AWS at the chosen pace.

Server -> browser: {"type": "ready"|"result"|"metrics"|"done"|"error", ...}
"""
import asyncio
import os
import statistics
import time

from fastapi import WebSocket

from . import audio, config, mock, transcript

CHUNK_SECONDS = 0.1
BYTES_PER_SECOND = audio.SAMPLE_RATE * 2


def build_kwargs(opts: dict) -> dict:
    kw: dict = {"media_sample_rate_hz": audio.SAMPLE_RATE, "media_encoding": "pcm", "language_code": None}
    mode = opts.get("language_mode", "auto")
    lang_options = [l for l in opts.get("language_options") or [] if l]
    if mode == "manual":
        kw["language_code"] = opts.get("language") or "en-US"
    else:
        if len(lang_options) < 2:
            raise ValueError("Streaming auto-detect needs at least 2 candidate languages "
                             "(AWS requirement). Pick them under 'Candidate languages'.")
        kw["language_options"] = lang_options
        if mode == "auto_multi":
            kw["identify_multiple_languages"] = True
        else:
            kw["identify_language"] = True
            if opts.get("preferred_language") in lang_options:
                kw["preferred_language"] = opts["preferred_language"]
    if opts.get("speaker_labels"):
        kw["show_speaker_label"] = True
    pii = opts.get("pii", "off")
    if pii in ("identify", "redact"):
        kw["content_identification_type" if pii == "identify" else "content_redaction_type"] = "PII"
        if opts.get("pii_types"):
            kw["pii_entity_types"] = opts["pii_types"]
    return kw


class Metrics:
    def __init__(self, speed: float):
        self.speed = speed
        self.t_open = time.time()
        self.connect_s = None
        self.audio_start = None   # wall time first audio chunk was sent
        self.audio_end = None     # wall time last audio chunk was sent
        self.audio_sent_s = 0.0
        self.first_partial = None
        self.first_final = None
        self.last_final = None
        self.partials = 0
        self.finals = 0
        self.latencies = []

    def on_result(self, seg: dict) -> float | None:
        now = time.time()
        if self.audio_start is None:
            return None
        rel = now - self.audio_start
        latency = None
        if seg.get("end") is not None:
            latency = max(0.0, now - (self.audio_start + seg["end"] / self.speed))
        if seg["partial"]:
            self.partials += 1
            if self.first_partial is None:
                self.first_partial = rel
        else:
            self.finals += 1
            self.last_final = now
            if self.first_final is None:
                self.first_final = rel
            if latency is not None:
                self.latencies.append(latency)
        return latency

    def summary(self) -> dict:
        lat = sorted(self.latencies)
        def pct(p):
            return round(lat[min(len(lat) - 1, int(round(p * (len(lat) - 1))))], 2) if lat else None
        end = time.time()
        return {
            "connect_s": _r(self.connect_s),
            "time_to_first_partial_s": _r(self.first_partial),
            "time_to_first_final_s": _r(self.first_final),
            "final_latency_avg_s": _r(statistics.mean(lat)) if lat else None,
            "final_latency_p50_s": pct(0.5),
            "final_latency_p90_s": pct(0.9),
            "final_latency_max_s": _r(lat[-1]) if lat else None,
            "finalize_after_audio_end_s": _r(self.last_final - self.audio_end) if (self.last_final and self.audio_end) else None,
            "audio_s": _r(self.audio_sent_s),
            "end_to_end_s": _r(end - self.t_open),
            "partial_results": self.partials,
            "final_results": self.finals,
            "speed": self.speed,
        }


def _r(v):
    return None if v is None else round(v, 2)


async def handle(ws: WebSocket, start_msg: dict, file_path: str | None):
    opts = start_msg.get("options") or {}
    source = start_msg.get("source", "mic")
    speed = float(start_msg.get("speed") or 1.0) if source == "file" else 1.0
    speed = max(0.5, min(speed, 8.0))
    metrics = Metrics(speed)
    queue: asyncio.Queue = asyncio.Queue()
    stop = asyncio.Event()

    async def send(msg):
        try:
            await ws.send_json(msg)
        except Exception:
            stop.set()

    # --- audio source --------------------------------------------------------
    pcm = None
    if source == "file":
        if not file_path or not os.path.exists(file_path):
            raise ValueError("Uploaded file not found; upload it again.")
        pcm = await asyncio.to_thread(audio.to_pcm16_mono, file_path)
        try:
            os.remove(file_path)
        except OSError:
            pass

    async def ws_reader():
        """Read browser messages: PCM chunks (mic) and stop requests."""
        try:
            while True:
                msg = await ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None and source == "mic":
                    await queue.put(msg["bytes"])
                elif msg.get("text") and '"stop"' in msg["text"]:
                    break
        finally:
            stop.set()
            await queue.put(None)

    async def chunks():
        """Yield PCM chunks, paced to `speed`x real time for files."""
        if pcm is not None:
            size = int(BYTES_PER_SECOND * CHUNK_SECONDS)
            t0 = time.time()
            for i in range(0, len(pcm), size):
                if stop.is_set():
                    break
                target = t0 + (i / BYTES_PER_SECOND) / speed
                delay = target - time.time()
                if delay > 0:
                    await asyncio.sleep(delay)
                yield pcm[i:i + size]
        else:
            while True:
                c = await queue.get()
                if c is None:
                    break
                yield c

    def mark_sent(chunk: bytes):
        now = time.time()
        if metrics.audio_start is None:
            metrics.audio_start = now
        metrics.audio_sent_s += len(chunk) / BYTES_PER_SECOND
        metrics.audio_end = now

    reader = asyncio.create_task(ws_reader())
    try:
        if config.MOCK:
            await _mock_session(send, chunks, mark_sent, metrics, opts)
        else:
            await _aws_session(send, chunks, mark_sent, metrics, opts)
        await send({"type": "done", "metrics": metrics.summary()})
    finally:
        reader.cancel()


async def _aws_session(send, chunks, mark_sent, metrics: Metrics, opts: dict):
    from amazon_transcribe.client import TranscribeStreamingClient

    kwargs = build_kwargs(opts)
    client = TranscribeStreamingClient(region=config.REGION)
    t = time.time()
    stream = await client.start_stream_transcription(**kwargs)
    metrics.connect_s = time.time() - t
    await send({"type": "ready", "connect_s": _r(metrics.connect_s), "request": {k: v for k, v in kwargs.items() if v is not None}})

    async def writer():
        async for c in chunks():
            mark_sent(c)
            await stream.input_stream.send_audio_event(audio_chunk=c)
        await stream.input_stream.end_stream()
        await send({"type": "audio_end", "audio_s": _r(metrics.audio_sent_s)})

    async def reader():
        last_metrics = 0.0
        async for event in stream.output_stream:
            for result in event.transcript.results:
                seg = transcript.from_stream_result(result)
                seg["latency_s"] = _r(metrics.on_result(seg))
                await send({"type": "result", "segment": seg})
            if time.time() - last_metrics > 1:
                last_metrics = time.time()
                await send({"type": "metrics", "metrics": metrics.summary()})

    await asyncio.gather(writer(), reader())


async def _mock_session(send, chunks, mark_sent, metrics: Metrics, opts: dict):
    if opts.get("language_mode", "auto") != "manual":
        build_kwargs(opts)  # same validation as the real thing
    await asyncio.sleep(0.3)
    metrics.connect_s = 0.3
    await send({"type": "ready", "connect_s": 0.3, "request": {"mock": True}})
    words = [w for s in mock.segments(600, redact=opts.get("pii") == "redact",
                                      speakers=bool(opts.get("speaker_labels"))) for w in s["words"]]
    # re-time words at ~2.5 words/sec of audio
    t = 0.0
    for w in words:
        if not w["punct"]:
            w["start"], w["end"] = round(t, 2), round(t + 0.35, 2)
            t += 0.4
    seg_words, seg_id, wi = [], 0, 0
    async for c in chunks():
        mark_sent(c)
        audio_t = metrics.audio_sent_s
        while wi < len(words) and (words[wi]["end"] or 0) <= audio_t - 0.3:
            seg_words.append(words[wi]); wi += 1
            final = seg_words[-1]["content"] in (".", "?")
            if seg_words and (final or len(seg_words) % 3 == 0):
                seg = {"id": f"m{seg_id}", "start": seg_words[0]["start"], "end": max(w["end"] or 0 for w in seg_words),
                       "speaker": "spk_%d" % (seg_id % 2) if opts.get("speaker_labels") else None,
                       "language": opts.get("language") or "en-US", "partial": not final,
                       "text": " ".join(w["content"] for w in seg_words), "words": list(seg_words)}
                seg["latency_s"] = _r(metrics.on_result(seg))
                await send({"type": "result", "segment": seg})
                if final:
                    seg_words, seg_id = [], seg_id + 1
        if wi >= len(words):
            wi = 0; t = audio_t
            for w in words:
                if not w["punct"]:
                    w["start"], w["end"] = round(t, 2), round(t + 0.35, 2); t += 0.4
    await send({"type": "audio_end", "audio_s": _r(metrics.audio_sent_s)})
    if seg_words:
        await asyncio.sleep(0.4)
        seg = {"id": f"m{seg_id}", "start": seg_words[0]["start"], "end": seg_words[-1]["end"], "speaker": None,
               "language": "en-US", "partial": False, "text": "", "words": seg_words}
        seg["latency_s"] = _r(metrics.on_result(seg))
        await send({"type": "result", "segment": seg})
