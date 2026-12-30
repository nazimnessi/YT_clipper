import logging
import signal
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from worker.config import config
from worker.identity import get_worker_identity
from worker.job_handler import JobHandler
from worker.job_logger import job_logging_context
from worker.state import WorkerState, WorkerStatus
from worker.supabase_client import SupabaseJobClient

logging.basicConfig(
    level=getattr(logging, config.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


def _safe_update_supabase(action_name: str, fn, *args, **kwargs) -> None:
    """Run a Supabase status update without crashing the worker loop on network errors."""
    try:
        fn(*args, **kwargs)
    except Exception:
        logger.exception("Failed to %s in Supabase", action_name)


def run_worker():
    state = WorkerState()
    job_handler = JobHandler()
    stop_event = threading.Event()

    def _handle_shutdown(signum, _frame):
        logger.info("Shutdown signal (%s) received. Finishing current work...", signum)
        stop_event.set()
        state.set_status(WorkerStatus.STOPPING)

    signal.signal(signal.SIGINT, _handle_shutdown)
    signal.signal(signal.SIGTERM, _handle_shutdown)

    try:
        identity = get_worker_identity()
        worker_id = identity["worker_id"]
        state.set_status(WorkerStatus.STARTING)

        logger.info("=" * 45)
        logger.info("YouTube Clipper Worker Starting")
        logger.info("=" * 45)
        logger.info("Worker ID: %s", worker_id)
        logger.info("Worker Name: %s", identity["worker_name"])
        logger.info("Poll Interval: %ss", config.POLL_INTERVAL)

        supabase_client = SupabaseJobClient()
        state.set_status(WorkerStatus.IDLE)
        started_at = datetime.now(timezone.utc).isoformat()
        worker_user_id = config.WORKER_USER_ID

        if worker_user_id:
            _safe_update_supabase(
                "register worker health",
                supabase_client.upsert_worker_health,
                worker_user_id,
                worker_id,
                identity["worker_name"],
                "online",
                None,
                started_at,
            )

            def _heartbeat_loop() -> None:
                while not stop_event.wait(config.HEARTBEAT_INTERVAL):
                    hb_status = (
                        "processing"
                        if state.status == WorkerStatus.BUSY
                        else "online"
                    )
                    _safe_update_supabase(
                        "send worker heartbeat",
                        supabase_client.upsert_worker_health,
                        worker_user_id,
                        worker_id,
                        identity["worker_name"],
                        hb_status,
                        state.current_job_id,
                        started_at,
                    )

            heartbeat_thread = threading.Thread(
                target=_heartbeat_loop,
                name="worker-heartbeat",
                daemon=True,
            )
            heartbeat_thread.start()
        else:
            logger.warning(
                "WORKER_USER_ID is not set; worker health monitoring is disabled."
            )

        backoff = config.POLL_INTERVAL
        max_backoff = 60

        while not stop_event.is_set():
            try:
                job = supabase_client.claim_next_job(worker_id)
                backoff = config.POLL_INTERVAL
            except Exception as exc:
                logger.error(
                    "Supabase connection/poll error: %s. Retrying in %ss...",
                    exc,
                    backoff,
                )
                stop_event.wait(backoff)
                backoff = min(backoff * 2, max_backoff)
                continue

            if not job:
                stop_event.wait(config.POLL_INTERVAL)
                continue

            job_id = str(job["id"])
            logger.info("Claimed job %s (%s)", job_id, job.get("video_url", ""))

            try:
                state.set_status(WorkerStatus.BUSY, job_id=job_id)
                if worker_user_id:
                    _safe_update_supabase(
                        "update worker health (processing)",
                        supabase_client.upsert_worker_health,
                        worker_user_id,
                        worker_id,
                        identity["worker_name"],
                        "processing",
                        job_id,
                        started_at,
                    )
                _safe_update_supabase("update progress", supabase_client.update_progress, job_id, 10)

                user_id = job.get("user_id")
                user_engine_settings = (
                    supabase_client.get_user_engine_settings(str(user_id))
                    if user_id
                    else {}
                )
                with job_logging_context(supabase_client, job_id, str(user_id) if user_id else None) as job_logger:
                    result = job_handler.execute(
                        job,
                        engine_settings=user_engine_settings,
                        on_event=job_logger.emit_event,
                    )

                    if result["success"]:
                        logger.info("Job succeeded: %s", job_id)
                        _safe_update_supabase(
                            "mark job completed",
                            supabase_client.complete_job,
                            job_id,
                            result.get("result"),
                        )
                    else:
                        err_msg = result.get("message", "unknown error")
                        logger.error("Job failed: %s (%s)", job_id, err_msg)
                        _safe_update_supabase(
                            "mark job failed",
                            supabase_client.fail_job,
                            job_id,
                            err_msg,
                            result.get("result"),
                        )
            except Exception as exc:
                logger.exception("Unexpected error while processing job: %s", job_id)
                _safe_update_supabase(
                    "mark job failed",
                    supabase_client.fail_job,
                    job_id,
                    str(exc),
                )
            finally:
                if not stop_event.is_set():
                    state.set_status(WorkerStatus.IDLE)
                    if worker_user_id:
                        _safe_update_supabase(
                            "update worker health (online)",
                            supabase_client.upsert_worker_health,
                            worker_user_id,
                            worker_id,
                            identity["worker_name"],
                            "online",
                            None,
                            started_at,
                        )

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
