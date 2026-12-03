"""Amazon Transcribe feasibility tool - web server.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8000
"""
import json
import os
import pathlib
import shutil
import uuid

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import auth, batch, config, langcheck, languages, streaming

app = FastAPI(title="Amazon Transcribe POC")
STATIC = pathlib.Path(__file__).resolve().parent / "static"
UPLOADS = config.DATA_DIR / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)
app.middleware("http")(auth.middleware)
app.get("/login")(lambda: auth.login_page())
app.post("/login")(auth.login)


def _save_upload(file: UploadFile) -> tuple[str, int]:
    ext = pathlib.Path(file.filename or "audio").suffix[:10]
    path = UPLOADS / f"{uuid.uuid4().hex}{ext}"
    with open(path, "wb") as out:
        shutil.copyfileobj(file.file, out, length=1024 * 1024)
    size = path.stat().st_size
    if size > config.MAX_UPLOAD_MB * 1024 * 1024:
        path.unlink(missing_ok=True)
        raise HTTPException(413, f"File larger than {config.MAX_UPLOAD_MB} MB")
    return str(path), size


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/config")
def get_config():
    return {
        "mock": config.MOCK,
        "region": config.REGION,
        "bucket_configured": bool(config.S3_BUCKET),
        "languages": languages.as_json(),
        "pii_types": languages.PII_TYPES,
        "product_languages": languages.PRODUCT_LANGUAGES,
    }


@app.post("/api/check-languages")
async def check_languages():
    """Ask AWS which product languages work in batch and streaming (costs ~$0.10)."""
    return await langcheck.check(languages.PRODUCT_LANGUAGES)


@app.post("/api/batch")
def start_batch(file: UploadFile = File(...), options: str = Form("{}")):
    try:
        opts = json.loads(options)
    except json.JSONDecodeError:
        raise HTTPException(400, "options must be JSON")
    path, size = _save_upload(file)
    job_id = batch.start(path, file.filename or "audio", opts)
    return {"job_id": job_id, "size_bytes": size}


@app.get("/api/batch/{job_id}")
def get_batch(job_id: str):
    view = batch.public_view(job_id)
    if view is None:
        raise HTTPException(404, "Unknown job")
    return view


@app.post("/api/stream-upload")
def stream_upload(file: UploadFile = File(...)):
    """Upload a file to be streamed; the WebSocket then references it by id."""
    path, size = _save_upload(file)
    return {"file_id": pathlib.Path(path).name, "size_bytes": size}


@app.websocket("/ws/stream")
async def ws_stream(ws: WebSocket):
    if not auth.is_authed(ws.cookies):
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        start = await ws.receive_json()
        file_path = None
        if start.get("source") == "file":
            name = os.path.basename(start.get("file_id") or "")
            file_path = str(UPLOADS / name) if name else None
        await streaming.handle(ws, start, file_path)
    except WebSocketDisconnect:
        return
    except Exception as e:
        try:
            await ws.send_json({"type": "error", "error": f"{type(e).__name__}: {e}"})
        except Exception:
            pass
    try:
        await ws.close()
    except Exception:
        pass


app.mount("/static", StaticFiles(directory=STATIC), name="static")
