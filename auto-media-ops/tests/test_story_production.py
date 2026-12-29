"""Temporary episode, desktop, Git origin and queue. No live GPU or services."""
from __future__ import annotations

import base64
import errno
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "scripts"))

import handoff
from handoff import git, read, write
import render_queue as queue
import story_media
import story_production as production
import story_review

NAME = "ep05-1234567890ab"
SHOT = f"xm-{NAME}-01"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.wt = self.root / "queue"
        self.ep = self.root / "content/2026-12-25" / f"xiaoman-blue-{NAME}"
        self.ep.mkdir(parents=True)
        self.template = read(OPS / "templates/episode_script.json")
        self.report = dict(self.template, slug=self.ep.name, episode="EP05", lane="production",
                           review_only=False, common_opening={"through_shot": "intro", "seconds": 3})
        self.report["shots"][0]["shot_id"] = "intro"
        write(self.ep / "episode_script.json", self.report)
        for name in ("master_brief.md", "script.md"):
            (self.ep / name).write_text("本集内容", encoding="utf-8")
        self.use(patch.multiple(queue, OPS=self.root, WT=self.wt))

    def use(self, patcher):
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result


class Packages(Project):
    def setUp(self):
        super().setUp()
        (self.root / "config").mkdir()
        (self.root / "config/brand.yaml").write_text("", encoding="utf-8")
        self.package = self.make_package(SHOT)
        self.job = self.wt / "jobs" / SHOT
        if not (shutil.which("ffprobe") or (story_media.REMOTION / "ffprobe").is_file()):
            self.use(patch.object(production, "_image"))

    def make_package(self, slug):
        packet = self.ep.parent / slug
        (packet / "keyframes").mkdir(parents=True)
        (packet / "keyframes/frame.png").write_bytes(PNG)
        shot = dict(first_frame="keyframes/frame.png", line="", subtitle="", video_prompt="冒出一只靴子",
                    characters=["蓝豆"], wan_frames=49, sfx="none")
        write(packet / "episode_script.json", dict(self.template, slug=slug, episode="EP05", shots=[shot]))
        return packet

    def stage_package(self):
        draft = self.ep / "video/review/work/queue" / SHOT
        draft.parent.mkdir(parents=True)
        self.package.rename(draft)
        return draft


