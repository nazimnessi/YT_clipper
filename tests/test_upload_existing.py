import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import ValidationError

from main import _load_rendered_clips, _resolve_upload_folder, _run_pipeline, _run_upload_only, resolve_input
from utils.config import load_settings
from utils.job import Job


class UploadExistingConfigTests(unittest.TestCase):
    def test_upload_flag_accepts_optional_video_id_or_boolean(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "config.yaml"
            cfg.write_text("{}", encoding="utf-8")
            with patch("utils.config.load_dotenv"), patch.dict("os.environ", {}, clear=True):
                s_default = load_settings(["--config", str(cfg)])
                self.assertFalse(s_default.upload)
                self.assertIsNone(s_default.upload_video)

                s_flag = load_settings(["--config", str(cfg), "--upload", "--privacy", "unlisted"])
                self.assertTrue(s_flag.upload)
                self.assertIsNone(s_flag.upload_video)
                self.assertEqual(s_flag.privacy, "unlisted")

                s_before_url = load_settings(
                    ["--config", str(cfg), "--upload", "--url", "https://youtu.be/k8W0Eb7sKss"]
                )
                self.assertTrue(s_before_url.upload)
                self.assertIsNone(s_before_url.upload_video)
                self.assertEqual(s_before_url.url, "https://youtu.be/k8W0Eb7sKss")

                s_folder = load_settings(["--config", str(cfg), "--upload", "Dfed73riaCA", "--privacy", "private"])
                self.assertTrue(s_folder.upload)
                self.assertEqual(s_folder.upload_video, "Dfed73riaCA")
                self.assertEqual(s_folder.privacy, "private")

                with self.assertRaises(ValidationError):
                    load_settings(
                        ["--config", str(cfg), "--upload", "Dfed73riaCA", "--url", "https://youtu.be/abc123def45"]
                    )


class UploadExistingFlowTests(unittest.TestCase):
    def test_resolve_upload_folder_accepts_id_or_path_and_ignores_niche(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            vid_dir = out / "Dfed73riaCA"
            (vid_dir / "clip_1").mkdir(parents=True)
            (vid_dir / "info.json").write_text(
                json.dumps({"webpage_url": "https://www.youtube.com/watch?v=Dfed73riaCA", "yt_account": "@Chan"}),
                encoding="utf-8",
            )
            (vid_dir / "niche_pick.json").write_text(
                json.dumps({"niche": "AI news", "title": "Picked"}),
                encoding="utf-8",
            )

            self.assertEqual(_resolve_upload_folder("Dfed73riaCA", out), (vid_dir, "Dfed73riaCA"))
            self.assertEqual(_resolve_upload_folder(str(vid_dir), out), (vid_dir, "Dfed73riaCA"))

            s = SimpleNamespace(
                url=None,
                excel=out / "missing.xlsx",
                yt_account=None,
                niche="completely different niche",
                upload=True,
                upload_video="Dfed73riaCA",
                out=out,
            )
            with patch("main.find_top_niche_video", side_effect=AssertionError("must not search niche")):
                url, vid, account, niche_pick = resolve_input(s)

            self.assertEqual(vid, "Dfed73riaCA")
            self.assertEqual(url, "https://www.youtube.com/watch?v=Dfed73riaCA")
            self.assertEqual(account, "@Chan")
            self.assertEqual(niche_pick["niche"], "AI news")

    def test_resolve_upload_folder_errors_when_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, "Upload folder not found"):
                _resolve_upload_folder("missingVid1", Path(tmp))

    def test_load_rendered_clips_skips_unrendered_and_falls_back_without_highlights(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            folder = out / "vidTest1234"
            (folder / "clip_1").mkdir(parents=True)
            (folder / "clip_2").mkdir(parents=True)
            (folder / "clip_1" / "final.mp4").write_bytes(b"mp4")
            (folder / "highlights.json").write_text(
                json.dumps([
                    {"index": 1, "title": "First", "start": 0, "end": 30},
                    {"index": 2, "title": "Second", "start": 30, "end": 60},
                ]),
                encoding="utf-8",
            )

            s = SimpleNamespace(upload=True, privacy="public")
            job = Job(
                settings=s,
                url="https://www.youtube.com/watch?v=vidTest1234",
                video_id="vidTest1234",
                folder=folder,
            )
            clips = _load_rendered_clips(job)
            self.assertEqual([c["index"] for c in clips], [1])

            (folder / "highlights.json").unlink()
            (folder / "clip_1" / "clip.json").write_text(
                json.dumps({"title": "Fallback Title", "start": 5, "end": 35}),
                encoding="utf-8",
            )
            fallback_clips = _load_rendered_clips(job)
            self.assertEqual(len(fallback_clips), 1)
            self.assertEqual(fallback_clips[0]["title"], "Fallback Title")

    def test_run_upload_only_runs_publish_and_records_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            folder = out / "vidTest1234"
            (folder / "clip_1").mkdir(parents=True)
            (folder / "clip_1" / "final.mp4").write_bytes(b"mp4")
            (folder / "clip_1" / "clip.json").write_text(
                json.dumps({"title": "Clip One", "final_duration": 29.5}),
                encoding="utf-8",
            )
            (folder / "highlights.json").write_text(
                json.dumps([{"index": 1, "title": "Clip One", "start": 10, "end": 40, "picked_by": "ai"}]),
                encoding="utf-8",
            )
            s = SimpleNamespace(upload=True, upload_video="vidTest1234", privacy="public")
            job = Job(
                settings=s,
                url="https://www.youtube.com/watch?v=vidTest1234",
                video_id="vidTest1234",
                folder=folder,
            )
            timings: dict[str, float] = {"publish": 0.0}
            results: list[dict] = []
            saved_calls: list[int] = []

            def fake_publish(j, clip):
                j.update_clip_meta(clip["index"], url="https://youtube.com/shorts/up123")

            with patch("main.publish.run", side_effect=fake_publish) as mock_pub, \
                    patch("main.ingest.run", side_effect=AssertionError("must not run ingest")):
                _run_upload_only(job, s, timings, results, lambda: saved_calls.append(len(results)))

            mock_pub.assert_called_once()
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0]["status"], "ok")
            self.assertEqual(results[0]["url"], "https://youtube.com/shorts/up123")
            self.assertEqual(saved_calls, [1])

    def test_pipeline_renders_all_clips_before_uploading_and_stops_on_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            folder = out / "vidTest1234"
            s = SimpleNamespace(clips=3, upload=True, upload_video=None, privacy="public")
            job = Job(
                settings=s,
                url="https://www.youtube.com/watch?v=vidTest1234",
                video_id="vidTest1234",
                folder=folder,
            )
            planned = [
                {"index": 1, "title": "One", "start": 0, "end": 30},
                {"index": 2, "title": "Two", "start": 30, "end": 60},
                {"index": 3, "title": "Three", "start": 60, "end": 90},
            ]
            events: list[tuple[str, int]] = []

            def fake_step(name):
                def _run(j, clip):
                    events.append((name, clip["index"]))
                return _run

            def fake_publish(j, clip):
                events.append(("publish", clip["index"]))
                if clip["index"] == 2:
                    raise RuntimeError("uploadLimitExceeded: user has exceeded uploads")

            timings: dict[str, float] = {"ingest": 0.0, "highlight": 0.0, "publish": 0.0}
            for step_name in ("fetch", "transcribe", "frame", "render"):
                timings[step_name] = 0.0
            results: list[dict] = []

            fake_steps = [
                ("fetch", fake_step("fetch")),
                ("transcribe", fake_step("transcribe")),
                ("frame", fake_step("frame")),
                ("render", fake_step("render")),
            ]
            with patch("main.CLIP_STEPS", fake_steps), \
                    patch("main.ingest.run", lambda j: None), \
                    patch("main.highlight.run", return_value=planned), \
                    patch("main.clips_to_download", return_value=None), \
                    patch("main.publish.run", side_effect=fake_publish):
                _run_pipeline(job, s, timings, results, lambda: None)

            render_indices = [i for i, (ev, _) in enumerate(events) if ev == "render"]
            publish_indices = [i for i, (ev, _) in enumerate(events) if ev == "publish"]
            self.assertGreater(min(publish_indices), max(render_indices))
            self.assertEqual([c for ev, c in events if ev == "publish"], [1, 2])
            self.assertEqual([r["status"] for r in results], ["ok", "failed at publish", "skipped (upload limit)"])


if __name__ == "__main__":
    unittest.main()
