"""Isolated studio projection tests. No service, queue process or real media required."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import studio
import studio_topics


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False)
    path.write_text(data, encoding="utf-8")
    return path


class StudioTests(unittest.TestCase):
    day = "2026-12-23"
    slug = "xiaoman-blue-ep02-0123456789ab"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.content = self.root/"content"
        self.db = self.root/"state/story-service/jobs.sqlite"
        self.ep = self.content/self.day/self.slug
        self.report = dict(slug=self.slug, episode="EP02", niche_id="kids_sci", column_id="kids_story",
                           lane="production", review_only=False, title="狐狸和雪")
        write(self.ep/"episode_script.json", self.report)
        self.stage, self.card, files = self.make_cut("cut-02")
        av = self.card["media"]
        mobile = {k: v for k, v in av.items() if k.startswith("videos/mobile-feishu/")}
        hd = {k: {"sha256": v} for k, v in av.items() if Path(k).parent == Path("videos")}
        self.job = dict(
            id="0123456789ab", day=self.day, slug=self.slug, title="狐狸和雪", episode="EP02",
            state="review", confirmed=123, revision="cut-02", updated=456, packages=[],
            package=dict(hashes=list(mobile.values()), videos=[str(self.stage/k) for k in mobile],
                         files=files, limited=False),
            audit=dict(action="pass", full_playback=True, full_listen=True, short="短版", long="长版",
                       interaction="互动", opening="开场",
                       detail="建议交付。当前环境未提供 set_thread_title。"),
            playback=dict(revision="cut-02", ok=True, cuts=hd), audited=av,
            receipts={sha: "om_private"+str(i) for i, sha in enumerate(mobile.values())},
            detail="仅供审看。ou_private /Users/owner/private/file token=abc123",
            nonce="secret-value", mid="om_private", session="session_private",
        )

    def make_cut(self, name, score=9.1):
        stage = self.ep/"video/review"/name/"deliverables-staging"
        files, cuts = {}, {}
        paths = ["covers/01-竖封面3x4.jpg", "covers/03-横封面16x9-B站.jpg", "copy/01-抖音.txt",
                 "README.md", "发布文案-分块复制.md"]
        for sec in (48, 72):
            hd = f"videos/EP02-{sec}s-高清.mp4"
            paths += [hd, f"videos/mobile-feishu/EP02-{sec}s-手机.mp4", f"subtitles/EP02-{sec}s.srt"]
            cuts[hd] = dict(duration=sec, risk="留意结尾", change="补了互动",
                            scores={k: [score, 1.5, "镜头"] for k in studio.review.DIMENSIONS})
        for path in paths:
            file = write(stage/path, name+path)
            files[path] = hashlib.sha256(file.read_bytes()).hexdigest()
        card = dict(version=1, cuts=cuts, checks={k: "已核对" for k in studio.review.CHECKS},
                    blockers=[], media={k: v for k, v in files.items() if k.endswith((".mp4", ".srt"))})
        write(stage.parent/studio.review.CARD, card)
        return stage, card, files

    def save(self, *extras, health=None):
        self.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript("CREATE TABLE IF NOT EXISTS jobs (body TEXT); DELETE FROM jobs;"
                             "CREATE TABLE IF NOT EXISTS meta (k TEXT,v TEXT); DELETE FROM meta;")
            db.executemany("INSERT INTO jobs VALUES (?)",
                           [(json.dumps(j),) for j in (self.job, *extras)])
            db.executemany("INSERT INTO meta VALUES (?,?)", [
                ("health", json.dumps(health or dict(time=studio.jobs.now(), cards=True, messages=True))),
                ("intake_closed", "true"), ("pause", "false"), ("owner", '"ou_private"')])
            db.commit()

    def test_ep11_one_verified_receipt_and_only_short_materials(self):
        slug = self.slug.replace("ep02", "ep11")
        ep = self.ep.rename(self.ep.with_name(slug))
        write(ep/"episode_script.json", dict(self.report, slug=slug, episode="EP11", story_review="v1"))
        stage = ep/"video/review/cut-02/deliverables-staging"
        for path in list(stage.rglob("EP02-*")):
            if "72s" in path.name:
                path.unlink()
            else:
                path.rename(path.with_name(path.name.replace("EP02", "EP11")))
        (stage/"covers/03-横封面16x9-B站.jpg").unlink()
        for name in ("covers/4x3.jpg", "copy/快手.txt", "copy/视频号.txt"):
            write(stage/name, name)
        files = studio.delivery._package_files(stage, "EP11")
        av = studio.review.inventory(stage)
        hd, = studio.review.masters(av)
        mobile, = [f for f in av if f.startswith("videos/mobile-feishu/")]
        self.card.update(cuts={hd: next(iter(self.card["cuts"].values()))}, media=av,
                         checks=dict.fromkeys(studio.review.review_checks(1), "已核对"))
        write(stage.parent/studio.review.CARD, self.card)
        self.job.update(episode="EP11", slug=slug, audited=av, receipts={av[mobile]: "om_short"})
        self.job["playback"]["cuts"] = {hd: {"sha256": av[hd]}}
        self.job["audit"]["long"] = ""
        self.job["package"].update(files=files, videos=[str(stage/mobile)], hashes=[av[mobile]])
        self.save()
        data = studio.snapshot(self.root)
        self.assertEqual(data["summary"]["review"], 1)
        selected = data["library"][0]["versions"][0]
        self.assertTrue(selected["can_approve"])
        self.assertTrue(selected["delivered"])
        self.assertEqual(selected["cuts"][0]["label"], "精华版")
        self.assertFalse((ep/"video/release.json").exists())
        self.job["receipts"] = {}
        self.save()
        missing = studio.snapshot(self.root)
        self.assertEqual(missing["summary"]["review"], 0)
        self.assertFalse(missing["library"][0]["versions"][0]["delivered"])
        # A manual production has no Feishu job and no legacy final-check.json.
        self.assertEqual(list(studio_topics._episodes(self.root, []))[0][-1], "done")
        write(stage / mobile, "changed")
        self.assertEqual(list(studio_topics._episodes(self.root, []))[0][-1], "active")

    def test_legacy_long_alone_is_not_short_or_fully_delivered(self):
        for path in self.stage.rglob("EP02-48s*"):
            path.unlink()
        self.job["receipts"].pop(self.card["media"]["videos/mobile-feishu/EP02-48s-手机.mp4"])
        self.save()
        data = studio.snapshot(self.root)
        project, = data["library"]
        self.assertEqual(project["sent"], 1)
        self.assertEqual(project["state"], "unverified")
        version, = project["versions"]
        self.assertFalse(version["delivered"])
        self.assertFalse(version["can_approve"])
        self.assertNotEqual(version["cuts"][0]["label"], "精华版")

    def test_read_only_privacy_and_service(self):
        self.assertEqual(studio.read_jobs(self.root), [])
        self.assertFalse(studio.snapshot(self.root)["service"]["online"])
        self.assertFalse(self.db.parent.exists())
        self.save(health=dict(time=studio.jobs.now(), cards=True, messages=True,
                              warnings={"card:ou_private": "secret-value"}))
        before = self.db.stat().st_mtime_ns
        with patch("studio.sqlite3.connect", wraps=sqlite3.connect) as connect:
            data = studio.snapshot(self.root)
            self.assertIn("?mode=ro", connect.call_args.args[0])
            self.assertTrue(connect.call_args.kwargs["uri"])
        self.assertEqual(self.db.stat().st_mtime_ns, before)
        self.assertEqual(studio.read_jobs(self.root), [self.job])
        self.assertTrue(data["service"]["online"])
        self.assertTrue(data["service"]["intake_closed"])
        self.assertEqual(data["service"]["warnings"], ["卡片同步异常。"])
        body = json.dumps(data)
        for value in ("om_private", "ou_private", "secret-value", "session_private", "abc123",
                      "/Users/", "set_thread_title", str(self.root)):
            self.assertNotIn(value, body)
        self.save(health=dict(time=studio.jobs.now()-60000, cards=True, messages=True))
        self.assertFalse(studio.snapshot(self.root)["service"]["online"])

    def test_two_episodes_share_number_not_path_and_human_approval(self):
        self.save()
        other = self.ep.with_name("xiaoman-blue-dongzhi-astra-v2")
        write(other/"episode_script.json", dict(self.report, slug=other.name))
        files = {k: v for k, v in self.job["audited"].items() if k.endswith(".mp4")}
        for k in files:
            write(other/"deliverables"/k, (self.stage/k).read_text())
        release = dict(approved=True, slug=other.name, files=files, approved_by="owner-private")
        write(other/"video/release.json", release)
        data = studio.snapshot(self.root)
        self.assertEqual(data["summary"]["projects"], 2)
        self.assertEqual(data["summary"]["approved"], 1)
        self.assertEqual(data["summary"]["review"], 1)
        self.assertEqual(data["today"]["review"][0]["project"], f"{self.day}/{self.slug}")
        self.assertNotIn("owner-private", json.dumps(data))
        write(self.ep/"video/release.json", dict(release, slug=self.slug))
        data = studio.snapshot(self.root)
        self.assertEqual(data["summary"]["approved"], 2)
        self.assertFalse(data["today"]["review"])
        write(self.ep/"video/release.json", dict(release, slug=self.slug, files={"other": "a"*64}))
        self.assertEqual(studio.snapshot(self.root)["summary"]["review"], 1)

    def test_desktop_access_is_optional_and_database_damage_preserves_library(self):
        self.save()
        is_symlink = Path.is_symlink

        def limited(path):
            if "Desktop" in path.parts:
                raise PermissionError()
            return is_symlink(path)

        with patch.object(Path, "is_symlink", limited):
            data = studio.snapshot(self.root)
        self.assertIsNone(data["library"][0]["desktop"])
        self.assertEqual(data["summary"]["review"], 1)
        self.db.write_bytes(b"not a database")
        data = studio.snapshot(self.root)
        self.assertEqual(data["summary"]["projects"], 1)
        self.assertEqual(data["summary"]["review"], 0)
        self.assertTrue(data["service"]["warnings"])

    def test_evidence_must_match_current_revision(self):
        stage, _, _ = self.make_cut("cut-01", 8.9)
        self.card["against"] = "cut-01"
        write(self.stage.parent/studio.review.CARD, self.card)
        self.save()
        data = studio.snapshot(self.root)
        p = data["library"][0]
        self.assertEqual((p["selected"], p["sent"]), ("cut-02", 2))
        self.assertEqual(p["audit"]["detail"], "建议交付。")
        v = p["versions"][0]
        self.assertTrue(v["delivered"])
        self.assertEqual([c["label"] for c in v["cuts"]], ["精华版", "长版"])
        self.assertIn("16x9", v["covers"][0]["name"])
        self.assertEqual(v["cuts"][0]["delta"], .2)
        self.assertEqual(len(v["cuts"][1]["scores"]), 10)
        self.assertEqual(v["cuts"][0]["scores"][0]["time"], 1.5)
        original = self.job
        for override in (
            dict(revision=stage.parent.name), dict(revision="missing"),
            dict(receipts={k: "same" for k in original["receipts"]}),
            dict(receipts={}), dict(confirmed=False), dict(audited={}),
            dict(playback=dict(original["playback"], revision="cut-01")),
            dict(audit=dict(original["audit"], full_listen=False)),
            dict(package=dict(original["package"], videos=["one", "two"])),
            dict(package=dict(original["package"], files={})),
            dict(state="limited"),
        ):
            with self.subTest(invalid=list(override)):
                self.job = dict(original, **override)
                self.save()
                result = studio.snapshot(self.root)
                self.assertFalse(result["today"]["review"])
                self.assertEqual(result["today"]["attention"][0]["state"], "unverified")
        self.job = dict(original, state="limited", package=dict(original["package"], limited=True))
        self.card["stop_reason"] = "已达本轮返修上限"
        write(self.stage.parent/studio.review.CARD, self.card)
        self.save()
        self.assertEqual(studio.snapshot(self.root)["today"]["review"][0]["state"], "limited")

    def test_sha_cache_invalidates_even_for_same_size_and_mtime(self):
        self.save()
        studio.snapshot(self.root)
        with patch("studio.delivery.sha256_file", wraps=studio.delivery.sha256_file) as sha:
            self.assertEqual(studio.snapshot(self.root)["summary"]["review"], 1)
            sha.assert_not_called()
            for path in ("covers/01-竖封面3x4.jpg", "subtitles/EP02-48s.srt"):
                file = self.stage/path
                old, st = file.read_bytes(), file.stat()
                file.write_bytes(old[::-1])
                os.utime(file, ns=(st.st_atime_ns, st.st_mtime_ns))
                self.assertEqual(studio.snapshot(self.root)["summary"]["review"], 0)
                file.write_bytes(old)
                self.assertEqual(studio.snapshot(self.root)["summary"]["review"], 1)

    def test_real_episode_assets_only(self):
        self.save()
        v = studio.snapshot(self.root)["library"][0]["versions"][0]
        for a in v["covers"]+v["docs"]+[v["cuts"][0][key] for key in ("hd","mobile","subtitle")]:
            rel = unquote(a["url"].removeprefix("/api/studio/asset/"))
            self.assertEqual(studio.resolve_asset(rel, self.root), self.content/a["path"])
        root = self.stage.relative_to(self.content).as_posix()
        write(self.stage/"copy/key.json", "private")
        write(self.stage/"videos/EP03-60s.mp4", "other")
        (self.stage/"copy/link.txt").symlink_to(self.stage/"copy/key.json")
        (self.stage.parent.parent/"copy").symlink_to(self.stage.parent)
        for path in (root+"/copy/key.json", root+"/../episode_script.json", root+"/copy/link.txt",
                     root+"/videos/EP03-60s.mp4", root+"/copy/%2e%2e/README.md",
                     root.replace("cut-02", "copy")+"/README.md", "/"+root+"/README.md",
                     root+"/copy//01-抖音.txt", root+"/copy/\x00.txt", None):
            self.assertIsNone(studio.resolve_asset(path, self.root))
        self.assertEqual(studio.snapshot(self.root)["summary"]["review"], 0)

    def test_formal_requires_current_approved_pair_on_every_request(self):
        self.save()
        formal = self.ep/"deliverables"
        videos = {k: v for k, v in self.job["audited"].items() if k.endswith(".mp4")}
        paths = [*videos, "covers/01-竖封面3x4.jpg", "copy/01-抖音.txt", "README.md"]
        for path in paths:
            write(formal/path, (self.stage/path).read_text())

        def verify(allowed):
            self.assertEqual(studio.formal_ready(self.ep), allowed)
            data = studio.snapshot(self.root)
            versions = [v["id"] for v in data["library"][0]["versions"]]
            self.assertEqual("formal" in versions, allowed)
            self.assertIn("cut-02", versions)
            for path in paths:
                relative = (formal/path).relative_to(self.content).as_posix()
                self.assertEqual(studio.resolve_asset(relative, self.root), formal/path if allowed else None)
                preview = (self.stage/path).relative_to(self.content).as_posix()
                self.assertEqual(studio.resolve_asset(preview, self.root), self.stage/path)

        verify(False)
        release = self.ep/"video/release.json"
        write(release, dict(slug=self.slug, approved=True, files=videos))
        verify(True)
        mobile = next(k for k in videos if "mobile-feishu" in k)
        write(formal/mobile, "different")
        verify(False)
        (formal/mobile).unlink()
        verify(False)
        write(formal/mobile, (self.stage/mobile).read_text())
        verify(True)
        release.unlink()
        verify(False)

    def test_packets_trials_and_probes_do_not_create_review_tasks(self):
        slug, rev = "xm-ep02-0123456789ab-01-door", "ab1234"
        queue = self.root/".render-queue-wt/jobs"/slug
        packet = dict(self.report, slug=slug, lane="trial", review_only=True)
        write(queue/"episode_script.json", packet)
        write(queue/"manifest.json", dict(slug=slug, revision=rev, episode_dir=f"content/{self.day}/{slug}"))
        stage = self.ep.parent/slug/"video/review"/rev
        write(self.ep.parent/slug/"episode_script.json", packet)
        video = write(stage/"vertical.mp4", "shot")
        status = dict(state="done", slug=slug, revision=rev, completed_shots=4, total_shots=4,
                      files={"vertical.mp4": hashlib.sha256(video.read_bytes()).hexdigest()})
        write(queue/"status.json", status)
        write(stage/"delivery.json", status)
        trial = self.ep.with_name("xiaoman-blue-test")
        write(trial/"episode_script.json", dict(packet, slug=trial.name))
        self.job["packages"] = [dict(slug=slug, revision=rev)]
        self.save(dict(self.job, slug=slug, id="eeeeeeeeeeee"),
                  dict(self.job, slug=trial.name, id="bbbbbbbbbbbb"),
                  dict(state="probed", id="aaaaaaaaaaaa"),
                  dict(state="parked", id="cccccccccccc"),
                  dict(state="draft", id="dddddddddddd"),
                  dict(state="offer", id="ffffffffffff"))
        data = studio.snapshot(self.root)
        self.assertEqual(data["summary"], dict(review=1, approved=0, projects=1, trials=1, packages=1,
                                                attention=1, running=1))
        self.assertEqual(data["today"]["review"][0]["received"], 1)
        write(video, "changed")
        self.assertEqual(studio.snapshot(self.root)["today"]["review"][0]["received"], 0)

    def test_approve_release_validates_organizes_and_prevents_overwrite(self):
        # Complete all required covers/copy files for EP02 cut-02
        for extra in ("covers/02-横封面4x3.jpg", "copy/02-快手.txt", "copy/03-视频号.txt", "copy/04-B站.txt"):
            write(self.stage / extra, "extra-" + extra)
        # Re-save job without altering media hashes
        self.save()
        before = studio.snapshot(self.root)
        proj = before["library"][0]
        v_cut = next(v for v in proj["versions"] if v["id"] == "cut-02")
        self.assertTrue(v_cut["can_approve"])

        fake_desktop = self.root / "Desktop"
        res = studio.approve_release(self.root, proj["id"], "cut-02", desktop=fake_desktop)
        self.assertTrue(res["ok"])
        self.assertTrue(res["release_ready"])
        self.assertTrue(res["desktop_synced"])
        self.assertNotIn(str(self.root), json.dumps(res))
        self.assertTrue((self.ep / "video/release.json").is_file())
        self.assertTrue((self.ep / "deliverables/README.md").is_file())
        self.assertTrue((self.root / "deliverables" / res["shortcut"]).is_symlink())

        after = studio.snapshot(self.root)
        self.assertEqual(after["summary"]["approved"], 1)
        self.assertFalse(after["today"]["review"])
        approved_proj = after["library"][0]
        self.assertTrue(approved_proj["release_ready"])
        self.assertEqual(approved_proj["selected"], "formal")
        self.assertTrue(all(not v["can_approve"] for v in approved_proj["versions"]))

        with self.assertRaisesRegex(ValueError, "不可覆盖"):
            studio.approve_release(self.root, proj["id"], "cut-02", desktop=fake_desktop)

        # Trial episode cannot be approved even with complete files
        trial_ep = self.ep.with_name("xiaoman-blue-ep09-trial")
        write(trial_ep / "episode_script.json", dict(self.report, slug=trial_ep.name, episode="EP09", review_only=True))
        with self.assertRaisesRegex(ValueError, "试片"):
            studio.approve_release(self.root, f"{self.day}/{trial_ep.name}", "cut-01", desktop=fake_desktop)

    def test_approve_release_tolerates_desktop_permission_error(self):
        for extra in ("covers/02-横封面4x3.jpg", "copy/02-快手.txt", "copy/03-视频号.txt", "copy/04-B站.txt"):
            write(self.stage / extra, "extra-" + extra)
        self.save()
        with patch.object(studio.delivery, "_desktop_link", side_effect=PermissionError("denied")):
            res = studio.approve_release(self.root, f"{self.day}/{self.slug}", "cut-02", desktop=self.root / "Desktop")
        self.assertTrue(res["ok"])
        self.assertFalse(res["desktop_synced"])
        self.assertTrue((self.ep / "deliverables/README.md").is_file())


if __name__ == "__main__":
    unittest.main()
