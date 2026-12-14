import json
import logging
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from main import resolve_input
from utils.config import load_settings
from utils.youtube import find_top_niche_video, processed_video_ids


def _days_ago_yyyymmdd(days: int) -> str:
    return (datetime.now(timezone.utc).date() - timedelta(days=days)).strftime("%Y%m%d")


def _days_ago_ts(days: int) -> float:
    return (datetime.now(timezone.utc) - timedelta(days=days)).timestamp()


class NicheConfigTests(unittest.TestCase):
    def test_niche_env_and_cli_precedence(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("input:\n  niche_days: 7\n", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict(
                "os.environ",
                {"NICHE": "AI agents", "NICHE_DAYS": "14", "NICHE_LANGUAGE": "en"},
                clear=True,
            ):
                s = load_settings(["--config", str(cfg)])
                self.assertEqual(s.niche, "AI agents")
                self.assertEqual(s.niche_days, 14)
                self.assertEqual(s.niche_language, "en")

                s_cli = load_settings(["--config", str(cfg), "--niche", "robotics", "--niche-days", "3",
                                       "--niche-language", "es"])
                self.assertEqual(s_cli.niche, "robotics")
                self.assertEqual(s_cli.niche_days, 3)
                self.assertEqual(s_cli.niche_language, "es")

    def test_empty_env_niche_is_none_and_language_fallback_applies(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("{}", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict("os.environ", {"NICHE": "   "}, clear=True):
                s = load_settings(["--config", str(cfg), "--language", "hi"])
                self.assertIsNone(s.niche)
                self.assertEqual(s.niche_language, "hi")

    def test_invalid_niche_days_env_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("{}", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict("os.environ", {"NICHE_DAYS": "abc"}, clear=True):
                with self.assertRaisesRegex(ValueError, "NICHE_DAYS"):
                    load_settings(["--config", str(cfg)])


class NicheDiscoveryTests(unittest.TestCase):
    def _settings(self, out_dir: Path, **kw):
        defaults = {"niche": "AI news", "niche_days": 7, "niche_language": "en", "out": out_dir,
                    "cookies_from_browser": None}
        defaults.update(kw)
        return SimpleNamespace(**defaults)

    def test_processed_video_ids_detects_completed_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "vidResults1").mkdir()
            (out / "vidResults1" / "results.json").write_text("{}", encoding="utf-8")

            (out / "vidState111").mkdir()
            (out / "vidState111" / "state.json").write_text(
                json.dumps({"ingest": {"status": "done"}}), encoding="utf-8"
            )

            (out / "vidFailed11").mkdir()
            (out / "vidFailed11" / "state.json").write_text(
                json.dumps({"ingest": {"status": "failed"}}), encoding="utf-8"
            )

            self.assertEqual(processed_video_ids(out), {"vidResults1", "vidState111"})

    def test_find_top_niche_video_ranks_views_filters_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            # Mark top-viewed candidate as already processed
            (out / "alreadySeen1").mkdir()
            (out / "alreadySeen1" / "results.json").write_text("{}", encoding="utf-8")

            flat_entries = [
                {"id": "alreadySeen1", "url": "https://www.youtube.com/watch?v=alreadySeen1",
                 "duration": 600, "view_count": 900_000, "timestamp": _days_ago_ts(1)},
                {"id": "shortClip11", "url": "https://www.youtube.com/shorts/shortClip11",
                 "duration": 45, "view_count": 800_000, "timestamp": _days_ago_ts(1)},
                {"id": "tooShort111", "url": "https://www.youtube.com/watch?v=tooShort111",
                 "duration": 120, "view_count": 700_000, "timestamp": _days_ago_ts(1)},
                {"id": "liveNow1111", "url": "https://www.youtube.com/watch?v=liveNow1111",
                 "duration": 3600, "view_count": 600_000, "live_status": "is_live", "timestamp": _days_ago_ts(0)},
                {"id": "hindiVid111", "url": "https://www.youtube.com/watch?v=hindiVid111",
                 "duration": 400, "view_count": 500_000, "timestamp": _days_ago_ts(2)},
                {"id": "oldVid11111", "url": "https://www.youtube.com/watch?v=oldVid11111",
                 "duration": 400, "view_count": 450_000, "timestamp": _days_ago_ts(2)},
                {"id": "winnerVid11", "url": "https://www.youtube.com/watch?v=winnerVid11",
                 "duration": 420, "view_count": 300_000, "timestamp": _days_ago_ts(2)},
                {"id": "lowerVid111", "url": "https://www.youtube.com/watch?v=lowerVid111",
                 "duration": 420, "view_count": 100_000, "timestamp": _days_ago_ts(2)},
            ]
            full_map = {
                "hindiVid111": {"id": "hindiVid111", "title": "Hindi", "channel": "CH", "duration": 400,
                                "upload_date": _days_ago_yyyymmdd(2), "view_count": 500_000, "language": "hi"},
                "oldVid11111": {"id": "oldVid11111", "title": "Old", "channel": "CO", "duration": 400,
                                "upload_date": _days_ago_yyyymmdd(15), "view_count": 450_000, "language": "en"},
                "winnerVid11": {"id": "winnerVid11", "title": "Top AI Breakdown", "channel": "AI Daily",
                                "duration": 420, "upload_date": _days_ago_yyyymmdd(2), "view_count": 305_000,
                                "language": "en-US"},
            }

            logger = logging.getLogger("test.niche")
            with patch("utils.youtube.search_niche", return_value=flat_entries), \
                 patch("utils.youtube.extract_info", side_effect=lambda u, *a, **kw: full_map[u.split("v=")[-1]]), \
                 self.assertLogs(logger, level="INFO") as cm:
                pick = find_top_niche_video("AI news", self._settings(out), logger, out_dir=out)

            self.assertEqual(pick["id"], "winnerVid11")
            self.assertEqual(pick["url"], "https://www.youtube.com/watch?v=winnerVid11")
            self.assertEqual(pick["view_count"], 305_000)
            self.assertEqual(pick["language"], "en-US")
            self.assertTrue(any("niche found:" in line and "winnerVid11" in line for line in cm.output))

    def test_find_top_niche_video_falls_back_to_this_week_and_orig_caption_lang(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            calls = []

            def fake_search(q, *a, **kw):
                calls.append(q)
                if q == "coding":
                    return [{"id": "oldOne11111", "duration": 500, "view_count": 1000, "timestamp": _days_ago_ts(20)}]
                return [{"id": "freshOne111", "duration": 300, "view_count": 2000, "timestamp": _days_ago_ts(1)}]

            fresh_full = {
                "id": "freshOne111",
                "title": "Fresh Coding Video",
                "channel": "Dev",
                "duration": 300,
                "upload_date": _days_ago_yyyymmdd(1),
                "view_count": 2500,
                "language": None,
                "automatic_captions": {"en-orig": []},
            }
            logger = logging.getLogger("test.niche.fallback")
            with patch("utils.youtube.search_niche", side_effect=fake_search), \
                 patch("utils.youtube.extract_info", return_value=fresh_full):
                pick = find_top_niche_video("coding", self._settings(out, niche="coding"), logger, out_dir=out)

            self.assertEqual(calls, ["coding", "coding this week"])
            self.assertEqual(pick["id"], "freshOne111")

    def test_find_top_niche_video_raises_when_none_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            logger = logging.getLogger("test.niche.empty")
            with patch("utils.youtube.search_niche", return_value=[]):
                with self.assertRaisesRegex(RuntimeError, "No eligible unseen YouTube video"):
                    find_top_niche_video("obscure topic", self._settings(out), logger, out_dir=out)


class ResolveInputNicheTests(unittest.TestCase):
    def test_resolve_input_uses_niche_when_url_absent(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = SimpleNamespace(
                url=None,
                excel=Path(tmp) / "missing.xlsx",
                yt_account=None,
                niche="AI news",
                niche_days=7,
                niche_language="en",
                out=Path(tmp),
            )
            fake_pick = {"id": "abcDEF12345", "url": "https://www.youtube.com/watch?v=abcDEF12345",
                         "title": "Top Video", "channel": "Chan", "view_count": 1000, "niche": "AI news"}
            with patch("main.find_top_niche_video", return_value=fake_pick) as mock_pick:
                url, vid, account, pick = resolve_input(s)
            mock_pick.assert_called_once()
            self.assertEqual(vid, "abcDEF12345")
            self.assertEqual(url, fake_pick["url"])
            self.assertIsNone(account)
            self.assertEqual(pick, fake_pick)

    def test_resolve_input_prefers_explicit_url_over_niche(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = SimpleNamespace(
                url="https://youtu.be/k8W0Eb7sKss",
                excel=Path(tmp) / "missing.xlsx",
                yt_account=None,
                niche="AI news",
                out=Path(tmp),
            )
            with patch("main.find_top_niche_video") as mock_pick:
                url, vid, account, pick = resolve_input(s)
            mock_pick.assert_not_called()
            self.assertEqual(vid, "k8W0Eb7sKss")
            self.assertEqual(url, "https://youtu.be/k8W0Eb7sKss")
            self.assertIsNone(pick)


if __name__ == "__main__":
    unittest.main()
