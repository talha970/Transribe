"""Optional shared-password gate (APP_PASSWORD) for when the app is hosted."""
import hashlib
import hmac
import html

from fastapi import Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import config

COOKIE = "poc_auth"


def _token() -> str:
    return hashlib.sha256(("transcribe-poc:" + config.APP_PASSWORD).encode()).hexdigest()


def is_authed(cookies) -> bool:
    if not config.APP_PASSWORD:
        return True
    return hmac.compare_digest(cookies.get(COOKIE, ""), _token())


def login_page(error: str = "") -> HTMLResponse:
    err = f'<p style="color:#b91c1c">{html.escape(error)}</p>' if error else ""
    return HTMLResponse(f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Sign in</title>
<style>body{{font:15px system-ui,sans-serif;background:#f6f7f9;display:grid;place-items:center;height:100vh;margin:0}}
form{{background:#fff;border:1px solid #e3e6eb;border-radius:10px;padding:28px;width:300px}}
input,button{{font:inherit;width:100%;padding:9px;margin-top:10px;border-radius:6px;border:1px solid #d0d4db;box-sizing:border-box}}
button{{background:#2563eb;color:#fff;border-color:#2563eb;font-weight:600;cursor:pointer}}</style></head>
<body><form method="post" action="/login"><b>Amazon Transcribe POC</b>{err}
<input type="password" name="password" placeholder="Password" autofocus required>
<button>Sign in</button></form></body></html>""", status_code=401 if error else 200)


async def middleware(request: Request, call_next):
    path = request.url.path
    if path == "/login" or is_authed(request.cookies):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"detail": "Not signed in"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


async def login(request: Request):
    form = await request.form()
    if not hmac.compare_digest(str(form.get("password", "")), config.APP_PASSWORD):
        return login_page("Wrong password")
    resp = RedirectResponse("/", status_code=303)
    secure = request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
    resp.set_cookie(COOKIE, _token(), httponly=True, samesite="lax", secure=secure, max_age=30 * 24 * 3600)
    return resp
