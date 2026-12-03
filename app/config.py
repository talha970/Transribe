"""Settings read from the environment (see .env.example)."""
import os
import pathlib


def _load_dotenv() -> None:
    """Minimal .env loader so the app runs without extra packages."""
    path = pathlib.Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

REGION = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
S3_BUCKET = os.environ.get("TRANSCRIBE_S3_BUCKET", "")
S3_PREFIX = os.environ.get("TRANSCRIBE_S3_PREFIX", "transcribe-poc/")
KEEP_UPLOADS = os.environ.get("KEEP_UPLOADS", "0") == "1"
MOCK = os.environ.get("TRANSCRIBE_MOCK", "0") == "1"
DATA_DIR = pathlib.Path(os.environ.get("DATA_DIR", pathlib.Path(__file__).resolve().parent.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "500"))
# If set, the app asks for this password before anything else (use it when hosted).
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
