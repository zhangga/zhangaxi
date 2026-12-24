"""Isolated end-to-end tests for dashboard Wan 2.2 vs MiniMax H3 workflow comparison."""
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

OPS = Path(__file__).resolve().parents[1]
for sub in ("scripts", "dashboard", "gpu-worker"):
    p = str(OPS / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import handoff
import render_queue
import server
import studio_compare
import worker


def _png_bytes(fill=64):
    def chunk(tag, raw):
        return struct.pack(">I", len(raw)) + tag + raw + struct.pack(">I", zlib.crc32(tag + raw))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes([fill]) * 24) * 8))
        + chunk(b"IEND", b"")
    )


class CompareRoutingAndGuardrails(unittest.TestCase):
    def _base_report(self):
        return {
            "schema_version": 2,
            "slug": "xm-ep04-hush-01-gifts-h3-best",
            "title": "[H3对比] 第一份礼物",
            "niche_id": "kids_sci",
            "column_id": "kids_story",
            "lane": "trial",
            "review_only": True,
            "publish_targets": [],
            "orientation": "vertical",
            "bgm": "none",
            "art_direction": "立体绘本",
            "characters": {"蓝豆": {"appearance": "蓝色小象"}},
            "render_engine": "minimax_h3",
            "h3_options": {"resolution": "768p", "keep_native_audio": True},
            "compare_of": {"slug": "xm-ep04-hush-01-gifts", "preset": "best"},
            "shots": [{"characters": ["蓝豆"], "first_frame": "keyframes/a.png", "video_prompt": "抬头", "wan_frames": 61}],
        }

    def test_handoff_validates_minimax_h3_production_and_last_frame(self):
        rep = self._base_report()
        handoff.validate(rep)

        # H3 template ships valid against handoff rules.
        template_rep = handoff.read(OPS / "templates/shot_pack_h3.json")
        handoff.validate(template_rep)
        self.assertEqual(handoff.frame_names(template_rep), [
            "keyframes/open-01-hook.png",
            "keyframes/open-02-end.png",
            "keyframes/open-02-start.png",
        ])

        # Production H3 reports (review_only=False) are allowed when publish_targets is valid.
        prod_rep = dict(rep, lane="production", review_only=False, publish_targets=[])
        handoff.validate(prod_rep)

        bad_opt = dict(rep, h3_options={"unknown_flag": True})
        with self.assertRaisesRegex(ValueError, "h3_options"):
            handoff.validate(bad_opt)

        # Optional last_frame is supported for minimax_h3 with first_frame, rejected for wan22 or invalid paths.
        fl_rep = dict(rep, shots=[{
            "characters": ["蓝豆"],
            "first_frame": "keyframes/a.png",
            "last_frame": "keyframes/b.png",
            "video_prompt": "过渡",
            "h3_frames": 90,
        }])
        handoff.validate(fl_rep)
        self.assertEqual(
            handoff.frame_receipt(fl_rep, {"keyframes/a.png": "sha-a", "keyframes/b.png": "sha-b"}),
            {"1": "sha-a", "1:last": "sha-b"},
        )

        wan_fl = {k: v for k, v in fl_rep.items() if k != "h3_options"}
        wan_fl["render_engine"] = "wan22"
        with self.assertRaisesRegex(ValueError, "last_frame"):
            handoff.validate(wan_fl)
        with self.assertRaisesRegex(ValueError, "last_frame"):
            handoff.validate(dict(rep, shots=[{
                "characters": ["蓝豆"],
                "image_prompt": "蓝豆",
                "last_frame": "keyframes/b.png",
                "video_prompt": "过渡",
                "h3_frames": 90,
            }]))
        with self.assertRaisesRegex(ValueError, "h3_frames"):
            handoff.validate(dict(rep, shots=[{
                "characters": ["蓝豆"],
                "first_frame": "keyframes/a.png",
                "video_prompt": "抬头",
                "h3_frames": 91,
            }]))

    def test_worker_routes_h3_jobs_without_affecting_wan22(self):
        class Args:
            engine = "wan22"
            h3_comfy_dir = None

        wan_rep = self._base_report()
        wan_rep.pop("render_engine")
        wan_rep.pop("h3_options")
        self.assertEqual(worker.job_engine_and_options(Args, wan_rep, sample=False), ("wan22", None))

        h3_rep = self._base_report()
        eng, opts = worker.job_engine_and_options(Args, h3_rep, sample=False)
        self.assertEqual(eng, "minimax_h3")
        self.assertEqual(opts["resolution"], "768p")
        self.assertTrue(opts["keep_native_audio"])

        h3_rep["review_only"] = False
        eng2, opts2 = worker.job_engine_and_options(Args, h3_rep, sample=False)
        self.assertEqual(eng2, "minimax_h3")
        self.assertEqual(opts2["resolution"], "768p")


class StudioCompareHTTPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.env = dict(
            os.environ,
            GIT_ALLOW_PROTOCOL="file",
            PYTHONUTF8="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        self.root = self.base / "mac" / "auto-media-ops"
        self.root.mkdir(parents=True)
        for part in ("scripts", "config", "gpu-worker"):
            shutil.copytree(OPS / part, self.root / part)
        self._run(self.base, "git", "init", "--bare", "server.git")
        self._run(self.root, "git", "init", "-b", "main", "..")
        self._run(self.root, "git", "add", ".")
        self._run(self.root, "git", "commit", "-m", "main")
        self._run(self.root, "git", "remote", "add", "origin", str(self.base / "server.git"))
        self._run(self.root, sys.executable, "scripts/render_queue.py", "init-branch", "--push")

        # Submit one completed Wan 2.2 base packet to the isolated queue.
        self.src_slug = "xm-ep04-hush-01-gifts"
        src_ep = self.root / "content/2026-12-21" / self.src_slug
        (src_ep / "keyframes").mkdir(parents=True)
        (src_ep / "keyframes/walk.png").write_bytes(_png_bytes(55))
        report = {
            "schema_version": 2,
            "slug": self.src_slug,
            "title": "第一份礼物",
            "niche_id": "kids_sci",
            "column_id": "kids_story",
            "lane": "trial",
            "review_only": True,
            "publish_targets": [],
            "orientation": "vertical",
            "render_profile": "noir_hd",
            "bgm": "none",
            "art_direction": "平安夜立体动画电影。",
            "characters": {"蓝豆": {"appearance": "蓝色小象"}},
            "shots": [{
                "characters": ["蓝豆"],
                "first_frame": "keyframes/walk.png",
                "video_prompt": "蓝豆轻轻踩在地板上。",
                "line": "",
                "subtitle": "",
                "sfx": "none",
                "wan_frames": 61,
                "seed": 123456,
            }],
        }
        (src_ep / "episode_script.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
        self._run(self.root, sys.executable, "scripts/render_queue.py", "submit", str(src_ep), "--push")
        self._simulate_gpu_delivery(self.src_slug, engine="wan22", elapsed=128.4, payload=b"WAN22-VIDEO-BYTES")

        for attr, value in (("ROOT", self.root), ("CONTENT_DIR", self.root / "content")):
            ctx = patch.object(server, attr, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        self.httpd = server.ReusableThreadingTCPServer(("127.0.0.1", 0), server.DashboardHandler)
        self.addCleanup(self.httpd.server_close)
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)
        self.port = self.httpd.server_address[1]
        self.headers = {
            "Content-Type": "application/json",
            "X-Story-Studio": "1",
            "Origin": f"http://127.0.0.1:{self.port}",
        }

    def _run(self, cwd, *args):
        res = subprocess.run(args, cwd=cwd, env=self.env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res.stdout

    def _simulate_gpu_delivery(self, slug, *, engine, elapsed, payload):
        gpu = self.base / f"gpu-{slug}"
        if not gpu.exists():
            self._run(self.base, "git", "clone", "-b", "render-queue", "server.git", str(gpu))
        job = gpu / "jobs" / slug
        mf = handoff.read(job / "manifest.json")
        rep = handoff.read(job / "episode_script.json")
        st = handoff.read(job / "status.json")
        delivery_dir = job / "delivery"
        delivery_dir.mkdir(exist_ok=True)
        (delivery_dir / "vertical.mp4").write_bytes(payload)
        (delivery_dir / "preview.png").write_bytes(_png_bytes(99))
        (delivery_dir / "subtitles.srt").write_text("", encoding="utf-8")
        files = {name: handoff.checksum(delivery_dir / name) for name in ("vertical.mp4", "preview.png", "subtitles.srt")}
        st.update(
            state="done",
            engine=engine,
            completed_shots=len(rep["shots"]),
            elapsed_sec=elapsed,
            first_frame_sha256=handoff.frame_receipt(rep, mf["first_frames"]),
            files=files,
            updated_at=handoff.now(),
        )
        handoff.write(job / "status.json", st)
        self._run(gpu, "git", "add", "-A")
        self._run(gpu, "git", "commit", "-m", f"worker: {slug} done")
        self._run(gpu, "git", "push", "origin", "render-queue")
        # Sync Mac worktree so local reads see the completed job.
        self._run(self.root / ".render-queue-wt", "git", "fetch", "origin", "render-queue")
        self._run(self.root / ".render-queue-wt", "git", "reset", "--hard", "origin/render-queue")

    def request(self, path, data=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(
                "POST" if data is not None else "GET",
                path,
                json.dumps(data).encode() if data is not None else None,
                self.headers if headers is None else headers,
            )
            resp = conn.getresponse()
            raw = resp.read()
            ctype = resp.getheader("Content-Type", "")
            return resp.status, json.loads(raw) if ctype.startswith("application/json") else raw
        finally:
            conn.close()

    def test_compare_api_security_submit_sync_and_range_stream(self):
        # 1. Cross-origin / missing-header POST must be blocked.
        self.assertEqual(self.request("/api/compare/run", {"source_slug": self.src_slug}, headers={})[0], 403)
        self.assertEqual(self.request("/api/compare/sync", {}, headers={"Origin": "http://evil.invalid"})[0], 403)

        # 2. Initial snapshot lists the completed Wan 2.2 packet.
        status, snap = self.request("/api/compare")
        self.assertEqual(status, 200)
        self.assertEqual(snap["summary"]["base_count"], 1)
        self.assertEqual(snap["summary"]["run_count"], 0)
        base_pair = snap["pairs"][0]
        self.assertEqual(base_pair["slug"], self.src_slug)
        self.assertEqual(base_pair["resolution"], "544×960")
        self.assertTrue(base_pair["playable"])

        # 3. Launch an H3 comparison job from the dashboard API.
        with patch.dict(os.environ, self.env):
            code, created = self.request("/api/compare/run", {
                "source_slug": self.src_slug,
                "preset": "upscale",
                "keep_native_audio": True,
            })
        self.assertEqual(code, 201, created)
        h3_slug = created["slug"]
        self.assertIn("-h3-upscale-audio", h3_slug)
        self.assertEqual(created["state"], "pending")

        # Duplicate preset launch generates a numbered sibling without overwriting the first job.
        with patch.dict(os.environ, self.env):
            code2, created2 = self.request("/api/compare/run", {
                "source_slug": self.src_slug,
                "preset": "upscale",
                "keep_native_audio": True,
            })
        self.assertEqual(code2, 201, created2)
        self.assertTrue(created2["slug"].endswith("-2"))

        # 4. Simulate Windows render machine delivering the H3 job, then sync via dashboard.
        self._simulate_gpu_delivery(h3_slug, engine="minimax_h3", elapsed=210.5, payload=b"MINIMAX-H3-24FPS-BYTES")
        with patch.dict(os.environ, self.env):
            code, synced = self.request("/api/compare/sync", {})
        self.assertEqual(code, 200, synced)
        self.assertGreaterEqual(synced["pulled"], 1)
        self.assertEqual(synced["compare"]["summary"]["ready_pairs"], 1)
        h3_run = next(r for r in synced["compare"]["runs"] if r["slug"] == h3_slug)
        self.assertEqual(h3_run["resolution"], "1152×2016")
        self.assertEqual(h3_run["fps"], 24)
        self.assertTrue(h3_run["keep_native_audio"])
        self.assertTrue(h3_run["playable"])

        # 5. Range streaming works for both left (Wan 2.2) and right (MiniMax H3) videos; traversal is blocked.
        self.assertEqual(
            self.request(h3_run["video_url"], headers={"Range": "bytes=0-6"}),
            (206, b"MINIMAX"),
        )
        self.assertEqual(
            self.request(base_pair["video_url"], headers={"Range": "bytes=0-4"}),
            (206, b"WAN22"),
        )
        self.assertEqual(self.request("/api/compare/media/../secret/vertical.mp4")[0], 404)
        self.assertEqual(self.request(f"/api/compare/media/{h3_slug}/episode_script.json")[0], 404)


if __name__ == "__main__":
    unittest.main()
