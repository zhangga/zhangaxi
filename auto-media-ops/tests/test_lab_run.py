"""Isolation and end-to-end tests for the standalone lab_run channel and render_queue lab bypass."""
from __future__ import annotations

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
from unittest.mock import patch
import zlib

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))
sys.path.insert(0, str(OPS / "dashboard"))

import deliverables
import handoff
import lab_run
import ledger
import render_queue
import story_jobs
import story_storage
import studio


def _make_png(path: Path, value: int = 64) -> Path:
    def chunk(tag: bytes, raw: bytes) -> bytes:
        return struct.pack(">I", len(raw)) + tag + raw + struct.pack(">I", zlib.crc32(tag + raw))

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 16, 16, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + bytes([value]) * 48) * 16))
        + chunk(b"IEND", b"")
    )
    return path


def _lab_script(slug: str, *, keep_native_audio: bool = True, audio_cue: bool = True,
                orientation: str = "vertical", resolution: str = "768p", upscale: bool = False,
                turbo: bool = False, bgm: str = "none", sfx: str = "none", line: str = "",
                niche_id: str = "lab", column_id: str = "lab_experiment", lane: str = "trial",
                review_only: bool = True, publish_targets: list | None = None) -> dict:
    prompt = "Medium shot of a tiny orange cat chef flipping a pancake in a warm sunlit kitchen."
    if audio_cue:
        prompt += "\nAudio: Sizzling pan and upbeat kitchen ambience; cat says warmly: \"热腾腾的松饼出锅啦！\""
    return {
        "schema_version": 2,
        "slug": slug,
        "title": "橘猫主厨实验",
        "niche_id": niche_id,
        "column_id": column_id,
        "lane": lane,
        "review_only": review_only,
        "publish_targets": [] if publish_targets is None else publish_targets,
        "orientation": orientation,
        "bgm": bgm,
        "art_direction": "Warm tactile miniature stop-motion look",
        "characters": {
            "橘猫": {"appearance": "plump orange tabby cat in a tiny white chef hat", "voice": "warm cheerful Chinese"}
        },
        "render_engine": "minimax_h3",
        "h3_options": {
            "dit": "int8",
            "text_encoder": "nvfp4",
            "video_vae": "fp16",
            "resolution": resolution,
            "turbo": turbo,
            "upscale": upscale,
            "keep_native_audio": keep_native_audio,
        },
        "shots": [
            {
                "shot_id": 1,
                "characters": ["橘猫"],
                "first_frame": "keyframes/shot-01.png",
                "video_prompt": prompt,
                "h3_frames": 90,
                "sfx": sfx,
                "line": line,
                "subtitle": "",
                "seed": 4242,
            }
        ],
    }


