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
    def test_ep11_and_later_require_exactly_one_matching_triplet(self):
        for episode in ("EP10", "EP11", "EP100"):
            def files(seconds):
                label = f"{episode}-{seconds}s"
                return {f"videos/{label}.mp4": "hd", f"videos/mobile-feishu/{label}.mp4": "phone",
                        f"subtitles/{label}.srt": "srt"}
            expected = files(41) if episode != "EP10" else {**files(41), **files(71)}
            media.validate_media_set(expected, episode)
            for key in expected:
                with self.assertRaises(ValueError):
                    media.validate_media_set({k: v for k, v in expected.items() if k != key}, episode)
            with self.assertRaises(ValueError):
                media.validate_media_set({**expected, **files(23)}, episode)

    def test_single_cut_rejects_explicit_other_edits_without_a_duration_limit(self):
        for edition in ("B站", "B 站长版", "长版", "抖音钩子版", "douyin-hook", "long"):
            hd = f"videos/EP11-43s-{edition}-高清.mp4"
            with self.subTest(edition=edition), self.assertRaises(ValueError):
                media.master_keys([hd])
            for kind in ("videos", "videos/mobile-feishu", "subtitles"):
                files = {f"{folder}/EP11-43s{('-' + edition) if folder == kind else ''}.{suffix}": "hash"
                         for folder, suffix in (("videos", "mp4"), ("videos/mobile-feishu", "mp4"), ("subtitles", "srt"))}
                with self.subTest(edition=edition, kind=kind), self.assertRaises(ValueError):
                    media.validate_media_set(files, "EP11")
        self.assertEqual(media.master_keys(["EP11-51.5s-精华版-高清.mp4"]), ("short",))
        self.assertEqual(media.master_keys(["EP10-46s-精华版.mp4", "EP10-65.6s-B站.mp4"]), ("short", "long"))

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
