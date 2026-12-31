"""REST API and Cloud Run Jobs entrypoint for YouTube Clipper.

Run as an HTTP server:
    uvicorn api:app --host 0.0.0.0 --port 8080

Run as a one-shot Cloud Run Job (reads JSON from JOB_PAYLOAD env var):
    python api.py --once
"""
from __future__ import annotations

import argparse
import hmac
import ipaddress
import json
import os
import socket
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator

from engine import JobResult, run_job, send_webhook

app = FastAPI(title="YouTube Clipper Engine", version="1.0.0")

# Single-worker executor keeps memory predictable on free/small instances.
_executor = ThreadPoolExecutor(max_workers=1)
_jobs: dict[str, dict[str, Any]] = {}

_BLOCKED_ENV_KEYS = frozenset(
    {
        "PATH",
        "PYTHONPATH",
        "PYTHONHOME",
        "LD_PRELOAD",
        "LD_LIBRARY_PATH",
        "DYLD_INSERT_LIBRARIES",
        "COMSPEC",
        "SYSTEMROOT",
        "API_KEY",
        "SUPABASE_SERVICE_ROLE_KEY",
        "JOB_PAYLOAD",
    }
)


def _verify_api_key(
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    """Require a matching API_KEY header when API_KEY is configured."""
    expected = os.getenv("API_KEY", "").strip()
    if not expected:
        return
    provided = ""
    if authorization and authorization.lower().startswith("bearer "):
        provided = authorization[7:].strip()
    elif x_api_key:
        provided = x_api_key.strip()
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


def _validate_webhook_url(url: Optional[str]) -> Optional[str]:
    """Reject non-HTTP(S) schemes and private/loopback/reserved targets (SSRF protection)."""
    if url is None:
        return None
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("webhook_url must be a valid http(s) URL")
    hostname = parsed.hostname.lower()
    if hostname in ("localhost", "0.0.0.0") or hostname.endswith(".local"):
        raise ValueError("webhook_url must not target localhost or local domains")
    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"webhook_url hostname could not be resolved: {hostname}") from exc
    for info in addr_infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError("webhook_url must not target private or reserved IP ranges")
    return url


class JobRequest(BaseModel):
    """Payload to trigger a clipper job."""

    settings: dict[str, Any] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    yt_credentials: Optional[dict[str, Any]] = None
    webhook_url: Optional[str] = None
    cleanup: bool = True

    @field_validator("webhook_url")
    @classmethod
    def check_webhook_url(cls, value: Optional[str]) -> Optional[str]:
        return _validate_webhook_url(value)

    @field_validator("env")
    @classmethod
    def check_env_keys(cls, value: dict[str, str]) -> dict[str, str]:
        blocked = [k for k in value if k.upper() in _BLOCKED_ENV_KEYS]
        if blocked:
            raise ValueError(f"Blocked env override key(s): {', '.join(sorted(blocked))}")
        return value


def _execute_job(job_id: str, req: JobRequest) -> JobResult:
    _jobs[job_id] = {"job_id": job_id, "status": "running"}
    result = run_job(
        req.settings,
        env=req.env or None,
        yt_credentials=req.yt_credentials,
        cleanup=req.cleanup,
        job_id=job_id,
    )
    _jobs[job_id] = result.model_dump()
    if req.webhook_url:
        send_webhook(req.webhook_url, result)
    return result


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness check endpoint."""
    return {"status": "ok"}


@app.post("/jobs", status_code=202, dependencies=[Depends(_verify_api_key)])
def create_job(req: JobRequest) -> dict[str, str]:
    """Queue a new clipper job and return its `job_id` immediately."""
    job_id = uuid.uuid4().hex[:12]
    _jobs[job_id] = {"job_id": job_id, "status": "queued"}
    _executor.submit(_execute_job, job_id, req)
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}", dependencies=[Depends(_verify_api_key)])
def get_job(job_id: str) -> dict[str, Any]:
    """Return the current status or final `JobResult` for `job_id`."""
    if job_id not in _jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    return _jobs[job_id]


def run_once_from_env() -> int:
    """One-shot entrypoint for Google Cloud Run Jobs (`JOB_PAYLOAD` env var)."""
    raw = os.getenv("JOB_PAYLOAD", "{}")
    req = JobRequest.model_validate(json.loads(raw))
    job_id = os.getenv("CLOUD_RUN_EXECUTION") or uuid.uuid4().hex[:12]
    result = _execute_job(job_id, req)
    print(result.model_dump_json())
    return 0 if result.status in ("completed", "partial") else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Clipper Engine API / Cloud Run Job")
    parser.add_argument("--once", action="store_true", help="Run a single job from JOB_PAYLOAD and exit")
    args = parser.parse_args()
    if args.once:
        sys.exit(run_once_from_env())
    import uvicorn
    uvicorn.run(
        app,
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8080")),
    )
