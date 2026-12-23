"""Per-episode desktop review and release shortcuts, using only temporary files."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import deliverables as d  # noqa: E402


REVISION = "magic-shelf"
LABEL = "EP02-乌鸦喝水"
HD = "videos/EP02-41.5s-抖音快手视频号-高清.mp4"
MOBILE = "videos/mobile-feishu/EP02-41.5s-飞书手机版.mp4"
COVER = "covers/02-横封面4x3-抖音.jpg"
FILES = (
    "README.md",
    "发布文案-分块复制.md",
    HD,
    "videos/EP02-73s-B站-高清.mp4",
    MOBILE,
    "videos/mobile-feishu/EP02-73s-B站-飞书手机版.mp4",
    "subtitles/EP02-41.5s.srt",
    "subtitles/EP02-73s.srt",
    "covers/01-竖封面3x4-抖音快手视频号.jpg",
    COVER,
    "covers/03-横封面16x9-B站.jpg",
    "copy/01-抖音.txt",
    "copy/02-快手.txt",
    "copy/03-视频号.txt",
    "copy/04-B站.txt",
)


class EpisodeOrganizationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.content = self.root / "content"
        self.hub = self.root / "deliverables"
        self.desktop = self.root / "Desktop"
        self.desktop.mkdir()
        self.ep = self.content / "2026-12-22" / "xiaoman-blue-ep02-crow"
        self.staging = self.ep / "video" / "review" / REVISION / "deliverables-staging"
        self.final = self.ep / "deliverables"
        self.review_link = self.desktop / "小满和蓝豆-视频审看" / LABEL
        self.release_link = self.desktop / "小满和蓝豆-正式发布" / LABEL
        self.receipt = self.ep / "video" / "release.json"
        self.data = {name: f"fixture: {name}".encode() for name in FILES}
        for name, contents in self.data.items():
            path = self.staging / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents)
        self.write_report()

    def write_report(self, **overrides):
        report = {
            "schema_version": 2,
            "slug": self.ep.name,
            "episode": "EP02",
            "title": "乌鸦喝水",
            "niche_id": "kids_sci",
            "column_id": "kids_story",
            "lane": "production",
            "review_only": False,
            "publish_targets": ["douyin"],
            **overrides,
        }
        (self.ep / "episode_script.json").write_text(json.dumps(report), encoding="utf-8")

    def fixture_receipt(self):
        hashes = {
            Path(name).name: hashlib.sha256(data).hexdigest()
            for name, data in self.data.items() if name.endswith(".mp4")
        }
        receipt = {"slug": self.ep.name, "approved": True, "review_only": False, "sha256": hashes}
        self.receipt.write_text(json.dumps(receipt), encoding="utf-8")

    def organize(self, revision=REVISION):
        return d.organize_episode(
            self.ep, revision, content_dir=self.content, hub_dir=self.hub, desktop=self.desktop
        )

    def assert_no_release(self):
        for path in (self.final, self.hub / LABEL, self.release_link):
            self.assertFalse(os.path.lexists(path), path)

    def test_without_receipt_only_review_shortcut_is_created(self):
        for _ in range(2):
            self.assertEqual(self.organize(), self.review_link)
            self.assertTrue(self.review_link.is_symlink())
            self.assertTrue(self.review_link.samefile(self.staging))
            self.assertEqual((self.review_link / HD).read_bytes(), self.data[HD])
            self.assertFalse(self.receipt.exists())
            self.assert_no_release()

    def test_trial_stays_in_review_even_with_matching_receipt(self):
        self.write_report(lane="trial", review_only=True, publish_targets=[])
        self.fixture_receipt()
        self.assertEqual(self.organize(), self.review_link)
        self.assert_no_release()

    def test_matching_receipt_copies_complete_kit_and_repeat_is_safe(self):
        self.fixture_receipt()
        for _ in range(2):
            self.assertEqual(self.organize(), self.hub / LABEL)
            self.assertTrue(self.final.is_dir())
            self.assertFalse(self.final.is_symlink())
            for link in (self.hub / LABEL, self.release_link):
                self.assertTrue(link.samefile(self.final))
            for name, contents in self.data.items():
                self.assertEqual((self.release_link / name).read_bytes(), contents)
                self.assertFalse((self.final / name).samefile(self.staging / name))
            self.assertTrue(d.inspect_approval(self.ep)["release_ready"])

    def test_changed_mobile_video_does_not_release_otherwise_matching_kit(self):
        self.fixture_receipt()
        (self.staging / MOBILE).write_bytes(b"new mobile encode")
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_staging_changes_cannot_overwrite_existing_release(self):
        self.fixture_receipt()
        self.organize()
        (self.staging / COVER).write_bytes(b"different cover")
        with self.assertRaises(ValueError):
            self.organize()
        self.assertEqual((self.release_link / COVER).read_bytes(), self.data[COVER])

    def test_review_shortcut_follows_selected_revision_in_same_episode(self):
        self.organize()
        next_revision = self.staging.parent.with_name("opening-extended")
        self.staging.parent.rename(next_revision)
        self.assertEqual(self.organize(next_revision.name), self.review_link)
        self.assertTrue(self.review_link.samefile(next_revision / "deliverables-staging"))
        self.assert_no_release()

    def test_existing_user_shortcut_is_left_alone(self):
        destination = self.root / "my-notes"
        destination.mkdir()
        self.review_link.parent.mkdir()
        self.review_link.symlink_to(destination, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.organize()
        self.assertTrue(self.review_link.samefile(destination))
        self.assert_no_release()

    def test_missing_cover_is_rejected(self):
        (self.staging / COVER).unlink()
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_extra_old_cut_is_rejected(self):
        (self.staging / "videos/EP02-35s-抖音快手视频号-高清.mp4").write_bytes(b"stale")
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_mismatched_subtitles_are_rejected(self):
        (self.staging / "subtitles/EP02-41.5s.srt").rename(self.staging / "subtitles/EP02-35s.srt")
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_working_files_cannot_join_the_kit(self):
        self.fixture_receipt()
        (self.staging / "encode.sh").write_text("unused")
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_revision_cannot_escape_review_root(self):
        outside = self.root / "other"
        self.staging.parent.rename(outside)
        relative = os.path.relpath(outside, self.ep / "video" / "review")
        for revision in (relative, str(outside)):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                self.organize(revision)
        self.assert_no_release()

    def test_linked_revision_is_rejected(self):
        outside = self.root / "other"
        revision = self.staging.parent
        revision.rename(outside)
        revision.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.organize()
        self.assert_no_release()

    def test_linked_file_is_rejected_even_if_payload_matches(self):
        self.fixture_receipt()
        outside = self.root / "other.mp4"
        (self.staging / HD).rename(outside)
        (self.staging / HD).symlink_to(outside)
        with self.assertRaises(ValueError):
            self.organize()
        self.assertEqual(outside.read_bytes(), self.data[HD])
        self.assert_no_release()


if __name__ == "__main__":
    unittest.main()
