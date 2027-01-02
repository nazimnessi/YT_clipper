import io
import logging
import re
import sys
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

MAX_LOG_MESSAGE_LENGTH = 4000
TRUNCATION_SUFFIX = "... [truncated]"

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_PROGRESS_BAR_RE = re.compile(r"[━─]{4,}")
_RICH_LOG_PREFIX_RE = re.compile(r"^(?:INFO|WARNING|ERROR|DEBUG)\s+")
_SENSITIVE_PATTERNS = [
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(
        r"((?:api[_-]?key|token|secret|password|service_role_key|anon_key)\s*[=:]\s*)([^\s,;\"']+)",
        re.IGNORECASE,
    ),
    re.compile(r"(eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})"),
]


_SENSITIVE_PATTERNS_END = None


def sanitize_message(message: str) -> str:
    """Redact potential API keys, JWTs, and tokens from log messages."""
    sanitized = message
    for pattern in _SENSITIVE_PATTERNS:
        if pattern.groups >= 2:
            sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
        else:
            sanitized = pattern.sub("[REDACTED]", sanitized)
    return sanitized


def truncate_message(message: str, max_length: int = MAX_LOG_MESSAGE_LENGTH) -> str:
    """Cap log message length to avoid oversized database rows."""
    if len(message) <= max_length:
        return message
    cutoff = max(0, max_length - len(TRUNCATION_SUFFIX))
    return message[:cutoff] + TRUNCATION_SUFFIX


def _normalize_level(level: str) -> str:
    upper = (level or "INFO").upper()
    if upper in ("ERROR", "CRITICAL", "FATAL"):
        return "ERROR"
    if upper in ("WARNING", "WARN"):
        return "WARNING"
    return "INFO"


