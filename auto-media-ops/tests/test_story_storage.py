"""Safety, eligibility, hardlink accounting, and HTTP tests for story_storage."""
from __future__ import annotations

import hashlib
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
for sub in ("scripts", "dashboard"):
    p = str(OPS / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import server
import story_jobs
import story_storage as storage


def write_bytes(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class StoryStorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = story_jobs.Store(self.root / "state/story-service", self.root / "content")

    def _make_episode(self, day: str, slug: str, episode: str, *, released: bool = False, job_state: str | None = None,
                      busy: bool = False) -> Path:
        ep = self.root / "content" / day / slug
        ep.mkdir(parents=True, exist_ok=True)
        report = {
            "slug": slug, "episode": episode, "title": f"故事 {episode}",
            "niche_id": "kids_sci", "column_id": "kids_story",
            "lane": "production", "review_only": False,
        }
        (ep / "episode_script.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        (ep / "script.md").write_text("# Script\n", encoding="utf-8")
        (ep / "master_brief.md").write_text("# Brief\n", encoding="utf-8")

        # Staged review cut + inspect media + tiny notes + work scratch
        cut = ep / "video/review/cut-01"
        write_bytes(cut / "deliverables-staging/videos/EP01-40s-高清.mp4", b"A" * 2048)
        write_bytes(cut / "creative-review.json", b'{"version":1}')
        write_bytes(cut / "inspect/long-hd.rgb", b"R" * 1_200_000)
        write_bytes(cut / "inspect/frame-01.jpg", b"J" * 50_000)
        write_bytes(cut / "inspect/finding.md", b"# audit notes\n")
        write_bytes(ep / "video/review/work/finish01/temp.rgb", b"W" * 500_000)

        # Shared RIFE & captions caches (with hard-linked PNG in captions)
        write_bytes(self.root / "state/story-service/rife" / slug / "shot.mp4", b"F" * 400_000)
        cap_dir = self.root / "state/story-service/captions" / slug / "seq"
        first_png = write_bytes(cap_dir / "element-0000.png", b"P" * 100_000)
        os.link(first_png, cap_dir / "element-0001.png")
        os.link(first_png, cap_dir / "element-0002.png")

        if released:
            vid = write_bytes(ep / "deliverables/videos/EP01-40s-高清.mp4", b"A" * 2048)
            digest = hashlib.sha256(vid.read_bytes()).hexdigest()
            (ep / "video/release.json").write_text(json.dumps({
                "slug": slug, "approved": True, "lane": "production", "review_only": False,
                "files": {"videos/EP01-40s-高清.mp4": digest},
            }), encoding="utf-8")

        if job_state is not None:
            jid = hashlib.sha256(slug.encode()).hexdigest()[:12]
            job = dict(id=jid, day=day, slug=slug, episode=episode, title=f"故事 {episode}",
                       state=job_state, busy=busy, updated=story_jobs.now(), packages=[], receipts={})
            with self.store.tx() as db:
                db.execute("INSERT INTO jobs VALUES(?,?,?)", (jid, "src-" + slug, json.dumps(job)))
        return ep

    def test_snapshot_dedupes_hardlinks_and_enforces_episode_protection_rules(self):
        self._make_episode("2026-12-21", "xiaoman-blue-ep04-done", "EP04", released=True)
        self._make_episode("2026-12-23", "xiaoman-blue-ep05-review", "EP05", released=False, job_state="review")
        self._make_episode("2026-12-24", "xiaoman-blue-ep06-active", "EP06", released=False, job_state="edit", busy=True)
        self._make_episode("2026-12-24", "xiaoman-blue-ep07-cancel", "EP07", released=False, job_state="cancelled")

        snap = storage.storage_snapshot(self.root)
        by_ep = {e["episode"]: e for e in snap["episodes"]}

        # Hard-linked captions PNG (3 links to 100_000 bytes) counts as 100_000, NOT 300_000
        self.assertEqual(by_ep["EP04"]["categories"]["captions_cache"]["bytes"], 100_000)

        # Released (EP04) and cancelled (EP07) allow all 4 categories
        for ep_no in ("EP04", "EP07"):
            self.assertFalse(by_ep[ep_no]["locked"])
            for cat in storage.CATEGORIES:
                self.assertTrue(by_ep[ep_no]["categories"][cat]["eligible"], (ep_no, cat))

        # Active/busy (EP06) locks ALL categories
        self.assertTrue(by_ep["EP06"]["locked"])
        self.assertEqual(by_ep["EP06"]["reclaimable_bytes"], 0)
        for cat in storage.CATEGORIES:
            self.assertFalse(by_ep["EP06"]["categories"][cat]["eligible"])

        # Unapproved review (EP05) allows ONLY inspect_media; protects work/rife/captions
        self.assertFalse(by_ep["EP05"]["locked"])
        self.assertTrue(by_ep["EP05"]["categories"]["inspect_media"]["eligible"])
        for protected in ("work_scratch", "rife_cache", "captions_cache"):
            self.assertFalse(by_ep["EP05"]["categories"][protected]["eligible"])

        # No host absolute paths leaked in snapshot
        self.assertNotIn(str(self.root), json.dumps(snap))

    def test_clean_preserves_deliverables_staging_notes_and_resists_symlinks(self):
        ep4 = self._make_episode("2026-12-21", "xiaoman-blue-ep04-done", "EP04", released=True)
        ep5 = self._make_episode("2026-12-23", "xiaoman-blue-ep05-review", "EP05", released=False, job_state="review")
        ep6 = self._make_episode("2026-12-24", "xiaoman-blue-ep06-active", "EP06", released=False, job_state="wait")

        # Plant a symlink pointing outside the episode inside work/ and inspect/
        outside = write_bytes(self.root / "precious-outside.txt", b"DO NOT DELETE")
        (ep4 / "video/review/work/escape.txt").symlink_to(outside)
        (ep4 / "video/review/cut-01/inspect/escape.rgb").symlink_to(outside)

        # Dry-run deletes nothing
        dry = storage.clean_storage(self.root, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertGreater(dry["freed_bytes"], 0)
        self.assertTrue((ep4 / "video/review/work/finish01/temp.rgb").exists())

        # Real clean across all eligible episodes
        res = storage.clean_storage(self.root, dry_run=False)
        self.assertTrue(res["ok"])
        self.assertGreater(res["freed_bytes"], 0)

        # EP04: scratch/caches/inspect media gone, formal deliverables + staging + notes + outside target intact
        self.assertFalse((ep4 / "video/review/work").exists())
        self.assertFalse((ep4 / "video/review/cut-01/inspect/long-hd.rgb").exists())
        self.assertFalse((ep4 / "video/review/cut-01/inspect/frame-01.jpg").exists())
        self.assertFalse((self.root / "state/story-service/rife/xiaoman-blue-ep04-done").exists())
        self.assertFalse((self.root / "state/story-service/captions/xiaoman-blue-ep04-done").exists())
        self.assertTrue((ep4 / "video/review/cut-01/inspect/finding.md").is_file())
        self.assertTrue((ep4 / "deliverables/videos/EP01-40s-高清.mp4").is_file())
        self.assertTrue((ep4 / "video/release.json").is_file())
        self.assertTrue((ep4 / "video/review/cut-01/deliverables-staging/videos/EP01-40s-高清.mp4").is_file())
        self.assertTrue((ep4 / "video/review/cut-01/creative-review.json").is_file())
        self.assertTrue(outside.is_file())

        # EP05 (review): inspect media cleaned, work & rife & captions preserved
        self.assertFalse((ep5 / "video/review/cut-01/inspect/long-hd.rgb").exists())
        self.assertTrue((ep5 / "video/review/work/finish01/temp.rgb").is_file())
        self.assertTrue((self.root / "state/story-service/rife/xiaoman-blue-ep05-review/shot.mp4").is_file())
        self.assertTrue((self.root / "state/story-service/captions/xiaoman-blue-ep05-review/seq/element-0000.png").is_file())

        # EP06 (active wait): completely untouched
        self.assertTrue((ep6 / "video/review/cut-01/inspect/long-hd.rgb").is_file())
        self.assertTrue((ep6 / "video/review/work/finish01/temp.rgb").is_file())

    def test_prune_inspect_raw_only_removes_large_raw_dumps(self):
        ep = self._make_episode("2026-12-24", "xiaoman-blue-ep08-prune", "EP08")
        tiny_raw = write_bytes(ep / "video/review/cut-01/inspect/tiny.rgb", b"x" * 100)
        res = storage.prune_inspect_raw(ep)
        self.assertEqual(res["files"], 1)
        self.assertEqual(res["bytes"], 1_200_000)
        self.assertFalse((ep / "video/review/cut-01/inspect/long-hd.rgb").exists())
        self.assertTrue(tiny_raw.is_file())
        self.assertTrue((ep / "video/review/cut-01/inspect/frame-01.jpg").is_file())
        self.assertTrue((ep / "video/review/work/finish01/temp.rgb").is_file())

    def test_storage_http_endpoints_require_local_auth_and_confirm(self):
        ep = self._make_episode("2026-12-21", "xiaoman-blue-ep04-http", "EP04", released=True)
        for attr, value in (("ROOT", self.root), ("CONTENT_DIR", self.root / "content")):
            ctx = patch.object(server, attr, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        httpd = server.ReusableThreadingTCPServer(("127.0.0.1", 0), server.DashboardHandler)
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]
        headers = {
            "Content-Type": "application/json",
            "X-Story-Studio": "1",
            "Origin": f"http://127.0.0.1:{port}",
        }

        def req(method: str, path: str, body=None, hdrs=None):
            conn = HTTPConnection("127.0.0.1", port, timeout=4)
            try:
                conn.request(method, path, json.dumps(body).encode() if body is not None else None,
                             headers if hdrs is None else hdrs)
                resp = conn.getresponse()
                return resp.status, json.loads(resp.read())
            finally:
                conn.close()

        code, snap = req("GET", "/api/studio/storage")
        self.assertEqual(code, 200)
        self.assertGreater(snap["summary"]["reclaimable_bytes"], 0)
        self.assertNotIn(str(self.root), json.dumps(snap))

        # Reject missing auth headers & missing confirm flag
        self.assertEqual(req("POST", "/api/studio/storage/clean", {"confirm": True}, {})[0], 403)
        self.assertEqual(req("POST", "/api/studio/storage/clean", {"episodes": ["2026-12-21/xiaoman-blue-ep04-http"]})[0], 400)
        self.assertEqual(req("POST", "/api/studio/storage/clean", {"confirm": True, "episodes": ["../escape"]})[0], 400)

        # Dry-run succeeds without confirm
        code, dry = req("POST", "/api/studio/storage/clean", {"dry_run": True})
        self.assertEqual(code, 200)
        self.assertTrue(dry["dry_run"])
        self.assertTrue((ep / "video/review/work/finish01/temp.rgb").is_file())

        # Confirmed clean deletes eligible scratch and returns updated 0 reclaimable
        code, done = req("POST", "/api/studio/storage/clean", {"confirm": True})
        self.assertEqual(code, 200)
        self.assertGreater(done["freed_bytes"], 0)
        self.assertEqual(done["storage"]["summary"]["reclaimable_bytes"], 0)
        self.assertFalse((ep / "video/review/work").exists())
        self.assertTrue((ep / "deliverables/videos/EP01-40s-高清.mp4").is_file())


if __name__ == "__main__":
    unittest.main()
