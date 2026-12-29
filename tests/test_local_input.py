import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from main import resolve_input
from utils.config import load_settings


class TestLocalInput(unittest.TestCase):
    def test_load_settings_with_input_flag(self):
        s = load_settings(["--input", "input/my_video.mp4", "--upload"])
        self.assertEqual(s.input_video, Path("input/my_video.mp4"))
        self.assertTrue(s.upload)

    def test_resolve_input_local_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "My Test Video!.mp4"
            video.write_bytes(b"fake")
            s = load_settings(["--input", str(video)])
            with patch("main.excel.read_rows", return_value=[]):
                url, vid, account, niche_pick = resolve_input(s)
            self.assertEqual(url, str(video.resolve()))
            self.assertEqual(vid, "My_Test_Video")
            self.assertIsNone(account)
            self.assertIsNone(niche_pick)

    def test_resolve_input_missing_local_file_exits(self):
        s = load_settings(["--input", "input/does_not_exist_12345.mp4"])
        with patch("main.excel.read_rows", return_value=[]):
            with self.assertRaises(SystemExit):
                resolve_input(s)


if __name__ == "__main__":
    unittest.main()
