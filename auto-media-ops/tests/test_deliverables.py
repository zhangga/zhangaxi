"""Tests for standardized episode deliverables layout, approval gating, desktop hub sync, and dashboard discovery."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))
sys.path.insert(0, str(OPS / "dashboard"))

import deliverables  # noqa: E402
import server  # noqa: E402


def _make_episode(
    content_dir: Path,
    date_str: str,
    slug: str,
    with_storyboard: bool = True,
    **overrides,
) -> Path:
    ep = content_dir / date_str / slug
    ep.mkdir(parents=True, exist_ok=True)
    report = {
        "schema_version": 2,
        "slug": slug,
        "episode": "EP02",
        "title": "乌鸦喝水",
        "niche_id": "kids_sci",
        "column_id": "kids_story",
        "lane": "production",
        "review_only": False,
        "publish_targets": ["douyin"],
        **overrides,
    }
    (ep / "episode_script.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    if with_storyboard:
        (ep / "index.html").write_text("<html></html>", encoding="utf-8")
    return ep


def _write_approval(ep: Path, files_map: dict[str, bytes], via_queue_delivery: bool = False) -> None:
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files_map.items()}
    (ep / "video").mkdir(parents=True, exist_ok=True)
    if via_queue_delivery:
        meta = {
            "slug": ep.name,
            "state": "approved",
            "revision": "a1b2c3d4e5f60718",
            "files": hashes,
        }
        (ep / "video" / "delivery.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    else:
        meta = {
            "slug": ep.name,
            "approved": True,
            "review_only": False,
            "sha256": hashes,
        }
        (ep / "video" / "release.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


class DeliverablesTests(unittest.TestCase):
    def test_init_boundary_approval_and_managed_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content_dir = root / "content"
            hub_dir = root / "deliverables"

            # 1. Wrong channel rejected
            old = _make_episode(content_dir, "2026-12-22", "old-channel", niche_id="life_ai", column_id="life_ai_hot")
            _write_approval(old, {"v.mp4": b"ok"})
            with self.assertRaises(ValueError):
                deliverables.init_episode(old, content_dir=content_dir, hub_dir=hub_dir)

            # 2. Path outside content/YYYY-MM-DD/<slug> (e.g. render-queue job dir) rejected
            queue_job = root / "queue" / "jobs" / "demo-job"
            queue_job.mkdir(parents=True)
            (queue_job / "episode_script.json").write_text(
                json.dumps({
                    "slug": "demo-job",
                    "niche_id": "kids_sci",
                    "column_id": "kids_story",
                    "lane": "production",
                    "review_only": False,
                }),
                encoding="utf-8",
            )
            _write_approval(queue_job, {"v.mp4": b"ok"})
            with self.assertRaises(ValueError):
                deliverables.init_episode(queue_job, content_dir=content_dir, hub_dir=hub_dir)
            self.assertFalse((queue_job / "deliverables").exists())

            # 3. Symlinked episode dir escaping content/ rejected
            outside = root / "outside-ep"
            outside.mkdir()
            (outside / "episode_script.json").write_text(
                json.dumps({
                    "slug": "sym-ep",
                    "niche_id": "kids_sci",
                    "column_id": "kids_story",
                    "lane": "production",
                    "review_only": False,
                }),
                encoding="utf-8",
            )
            _write_approval(outside, {"v.mp4": b"ok"})
            sym_ep = content_dir / "2026-12-22" / "sym-ep"
            sym_ep.parent.mkdir(parents=True, exist_ok=True)
            sym_ep.symlink_to(outside)
            with self.assertRaises(ValueError):
                deliverables.init_episode(sym_ep, content_dir=content_dir, hub_dir=hub_dir)

            # 4. Review-only or unapproved episode rejected
            trial_ep = _make_episode(content_dir, "2026-12-22", "xiaoman-blue-ep02-trial", review_only=True, lane="trial")
            with self.assertRaises(ValueError):
                deliverables.init_episode(trial_ep, content_dir=content_dir, hub_dir=hub_dir)

            unapproved_ep = _make_episode(content_dir, "2026-12-22", "xiaoman-blue-ep02-unapproved")
            with self.assertRaises(ValueError):
                deliverables.init_episode(unapproved_ep, content_dir=content_dir, hub_dir=hub_dir)

            # 5. Approved episode succeeds and has no trailing spaces in generated README
            ep = _make_episode(content_dir, "2026-12-22", "xiaoman-blue-ep02-crow")
            _write_approval(ep, {"EP02-35s.mp4": b"approved-mp4"}, via_queue_delivery=True)
            deliv = deliverables.init_episode(ep, content_dir=content_dir, hub_dir=hub_dir)
            self.assertTrue((deliv / "videos" / "mobile-feishu").is_dir())
            self.assertTrue((deliv / "covers").is_dir())
            self.assertTrue((deliv / "copy").is_dir())
            readme_text = (deliv / "README.md").read_text(encoding="utf-8")
            self.assertFalse(any(line.endswith(" ") or line.endswith("\t") for line in readme_text.splitlines()))
            (deliv / "videos" / "EP02-35s.mp4").write_bytes(b"approved-mp4")

            shortcut = hub_dir / "EP02-乌鸦喝水"
            self.assertTrue(shortcut.is_symlink())
            self.assertEqual(shortcut.resolve(), deliv.resolve())
            self.assertFalse(os.path.isabs(os.readlink(shortcut)))

            # 6. Stale managed symlinks cleaned; real files & user-created symlinks untouched
            stale = hub_dir / "EP99-broken"
            stale.symlink_to("../content/2026-12-99/missing/deliverables")
            user_notes_target = root / "my-notes"
            user_notes_target.mkdir()
            user_link = hub_dir / "notes"
            user_link.symlink_to(user_notes_target)
            note = hub_dir / "keep-me.txt"
            note.write_text("ok", encoding="utf-8")

            items = deliverables.sync_hub(content_dir=content_dir, hub_dir=hub_dir)
            self.assertEqual([i["slug"] for i in items], ["xiaoman-blue-ep02-crow"])
            self.assertFalse(stale.is_symlink())
            self.assertTrue(user_link.is_symlink())
            self.assertEqual(user_link.resolve(), user_notes_target.resolve())
            self.assertTrue(note.is_file())

            # 7. Mixing an unapproved video into deliverables blocks sync_hub exposure
            (deliv / "videos" / "unapproved-cut.mp4").write_bytes(b"different-cut")
            items_after_mix = deliverables.sync_hub(content_dir=content_dir, hub_dir=hub_dir)
            self.assertEqual(items_after_mix, [])
            self.assertFalse(shortcut.is_symlink())

    def test_dashboard_approval_gating_no_storyboard_queue_merge_and_mov(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content_dir = root / "content"
            hub_dir = root / "deliverables"
            queue_dir = root / "queue"

            # Episode A: Approved deliverables with .mov and NO index.html, plus matching render-queue job
            mov_bytes = b"\x00\x00\x00\x14ftypqt  \x00\x00\x02\x00qt  "
            ep_approved = _make_episode(
                content_dir,
                "2026-12-22",
                "xiaoman-blue-ep02-crow",
                with_storyboard=False,
                episode="EP02",
                title="乌鸦喝水",
            )
            _write_approval(ep_approved, {"EP02-35s-高清.mov": mov_bytes}, via_queue_delivery=False)
            deliv = deliverables.init_episode(ep_approved, content_dir=content_dir, hub_dir=hub_dir)
            (deliv / "videos" / "EP02-35s-高清.mov").write_bytes(mov_bytes)
            (deliv / "covers" / "01-竖封面3x4.jpg").write_bytes(b"jpg")
            (deliv / "发布文案-分块复制.md").write_text("# 文案", encoding="utf-8")

            # Add matching render-queue job with same slug
            rev = "0123456789abcdef"
            qjob = queue_dir / "jobs" / "xiaoman-blue-ep02-crow"
            qjob.mkdir(parents=True)
            (qjob / "episode_script.json").write_text(
                (ep_approved / "episode_script.json").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (qjob / "status.json").write_text(
                json.dumps({"state": "approved", "revision": rev, "completed_shots": 5, "total_shots": 5}),
                encoding="utf-8",
            )
            q_rev_vid = ep_approved / "video" / "review" / rev / "vertical.mp4"
            q_rev_vid.parent.mkdir(parents=True)
            q_rev_vid.write_bytes(b"queue-review-mp4")

            # Episode B: Review-only episode with unapproved review.json cut copied into deliverables/
            ep_review = _make_episode(
                content_dir,
                "2026-12-20",
                "xiaoman-blue-ep01-review",
                episode="EP01",
                title="审看稿",
                review_only=True,
                lane="trial",
            )
            review_vid_bytes = b"review-only-hd"
            review_meta = ep_review / "video" / "review" / "magic-shelf" / "review.json"
            review_meta.parent.mkdir(parents=True)
            review_meta.write_text(
                json.dumps({
                    "review_only": True,
                    "approved": False,
                    "sha256": {"EP01.mp4": hashlib.sha256(review_vid_bytes).hexdigest()},
                }),
                encoding="utf-8",
            )
            unapproved_deliv_vid = ep_review / "deliverables" / "videos" / "EP01-HD.mp4"
            unapproved_deliv_vid.parent.mkdir(parents=True)
            unapproved_deliv_vid.write_bytes(review_vid_bytes)
            (ep_review / "deliverables" / "发布文案-分块复制.md").write_text("# 审看文案", encoding="utf-8")

            # Episode C: Legacy review structure without deliverables/
            ep_legacy = _make_episode(
                content_dir,
                "2026-12-19",
                "xiaoman-blue-ep00-legacy",
                with_storyboard=False,
                episode="EP00",
                title="旧结构",
                review_only=True,
                lane="trial",
            )
            legacy_vid = ep_legacy / "video" / "review" / "magic-shelf" / "feishu-ep00" / "mobile" / "EP00-35s.mp4"
            legacy_vid.parent.mkdir(parents=True)
            legacy_vid.write_bytes(b"legacy-mp4")

            with patch.multiple(server, CONTENT_DIR=content_dir, DELIVERABLES_HUB=hub_dir, RENDER_QUEUE_WT=queue_dir):
                idx = server.scan_content_index()
                self.assertTrue(idx["xiaoman-blue-ep02-crow"]["has_deliverables"])
                self.assertTrue(idx["xiaoman-blue-ep02-crow"]["has_video"])
                self.assertTrue(idx["xiaoman-blue-ep02-crow"]["release_ready"])
                self.assertFalse(idx["xiaoman-blue-ep01-review"]["release_ready"])

                kit = server.get_content_kit("2026-12-22", "xiaoman-blue-ep02-crow")
                self.assertIsNotNone(kit)
                self.assertTrue(kit["release_ready"])
                self.assertEqual(kit["videos"][0]["name"], "EP02-35s-高清.mov")
                self.assertEqual(kit["images"][0]["category"], "终版封面")
                self.assertEqual(kit["docs"][0]["name"], "发布文案-分块复制.md")
                self.assertEqual(kit["deliverables_dir"], str(hub_dir / "EP02-乌鸦喝水"))

                reviews = server.build_review_payload(idx)
                by_slug = {r["slug"]: r for r in reviews}

                # Approved episode without index.html + with same-slug queue job keeps deliverables priority
                r_approved = by_slug["xiaoman-blue-ep02-crow"]
                self.assertTrue(r_approved["release_ready"])
                self.assertIsNone(r_approved["storyboard"])
                self.assertIn("deliverables/videos/", r_approved["videos"][0])
                self.assertTrue(r_approved["videos"][0].endswith(".mov"))
                self.assertEqual(r_approved["deliverables_dir"], str(hub_dir / "EP02-乌鸦喝水"))
                self.assertEqual(len(r_approved["covers"]), 1)
                self.assertIsNotNone(r_approved["copy_url"])

                # Review-only episode keeps playback, but locks publishing dir and copy URL
                r_review = by_slug["xiaoman-blue-ep01-review"]
                self.assertTrue(r_review["review_only"])
                self.assertFalse(r_review["release_ready"])
                self.assertIsNone(r_review["deliverables_dir"])
                self.assertIsNone(r_review["copy_url"])
                self.assertEqual(len(r_review["videos"]), 1)

                # Legacy episode without index.html still shows up via review videos
                r_legacy = by_slug["xiaoman-blue-ep00-legacy"]
                self.assertFalse(r_legacy["release_ready"])
                self.assertIn("feishu-ep00/mobile/EP00-35s.mp4", r_legacy["videos"][0])

                # HTTP /media/ route serves .mov with video/quicktime and supports Range 206
                httpd = socketserver.TCPServer(("127.0.0.1", 0), server.DashboardHandler)
                port = httpd.server_address[1]
                t = threading.Thread(target=httpd.serve_forever, daemon=True)
                t.start()
                try:
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", r_approved["videos"][0])
                    resp = conn.getresponse()
                    body = resp.read()
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.getheader("Content-Type"), "video/quicktime")
                    self.assertEqual(body, mov_bytes)

                    conn.request("GET", r_approved["videos"][0], headers={"Range": "bytes=0-7"})
                    resp2 = conn.getresponse()
                    part = resp2.read()
                    self.assertEqual(resp2.status, 206)
                    self.assertEqual(part, mov_bytes[:8])
                    conn.close()
                finally:
                    httpd.shutdown()
                    httpd.server_close()


if __name__ == "__main__":
    unittest.main()
