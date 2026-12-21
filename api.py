"""REST API and Cloud Run Jobs entrypoint for YouTube Clipper.

Run as an HTTP server:
    uvicorn api:app --host 0.0.0.0 --port 8080

Run as a one-shot Cloud Run Job (reads JSON from JOB_PAYLOAD env var):
    python api.py --once
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from engine import JobResult, run_job, send_webhook

app = FastAPI(title="YouTube Clipper Engine", version="1.0.0")

# Single-worker executor keeps memory predictable on free/small instances.
_executor = ThreadPoolExecutor(max_workers=1)
_jobs: dict[str, dict[str, Any]] = {}


class JobRequest(BaseModel):
    """Payload to trigger a clipper job."""

    settings: dict[str, Any] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    yt_credentials: Optional[dict[str, Any]] = None
    webhook_url: Optional[str] = None
    cleanup: bool = True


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


@app.post("/jobs", status_code=202)
def create_job(req: JobRequest) -> dict[str, str]:
    """Queue a new clipper job and return its `job_id` immediately."""
    job_id = uuid.uuid4().hex[:12]
    _jobs[job_id] = {"job_id": job_id, "status": "queued"}
    _executor.submit(_execute_job, job_id, req)
    return {"job_id": job_id, "status": "queued"}


@app.get("/jobs/{job_id}")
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
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
