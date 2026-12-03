"""Batch transcription: upload to S3, start a job, poll until done, time every stage."""
import json
import os
import threading
import time
import urllib.request
import uuid
from datetime import datetime

from . import audio, config, mock, transcript

JOBS: dict[str, dict] = {}
_lock = threading.Lock()


def _now() -> float:
    return time.time()


def _clients():
    import boto3
    return boto3.client("s3", region_name=config.REGION), boto3.client("transcribe", region_name=config.REGION)


def build_request(job_name: str, media_uri: str, opts: dict) -> dict:
    req: dict = {"TranscriptionJobName": job_name, "Media": {"MediaFileUri": media_uri}}
    mode = opts.get("language_mode", "auto")
    lang_options = [l for l in opts.get("language_options") or [] if l]
    if mode == "manual":
        req["LanguageCode"] = opts.get("language") or "en-US"
    elif mode == "auto_multi":
        req["IdentifyMultipleLanguages"] = True
        if lang_options:
            req["LanguageOptions"] = lang_options
    else:
        req["IdentifyLanguage"] = True
        if lang_options:
            req["LanguageOptions"] = lang_options

    settings: dict = {}
    if opts.get("speaker_labels"):
        settings["ShowSpeakerLabels"] = True
        # AWS needs an upper bound; it detects the actual count up to it. "auto" = AWS's maximum (30).
        requested = opts.get("max_speakers")
        limit = 30 if requested in (None, "", "auto") else int(requested)
        settings["MaxSpeakerLabels"] = max(2, min(30, limit))
    if settings:
        req["Settings"] = settings

    if opts.get("pii", "off") != "off":
        req["ContentRedaction"] = {
            "RedactionType": "PII",
            "RedactionOutput": "redacted_and_unredacted",
            "PiiEntityTypes": opts.get("pii_types") or ["ALL"],
        }
    return req


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.loads(r.read())


def _set(job_id: str, **kw):
    with _lock:
        JOBS[job_id].update(kw)


def _mark(job_id: str, stage: str):
    with _lock:
        JOBS[job_id]["stage"] = stage
        JOBS[job_id]["timeline"].append({"stage": stage, "at": _now()})


