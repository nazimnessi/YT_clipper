"""Step 3 - FETCH: download only each clip's time range (+ padding), not the whole video.

Output: clip_N/source.mp4 and clip.json {section_start, section_end, section_duration}
"""
from __future__ import annotations

from pathlib import Path

from utils import ffmpeg
from utils import log as logs
from utils import youtube as yt
from utils.progress import clip_label
from utils.retry import retry

log = logs.get("fetch")


def run(job, clip: dict) -> None:
    """Download the clip's padded time range and persist source metadata."""
    s, n = job.settings, clip["index"]
    key = f"clip_{n}.fetch"
    out = job.clip_dir(n) / "source.mp4"
    meta = job.clip_meta(n)
    cache_matches = (
        meta.get("start") == clip["start"]
        and meta.get("end") == clip["end"]
        and meta.get("title") == clip["title"]
        and meta.get("split_range", False) == clip.get("split_range", False)
    )
    if not cache_matches:
        job.state.clear(prefix=f"clip_{n}.")
    if job.should_skip(key) and out.exists() and cache_matches:
        log.info(f"{clip_label(clip, cached=True)}: already downloaded - skipping")
        with job.pipe.step("fetch", clip_label(clip, cached=True)):
            return
    duration = job.load("info.json", default={}).get("duration") or clip["end"] + s.pad_sec
    a = max(0.0, clip["start"] - s.pad_sec)
    b = min(duration, clip["end"] + s.pad_sec)
    with job.pipe.step("fetch", clip_label(clip)) as step:
        local_path = Path(s.input_video) if getattr(s, "input_video", None) else Path(job.url)
        if getattr(s, "input_video", None) or local_path.is_file():
            log.info(f"clip {n}: cutting {a:.1f}-{b:.1f}s from {local_path.name}")
            out.parent.mkdir(parents=True, exist_ok=True)
            ffmpeg.run(
                [
                    "-ss", f"{a:.3f}",
                    "-i", str(local_path),
                    "-t", f"{b - a:.3f}",
                    "-c", "copy",
                    "-avoid_negative_ts", "make_zero",
                    str(out),
                ],
                duration=b - a,
                log=log,
            )
        else:
            log.info(f"clip {n}: downloading {a:.1f}-{b:.1f}s")
            retry(lambda: yt.download_section(job.url, a, b, out, s, log, step=step), attempts=3, log=log,
                  what=f"download clip {n}")
        info = ffmpeg.probe(out)
    if info["duration"] < (b - a) * 0.5:
        raise RuntimeError(f"downloaded clip is too short ({info['duration']:.1f}s, expected {b - a:.1f}s)")
    job.update_clip_meta(n, index=n, title=clip["title"], start=clip["start"], end=clip["end"],
                         section_start=round(a, 2), section_end=round(b, 2),
                         section_duration=round(info["duration"], 2),
                         width=info["width"], height=info["height"], fps=info["fps"],
                         split_range=clip.get("split_range", False))
    log.info(f"clip {n}: {info['width']}x{info['height']} @ {info['fps']:.0f}fps, {info['duration']:.1f}s, "
             f"{out.stat().st_size / 1e6:.1f} MB")
    job.state.mark(key)


if __name__ == "__main__":
    from utils.job import standalone
    standalone("fetch", run, per_clip=True)
