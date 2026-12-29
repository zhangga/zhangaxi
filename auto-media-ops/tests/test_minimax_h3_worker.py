"""Offline unit tests for the isolated MiniMax H3 trial engine."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "gpu-worker"))
try:
    import download_h3_models
    import h3_visuals
    import mastering
    import produce
finally:
    sys.path.pop(0)


class MiniMaxH3Helpers(unittest.TestCase):
    def test_frame_grid_alignment_and_duration_mapping(self):
        self.assertEqual(h3_visuals.align_frame_count(1), 5)
        self.assertEqual(h3_visuals.align_frame_count(5), 5)
        self.assertEqual(h3_visuals.align_frame_count(22), 22)
        self.assertEqual(h3_visuals.align_frame_count(73), 73)
        self.assertEqual(h3_visuals.align_frame_count(92), 107)
        self.assertEqual(h3_visuals.align_frame_count(120), 124)
        self.assertEqual(h3_visuals.h3_frame_count({"wan_frames": 61}), 107)
        self.assertEqual(h3_visuals.h3_frame_count({"wan_frames": 81}), 124)
        self.assertEqual(h3_visuals.h3_frame_count({"duration_sec": 5.0}), 124)
        self.assertEqual(h3_visuals.h3_frame_count({"h3_frames": 140}), 141)
        self.assertAlmostEqual(mastering.expected_duration({"wan_frames": 61}, "wan22"), 61 / 16)
        self.assertAlmostEqual(mastering.expected_duration({"wan_frames": 61}, "minimax_h3"), 107 / 24)

    def test_dimensions_and_upscale(self):
        self.assertEqual(h3_visuals.h3_dimensions("vertical", "768p"), (768, 1344))
        self.assertEqual(h3_visuals.h3_dimensions("horizontal", "768p"), (1344, 768))
        self.assertEqual(h3_visuals.h3_dimensions("vertical", "640p"), (640, 1120))
        self.assertEqual(h3_visuals.h3_dimensions("vertical", "544p"), (544, 960))
        self.assertEqual(h3_visuals.upscaled_dimensions(768, 1344, 1.5), (1152, 2016))
        self.assertEqual(h3_visuals.upscaled_dimensions(640, 1120, 1.5), (960, 1664))

    def test_prompt_adaptation_prevents_unwanted_speech_on_silent_shots(self):
        silent_shot = {"video_prompt": "蓝豆眨眼抬头。", "line": ""}
        wrapped = h3_visuals.build_h3_prompt(silent_shot, has_first_frame=True)
        self.assertIn("<Picture 1>", wrapped)
        self.assertIn("蓝豆眨眼抬头。", wrapped)
        self.assertIn("mouths closed", wrapped)

        fl_wrapped = h3_visuals.build_h3_prompt(silent_shot, has_first_frame=True, has_last_frame=True)
        self.assertIn("<Picture 2>", fl_wrapped)

        spoken_shot = {"video_prompt": "小满笑着说你好。", "line": "Hello!"}
        spoken_prompt = h3_visuals.build_h3_prompt(spoken_shot, has_first_frame=True)
        self.assertNotIn("mouths closed", spoken_prompt)

        custom_audio = {"video_prompt": "小象走路。\nAudio: soft footsteps only.", "line": ""}
        self.assertEqual(h3_visuals.build_h3_prompt(custom_audio).count("Audio:"), 1)

        explicit = {"video_prompt": "ignored", "h3_prompt": "Exact multimodal prompt."}
        self.assertEqual(h3_visuals.build_h3_prompt(explicit), "Exact multimodal prompt.")
        self.assertEqual(h3_visuals.build_h3_prompt(silent_shot, raw_prompt=True), "蓝豆眨眼抬头。")

    def test_pinned_model_selection(self):
        core = download_h3_models.selected_files()
        self.assertEqual(len(core), 4)
        for folder, remote, size, digest in core:
            self.assertTrue(folder)
            self.assertIn(download_h3_models.H3_COMMIT, remote)
            self.assertGreater(size, 0)
            self.assertEqual(len(digest), 64)
        full = download_h3_models.selected_files(
            dit="fp8", text_encoder="int8", video_vae="int8", with_turbo=True, with_upscale=True
        )
        self.assertEqual(len(full), 6)
        names = [Path(remote).name for _, remote, _, _ in full]
        self.assertIn("minimax_h3_fl2va_pruned_fp8_scaled.safetensors", names)
        self.assertIn("qwen3vl_32b_minimax_h3_int8_convrot.safetensors", names)
        self.assertIn("minimax_h3_video_vae_int8_convrot.safetensors", names)
        self.assertIn("minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors", names)
        self.assertIn("minimax_h3_latent_upscaler_3d_v1_bf16.safetensors", names)


class MiniMaxH3Performance(unittest.TestCase):
    def test_default_attention_for_both_profiles_and_manual_override(self):
        with patch.dict(os.environ, {}, clear=True):
            for upscale in (False, True):
                args = produce.h3_cli_args({"upscale": upscale, "dit": "fp8"})
                opts = h3_visuals.parse_args(["sample", *args])
                self.assertEqual(opts.attention, "int8")
                self.assertEqual(opts.dit, "fp8")
            os.environ["H3_ATTENTION"] = "sdpa"
            self.assertEqual(h3_visuals.parse_args(["sample"]).attention, "sdpa")
            self.assertEqual(h3_visuals.parse_args(["sample", "--attention", "int8"]).attention, "int8")

    def test_dit_override_preserves_container_path_and_counts_actual_calls(self):
        def kernel(x):
            return x + 1
        kernel.container_function = lambda x: x + 2
        attention = SimpleNamespace(get_attention_function={"comfy_kitchen_int8": kernel}.get)
        installed = []
        model = SimpleNamespace(set_model_optimized_attention=installed.append)
        with patch("builtins.print") as log:
            calls = h3_visuals._configure_attention(model, "int8", attention)
            self.assertEqual(calls(), 0)
            fn, = installed
            self.assertEqual(fn.container_function(2), 4)
            self.assertEqual(fn(2), 3)
            self.assertEqual(calls(), 2)
            with self.assertRaises(TypeError):
                fn.container_function(None)
            self.assertEqual(calls(), 2)
            log.assert_any_call("H3 DiT INT8 attention active", flush=True)

    def test_missing_kernel_warns_and_sdpa_can_be_selected_explicitly(self):
        sdpa = object()
        attention = SimpleNamespace(get_attention_function={"pytorch": sdpa}.get)
        installed = []
        model = SimpleNamespace(set_model_optimized_attention=installed.append)
        with patch("builtins.print") as log:
            self.assertIsNone(h3_visuals._configure_attention(model, "int8", attention))
            self.assertIn("WARNING", log.call_args.args[0])
            self.assertEqual(installed, [])
            h3_visuals._configure_attention(model, "sdpa", attention)
            self.assertEqual(installed, [sdpa])
        with self.assertRaises(ValueError):
            h3_visuals._configure_attention(model, "unknown", attention)

    def test_qwen_workspace_is_local_optional_and_never_lowers_native_estimate(self):
        encoder = SimpleNamespace()
        clip = SimpleNamespace(cond_stage_model=encoder)
        h3_visuals._set_clip_workspace(clip, 0)
        self.assertFalse(hasattr(encoder, "memory_estimation_function"))
        h3_visuals._set_clip_workspace(clip, 2.5)
        self.assertEqual(encoder.memory_estimation_function({}, device="cuda"), 2684354560)
        encoder.memory_estimation_function = lambda tokens, device: tokens[device]
        h3_visuals._set_clip_workspace(clip, 2.5)
        self.assertEqual(encoder.memory_estimation_function({"cuda": 4 * 2**30}, "cuda"), 4 * 2**30)
        for gib in (-1, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                h3_visuals._set_clip_workspace(clip, gib)

    def test_conditioning_delegates_without_changing_tokens_or_latents(self):
        torch = SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))
        encoder = SimpleNamespace(tokenize=lambda text, images: (text, images),
                                  encode_from_tokens_scheduled=lambda tokens: tokens,
                                  encode=lambda image: image)
        timed = h3_visuals._TimedEncoder(encoder, torch)
        tokens = timed.tokenize("prompt", images=["first", "last"])
        with patch("builtins.print") as log:
            self.assertIs(timed.encode_from_tokens_scheduled(tokens), tokens)
            self.assertIs(timed.encode(tokens[1]), tokens[1])
            self.assertIn("Qwen", log.call_args_list[0].args[0])
            self.assertIn("keyframe VAE", log.call_args_list[1].args[0])


class MiniMaxH3Isolation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ai = self.root / "ai"
        self.h3_comfy = self.ai / "ComfyUI-h3"
        self.report = {
            "orientation": "vertical",
            "bgm": "none",
            "shots": [{"first_frame": "keyframes/a.png", "video_prompt": "蓝豆挥手。", "wan_frames": 61}],
        }

    @staticmethod
    def _fixture_specs(**options):
        # Windows may physically write every byte of a truncated 40 GiB fixture.
        return [(folder, remote, size // 2**20, digest)
                for folder, remote, size, digest in download_h3_models.selected_files(**options)]

    def _stub_h3_env(self, *, with_turbo=False, with_upscale=False):
        py = produce.python_in(self.h3_comfy)
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_bytes(b"")
        node = self.h3_comfy / "comfy_extras/nodes_minimax_h3.py"
        node.parent.mkdir(parents=True, exist_ok=True)
        node.write_text("# stub", encoding="utf-8")
        specs = self._fixture_specs(with_turbo=with_turbo, with_upscale=with_upscale)
        for folder, remote, size, _ in specs:
            path = self.h3_comfy / "models" / folder / Path(remote).name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(bytes(size))

    def test_preflight_isolated_from_wan22_comfy_dir(self):
        specs = patch.object(produce, "h3_selected_files", self._fixture_specs)
        specs.start()
        self.addCleanup(specs.stop)
        self._stub_h3_env()
        with patch.object(produce.shutil, "which", return_value="/usr/bin/ffmpeg"):
            # Passes even though D:\ai\ComfyUI (Wan 2.2) does not exist at all.
            produce.preflight(self.ai, "minimax_h3", self.report, h3_options={})
            with self.assertRaisesRegex(RuntimeError, "minimax_h3_fl2v_turbo_8step"):
                produce.preflight(self.ai, "minimax_h3", self.report, h3_options={"turbo": True})
            with self.assertRaisesRegex(RuntimeError, "minimax_h3_latent_upscaler_3d"):
                produce.preflight(self.ai, "minimax_h3", self.report, h3_options={"upscale": True})

        self._stub_h3_env(with_turbo=True, with_upscale=True)
        with patch.object(produce.shutil, "which", return_value="/usr/bin/ffmpeg"):
            produce.preflight(
                self.ai, "minimax_h3", self.report,
                h3_options={"turbo": True, "upscale": True},
            )
            folder, remote, _, _ = self._fixture_specs()[0]
            (self.h3_comfy / "models" / folder / Path(remote).name).write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, "minimax_h3_fl2va_pruned_int8"):
                produce.preflight(self.ai, "minimax_h3", self.report)

    def test_produce_dispatches_h3_visuals_and_validates_24fps_receipt(self):
        workspace = self.root / "sample"
        workspace.mkdir()
        expected = {"1": "a" * 64}
        calls = []

        def fake_stage(root, folder, name, *args, log_name=None):
            calls.append((root, name, args, log_name))
            (folder / "shot-01.mp4").touch()
            (folder / "shot-01.input.sha256").write_text(expected["1"], encoding="ascii")

        with patch.object(produce, "stage", side_effect=fake_stage), \
             patch.object(produce, "master") as mock_master, \
             patch.object(produce, "probe", return_value=107 / 24):
            actual = produce.produce(
                self.report, "AI", workspace, self.ai, "minimax_h3", expected,
                h3_options={"resolution": "768p", "upscale": True},
            )
            self.assertEqual(actual, expected)
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], self.h3_comfy)
            self.assertEqual(calls[0][1], "h3_visuals")
            self.assertEqual(calls[0][3], "minimax_h3.log")
            self.assertIn("--upscale", calls[0][2])
            mock_master.assert_called_once_with(self.report, "AI", workspace, engine="minimax_h3")

            # Re-run skips rendering because receipt and 107/24 duration both match.
            produce.produce(
                self.report, "AI", workspace, self.ai, "minimax_h3", expected,
                h3_options={"resolution": "768p", "upscale": True},
            )
            self.assertEqual(len(calls), 1)

    def test_produce_verifies_last_frame_receipt_and_rerenders_on_change(self):
        workspace = self.root / "sample_fl"
        workspace.mkdir()
        fl_report = {
            "orientation": "vertical",
            "bgm": "none",
            "shots": [{
                "first_frame": "keyframes/a.png",
                "last_frame": "keyframes/b.png",
                "video_prompt": "翻页过渡。",
                "h3_frames": 90,
            }],
        }
        expected = {"1": "a" * 64, "1:last": "b" * 64}
        calls = []

        def fake_stage(root, folder, name, *args, log_name=None):
            calls.append(name)
            (folder / "shot-01.mp4").touch()
            (folder / "shot-01.input.sha256").write_text(expected["1"], encoding="ascii")
            (folder / "shot-01.last.sha256").write_text(expected["1:last"], encoding="ascii")

        with patch.object(produce, "stage", side_effect=fake_stage), \
             patch.object(produce, "master"), \
             patch.object(produce, "probe", return_value=90 / 24):
            actual = produce.produce(fl_report, "AI", workspace, self.ai, "minimax_h3", expected, h3_options={})
            self.assertEqual(actual, expected)
            self.assertEqual(len(calls), 1)

            # Matching first + last receipts reuse cached shot.
            produce.produce(fl_report, "AI", workspace, self.ai, "minimax_h3", expected, h3_options={})
            self.assertEqual(len(calls), 1)

            # Changed last_frame receipt forces re-render.
            (workspace / "shot-01.last.sha256").write_text("c" * 64, encoding="ascii")
            produce.produce(fl_report, "AI", workspace, self.ai, "minimax_h3", expected, h3_options={})
            self.assertEqual(len(calls), 2)

    def test_master_duration_validation_for_24fps_without_ffmpeg(self):
        workspace = self.root / "master_h3_mock"
        workspace.mkdir()
        report = {
            "orientation": "vertical",
            "bgm": "none",
            "shots": [{"first_frame": "keyframes/a.png", "video_prompt": "test", "wan_frames": 61}],
        }
        # wan_frames=61 -> H3 107 frames @ 24 fps = 4.4583s (would fail Wan's 61/16=3.8125s check).
        with patch.object(mastering, "ffmpeg"), \
             patch.object(mastering, "probe", return_value=107 / 24):
            mastering.master(report, "Studio", workspace, engine="minimax_h3")
            with self.assertRaisesRegex(ValueError, "Wrong duration"):
                mastering.master(report, "Studio", workspace, engine="wan22")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "Requires FFmpeg")
    def test_master_accepts_24fps_h3_shot_duration(self):
        workspace = self.root / "master_h3"
        workspace.mkdir()
        # wan_frames=17 -> 17/16=1.0625s -> round(25.5)=26 -> snaps up to 39 frames @ 24 fps (1.625s).
        report = {
            "orientation": "vertical",
            "bgm": "none",
            "shots": [{"first_frame": "keyframes/a.png", "video_prompt": "test", "wan_frames": 17}],
        }
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x224:r=24",
             "-frames:v", "39", "-c:v", "libx264", workspace / "shot-01.mp4"],
            check=True,
        )
        mastering.master(report, "Studio", workspace, engine="minimax_h3")
        output = workspace / "vertical.mp4"
        self.assertAlmostEqual(mastering.probe(output, "v"), 39 / 24, delta=0.05)
        info = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
            "-show_entries", "stream=r_frame_rate,avg_frame_rate,nb_frames,nb_read_frames,start_time",
            "-of", "json", str(output),
        ], text=True))["streams"][0]
        self.assertEqual(info["r_frame_rate"], "24/1")
        self.assertEqual(info["avg_frame_rate"], "24/1")
        self.assertEqual(info["nb_frames"], "39")
        self.assertEqual(info["nb_read_frames"], "39")
        self.assertEqual(float(info["start_time"]), 0.0)
        self.assertTrue((workspace / "preview.png").is_file())

    def test_worker_refuses_minimax_h3_without_sample_dir(self):
        queue = self.root / "queue"
        queue.mkdir()
        env = dict(
            os.environ,
            PYTHONUTF8="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        subprocess.run(["git", "init", "-b", "render-queue"], cwd=queue, env=env, check=True,
                       capture_output=True)
        res = subprocess.run(
            [sys.executable, str(OPS / "gpu-worker/worker.py"),
             "--queue-dir", str(queue), "--engine", "minimax_h3", "--once"],
            env=env, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("minimax_h3 is for --sample-dir only", res.stderr + res.stdout)

    def test_worker_default_poll_sec_is_60_and_h3_skips_native_audio_by_default(self):
        # 1. Default poll interval lowered from 600s to 60s
        worker_src = (OPS / "gpu-worker/worker.py").read_text(encoding="utf-8")
        self.assertIn('add_argument("--poll-sec", type=int, default=60', worker_src)

        # 2. h3_cli_args and h3_visuals.parse_args default to silent (no audio VAE decode)
        silent_args = produce.h3_cli_args({"resolution": "768p"})
        self.assertNotIn("--keep-native-audio", silent_args)
        parsed_silent = h3_visuals.parse_args(["/tmp/dir", *silent_args])
        self.assertFalse(parsed_silent.keep_native_audio)

        audio_args = produce.h3_cli_args({"resolution": "768p", "keep_native_audio": True})
        self.assertIn("--keep-native-audio", audio_args)
        parsed_audio = h3_visuals.parse_args(["/tmp/dir", *audio_args])
        self.assertTrue(parsed_audio.keep_native_audio)

    def test_produce_re_renders_only_when_native_audio_requested_and_missing(self):
        workspace = self.root / "sample_native"
        workspace.mkdir()
        expected = {"1": "a" * 64}
        calls = []

        def fake_stage(root, folder, name, *args, log_name=None):
            calls.append(args)
            (folder / "shot-01.mp4").touch()
            (folder / "shot-01.input.sha256").write_text(expected["1"], encoding="ascii")
            if "--keep-native-audio" in args:
                (folder / "shot-01.native.mp4").touch()

        with patch.object(produce, "stage", side_effect=fake_stage), \
             patch.object(produce, "master"), \
             patch.object(produce, "probe", return_value=107 / 24):
            # Silent production: does NOT pass --keep-native-audio and does NOT create .native.mp4
            produce.produce(self.report, "AI", workspace, self.ai, "minimax_h3", expected, h3_options={})
            self.assertEqual(len(calls), 1)
            self.assertNotIn("--keep-native-audio", calls[0])
            self.assertFalse((workspace / "shot-01.native.mp4").exists())

            # Re-running silent reuses cache
            produce.produce(self.report, "AI", workspace, self.ai, "minimax_h3", expected, h3_options={})
            self.assertEqual(len(calls), 1)

            # Requesting keep_native_audio triggers re-render because shot-01.native.mp4 is absent
            produce.produce(self.report, "AI", workspace, self.ai, "minimax_h3", expected,
                            h3_options={"keep_native_audio": True})
            self.assertEqual(len(calls), 2)
            self.assertIn("--keep-native-audio", calls[1])
            self.assertTrue((workspace / "shot-01.native.mp4").exists())

            # Re-running keep_native_audio reuses cache once .native.mp4 exists
            produce.produce(self.report, "AI", workspace, self.ai, "minimax_h3", expected,
                            h3_options={"keep_native_audio": True})
            self.assertEqual(len(calls), 2)

    def test_stage_error_captures_sanitized_log_tail_and_worker_persists_it(self):
        # 1. sanitize_log_text collapses CR progress bars, strips ANSI, and enforces line/char bounds
        raw = (
            "\x1b[32mMiniMax H3 config: 768p\x1b[0m\r\n"
            "  0%|          | 0/20\r 50%|#####     | 10/20\r100%|##########| 20/20\r\n"
            "\n"
            "Encoding H3 conditioning for shot 1\n"
            "Fatal Python error: Segmentation fault\n"
        )
        cleaned = produce.sanitize_log_text(raw, max_lines=3, max_chars=200)
        self.assertEqual(
            cleaned.splitlines(),
            [
                "100%|##########| 20/20",
                "Encoding H3 conditioning for shot 1",
                "Fatal Python error: Segmentation fault",
            ],
        )

        # 2. stage() raises StageError (subclass of RuntimeError) with log_name & log_tail
        fake_root = self.root / "fake_env"
        py = produce.python_in(fake_root)
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_bytes(b"")
        work = self.root / "stage_work"
        work.mkdir()

        def fake_call(cmd, cwd=None, env=None, stdout=None, stderr=None):
            stdout.write("Line 1: Loading Qwen3-VL-32B\nLine 2: Released H3 text encoder\n")
            stdout.flush()
            return 3221225477

        with patch.object(produce.subprocess, "call", side_effect=fake_call):
            with self.assertRaises(produce.StageError) as ctx:
                produce.stage(fake_root, work, "h3_visuals", "--resolution", "768p", log_name="minimax_h3.log")
        self.assertIn("h3_visuals exited 3221225477", str(ctx.exception))
        self.assertEqual(ctx.exception.log_name, "minimax_h3.log")
        self.assertIn("Released H3 text encoder", ctx.exception.log_tail)

        # 3. worker.process persists error_log & error_log_tail in status.json on failure
        sys.path.insert(0, str(OPS / "gpu-worker"))
        sys.path.insert(0, str(OPS / "scripts"))
        try:
            import handoff
            import worker
        finally:
            sys.path.pop(0)
            sys.path.pop(0)

        q = self.root / "q_tail"
        q.mkdir()
        env = dict(
            os.environ,
            PYTHONUTF8="1",
            GIT_AUTHOR_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Test",
            GIT_COMMITTER_EMAIL="test@example.invalid",
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
        )
        subprocess.run(["git", "init", "-b", "render-queue"], cwd=q, env=env, check=True, capture_output=True)
        job = q / "jobs/test-tail-job"
        job.mkdir(parents=True)
        report = {
            "schema_version": 2,
            "slug": "test-tail-job",
            "title": "Tail test",
            "niche_id": "lab",
            "column_id": "lab_experiment",
            "lane": "trial",
            "review_only": True,
            "publish_targets": [],
            "orientation": "vertical",
            "bgm": "none",
            "art_direction": "test",
            "characters": {"cat": {"appearance": "orange cat"}},
            "render_engine": "minimax_h3",
            "shots": [{"shot_id": 1, "characters": ["cat"], "image_prompt": "cat", "video_prompt": "cat moves", "h3_frames": 90}],
        }
        mf = handoff.manifest(report, "content/2026-12-25/test-tail-job", "AI")
        handoff.write(job / "episode_script.json", report)
        handoff.write(job / "manifest.json", mf)
        handoff.write(job / "status.json", {
            "slug": "test-tail-job", "revision": mf["revision"], "state": "pending",
            "completed_shots": 0, "total_shots": 1,
        })
        subprocess.run(["git", "add", "."], cwd=q, env=env, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "seed"], cwd=q, env=env, check=True, capture_output=True)

        ns = type("Args", (), {
            "queue_dir": q, "ai_root": self.ai, "cache": self.root / "cache",
            "engine": "wan22", "dry_run": False, "sample_dir": None, "sample_tag": None,
            "no_push": True, "h3_comfy_dir": None,
        })()
        boom = produce.StageError(
            "h3_visuals exited 3221225477. See local minimax_h3.log for this revision",
            log_name="minimax_h3.log",
            log_tail="MiniMax H3 config: 768p\nEncoding H3 conditioning for shot 1",
        )
        with patch.object(produce, "preflight"), \
             patch.object(produce, "produce", side_effect=boom):
            with self.assertRaises(produce.StageError):
                worker.process(ns, job)

        st = handoff.read(job / "status.json")
        self.assertEqual(st["state"], "failed")
        self.assertEqual(st["error_log"], "minimax_h3.log")
        self.assertIn("Encoding H3 conditioning for shot 1", st["error_log_tail"])
