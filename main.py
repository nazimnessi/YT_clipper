"""YouTube Clipper - one long video in, vertical Shorts with subtitles out.

    python main.py --url "https://youtu.be/VIDEO_ID"
    python main.py                       # uses the first row of input_video.xlsx
    python main.py --url ... --upload    # also upload (OFF by default)
    python main.py --help                # all options

Steps:  ingest -> highlight -> (per clip) fetch -> transcribe -> frame -> render -> [final: publish]
Re-running the same command resumes from where it stopped (use --force to redo everything).
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from collections import defaultdict
from pathlib import Path

from rich.panel import Panel
from rich.table import Table

import fetch
import frame
import highlight
import ingest
import publish
import render
import transcribe
from utils import excel, ffmpeg, net
from utils import log as logs
from utils.config import load_settings
from utils.job import Job
from utils.log import console
from utils.progress import WEIGHTS, Pipeline, total_weight
from utils.youtube import find_top_niche_video, video_id, watch_url

log = logs.get("main")
CLIP_STEPS = [
    ("fetch", fetch.run),
    ("transcribe", transcribe.run),
    ("frame", frame.run),
    ("render", render.run),
]


def clips_to_download(value: str | None = None) -> int | None:
    """Return a positive clip limit, or None when all clips should be processed."""
    setting = os.getenv("CLIPS_TO_DOWNLOAD", "All") if value is None else value
    normalized = setting.strip().lower()
    if normalized == "all":
        return None
    try:
        limit = int(normalized)
    except ValueError as exc:
        raise ValueError("CLIPS_TO_DOWNLOAD must be 'All' or a positive integer") from exc
    if limit < 1:
        raise ValueError("CLIPS_TO_DOWNLOAD must be 'All' or a positive integer")
    return limit


def _resolve_upload_folder(target: str, out_dir: Path) -> tuple[Path, str]:
    """Resolve `--upload <id_or_folder>` to an existing job directory and video ID."""
    raw = Path(target)
    if raw.is_dir() and (
        (raw / "info.json").exists() or (raw / "highlights.json").exists() or any(raw.glob("clip_*"))
    ):
        return raw, raw.name
    folder = out_dir / raw.name
    if folder.is_dir():
        return folder, folder.name
    raise SystemExit(f"Upload folder not found: {folder}")


def _load_json_dict(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def resolve_input(s):
    """Resolve the target video URL, ID, optional YT account, and niche pick."""
    rows = excel.read_rows(s.excel)
    url = s.url
    niche_pick = None
    if getattr(s, "upload_video", None):
        if s.niche:
            log.info("--upload <folder> provided; ignoring niche setting")
        folder, vid = _resolve_upload_folder(s.upload_video, s.out)
        info = _load_json_dict(folder / "info.json") or {}
        url = info.get("webpage_url") or watch_url(vid)
        account = s.yt_account or info.get("yt_account") or excel.find_account(rows, vid)
        niche_pick = _load_json_dict(folder / "niche_pick.json")
        return url, vid, account, niche_pick
    if getattr(s, "input_video", None):
        if s.niche:
            log.info("--input provided; ignoring niche setting")
        local_path = Path(s.input_video)
        if not local_path.is_file():
            raise SystemExit(f"Input video not found: {local_path}")
        vid = re.sub(r"[^A-Za-z0-9._-]+", "_", local_path.stem).strip("_") or "local_video"
        account = s.yt_account or excel.find_account(rows, vid)
        return str(local_path.resolve()), vid, account, niche_pick
    if url:
        if s.niche:
            log.info("--url provided; ignoring niche setting")
    elif s.niche:
        try:
            niche_pick = find_top_niche_video(s.niche, s, log, out_dir=s.out)
        except (RuntimeError, ValueError) as exc:
            raise SystemExit(str(exc)) from exc
        url = niche_pick["url"]
    elif rows:
        url = rows[0]["video_url"]
        log.info(f"using first row of {s.excel}")
    else:
        raise SystemExit("No video given. Use --url <youtube link>, --niche <topic> (or NICHE in .env), "
                         "or fill input_video.xlsx (columns: video_url, yt_account).")
    vid = video_id(url)
    account = s.yt_account or excel.find_account(rows, vid)
    return url, vid, account, niche_pick


def banner(
    s,
    vid: str,
    account: str | None,
    log_file,
    niche_pick: dict | None = None,
    job_folder: Path | None = None,
) -> None:
    """Print the run configuration summary panel."""
    clip_limit = clips_to_download()
    t = Table.grid(padding=(0, 2))
    if getattr(s, "upload_video", None):
        t.add_row("Mode", f"Upload existing ({job_folder or (s.out / vid)})")
    if niche_pick:
        t.add_row("Niche", f"{niche_pick['niche']} (top in last {s.niche_days}d, {s.niche_language})")
    t.add_row("Video", str(s.input_video) if getattr(s, "input_video", None) else watch_url(vid))
    t.add_row("YT account", account or "-")
    if not getattr(s, "upload_video", None):
        clips_desc = "All (full video, skip intro)" if s.all_clips else str(s.clips)
        t.add_row("Clips", f"{clips_desc} x {s.min_sec:.0f}-{s.max_sec:.0f}s, layout {s.layout}")
        t.add_row("Clips to process", "All" if clip_limit is None else str(clip_limit))
        if s.split_start is not None:
            t.add_row("Split range", f"{s.split_start:.1f}-{s.split_end:.1f}s, target {s.split_duration}s")
        t.add_row("AI", f"{s.ai} ({len(s.ai_model_hierarchy)} ranked models)")
        t.add_row("Whisper", f"{s.whisper_model} on {s.whisper_device}")
    t.add_row("Upload", f"ON ({s.privacy})" if s.upload else "OFF (use --upload to enable)")
    t.add_row("Output", str(job_folder or (s.out / vid)))
    t.add_row("Log", str(log_file))
    console.print(Panel(t, title="YouTube Clipper", expand=False))


def ingest_summary_table(job: Job, s) -> None:
    """Print a structured summary table of the ingested video and run settings."""
    info = _load_json_dict(job.path("info.json")) or {}
    heatmap = job.load("heatmap.json") if job.path("heatmap.json").exists() else []
    comments = job.load("comments.json") if job.path("comments.json").exists() else []
    clip_limit = clips_to_download()
    clips_desc = "All" if s.all_clips else str(s.clips)
    if clip_limit is not None:
        clips_desc = f"{clip_limit} (limit from {clips_desc})"

    t = Table(title="Input & Run Summary", show_header=True, header_style="bold cyan")
    t.add_column("Field", style="bold")
    t.add_column("Value", overflow="fold")
    t.add_row("Video URL", str(info.get("webpage_url") or getattr(s, "input_video", None) or watch_url(job.vid)))
    t.add_row("Video Name", str(info.get("title") or "-"))
    t.add_row("Channel", str(info.get("channel") or "-"))
    t.add_row("Duration", f"{(info.get('duration') or 0) / 60:.1f} min")
    t.add_row("Clips", f"{clips_desc} ({s.min_sec:.0f}-{s.max_sec:.0f}s, layout {s.layout})")
    t.add_row("Heatmap", "yes" if heatmap else "no")
    t.add_row("Comments", str(len(comments)))
    t.add_row("Chapters", str(len(info.get("chapters") or [])))
    t.add_row("AI", f"{s.ai} ({len(s.ai_model_hierarchy)} ranked models)")
    console.print(t)


def first_line(e: Exception) -> str:
    """Return the first non-empty line of `e` or its class name."""
    return (str(e).splitlines() or [type(e).__name__])[0]


def summary(job: Job, results: list[dict], timings: dict[str, float], started: float) -> None:
    """Print the final clip result table and step timings."""
    t = Table(title="Result", show_lines=False)
    for col in ("#", "Title", "Length", "Layout", "Picked by", "Status", "File / URL"):
        t.add_column(col, overflow="fold")
    for r in results:
        t.add_row(str(r["index"]), r["title"][:45], f"{r.get('length', 0):.0f}s", r.get("layout", "-"),
                  r.get("picked_by", "-"), r["status"], r.get("url") or r.get("output") or r.get("error", "")[:60])
    console.print(t)
    tt = " | ".join(f"{k} {v:.0f}s" for k, v in timings.items())
    console.print(f"[dim]Time per step: {tt}[/]")
    console.print(f"[bold]Total time: {time.time() - started:.0f}s[/]   results: {job.path('results.json')}")


def _timed(timings: dict[str, float], name: str, fn, *args):
    started = time.time()
    try:
        return fn(*args)
    finally:
        timings[name] += time.time() - started


def _clip_result_record(job: Job, clip: dict, s, status: str = "ok", error: str | None = None) -> dict:
    n = clip["index"]
    meta = job.clip_meta(n)
    fr = job.load(f"clip_{n}", "frame.json", default={})
    rec = {
        "index": n,
        "title": clip["title"],
        "picked_by": clip.get("picked_by"),
        "start": clip["start"],
        "end": clip["end"],
        "status": status,
        "length": meta.get("final_duration") or meta.get("duration") or 0,
        "layout": "+".join(
            sorted({
                sg.get("composition", {}).get("layout") or sg.get("layout", "?")
                for sg in fr.get("segments", [])
            })
        ) or "-",
        "output": meta.get("output"),
        "url": meta.get("url"),
    }
    if error:
        rec["error"] = error
    if rec["status"] == "ok" and not s.upload:
        rec["status"] = "ok (not uploaded)"
    return rec


def _process_clip(
    job: Job,
    clip: dict,
    s,
    pipe: Pipeline,
    timings: dict[str, float],
    emit=None,
) -> dict:
    """Run all non-upload per-clip pipeline steps and return the summary record."""
    n = clip["index"]
    clip_meta = {
        "clip_index": n,
        "clip_title": clip.get("title"),
        "start_s": clip.get("start"),
        "end_s": clip.get("end"),
        "duration_s": round(float(clip["end"]) - float(clip["start"]), 1)
        if clip.get("start") is not None and clip.get("end") is not None
        else None,
    }
    status, error = ("rendered (pending upload)" if s.upload else "ok"), None
    for i, (name, fn) in enumerate(CLIP_STEPS):
        step_t0 = time.monotonic()
        if emit:
            emit("step_started", name, f"Clip {n}: starting {name}", metadata=clip_meta)
        try:
            _timed(timings, name, fn, job, clip)
            if emit:
                elapsed = round(time.monotonic() - step_t0, 1)
                emit(
                    "step_completed",
                    name,
                    f"Clip {n}: {name} completed in {elapsed:.1f}s",
                    metadata={**clip_meta, "duration_s_step": elapsed},
                )
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001 - one bad clip shouldn't stop the others
            err_msg = first_line(e)[:300]
            log.error(f"clip {n}: {name} failed: {err_msg}")
            log.debug(traceback.format_exc())
            if emit:
                elapsed = round(time.monotonic() - step_t0, 1)
                emit(
                    "step_failed",
                    name,
                    f"Clip {n}: {name} failed: {err_msg}",
                    metadata={**clip_meta, "duration_s_step": elapsed, "error": err_msg},
                    level="ERROR",
                )
            job.state.mark(f"clip_{n}.{name}", status="failed", error=str(e)[:500])
            status, error = f"failed at {name}", first_line(e)[:200]
            rest_weight = sum(WEIGHTS[x] for x, _ in CLIP_STEPS[i + 1:])
            if s.upload:
                rest_weight += WEIGHTS["publish"]
            pipe.done += rest_weight  # keep the ETA honest
            for rem_name, _ in CLIP_STEPS[i + 1:]:
                if emit:
                    emit("step_skipped", rem_name, f"Clip {n}: {rem_name} skipped (previous step failed)", metadata=clip_meta)
            break
    return _clip_result_record(job, clip, s, status=status, error=error)


def _is_upload_limit_error(exc: Exception) -> bool:
    msg = str(exc)
    return "uploadLimitExceeded" in msg or "quotaExceeded" in msg


def _publish_clips(
    job: Job,
    items: list[dict],
    s,
    pipe: Pipeline,
    timings: dict[str, float],
    results: list[dict],
    save_results,
    result_indices: dict[int, int] | None = None,
    emit=None,
) -> None:
    """Upload rendered clips as the final step, stopping early on YouTube upload/quota limits."""
    def store(clip_index: int, rec: dict) -> None:
        if result_indices is not None and clip_index in result_indices:
            results[result_indices[clip_index]] = rec
        else:
            results.append(rec)

    for idx, item in enumerate(items):
        n = item["index"]
        clip_meta = {
            "clip_index": n,
            "clip_title": item.get("title"),
            "start_s": item.get("start"),
            "end_s": item.get("end"),
            "duration_s": round(float(item["end"]) - float(item["start"]), 1)
            if item.get("start") is not None and item.get("end") is not None
            else None,
        }
        status, error = "ok", None
        step_t0 = time.monotonic()
        if emit:
            emit("step_started", "publish", f"Clip {n}: starting publish", metadata=clip_meta)
        try:
            _timed(timings, "publish", publish.run, job, item)
            if emit:
                elapsed = round(time.monotonic() - step_t0, 1)
                emit(
                    "step_completed",
                    "publish",
                    f"Clip {n}: publish completed in {elapsed:.1f}s",
                    metadata={**clip_meta, "duration_s_step": elapsed},
                )
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            err_msg = first_line(e)[:300]
            log.error(f"clip {n}: publish failed: {err_msg}")
            log.debug(traceback.format_exc())
            if emit:
                elapsed = round(time.monotonic() - step_t0, 1)
                emit(
                    "step_failed",
                    "publish",
                    f"Clip {n}: publish failed: {err_msg}",
                    metadata={**clip_meta, "duration_s_step": elapsed, "error": err_msg},
                    level="ERROR",
                )
            job.state.mark(f"clip_{n}.publish", status="failed", error=str(e)[:500])
            status, error = "failed at publish", first_line(e)[:200]
            store(n, _clip_result_record(job, item, s, status=status, error=error))
            save_results()
            if _is_upload_limit_error(e):
                log.warning(
                    f"YouTube upload limit reached - stopping remaining uploads "
                    f"(resume later with --upload {job.video_id})"
                )
                for rem in items[idx + 1:]:
                    pipe.done += WEIGHTS["publish"]
                    if emit:
                        rem_meta = {"clip_index": rem["index"], "clip_title": rem.get("title")}
                        emit(
                            "step_skipped",
                            "publish",
                            f"Clip {rem['index']}: publish skipped (upload limit reached)",
                            metadata=rem_meta,
                        )
                    store(rem["index"], _clip_result_record(job, rem, s, status="skipped (upload limit)"))
                save_results()
                break
            continue
        store(n, _clip_result_record(job, item, s, status=status, error=error))
        save_results()


def _load_rendered_clips(job: Job) -> list[dict]:
    """Load clips in `job.folder` that have a rendered `final.mp4` ready to upload."""
    planned = job.clips()
    if planned:
        ready = [c for c in planned if (job.clip_dir(c["index"]) / "final.mp4").exists()]
        skipped = [c["index"] for c in planned if not (job.clip_dir(c["index"]) / "final.mp4").exists()]
        if skipped:
            log.info(f"skipping unrendered clip(s) without final.mp4: {skipped}")
    else:
        ready = []
        clip_dirs = sorted(
            (p for p in job.folder.glob("clip_*") if p.is_dir() and p.name[5:].isdigit()),
            key=lambda p: int(p.name[5:]),
        )
        for cdir in clip_dirs:
            if not (cdir / "final.mp4").exists():
                continue
            idx = int(cdir.name[5:])
            meta = job.clip_meta(idx)
            ready.append({
                "index": idx,
                "title": meta.get("title") or f"Clip {idx}",
                "start": meta.get("start", 0),
                "end": meta.get("end", 0),
                "picked_by": meta.get("picked_by"),
            })
    if not ready:
        raise SystemExit(f"No rendered clips (final.mp4) found in {job.folder}")
    return ready


def _run_upload_only(
    job: Job,
    s,
    timings: dict[str, float],
    results: list[dict],
    save_results,
) -> None:
    """Upload already-rendered clips in `job.folder` without re-running earlier steps."""
    clips = _load_rendered_clips(job)
    total_clips = len(clips)
    log.info(f"upload-only mode: uploading {total_clips} rendered clip(s) from {job.folder}")
    with Pipeline(console, max(1, total_clips * WEIGHTS["publish"])) as pipe:
        job.pipe = pipe
        items = [clip | {"progress_total": total_clips} for clip in clips]
        _publish_clips(job, items, s, pipe, timings, results, save_results)


def _run_pipeline(
    job: Job,
    s,
    timings: dict[str, float],
    results: list[dict],
    save_results,
    on_event=None,
) -> None:
    """Execute ingest, highlight, per-clip rendering, and final upload step."""
    def _emit(event_type: str, step: str, message: str = "", progress: int | None = None, metadata: dict | None = None, level: str = "INFO") -> None:
        if on_event is None:
            return
        try:
            on_event(event_type, step, message, progress, metadata, level)
        except Exception:
            pass

    with Pipeline(console, total_weight(s.clips, s.upload)) as pipe:
        job.pipe = pipe
        _emit("step_started", "initializing", "Initializing pipeline and reading input video details")
        _emit("step_started", "ingest", "Starting video ingest")
        try:
            _timed(timings, "ingest", ingest.run, job)
            _emit("step_completed", "ingest", f"Ingest completed in {timings.get('ingest', 0):.1f}s")
        except Exception as exc:
            _emit("step_failed", "ingest", f"Ingest failed: {exc}", level="ERROR")
            raise

        info = getattr(job, "info", None) or {}
        init_meta = {
            "video_url": getattr(job, "url", None),
            "video_title": info.get("title") or getattr(job, "title", None),
            "channel": info.get("channel") or info.get("uploader"),
            "duration_min": round(float(info["duration"]) / 60.0, 1) if info.get("duration") else None,
            "clips_requested": s.clips,
            "clip_min_s": getattr(s, "min_len", None),
            "clip_max_s": getattr(s, "max_len", None),
            "layout": getattr(s, "layout", None),
            "upload_enabled": bool(s.upload),
        }
        _emit("step_completed", "initializing", "Pipeline initialized", metadata=init_meta)
        ingest_summary_table(job, s)

        _emit("step_started", "highlight", "Detecting highlights")
        try:
            clips = _timed(timings, "highlight", highlight.run, job)
        except Exception as exc:
            _emit("step_failed", "highlight", f"Highlight detection failed: {exc}", level="ERROR")
            raise
        if not clips:
            message = "No clips were selected: no usable highlights matched the configured clip length."
            _emit("step_failed", "highlight", message, level="ERROR")
            log.error(message)
            console.print(f"[red]{message}[/]")
            save_results()
            sys.exit(2)
        _emit("step_completed", "highlight", f"Selected {len(clips)} highlight(s)", metadata={"clips_found": len(clips)})

        total_clips = len(clips)
        clip_limit = clips_to_download()
        if clip_limit is not None:
            clips = clips[:clip_limit]
            log.info(f"processing first {len(clips)} clip(s) (CLIPS_TO_DOWNLOAD={clip_limit})")
        pipe.set_total(total_weight(len(clips), s.upload))

        ready_to_upload: list[dict] = []
        result_indices: dict[int, int] = {}
        _emit("step_started", "fetch", f"Processing {len(clips)} clip(s)")
        for idx, clip in enumerate(clips):
            item = clip | {"progress_total": total_clips}
            rec = _process_clip(job, item, s, pipe, timings, emit=_emit)
            result_indices[clip["index"]] = len(results)
            results.append(rec)
            if rec["status"] == "rendered (pending upload)":
                ready_to_upload.append(item)
            save_results()
            pct = int(((idx + 1) / len(clips)) * 100) if clips else 100
            _emit("progress", "render", f"Processed clip {idx + 1}/{len(clips)}", progress=pct)

        for clip_stage in ("fetch", "transcribe", "frame", "render"):
            _emit("step_completed", clip_stage, f"{clip_stage.capitalize()} completed in {timings.get(clip_stage, 0):.1f}s")

        if s.upload and ready_to_upload:
            _emit("step_started", "publish", f"Uploading {len(ready_to_upload)} clip(s) to YouTube")
            log.info(f"final step: uploading {len(ready_to_upload)} rendered clip(s) to YouTube")
            try:
                _publish_clips(job, ready_to_upload, s, pipe, timings, results, save_results, result_indices, emit=_emit)
                _emit("step_completed", "publish", f"Published {len(ready_to_upload)} clip(s) to YouTube")
            except Exception as exc:
                _emit("step_failed", "publish", f"YouTube publishing failed: {exc}", level="ERROR")
                raise
        elif not s.upload:
            _emit("step_skipped", "publish", "YouTube publishing skipped (upload disabled)")


def main() -> None:
    """CLI entrypoint for the YouTube Clipper pipeline."""
    s = load_settings()
    log_file = logs.setup_logging(s.logs, s.verbose)
    if s.insecure:
        net.enable_insecure()
        log.warning("SSL certificate checks are OFF (--insecure)")
    if not s.upload_video:
        ffmpeg.check_installed()

    url, vid, account, niche_pick = resolve_input(s)
    s.yt_account = account
    job_folder = _resolve_upload_folder(s.upload_video, s.out)[0] if s.upload_video else (s.out / vid)
    banner(s, vid, account, log_file, niche_pick=niche_pick, job_folder=job_folder)

    job = Job(settings=s, url=url, video_id=vid, folder=job_folder)
    if s.force:
        if s.upload_video:
            for key in [k for k in job.state.data if k.endswith(".publish")]:
                job.state.clear(prefix=key)
        else:
            job.state.clear()
    vlog = logs.add_file_log(job.path("run.log"))
    log.info(f"run started for {vid} (settings: {s.model_dump_json(exclude={'subtitles'})})")
    if niche_pick and not s.upload_video:
        job.save(niche_pick, "niche_pick.json")
        log.info(
            f"niche selected: '{niche_pick['title']}' ({vid}) | {niche_pick['view_count']:,} views | "
            f"saved {job.path('niche_pick.json')}"
        )
    started = time.time()
    timings: dict[str, float] = defaultdict(float)
    results: list[dict] = []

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

    try:
        if s.upload_video:
            _run_upload_only(job, s, timings, results, save_results)
        else:
            _run_pipeline(job, s, timings, results, save_results)
    except KeyboardInterrupt:
        log.warning("stopped by user - run the same command again to resume")
        sys.exit(130)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        log.error(f"run failed: {e}")
        log.debug(traceback.format_exc())
        console.print(f"[red]Failed - see log: {log_file}[/]")
        sys.exit(1)
    finally:
        logs.remove_handler(vlog)

    save_results()
    summary(job, results, timings, started)
    ok = sum(r["status"].startswith("ok") for r in results)
    log.info(f"finished: {ok}/{len(results)} clips ok")
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
