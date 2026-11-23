import logging
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from utils.ai import AIUnavailable, ask_json, ask_json_with_images


class AITests(unittest.TestCase):
    def test_bad_model_hierarchy_raises_ai_unavailable(self):
        settings = SimpleNamespace(ai="auto", ai_model_hierarchy=["bad-entry"])

        with self.assertRaisesRegex(AIUnavailable, "invalid AI model hierarchy"):
            ask_json("", list, settings, logging.getLogger("test"))

    def test_unknown_ai_mode_names_invalid_value(self):
        settings = SimpleNamespace(ai="unknown", ai_model_hierarchy=[])

        with self.assertRaisesRegex(AIUnavailable, "unknown"):
            ask_json("", list, settings, logging.getLogger("test"))

    def test_import_error_is_not_retried(self):
        settings = SimpleNamespace(ai="claude", ai_model_hierarchy=["claude:model"])
        log = logging.getLogger("test")

        def fake_retry(fn, retry_if, **kwargs):
            self.assertFalse(retry_if(ImportError("missing provider")))
            raise ImportError("missing provider")

        with patch("utils.ai.PROVIDERS", {
            "claude": (lambda *args: "", lambda: True),
            "gemini": (lambda *args: "", lambda: False),
            "groq": (lambda *args: "", lambda: False),
        }), patch("utils.ai.retry", side_effect=fake_retry):
            with self.assertRaises(AIUnavailable):
                ask_json("", list, settings, log)

    def test_multimodal_request_uses_configured_vision_provider(self):
        settings = SimpleNamespace(ai="auto", ai_model_hierarchy=[])
        images = [("frame at 12 seconds", b"jpeg")]
        with patch("utils.ai.model_chain", return_value=[("gemini", "vision-model")]), \
                patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}), \
                patch("utils.ai._gemini_with_images", return_value='[{"ok": true}]') as provider, \
                patch("utils.ai.retry", side_effect=lambda fn, **kwargs: fn()):
            result, label = ask_json_with_images(
                "prompt", images, list[dict], settings, logging.getLogger("test")
            )

        self.assertEqual(result, [{"ok": True}])
        self.assertEqual(label, "gemini:vision-model")
        provider.assert_called_once_with("prompt", 4096, "vision-model", images)

    def test_multimodal_request_rejects_groq_only(self):
        settings = SimpleNamespace(ai="groq", ai_model_hierarchy=["groq:model"])

        with self.assertRaisesRegex(AIUnavailable, "vision-capable"):
            ask_json_with_images("prompt", [], list, settings, logging.getLogger("test"))


if __name__ == "__main__":
    unittest.main()
