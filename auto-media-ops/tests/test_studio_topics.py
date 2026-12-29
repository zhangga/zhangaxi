"""Offline dashboard tests with isolated source files and the real SQLite draft store."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "dashboard"))
sys.path.insert(0, str(OPS / "scripts"))
from story_jobs import Store
from studio_topics import manage_idea, request_card, topic_payload


STORY = dict(niche_id="kids_sci", column_id="kids_story")
SHELF = """| 故事 | 开场线索 | 如何进入故事 |
| --- | --- | --- |
| 小精灵和鞋匠 · 首集 | 下雪 | 靴子 |
| 乌鸦喝水 · 备选 | 小石子咚地落进细口瓶 | 从瓶底仰望乌鸦 |
"""


class StudioTopicsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.pool = self.root / "state/topic_pool.jsonl"
        self.sparks = self.root / "inbox/my_sparks.md"
        self.shelf = self.root / "inbox/xiaoman-blue-storybook-v4/series.md"
        self.shelf.parent.mkdir(parents=True)
        self.store = self.reopen()

    def reopen(self):
        return Store(self.root / "state/service", self.root / "content")

    def rows(self, *rows):
        defaults = dict(STORY, source="story_request", status="open")
        self.pool.write_text("{broken\nnull\n" + "".join(
            json.dumps({**defaults, **row}, ensure_ascii=False) + "\n" for row in rows))

    def read(self):
        return topic_payload(self.root, self.store.all())

    def request(self, **payload):
        return request_card(self.root, self.store, payload)

    def episode(self, **fields):
        slug = "xiaoman-blue-ep05-story"
        project = self.root / "content/2026-12-23" / slug
        project.mkdir(parents=True, exist_ok=True)
        data = dict(STORY, slug=slug, episode="EP05", title="乌鸦喝水·石子往下，水往上！", lane="production")
        (project / "episode_script.json").write_text(json.dumps({**data, **fields}))
        return project

    def test_only_personal_sparks_shelf_candidates_and_current_requests(self):
        self.sparks.write_text("""# 测试
