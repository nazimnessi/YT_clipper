import unittest
from types import SimpleNamespace
from unittest.mock import patch

from transcribe import transcribe_file, whisper_language


class TranscribeTests(unittest.TestCase):
    def test_whisper_language_strips_region_and_normalizes_case(self):
        self.assertEqual(whisper_language("en-US"), "en")
        self.assertEqual(whisper_language("PT_br"), "pt")
        self.assertIsNone(whisper_language(None))

    def test_transcribe_file_passes_normalized_configured_language(self):
        model = SimpleNamespace(
            transcribe=lambda *args, **kwargs: (
                iter(()),
                SimpleNamespace(duration=1, language="en"),
            )
        )
        settings = SimpleNamespace(language=None)

        with patch("transcribe._load_model", return_value=model):
            segments, language = transcribe_file("clip.mp4", settings, language="en-US")

        self.assertEqual(segments, [])
        self.assertEqual(language, "en")

    def test_transcribe_file_uses_normalized_settings_language(self):
        captured = {}

        def fake_transcribe(*args, **kwargs):
            captured.update(kwargs)
            return iter(()), SimpleNamespace(duration=1, language="en")

        model = SimpleNamespace(transcribe=fake_transcribe)
        settings = SimpleNamespace(language="en-US")

        with patch("transcribe._load_model", return_value=model):
            transcribe_file("clip.mp4", settings)

        self.assertEqual(captured["language"], "en")


if __name__ == "__main__":
    unittest.main()
