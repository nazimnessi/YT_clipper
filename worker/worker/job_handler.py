
import logging
import sys
import traceback
from pathlib import Path

_REPO_ROOT = str(Path(__file__).resolve().parent.parent.parent)
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from engine import run_job

logger = logging.getLogger(__name__)


class JobHandler:
    def execute(self, job: dict) -> dict:
        job_id = job.get("id", "unknown")
        payload = job.get("payload") or {}

        logger.info("Starting job: %s", job_id)

        try:
            settings = dict(payload.get("settings") or {})
            if "video_url" in job and "url" not in settings:
                settings["url"] = job["video_url"]
            if "upload_to_youtube" in job and "upload" not in settings:
                settings["upload"] = bool(job["upload_to_youtube"])
            settings.setdefault("upload", False)

            job_result = run_job(
                settings=settings,
                cleanup=False,
                job_id=job_id,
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
