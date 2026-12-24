"""Data-only caption contract and sequence publication without a browser."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_captions as captions


CUE = {"start": 0, "end": 2, "en": "A little star.", "zh": "一颗小星星。"}


def transparent_fixture():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    header = struct.pack(">IIBBBBB", 1080, 1920, 8, 6, 0, 0, 0)
    body = zlib.compress(bytes((1080 * 4 + 1) * 1920))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", body) + chunk(b"IEND", b"")


class CaptionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "private"
        self.cache.mkdir()
        self.props = {"duration": 2, "cues": [CUE.copy()]}

    def test_only_known_fields_and_no_paths_or_executables(self):
        for extra in ({"indices": [0]}, {"entry": "evil.tsx"}, {"duration": True},
                      {"duration": float("nan")}, {"duration": 10000}, {"cues": None},
                      {"title": dict(CUE, command="bad")}, {"title": {"zh": "标题"}},
                      {"flashes": [True]}, {"flashes": [2.1]}, {"flashes": "0"},
                      {"game": dict(CUE, top=300)}, {"outro": CUE}):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                captions.validate({**self.props, **extra})
        for bad in ({"start": -1}, {"end": 0}, {"end": 3}, {"start": "0"},
                    {"top": "high"}, {"top": 1500}, {"url": "link"}, {"en": ""},
                    {"kw": []}, {"en": "file:private"}, {"en": "..\\run.exe"},
                    {"zh": "<img>"}, {"en": "https://example.invalid"}, {"kw": "../frame.png"}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                captions.validate(dict(self.props, cues=[dict(CUE, **bad)]))
        with self.assertRaisesRegex(ValueError, "重叠"):
            captions.validate(dict(self.props, cues=[CUE, CUE]))

    def test_holds_do_not_consume_fades_or_merge_distinct_layers(self):
        props = dict(self.props, cues=[dict(CUE, top=True, kw="star")],
                     title=dict(CUE, end=1), outro={"start": 1, "end": 2, "zh": "再见"})
        captions.validate(props)
        keys, mapping = captions._indices(props)
        self.assertEqual(len(mapping), 60)
        self.assertEqual([keys[mapping[i]] for i in range(6)], list(range(6)))
        self.assertEqual(mapping[15], mapping[18])
        self.assertNotEqual(mapping[15], mapping[42])
        self.assertEqual(mapping[42], mapping[44])
        self.assertNotEqual(mapping[58], mapping[59])

    def test_game_and_flash_keep_every_animated_frame(self):
        props = {"duration": 2.01, "cues": [],
                 "game": {"start": 0, "end": 0.5, "zh": "一起说"},
                 "flashes": [1.2]}
        captions.validate(props)
        keys, mapping = captions._indices(props)
        self.assertEqual(len(mapping), 61)
        for i in (*range(15), *range(28, 46)):
            self.assertEqual(keys[mapping[i]], i)
        self.assertEqual(mapping[18], mapping[55])

    def test_exact_fractional_second_duration_preserves_source_frame_count(self):
        for count in (1, 62, 481, 1245, 10000):
            props = {"duration": count / 30, "cues": []}
            captions.validate(props)
            keys, mapping = captions._indices(props)
            self.assertEqual(keys, [0])
            self.assertEqual(len(mapping), count)

    def test_real_frame_numbers_are_dense_and_hold_files_shared(self):
        png = transparent_fixture()

        def mock_render(work, props, indices):
            folder = work / "frames"
            folder.mkdir()
            for i in range(len(indices)):
                (folder / f"element-{i:03d}.png").write_bytes(png)

        with patch.object(captions, "_render_keys", mock_render):
            result = captions.render(self.props, self.cache)
        self.assertEqual(json.loads(json.dumps(result))["frames"], 60)
        self.assertNotIn("indices", self.props)
        self.assertLess(result["rendered"], 20)
        self.assertEqual(sorted(p.name for p in self.cache.iterdir()),
                         [f"element-{n:04d}.png" for n in range(60)])
        self.assertTrue((self.cache / "element-0010.png").samefile(self.cache / "element-0020.png"))
        self.assertFalse((self.cache / "element-0000.png").samefile(self.cache / "element-0001.png"))

    def test_failure_never_exposes_a_partial_sequence(self):
        for data in (b"invalid", transparent_fixture(), transparent_fixture()[:-2]):
            def mock_render(work, props, indices):
                (work / "frames").mkdir()
                (work / "frames/element-000.png").write_bytes(data)
            with self.subTest(size=len(data)), patch.object(captions, "_render_keys", mock_render), \
                    self.assertRaises(ValueError):
                captions.render(self.props, self.cache)
            self.assertEqual(list(self.cache.iterdir()), [])

    def test_rejects_occupied_or_linked_cache(self):
        link = self.cache.parent / "link"
        link.symlink_to(self.cache, target_is_directory=True)
        with self.assertRaises(ValueError):
            captions.render(self.props, link)
        (self.cache / "existing").write_text("keep")
        with self.assertRaises(ValueError):
            captions.render(self.props, self.cache)
        self.assertEqual((self.cache / "existing").read_text(), "keep")

    def test_timeout_stops_only_the_private_renderer(self):
        with patch.object(captions.subprocess, "Popen") as popen, patch.object(captions.os, "killpg") as kill:
            proc = popen.return_value.__enter__.return_value
            proc.pid = 98765
            proc.communicate.side_effect = [subprocess.TimeoutExpired("mock", 90), ("", "")]
            with self.assertRaisesRegex(ValueError, "超过"):
                captions._command(["mock"], self.cache, 90)
            self.assertTrue(popen.call_args.kwargs["start_new_session"])
            self.assertEqual([item.kwargs["timeout"] for item in proc.communicate.call_args_list], [90, 5])
            kill.assert_called_once_with(proc.pid, captions.signal.SIGKILL)
