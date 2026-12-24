"""Exercise Feishu controls in a temporary local dashboard, with no listener."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import studio
import studio_topics


class StudioInteractionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = studio.jobs.Store(self.root / "state/story-service", self.root / "content")
        inbox = self.root / "inbox"
        inbox.mkdir()
        (inbox / "my_sparks.md").write_text("## 待写灵感池\n- 元旦故事\n")
        self.payload = {"id": self.item()["id"]}
        self.job = self.store.get(self.propose()["id"])

    def item(self):
        return studio_topics.topic_payload(self.root, self.store.all())["items"][0]

    def propose(self):
        return studio_topics.request_card(self.root, self.store, self.payload)

    def change(self, **fields):
        self.job = self.store.change(self.job, **fields)

    def task(self, bucket):
        today = studio.snapshot(self.root)["today"]
        self.assertEqual(sum(len(group) for group in today.values()), 1)
        return today[bucket][0]

    def test_waiting_for_planner_history_and_cancelled_draft(self):
        self.assertEqual(self.task("running")["label"], "已收题，等待策划")
        self.change(draft_started=123)
        self.assertEqual(self.item()["status_label"], "正在策划")
        self.change(state="offer", history_index=0, title="看灯")
        row = self.task("attention")
        self.assertTrue(row["via_card"])
        self.assertEqual(row["label"], "正在查看历史方案")
        self.assertFalse(self.propose()["created"])
        self.change(state="cancelled")
        self.assertFalse(any(studio.snapshot(self.root)["today"].values()))
        self.assertTrue(self.item()["can_request"])
        self.assertTrue(self.propose()["created"])
        self.assertFalse(self.propose()["created"])

    def test_pending_controls_and_confirmation_do_not_offer_dashboard_resume(self):
        self.change(state="edit", episode="EP06", control="pause")
        self.assertIn("暂停", self.task("running")["label"])
        self.change(state="hold", control=None, hold_state="edit")
        paused = self.task("attention")
        self.assertTrue(paused["via_card"])
        self.assertIn(studio.jobs.PHASES["edit"], paused["label"])
        self.assertEqual(self.item()["status_label"], paused["label"])
        self.assertFalse(self.item()["can_request"])
        self.change(state="edit")
        self.assertEqual(self.task("running")["label"], studio.jobs.PHASES["edit"])
        self.change(control="cancel")
        self.assertIn("取消", self.task("running")["label"])
        self.change(state="blocked", control=None)
        self.assertTrue(self.task("attention")["can_resume"])
        self.change(state="edit", confirm_cancel=True)
        self.assertTrue(self.task("attention")["via_card"])
        self.change(state="blocked")
        self.assertFalse(self.task("attention")["can_resume"])

    def test_cancelled_production_retains_material_without_blocking_another_request(self):
        day = "2026-12-24"
        slug = "xiaoman-blue-ep06-" + self.job["id"]
        episode = self.root / "content" / day / slug
        episode.mkdir(parents=True)
        script = dict(episode="EP06", slug=slug, lane="production", title="元旦故事",
                      niche_id="kids_sci", column_id="kids_story", review_only=False)
        (episode / "episode_script.json").write_text(json.dumps(script))
        self.change(state="cancelled", day=day, slug=slug, episode="EP06", confirmed=100)
        data = studio.snapshot(self.root)
        self.assertFalse(any(data["today"].values()))
        self.assertEqual(data["library"][0]["state"], "cancelled")
        self.assertFalse(data["library"][0]["release_ready"])
        self.assertTrue(self.item()["can_request"])
        result = self.propose()
        self.assertTrue(result["created"])
        self.assertNotEqual(result["id"], self.job["id"])
        self.assertEqual(self.item()["status"], "pending")
        self.assertEqual(json.loads((episode / "episode_script.json").read_text()), script)
        # A different real project with the same name or number remains protected.
        other = episode.with_name("xiaoman-blue-ep06-other")
        other.mkdir()
        (other / "episode_script.json").write_text(json.dumps(dict(script, slug=other.name)))
        self.assertFalse(self.item()["can_request"])
        with self.assertRaisesRegex(ValueError, "EP06"):
            self.propose()


if __name__ == "__main__":
    unittest.main()
