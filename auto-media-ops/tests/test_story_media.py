"""Exercise the review probe without requiring media or external binaries."""
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_media as media


VIDEO = {"codec_type": "video", "width": 1080, "height": 1920, "avg_frame_rate": "30/1"}
AUDIO = {"codec_type": "audio"}


def probe(*streams, duration="54.0"):
    return json.dumps({"streams": streams, "format": {"duration": duration}})


class StoryMediaTests(unittest.TestCase):
    def test_checks_both_streams_to_end(self):
        with patch.object(media, "_run", side_effect=[probe(AUDIO, VIDEO), ""]) as run:
            info = media.inspect_media(Path(__file__))
        self.assertEqual(info, {"duration": 54.0, "width": 1080, "height": 1920, "fps": 30.0})
        args = run.call_args.args
        self.assertEqual(args[0], "ffmpeg")
        for required in ("-xerror", "empty_output_stream", "0:v:0", "0:a:0", "null"):
            self.assertIn(required, args)
        for forbidden in ("-t", "-frames:v", "copy"):
            self.assertNotIn(forbidden, args)

    def test_missing_or_invalid_streams(self):
        for data in (probe(AUDIO), probe(VIDEO), probe(AUDIO, VIDEO, duration="nan"),
                     probe(AUDIO, dict(VIDEO, avg_frame_rate="0/0")), "{}"):
            with self.subTest(data=data), patch.object(media, "_run", return_value=data):
                with self.assertRaises(ValueError):
                    media.inspect_media(Path(__file__))

    def test_failed_decode_even_after_valid_probe(self):
        results = [subprocess.CompletedProcess([], 0, probe(AUDIO, VIDEO), ""),
                   subprocess.CompletedProcess([], 1, "", "corrupt packet")]
        with patch.object(media.shutil, "which", return_value="/usr/bin/fake"), \
                patch.object(media.subprocess, "run", side_effect=results):
            with self.assertRaisesRegex(ValueError, "corrupt packet"):
                media.inspect_media(Path(__file__))
