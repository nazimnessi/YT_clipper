
from enum import Enum
from datetime import datetime, timezone


class WorkerStatus(str, Enum):
    STARTING = "STARTING"
    IDLE = "IDLE"
    BUSY = "BUSY"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    ERROR = "ERROR"


class WorkerState:

    def __init__(self):
        self.status = WorkerStatus.STOPPED
        self.started_at = None
        self.updated_at = datetime.now(timezone.utc)
        self.current_job_id = None

    def set_status(self, status: WorkerStatus, job_id=None):
        self.status = status
        self.updated_at = datetime.now(timezone.utc)

        if status == WorkerStatus.STARTING:
            self.started_at = self.updated_at

        if status == WorkerStatus.BUSY:
            self.current_job_id = job_id
        elif status != WorkerStatus.BUSY:
            self.current_job_id = None

    def get_state(self):
        return {
            "status": self.status.value,
            "started_at": (
                self.started_at.isoformat()
                if self.started_at else None
            ),
            "updated_at": self.updated_at.isoformat(),
            "current_job_id": self.current_job_id,
        }
