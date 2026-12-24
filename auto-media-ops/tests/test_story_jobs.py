"""Exercise the SQLite story inbox with local, flattened lark-cli event fixtures."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_feishu
import story_jobs


OWNER, CHAT = "ou_owner", "oc_owner_dm"
START = 1798000000000


def text(content="出片：冬夜的猫头鹰", mid="om_idea", **kwargs):
    event = dict(type="im.message.receive_v1", event_id=f"ev_{mid}", message_id=mid, id=mid,
                 chat_id=CHAT, chat_type="p2p", sender_type="user", sender_id=OWNER,
                 message_type="text", content=content, timestamp=str(START), create_time=str(START))
    event.update(kwargs)
    return event


def button(job, action="start_production", **kwargs):
    # The CLI flattens this callback and serializes the selected button value as a string.
    event = dict(type="card.action.trigger", event_id=f"ev_{job['id']}", timestamp=str(START),
                 operator_id=OWNER, chat_id=CHAT, host="im_message", message_id=job.get("mid"),
                 action_tag="button", action_name="", form_value="", token="unused-test-token",
                 action_value=json.dumps(dict(action=action, id=job["id"], nonce=job["nonce"])))
    event.update(kwargs)
    return event


class StoryJobsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.home, self.content = root / "state", root / "content"
        clock = patch.object(story_jobs, "now", return_value=START)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.store = self.reopen()

    def reopen(self):
        return story_jobs.Store(self.home, self.content)

    def test_fast_click_needs_verified_message_id_even_after_restart(self):
        s = self.store
        j = s.new("新故事", "om_fast", title="新故事")
        self.assertIsNone(s.button(button(j, message_id="om_right"), OWNER, CHAT))
        self.assertEqual(s.get(j["id"])["state"], "offer")
        self.assertNotIn("unused-test-token", str(s.all()))
        s = self.reopen()
        wrong = s.change(j, mid="om_other")
        self.assertIsNone(s.retry_early(wrong, OWNER, CHAT))
        confirmed = s.retry_early(s.change(j, mid="om_right"), OWNER, CHAT)
        self.assertEqual(confirmed["state"], "queued")
        self.assertIsNone(s.retry_early(confirmed, OWNER, CHAT))

    def offer(self, topic="月亮开门", title="", **kwargs):
        job = self.store.new(topic, "om_source_" + topic, title=title or topic, **kwargs)
        return self.store.change(job, mid="om_card_" + job["id"])

    def report(self, slug, episode, niche="kids_sci", column="kids_story"):
        path = self.content / "2026-12-21" / slug / "episode_script.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(dict(episode=episode, niche_id=niche, column_id=column)),
                        encoding="utf-8-sig")
        return path

    def test_text_requires_owner_dm_explicit_intent_and_current_timestamp(self):
        for diff in [dict(sender_id="ou_other"), dict(chat_id="oc_other"), dict(chat_type="group"),
                     dict(sender_type="bot"), dict(message_type="interactive"), dict(message_id=""),
                     dict(type="card.action.trigger"), dict(create_time=str(START - 1)),
                     dict(create_time="invalid"), dict(content=None)]:
            with self.subTest(diff=diff):
                self.assertIsNone(self.store.text(text(**diff), OWNER, CHAT))
        for content in ("好", "可以", "继续", "ok", "通过", "approve", "灵感：夏日", "点播：小猫",
                        "做一期", "出片：", "出片：" + "熊" * 601, "调整选题：小猫", "乌鸦喝水",
                        "《  》", "《乌鸦喝水》怎么样", "读过《乌鸦喝水》", "《一》《二》"):
            self.assertIsNone(self.store.text(text(content), OWNER, CHAT))
        self.assertIsNone(self.store.text(text(), "", CHAT))
        self.assertIsNone(self.store.text(text(), OWNER, ""))
        self.assertEqual(self.store.all(), [])

    def test_malformed_events_never_reach_job_writes(self):
        for invalid in (None, [], "通过", text(message_id={"bad": 1}), text(message_id="  "),
                        text(create_time="9" * 5000), text(create_time="123.456")):
            self.assertIsNone(self.store.text(invalid, OWNER, CHAT))
        self.assertEqual(self.store.all(), [])

    def test_title_and_short_commands_are_drafts_only(self):
        for i, (message, idea) in enumerate([
            ("《乌鸦喝水》", "乌鸦喝水"), ("出片：蓝豆的围巾", "蓝豆的围巾"),
            ("下一期做 雪夜里的歌", "雪夜里的歌"), ("做一期平安夜的故事", "平安夜的故事"),
        ]):
            job = self.store.text(text(message, f"om_{i}"), OWNER, CHAT)
            self.assertEqual((job["idea"], job["state"]), (idea, "draft"))
            self.assertNotIn("episode", job)
        self.assertEqual(len(self.store.all()), 4)

    def test_text_is_only_a_draft_and_cannot_trigger_by_reply(self):
        job = self.store.text(text(), OWNER, CHAT)
        self.assertEqual((job["idea"], job["state"]), ("冬夜的猫头鹰", "draft"))
        self.assertNotIn("episode", job)
        self.assertIsNone(self.store.button(button(job, message_id="om_early"), OWNER, CHAT))
        offer = self.store.change(job, title="猫头鹰回家", state="offer", mid="om_bound")
        self.assertIsNone(self.store.text(text("确认制作", "om_reply"), OWNER, CHAT))
        replay = self.reopen().text(text("制作：换了文案", event_id="new_delivery"), OWNER, CHAT)
        self.assertEqual(replay, offer)
        self.assertEqual(self.store.all(), [offer])

    def test_buttons_require_matching_operator_host_chat_message_nonce_and_kind(self):
        offer = self.offer()
        other = self.offer("猫头鹰")
        for diff in [
            dict(operator_id="ou_other"), dict(chat_id="oc_other"), dict(host="im_top_notice"),
            dict(action_tag="input"), dict(type="im.message.receive_v1"), dict(event_id=""),
            dict(message_id=other["mid"]), dict(message_id=""), dict(action_value="not JSON"),
            dict(action_value="[]"), dict(action_value={}), dict(action_value={"id": "missing"}),
            dict(action_value=dict(id=offer["id"], nonce=other["nonce"], action="start_production")),
            dict(action_value=dict(id=offer["id"], action="start_production")),
        ]:
            with self.subTest(diff=diff):
                self.assertIsNone(self.store.button(button(offer, **diff), OWNER, CHAT))
        for action in ("approve", "publish", "probe_only", "", "通过"):
            self.assertIsNone(self.store.button(button(offer, action), OWNER, CHAT))
        self.assertIsNone(self.store.button(button(offer), "", CHAT))
        self.assertIsNone(self.store.button(button(offer), OWNER, ""))
        self.assertEqual(self.store.all(), [offer, other])
        with self.store.tx() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 0)

    def test_live_card_shape_and_duplicate_deliveries_across_restart(self):
        job = self.offer()
        card = story_feishu.build_card("offer", job)
        primary = next(button for row in card["body"]["elements"] for col in row.get("columns", [])
                       for button in col["elements"] if button["tag"] == "button")
        self.assertEqual(primary["behaviors"][0]["value"]["action"], "start_production")
        click = button(job, action_value=json.dumps(primary["behaviors"][0]["value"]))
        queued = self.store.button(click, OWNER, CHAT)
        self.assertEqual((queued["state"], queued["episode"]), ("queued", "EP01"))
        self.assertEqual(queued["confirmed"], START)
        self.assertEqual(queued["slug"], "xiaoman-blue-ep01-" + job["id"])
        self.clock.return_value += 10_000
        again = self.reopen()
        self.assertEqual(again.meta("since"), START)
        for event in (click, dict(click, event_id="ev_retry"), button(job, "park", event_id="ev_park")):
            self.assertIsNone(again.button(event, OWNER, CHAT))
        another = self.offer("风筝和云")
        self.assertIsNone(again.button(button(another, event_id=click["event_id"]), OWNER, CHAT))
        self.assertEqual(again.all(), [queued, another])
        with again.tx() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 1)
        self.assertNotIn(b"unused-test-token", again.db.read_bytes())

    def test_probe_only_verifies_connection_and_consumes_no_episode(self):
        probe = self.offer("连接测试", probe=True)
        self.assertEqual(probe["state"], "probe")
        self.assertEqual(self.store.new("再次测试", "om_probe2", probe=True), probe)
        for action in ("start_production", "park", "approve"):
            self.assertIsNone(self.store.button(button(probe, action), OWNER, CHAT))
        result = self.store.button(button(probe, "probe_only"), OWNER, CHAT)
        self.assertEqual(result["state"], "probed")
        self.assertNotIn("episode", result)
        self.assertIsNone(self.reopen().button(button(probe, "probe_only"), OWNER, CHAT))
        self.assertEqual(self.store.button(button(self.offer()), OWNER, CHAT)["episode"], "EP01")

    def test_intake_switch_does_not_queue_a_delayed_confirmation(self):
        j = self.offer()
        self.store.meta("intake_closed", True)
        event = button(j)
        held = self.store.button(event, OWNER, CHAT)
        self.assertEqual(held["state"], "offer")
        self.assertNotIn("episode", held)
        self.store.meta("intake_closed", False)
        self.assertIsNone(self.reopen().button(event, OWNER, CHAT))
        self.assertEqual(self.store.button(button(j, event_id="newclick"), OWNER, CHAT)["episode"], "EP01")

    def test_story_matching_probe_name_is_a_separate_draft(self):
        probe = self.offer("测试之旅", probe=True)
        real = self.store.text(text("《测试之旅》"), OWNER, CHAT)
        self.assertEqual(real["state"], "draft")
        self.assertNotEqual(probe["id"], real["id"])
        self.assertEqual(self.reopen().get(probe["id"]), probe)

    def test_upgrade_keeps_preexisting_probe_and_since_timestamp(self):
        probe = self.offer("早期连接测试", probe=True)
        with self.store.tx() as db:
            db.execute("DROP TABLE source_aliases")  # Reproduce the prior schema in this temp DB.
        self.clock.return_value += 1000
        upgraded = self.reopen()
        self.assertEqual(upgraded.meta("since"), START)
        self.assertEqual(upgraded.all(), [probe])
        self.assertEqual(upgraded.button(button(probe, "probe_only"), OWNER, CHAT)["state"], "probed")

    def test_replacing_offer_invalidates_old_card_and_preserves_new_idea(self):
        old = self.offer()
        edit = text("调整选题：让蓝豆先找到钥匙", "om_edit")
        draft = self.store.text(edit, OWNER, CHAT)
        self.assertEqual(draft["state"], "draft")
        self.assertNotEqual(draft["nonce"], old["nonce"])
        self.assertEqual((draft["id"], draft["mid"]), (old["id"], old["mid"]))
        self.assertEqual(self.store.get(old["id"])["state"], "draft")
        self.assertIsNone(self.store.button(button(old), OWNER, CHAT))
        latest = self.store.change(draft, title="钥匙", state="offer")
        self.assertIsNone(self.store.button(button(old, event_id="stale"), OWNER, CHAT))
        self.reopen().text(edit, OWNER, CHAT)
        self.assertEqual(self.store.get(draft["id"]), latest)
        self.assertEqual(self.store.button(button(latest), OWNER, CHAT)["episode"], "EP01")
        with self.assertRaises(ValueError):
            self.store.new("不能修改已接单任务", "om_edit2", replace=latest["id"])

    def test_ambiguous_change_does_not_replace_any_offer(self):
        jobs = [self.offer("小猫"), self.offer("小兔")]
        edit = text("改选题：小熊")
        self.assertIsNone(self.store.text(edit, OWNER, CHAT))
        self.assertEqual(self.store.all(), jobs)
        self.store.button(button(jobs[0], "park"), OWNER, CHAT)
        self.assertIsNone(self.reopen().text(edit, OWNER, CHAT))
        self.assertEqual(self.store.get(jobs[1]["id"]), jobs[1])

    def test_adjust_button_targets_named_book_and_retires_old_start_nonce(self):
        first, other = self.offer("乌鸦喝水"), self.offer("月亮")
        adjusted = self.store.button(button(first, "adjust"), OWNER, CHAT)
        self.assertEqual(adjusted["state"], "adjust")
        self.assertIsNone(self.store.button(button(first, event_id="ev_start"), OWNER, CHAT))
        revised = self.store.text(text("调整选题：开头先给水滴特写", "om_detail"), OWNER, CHAT)
        self.assertEqual(revised["state"], "draft")
        self.assertIn("乌鸦喝水", revised["idea"])
        self.assertIn("开头先给水滴特写", revised["idea"])
        self.assertEqual(self.store.get(first["id"]), revised)
        self.assertEqual(revised["mid"], first["mid"])
        self.assertEqual(revised["versions"][0]["title"], first["title"])
        self.assertEqual(self.store.get(other["id"]), other)

    def test_cancel_changes_retires_button_without_changing_the_delivered_pair(self):
        offer = self.offer()
        active = self.store.button(button(offer), OWNER, CHAT)
        review = self.store.change(active, state="limited", reviewed_at=START, revision="v1",
                                   receipts={"a":"om_a","b":"om_b"})
        request = button(review, "request_changes", event_id="ev_request")
        feedback = self.store.button(request, OWNER, CHAT)
        self.assertEqual(feedback["state"], "feedback")
        cancel = button(feedback, "cancel_changes", event_id="ev_cancel")
        restored = self.reopen().button(cancel, OWNER, CHAT)
        self.assertEqual(restored["state"], "limited")
        self.assertEqual(restored["receipts"], review["receipts"])
        self.assertIsNone(self.store.button(dict(request, event_id="ev_again"), OWNER, CHAT))

    def test_park_expiry_and_newer_card_all_protect_against_stale_clicks(self):
        parked, expired, current = self.offer("雪"), self.offer("风"), self.offer("雨")
        saved = self.store.button(button(parked, "park"), OWNER, CHAT)
        self.assertEqual(saved["state"], "parked")
        self.assertIsNone(self.store.button(button(parked, event_id="ev_late"), OWNER, CHAT))
        self.store.change(current, mid="om_reissued")
        self.assertIsNone(self.store.button(button(current), OWNER, CHAT))
        self.clock.return_value += 7 * 86400000 + 1
        stale = self.store.button(button(expired), OWNER, CHAT)
        self.assertEqual(stale["state"], "parked")
        self.assertTrue(all("episode" not in j for j in self.store.all()))
        self.assertEqual(self.store.button(button(self.offer("云")), OWNER, CHAT)["episode"], "EP01")

    def test_concurrent_clicks_reserve_one_episode_per_job_over_matching_content(self):
        self.report("older", "EP04")
        self.report("last", "EP09")
        self.report("archived", "EP64", niche="history")
        self.report("wrong-column", "EP65", column="other")
        self.report("placeholder", "EP1")
        # Neither linked project directories nor linked scripts reserve episode numbers.
        ignored = self.report("other", "EP99", niche="history")
        target = self.content / "unrelated"
        ignored.parent.rename(target)
        ignored.parent.symlink_to(target, target_is_directory=True)
        target.joinpath("episode_script.json").write_text(
            json.dumps(dict(niche_id="kids_sci", column_id="kids_story", episode="EP99")))
        linked = self.report("linked", "EP00")
        linked.unlink()
        linked.symlink_to(target / "episode_script.json")
        a, b = self.offer("雨衣"), self.offer("雨靴")
        clicks = [button(a), button(a, event_id="ev_double_click"), button(b), button(b)]
        gate = threading.Barrier(len(clicks))

        def compete(click):
            connection = self.reopen()
            gate.wait(timeout=5)
            return connection.button(click, OWNER, CHAT)

        with ThreadPoolExecutor(max_workers=len(clicks)) as pool:
            accepted = [j for j in pool.map(compete, clicks) if j]
        self.assertEqual(sorted(j["episode"] for j in accepted), ["EP10", "EP11"])
        self.assertEqual(len({j["slug"] for j in accepted}), 2)
        self.assertEqual(self.reopen().button(button(self.offer("雪鞋")), OWNER, CHAT)["episode"], "EP12")

    def test_equivalent_ideas_and_confirmed_titles_are_not_duplicated(self):
        first = self.offer("小猫 A", title="春天，来了！")
        self.assertEqual(self.store.new(" 小猫，Ａ！ ", "om_again"), first)
        self.store.button(button(first), OWNER, CHAT)
        second = self.offer("另一种写法", title="春天来了")
        duplicate = self.store.button(button(second), OWNER, CHAT)
        self.assertEqual(duplicate["state"], "parked")
        self.assertNotIn("episode", duplicate)

    def test_alias_survives_park_and_replay_but_new_message_can_revisit(self):
        original = self.offer("乌鸦喝水")
        duplicate = text("出片：《乌鸦喝水》", "om_duplicate")
        self.assertEqual(self.store.text(duplicate, OWNER, CHAT), original)
        parked = self.store.button(button(original, "park"), OWNER, CHAT)
        self.assertEqual(self.reopen().text(duplicate, OWNER, CHAT), parked)
        self.assertEqual(self.store.all(), [parked])
        fresh = self.store.text(text("《乌鸦喝水》", "om_fresh"), OWNER, CHAT)
        self.assertEqual(fresh["state"], "draft")
        self.assertNotEqual(fresh["id"], parked["id"])

    def test_failed_reservation_rolls_back_event_and_can_retry(self):
        offer = self.offer()
        click = button(offer)
        with patch.object(self.store, "_next_episode", side_effect=OSError("disk unavailable")):
            with self.assertRaises(OSError):
                self.store.button(click, OWNER, CHAT)
        restarted = self.reopen()
        self.assertEqual(restarted.get(offer["id"]), offer)
        self.assertEqual(restarted.button(click, OWNER, CHAT)["episode"], "EP01")

    def test_stale_worker_cannot_resume_a_pause_or_overwrite_other_receipts(self):
        queued = self.store.button(button(self.offer()), OWNER, CHAT)
        self.store.change(queued, receipts={"preview": "om_preview"})
        creating = self.reopen().change(queued, state="create", detail="开场比选")
        self.assertEqual(creating["receipts"], {"preview": "om_preview"})
        paused = self.store.change(creating, state="hold", detail="已暂停")
        with self.assertRaises(RuntimeError):
            self.reopen().change(creating, state="submit")
        self.assertEqual(self.store.get(queued["id"]), paused)
        with self.store.tx() as db:
            states = [r[0] for r in db.execute("SELECT state FROM history ORDER BY rowid")]
        self.assertEqual(states, ["offer", "queued", "create", "hold"])


if __name__ == "__main__":
    unittest.main()
