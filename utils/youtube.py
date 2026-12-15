"""YouTube helpers: yt-dlp (info, captions, section download) and Data API upload (OAuth)."""
from __future__ import annotations

import json
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from utils import net

DEFAULT_MIN_NICHE_DURATION = 180
DEFAULT_SEARCH_LIMIT = 40
DEFAULT_MAX_INSPECT = 15
FLAT_DATE_BUFFER_SEC = 3 * 86400
ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|live/|embed/)([\w-]{11})")


def video_id(url: str) -> str:
    """Extract an 11-character YouTube video ID from a URL or bare ID."""
    match = ID_RE.search(url or "")
    if match:
        return match.group(1)
    if re.fullmatch(r"[\w-]{11}", url or ""):
        return url
    raise ValueError(f"Could not find a YouTube video id in: {url!r}")


def watch_url(vid: str) -> str:
    """Return the canonical YouTube watch URL for `vid`."""
    return f"https://www.youtube.com/watch?v={vid}"


# ---------------------------------------------------------------- yt-dlp
class _YdlLogger:
    def __init__(self, log):
        self.log = log

    def debug(self, msg: str) -> None:
        self.log.debug(f"yt-dlp: {msg}")

    info = debug

    def warning(self, msg: str) -> None:
        self.log.warning(f"yt-dlp: {msg}")

    def error(self, msg: str) -> None:
        self.log.error(f"yt-dlp: {msg}")


def _base_opts(s, log) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": False,
        "noprogress": True,
        "logger": _YdlLogger(log),
        "nocheckcertificate": net.insecure(),
        "retries": 5,
        "fragment_retries": 5,
    }
    if s.cookies_from_browser:
        opts["cookiesfrombrowser"] = (s.cookies_from_browser,)
    return opts


def extract_info(url: str, s, log, comments: bool = True) -> dict:
    """Fetch sanitized YouTube metadata via yt-dlp without downloading media."""
    import yt_dlp

    opts = _base_opts(s, log) | {"skip_download": True}
    if comments:
        opts["getcomments"] = True
        opts["extractor_args"] = {
            "youtube": {"max_comments": ["100", "100", "0", "0"], "comment_sort": ["top"]}
        }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.sanitize_info(ydl.extract_info(url, download=False))