class PreflightTests(Packages):
    def setUp(self):
        super().setUp()
        self.draft = self.stage_package()
        for module, name in ((queue, "worktree"), (handoff, "git"), (production, "_reservations"),
                             (production, "_queue_lock"), (production, "_export")):
            self.use(patch.object(module, name, side_effect=AssertionError(name)))

    def test_ep11_checks_new_packet_against_selected_story_before_queue_access(self):
        ep = self.ep.rename(self.ep.with_name(self.ep.name.replace("ep05", "ep11")))
        slug = SHOT.replace("ep05", "ep11")
        old = ep / "video/review/work/queue" / SHOT
        packet = old.rename(old.with_name(slug))
        path = packet / "episode_script.json"
        plan = dict(self.report, episode="EP11", slug=ep.name)
        plan["shots"][1]["shot_id"] = "reaction"
        write(ep / "episode_script.json", plan)
        report = dict(read(path), episode="EP11", slug=slug, render_engine="minimax_h3")
        intro = dict(report["shots"][0], shot_id="intro", h3_frames=90)
        extra = dict(intro, shot_id="unselected")
        write(path, dict(report, shots=[intro, extra]))
        with self.assertRaisesRegex(ValueError, "unselected"):
            production.preflight_packages(ep, [slug])
        write(path, dict(report, shots=[intro]))
        production.preflight_packages(ep, [slug])
        # A leftover dual-edit timeline can include shots that only appear in the longer cut.
        write(ep / "timeline.json", {"short": {"shots": [{"id": "intro"}]},
                                      "long": {"shots": [{"id": "intro"}, {"id": "reaction"}]}})
        write(path, dict(report, shots=[intro, dict(intro, shot_id="reaction")]))
        with self.assertRaisesRegex(ValueError, "reaction"):
            production.preflight_packages(ep, [slug])
        # Manual CLI submission must reject the same extra shot before touching Git.
        exported = packet.rename(ep.parent / slug)
        with self.assertRaisesRegex(ValueError, "reaction"):
            queue.submit_dirs([exported], quiet=True)
        write(exported / "episode_script.json", dict(report, shots=[intro]))
        queue.episode_manifest(exported, read(exported / "episode_script.json"), "AI")
        plan["shots"][0].update(shot_id="revised", source_shot="intro")
        plan["common_opening"]["through_shot"] = "revised"
        write(ep / "episode_script.json", plan)
        write(ep / "timeline.json", {"short": [{"id": "revised", "src": "intro"}]})
        production.preflight_packages(ep, [slug])
        write(ep / "timeline.json", {"short": [{"id": {}}]})
        with self.assertRaisesRegex(ValueError, "时间轴"):
            production.preflight_packages(ep, [slug])

    def test_read_only_and_only_decodes_declared_frames(self):
        extra = self.make_package(SHOT + "-extra")
        (self.draft / "keyframes/unused.png").write_bytes(b"not an image")

        def snapshot():
            return {p: p.stat().st_mtime_ns for p in self.root.rglob("*")}

        before = snapshot()
        with patch.object(production, "_image", wraps=production._image) as image:
            production.preflight_packages(self.ep, [SHOT, extra.name])
        self.assertEqual(before, snapshot())
        self.assertEqual([call.args[0] for call in image.call_args_list],
                         [p / "keyframes/frame.png" for p in (self.draft, extra)])

    def test_invalid_project_or_package_names_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "重复"):
            production.preflight_packages(self.ep, [SHOT, SHOT])
        (self.ep / "script.md").unlink()
        with self.assertRaisesRegex(ValueError, "script.md"):
            production.preflight_packages(self.ep, [SHOT])

    def test_missing_and_malformed_inputs_identify_the_package(self):
        path = self.draft / "episode_script.json"
        report = read(path)
        path.unlink()
        with self.assertRaisesRegex(ValueError, f"{SHOT}/episode_script.json"):
            production.preflight_packages(self.ep, [SHOT])
        for fields in (dict(characters=[["蓝豆"]]), dict(wan_frames=64), dict(line="Oops")):
            with self.subTest(fields=fields), self.assertRaisesRegex(ValueError, SHOT):
                write(path, dict(report, shots=[dict(report["shots"][0], **fields)]))
                production.preflight_packages(self.ep, [SHOT])
        write(path, report)
        (self.draft / "keyframes/frame.png").unlink()
        with self.assertRaisesRegex(ValueError, f"{SHOT}.*keyframes/frame.png"):
            production.preflight_packages(self.ep, [SHOT])

    def test_distinguish_bad_image_from_missing_tool(self):
        with patch.object(production, "_image", side_effect=ValueError("无效图片")):
            with self.assertRaisesRegex(ValueError, f"{SHOT}/keyframes/frame.png.*无效图片"):
                production.preflight_packages(self.ep, [SHOT])
        with patch.object(production, "_image", side_effect=FileNotFoundError("ffprobe")):
            with self.assertRaisesRegex(RuntimeError, "ffprobe"):
                production.preflight_packages(self.ep, [SHOT])


