import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError

import transcribe
from highlight import SplitCut, _chapter_clips, _split_clips
from utils.config import Settings, parse_timestamp


class SplitRangeTests(unittest.TestCase):
    def test_timestamps_accept_seconds_and_clock_formats(self):
        self.assertEqual(parse_timestamp("75"), 75)
        self.assertEqual(parse_timestamp("05:10"), 310)
        self.assertEqual(parse_timestamp("01:05:10"), 3910)

    def test_timestamps_reject_invalid_clock_fields(self):
        with self.assertRaises(ValueError):
            parse_timestamp("00:61")
        with self.assertRaises(ValueError):
            parse_timestamp("1:2:3:4")

    def test_settings_require_both_split_endpoints(self):
        with self.assertRaises(ValidationError):
            Settings(split_start="00:01:00")
        settings = Settings(split_start="00:01:00", split_end="00:03:00")
        self.assertEqual(settings.split_start, 60)
        self.assertEqual(settings.split_end, 180)

    def test_split_plan_is_contiguous_and_merges_short_remainder(self):
        transcript = [
            {"start": 10, "end": 60, "text": "first complete thought."},
            {"start": 61, "end": 121, "text": "second complete thought."},
        ]
        cuts = [
            SplitCut(end=60, title="First thought", reason="Complete sentence"),
            SplitCut(end=120, title="Second thought", reason="Complete sentence"),
            SplitCut(end=130, title="Final tail", reason="Range end"),
        ]

        clips = _split_clips(cuts, transcript, 0, 130, 60)

        self.assertEqual([(clip["start"], clip["end"]) for clip in clips], [(0, 60), (60, 130)])
        self.assertEqual(clips[-1]["title"], "Second thought")
        self.assertTrue(all(clip["split_range"] for clip in clips))

    def test_split_plan_rejects_long_unbroken_range(self):
        clips = _split_clips([], [], 0, 180, 60)
        self.assertEqual(clips, [])

    def test_source_chapters_produce_one_clip_each_and_clip_to_selected_range(self):
        chapters = [
            {"start_time": 0, "end_time": 40, "title": "Introduction"},
            {"start_time": 40, "end_time": 205, "title": "Main topic"},
            {"start_time": 205, "end_time": 240, "title": "Conclusion"},
        ]

        clips = _chapter_clips(chapters, 20, 220)

        self.assertEqual(
            [(clip["start"], clip["end"], clip["title"]) for clip in clips],
            [(20, 40, "Introduction"), (40, 205, "Main topic"), (205, 220, "Conclusion")],
        )
        self.assertTrue(all(clip["chapter"] and clip["split_range"] for clip in clips))
        self.assertEqual([clip["picked_by"] for clip in clips], ["source chapters"] * 3)

    def test_chapter_planning_falls_back_when_range_precedes_first_chapter(self):
        self.assertIsNone(_chapter_clips([
            {"start_time": 30, "title": "First chapter"},
        ], 0, 60))

    def test_transcription_does_not_move_shared_split_boundaries(self):
        updated = {}
        job = SimpleNamespace(
            settings=SimpleNamespace(force=False),
            should_skip=lambda key: False,
            clip_meta=lambda n: {"section_start": 97, "section_duration": 20},
            clip_dir=lambda n: Path("."),
            load=lambda *args, **kwargs: {"language": "en"},
            save=lambda *args, **kwargs: None,
            update_clip_meta=lambda n, **values: updated.update(values),
            state=SimpleNamespace(mark=lambda *args, **kwargs: None),
            pipe=SimpleNamespace(step=lambda *args, **kwargs: nullcontext()),
        )
        with patch("transcribe.transcribe_file", return_value=([], "en")), \
                patch("transcribe.snap_edges", side_effect=AssertionError("must preserve split cuts")):
            transcribe.run(job, {
                "index": 1, "start": 100, "end": 110, "title": "test", "split_range": True
            })

        self.assertEqual(updated["trim_start"], 3)
        self.assertEqual(updated["trim_end"], 13)


if __name__ == "__main__":
    unittest.main()
