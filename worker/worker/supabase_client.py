import logging
from datetime import datetime, timezone
from typing import Any, Optional

from supabase import Client, create_client

from worker.config import config

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SupabaseJobClient:
    """Handles all Supabase communication for claiming and updating jobs."""

    def __init__(
        self,
        url: Optional[str] = None,
        service_role_key: Optional[str] = None,
    ) -> None:
        self.url = (url or config.SUPABASE_URL).strip()
        self.key = (service_role_key or config.SUPABASE_SERVICE_ROLE_KEY).strip()

        if not self.url or not self.key:
            raise ValueError(
                "SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY must be set in .env"
            )

        self.client: Client = create_client(self.url, self.key)

    def claim_next_job(self, worker_id: str) -> Optional[dict[str, Any]]:
        """Atomically claim the oldest pending job via the claim_next_job RPC."""
        response = self.client.rpc(
            "claim_next_job",
            {"p_worker_id": worker_id},
        ).execute()

        data = response.data or []
        if isinstance(data, list) and len(data) > 0:
            return data[0]
        if isinstance(data, dict):
            return data
        return None

    def update_progress(self, job_id: str, progress: int) -> None:
        """Update job progress (0-100) in Supabase."""
        clamped = max(0, min(100, int(progress)))
        self.client.table("jobs").update({"progress": clamped}).eq("id", job_id).execute()

    def complete_job(self, job_id: str, result: Optional[dict[str, Any]] = None) -> None:
        """Mark a job as completed with its result payload."""
        self.client.table("jobs").update(
            {
                "status": "completed",
                "progress": 100,
                "result": result,
                "error": None,
                "completed_at": _utc_now_iso(),
            }
        ).eq("id", job_id).execute()

    def fail_job(
        self,
        job_id: str,
        error_message: str,
        result: Optional[dict[str, Any]] = None,
    ) -> None:
        """Mark a job as failed with an error message."""
        self.client.table("jobs").update(
            {
                "status": "failed",
                "error": error_message,
                "result": result,
                "completed_at": _utc_now_iso(),
            }
        ).eq("id", job_id).execute()

    def upsert_worker_health(
        self,
        user_id: str,
        worker_id: str,
        worker_name: str,
        status: str,
        current_job_id: Optional[str] = None,
        started_at: Optional[str] = None,
    ) -> None:
        """Register or update worker health status and heartbeat in Supabase."""
        payload: dict[str, Any] = {
            "user_id": user_id,
            "worker_id": worker_id,
            "worker_name": worker_name,
            "status": status,
            "current_job_id": current_job_id,
            "last_heartbeat": _utc_now_iso(),
        }
        if started_at is not None:
            payload["started_at"] = started_at

        self.client.table("worker_health").upsert(
            payload,
            on_conflict="user_id,worker_id",
        ).execute()

    def get_user_engine_settings(self, user_id: str) -> dict[str, Any]:
        """Fetch a user's persistent engine_settings JSONB, or {} if none."""
        if not user_id:
            return {}
        try:
            response = (
                self.client.table("engine_settings")
                .select("settings")
                .eq("user_id", user_id)
                .maybe_single()
                .execute()
            )
            data = response.data if response else None
            if isinstance(data, dict) and isinstance(data.get("settings"), dict):
                return data["settings"]
        except Exception:
            logger.exception("Failed to fetch engine_settings for user %s", user_id)
        return {}

    def insert_job_logs(self, logs: list[dict[str, Any]]) -> None:
        """Batch-insert job log entries into Supabase."""
        if not logs:
            return
        self.client.table("job_logs").insert(logs).execute()