- 说明
## 待写灵感池（随时追加）
- [2026-12-21 · 本人] 想读[《小红帽》](../private/file.md)
- [2026-12-21 · 来自后台] 风从哪里来
- [示例] 忽略
- [2026-12-21 · 旧频道] 忽略
## 已消耗归档
- [2026-12-20 · 本人] 旧题忽略
""")
        self.shelf.write_text(SHELF)
        good = dict(id="ou_hidden", title="三只小猪", angle="狼一口气吹倒房子",
                    added_at="2026-12-21T11:22:33+08:00", heat_evidence="hidden")
        self.rows(good, good, dict(title="旧频道", niche_id="old"), dict(title="旧栏目", column_id="old"),
                  dict(title="试片", lane="trial"), dict(title="未成片", status="consumed"),
                  dict(title="过期", expires_at="2001-09-09T03:00:00+08:00"),
                  dict(title="过期格式不明", expires_at="??"), dict(title="不用", status="dismissed"),
                  dict(title="热榜", source="trend"), dict(title="无需点播", source="manual_dashboard"),
                  dict(title="归档", status="archived"), dict(title="试片", review_only=True))
        data = self.read()
        self.assertEqual(data["counts"], dict(all=5, own=4, request=1, available=5, pending=0, active=0, done=0))
        self.assertEqual({x["title"] for x in data["items"]},
                         {"想读《小红帽》", "风从哪里来", "三只小猪", "乌鸦喝水", "无需点播"})
        self.assertNotIn("hidden", str(data))
        self.assertNotIn("private", str(data))
        self.assertEqual(self.store.all(), [])

    def test_promoted_request_keeps_its_origin_and_consumed_is_not_a_movie(self):
        self.rows(dict(title="狐狸和葡萄", status="consumed", consumed_slug="promoted_to_my_sparks",
                       angle="狐狸跳三次", source="story_requests"),
                  dict(title="消耗掉的题", status="consumed", consumed_slug="xiaoman-blue-ep01"))
        self.assertEqual(self.read()["items"], [])
        self.sparks.write_text("## 待写灵感池\n- [2026-12-23 · 来自后台提拔] 【候选池提拔】狐狸和葡萄（角度：狐狸跳三次）\n")
        item, = self.read()["items"]
        self.assertEqual((item["kind"], item["status"], item["can_request"]), ("request", "available", True))
        self.assertEqual(self.request(id=item["id"])["state"], "draft")
        self.assertIn("评论区点播｜狐狸和葡萄", self.store.all()[0]["idea"])

    def test_old_explicit_episode_planning_note_does_not_become_a_new_topic(self):
        note = "开始第二期的选题，继续抓住圣诞的热点"
        original = f"## 待写灵感池\n- [2026-12-21 · 本人] {note}\n- 第二只小猪的故事\n"
        self.sparks.write_text(original)
        job = self.store.new("蓝豆的饺子耳罩", "legacy")
        self.store.change(job, episode="EP02", state="review")
        items = {item["title"]: item for item in self.read()["items"]}
        self.assertEqual((items[note]["status"], items[note]["episode"]), ("done", "EP02"))
        self.assertTrue(items["第二只小猪的故事"]["can_request"])
        with self.assertRaisesRegex(ValueError, "EP02"):
            self.request(id=items[note]["id"])
        with self.assertRaisesRegex(ValueError, "EP02"):
            self.request(idea="第2集策划")
        self.assertEqual(self.sparks.read_text(), original)

    def test_contacts_in_comments_and_notes_stay_private(self):
        self.rows(dict(title="《会飞的鱼》", angle="河流上方。联系方式 13912345678 或 ou_ownerid"))
        data = self.read()
        item, = data["items"]
        self.request(id=item["id"], requirements="增加一场雨。联系 family@example.com")
        job, = self.store.all()
        for private in ("13912345678", "ou_ownerid", "family@example.com"):
            self.assertNotIn(private, str(data) + job["idea"])
        self.assertIn("河流上方", job["idea"])
        self.assertIn("增加一场雨", job["idea"])

    def test_only_current_series_and_complete_cut_pair_count_as_made(self):
        self.shelf.write_text(SHELF)
        for wrong in (dict(lane="trial"), dict(review_only=True), dict(niche_id="old"), dict(slug="other")):
            self.episode(**wrong)
            self.assertEqual(self.read()["items"][0]["status"], "available")
        cut = self.episode() / "video/review/cut-03"
        videos = cut / "deliverables-staging/videos"
        videos.mkdir(parents=True)
        (videos / "EP05-48s-抖音快手视频号-高清.mp4").write_bytes(b"short")
        self.assertEqual(self.read()["items"][0]["status"], "active")
        (videos / "EP05-73s-B站-高清.mp4").write_bytes(b"long")
        self.assertEqual(self.read()["items"][0]["status"], "active")
        (cut / "checks").mkdir()
        checks = cut / "checks/final-check.json"
        checks.write_text('[{"name":"other.mp4"}]')
        self.assertEqual(self.read()["items"][0]["status"], "active")
        checks.write_text(json.dumps([{"name": "videos/" + v.name} for v in videos.glob("*.mp4")]))
        item, = self.read()["items"]
        self.assertEqual((item["episode"], item["status"], item["can_request"]), ("EP05", "done", False))
        with self.assertRaisesRegex(ValueError, "EP05"):
            self.request(id=item["id"])
        with self.assertRaisesRegex(ValueError, "EP05"):
            self.request(idea="下一期做《乌鸦喝水》")
        self.assertEqual(self.store.all(), [])
        renamed = self.store.new("小石头的用处", "re-edit")
        self.store.change(renamed, episode="EP05", state="edit")
        self.assertEqual(self.read()["items"][0]["status"], "active")

    def test_ep11_hook_alone_does_not_finish_a_story(self):
        self.shelf.write_text(SHELF)
        slug = "xiaoman-blue-ep11-story"
        project = self.episode(episode="EP11", slug=slug)
        videos = project.rename(project.with_name(slug)) / "deliverables/videos"
        videos.mkdir(parents=True)
        hook = videos / "EP11-24s-抖音钩子版-高清.mp4"
        hook.write_bytes(b"test")
        self.assertEqual(self.read()["items"][0]["status"], "active")
        hook.rename(videos / "EP11-42s-抖音快手视频号-高清.mp4")
        self.assertEqual(self.read()["items"][0]["status"], "done")

    def test_legacy_manual_pair_and_no_partial_word_matches(self):
        self.rows(dict(title="乌鸦喝水"), dict(title="乌鸦"), dict(title="乌鸦喝水的第二天"))
        videos = self.episode() / "deliverables/videos"
        videos.mkdir(parents=True)
        for label in ("抖音快手视频号", "B站"):
            (videos / f"EP05-48s-{label}-高清.mp4").write_bytes(b"video")
        self.assertEqual(self.read()["counts"]["done"], 1)
        self.assertEqual(self.read()["counts"]["available"], 2)

    def test_submit_only_drafts_with_exact_source_context_and_no_secrets(self):
        self.rows(dict(id="om_private", title="狐狸和葡萄", angle="踮起脚尖", author="ou_private"))
        previous = self.pool.read_bytes()
        item, = self.read()["items"]
        with patch.object(self.store, "button", side_effect=AssertionError), \
                patch.object(self.store, "change", side_effect=AssertionError):
            result = self.request(id=item["id"], requirements="  从葡萄的角度开场 ")
        job, = self.store.all()
        self.assertEqual(result, dict(ok=True, id=job["id"], state="draft", created=True))
        self.assertEqual(job["idea"], "评论区点播｜狐狸和葡萄\n本人补充要求：从葡萄的角度开场\n故事线索：踮起脚尖")
        self.assertNotIn("private", job["idea"])
        self.assertNotIn("episode", job)
        self.assertEqual(job["title"], "")
        self.assertEqual(self.pool.read_bytes(), previous)
        data = self.read()
        self.assertEqual(data["items"][0]["job_id"], job["id"])
        self.assertEqual(data["items"][0]["status"], "pending")
        self.assertNotIn(job["nonce"], str(data) + str(result))

    def test_double_click_replay_pending_adjustments_and_parked_resubmission(self):
        self.shelf.write_text(SHELF)
        item, = self.read()["items"]
        payload = dict(id=item["id"], requirements="从瓶里看天空")
        with ThreadPoolExecutor(max_workers=5) as workers:
            results = list(workers.map(lambda _: self.request(**payload), range(8)))
        self.assertEqual(sum(r["created"] for r in results), 1)
        self.assertEqual(len({r["id"] for r in results}), 1)
        self.store = self.reopen()
        old, = self.store.all()
        self.assertIn("魔法书架备选｜乌鸦喝水", old["idea"])
        self.assertIn("从瓶底仰望乌鸦", old["idea"])
        offer = self.store.change(old, state="offer", title="乌鸦喝水的秘密")
        self.assertFalse(self.request(**payload)["created"])
        with self.assertRaisesRegex(ValueError, "改一下"):
            self.request(id=item["id"], requirements="换个开头")
        self.store.change(offer, state="parked")
        self.assertTrue(self.read()["items"][0]["can_request"])
        again = self.request(**payload)
        self.assertTrue(again["created"])
        self.assertNotEqual(again["id"], old["id"])
        self.assertEqual([j["state"] for j in self.store.all()], ["parked", "draft"])

    def test_jobs_override_old_pair_during_edits_and_probes_never_claim_a_topic(self):
        self.shelf.write_text(SHELF)
        self.store.new("乌鸦喝水", "probe", probe=True)
        self.assertEqual(self.read()["items"][0]["status"], "available")
        result = self.request(idea=" 《乌鸦喝水》 ", requirements=" 保留两次猜水位 ")
        job = self.store.get(result["id"])
        self.assertIn("本人灵感｜《乌鸦喝水》", job["idea"])
        self.assertIn("保留两次猜水位", job["idea"])
        job = self.store.change(job, state="adjust")
        self.assertEqual(self.read()["items"][0]["status"], "pending")
        for state in ("queued", "blocked", "hold", "review", "feedback", "edit", "limited"):
            job = self.store.change(job, state=state, episode="EP05", title="乌鸦喝水·石子往下")
            status = "done" if state in ("review", "limited", "feedback") else "active"
            item, = self.read()["items"]
            self.assertEqual((item["status"], item["episode"], item["can_request"]), (status, "EP05", False))
            with self.assertRaisesRegex(ValueError, "EP05"):
                self.request(idea="乌鸦喝水")
        self.assertEqual(len(self.store.all()), 2)

    def test_stale_tampered_and_invalid_payloads_cannot_create_or_confirm(self):
        self.rows(dict(title="燕子", angle="掠过湖面"))
        item, = self.read()["items"]
        self.rows(dict(title="燕子", angle="在屋檐下"))
        for payload in ({"id": item["id"]}, {"idea": "书", "id": "x"}, {"idea": "书", "title": "题"},
                        {"idea": "书", "action": "start_production"}, {"idea": "书", "state": "review"},
                        {"idea": "书", "requirements": 1}, {"idea": "书", "source": "story_request"},
                        {"idea": "书", "requirements": "长" * 601}, {"idea": "　！"}, {"id": []}, [], {}):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                request_card(self.root, self.store, payload)
        self.assertEqual(self.store.all(), [])

    def test_manage_idea_archives_deletes_sparks_and_dismisses_pool_only(self):
        self.sparks.write_text(
            "## 待写灵感池\n"
            "- [2026-12-21 · 本人] 风从哪里来\n"
            "- [2026-12-22 · 来自后台] 云朵去哪儿\n"
            "\n---\n\n## 已消耗归档\n"
        )
        self.shelf.write_text(SHELF)
        dup = dict(title="三只小猪", angle="吹房子")
        self.rows(dup, dup)

        by_title = {it["title"]: it for it in self.read()["items"]}
        self.assertEqual(by_title["风从哪里来"]["manageable"], "spark")
        self.assertEqual(by_title["三只小猪"]["manageable"], "pool")
        self.assertEqual(by_title["乌鸦喝水"]["manageable"], "")

        res = manage_idea(self.root, by_title["风从哪里来"]["id"], "archive")
        self.assertEqual(res, dict(ok=True, action="archive", source="spark"))
        text = self.sparks.read_text()
        self.assertIn("后台归档] [2026-12-21 · 本人] 风从哪里来", text)
        self.assertNotIn("风从哪里来", {it["title"] for it in self.read()["items"]})

        res2 = manage_idea(self.root, by_title["云朵去哪儿"]["id"], "delete")
        self.assertEqual(res2, dict(ok=True, action="delete", source="spark"))
        self.assertNotIn("云朵去哪儿", self.sparks.read_text())

        res3 = manage_idea(self.root, by_title["三只小猪"]["id"], "delete")
        self.assertEqual(res3, dict(ok=True, action="dismissed", source="pool"))
        self.assertNotIn("三只小猪", {it["title"] for it in self.read()["items"]})

        with self.assertRaises(ValueError):
            manage_idea(self.root, by_title["乌鸦喝水"]["id"], "delete")
        with self.assertRaises(ValueError):
            manage_idea(self.root, "not-a-hex-id", "archive")
        with self.assertRaises(ValueError):
            manage_idea(self.root, by_title["风从哪里来"]["id"], "approve")


if __name__ == "__main__":
    unittest.main()
