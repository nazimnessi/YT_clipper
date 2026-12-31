"""ffmpeg / ffprobe helpers with live progress."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
from collections import deque


_EXIT_CODE_HINTS: dict[int, str] = {
    -1: "operation not permitted (EPERM)",
    -2: "no such file or directory (ENOENT)",
    -5: "I/O error (EIO)",
    -12: "out of memory (ENOMEM) — free up RAM/close heavy apps and retry",
    -13: "permission denied (EACCES)",
    -17: "file already exists (EEXIST)",
    -22: "invalid argument (EINVAL)",
    -28: "no space left on device (ENOSPC) — free up disk space and retry",
    -32: "broken pipe (EPIPE)",
}


def _explain_exit_code(code: int) -> str:
    """Return a human-readable hint for common FFmpeg exit codes (including Windows u32 wrap)."""
    signed = code - 0x100000000 if code > 0x7FFFFFFF else code
    hint = _EXIT_CODE_HINTS.get(signed)
    if hint:
        return f"{code} ({hint})"
    if signed != code:
        return f"{code} (signed {signed})"
    return str(code)


class FFmpegError(RuntimeError):
    """Raised when `ffmpeg` or `ffprobe` exits with a non-zero status."""


def check_installed() -> None:
    """Exit early if `ffmpeg` or `ffprobe` is missing from PATH."""
    missing = [b for b in ("ffmpeg", "ffprobe") if not shutil.which(b)]
    if missing:
        raise SystemExit(f"{', '.join(missing)} not found on PATH. Install ffmpeg first (see README).")


def probe(path) -> dict:
    """Inspect media streams and duration via `ffprobe`."""
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        raise FFmpegError(f"ffprobe failed on {path}: {r.stderr.strip()[-500:]}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    fps = 30.0
    if v and v.get("avg_frame_rate", "0/0") != "0/0":
        n, dnm = v["avg_frame_rate"].split("/")
        fps = float(n) / float(dnm) if float(dnm) else 30.0
    return {
        "duration": float(d["format"].get("duration", 0) or 0),
        "width": int(v["width"]) if v else 0,
        "height": int(v["height"]) if v else 0,
        "fps": fps,
        "has_audio": a is not None,
    }


def run(args: list, duration: float | None = None, on_progress=None, log=None, cwd=None) -> None:
    """Run ffmpeg; calls on_progress(fraction 0..1) while encoding. Raises FFmpegError with stderr tail."""
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostats", "-loglevel", "error", "-progress", "pipe:1", *map(str, args)]
    if log:
        log.debug("ffmpeg " + " ".join(f'"{a}"' if " " in str(a) else str(a) for a in cmd[1:]))
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=cwd,
    )
    err_tail: deque[str] = deque(maxlen=40)

    t = threading.Thread(target=lambda: err_tail.extend(proc.stderr), daemon=True)
    t.start()
    for line in proc.stdout:
        if on_progress and duration and line.startswith("out_time_us="):
            try:
                on_progress(min(int(line.split("=")[1]) / 1e6 / duration, 1.0))
            except ValueError:
                pass
    proc.wait()
    t.join(timeout=2)
    if proc.returncode != 0:
        raise FFmpegError(f"ffmpeg exited with {_explain_exit_code(proc.returncode)}:\n" + "".join(err_tail)[-2000:])
