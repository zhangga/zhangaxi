"""Tests for standardized episode deliverables layout, desktop hub sync, and dashboard discovery."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))
sys.path.insert(0, str(OPS / "dashboard"))

import deliverables  # noqa: E402
import server  # noqa: E402


def _make_episode(content_dir: Path, date_str: str, slug: str, **overrides) -> Path:
    ep = content_dir / date_str / slug
    ep.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": 2,
        "slug": slug,
        "episode": "EP02",
        "title": "乌鸦喝水",
        "niche_id": "kids_sci",
        "column_id": "kids_story",
        "review_only": True,
        "publish_targets": [],
        **overrides,
    }
    (ep / "episode_script.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    (ep / "index.html").write_text("<html></html>", encoding="utf-8")
    return ep


class DeliverablesTests(unittest.TestCase):
    def test_init_sync_and_channel_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content_dir = root / "content"
            hub_dir = root / "deliverables"

            ep = _make_episode(content_dir, "2026-12-22", "xiaoman-blue-ep02-crow")
            old = _make_episode(content_dir, "2026-12-22", "old-channel", niche_id="life_ai", column_id="life_ai_hot")
            (old / "deliverables").mkdir()

            with self.assertRaises(ValueError):
                deliverables.init_episode(old, content_dir=content_dir, hub_dir=hub_dir)

            deliv = deliverables.init_episode(ep, content_dir=content_dir, hub_dir=hub_dir)
            self.assertTrue((deliv / "videos" / "mobile-feishu").is_dir())
            self.assertTrue((deliv / "covers").is_dir())
            self.assertTrue((deliv / "copy").is_dir())
            self.assertTrue((deliv / "README.md").is_file())

            shortcut = hub_dir / "EP02-乌鸦喝水"
            self.assertTrue(shortcut.is_symlink())
            self.assertEqual(shortcut.resolve(), deliv.resolve())
            self.assertFalse(os.path.isabs(os.readlink(shortcut)))

            # Stale symlinks are cleaned up, real files untouched
            stale = hub_dir / "EP99-broken"
            stale.symlink_to("../content/2026-12-99/missing/deliverables")
            note = hub_dir / "keep-me.txt"
            note.write_text("ok", encoding="utf-8")

            items = deliverables.sync_hub(content_dir=content_dir, hub_dir=hub_dir)
            self.assertEqual([i["slug"] for i in items], ["xiaoman-blue-ep02-crow"])
            self.assertFalse(stale.is_symlink())
            self.assertTrue(note.is_file())

    def test_dashboard_prefers_deliverables_and_falls_back_to_legacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content_dir = root / "content"
            hub_dir = root / "deliverables"
            queue_dir = root / "queue"

            ep_new = _make_episode(content_dir, "2026-12-22", "xiaoman-blue-ep02-crow", episode="EP02", title="乌鸦喝水")
            deliv = deliverables.init_episode(ep_new, content_dir=content_dir, hub_dir=hub_dir)
            (deliv / "videos" / "EP02-35s-高清.mp4").write_bytes(b"mp4")
            (deliv / "covers" / "01-竖封面3x4.jpg").write_bytes(b"jpg")
            (deliv / "发布文案-分块复制.md").write_text("# 文案", encoding="utf-8")

            ep_old = _make_episode(content_dir, "2026-12-20", "xiaoman-blue-ep01-legacy", episode="EP01", title="旧结构")
            legacy_vid = ep_old / "video" / "review" / "magic-shelf" / "feishu-ep01" / "mobile" / "EP01-35s.mp4"
            legacy_vid.parent.mkdir(parents=True)
            legacy_vid.write_bytes(b"mp4")

            with patch.multiple(server, CONTENT_DIR=content_dir, DELIVERABLES_HUB=hub_dir, RENDER_QUEUE_WT=queue_dir):
                idx = server.scan_content_index()
                self.assertTrue(idx["xiaoman-blue-ep02-crow"]["has_deliverables"])
                self.assertTrue(idx["xiaoman-blue-ep02-crow"]["has_video"])
                self.assertGreaterEqual(idx["xiaoman-blue-ep02-crow"]["image_count"], 1)

                kit = server.get_content_kit("2026-12-22", "xiaoman-blue-ep02-crow")
                self.assertIsNotNone(kit)
                self.assertEqual(kit["videos"][0]["name"], "EP02-35s-高清.mp4")
                self.assertEqual(kit["images"][0]["category"], "终版封面")
                self.assertEqual(kit["docs"][0]["name"], "发布文案-分块复制.md")
                self.assertEqual(kit["deliverables_dir"], str(hub_dir / "EP02-乌鸦喝水"))

                reviews = server.build_review_payload(idx)
                by_slug = {r["slug"]: r for r in reviews}
                self.assertIn("deliverables/videos/", by_slug["xiaoman-blue-ep02-crow"]["videos"][0])
                self.assertEqual(by_slug["xiaoman-blue-ep02-crow"]["deliverables_dir"], str(hub_dir / "EP02-乌鸦喝水"))
                self.assertEqual(len(by_slug["xiaoman-blue-ep02-crow"]["covers"]), 1)
                self.assertIsNotNone(by_slug["xiaoman-blue-ep02-crow"]["copy_url"])
                self.assertIn("feishu-ep01/mobile/EP01-35s.mp4", by_slug["xiaoman-blue-ep01-legacy"]["videos"][0])


if __name__ == "__main__":
    unittest.main()
