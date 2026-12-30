import os
from pathlib import Path
from dotenv import load_dotenv

_WORKER_DIR = Path(__file__).resolve().parent.parent
_REPO_ROOT = _WORKER_DIR.parent

load_dotenv(_REPO_ROOT / ".env")
load_dotenv(_WORKER_DIR / ".env", override=True)


class Config:
    WORKER_NAME = os.getenv("WORKER_NAME", "Clipper Worker")
    WORKER_USER_ID = os.getenv("WORKER_USER_ID", "").strip()
    POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "5"))
    HEARTBEAT_INTERVAL = int(os.getenv("HEARTBEAT_INTERVAL", "15"))
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    DATA_DIR = os.getenv("DATA_DIR", "./data")
    SUPABASE_URL = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")


config = Config()
