"""Runtime checks use tiny fixtures and never invoke the actual media toolchain."""
from contextlib import redirect_stdout
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_runtime as runtime


class StoryRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / ".venv" / "story-runtime"

    def test_default_cli_read_only_and_json_on_unavailable_host(self):
        output = io.StringIO()
        with patch.multiple(runtime, RUNTIME=self.runtime, MODELS=self.root), \
                patch.object(runtime, "_run", side_effect=FileNotFoundError), \
                patch.object(runtime, "prepare") as prepare, redirect_stdout(output):
            self.assertEqual(runtime.main([]), 1)
        prepare.assert_not_called()
        report = json.loads(output.getvalue())
        self.assertFalse(report["ok"])
        self.assertTrue(report["missing"])
        self.assertIn("rife", " ".join(report["missing"]))
        self.assertIsInstance(report["tools"], dict)
        self.assertFalse(self.runtime.parent.exists())

    def test_no_overwrite_existing_environment(self):
        self.runtime.mkdir(parents=True)
        marker = self.runtime / "marker"
        marker.write_text("keep")
        with patch.object(runtime, "RUNTIME", self.runtime), \
                patch.object(runtime, "runtime_report", return_value={"ok": False}), \
                patch.object(runtime, "_run") as run:
            self.assertFalse(runtime.prepare()["ok"])
        run.assert_not_called()
        self.assertEqual(marker.read_text(), "keep")

    def test_failed_staging_leaves_no_runtime(self):
        source = self.root / "ffmpeg"
        source.write_bytes(b"wrong")
        with patch.multiple(runtime, RUNTIME=self.runtime, VIDEO_FF=source), \
                patch.object(runtime, "_run") as run, self.assertRaisesRegex(ValueError, "ffmpeg"):
            runtime.prepare()
        run.assert_not_called()
        self.assertEqual(list(self.runtime.parent.iterdir()), [])

    def test_model_checksum_does_not_replace_character_check(self):
        bank = self.root / "voices.bin"
        with zipfile.ZipFile(bank, "w") as zf:
            zf.writestr("af_heart.npy", "only one voice")
        with patch.multiple(runtime, MODELS=self.root, MODEL_FILES={
            "voices": (bank.name, runtime._digest(bank))
        }), patch.object(runtime, "_run", side_effect=subprocess.TimeoutExpired("probe", 1)):
            report = runtime._report(self.runtime)
        self.assertFalse(report["checks"]["voices"])
        self.assertIn("缺少角色音色", " ".join(report["missing"]))

    def test_samples_offline_copy_and_change_detection(self):
        manifest = self.root / "sources.json"
        cache = self.root / ".cache"
        cache.mkdir()
        sample = cache / "flute.wav"
        sample.write_bytes(b"flute")
        manifest.write_text(json.dumps({"flute": {"url": "https://example.invalid/music.wav",
                                                  "sha256": runtime._digest(sample)}}))
        target = self.root / "samples"
        with patch.object(runtime, "SOURCES_SHA", runtime._digest(manifest)):
            self.assertEqual(runtime._samples(self.root, target), 1)
            self.assertEqual(runtime._samples(target), 1)
            (target / ".cache/flute.wav").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "flute"):
                runtime._samples(target)
        self.assertEqual(sample.read_bytes(), b"flute")

    def test_copy_pins_code_and_excludes_python_startup_files(self):
        src, dst = self.root / "src", self.root / "dst"
        src.mkdir()
        (src / "voice.py").write_bytes(b"v1")
        (src / "custom.pth").write_bytes(b"unrelated")
        digest = hashlib.sha256(b"voice.py\0" + hashlib.sha256(b"v1").digest()).hexdigest()
        runtime._copy_packages(src, dst, ["voice.py"], digest)
        self.assertEqual(list(dst.iterdir()), [dst / "voice.py"])
        (src / "voice.py").write_bytes(b"v2")
        with self.assertRaisesRegex(ValueError, "EP04"):
            runtime._copy_packages(src, self.root / "dst2", ["voice.py"], digest)

    def test_run_uses_bounded_offline_environment(self):
        with patch.object(runtime.subprocess, "run", return_value=subprocess.CompletedProcess(
            [], 0, stdout="ready\n"
        )) as run:
            self.assertEqual(runtime._run("/some/tool", "-version"), "ready")
        args = run.call_args.kwargs
        self.assertTrue(args["check"])
        self.assertGreater(args["timeout"], 0)
        self.assertIn("/opt/homebrew/bin", args["env"]["PATH"])
        self.assertNotIn("PYTHONPATH", args["env"])
