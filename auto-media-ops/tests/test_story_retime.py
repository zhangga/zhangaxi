"""Local receipt fixtures and mock codecs. No MPS, worktree or external services."""
from __future__ import annotations

import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))
import handoff
import story_retime as rt

REAL_RENDER = rt._render


class RetimeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.use(patch.object(rt.queue, "OPS", self.root))
        self.use(patch.object(rt.queue, "worktree", side_effect=AssertionError("live queue")))
        self.use(patch.object(handoff, "git", side_effect=AssertionError("git")))
        self.use(patch.object(rt.subprocess, "Popen", side_effect=AssertionError("external process")))
        (self.root / "config").mkdir()
        (self.root / "config/brand.yaml").write_text("")
        self.ep = self.root / "content/2026-12-21/xiaoman-blue-ep04-1234567890ab"
        self.ep.mkdir(parents=True)
        script = handoff.read(OPS / "templates/episode_script.json")
        script["shots"][0]["shot_id"] = "start"
        handoff.write(self.ep / "episode_script.json", dict(
            script, slug=self.ep.name, episode="EP04", lane="production", review_only=False,
            common_opening={"through_shot": "start", "seconds": 3}))
        for name in ("master_brief.md", "script.md"):
            (self.ep / name).write_text("选题")
        self.slug = "xm-ep04-1234567890ab-test"
        directory = self.ep.parent / self.slug
        (directory / "keyframes").mkdir(parents=True)
        image = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(48) + b"\x00\x00\x00\x00IEND\xaeB`\x82"
        (directory / "keyframes/shot.png").write_bytes(image)
        shots = [dict(shot_id=name, first_frame="keyframes/shot.png", wan_frames=frames,
                      video_prompt="抬脚", characters=["小满"], sfx="none", line="", subtitle="")
                 for name, frames in (("steps", 53), ("paw", 37))]
        report = dict(script, slug=self.slug, episode="EP04", shots=shots)
        handoff.write(directory / "episode_script.json", report)
        mf = rt.production._manifests(self.ep, [self.slug])[0][self.slug]
        self.package = dict(slug=self.slug, revision=mf["revision"])
        self.book, _ = rt.production._reservations(self.ep)
        self.book.parent.mkdir(parents=True)
        handoff.write(self.book, {self.slug: dict(revision=mf["revision"], sent=True)})
        self.out = directory / "video/review" / mf["revision"]
        self.out.mkdir(parents=True)
        for name in handoff.delivery_files(report):
            (self.out / name).write_bytes(name.encode())
        self.receipt = self.out / "delivery.json"
        self.status = dict(self.package, state="done", engine="wan22", completed_shots=2,
                           first_frame_sha256=handoff.frame_receipt(report, mf["first_frames"]),
                           files={f.name: handoff.checksum(f) for f in self.out.iterdir()})
        handoff.write(self.receipt, self.status)
        self.cache = self.root / "state/story-service/rife" / self.ep.name
        self.render = self.use(patch.object(rt, "_render", side_effect=self.fake_render))

    def use(self, patcher):
        obj = patcher.start()
        self.addCleanup(patcher.stop)
        return obj

    def fake_render(self, src, dst, offset, count, matrix):
        self.assertEqual(src.read_bytes(), b"vertical.mp4")
        self.assertTrue(src.is_relative_to(self.cache))
        self.assertTrue(dst.is_relative_to(self.cache))
        dst.write_bytes(f"{offset}-{count}-{matrix}".encode())

    def run_retime(self, packages=None):
        with patch.object(rt, "_tools"), patch.object(rt, "_probe", return_value="bt601"):
            return rt.retime(self.ep, [self.package] if packages is None else packages, {})

    def test_full_shot_timing_index_and_reuse(self):
        result = self.run_retime()
        self.assertEqual(result, handoff.read(Path(result["index"])))
        self.assertEqual([(s["index"], s["shot_id"], s["offset"], s["count"], s["fps"], s["frames"])
                          for s in result["shots"]], [(1, "steps", 0, 53, 32, 106), (2, "paw", 53, 37, 32, 74)])
        for s in result["shots"]:
            self.assertEqual(handoff.checksum(Path(s["file"])), s["sha256"])
        self.assertEqual(self.run_retime(), result)
        self.assertEqual(self.render.call_count, 2)

    def test_interrupted_batch_resumes_only_missing_shot(self):
        def interrupt(src, dst, offset, count, matrix):
            self.fake_render(src, dst, offset, count, matrix)
            if offset:
                raise RuntimeError("interrupted")

        self.render.side_effect = interrupt
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.run_retime()
        self.assertFalse((self.cache / "index.json").exists())
        self.assertEqual(len(list(self.cache.rglob("*.mp4"))), 1)
        self.render.side_effect = self.fake_render
        self.run_retime()
        self.assertEqual([call.args[2] for call in self.render.call_args_list], [0, 53, 53])

    def test_cannot_select_unregistered_or_altered_inputs(self):
        for batch in ([], [dict(self.package, revision="../outside")], [dict(self.package, offset=0)],
                      [self.package, self.package], [dict(self.package, slug="xm-ep04-ba9876543210-old")]):
            with self.subTest(batch=batch), self.assertRaises(ValueError):
                self.run_retime(batch)
        for change in (dict(slug="other"), dict(revision="other"), dict(state="pending"),
                       dict(engine="other"), dict(completed_shots=1), dict(first_frame_sha256={}),
                       dict(files={}), dict(files=None)):
            handoff.write(self.receipt, dict(self.status, **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.run_retime()
        handoff.write(self.receipt, self.status)
        clip = self.out / "vertical.mp4"
        clip.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "vertical.mp4"):
            self.run_retime()
        clip.write_bytes(b"vertical.mp4")
        self.book.unlink()
        with self.assertRaisesRegex(ValueError, "登记"):
            self.run_retime()
        self.render.assert_not_called()
        self.assertFalse(self.cache.exists())

    def test_rejects_links_into_or_out_of_cache_and_delivery(self):
        orig = self.out / "vertical.mp4"
        stored = self.root / "outside.mp4"
        orig.rename(stored)
        for link in (orig.symlink_to, orig.hardlink_to):
            link(stored)
            with self.assertRaises(ValueError):
                self.run_retime()
            orig.unlink()
        stored.rename(orig)
        self.cache.parent.symlink_to(self.ep, target_is_directory=True)
        with self.assertRaises(ValueError):
            self.run_retime()
        self.cache.parent.unlink()
        self.render.assert_not_called()
        result = self.run_retime()
        movie = Path(result["shots"][0]["file"])
        movie.write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "缓存"):
            self.run_retime()
        movie.unlink()
        movie.symlink_to(orig)
        with self.assertRaisesRegex(ValueError, "链接"):
            self.run_retime()

    def test_only_fixed_toolchain_and_verified_model(self):
        with self.assertRaisesRegex(ValueError, "环境"):
            rt.retime(self.ep, [self.package], {"rife_python": "/bin/sh"})
        self.render.assert_not_called()
        home = self.root / "runtime"
        python = home / "rife/bin/python"
        python.parent.mkdir(parents=True)
        ff, probe, model = home / "ffmpeg", self.root / "ffprobe", self.root / rt.MODEL
        for path in (python, ff, probe, model):
            path.write_bytes(b"fixture")
            path.chmod(0o700)
        tools = dict(rife_python=str(python), ffmpeg=str(ff), ffprobe=str(probe),
                     ffprobe_lib=str(probe.parent), rife=str(model))
        with patch.multiple(rt.runtime, PYTHON=python, RUNTIME=home, MODELS=self.root, COMPOSITOR=self.root,
                            FFMPEG_SHA=handoff.checksum(ff)), self.assertRaisesRegex(ValueError, rt.MODEL):
            rt._tools(tools)

    def test_probe_checks_geometry_frame_count_and_real_duration(self):
        v = dict(codec_type="video", codec_name="h264", width=1080, height=1920, pix_fmt="yuv420p",
                 avg_frame_rate="16/1", r_frame_rate="16/1", nb_read_frames="37", nb_frames="37",
                 duration="2.312500", start_time="0.000000")
        with patch.object(rt.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(dict(streams=[v])))
            self.assertEqual(rt._probe(self.out / "vertical.mp4", 37), "bt601")
            for change in (dict(width=480), dict(nb_read_frames="36"), dict(duration="2.3"),
                           dict(start_time=".1"), dict(r_frame_rate="30/1")):
                run.return_value.stdout = json.dumps(dict(streams=[dict(v, **change)]))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    rt._probe(self.out / "vertical.mp4", 37)

    def test_pixel_stream_doubles_without_crossing_cuts(self):
        def double(raw):
            dst = io.BytesIO()
            with patch.multiple(rt, WIDTH=1, HEIGHT=1):
                rt._double(io.BytesIO(raw), dst, lambda r: r, lambda a, b: b"mid")
            return dst.getvalue()

        self.assertEqual(double(b"AAABBBCCC"), b"AAAmidBBBmidCCCCCC")
        self.assertEqual(double(b"DDDFFF"), b"DDDmidFFFFFF")
        for bad in (b"", b"ABCD"):
            with self.assertRaises(ValueError):
                double(bad)

    def test_minimax_h3_24fps_to_48fps_retime_and_mixed_batch(self):
        sys.path.insert(0, str(OPS / "gpu-worker"))
        try:
            import h3_visuals
        finally:
            sys.path.pop(0)
        for sample in ({"wan_frames": 61}, {"wan_frames": 81}, {"h3_frames": 90}, {"duration_sec": 5.0}, {}):
            self.assertEqual(handoff.h3_frame_count(sample), h3_visuals.h3_frame_count(sample))

        h3_slug = "xm-ep04-1234567890ab-h3"
        h3_dir = self.ep.parent / h3_slug
        (h3_dir / "keyframes").mkdir(parents=True)
        image_a = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes(48) + b"\x00\x00\x00\x00IEND\xaeB`\x82"
        image_b = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + bytes([1] * 48) + b"\x00\x00\x00\x00IEND\xaeB`\x82"
        (h3_dir / "keyframes/a.png").write_bytes(image_a)
        (h3_dir / "keyframes/b.png").write_bytes(image_b)
        script = handoff.read(OPS / "templates/shot_pack_h3.json")
        h3_shots = [
            dict(shot_id="open-1", first_frame="keyframes/a.png", last_frame="keyframes/b.png",
                 h3_frames=90, video_prompt="魔法翻页", characters=["小满"], sfx="none", line="", subtitle=""),
            dict(shot_id="open-2", first_frame="keyframes/b.png",
                 h3_frames=107, video_prompt="蓝豆抬头", characters=["蓝豆"], sfx="none", line="", subtitle=""),
        ]
        h3_report = dict(script, slug=h3_slug, episode="EP04", shots=h3_shots)
        handoff.write(h3_dir / "episode_script.json", h3_report)
        mf = rt.production._manifests(self.ep, [h3_slug])[0][h3_slug]
        h3_pkg = dict(slug=h3_slug, revision=mf["revision"])
        book_data = handoff.read(self.book)
        book_data[h3_slug] = dict(revision=mf["revision"], sent=True)
        handoff.write(self.book, book_data)
        h3_out = h3_dir / "video/review" / mf["revision"]
        h3_out.mkdir(parents=True)
        for name in handoff.delivery_files(h3_report):
            (h3_out / name).write_bytes(name.encode())
        h3_status = dict(
            h3_pkg, state="done", engine="minimax_h3", completed_shots=2,
            first_frame_sha256=handoff.frame_receipt(h3_report, mf["first_frames"]),
            files={f.name: handoff.checksum(f) for f in h3_out.iterdir()},
        )
        handoff.write(h3_out / "delivery.json", h3_status)

        seen_render_fps = []

        def fake_render_any(src, dst, offset, count, matrix, in_fps=16):
            seen_render_fps.append((offset, count, in_fps))
            dst.write_bytes(f"{offset}-{count}-{matrix}-{in_fps}".encode())

        self.render.side_effect = fake_render_any
        with patch.object(rt, "_tools"), patch.object(rt, "_probe", return_value="bt601") as probe_mock:
            h3_result = rt.retime(self.ep, [h3_pkg], {})
        self.assertEqual(
            [(c.args[1], c.kwargs) for c in probe_mock.call_args_list],
            [(197, {"in_fps": 24}), (180, {"output": True, "in_fps": 24}), (214, {"output": True, "in_fps": 24})],
        )
        self.assertEqual(seen_render_fps, [(0, 90, 24), (90, 107, 24)])
        self.assertEqual(
            [(s["shot_id"], s["offset"], s["count"], s["fps"], s["frames"]) for s in h3_result["shots"]],
            [("open-1", 0, 90, 48, 180), ("open-2", 90, 107, 48, 214)],
        )
        self.assertIn("48 fps", h3_result["detail"])

        # Mixed Wan 2.2 (16->32) + MiniMax H3 (24->48) batch stays accurate per reel.
        with patch.object(rt, "_tools"), patch.object(rt, "_probe", return_value="bt601"):
            mixed = rt.retime(self.ep, [self.package, h3_pkg], {})
        self.assertEqual([s["fps"] for s in mixed["shots"]], [32, 32, 48, 48])
        self.assertIn("32fps/48fps", mixed["detail"])

    def test_probe_supports_24fps_h3_and_render_uses_frame_exact_trim(self):
        v24 = dict(codec_type="video", codec_name="h264", width=1080, height=1920, pix_fmt="yuv420p",
                   avg_frame_rate="24/1", r_frame_rate="24/1", nb_read_frames="197", nb_frames="197",
                   duration=f"{197 / 24:.6f}", start_time="0.000000")
        with patch.object(rt.subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, stdout=json.dumps(dict(streams=[v24])))
            self.assertEqual(rt._probe(self.out / "vertical.mp4", 197, in_fps=24), "bt601")
            for bad in (dict(r_frame_rate="16/1"), dict(avg_frame_rate="24000/1001"), dict(nb_read_frames="196")):
                run.return_value.stdout = json.dumps(dict(streams=[dict(v24, **bad)]))
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    rt._probe(self.out / "vertical.mp4", 197, in_fps=24)

        # Verify _render uses frame-exact trim=start_frame and -r 48 for 24fps inputs.
        popen_cmds = []

        class DummyProc:
            def __init__(self, cmd):
                self.cmd = cmd
                self.stdout = io.BytesIO(b"")
                self.stdin = io.BytesIO()
                self.returncode = 0

            def wait(self, timeout=None):
                return 0

            def poll(self):
                return 0

            def kill(self):
                pass

        def fake_popen(cmd, **kwargs):
            popen_cmds.append(cmd)
            return DummyProc(cmd)

        with patch.object(rt.subprocess, "Popen", side_effect=fake_popen):
            REAL_RENDER(self.out / "vertical.mp4", self.root / "shot.mp4", 90, 107, "bt601", in_fps=24)
        self.assertEqual(len(popen_cmds), 3)
        dec_cmd, _mps_cmd, enc_cmd = popen_cmds
        self.assertNotIn("-ss", dec_cmd)
        self.assertIn("trim=start_frame=90:end_frame=197,setpts=PTS-STARTPTS", dec_cmd[dec_cmd.index("-vf") + 1])
        self.assertEqual(enc_cmd[enc_cmd.index("-r") + 1], "48")


if __name__ == "__main__":
    unittest.main()