def start(path: str, filename: str, opts: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    JOBS[job_id] = {
        "id": job_id, "mode": "batch", "filename": filename, "options": opts,
        "status": "RUNNING", "stage": "received", "error": None,
        "received_at": _now(), "timeline": [], "timings": {}, "result": None,
        "audio_duration": audio.duration_seconds(path),
    }
    threading.Thread(target=_run_mock if config.MOCK else _run, args=(job_id, path, filename, opts), daemon=True).start()
    return job_id


def _finish_timings(job_id: str, t0: float, upload_s: float, aws_job: dict | None):
    job = JOBS[job_id]
    done = _now()
    t = {"upload_s": round(upload_s, 2), "end_to_end_s": round(done - t0, 2)}
    if aws_job:
        c, s, e = aws_job.get("CreationTime"), aws_job.get("StartTime"), aws_job.get("CompletionTime")
        if isinstance(c, datetime) and isinstance(s, datetime):
            t["queued_s"] = round((s - c).total_seconds(), 2)
        if isinstance(s, datetime) and isinstance(e, datetime):
            t["processing_s"] = round((e - s).total_seconds(), 2)
        if isinstance(c, datetime) and isinstance(e, datetime):
            t["service_total_s"] = round((e - c).total_seconds(), 2)
    dur = job.get("audio_duration")
    if dur and t.get("service_total_s") is not None:
        t["realtime_factor"] = round(t["service_total_s"] / dur, 3)
    _set(job_id, timings=t, finished_at=done)


def _run(job_id: str, path: str, filename: str, opts: dict):
    t0 = JOBS[job_id]["received_at"]
    s3_key = None
    s3 = None
    try:
        if not config.S3_BUCKET:
            raise RuntimeError("TRANSCRIBE_S3_BUCKET is not set on the server.")
        s3, tx = _clients()
        _mark(job_id, "uploading")
        ext = os.path.splitext(filename)[1] or ".audio"
        s3_key = f"{config.S3_PREFIX}{job_id}/{os.path.basename(filename) or 'audio' + ext}"
        u0 = _now()
        s3.upload_file(path, config.S3_BUCKET, s3_key)
        upload_s = _now() - u0

        job_name = f"poc-{job_id}"
        req = build_request(job_name, f"s3://{config.S3_BUCKET}/{s3_key}", opts)
        _set(job_id, aws_request=req, aws_job_name=job_name)
        _mark(job_id, "submitted")
        tx.start_transcription_job(**req)

        seen_progress = False
        while True:
            time.sleep(1.0)
            aws_job = tx.get_transcription_job(TranscriptionJobName=job_name)["TranscriptionJob"]
            status = aws_job["TranscriptionJobStatus"]
            if status == "IN_PROGRESS" and not seen_progress and aws_job.get("StartTime"):
                seen_progress = True
                _mark(job_id, "transcribing")
            if status in ("COMPLETED", "FAILED"):
                break

        if status == "FAILED":
            raise RuntimeError(aws_job.get("FailureReason", "Transcription job failed"))

        _mark(job_id, "fetching")
        tr = aws_job["Transcript"]
        result = {"original": transcript.from_batch_json(_fetch_json(tr["TranscriptFileUri"]))}
        if tr.get("RedactedTranscriptFileUri"):
            result["redacted"] = transcript.from_batch_json(_fetch_json(tr["RedactedTranscriptFileUri"]))
            transcript.mark_pii(result["original"], result["redacted"])
        result["language"] = aws_job.get("LanguageCode") or result["original"].get("language")
        if aws_job.get("IdentifiedLanguageScore") is not None:
            result["language_confidence"] = aws_job["IdentifiedLanguageScore"]
        if aws_job.get("LanguageCodes"):
            result["languages"] = [{"code": l.get("LanguageCode"), "seconds": l.get("DurationInSeconds")} for l in aws_job["LanguageCodes"]]
        _finish_timings(job_id, t0, upload_s, aws_job)
        _mark(job_id, "done")
        _set(job_id, status="COMPLETED", result=result)
    except Exception as e:  # surface any AWS/validation error to the UI
        _set(job_id, status="FAILED", error=f"{type(e).__name__}: {e}")
        _mark(job_id, "failed")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
        if s3 and s3_key and not config.KEEP_UPLOADS:
            try:
                s3.delete_object(Bucket=config.S3_BUCKET, Key=s3_key)
            except Exception:
                pass


def _run_mock(job_id: str, path: str, filename: str, opts: dict):
    t0 = JOBS[job_id]["received_at"]
    dur = JOBS[job_id]["audio_duration"] or 20
    _mark(job_id, "uploading"); time.sleep(0.5)
    _mark(job_id, "submitted"); time.sleep(1.0)
    _mark(job_id, "transcribing"); time.sleep(min(6, 1 + dur / 30))
    _mark(job_id, "fetching")
    lang = opts.get("language") if opts.get("language_mode") == "manual" else "en-US"
    spk = bool(opts.get("speaker_labels"))
    segs = mock.segments(dur, speakers=spk, language=lang)
    result = {"original": {"text": " ".join(w["content"] for s in segs for w in s["words"]), "language": lang,
                           "language_scores": [{"code": "en-US", "score": 0.97}, {"code": "es-US", "score": 0.02}],
                           "segments": segs},
              "language": lang, "language_confidence": 0.97}
    if opts.get("pii", "off") != "off":
        result["redacted"] = {**result["original"], "segments": mock.segments(dur, redact=True, speakers=spk, language=lang)}
    try:
        os.remove(path)
    except OSError:
        pass
    _finish_timings(job_id, t0, 0.5, None)
    proc = round(min(6, 1 + dur / 30), 2)
    JOBS[job_id]["timings"].update({"queued_s": 1.0, "processing_s": proc, "service_total_s": proc + 1.0,
                                    "realtime_factor": round((proc + 1.0) / dur, 3)})
    _mark(job_id, "done")
    _set(job_id, status="COMPLETED", result=result)


def public_view(job_id: str) -> dict | None:
    job = JOBS.get(job_id)
    if not job:
        return None
    with _lock:
        view = dict(job)
    t0 = view["received_at"]
    view["timeline"] = [{"stage": e["stage"], "t": round(e["at"] - t0, 2)} for e in view["timeline"]]
    view["elapsed_s"] = round((view.get("finished_at") or _now()) - t0, 2)
    return view