@unittest.skipIf(os.name != "posix", "Mac production runner")
class QueueTests(Packages):
    def setUp(self):
        super().setUp()
        self.use(patch.dict(os.environ, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_GLOBAL=os.devnull,
                            GIT_CONFIG_NOSYSTEM="1", LC_ALL="C", GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
                            GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid"))
        git(self.root, "init", "--bare", "origin.git")
        git(self.root, "init", "-b", "render-queue", "queue")
        git(self.wt, "commit", "--allow-empty", "-m", "isolated")
        git(self.wt, "remote", "add", "origin", str(self.root / "origin.git"))
        git(self.wt, "push", "origin", "render-queue")

    def submit(self):
        return production.submit_packages(self.ep, [SHOT])

    def test_another_runner_cannot_enter_until_lock_is_released(self):
        child = """import fcntl, os
fd = os.open(".", os.O_RDONLY)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    raise SystemExit(42)
"""
        def lock_result():
            return subprocess.run([sys.executable, "-I", "-c", child], cwd=self.root, timeout=10).returncode

        with production._queue_lock():
            self.assertEqual(lock_result(), 42)
        self.assertEqual(lock_result(), 0)

    def test_export_only_json_and_referenced_frames(self):
        draft = self.stage_package()
        (draft / "unrelated.py").write_text("raise SystemExit()")
        (draft / "keyframes/unused.png").write_bytes(PNG)
        packets = self.submit()
        self.assertEqual(self.submit(), packets)
        self.assertTrue((self.root / f"state/story-service/packages/{self.ep.name}.json").is_file())
        self.assertTrue((draft / "keyframes/unused.png").exists())
        self.assertEqual({p.relative_to(self.package).as_posix() for p in self.package.rglob("*") if p.is_file()},
                         {"episode_script.json", "keyframes/frame.png"})
        self.assertEqual(read(self.job / "manifest.json")["episode_dir"], self.package.relative_to(self.root).as_posix())
        original = read(self.package / "episode_script.json")
        write(draft / "episode_script.json", dict(original, title="修改分镜"))
        with self.assertRaisesRegex(ValueError, "同名"):
            self.submit()
        self.assertEqual(read(self.package / "episode_script.json"), original)
        write(draft / "episode_script.json", original)
        path = draft / "keyframes/frame.png"
        path.write_bytes(PNG[:40] + b"x" + PNG[41:])
        with self.assertRaisesRegex(ValueError, "同名"):
            self.submit()
        self.assertEqual((self.package / "keyframes/frame.png").read_bytes(), PNG)

    def test_staging_rejects_links_even_when_not_referenced(self):
        draft = self.stage_package()
        (draft / "extra").symlink_to(self.ep / "script.md")
        with self.assertRaisesRegex(ValueError, "链接"):
            self.submit()
        (draft / "extra").unlink()
        work = draft.parent.parent
        work.rename(self.root / "outside")
        work.symlink_to(self.root / "outside", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "链接"):
            self.submit()
        self.assertFalse(self.package.exists())
        self.assertFalse(self.job.exists())

    def deliver(self, state="done", bad_frame=False):
        mf, report, status = handoff.load_job(self.job)
        delivery = self.job / "delivery"
        delivery.mkdir(exist_ok=True)
        for name in handoff.delivery_files(report):
            (delivery / name).write_bytes(name.encode())
        status.update(state=state, completed_shots=1, engine="wan22",
                      first_frame_sha256={} if bad_frame else handoff.frame_receipt(report, mf["first_frames"]),
                      files={p.name: handoff.checksum(p) for p in delivery.iterdir()})
        write(self.job / "status.json", status)
        handoff.commit(self.wt, self.job, "fake delivery", push=True)

    def test_submit_and_collect_specific_revision_immutable(self):
        (self.package / "unrelated.py").write_text("raise SystemExit()")
        packets = self.submit()
        head = git(self.wt, "rev-parse", "HEAD")
        self.assertFalse((self.job / "unrelated.py").exists())
        self.assertEqual(packets, self.submit())
        self.assertEqual(head, git(self.wt, "rev-parse", "HEAD"))
        self.assertFalse(production.collect_packages(self.ep, packets)["ready"])
        with self.assertRaisesRegex(ValueError, "版本已变化"):
            production.collect_packages(self.ep, [dict(packets[0], revision="other")])
        self.deliver()
        delivered = git(self.wt, "rev-parse", "HEAD")
        for _ in range(2):
            self.assertTrue(production.collect_packages(self.ep, packets)["ready"])
        local = self.package / "video/review" / packets[0]["revision"]
        self.assertEqual((local / "vertical.mp4").read_bytes(), b"vertical.mp4")
        self.assertFalse((self.package / "video/delivery.json").exists())
        self.assertEqual(read(self.job / "status.json")["state"], "done")
        self.assertEqual(delivered, git(self.wt, "rev-parse", "HEAD"))
        (local / "vertical.mp4").write_bytes(b"edited")
        with self.assertRaisesRegex(ValueError, "保留"):
            production.collect_packages(self.ep, packets)
        self.assertEqual((local / "vertical.mp4").read_bytes(), b"edited")
        report = read(self.package / "episode_script.json")
        write(self.package / "episode_script.json", dict(report, title="change"))
        with self.assertRaisesRegex(ValueError, "不可改版"):
            self.submit()
        self.assertEqual(delivered, git(self.wt, "rev-parse", "HEAD"))

    def test_interrupted_push_is_reconciled_without_duplicate(self):
        def lost_response(wt, *args, **kwargs):
            result = git(wt, *args, **kwargs)
            if args[0] == "push":
                raise RuntimeError("lost response")
            return result

        with patch.object(handoff, "git", side_effect=lost_response), self.assertRaisesRegex(RuntimeError, "lost"):
            self.submit()
        with patch.object(queue, "submit_dirs", side_effect=AssertionError("unexpected retry")):
            self.assertEqual(self.submit()[0]["slug"], SHOT)
        self.assertEqual(git(self.wt, "rev-list", "--count", "HEAD"), "2")

    def advance_remote(self, slug):
        # A second isolated checkout simulates a worker update while the Mac is staging.
        other = self.root / "other"
        git(self.root, "clone", "-b", "render-queue", "origin.git", "other")
        path = other / "jobs" / slug / "status.json"
        path.parent.mkdir(parents=True)
        write(path, {"state": "rendering"})
        git(other, "add", "jobs")
        git(other, "commit", "-m", "parallel update")
        git(other, "push", "origin", "render-queue")

    def staged_with_update(self, slug):
        submit_dirs = queue.submit_dirs

        def race(*args, **kwargs):
            result = submit_dirs(*args, **kwargs)
            self.advance_remote(slug)
            return result

        with patch.object(queue, "submit_dirs", side_effect=race):
            return self.submit()

    def test_disjoint_change_reconciled_before_push(self):
        self.staged_with_update("parallel")
        self.assertEqual(git(self.wt, "rev-list", "--count", "origin/render-queue"), "3")
        self.assertEqual(read(self.wt / "jobs/parallel/status.json"), {"state": "rendering"})
        self.assertEqual(read(self.job / "status.json")["state"], "pending")

    def test_overlapping_change_is_not_retried_or_pushed(self):
        with self.assertRaisesRegex(RuntimeError, "Conflicting queue updates"):
            self.staged_with_update(SHOT)
        self.assertEqual(git(self.wt, "rev-list", "--count", "origin/render-queue"), "2")
        self.assertIsNone(git(self.wt, "show", f"origin/render-queue:jobs/{SHOT}/manifest.json", check=False))

    def test_race_at_push_requests_bounded_worker_retry_and_keeps_commit(self):
        def race(wt, *args, **kwargs):
            if args[0] == "push":
                self.advance_remote("parallel")
            return git(wt, *args, **kwargs)

        with patch.object(handoff, "git", side_effect=race), self.assertRaises(ConnectionError):
            self.submit()
        with patch.object(queue, "submit_dirs", side_effect=AssertionError("unexpected resubmit")):
            self.assertEqual(self.submit()[0]["slug"], SHOT)
        self.assertEqual(git(self.wt, "rev-list", "--count", "origin/render-queue", "--", f"jobs/{SHOT}"), "1")

    def test_network_failure_is_retryable_but_auth_failure_is_not(self):
        with patch.object(queue, "worktree", side_effect=RuntimeError("Could not resolve hostname fixture")):
            with self.assertRaises(ConnectionError):
                self.submit()
        with patch.object(queue, "worktree", side_effect=RuntimeError("Permission denied (publickey)")):
            with self.assertRaises(RuntimeError):
                self.submit()
        self.assertFalse(self.job.exists())

    def test_failed_push_is_resumed_without_recreating_jobs(self):
        with patch.object(handoff, "git", side_effect=lambda wt, *args, **kw:
                          git(wt, *args, **kw) if args[0] != "push" else self.fail("offline")):
            with self.assertRaisesRegex(AssertionError, "offline"):
                self.submit()
        with patch.object(queue, "submit_dirs", side_effect=AssertionError("unexpected retry")):
            self.assertEqual(self.submit()[0]["slug"], SHOT)
        self.assertEqual(git(self.wt, "rev-list", "--count", "origin/render-queue"), "2")

    def test_existing_or_historical_job_refused(self):
        queue.submit_dirs([self.package], push=True, quiet=True)
        with self.assertRaisesRegex(ValueError, "历史"):
            self.submit()
        with self.assertRaisesRegex(ValueError, "existing"):
            queue.submit_dirs([self.package], new_only=True)
        git(self.wt, "rm", "-r", f"jobs/{SHOT}")
        git(self.wt, "commit", "-m", "fixture removed")
        git(self.wt, "push", "origin", "render-queue")
        with self.assertRaisesRegex(ValueError, "已移除"):
            self.submit()

    def test_unrelated_unpushed_job_stays_local(self):
        other = self.make_package(SHOT + "-other")
        queue.submit_dirs([other], quiet=True)
        with self.assertRaisesRegex(ValueError, "以外"):
            self.submit()
        self.assertFalse(self.job.exists())
        self.assertEqual(git(self.wt, "rev-list", "--count", "origin/render-queue"), "1")

    def test_bad_frame_receipt_and_failures_cannot_promote(self):
        packets = self.submit()
        self.deliver(state="failed")
        with self.assertRaisesRegex(ValueError, "制作失败"):
            production.collect_packages(self.ep, packets)
        self.assertEqual(read(self.job / "status.json")["state"], "failed")
        self.deliver(bad_frame=True)
        with self.assertRaisesRegex(ValueError, "receipt"):
            production.collect_packages(self.ep, packets)
        self.assertFalse((self.package / "video").exists())

    def test_preflight_checks_every_package_before_writing(self):
        other = self.make_package(SHOT + "-extra")
        path = other / "episode_script.json"
        report = read(path)
        for fields in (dict(review_only=False), dict(lane="production"), dict(niche_id="old"),
                       dict(bgm="warm"), dict(episode="EP06"), dict(publish_targets=["bilibili"]),
                       dict(shots=[dict(report["shots"][0], subtitle="Oops")]),
                       dict(shots=[dict(report["shots"][0], sfx="bell")]),
                       dict(shots=[dict(video_prompt="x", image_prompt="y")])):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                write(path, dict(report, **fields))
                production.submit_packages(self.ep, [SHOT, other.name])
        for names in ([], [SHOT, SHOT], ["xm-ep05-1234567890cc-01"], ["../other"]):
            with self.subTest(names=names), self.assertRaises(ValueError):
                production.submit_packages(self.ep, names)
        self.assertFalse(self.job.exists())


class FinishTests(Project):
    def setUp(self):
        super().setUp()
        self.desktop = self.root / "Desktop"
        self.rev = self.ep / "video/review/cut-01"
        self.stage = self.rev / "deliverables-staging"
        names = ["README.md", "发布文案-分块复制.md", "covers/3x4.jpg", "covers/4x3.jpg", "covers/16x9.jpg",
                 "copy/抖音.txt", "copy/快手.txt", "copy/视频号.txt", "copy/B站.txt"]
        for label, suffix in (("EP05-41.5s", ""), ("EP05-73s", "-B站")):
            names.extend((f"videos/{label}.mp4", f"videos/mobile-feishu/{label}{suffix}.mp4", f"subtitles/{label}.srt"))
        for name in names:
            path = self.stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("1\n00:00:00,100 --> 00:00:01,200\nHello!\n你好！\n" if name.endswith("srt") else name,
                            encoding="utf-8")

        def probe(path):
            return dict(width=1080, height=1920, fps=30, duration=41.5 if "41.5" in path.name else 73.0)

        self.use(patch.object(story_review, "inspect_media", side_effect=probe))
        self.probe = self.use(patch.object(story_media, "inspect_media", side_effect=probe))
        self.image = self.use(patch.object(production, "_image", side_effect=lambda p: {
            "3x4": (1080, 1440), "4x3": (2048, 1536), "16x9": (1920, 1080),
        }[p.stem]))
        self.record = story_review.prepare(self.rev)
        self.card = read(self.record)
        self.card["checks"] = dict.fromkeys(story_review.CHECKS, "已对照导出文件")
        for cut in self.card["cuts"].values():
            cut.update(risk="有一个停顿", change="前移了提示")
            cut["scores"] = {k: [9.2, 1, "孩子能看清手势"] for k in story_review.DIMENSIONS}
        write(self.record, self.card)

    def finish(self, revision="cut-01"):
        return production.finish(self.ep, revision, desktop=self.desktop)

    def test_ep11_only_needs_short_two_covers_and_three_platforms(self):
        ep = self.ep.rename(self.ep.with_name(self.ep.name.replace("ep05", "ep11")))
        write(ep / "episode_script.json", dict(self.report, slug=ep.name, episode="EP11"))
        rev = ep / "video/review/cut-02"
        stage = rev / "deliverables-staging"
        original = ep / "video/review/cut-01/deliverables-staging"
        for path in original.rglob("*"):
            if not path.is_file() or any(x in path.name for x in ("73s", "16x9", "B站")):
                continue
            dest = stage / str(path.relative_to(original)).replace("EP05", "EP11")
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        record = story_review.prepare(rev)
        card = read(record)
        self.assertEqual(len(card["cuts"]), 1)
        self.assertNotIn("长短版开场对照及手机回看", card["checks"])
        card["checks"] = dict.fromkeys(card["checks"], "已对照高清与手机")
        for cut in card["cuts"].values():
            cut.update(risk="有一个停顿", change="前移提示",
                       scores={k: [9.2, 1, "手势清楚"] for k in story_review.DIMENSIONS})
        write(record, card)
        result = production.finish(ep, rev.name, desktop=self.desktop)
        self.assertEqual(len(result["videos"]), 1)
        self.assertNotIn("长版", result["detail"])
        for extra in ("covers/16x9-B站.jpg", "copy/B站.txt"):
            (stage / extra).write_text("unused")
            with self.subTest(extra=extra), self.assertRaisesRegex(ValueError, "精华版"):
                production.finish(ep, rev.name, desktop=self.desktop)
            (stage / extra).unlink()
        (stage / "covers/4x3.jpg").unlink()
        with self.assertRaisesRegex(ValueError, "4x3"):
            production.finish(ep, rev.name, desktop=self.desktop)

    def test_only_review_even_with_matching_receipt(self):
        receipt = self.ep / "video/release.json"
        write(receipt, dict(slug=self.ep.name, approved=True, files=self.card["media"]))
        original = receipt.read_bytes()
        result = self.finish()
        self.assertFalse(result["limited"])
        self.assertIn("41.5 秒", result["detail"])
        self.assertIn("9.2", result["detail"])
        paths = list(map(Path, result["videos"]))
        self.assertEqual([p.name for p in paths], ["EP05-41.5s.mp4", "EP05-73s-B站.mp4"])
        self.assertEqual(result["hashes"], [handoff.checksum(p) for p in paths])
        self.assertTrue(all(p.is_absolute() and p.parent.name == "mobile-feishu" for p in paths))
        self.assertEqual(self.probe.call_count, 4)
        self.assertEqual(self.image.call_count, 3)
        self.assertFalse((self.ep / "deliverables").exists())
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual([p.name for p in self.desktop.iterdir()], ["小满和蓝豆-视频审看"])

    def test_wrong_mobile_type_or_cover_selector_rejected_even_with_current_card(self):
        phone = self.stage / "videos/mobile-feishu"
        for good, bad in (("EP05-73s-B站.mp4", "EP05-73s-B站.mov"), ("EP05-73s-B站.mp4", "EP05-73s.mp4"),
                          ("EP05-41.5s.mp4", "EP05-41.5s-B站.mp4")):
            with self.subTest(bad=bad):
                (phone / good).rename(phone / bad)
                write(self.record, dict(self.card, media=story_review.inventory(self.stage)))
                with self.assertRaisesRegex(ValueError, "手机审看视频"):
                    self.finish()
                (phone / bad).rename(phone / good)
        self.assertFalse(self.desktop.exists())

    def test_wrong_cover_type_duplicates_or_misleading_ratio_never_create_link(self):
        covers = self.stage / "covers"
        (covers / "16x9.jpg").rename(covers / "16x9.webp")
        with self.assertRaisesRegex(ValueError, "16x9"):
            self.finish()
        (covers / "16x9.webp").rename(covers / "16x9.jpg")
        (covers / "old-16x9.png").write_bytes(PNG)
        with self.assertRaisesRegex(ValueError, "16x9"):
            self.finish()
        (covers / "old-16x9.png").unlink()
        self.image.side_effect = [(1080, 1440), (2048, 1536), (1080, 1440)]
        with self.assertRaisesRegex(ValueError, "16x9"):
            self.finish()
        self.assertFalse(self.desktop.exists())

    def test_desktop_permissions_only_affect_shortcut(self):
        for exc in (PermissionError(), OSError(errno.EPERM, "denied"), OSError(errno.EACCES, "denied")):
            with self.subTest(exc=exc), patch.object(production.deliverables, "_desktop_link", side_effect=exc):
                result = self.finish()
                self.assertEqual(len(result["videos"]), 2)
                self.assertIn("未建立审看入口", result["detail"])
                self.assertIn(str(self.stage.relative_to(self.root)), result["detail"])
                self.assertNotIn(str(self.root), result["detail"])
                self.assertFalse(self.desktop.exists())
        with patch.object(production.deliverables, "_desktop_link", side_effect=OSError(errno.EIO, "disk error")):
            with self.assertRaises(OSError):
                self.finish()
        self.probe.side_effect = PermissionError("unreadable video")
        with self.assertRaises(PermissionError):
            self.finish()

    def test_low_scores_need_reason_and_blockers_always_block(self):
        next(iter(self.card["cuts"].values()))["scores"]["故事节奏"][0] = 6
        write(self.record, self.card)
        with self.assertRaisesRegex(ValueError, "弱项"):
            self.finish()
        self.card["stop_reason"] = "设备资源受限"
        write(self.record, self.card)
        result = self.finish()
        self.assertTrue(result["limited"])
        self.assertIn("设备资源受限", result["detail"])
        self.assertIn("故事节奏", result["detail"])
        self.card["blockers"] = ["角色穿帮"]
        write(self.record, self.card)
        with self.assertRaisesRegex(ValueError, "硬伤"):
            self.finish()

    def test_review_chain_and_replacing_media(self):
        old = self.rev.parent / "old"
        shutil.copytree(self.rev, old)
        self.card["against"] = "old"
        write(self.record, self.card)
        with self.assertRaisesRegex(ValueError, "改分"):
            self.finish()
        mobile = "videos/mobile-feishu/EP05-41.5s.mp4"
        (self.stage / mobile).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "成片或字幕"):
            self.finish()
        self.card["media"][mobile] = handoff.checksum(self.stage / mobile)
        write(self.record, self.card)
        self.assertFalse(self.finish()["limited"])
        write(old / story_review.CARD, dict(read(old / story_review.CARD), against=self.rev.name))
        with self.assertRaisesRegex(ValueError, "循环"):
            self.finish()

    def test_invalid_project_and_revisions_never_create_links(self):
        for name in ("../other", str(self.rev), "unknown"):
            with self.assertRaises(ValueError):
                self.finish(name)
        for fields in ({"episode": "EP01"}, {"story_review": ""}, {"common_opening": {}},
                       {"publish_targets": ["douyin"]}, {"language": "zh"}, {"column_id": "other"}):
            write(self.ep / "episode_script.json", dict(self.report, **fields))
            with self.assertRaises(ValueError):
                self.finish()
        self.assertFalse(self.desktop.exists())

    def test_mismatched_opening_subtitle_never_creates_link(self):
        name = "subtitles/EP05-73s.srt"
        path = self.stage / name
        path.write_text(path.read_text(encoding="utf-8").replace("你好", "再见"), encoding="utf-8")
        self.card["media"][name] = handoff.checksum(path)
        write(self.record, self.card)
        with self.assertRaisesRegex(ValueError, "共用开场"):
            self.finish()
        self.assertFalse(self.desktop.exists())


if __name__ == "__main__":
    unittest.main()
