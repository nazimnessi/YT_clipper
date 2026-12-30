"""Programmatic engine entrypoint for YouTube Clipper.

Allows external applications, REST APIs, or Cloud Run Jobs to trigger
clipper runs with per-request settings, environment variables, YouTube
credentials, webhook callbacks, and automatic disk cleanup.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import traceback
import urllib.error
import urllib.request
import uuid
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from utils import ffmpeg, net
from utils import log as logs
from utils.config import Settings
from utils.job import Job

log = logs.get("engine")


class JobResult(BaseModel):
    """Structured result returned by `run_job`."""

    job_id: str
    status: Literal["completed", "partial", "failed"]
    video_id: str = ""
    video_url: str = ""
    clips: list[dict[str, Any]] = Field(default_factory=list)
    youtube_urls: list[str] = Field(default_factory=list)
    timings: dict[str, float] = Field(default_factory=dict)
    duration_sec: float = 0.0
    output_dir: Optional[str] = None
    error: Optional[str] = None


@contextmanager
def _temporary_env(overrides: dict[str, str] | None):
    """Temporarily apply environment variable overrides for a single run."""
    if not overrides:
        yield
        return
    previous: dict[str, str | None] = {}
    for key, value in overrides.items():
        previous[key] = os.environ.get(key)
        os.environ[key] = str(value)
    try:
        yield
    finally:
        for key, old_value in previous.items():
            if old_value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_value


@contextmanager
def _temporary_yt_credentials(creds: dict[str, Any] | None):
    """Write per-run YouTube OAuth credentials to `token.json` if provided."""
    if not creds:
        yield
        return
    token_path = Path("token.json")
    had_existing = token_path.exists()
    backup = token_path.read_text(encoding="utf-8") if had_existing else None
    token_path.write_text(json.dumps(creds), encoding="utf-8")
    try:
        yield
    finally:
        if had_existing and backup is not None:
            token_path.write_text(backup, encoding="utf-8")
        elif not had_existing and token_path.exists():
            token_path.unlink(missing_ok=True)


def send_webhook(webhook_url: str, result: JobResult, timeout: int = 15) -> bool:
    """POST a `JobResult` JSON payload to `webhook_url`. Returns True on 2xx."""
    data = result.model_dump_json().encode("utf-8")
    req = urllib.request.Request(
        webhook_url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "clipper-engine/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, OSError) as exc:
        log.warning(f"webhook delivery failed ({webhook_url}): {exc}")
        return False


def run_job(
    settings: Settings | dict[str, Any] | None = None,
    *,
    env: dict[str, str] | None = None,
    yt_credentials: dict[str, Any] | None = None,
    cleanup: bool = False,
    job_id: str | None = None,
    on_event: Any | None = None,
) -> JobResult:
    """Run the clipper pipeline programmatically and return a `JobResult`.

    Args:
        settings: Validated `Settings` instance, dict of settings, or None for defaults.
        env: Optional environment variable overrides for this run (e.g. API keys).
        yt_credentials: Optional YouTube OAuth token JSON dict for this run.
        cleanup: If True, delete the job output folder after completion.
        job_id: Optional caller-supplied job identifier.
    """
    from main import _resolve_upload_folder, _run_pipeline, _run_upload_only, resolve_input

    jid = job_id or uuid.uuid4().hex[:12]
    started = time.time()
    s = settings if isinstance(settings, Settings) else Settings.model_validate(settings or {})

    logs.setup_logging(s.logs, s.verbose)
    if s.insecure:
        net.enable_insecure()
    if not s.upload_video:
        ffmpeg.check_installed()

    timings: dict[str, float] = defaultdict(float)
    results: list[dict[str, Any]] = []
    job_folder: Path | None = None
    vid = ""
    url = ""

    with _temporary_env(env), _temporary_yt_credentials(yt_credentials):
        try:
            url, vid, account, niche_pick = resolve_input(s)
            s.yt_account = account
            job_folder = (
                _resolve_upload_folder(s.upload_video, s.out)[0]
                if s.upload_video
                else (s.out / vid)
            )
            job = Job(settings=s, url=url, video_id=vid, folder=job_folder)
            if s.force:
                if s.upload_video:
                    for key in [k for k in job.state.data if k.endswith(".publish")]:
                        job.state.clear(prefix=key)
                else:
                    job.state.clear()

            vlog = logs.add_file_log(job.path("run.log"))
            try:
                if niche_pick and not s.upload_video:
                    job.save(niche_pick, "niche_pick.json")

                def save_results() -> None:
                    payload = {
                        "video": url,
                        "video_id": vid,
                        "yt_account": account,
                        "upload": s.upload,
                        "clips": results,
                        "timings": dict(timings),
                    }
                    if niche_pick:
                        payload["niche"] = niche_pick
                    job.save(payload, "results.json")

                if s.upload_video:
                    _run_upload_only(job, s, timings, results, save_results)
                else:
                    _run_pipeline(job, s, timings, results, save_results, on_event=on_event)
                save_results()
            finally:
                logs.remove_handler(vlog)

            ok_count = sum(1 for r in results if str(r.get("status", "")).startswith("ok"))
            status: Literal["completed", "partial", "failed"] = (
                "completed" if ok_count == len(results) and ok_count > 0
                else ("partial" if ok_count > 0 else "failed")
            )
            youtube_urls = [r["url"] for r in results if r.get("url")]
            return JobResult(
                job_id=jid,
                status=status,
                video_id=vid,
                video_url=url,
                clips=results,
                youtube_urls=youtube_urls,
                timings=dict(timings),
                duration_sec=round(time.time() - started, 2),
                output_dir=None if cleanup else str(job_folder),
            )
        except SystemExit as exc:
            msg = str(exc) if str(exc) else f"exited with code {exc.code}"
            return JobResult(
                job_id=jid,
                status="failed",
                video_id=vid,
                video_url=url,
                clips=results,
                timings=dict(timings),
                duration_sec=round(time.time() - started, 2),
                output_dir=None if cleanup else (str(job_folder) if job_folder else None),
                error=msg,
            )
        except Exception as exc:  # noqa: BLE001
            log.error(f"engine job {jid} failed: {exc}")
            log.debug(traceback.format_exc())
            return JobResult(
                job_id=jid,
                status="failed",
                video_id=vid,
                video_url=url,
                clips=results,
                timings=dict(timings),
                duration_sec=round(time.time() - started, 2),
                output_dir=None if cleanup else (str(job_folder) if job_folder else None),
                error=str(exc),
            )
        finally:
            if cleanup and job_folder and job_folder.exists():
                shutil.rmtree(job_folder, ignore_errors=True)
