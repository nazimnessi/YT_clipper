import logging
import sys
import traceback
from pathlib import Path
from typing import Any, Optional

_REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from engine import run_job

logger = logging.getLogger(__name__)


def resolve_job_settings(
    job: dict[str, Any],
    engine_settings: Optional[dict[str, Any]] = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    """Resolve clipper Settings dict and env overrides.

    Priority:
    1. Individual job configuration (job_config, plus legacy payload/columns)
    2. User's global settings (engine_settings)
    3. Existing worker .env defaults
    """
    payload = job.get("payload") or {}
    job_config = job.get("job_config") or {}
    user_defaults = engine_settings or {}

    settings: dict[str, Any] = dict(payload.get("settings") or {})
    env_overrides: dict[str, str] = {}

    # Source: URL vs Niche Discovery
    source_type = job_config.get("source_type")
    if source_type == "niche":
        niche = job_config.get("niche") or user_defaults.get("NICHE")
        if niche:
            settings["niche"] = str(niche)
        niche_days = job_config.get("niche_days") or user_defaults.get("NICHE_DAYS")
        if niche_days is not None:
            settings["niche_days"] = int(niche_days)
        niche_lang = job_config.get("niche_language") or user_defaults.get("NICHE_LANGUAGE")
        if niche_lang:
            settings["niche_language"] = str(niche_lang)
    else:
        url = job_config.get("video_url") or job.get("video_url")
        if url and "url" not in settings:
            settings["url"] = url

    # Clips & Timing
    if "all_clips" in job_config:
        settings["all_clips"] = bool(job_config["all_clips"])
    elif "CLIPS_TO_DOWNLOAD" in user_defaults:
        val = user_defaults["CLIPS_TO_DOWNLOAD"]
        if str(val).strip().lower() == "all":
            settings["all_clips"] = True
        else:
            settings["all_clips"] = False
            settings["clips"] = int(val)

    if "clips" in job_config and job_config["clips"] is not None:
        settings["clips"] = int(job_config["clips"])

    if "min_sec" in job_config and job_config["min_sec"] is not None:
        settings["min_sec"] = float(job_config["min_sec"])
    if "max_sec" in job_config and job_config["max_sec"] is not None:
        settings["max_sec"] = float(job_config["max_sec"])

    # Layout
    if "use_suggested_video_layout" in job_config:
        env_overrides["USE_SUGGESTED_VIDEO_LAYOUT"] = (
            "true" if job_config["use_suggested_video_layout"] else "false"
        )
    elif "USE_SUGGESTED_VIDEO_LAYOUT" in user_defaults:
        env_overrides["USE_SUGGESTED_VIDEO_LAYOUT"] = (
            "true" if user_defaults["USE_SUGGESTED_VIDEO_LAYOUT"] else "false"
        )

    # Publishing
    if "upload_to_youtube" in job_config:
        settings["upload"] = bool(job_config["upload_to_youtube"])
    elif "upload_to_youtube" in job and "upload" not in settings:
        settings["upload"] = bool(job["upload_to_youtube"])
    settings.setdefault("upload", False)

    if job_config.get("privacy") in ("private", "unlisted", "public"):
        settings["privacy"] = job_config["privacy"]

    # Manual upload / retry: if upload is enabled and generated clips already exist on disk,
    # run upload-only mode to skip download, transcription, framing, and rendering.
    if settings.get("upload") and not settings.get("upload_video"):
        result = job.get("result") or {}
        output_dir = result.get("output_dir") if isinstance(result, dict) else None
        if output_dir and _has_rendered_clips(Path(output_dir)):
            settings["upload_video"] = str(output_dir)

    return settings, env_overrides


def _has_rendered_clips(folder: Path) -> bool:
    """Return True if `folder` exists and contains at least one rendered `final.mp4` clip."""
    if not folder.is_dir():
        return False
    return any(folder.glob("clip_*/final.mp4"))


class JobHandler:
    def execute(
        self,
        job: dict[str, Any],
        engine_settings: Optional[dict[str, Any]] = None,
        on_event: Optional[Any] = None,
    ) -> dict[str, Any]:
        job_id = str(job.get("id", "unknown"))

        logger.info("Starting job: %s", job_id)

        try:
            settings, env_overrides = resolve_job_settings(job, engine_settings)

            job_result = run_job(
                settings=settings,
                env=env_overrides or None,
                cleanup=False,
                job_id=job_id,
                on_event=on_event,
            )

            success = job_result.status in ("completed", "partial")
            if success:
                logger.info(
                    "Job completed (%s): %s | clips=%d | output_dir=%s",
                    job_result.status,
                    job_id,
                    len(job_result.clips),
                    job_result.output_dir,
                )
            else:
                logger.error("Job failed: %s | error=%s", job_id, job_result.error)

            return {
                "success": success,
                "job_id": job_result.job_id,
                "message": (
                    "Job completed successfully"
                    if success
                    else (job_result.error or "Job execution failed")
                ),
                "result": job_result.model_dump(),
                "error": (
                    None
                    if success
                    else {
                        "type": "JobFailed",
                        "message": job_result.error or "Job execution failed",
                    }
                ),
            }

        except Exception as error:
            logger.exception("Job failed: %s", job_id)

            return {
                "success": False,
                "job_id": job_id,
                "message": "Job execution failed",
                "result": None,
                "error": {
                    "type": type(error).__name__,
                    "message": str(error),
                    "traceback": traceback.format_exc(),
                },
            }
