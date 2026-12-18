"""Exercise the public CLIs with isolated repos. No production remotes or model downloads."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

OPS = Path(__file__).resolve().parents[1]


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
        self.doc = read(OPS / "templates/episode_script.json")
        write(self.script, self.doc)

    def cli(self, *args, ok=True):
        return self.run_cmd(self.ops, sys.executable, "scripts/render_queue.py", *args, ok=ok)

    def submit(self):
        self.cli("submit", self.ep, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        return read(self.job / "manifest.json")["revision"]

    def worker(self, *args, ok=True):
        return self.run_cmd(self.ops, sys.executable, "gpu-worker/worker.py",
                            "--queue-dir", self.q, "--once", *args, ok=ok)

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

    def deliver(self, rev):
        """Use the worker's public on-disk delivery contract without loading any models."""
        d = self.job / "delivery"
        d.mkdir()
        self.run_cmd(d, "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x96:d=1",
                     "-f", "lavfi", "-i", "sine=frequency=420:duration=1", "-c:v", "libx264",
                     "-c:a", "aac", "vertical.mp4")
        self.run_cmd(d, "ffmpeg", "-v", "error", "-i", "vertical.mp4", "-frames:v", "1", "preview.png")
        (d / "subtitles.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nExample\n")
        st = read(self.job / "status.json")
        st.update(state="done", completed_shots=2, engine="wan22", revision=rev,
                  files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()})
        write(self.job / "status.json", st)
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

    def test_v1_is_not_claimed_and_accepts_a_complete_report(self):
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
        self.submit()
        self.assertEqual(still.read_bytes(), b"operator artwork")
        self.assertEqual(read(self.job / "manifest.json")["stage"], "full_episode")

    def test_desktop_and_operations_can_share_a_repository(self):
        # The detached operations view must not require checkout of the worker's branch.
        self.submit()
        wt = self.ops / ".render-queue-wt"
        self.run_cmd(self.ops, "git", "worktree", "remove", str(wt))
        self.run_cmd(self.ops, "git", "worktree", "add", str(self.q.parent / "other"), "render-queue")
        self.assertIn("pending", self.cli("status"))
        self.assertEqual(self.run_cmd(wt, "git", "branch", "--show-current").strip(), "")
