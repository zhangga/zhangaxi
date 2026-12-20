"""Offline stage selection, resume and receipt checks for first-frame jobs."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "gpu-worker"))
try:
    import produce
finally:
    sys.path.pop(0)


class FirstFrameWorker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.report = {"shots": [{"first_frame": "keyframes/a.png", "wan_frames": 17}]}
        self.expected = {"1": "4" * 64}
        self.receipt = self.root / "shot-01.input.sha256"
        self.clip = self.root / "shot-01.mp4"
        self.stages = []

    def stage(self, root, workspace, stage, mode):
        self.stages.append((stage, mode))
        if mode == "wan22":
            self.assertFalse(self.clip.exists())
            self.clip.touch()
            self.receipt.write_text(self.expected["1"], encoding="ascii")

    def render(self, stage):
        with patch.object(produce, "stage", side_effect=stage), patch.object(produce, "master"), \
             patch.object(produce, "probe", return_value=17 / 16):
            return produce.produce(self.report, "AI", self.root, self.root, "wan22", self.expected)

    def test_skip_drawing_and_resume_only_with_correct_receipt(self):
        self.assertEqual(self.render(self.stage), self.expected)
        self.render(self.stage)
        self.assertEqual(self.stages, [("visuals", "wan22")])
        self.receipt.write_text("bad", encoding="ascii")
        self.render(self.stage)
        self.assertEqual(self.stages, [("visuals", "wan22")] * 2)

    def test_missing_receipt_fails_instead_of_delivering(self):
        with self.assertRaisesRegex(ValueError, "submitted first frames"):
            self.render(lambda *args: self.clip.touch())

    def test_mixed_job_still_uses_image_stage(self):
        self.report["shots"].append({"image_prompt": "A garden."})
        self.render(self.stage)
        self.assertEqual(self.stages, [("visuals", "images"), ("visuals", "wan22")])
