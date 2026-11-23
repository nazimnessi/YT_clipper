import unittest
from unittest.mock import patch

from main import clips_to_download, first_line
from utils.progress import clip_label


class MainTests(unittest.TestCase):
    def test_first_line_handles_empty_exception_message(self):
        error = RuntimeError("")

        self.assertEqual(first_line(error), "RuntimeError")

    def test_first_line_returns_first_message_line(self):
        error = RuntimeError("first line\nsecond line")

        self.assertEqual(first_line(error), "first line")

    def test_clips_to_download_defaults_to_all(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(clips_to_download())

    def test_clips_to_download_accepts_all_or_positive_count(self):
        self.assertIsNone(clips_to_download("All"))
        self.assertIsNone(clips_to_download(" all "))
        self.assertEqual(clips_to_download("3"), 3)

    def test_clips_to_download_rejects_invalid_values(self):
        for value in ("", "0", "-2", "many"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "CLIPS_TO_DOWNLOAD"):
                clips_to_download(value)

    def test_clip_label_shows_current_and_total_clip_numbers(self):
        clip = {"index": 7, "progress_total": 11}

        self.assertEqual(clip_label(clip), "Clip 7/11")
        self.assertEqual(clip_label(clip, cached=True), "Clip 7/11 (cached)")


if __name__ == "__main__":
    unittest.main()
