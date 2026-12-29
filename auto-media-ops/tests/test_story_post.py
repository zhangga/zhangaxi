"""The creator can choose times and words. Only the service chooses files and code."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_captions
from story_post import captions


class PostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ep = self.root / "episode"
        self.cache = self.root / "cache"
        self.cue = self.ep / "video/review/work/captions/take"
        self.cue.mkdir(parents=True)
        self.short, self.long = [self.cue / f"{name}.json" for name in ("short", "long")]
        for i, path in enumerate((self.short, self.long), 1):
            path.write_text(json.dumps(dict(duration=i, cues=[
                dict(start=0, end=1, en="Wait!", zh="等等！", kw="Wait")])))

    def render(self, props, dest):
        total = props["duration"] * 30
        for i in range(total):
            (dest / f"element-{i:04d}.png").write_bytes(b"frame")
        return {"pattern": "element-%04d.png", "frames": total, "fps": 30, "width": 1080, "height": 1920}

    def test_ep11_needs_only_short(self):
        self.long.unlink()
        ep = self.ep.rename(self.root / "xiaoman-blue-ep11-1234567890ab")
        with patch.object(story_captions, "render", side_effect=self.render) as render:
            self.assertEqual(set(captions(ep, "take", self.cache)), {"short", "revision"})
            self.assertEqual(render.call_count, 1)

    def test_manual_slug_uses_episode_number_from_storyboard(self):
        self.long.unlink()
        (self.ep / "episode_script.json").write_text('{"episode":"EP11"}')
        with patch.object(story_captions, "render", side_effect=self.render) as render:
            self.assertIn("short", captions(self.ep, "take", self.cache))
            self.assertEqual(render.call_count, 1)

    def test_renders_once_and_only_rebuilds_the_changed_cut(self):
        with patch.object(story_captions, "render", side_effect=self.render) as render:
            first = captions(self.ep, "take", self.cache)
            self.assertEqual(first, captions(self.ep, "take", self.cache))
            self.assertEqual(render.call_count, 2)
            self.short.write_text(self.short.read_text().replace("Wait!", "Wait for me!"))
            changed = captions(self.ep, "take", self.cache)
            self.assertEqual(render.call_count, 3)
            self.assertEqual(first["long"], changed["long"])
            self.assertNotEqual(first["short"], changed["short"])
            Path(first["long"]["sequence"] % 12).unlink()
            with self.assertRaisesRegex(ValueError, "缺少字幕帧"):
                captions(self.ep, "take", self.cache)

    def test_malicious_or_malformed_input_does_not_start_a_browser(self):
        with patch.object(story_captions, "render") as render:
            for version in ("../take", "a/b", "/root", "."):
                with self.assertRaises(ValueError):
                    captions(self.ep, version, self.cache)
            self.long.write_text('{"duration":2,"cues":[],"script":"evil"}')
            with self.assertRaises(ValueError):
                captions(self.ep, "take", self.cache)
            self.long.unlink()
            self.long.symlink_to(self.short)
            with self.assertRaises(ValueError):
                captions(self.ep, "take", self.cache)
            render.assert_not_called()

    def test_invalid_lengths_or_partial_render_do_not_expose_a_sequence(self):
        with patch.object(story_captions, "render", side_effect=ValueError("中断")):
            with self.assertRaisesRegex(ValueError, "中断"):
                captions(self.ep, "take", self.cache)
            self.assertFalse(list((self.cache / "captions" / self.ep.name).iterdir()))
            self.long.write_bytes(self.short.read_bytes())
            with self.assertRaisesRegex(ValueError, "长版"):
                captions(self.ep, "take", self.cache)


if __name__ == "__main__":
    unittest.main()