def processed_video_ids(out_dir: Path | None) -> set[str]:
    """Return video IDs under `out_dir` that have already been processed or uploaded."""
    if not out_dir or not Path(out_dir).exists():
        return set()
    ids: set[str] = set()
    for folder in Path(out_dir).iterdir():
        if not folder.is_dir():
            continue
        if (
            (folder / "results.json").exists()
            or any(folder.glob("clip_*/final.mp4"))
            or any(folder.glob("clip_*/upload.json"))
        ):
            ids.add(folder.name)
            continue
        state_file = folder / "state.json"
        if state_file.exists():
            try:
                state = json.loads(state_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if any(isinstance(v, dict) and v.get("status") == "done" for v in state.values()):
                ids.add(folder.name)
    return ids


def _parse_upload_date(info: dict) -> date | None:
    raw = str(info.get("upload_date") or "").strip()
    if len(raw) == 8 and raw.isdigit():
        try:
            return datetime.strptime(raw, "%Y%m%d").date()
        except ValueError:
            pass
    for key in ("timestamp", "release_timestamp"):
        ts = info.get(key)
        if isinstance(ts, (int, float)) and ts > 0:
            return datetime.fromtimestamp(ts, tz=timezone.utc).date()
    return None


def _lang_code_matches(code: str | None, target: str) -> bool:
    c = (code or "").strip().lower()
    return bool(c) and (c == target or c.startswith(f"{target}-") or c.startswith(f"{target}_"))


def _matches_language(info: dict, target_lang: str) -> tuple[bool, str | None]:
    target = (target_lang or "").strip().lower()
    if not target or target == "any":
        return True, info.get("language")
    lang = info.get("language")
    if lang:
        return _lang_code_matches(lang, target), lang
    for key in ("automatic_captions", "subtitles"):
        tracks = info.get(key) or {}
        if any(k.lower() == f"{target}-orig" for k in tracks):
            return True, target
    for fmt in info.get("formats") or []:
        if fmt.get("acodec") not in (None, "none") and _lang_code_matches(fmt.get("language"), target):
            return True, fmt.get("language")
    return False, None


def search_niche(query: str, s, log, limit: int = 40) -> list[dict]:
    """Run a fast flat YouTube search via yt-dlp for `query`."""
    import yt_dlp
    o = _base_opts(s, log) | {
        "skip_download": True,
        "extract_flat": "in_playlist",
        "extractor_args": {"youtubetab": {"approximate_date": ["1"]}},
    }
    with yt_dlp.YoutubeDL(o) as ydl:
        res = ydl.extract_info(f"ytsearch{limit}:{query}", download=False) or {}
    return [e for e in (res.get("entries") or []) if isinstance(e, dict)]


def _collect_flat_candidates(entries: list[dict], seen_ids: set[str], cutoff_ts: float,
                             min_duration: int, skips: Counter) -> list[dict]:
    candidates = []
    seen_in_search: set[str] = set()
    for entry in entries:
        vid = entry.get("id")
        if not vid or vid in seen_in_search:
            continue
        seen_in_search.add(vid)
        if vid in seen_ids:
            skips["already_processed"] += 1
            continue
        if "/shorts/" in (entry.get("url") or ""):
            skips["shorts"] += 1
            continue
        if entry.get("live_status") in ("is_live", "is_upcoming"):
            skips["live"] += 1
            continue
        dur = entry.get("duration")
        if dur is not None and dur < min_duration:
            skips["too_short"] += 1
            continue
        ts = entry.get("timestamp")
        if isinstance(ts, (int, float)) and ts < cutoff_ts - FLAT_DATE_BUFFER_SEC:
            skips["too_old"] += 1
            continue
        candidates.append(entry)
    candidates.sort(key=lambda e: e.get("view_count") or 0, reverse=True)
    return candidates


def _verify_niche_candidate(
    cand: dict,
    s,
    log,
    cutoff_date: date,
    min_duration: int,
    target_lang: str,
    skips: Counter,
) -> dict | None:
    vid = cand["id"]
    try:
        full = extract_info(watch_url(vid), s, log, comments=False)
    except Exception as exc:  # noqa: BLE001 - skip unavailable candidates
        skips["unavailable"] += 1
        log.debug(f"niche candidate {vid} skipped (extract error): {str(exc)[:120]}")
        return None
    if full.get("live_status") in ("is_live", "is_upcoming"):
        skips["live"] += 1
        return None
    dur = full.get("duration") or 0
    if dur < min_duration:
        skips["too_short"] += 1
        return None
    up_date = _parse_upload_date(full)
    if not up_date or up_date < cutoff_date:
        skips["too_old"] += 1
        return None
    lang_ok, matched_lang = _matches_language(full, target_lang)
    if not lang_ok:
        skips["wrong_language"] += 1
        return None

    return {
        "id": vid,
        "url": watch_url(vid),
        "title": full.get("title") or cand.get("title") or vid,
        "channel": full.get("channel") or full.get("uploader") or cand.get("channel") or "Unknown",
        "view_count": int(full.get("view_count") or cand.get("view_count") or 0),
        "duration": int(dur),
        "upload_date": up_date.strftime("%Y-%m-%d"),
        "language": matched_lang or target_lang,
    }


def _inspect_niche_candidates(
    candidates: list[dict],
    s,
    log,
    cutoff_date: date,
    min_duration: int,
    target_lang: str,
    max_inspect: int,
    skips: Counter,
) -> dict | None:
    for inspected, cand in enumerate(candidates[:max_inspect], 1):
        match = _verify_niche_candidate(cand, s, log, cutoff_date, min_duration, target_lang, skips)
        if match:
            return match | {"inspected": inspected}
    return None


def find_top_niche_video(
    niche: str,
    s,
    log,
    out_dir: Path | None = None,
    min_duration: int = DEFAULT_MIN_NICHE_DURATION,
    search_limit: int = DEFAULT_SEARCH_LIMIT,
    max_inspect: int = DEFAULT_MAX_INSPECT,
) -> dict:
    """Find the most-viewed recent long-form video in `niche` not yet in `out_dir`."""
    query = (niche or "").strip()
    if not query:
        raise ValueError("Niche query must not be empty")
    days = getattr(s, "niche_days", 7)
    target_lang = getattr(s, "niche_language", "en")
    out_root = out_dir if out_dir is not None else getattr(s, "out", None)
    seen_ids = processed_video_ids(out_root)

    today = datetime.now(timezone.utc).date()
    cutoff_date = today - timedelta(days=days)
    cutoff_ts = datetime.combine(cutoff_date, datetime.min.time(), tzinfo=timezone.utc).timestamp()

    log.info(f"niche search: query={query!r}, window=last {days}d (since {cutoff_date}), "
             f"lang={target_lang}, min_duration={min_duration}s")
    skips: Counter[str] = Counter()
    checked_ids = set(seen_ids)
    match = None
    for search_query in (query, f"{query} this week"):
        if search_query != query:
            log.info(f"niche search: no match from base query; retrying with {search_query!r}")
        entries = search_niche(search_query, s, log, limit=search_limit)
        candidates = _collect_flat_candidates(entries, checked_ids, cutoff_ts, min_duration, skips)
        checked_ids.update(e.get("id") for e in entries if e.get("id"))
        if candidates:
            match = _inspect_niche_candidates(
                candidates, s, log, cutoff_date, min_duration, target_lang, max_inspect, skips
            )
            if match:
                break

    if match:
        inspected = match.pop("inspected")
        log.info(f"niche found: '{match['title']}' ({match['id']}) by {match['channel']} | "
                 f"{match['view_count']:,} views | uploaded {match['upload_date']} | "
                 f"{match['duration']}s | lang={match['language']} | {match['url']}")
        if skips:
            log.info(f"niche filter summary: inspected={inspected}, skipped={dict(skips)}")
        return match | {
            "niche": query,
            "niche_days": days,
            "niche_language": target_lang,
            "skipped": dict(skips),
        }

    log.error(f"niche search failed for {query!r}: skipped={dict(skips)}")
    raise RuntimeError(
        f"No eligible unseen YouTube video found for niche {query!r} "
        f"(last {days} days, lang={target_lang}, duration>={min_duration}s; skipped={dict(skips)})."
    )


def fetch_captions(info: dict, s, log) -> tuple[list[dict], str | None]:
    """Return ([{start,end,text}], lang) from YouTube captions (manual first, then auto)."""
    import yt_dlp
    lang = s.language or info.get("language") or "en"
    for kind in ("subtitles", "automatic_captions"):
        tracks = info.get(kind) or {}
        keys = [k for k in (lang, f"{lang}-orig") if k in tracks]
        keys += [k for k in tracks if k.split("-")[0] == lang and k not in keys]
        if not keys and kind == "subtitles" and not s.language and len(tracks) == 1:
            keys = list(tracks)  # only one manual track: use it
        for k in keys:
            fmt = next((f for f in tracks[k] if f.get("ext") == "json3"), None)
            if not fmt:
                continue
            with yt_dlp.YoutubeDL(_base_opts(s, log)) as ydl:
                raw = ydl.urlopen(fmt["url"]).read().decode("utf-8", "replace")
            segs = parse_json3(json.loads(raw))
            if segs:
                log.info(f"captions: {kind.replace('_', ' ')} '{k}' ({len(segs)} lines)")
                return segs, k.split("-")[0]
    return [], None


def parse_json3(data: dict) -> list[dict]:
    """Convert YouTube json3 caption events into non-overlapping {start, end, text} lines."""
    out = []
    for ev in data.get("events", []):
        if "segs" not in ev or "tStartMs" not in ev:
            continue
        text = "".join(sg.get("utf8", "") for sg in ev["segs"]).replace("\n", " ").strip()
        if not text:
            continue
        st = ev["tStartMs"] / 1000
        out.append({"start": round(st, 2), "end": round(st + ev.get("dDurationMs", 0) / 1000, 2), "text": text})
    # auto-captions overlap (rolling lines): end each line at the next line's start
    for a, b in zip(out, out[1:]):
        if a["end"] > b["start"]:
            a["end"] = b["start"]
    return out


def _hook(step):
    def hook(d):
        if d.get("status") != "downloading" or step is None:
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        got = d.get("downloaded_bytes") or 0
        name = Path(d.get("filename", "")).suffix
        if total:
            step.fraction(got / total, label=f"{got / 1e6:.1f}/{total / 1e6:.1f} MB {name}")
        else:
            step.update(label=f"{got / 1e6:.1f} MB {name}")
    return hook


def download_section(url: str, start: float, end: float, out: Path, s, log, step=None) -> Path:
    """Download only [start, end] seconds of the video to `out` (.mp4)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func
    out.parent.mkdir(parents=True, exist_ok=True)
    o = _base_opts(s, log) | {
        "format": "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(out.with_suffix("")) + ".%(ext)s",
        "download_ranges": download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": True,
        "progress_hooks": [_hook(step)],
        "overwrites": True,
    }
    with yt_dlp.YoutubeDL(o) as ydl:
        ydl.download([url])
    if not out.exists():
        cand = sorted(out.parent.glob(out.stem + ".*"))
        cand = [c for c in cand if c.suffix not in (".part", ".ytdl", ".json")]
        if not cand:
            raise RuntimeError("download finished but no output file was found")
        cand[0].rename(out)
    return out


def download_audio(url: str, out_dir: Path, s, log, step=None) -> Path:
    """Download best audio-only track into `out_dir` for Whisper fallback."""
    import yt_dlp
    out_dir.mkdir(parents=True, exist_ok=True)
    opts = _base_opts(s, log) | {
        "format": "ba[ext=m4a]/ba/b",
        "outtmpl": str(out_dir / "audio.%(ext)s"),
        "progress_hooks": [_hook(step)],
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        return Path(ydl.prepare_filename(info))


# ---------------------------------------------------------------- upload (YouTube Data API)
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def _service(s):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if Path(s.token).exists():
        creds = Credentials.from_authorized_user_file(str(s.token), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not Path(s.client_secret).exists():
                raise SystemExit(f"{s.client_secret} not found - needed for upload (see README 'Upload setup')")
            flow = InstalledAppFlow.from_client_secrets_file(str(s.client_secret), SCOPES)
            creds = flow.run_local_server(port=0)
        Path(s.token).write_text(creds.to_json(), encoding="utf-8")
    http = net.google_http()
    if http is not None:
        from google_auth_httplib2 import AuthorizedHttp
        return build("youtube", "v3", http=AuthorizedHttp(creds, http=http))
    return build("youtube", "v3", credentials=creds)


def upload(path: Path, title: str, description: str, tags: list[str], s, step=None) -> str:
    """Upload a rendered Shorts MP4 to YouTube and return its Shorts URL."""
    from googleapiclient.http import MediaFileUpload
    yt = _service(s)
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags[:30],
            "categoryId": s.category_id,
        },
        "status": {"privacyStatus": s.privacy, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(path), mimetype="video/mp4", chunksize=4 * 1024 * 1024, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status and step:
            step.fraction(status.progress(), label=f"{status.progress() * 100:.0f}%")
    return f"https://youtube.com/shorts/{resp['id']}"
