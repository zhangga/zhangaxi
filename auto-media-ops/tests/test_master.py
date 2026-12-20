import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "gpu-worker"))
from mastering import master, probe


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
class Export(unittest.TestCase):
    def test_captioned_final_with_sound_and_preview(self):
        report = json.loads((OPS / "templates/episode_script.json").read_text(encoding="utf-8"))
        report["orientation"] = "horizontal"
        # Exercise automatic captioning when the explicit bilingual subtitle is absent.
        report["shots"][0].pop("subtitle", None)
        report["shots"][0]["line"] = "出门前的最后一分钟，清单这么长，出门还是忘带钥匙。"
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            for i, shot in enumerate(report["shots"], 1):
                shot["wan_frames"] = 17
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                                "testsrc2=s=128x80:r=16", "-frames:v", "17", "-c:v", "libx264",
                                folder / f"shot-{i:02}.mp4"], check=True)
                subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.7",
                                folder / f"voice-{i:02}.wav"], check=True)
            master(report, "Studio", folder)
            output = folder / "horizontal.mp4"
            self.assertAlmostEqual(probe(output, "a"), 2.125, delta=.15)
            self.assertAlmostEqual(probe(output, "v"), 2.125, delta=.15)
            self.assertGreater((folder / "preview.png").stat().st_size, 1024)
            subtitles = (folder / "subtitles.srt").read_text(encoding="utf-8")
            self.assertIn("出门还是忘带钥匙", subtitles)
            self.assertNotIn("\n匙。", subtitles)
            report["orientation"] = "vertical"
            report["shots"][0]["line"] = "清单这么长，出门还是忘带钥匙。"
            master(report, "Studio", folder)
            self.assertIn("出门还是忘带钥匙", (folder / "subtitles.srt").read_text(encoding="utf-8"))
