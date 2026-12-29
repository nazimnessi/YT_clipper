"""Settings: built-in defaults  <  config.yaml  <  command-line arguments.  API keys come from .env."""
from __future__ import annotations

import argparse
import math
import os
from pathlib import Path
from typing import Literal, Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field, field_validator, model_validator


def parse_timestamp(value) -> float:
    """Parse seconds, MM:SS, or HH:MM:SS into seconds."""
    if isinstance(value, (int, float)):
        seconds = float(value)
    else:
        parts = str(value).strip().split(":")
        if len(parts) == 1:
            seconds = float(parts[0])
        elif len(parts) in (2, 3):
            try:
                numbers = [float(part) for part in parts]
            except ValueError as exc:
                raise ValueError(f"invalid timestamp: {value!r}") from exc
            if any(part < 0 for part in numbers) or any(part >= 60 for part in numbers[1:]):
                raise ValueError(f"invalid timestamp: {value!r}")
            seconds = sum(part * 60 ** (len(numbers) - index - 1)
                          for index, part in enumerate(numbers))
        else:
            raise ValueError(f"invalid timestamp: {value!r}")
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("timestamp must be a finite non-negative value")
    return seconds


class SubtitleStyle(BaseModel):
    """Styling options for generated ASS karaoke subtitles."""

    font: str = "Arial"
    font_size: int = 80
    words_per_line: int = 3
    uppercase: bool = True
    text_color: str = "&H00FFFFFF"        # ASS colour, &HAABBGGRR -> white
    highlight_color: str = "&H0000FFFF"   # yellow
    outline: int = 6


class Settings(BaseModel):
    """Validated runtime settings for the clipper pipeline."""

    # input
    url: Optional[str] = None
    input_video: Optional[Path] = None
    excel: Path = Path("input_video.xlsx")
    yt_account: Optional[str] = None       # read from Excel, for reference only
    niche: Optional[str] = None
    niche_days: int = Field(7, ge=1, le=365)
    niche_language: str = "en"

    # clips
    clips: int = Field(3, ge=1, le=10)
    all_clips: bool = False
    min_sec: float = Field(20, ge=5)
    max_sec: float = Field(59, le=180)
    layout: Literal["auto", "single", "stacked", "wide"] = "auto"
    pad_sec: float = 3.0                   # extra seconds downloaded around each clip
    split_start: Optional[float] = None
    split_end: Optional[float] = None
    split_duration: Literal[30, 60] = 60

    # AI
    ai: Literal["auto", "claude", "gemini", "groq", "heuristic"] = "auto"
    ai_model_hierarchy: list[str] = Field(default_factory=lambda: [
        "claude:claude-fable-5-2",
        "gemini:gemini-4-carbon",
        "claude:claude-opus-5-5",
        "groq:openai/gpt-oss-120b",
        "gemini:gemini-4-argon",
        "groq:moonshotai/kimi-k2-instruct-0905",
        "claude:claude-sonnet-5-5",
        "gemini:gemini-3.8-flash",
        "groq:qwen/qwen3.8-27b",
        "gemini:gemini-3.6-flash",
        "groq:llama-3.3-70b-versatile",
        "claude:claude-haiku-5-5",
        "gemini:gemini-3.5-flash-lite",
    ])

    # transcription
    whisper_model: str = "small"
    whisper_device: Literal["auto", "cpu", "cuda"] = "auto"
    language: Optional[str] = None         # e.g. "en", "hi"; None = auto

    # render
    hook_title: bool = True
    hook_seconds: float = 2.5
    loudnorm: bool = True
    crf: int = 20
    subtitles: SubtitleStyle = SubtitleStyle()

    # upload (OFF by default)
    upload: bool = False
    upload_video: Optional[str] = None
    privacy: Literal["private", "unlisted", "public"] = "public"
    category_id: str = "22"
    client_secret: Path = Path("client_secret.json")
    token: Path = Path("token.json")

    # misc
    out: Path = Path("data")
    logs: Path = Path("logs")
    models_dir: Path = Path("models")
    cookies_from_browser: Optional[str] = None   # chrome | edge | firefox ... (helps with YouTube bot checks)
    force: bool = False
    insecure: bool = False
    verbose: bool = False

    # standalone module runs
    video: Optional[str] = None
    clip: Optional[int] = None

    @model_validator(mode="after")
    def _check(self):
        if self.max_sec <= self.min_sec:
            raise ValueError(f"max_sec ({self.max_sec}) must be greater than min_sec ({self.min_sec})")
        if (self.split_start is None) != (self.split_end is None):
            raise ValueError("split_start and split_end must be provided together")
        if self.split_start is not None and self.split_end <= self.split_start:
            raise ValueError("split_end must be greater than split_start")
        if self.upload_video and self.url:
            raise ValueError("cannot combine --url with --upload <video_id>")
        return self

    @field_validator("split_start", "split_end", mode="before")
    @classmethod
    def _parse_split_timestamp(cls, value):
        return None if value is None else parse_timestamp(value)

    @field_validator("ai_model_hierarchy")
    @classmethod
    def _check_ai_model_hierarchy(cls, models):
        providers = {"claude", "gemini", "groq"}
        for entry in models:
            provider, separator, model = entry.partition(":")
            if not separator or provider not in providers or not model.strip():
                raise ValueError(f"invalid AI model hierarchy entry: {entry!r}")
        return models