class BatchedJobLogger:
    """Thread-safe, batched Supabase logger for a single job execution."""

    def __init__(
        self,
        supabase_client: Any,
        job_id: str,
        user_id: Optional[str],
        batch_size: int = 20,
        flush_interval: float = 1.5,
    ) -> None:
        self.supabase_client = supabase_client
        self.job_id = job_id
        self.user_id = user_id
        self.batch_size = max(1, batch_size)
        self.flush_interval = max(0.5, flush_interval)

        self._buffer: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._flushing = threading.local()
        self._current_step: Optional[str] = None
        self._current_clip_index: Optional[int] = None
        self._thread = threading.Thread(
            target=self._flush_loop,
            name=f"job-logger-{job_id[:8]}",
            daemon=True,
        )
        self._thread.start()

    def log(self, level: str, message: str) -> None:
        """Buffer a log entry and flush immediately if batch_size is reached."""
        if not self.user_id:
            return
        text = _ANSI_ESCAPE_RE.sub("", message or "").strip()
        norm_level = _normalize_level(level)
        if not text or (norm_level == "INFO" and _PROGRESS_BAR_RE.search(text)):
            return

        cleaned = truncate_message(sanitize_message(text))
        with self._lock:
            step = self._current_step
            clip_index = self._current_clip_index
            metadata: Optional[dict[str, Any]] = (
                {"clip_index": clip_index} if clip_index is not None else None
            )
            entry = {
                "job_id": self.job_id,
                "user_id": str(self.user_id),
                "level": norm_level,
                "message": cleaned,
                "event_type": "log",
                "step": step,
                "progress": None,
                "metadata": metadata,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._buffer.append(entry)
            should_flush = len(self._buffer) >= self.batch_size

        if should_flush:
            self.flush()

    def emit_event(
        self,
        event_type: str,
        step: Optional[str] = None,
        message: str = "",
        progress: Optional[int] = None,
        metadata: Optional[dict[str, Any]] = None,
        level: str = "INFO",
    ) -> None:
        """Buffer a structured pipeline event (step_started, step_completed, etc.)."""
        if not self.user_id:
            return

        text = _ANSI_ESCAPE_RE.sub("", message or "").strip()
        if not text:
            text = f"{step or 'pipeline'}: {event_type}"

        entry: dict[str, Any] = {
            "job_id": self.job_id,
            "user_id": str(self.user_id),
            "level": _normalize_level(level),
            "message": truncate_message(sanitize_message(text)),
            "event_type": event_type,
            "step": step,
            "progress": progress,
            "metadata": metadata,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        should_flush = False
        with self._lock:
            if event_type == "step_started":
                if step:
                    self._current_step = step
                if metadata and "clip_index" in metadata:
                    try:
                        self._current_clip_index = int(metadata["clip_index"])
                    except (TypeError, ValueError):
                        pass
                elif step in ("initializing", "ingest", "highlight", "publish"):
                    self._current_clip_index = None
            elif event_type in ("step_completed", "step_failed", "step_skipped"):
                if metadata and "clip_index" in metadata and step in ("render", "publish"):
                    self._current_clip_index = None
            self._buffer.append(entry)
            if len(self._buffer) >= self.batch_size:
                should_flush = True

        if should_flush:
            self.flush()

    def _flush_loop(self) -> None:
        while not self._stop_event.wait(self.flush_interval):
            self.flush()

    def flush(self) -> None:
        """Flush buffered logs to Supabase. Never raises."""
        if getattr(self._flushing, "active", False):
            return

        with self._lock:
            if not self._buffer:
                return
            batch = self._buffer
            self._buffer = []

        self._flushing.active = True
        try:
            self.supabase_client.insert_job_logs(batch)
        except Exception as exc:
            # Write directly to original stderr to avoid logging recursion
            try:
                sys.__stderr__.write(
                    f"[job_logger] Failed to flush {len(batch)} log(s) for job {self.job_id}: {exc}\n"
                )
            except Exception:
                pass
        finally:
            self._flushing.active = False

    def close(self) -> None:
        """Stop background flusher and flush all remaining logs."""
        self._stop_event.set()
        self._thread.join(timeout=2.0)
        self.flush()


class _JobLoggingHandler(logging.Handler):
    """Forwards Python logging records to BatchedJobLogger."""

    def __init__(self, job_logger: BatchedJobLogger) -> None:
        super().__init__(level=logging.INFO)
        self.job_logger = job_logger

    def emit(self, record: logging.LogRecord) -> None:
        try:
            # Avoid infinite loops from HTTP clients and skip internal worker logs
            if record.name == "worker" or record.name.startswith(
                ("worker.", "httpx", "httpcore", "hpack")
            ):
                return
            msg = self.format(record)
            self.job_logger.log(record.levelname, msg)
        except Exception:
            pass


class _StreamTee(io.TextIOBase):
    """Tees stdout/stderr writes to both the original stream and BatchedJobLogger."""

    def __init__(
        self,
        original: io.TextIOBase,
        job_logger: BatchedJobLogger,
        level: str,
    ) -> None:
        self.original = original
        self.job_logger = job_logger
        self.level = level
        self._line_buffer = ""

    def write(self, s: str) -> int:
        written = self.original.write(s)
        try:
            self._line_buffer += s
            while "\n" in self._line_buffer:
                line, self._line_buffer = self._line_buffer.split("\n", 1)
                stripped = _ANSI_ESCAPE_RE.sub("", line).strip()
                if stripped and not _RICH_LOG_PREFIX_RE.match(stripped):
                    self.job_logger.log(self.level, line)
        except Exception:
            pass
        return written

    def flush(self) -> None:
        self.original.flush()
        try:
            if self._line_buffer.strip():
                self.job_logger.log(self.level, self._line_buffer)
                self._line_buffer = ""
        except Exception:
            pass

    def isatty(self) -> bool:
        return getattr(self.original, "isatty", lambda: False)()


@contextmanager
def job_logging_context(
    supabase_client: Any,
    job_id: str,
    user_id: Optional[str],
) -> Iterator[BatchedJobLogger]:
    """Capture Python logging, stdout, and stderr for a job and flush on exit."""
    job_logger = BatchedJobLogger(supabase_client, job_id=job_id, user_id=user_id)
    handler = _JobLoggingHandler(job_logger)
    handler.setFormatter(logging.Formatter("[%(name)s] %(message)s"))

    root_logger = logging.getLogger()
    root_logger.addHandler(handler)

    orig_stdout = sys.stdout
    orig_stderr = sys.stderr
    sys.stdout = _StreamTee(orig_stdout, job_logger, "INFO")  # type: ignore[assignment]
    sys.stderr = _StreamTee(orig_stderr, job_logger, "WARNING")  # type: ignore[assignment]

    try:
        yield job_logger
    finally:
        try:
            sys.stdout.flush()
            sys.stderr.flush()
        except Exception:
            pass
        sys.stdout = orig_stdout
        sys.stderr = orig_stderr
        root_logger.removeHandler(handler)
        job_logger.close()
