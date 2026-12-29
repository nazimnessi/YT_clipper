
import sys
import time
import logging
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from worker.config import config
from worker.identity import get_worker_identity
from worker.state import WorkerState, WorkerStatus
from worker.job_handler import JobHandler
logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


def run_worker():
    state = WorkerState()
    job_handler = JobHandler()

    try:
        identity = get_worker_identity()

        state.set_status(WorkerStatus.STARTING)

        logger.info("=" * 45)
        logger.info("YouTube Clipper Worker Starting")
        logger.info("=" * 45)

        logger.info("Worker ID: %s", identity["worker_id"])
        logger.info("Worker Name: %s", identity["worker_name"])

        state.set_status(WorkerStatus.IDLE)

        test_jobs = [
            {
                "id": "prod-job-001",
                "type": "clip_video",
                "payload": {
                    "settings": {
                        "url": "https://www.youtube.com/watch?v=7wul_ifI1c4",
                        "upload": True,
                    }
                },
            },
        ]

        for job in test_jobs:
            try:
                state.set_status(
                    WorkerStatus.BUSY,
                    job_id=job["id"]
                )

                result = job_handler.execute(job)

                if result["success"]:
                    logger.info("Job succeeded: %s", job["id"])
                else:
                    logger.error(
                        "Job failed: %s (%s)",
                        job["id"],
                        result.get("message", "unknown error"),
                    )

            except Exception:
                logger.exception("Unexpected error while processing job: %s", job["id"])

            finally:
                state.set_status(WorkerStatus.IDLE)

        logger.info("All test jobs processed.")

    except KeyboardInterrupt:
        logger.info("Shutdown signal received.")
        state.set_status(WorkerStatus.STOPPING)

    except Exception:
        logger.exception("Unexpected worker error.")
        state.set_status(WorkerStatus.ERROR)

    finally:
        if state.status != WorkerStatus.ERROR:
            state.set_status(WorkerStatus.STOPPED)

        logger.info("Final Worker Status: %s", state.status.value)
        logger.info("YouTube Clipper Worker Stopped.")


if __name__ == "__main__":
    run_worker()