class LabQueueIsolationTest(unittest.TestCase):
    """Verify render_queue lab bypass strictly isolates lab trials from kids_sci/kids_story."""

    def run_cmd(self, cwd: Path, *args: str, ok: bool = True) -> str:
        res = subprocess.run(
            args, cwd=cwd, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        self.assertEqual(res.returncode == 0, ok, res.stdout + res.stderr)
        return res.stdout + res.stderr

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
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
        self.ops = self.base / "mac" / "auto-media-ops"
        self.q = self.base / "gpu"
        self.ops.mkdir(parents=True)
        for part in ("scripts", "config", "gpu-worker"):
            shutil.copytree(OPS / part, self.ops / part)
        self.run_cmd(self.base, "git", "init", "--bare", "server.git")
        self.run_cmd(self.ops, "git", "init", "-b", "main", "..")
        self.run_cmd(self.ops, "git", "add", ".")
        self.run_cmd(self.ops, "git", "commit", "-m", "main")
        self.run_cmd(self.ops, "git", "remote", "add", "origin", str(self.base / "server.git"))
        self.cli("init-branch", "--push")
        self.run_cmd(self.base, "git", "clone", "-b", "render-queue", "server.git", "gpu")

    def cli(self, *args: str, ok: bool = True) -> str:
        return self.run_cmd(self.ops, sys.executable, "scripts/render_queue.py", *args, ok=ok)

    def deliver_h3(self, slug: str, rev: str, *, orientation: str = "vertical", elapsed_sec: float = 128.4) -> None:
        job = self.q / "jobs" / slug
        d = job / "delivery"
        d.mkdir(exist_ok=True)
        video_name = f"{orientation}.mp4"
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            size = "64x112" if orientation == "vertical" else "112x64"
            self.run_cmd(
                d, ffmpeg, "-v", "error", "-y",
                "-f", "lavfi", "-i", f"color=c=orange:s={size}:r=24:d=1",
                "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", video_name,
            )
            self.run_cmd(d, ffmpeg, "-v", "error", "-y", "-i", video_name, "-frames:v", "1", "preview.png")
        else:
            (d / video_name).write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + rev.encode())
            (d / "preview.png").write_bytes(b"\x89PNG\r\n\x1a\n" + rev.encode())
        (d / "subtitles.srt").write_text("", encoding="utf-8")

        report = handoff.read(job / "episode_script.json")
        mf = handoff.read(job / "manifest.json")
        st = handoff.read(job / "status.json")
        st.update(
            state="done",
            completed_shots=len(report["shots"]),
            engine="minimax_h3",
            revision=rev,
            elapsed_sec=elapsed_sec,
            first_frame_sha256=handoff.frame_receipt(report, mf.get("first_frames", {})),
            files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()},
        )
        handoff.write(job / "status.json", st)
        for cmd in [("add", "jobs"), ("commit", "-m", f"deliver {slug}"), ("push", "origin", "render-queue")]:
            self.run_cmd(self.q, "git", *cmd)

    def test_is_lab_trial_strict_contract(self) -> None:
        good = _lab_script("lab-01-a1b2c3-01-open")
        self.assertTrue(render_queue.is_lab_trial(good))
        self.assertFalse(render_queue.is_current_episode(good))
        self.assertTrue(render_queue.is_queueable_episode(good))

        for bad in (
            {**good, "niche_id": "life_ai"},
            {**good, "column_id": "kids_story"},
            {**good, "lane": "production"},
            {**good, "review_only": False},
            {**good, "publish_targets": ["douyin"]},
            {**good, "slug": "xiaoman-blue-ep99-abc"},
            {**good, "slug": "xm-ep99-open"},
        ):
            self.assertFalse(render_queue.is_lab_trial(bad), f"Expected rejection for {bad}")
        # Mismatched slug argument vs report["slug"]
        self.assertFalse(render_queue.is_lab_trial(good, "lab-01-a1b2c3-02-other"))

    def test_lab_queue_lifecycle_and_guardrails(self) -> None:
        slug = "lab-01-a1b2c3-01-open"
        pkt = self.ops / "content/2026-12-25" / slug
        pkt.mkdir(parents=True)
        _make_png(pkt / "keyframes/shot-01.png", 77)
        handoff.write(pkt / "episode_script.json", _lab_script(slug))

        # 1. Submit succeeds and Windows worker dry-run validates it cleanly
        self.cli("submit", str(pkt), "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        rev = handoff.read(self.q / "jobs" / slug / "manifest.json")["revision"]
        dry = self.run_cmd(self.ops, sys.executable, "gpu-worker/worker.py", "--queue-dir", str(self.q), "--once", "--dry-run")
        self.assertIn(f"Validated {slug}", dry)

        # 2. status --active excludes lab; status --lab includes only lab
        active = json.loads(self.cli("status", "--no-fetch", "--active", "--json"))
        labs = json.loads(self.cli("status", "--no-fetch", "--lab", "--json"))
        self.assertEqual([r["slug"] for r in active], [])
        self.assertEqual([r["slug"] for r in labs], [slug])

        # 3. reroll is strictly blocked for lab packets
        self.assertIn("Outside the current", self.cli("reroll", str(pkt), ok=False))

        # 4. Windows delivers -> default pull ignores lab, explicit pull --slug pulls it
        self.deliver_h3(slug, rev)
        self.assertIn("No finished deliveries", self.cli("pull"))
        self.assertFalse((pkt / "video").exists())
        self.cli("pull", "--slug", slug)
        self.assertTrue((pkt / "video/review" / rev / "vertical.mp4").is_file())

        # 5. approve and mark-published MUST ALWAYS FAIL for lab packets
        for action in ("approve", "mark-published"):
            out = self.cli(action, slug, "--revision", rev, "--push", ok=False)
            self.assertIn("Review-only trial", out)
        self.assertFalse((pkt / "video/vertical.mp4").exists())

        # 6. retry (after failed with error_log_tail) shows tail in status and clears it on retry; reject works
        st_path = self.q / "jobs" / slug / "status.json"
        st = handoff.read(st_path)
        st.update(
            state="failed",
            error="h3_visuals exited 3221225477. See local minimax_h3.log for this revision",
            error_log="minimax_h3.log",
            error_log_tail="MiniMax H3 config: 768p\nEncoding H3 conditioning for shot 1",
        )
        handoff.write(st_path, st)
        for cmd in [("add", "jobs"), ("commit", "-m", "fail lab"), ("push", "origin", "render-queue")]:
            self.run_cmd(self.q, "git", *cmd)
        status_text = self.cli("status", "--lab")
        self.assertIn("minimax_h3.log tail", status_text)
        self.assertIn("Encoding H3 conditioning for shot 1", status_text)
        status_json = json.loads(self.cli("status", "--no-fetch", "--lab", "--json"))
        self.assertEqual(status_json[0]["error_log"], "minimax_h3.log")
        self.assertIn("Encoding H3 conditioning for shot 1", status_json[0]["error_log_tail"])

        self.cli("retry", slug, "--revision", rev, "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        retried = handoff.read(st_path)
        self.assertEqual(retried["state"], "pending")
        self.assertIsNone(retried.get("error_log"))
        self.assertIsNone(retried.get("error_log_tail"))

        self.cli("reject", slug, "--revision", rev, "--reason", "测试结束", "--push")
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        self.assertEqual(handoff.read(st_path)["state"], "rejected")
        self.assertEqual(json.loads(self.cli("status", "--no-fetch", "--lab", "--json")), [])

        # 7. Unrelated non-lab/non-story channel (life_ai) is still strictly rejected
        other = self.ops / "content/2026-12-25/other-topic"
        other.mkdir(parents=True)
        _make_png(other / "keyframes/shot-01.png", 33)
        handoff.write(other / "episode_script.json", _lab_script("other-topic", niche_id="life_ai", column_id="life_ai_hot"))
        self.assertIn("Outside the current", self.cli("submit", str(other), "--push", ok=False))

    def test_zero_pollution_across_story_subsystems(self) -> None:
        # Place a lab-* packet under content/ (even carrying an "episode": "EP99" field)
        lab_pkt = self.ops / "content/2026-12-25/lab-01-a1b2c3-01-open"
        lab_pkt.mkdir(parents=True)
        _make_png(lab_pkt / "keyframes/shot-01.png", 55)
        lab_doc = {**_lab_script("lab-01-a1b2c3-01-open"), "episode": "EP99"}
        handoff.write(lab_pkt / "episode_script.json", lab_doc)

        # Submit lab packet so .render-queue-wt/jobs/lab-* also exists
        self.cli("submit", str(lab_pkt), "--push")

        # 1. EP numbering in story_jobs.Store ignores lab-* completely (stays EP01, not EP100)
        store = story_jobs.Store(home=self.ops / "state/story-service", content=self.ops / "content")
        self.assertEqual(store._next_episode(store.all()), "EP01")

        # 2. deliverables discovery ignores lab-*
        self.assertEqual(deliverables.discover_deliverables(self.ops / "content"), [])

        # 3. studio snapshot ignores lab-* packets & jobs across library/today/trials/packages
        snap = studio.snapshot(self.ops)
        self.assertEqual(snap["library"], [])
        self.assertEqual(snap["today"], {"attention": [], "running": [], "review": []})
        self.assertEqual(snap["trials"], [])
        self.assertEqual(snap["packages"], [])

        # 4. story_storage snapshot ignores lab-*
        storage_snap = story_storage.storage_snapshot(self.ops)
        self.assertEqual(storage_snap["episodes"], [])

        # 5. ledger rejects lab trial records
        with patch.multiple(
            ledger,
            LEDGER_PATH=self.ops / "ledger.csv",
            CONTENT_DIR=self.ops / "content",
            RENDER_QUEUE_WT=self.ops / ".render-queue-wt",
            PUBLISHED_JSONL=self.ops / "published.jsonl",
        ):
            with self.assertRaises(ValueError):
                ledger.validate_and_append({
                    "niche_id": "lab",
                    "column_id": "lab_experiment",
                    "date": "2026-12-25",
                    "platform": "douyin",
                    "slug": "lab-01-a1b2c3-01-open",
                    "title": "橘猫主厨实验",
                    "published_at": "2026-12-25 12:00",
                    "review_only": True,
                    "lane": "trial",
                })


class LabRunnerWorkflowTest(unittest.TestCase):
    """Verify lab_run.py init, validation, auto-repair, token delta accounting, assembly, and cleanup."""

    def run_cmd(self, cwd: Path, *args: str) -> str:
        res = subprocess.run(
            args, cwd=cwd, env=self.env, capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return res.stdout + res.stderr

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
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
        self.ops = self.base / "mac" / "auto-media-ops"
        self.q = self.base / "gpu"
        self.ops.mkdir(parents=True)
        for part in ("scripts", "config"):
            shutil.copytree(OPS / part, self.ops / part)
        self.run_cmd(self.base, "git", "init", "--bare", "server.git")
        self.run_cmd(self.ops, "git", "init", "-b", "main", "..")
        self.run_cmd(self.ops, "git", "add", ".")
        self.run_cmd(self.ops, "git", "commit", "-m", "main")
        self.run_cmd(self.ops, "git", "remote", "add", "origin", str(self.base / "server.git"))
        self.run_cmd(self.ops, sys.executable, "scripts/render_queue.py", "init-branch", "--push")
        self.run_cmd(self.base, "git", "clone", "-b", "render-queue", "server.git", "gpu")

    def test_init_lab_defaults_and_numbering(self) -> None:
        d1, s1 = lab_run.init_lab("做一条15秒中文定格动画美食短片", ops_root=self.ops, backend="agy", model="gemini-4-neon-xhigh")
        self.assertEqual(s1["lab_code"], "LAB01")
        self.assertTrue(s1["keep_native_audio"])
        self.assertEqual(s1["orientation"], "vertical")
        self.assertEqual(s1["resolution"], "768p")
        self.assertTrue((d1 / "state.json").is_file())
        self.assertTrue((d1 / "telemetry.json").is_file())

        d2, s2 = lab_run.init_lab("做一条科幻太空短片", ops_root=self.ops, keep_native_audio=False, orientation="horizontal")
        self.assertEqual(s2["lab_code"], "LAB02")
        self.assertFalse(s2["keep_native_audio"])
        self.assertEqual(s2["orientation"], "horizontal")
        self.assertNotEqual(d1, d2)

    def test_validate_lab_packets_enforces_native_audio_and_h3_rules(self) -> None:
        lab_dir, state = lab_run.init_lab("橘猫做早餐", ops_root=self.ops)
        slug = state["slug"] + "-01-open"
        pkt = lab_dir / "packets" / slug
        _make_png(pkt / "keyframes/shot-01.png", 90)

        # Valid native-audio packet passes
        handoff.write(pkt / "episode_script.json", _lab_script(slug, keep_native_audio=True, audio_cue=True))
        mfs = lab_run.validate_lab_packets(lab_dir, state, [slug], ops_root=self.ops)
        self.assertIn(slug, mfs)

        # Missing Audio: cue fails when keep_native_audio=True
        handoff.write(pkt / "episode_script.json", _lab_script(slug, keep_native_audio=True, audio_cue=False))
        with self.assertRaises(ValueError) as ctx:
            lab_run.validate_lab_packets(lab_dir, state, [slug], ops_root=self.ops)
        self.assertIn("Audio:", str(ctx.exception))

        # Chinese 音频： cue is accepted
        doc_zh = _lab_script(slug, keep_native_audio=True, audio_cue=False)
        doc_zh["shots"][0]["video_prompt"] += "\n音频：平底锅滋滋作响，橘猫开心说“开饭啦！”"
        handoff.write(pkt / "episode_script.json", doc_zh)
        lab_run.validate_lab_packets(lab_dir, state, [slug], ops_root=self.ops)

        # Silent mode allows prompt without Audio: cue
        silent_dir, silent_state = lab_run.init_lab("静音风景", ops_root=self.ops, keep_native_audio=False)
        s_slug = silent_state["slug"] + "-01-open"
        s_pkt = silent_dir / "packets" / s_slug
        _make_png(s_pkt / "keyframes/shot-01.png", 90)
        handoff.write(s_pkt / "episode_script.json", _lab_script(s_slug, keep_native_audio=False, audio_cue=False))
        lab_run.validate_lab_packets(silent_dir, silent_state, [s_slug], ops_root=self.ops)

        # Disallowed turbo / line / sfx / bgm / non-lab niche / bad prefix all fail
        for bad_doc in (
            _lab_script(slug, turbo=True),
            _lab_script(slug, sfx="pop"),
            _lab_script(slug, bgm="warm"),
            _lab_script(slug, line="Hello"),
            _lab_script(slug, niche_id="kids_sci", column_id="kids_story"),
            _lab_script(slug, review_only=False),
        ):
            handoff.write(pkt / "episode_script.json", bad_doc)
            with self.assertRaises(ValueError):
                lab_run.validate_lab_packets(lab_dir, state, [slug], ops_root=self.ops)

        with self.assertRaises(ValueError):
            lab_run.validate_lab_packets(lab_dir, state, ["wrong-prefix-01"], ops_root=self.ops)

    def test_end_to_end_repair_telemetry_submit_pull_assemble_and_clean(self) -> None:
        lab_dir, init_state = lab_run.init_lab(
            "橘猫在清晨厨房煎松饼，中文原声", ops_root=self.ops, backend="agy", model="gemini-4-neon-xhigh"
        )
        slug1 = init_state["slug"] + "-01-open"
        slug2 = init_state["slug"] + "-02-serve"
        calls: list[dict] = []

        def fake_codex_run(role, cwd, prompt, *, session="", backend=None, model=None,
                           on_session=None, on_telemetry=None, on_progress=None, **_kw):
            calls.append({"role": role, "session": session, "prompt": prompt})
            if on_session:
                on_session("agy-sess-001")
            if on_progress:
                on_progress({"activity": "生成镜头包", "elapsed_ms": 1200, "events": 4})

            if len(calls) == 1:
                # Turn 1 intentionally omits Audio: cue to test automatic repair + delta token accounting
                p1 = Path(cwd) / "packets" / slug1
                _make_png(p1 / "keyframes/shot-01.png", 101)
                handoff.write(p1 / "episode_script.json", _lab_script(slug1, keep_native_audio=True, audio_cue=False))
                if on_telemetry:
                    on_telemetry({
                        "usage_scope": "session_cumulative",
                        "usage": {
                            "input_tokens": 1000, "cached_tokens": 200,
                            "output_tokens": 150, "thinking_tokens": 50,
                            "total_tokens": 1400, "num_turns": 2,
                        },
                    })
                return {"action": "submit", "packages": [slug1], "revision": "", "detail": "v1 draft"}

            # Turn 2 fixes Audio: cue and emits 2 packets + optional captions.json
            self.assertEqual(session, "agy-sess-001")
            self.assertIn("Audio:", prompt)
            for idx, sl in enumerate((slug1, slug2), 1):
                p = Path(cwd) / "packets" / sl
                _make_png(p / "keyframes/shot-01.png", 100 + idx)
                handoff.write(p / "episode_script.json", _lab_script(sl, keep_native_audio=True, audio_cue=True))
            (Path(cwd) / "captions.json").write_text(json.dumps([
                {"pkg": slug1, "shot": 1, "text": "热腾腾的松饼出锅啦！"},
                {"pkg": slug2, "shot": 1, "text": "淋上蜂蜜，开动吧！"},
            ], ensure_ascii=False), encoding="utf-8")
            if on_telemetry:
                on_telemetry({
                    "usage_scope": "session_cumulative",
                    "usage": {
                        "input_tokens": 1600, "cached_tokens": 400,
                        "output_tokens": 250, "thinking_tokens": 80,
                        "total_tokens": 2330, "num_turns": 3,
                    },
                })
            return {"action": "submit", "packages": [slug1, slug2], "revision": "", "detail": "repaired 2 packets"}

        # Phase 1 + 2: plan (with auto-repair) -> submit (stop before wait)
        with patch.object(lab_run.codex, "run", side_effect=fake_codex_run):
            st_wait = lab_run.execute_lab(lab_dir, ops_root=self.ops, push=True, wait=False)

        self.assertEqual(len(calls), 2)
        self.assertEqual(st_wait["stage"], "wait")
        self.assertEqual([p["slug"] for p in st_wait["packages"]], [slug1, slug2])

        # Verify cumulative-to-delta tokens were NOT double counted
        tel = json.loads((lab_dir / "telemetry.json").read_text(encoding="utf-8"))
        self.assertTrue(tel["tokens"]["has_tokens"])
        self.assertEqual(tel["tokens"]["total"], 2330)
        self.assertEqual(tel["tokens"]["input"], 1600)
        plan_steps = [s for s in tel["steps"] if s["phase"] == "plan"]
        self.assertEqual([s["outcome"] for s in plan_steps], ["repair", "ok"])
        self.assertEqual(plan_steps[0]["usage"]["total_tokens"], 1400)
        self.assertEqual(plan_steps[1]["usage"]["total_tokens"], 930)

        # Simulate Windows GPU worker delivering both packets with real FFmpeg clips (preserving audio)
        self.run_cmd(self.q, "git", "pull", "--ff-only")
        ffmpeg, ffprobe, ff_env = lab_run._ffmpeg_bin()
        for idx, pkg in enumerate(st_wait["packages"], 1):
            job = self.q / "jobs" / pkg["slug"]
            d = job / "delivery"
            d.mkdir(exist_ok=True)
            clip = d / "vertical.mp4"
            subprocess.run([
                ffmpeg, "-nostdin", "-v", "error", "-y",
                "-f", "lavfi", "-i", f"color=c={'orange' if idx == 1 else 'gold'}:s=144x256:r=24:d=1",
                "-f", "lavfi", "-i", f"sine=frequency={440 + idx * 80}:sample_rate=48000:duration=1",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "2", str(clip),
            ], env=ff_env, check=True)
            subprocess.run([
                ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(clip), "-frames:v", "1", str(d / "preview.png"),
            ], env=ff_env, check=True)
            (d / "subtitles.srt").write_text("", encoding="utf-8")
            report = handoff.read(job / "episode_script.json")
            mf = handoff.read(job / "manifest.json")
            st = handoff.read(job / "status.json")
            st.update(
                state="done",
                completed_shots=1,
                engine="minimax_h3",
                revision=pkg["revision"],
                elapsed_sec=92.5 if idx == 1 else 88.0,
                first_frame_sha256=handoff.frame_receipt(report, mf["first_frames"]),
                files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in d.iterdir()},
            )
            handoff.write(job / "status.json", st)
        for cmd in [("add", "jobs"), ("commit", "-m", "deliver both lab packets"), ("push", "origin", "render-queue")]:
            self.run_cmd(self.q, "git", *cmd)

        # Phase 3 + 4: resume -> pull -> assemble HD + mobile + preview + SRT
        st_done = lab_run.execute_lab(lab_dir, ops_root=self.ops, push=True, wait=True, poll_sec=1)
        self.assertEqual(st_done["stage"], "done")
        hd = Path(st_done["outputs"]["hd_mp4"])
        mobile = Path(st_done["outputs"]["mobile_mp4"])
        preview = Path(st_done["outputs"]["preview_jpg"])
        srt = Path(st_done["outputs"]["subtitle_srt"])
        for artifact in (hd, mobile, preview, srt):
            self.assertTrue(artifact.is_file(), f"Missing output: {artifact}")
        # Multi-clip concat preserved native stereo audio stream & ~2.0s total duration
        self.assertTrue(lab_run._has_audio(ffprobe, hd, ff_env))
        self.assertTrue(lab_run._has_audio(ffprobe, mobile, ff_env))
        self.assertGreaterEqual(st_done["outputs"]["duration_sec"], 1.8)
        self.assertIn("热腾腾的松饼出锅啦！", srt.read_text(encoding="utf-8"))
        self.assertIn("淋上蜂蜜，开动吧！", srt.read_text(encoding="utf-8"))

        # Telemetry captured combined GPU elapsed time (92.5 + 88.0 = 180.5s)
        tel_done = json.loads((lab_dir / "telemetry.json").read_text(encoding="utf-8"))
        self.assertEqual(tel_done["gpu_elapsed_sec"], 180.5)
        self.assertEqual([s["phase"] for s in tel_done["steps"]], ["plan", "plan", "submit", "wait", "assemble"])

        # Safe cleanup: adjacent Xiaoman episode folder MUST survive untouched
        unrelated_ep = self.ops / "content" / st_done["day"] / "xiaoman-blue-ep01-aabbccddeeff"
        unrelated_ep.mkdir(parents=True)
        (unrelated_ep / "keep.txt").write_text("do not touch", encoding="utf-8")

        preview_clean = lab_run.clean_lab(lab_dir, ops_root=self.ops, apply=False)
        self.assertFalse(preview_clean["applied"])
        self.assertEqual(len(preview_clean["paths"]), 3)  # lab_dir + 2 lab-* packet dirs
        self.assertTrue(lab_dir.exists())

        with self.assertRaises(ValueError):
            lab_run.clean_lab(unrelated_ep, ops_root=self.ops, apply=True)

        applied = lab_run.clean_lab(lab_dir, ops_root=self.ops, apply=True)
        self.assertTrue(applied["applied"])
        self.assertFalse(lab_dir.exists())
        self.assertFalse((self.ops / "content" / st_done["day"] / slug1).exists())
        self.assertFalse((self.ops / "content" / st_done["day"] / slug2).exists())
        self.assertTrue((unrelated_ep / "keep.txt").is_file())

    def test_lab_run_captures_windows_error_log_tail_on_wait_failure(self) -> None:
        lab_dir, init_state = lab_run.init_lab(
            "测试崩溃尾摘回传", ops_root=self.ops, backend="agy", model="gemini-4-neon-xhigh"
        )
        slug = init_state["slug"] + "-01-open"
        pkt = lab_dir / "packets" / slug
        _make_png(pkt / "keyframes/shot-01.png", 44)
        handoff.write(pkt / "episode_script.json", _lab_script(slug, keep_native_audio=True, audio_cue=True))

        def fake_plan(*_a, **_kw):
            return {"action": "submit", "packages": [slug], "revision": "", "detail": "ok"}

        with patch.object(lab_run.codex, "run", side_effect=fake_plan):
            st_wait = lab_run.execute_lab(lab_dir, ops_root=self.ops, push=True, wait=False)

        self.run_cmd(self.q, "git", "pull", "--ff-only")
        st_path = self.q / "jobs" / slug / "status.json"
        st = handoff.read(st_path)
        st.update(
            state="failed",
            error="h3_visuals exited 3221225477. See local minimax_h3.log for this revision",
            error_log="minimax_h3.log",
            error_log_tail="MiniMax H3 config: 768p\nReleased H3 text encoder\nSampling H3 shot 1",
        )
        handoff.write(st_path, st)
        for cmd in [("add", "jobs"), ("commit", "-m", "fail with tail"), ("push", "origin", "render-queue")]:
            self.run_cmd(self.q, "git", *cmd)

        with self.assertRaises(lab_run.QueueRenderError):
            lab_run.execute_lab(lab_dir, ops_root=self.ops, push=True, wait=True, poll_sec=1)

        saved = json.loads((lab_dir / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["error_log"], "minimax_h3.log")
        self.assertIn("Sampling H3 shot 1", saved["error_log_tail"])
        tel = json.loads((lab_dir / "telemetry.json").read_text(encoding="utf-8"))
        self.assertEqual(tel["steps"][-1]["meta"]["error_log"], "minimax_h3.log")
        self.assertIn("Sampling H3 shot 1", tel["steps"][-1]["meta"]["error_log_tail"])


if __name__ == "__main__":
    unittest.main()
