import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import highlight
from highlight import ClipTitle, IntroDetection, _partition_segments, detect_intro_end, split_full_video
from utils.config import load_settings
from utils.state import State


class AllClipsConfigTests(unittest.TestCase):
    def test_clips_to_download_all_enables_all_clips_unless_cli_clips_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("clips:\n  clips: 3\n", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict("os.environ", {"CLIPS_TO_DOWNLOAD": "All"}, clear=True):
                s_all = load_settings(["--config", str(cfg)])
                self.assertTrue(s_all.all_clips)

                s_explicit = load_settings(["--config", str(cfg), "--clips", "4"])
                self.assertFalse(s_explicit.all_clips)
                self.assertEqual(s_explicit.clips, 4)

                s_split = load_settings(["--config", str(cfg), "--split-start", "00:01:00", "--split-end", "00:03:00"])
                self.assertFalse(s_split.all_clips)

    def test_numeric_clips_to_download_keeps_all_clips_false_unless_flag_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("{}", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict("os.environ", {"CLIPS_TO_DOWNLOAD": "2"}, clear=True):
                s = load_settings(["--config", str(cfg)])
                self.assertFalse(s.all_clips)

                s_flag = load_settings(["--config", str(cfg), "--all-clips"])
                self.assertTrue(s_flag.all_clips)


class IntroDetectionTests(unittest.TestCase):
    def _settings(self, ai="heuristic"):
        return SimpleNamespace(ai=ai, min_sec=20.0, max_sec=59.0, split_duration=60)

    def test_skips_intro_chapter_and_snaps_to_segment(self):
        info = {
            "duration": 300.0,
            "chapters": [
                {"start_time": 0, "end_time": 24.0, "title": "Intro"},
                {"start_time": 24.0, "end_time": 300.0, "title": "Main Topic"},
            ],
        }
        segs = [
            {"start": 0.0, "end": 23.0, "text": "Welcome to the channel."},
            {"start": 24.5, "end": 40.0, "text": "Here is the main story."},
        ]
        intro_end, reason = detect_intro_end(info, segs, self._settings())
        self.assertEqual(intro_end, 24.5)
        self.assertIn("Intro", reason)

    def test_ai_intro_detection_used_when_no_intro_chapter(self):
        info = {"duration": 240.0, "title": "Deep Dive", "channel": "Tech", "chapters": []}
        segs = [
            {"start": 0.0, "end": 18.0, "text": "Hey guys, before we start check our sponsor."},
            {"start": 18.5, "end": 55.0, "text": "Point one is all about performance."},
        ]
        with patch("highlight.ask_json", return_value=(IntroDetection(intro_end=18.2, reason="sponsor"), "gemini")):
            intro_end, reason = detect_intro_end(info, segs, self._settings(ai="auto"))
        self.assertEqual(intro_end, 18.5)
        self.assertIn("gemini", reason)

    def test_heuristic_skips_intro_cue(self):
        info = {"duration": 200.0, "chapters": []}
        segs = [
            {"start": 0.0, "end": 12.0, "text": "Welcome back everyone, let's dive in."},
            {"start": 12.5, "end": 45.0, "text": "First let's examine the benchmark."},
        ]
        intro_end, reason = detect_intro_end(info, segs, self._settings(ai="heuristic"))
        self.assertEqual(intro_end, 12.5)
        self.assertIn("heuristic", reason)


class FullVideoSplitTests(unittest.TestCase):
    def test_partition_segments_covers_range_within_bounds_without_tiny_tail(self):
        # 185s total after 15s intro -> remaining 170s, no tiny <20s tail
        segs = [
            {"start": 15.0, "end": 42.0, "text": "Sentence one ends here."},
            {"start": 42.5, "end": 68.0, "text": "Sentence two ends cleanly."},
            {"start": 68.2, "end": 115.0, "text": "Third section wraps up!"},
            {"start": 115.6, "end": 152.0, "text": "Fourth thought completes."},
            {"start": 152.1, "end": 185.0, "text": "Final conclusion."},
        ]
        for total_end in (85.0, 140.0, 185.0):
            with self.subTest(total_end=total_end):
                ranges = _partition_segments(segs, 15.0, total_end, 20.0, 59.0, 55.0)
                self.assertTrue(ranges)
                self.assertEqual(ranges[0][0], 15.0)
                self.assertEqual(ranges[-1][1], total_end)
                for (a, b), (na, _) in zip(ranges, ranges[1:]):
                    self.assertEqual(b, na)
                for a, b in ranges:
                    self.assertGreaterEqual(b - a, 20.0)
                    self.assertLessEqual(b - a, 59.0)

    def test_split_full_video_skips_intro_and_marks_all_clips_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            state = State(folder)
            saved = {}
            info = {
                "title": "Full Episode",
                "channel": "Channel",
                "duration": 150.0,
                "chapters": [
                    {"start_time": 0, "end_time": 20.0, "title": "Introduction"},
                    {"start_time": 20.0, "end_time": 150.0, "title": "Episode"},
                ],
            }
            segs = [
                {"start": 0.0, "end": 19.0, "text": "Welcome intro."},
                {"start": 20.0, "end": 72.0, "text": "First full segment ends nicely."},
                {"start": 72.5, "end": 118.0, "text": "Second full segment ends nicely."},
                {"start": 118.4, "end": 150.0, "text": "Third full segment ends nicely."},
            ]
            job = SimpleNamespace(
                settings=SimpleNamespace(
                    ai="auto", all_clips=True, clips=3, min_sec=20.0, max_sec=59.0,
                    split_duration=60, split_start=None, split_end=None, force=False,
                ),
                state=state,
                should_skip=lambda k: state.done(k),
                load=lambda name, default=None: info if name == "info.json" else segs,
                save=lambda data, *parts: saved.update({"/".join(parts): data}),
                clips=lambda: saved.get("highlights.json", []),
                pipe=SimpleNamespace(step=lambda *a, **kw: nullcontext(SimpleNamespace(update=lambda **k: None))),
            )
            ai_titles = ([ClipTitle(index=1, title="Part One"), ClipTitle(index=2, title="Part Two"),
                          ClipTitle(index=3, title="Part Three")], "gemini")
            with patch("highlight.ask_json", return_value=ai_titles):
                clips = highlight.run(job)

            self.assertEqual(clips[0]["start"], 20.0)
            self.assertEqual(clips[-1]["end"], 150.0)
            self.assertTrue(all(c["split_range"] and c["all_clips"] for c in clips))
            self.assertEqual([c["title"] for c in clips], ["Part One", "Part Two", "Part Three"])
            self.assertEqual(state.data["highlight"]["mode"], "all_clips")
            self.assertEqual(state.data["highlight"]["intro_end"], 20.0)


if __name__ == "__main__":
    unittest.main()