def build_parser(standalone: bool = False) -> argparse.ArgumentParser:
    """Build CLI argument parser with suppressed defaults so config.yaml values stand unless overridden."""
    suppress = argparse.SUPPRESS  # only arguments actually given override config.yaml
    p = argparse.ArgumentParser(
        description="YouTube clipper: long video -> vertical Shorts with subtitles.",
        argument_default=suppress,
    )
    p.add_argument("--url", help="YouTube video URL")
    p.add_argument("--input", dest="input_video", type=Path, help="local video file path (e.g. input/video.mp4)")
    p.add_argument("--excel", type=Path, help="input Excel (default input_video.xlsx)")
    p.add_argument("--niche", help="YouTube niche/topic to auto-pick the top recent video")
    p.add_argument("--niche-days", dest="niche_days", type=int,
                   help="lookback window in days for niche search (default 7)")
    p.add_argument("--niche-language", dest="niche_language",
                   help="language filter for niche search (default en)")
    p.add_argument("--config", type=Path, default=Path("config.yaml"), help="settings file")
    p.add_argument("--clips", type=int, help="number of clips to make (default 3)")
    p.add_argument("--all-clips", dest="all_clips", action="store_true",
                   help="turn the full video (excluding intro) into clips")
    p.add_argument("--min-sec", dest="min_sec", type=float, help="min clip length (default 20)")
    p.add_argument("--max-sec", dest="max_sec", type=float, help="max clip length (default 59)")
    p.add_argument("--split-start", type=parse_timestamp, help="split range start (seconds, MM:SS, or HH:MM:SS)")
    p.add_argument("--split-end", type=parse_timestamp, help="split range end (seconds, MM:SS, or HH:MM:SS)")
    p.add_argument("--split-duration", type=int, choices=[30, 60], help="target split length: 30 or 60 seconds")
    p.add_argument("--layout", choices=["auto", "single", "stacked", "wide"], help="framing (default auto)")
    p.add_argument("--ai", choices=["auto", "claude", "gemini", "groq", "heuristic"],
                   help="highlight AI (default auto)")
    p.add_argument("--whisper-model", dest="whisper_model", help="tiny|base|small|medium|large-v3")
    p.add_argument("--whisper-device", dest="whisper_device", choices=["auto", "cpu", "cuda"])
    p.add_argument("--language", help="spoken language code, e.g. en, hi (default auto)")
    p.add_argument(
        "--upload",
        nargs="?",
        const=True,
        help="upload clips to YouTube, or pass a video ID / data folder to upload already-rendered clips",
    )
    p.add_argument("--privacy", choices=["private", "unlisted", "public"], help="upload privacy")
    p.add_argument("--out", type=Path, help="output folder (default data/)")
    p.add_argument("--cookies-from-browser", dest="cookies_from_browser",
                   help="use this browser's YouTube login for yt-dlp (chrome, edge, firefox)")
    p.add_argument("--force", action="store_true", help="redo all steps (ignore saved progress)")
    p.add_argument("--insecure", action="store_true", help="skip SSL certificate checks")
    p.add_argument("--verbose", action="store_true", help="debug logs in console")
    if standalone:
        p.add_argument("--video", required=True, help="video id (folder in data/) to run this step on")
        p.add_argument("--clip", type=int, help="only this clip number")
    return p


def _flatten_yaml(d: dict) -> dict:
    """config.yaml is grouped into sections for readability; Settings is flat (except 'subtitles')."""
    flat = {}
    for k, v in (d or {}).items():
        if isinstance(v, dict) and k != "subtitles":
            flat.update(v)
        else:
            flat[k] = v
    return flat


def _apply_env_overrides(data: dict, args: dict) -> None:
    """Apply supported `.env` overrides onto `data` before CLI args take precedence."""
    env_niche = os.getenv("NICHE", "").strip()
    if env_niche:
        data["niche"] = env_niche

    env_days = os.getenv("NICHE_DAYS", "").strip()
    if env_days:
        try:
            data["niche_days"] = int(env_days)
        except ValueError as exc:
            raise ValueError("NICHE_DAYS must be a positive integer") from exc

    env_lang = os.getenv("NICHE_LANGUAGE", "").strip()
    if env_lang:
        data["niche_language"] = env_lang

    clips_env = os.getenv("CLIPS_TO_DOWNLOAD", "All").strip().lower()
    if clips_env == "all" and "clips" not in args and "split_start" not in args and "all_clips" not in data:
        data["all_clips"] = True


def load_settings(argv=None, standalone: bool = False) -> Settings:
    """Load settings from defaults, `config.yaml`, `.env`, and CLI arguments."""
    load_dotenv()
    args = vars(build_parser(standalone).parse_args(argv))
    cfg_path = Path(args.pop("config", "config.yaml"))
    data: dict = {}
    if cfg_path.exists():
        data = _flatten_yaml(yaml.safe_load(cfg_path.read_text(encoding="utf-8")))
    data = {k: v for k, v in data.items() if v is not None}

    _apply_env_overrides(data, args)

    data.update(args)
    raw_upload = data.get("upload")
    if isinstance(raw_upload, str):
        target = raw_upload.strip()
        data["upload"] = True
        if target:
            data["upload_video"] = target
    elif raw_upload is not None:
        data["upload"] = bool(raw_upload)

    if "clips" in args and "all_clips" not in args:
        data["all_clips"] = False
    if isinstance(data.get("niche"), str):
        data["niche"] = data["niche"].strip() or None
    if not os.getenv("NICHE_LANGUAGE", "").strip() and "niche_language" not in args and data.get("language"):
        data["niche_language"] = str(data["language"]).strip()
    return Settings(**data)
