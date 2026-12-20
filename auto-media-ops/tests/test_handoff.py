"""Exercise the public CLIs with isolated repos. No production remotes or model downloads."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))
from handoff import manifest


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class Handoff(unittest.TestCase):
    def run_cmd(self, cwd, *args, ok=True):
        result = subprocess.run(args, cwd=cwd, env=self.env, capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.env = dict(os.environ, GIT_ALLOW_PROTOCOL="file", PYTHONUTF8="1",
                        GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
                        GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid",
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        self.ops = base / "mac" / "auto-media-ops"
        self.q = base / "gpu"
        self.ops.mkdir(parents=True)
        for part in ("scripts", "config", "gpu-worker"):
            shutil.copytree(OPS / part, self.ops / part)
        self.run_cmd(base, "git", "init", "--bare", "server.git")
        self.run_cmd(self.ops, "git", "init", "-b", "main", "..")
        self.run_cmd(self.ops, "git", "add", ".")
        self.run_cmd(self.ops, "git", "commit", "-m", "main")
        self.run_cmd(self.ops, "git", "remote", "add", "origin", str(base / "server.git"))
        self.cli("init-branch", "--push")
        self.run_cmd(base, "git", "clone", "-b", "render-queue", "server.git", "gpu")
        self.ep = self.ops / "content/2026-12-18/morning-list"
        self.ep.mkdir(parents=True)
        self.job = self.q / "jobs/morning-list"
        self.script = self.ep / "episode_script.json"
        self.doc = self.production_fixture()
        write(self.script, self.doc)

    def production_fixture(self):
        # Approval tests use a fictitious production job, never the review-only template itself.
        return {**read(OPS / "templates/episode_script.json"), "slug": "morning-list",
                "lane": "production", "review_only": False}

    def cli(self, *args, ok=True):
        return self.run_cmd(self.ops, sys.executable, "scripts/render_queue.py", *args, ok=ok)

    def submit(self):
        self.cli("submit", self.ep, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        return read(self.job / "manifest.json")["revision"]

    def worker(self, *args, ok=True):
        return self.run_cmd(self.ops, sys.executable, "gpu-worker/worker.py",
                            "--queue-dir", self.q, "--once", *args, ok=ok)

    def attach(self, value=47):
        def chunk(tag, raw):
            return struct.pack(">I", len(raw)) + tag + raw + struct.pack(">I", zlib.crc32(tag + raw))

        path = self.ep / "keyframes" / "sun.png"
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
                         + chunk(b"IDAT", zlib.compress((b"\0" + bytes([value]) * 24) * 8)) + chunk(b"IEND", b""))
        self.doc["shots"][0].pop("image_prompt", None)
        self.doc["shots"][0]["first_frame"] = "keyframes/sun.png"
        write(self.script, self.doc)
        return path

    def test_first_frames_round_trip_revision_and_reroll(self):
        path = self.attach()
        (path.parent / "not-submitted.png").write_bytes(b"unrelated")
        first = self.submit()
        self.assertEqual(first, self.submit())
        self.assertIn("Validated", self.worker("--dry-run"))
        mf = read(self.job / "manifest.json")
        self.assertEqual(mf["schema_version"], 3)
        self.assertEqual(mf["first_frames"], {"keyframes/sun.png": hashlib.sha256(path.read_bytes()).hexdigest()})
        self.assertFalse((self.job / "keyframes/not-submitted.png").exists())
        self.attach(88)
        second = self.submit()
        self.assertNotEqual(first, second)
        self.assertEqual((self.job / "keyframes/sun.png").read_bytes(), path.read_bytes())
        self.cli("reroll", self.ep, "--push")
        self.assertEqual((self.ep.parent / "morning-list-v2/keyframes/sun.png").read_bytes(), path.read_bytes())
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.deliver(second)
        self.assertIn("receipt mismatch", self.cli("pull", ok=False))
        st = read(self.job / "status.json")
        st["first_frame_sha256"] = {"1": hashlib.sha256(path.read_bytes()).hexdigest()}
        write(self.job / "status.json", st)
        self.push()
        original = path.read_bytes()
        self.attach(99)
        self.assertIn("Local first frame changed", self.cli("pull", ok=False))
        self.assertNotEqual(original, path.read_bytes())
        path.unlink()
        self.script.unlink()
        self.cli("pull")
        self.assertEqual(path.read_bytes(), original)
        self.assertTrue((self.ep / "video/review" / second / "vertical.mp4").is_file())
        self.doc = self.production_fixture()
        write(self.script, self.doc)
        self.submit()
        self.assertFalse((self.job / "keyframes/sun.png").exists())
        self.assertEqual(read(self.job / "manifest.json")["schema_version"], 2)

    def test_first_frame_invalid_inputs_and_tamper(self):
        path = self.attach()
        for name in ["../sun.png", "C:/sun.png", "keyframes/../sun.png", "keyframes/aux.png",
                     "keyframes/a.py", "keyframes/missing.png", "https://example.com/file.png", None]:
            self.doc["shots"][0]["first_frame"] = name
            write(self.script, self.doc)
            self.cli("submit", self.ep, "--push", ok=False)
        self.attach()
        path.write_bytes(b"not an image")
        self.cli("submit", self.ep, "--push", ok=False)
        if os.name != "nt":
            path.unlink()
            path.symlink_to(self.script)
            self.assertIn("Unexpected link", self.cli("submit", self.ep, ok=False))
            path.unlink()
        self.attach()
        self.submit()
        (self.job / "keyframes/sun.png").write_bytes(self.attach(45).read_bytes())
        self.assertIn("First frame mismatch", self.worker("--dry-run", ok=False))
        self.assertEqual(read(self.job / "status.json")["state"], "pending")

    def test_text_only_submission(self):
        rev = self.submit()
        self.assertEqual(read(self.job / "episode_script.json"), self.doc)
        self.assertEqual(read(self.job / "status.json")["state"], "pending")
        self.assertFalse((self.job / "keyframes").exists())
        self.assertEqual(rev, self.submit())

    def test_dry_run_never_claims_a_job(self):
        self.submit()
        before = self.run_cmd(self.q, "git", "rev-parse", "HEAD")
        self.assertIn("Validated morning-list", self.worker("--dry-run"))
        self.assertEqual(self.run_cmd(self.q, "git", "rev-parse", "HEAD"), before)
        self.assertEqual(read(self.job / "status.json")["state"], "pending")
        self.assertEqual(self.run_cmd(self.q, "git", "status", "--porcelain"), "")

    @unittest.skipUnless(os.environ.get("VIDEO_AI_ROOT"), "Set VIDEO_AI_ROOT to run the real GPU test")
    def test_production(self):
        rev = self.submit()
        root = Path(os.environ["VIDEO_AI_ROOT"])
        cache = Path(os.environ.get("VIDEO_TEST_CACHE", self.q.parent / "cache"))
        self.worker("--ai-root", root, "--cache", cache)
        self.assertEqual(read(self.job / "status.json")["state"], "done")
        self.assertTrue((self.job / "delivery/vertical.mp4").exists())
        self.cli("pull")
        self.assertTrue((self.ep / "video/review" / rev / "vertical.mp4").is_file())
        self.assertFalse((self.ep / "video/vertical.mp4").exists())
        self.cli("approve", "morning-list", "--revision", rev, "--push")
        self.assertTrue((self.ep / "video/vertical.mp4").exists())

    def deliver(self, rev, job=None):
        """Use the worker's public on-disk delivery contract without loading any models."""
        job = job or self.job
        d = job / "delivery"
        d.mkdir()
        if shutil.which("ffmpeg"):
            self.run_cmd(d, "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x96:d=1",
                         "-f", "lavfi", "-i", "sine=frequency=420:duration=1", "-c:v", "libx264",
                         "-c:a", "aac", "vertical.mp4")
            self.run_cmd(d, "ffmpeg", "-v", "error", "-i", "vertical.mp4", "-frames:v", "1", "preview.png")
        else:
            (d / "vertical.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + rev.encode())
            (d / "preview.png").write_bytes(b"\x89PNG\r\n\x1a\n" + rev.encode())
        (d / "subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nExample\n")
        st = read(job / "status.json")
        st.update(state="done", completed_shots=2, engine="wan22", revision=rev,
                  files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()})
        write(job / "status.json", st)
        self.push()

    def push(self):
        for cmd in [("add", "jobs"), ("commit", "-m", "test"), ("push", "origin", "render-queue")]:
            self.run_cmd(self.q, "git", *cmd)

    def test_review_before_release(self):
        rev = self.submit()
        self.deliver(rev)
        self.cli("pull")
        staging = self.ep / "video/review" / rev
        self.assertTrue((staging / "vertical.mp4").exists())
        final = self.ep / "video/vertical.mp4"
        self.assertFalse(final.exists())
        self.cli("approve", "morning-list", "--revision", "bad", "--push", ok=False)
        self.cli("mark-published", "morning-list", "--revision", rev, "--push", ok=False)
        self.cli("approve", "morning-list", "--revision", rev, "--push")
        self.assertEqual(final.read_bytes(), (self.job / "delivery/vertical.mp4").read_bytes())
        self.cli("mark-published", "morning-list", "--revision", rev, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.assertFalse((self.job / "delivery").exists())
        self.assertEqual(read(self.job / "status.json")["state"], "published")

    def test_review_only_stays_in_review(self):
        template = read(OPS / "templates/episode_script.json")
        self.assertIs(template["review_only"], True)
        self.assertEqual(template["publish_targets"], [])
        write(self.script, {**template, "slug": "morning-list"})
        rev = self.submit()
        self.deliver(rev)
        self.cli("pull", "--slug", "morning-list")
        self.assertTrue((self.ep / "video/review" / rev / "vertical.mp4").is_file())
        self.assertTrue(json.loads(self.cli("status", "--no-fetch", "--json"))[0]["review_only"])
        for action in ("approve", "mark-published"):
            self.assertIn("Review-only trial", self.cli(action, "morning-list", "--revision", rev, "--push", ok=False))
        self.assertEqual(read(self.job / "status.json")["state"], "done")
        self.assertFalse((self.ep / "video/vertical.mp4").exists())

    def test_resubmit_invalidates_old_delivery(self):
        old = self.submit()
        self.deliver(old)
        self.doc["shots"][0]["video_prompt"] = "Move the camera slowly to the left."
        write(self.script, self.doc)
        new = self.submit()
        self.assertNotEqual(new, old)
        self.assertFalse((self.job / "delivery").exists())
        self.assertEqual(read(self.job / "status.json")["completed_shots"], 0)
        self.cli("approve", "morning-list", "--revision", old, "--push", ok=False)

    def test_invalid_delivery_never_overwrites_an_approved_video(self):
        rev = self.submit()
        self.deliver(rev)
        (self.job / "delivery/vertical.mp4").write_bytes(b"truncated")
        self.push()
        self.cli("pull", ok=False)
        self.assertFalse((self.ep / "video").exists())

    def test_report_validation(self):
        for field, value in (("shots", []), ("slug", "../ops")):
            write(self.script, {**self.doc, field: value})
            self.cli("submit", self.ep, "--push", ok=False)
        self.assertIn("No finished deliveries", self.cli("pull"))

    def test_other_machine_cannot_steal_and_same_host_can_resume(self):
        import socket
        self.submit()
        status = read(self.job / "status.json")
        status.update(state="rendering", worker_host="some-other-host")
        write(self.job / "status.json", status)
        self.push()
        missing = self.q.parent / "missing"
        self.worker("--ai-root", missing)
        status["worker_host"] = socket.gethostname()
        write(self.job / "status.json", status)
        self.push()
        self.assertIn("Missing production dependencies", self.worker("--ai-root", missing, ok=False))
        self.assertEqual(read(self.job / "status.json")["state"], "rendering")

    def test_retry_recovers_a_failed_job_only_for_its_version(self):
        rev = self.submit()
        st = read(self.job / "status.json")
        st.update(state="failed", error="GPU out of memory")
        write(self.job / "status.json", st)
        self.push()
        self.cli("retry", "morning-list", "--revision", "wrong", "--push", ok=False)
        self.cli("retry", "morning-list", "--revision", rev, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.assertEqual(read(self.job / "status.json")["state"], "pending")

    def test_interrupted_machine_can_be_reassigned_with_explicit_recovery(self):
        rev = self.submit()
        st = read(self.job / "status.json")
        st.update(state="rendering", worker_host="broken-pc")
        write(self.job / "status.json", st)
        self.push()
        self.cli("retry", "morning-list", "--revision", rev, "--push", ok=False)
        self.cli("retry", "morning-list", "--revision", rev, "--stopped-host", "wrong", "--push", ok=False)
        self.cli("retry", "morning-list", "--revision", rev, "--stopped-host", "broken-pc", "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.assertEqual(read(self.job / "status.json")["state"], "pending")

    def test_independent_episodes_survive_a_concurrent_push(self):
        self.submit()
        # While the GPU is busy another operator pushes an unrelated episode.
        status = read(self.job / "status.json")
        status.update(state="failed", error="retry after restart")
        write(self.job / "status.json", status)
        self.run_cmd(self.q, "git", "commit", "-am", "worker: local checkpoint")
        second = self.ep.with_name("evening-list")
        second.mkdir()
        write(second / "episode_script.json", {**self.doc, "slug": "evening-list"})
        self.cli("submit", second, "--push")
        self.worker("--slug", "morning-list")
        self.assertTrue((self.q / "jobs/evening-list/status.json").exists())
        self.assertIn("retry after restart", self.cli("status"))

    def test_archived_deliveries_are_audit_only(self):
        current = self.submit()
        self.deliver(current)
        # A previous channel has a valid delivery, even though its local directory is gone.
        old = self.job.with_name("old-episode")
        old.mkdir()
        report = {**self.doc, "slug": old.name, "niche_id": "life_ai", "column_id": "life_ai_hot"}
        mf = manifest(report, f"content/2026-12-18/{old.name}", "AI 辅助生成")
        write(old / "episode_script.json", report)
        write(old / "manifest.json", mf)
        write(old / "status.json", dict(slug=old.name, total_shots=2))
        self.deliver(mf["revision"], old)
        before = self.run_cmd(self.q, "git", "rev-parse", "HEAD")
        self.assertIn(old.name, self.cli("status"))
        self.assertNotIn(old.name, self.cli("status", "--active"))
        active = json.loads(self.cli("status", "--active", "--json"))
        self.assertEqual([r["slug"] for r in active], [self.job.name])
        self.cli("pull")
        self.assertTrue((self.ep / "video/review" / current / "vertical.mp4").is_file())
        self.assertIn("Outside the current", self.cli("pull", "--slug", old.name, ok=False))
        for action in ("approve", "mark-published", "retry", "reject"):
            out = self.cli(action, old.name, "--revision", mf["revision"], "--push", ok=False)
            self.assertIn("Outside the current", out)
        self.assertFalse(self.ep.with_name(old.name).exists())
        self.assertEqual(self.run_cmd(self.ops / ".render-queue-wt", "git", "rev-parse", "HEAD"), before)
        # Resubmission with current metadata must not overwrite another channel's job.
        collision = self.ep.with_name(old.name)
        collision.mkdir()
        write(collision / "episode_script.json", {**self.doc, "slug": old.name})
        self.assertIn("Outside the current", self.cli("submit", collision, "--push", ok=False))
        self.assertTrue((self.ops / ".render-queue-wt/jobs" / old.name / "delivery/vertical.mp4").is_file())

    def test_wrong_channel_never_submitted_or_rerolled(self):
        for changes in ({"niche_id": "life_ai"}, {"column_id": "bubble_english"}):
            write(self.script, {**self.doc, **changes})
            self.assertIn("Outside the current", self.cli("submit", self.ep, "--push", ok=False))
            self.assertIn("Outside the current", self.cli("reroll", self.ep, ok=False))
        self.assertFalse(self.ep.with_name("morning-list-v2").exists())
        self.assertEqual(json.loads(self.cli("status", "--json")), [])

    def test_v1_is_audit_only_and_cannot_be_overwritten(self):
        self.job.mkdir(parents=True)
        (self.job / "keyframes").mkdir()
        still = self.job / "keyframes/shot-01.jpg"
        still.write_bytes(b"operator artwork")
        write(self.job / "manifest.json", dict(schema_version=1, stage="i2v_only",
              episode_dir="content/2026-12-18/morning-list"))
        write(self.job / "status.json", dict(state="pending", completed_shots=0, total_shots=2))
        self.push()
        self.assertIn("awaiting", self.worker())
        self.assertEqual(read(self.job / "status.json")["state"], "pending")
        self.assertIn("v1-needs-report", self.cli("status"))
        self.assertEqual(json.loads(self.cli("status", "--active", "--json")), [])
        self.assertIn("Outside the current", self.cli("submit", self.ep, "--push", ok=False))
        self.assertEqual(still.read_bytes(), b"operator artwork")
        self.assertEqual(read(self.job / "manifest.json")["stage"], "i2v_only")

    def test_desktop_and_operations_can_share_a_repository(self):
        # The detached operations view must not require checkout of the worker's branch.
        self.submit()
        wt = self.ops / ".render-queue-wt"
        self.run_cmd(self.ops, "git", "worktree", "remove", str(wt))
        self.run_cmd(self.ops, "git", "worktree", "add", str(self.q.parent / "other"), "render-queue")
        self.assertIn("pending", self.cli("status"))
        self.assertEqual(self.run_cmd(wt, "git", "branch", "--show-current").strip(), "")

    def test_batch_submit_reroll_and_reject_gacha_lifecycle(self):
        # 1. Batch submit two variants in a single command
        v1 = self.ep.with_name("morning-list-v1")
        v2 = self.ep.with_name("morning-list-v2")
        v1.mkdir()
        v2.mkdir()
        write(v1 / "episode_script.json", {**self.doc, "slug": "morning-list-v1",
              "gacha": {"topic_group": "morning-list", "variant_id": "v1", "variant_kind": "creative", "variant_label": "痛点版"}})
        write(v2 / "episode_script.json", {**self.doc, "slug": "morning-list-v2", "bgm": "light",
              "gacha": {"topic_group": "morning-list", "variant_id": "v2", "variant_kind": "creative", "variant_label": "反转版"}})
        self.cli("submit", v1, v2, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.assertTrue((self.q / "jobs/morning-list-v1/status.json").is_file())
        self.assertTrue((self.q / "jobs/morning-list-v2/status.json").is_file())

        # 2. Reroll creates v3 & v4 with fresh non-identical seeds and submits them
        out = self.cli("reroll", v1, "--count", "2", "--label", "补抽", "--push", "--json")
        payload = json.loads(out)
        self.assertEqual([c["slug"] for c in payload["created"]], ["morning-list-v3", "morning-list-v4"])
        v3_doc = read(self.ep.with_name("morning-list-v3") / "episode_script.json")
        self.assertEqual(v3_doc["gacha"]["topic_group"], "morning-list")
        self.assertEqual(v3_doc["gacha"]["parent_slug"], "morning-list-v1")
        self.assertNotEqual(v3_doc["shots"][0]["seed"], self.doc["shots"][0].get("seed", 100137))

        # 3. Deliver morning-list, approve, then reject (un-approve before publish), and verify worker ignores rejected
        rev = self.submit()
        self.deliver(rev)
        self.cli("pull", "--slug", "morning-list")
        self.cli("approve", "morning-list", "--revision", rev, "--push")
        self.assertTrue((self.ep / "video/vertical.mp4").is_file())
        self.cli("reject", "morning-list", "--revision", rev, "--reason", "画面不够稳", "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        st = read(self.job / "status.json")
        self.assertEqual(st["state"], "rejected")
        self.assertEqual(st["reject_reason"], "画面不够稳")
        self.assertFalse((self.job / "delivery").exists())
        self.assertFalse((self.ep / "video/vertical.mp4").exists())
        self.assertTrue((self.ep / "video/review" / rev / "vertical.mp4").is_file())

        # Worker dry/poll must ignore rejected jobs and active status must omit them
        missing = self.q.parent / "missing"
        self.worker("--slug", "morning-list", "--ai-root", missing)
        active_items = json.loads(self.cli("status", "--no-fetch", "--active", "--json"))
        self.assertNotIn("morning-list", [i["slug"] for i in active_items])
        self.assertIn("morning-list-v3", [i["slug"] for i in active_items])
