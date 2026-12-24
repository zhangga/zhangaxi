"""Exercise real card payloads, our CLI decoder, the durable inbox and the stage boundary."""
import json
from pathlib import Path
import queue
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import story_daemon as daemon
import story_feishu as feishu
import story_jobs as jobs
import story_worker as worker


def controls(card):
    for element in card["body"]["elements"]:
        if element["tag"] == "form":
            yield element["elements"][-1]
        for column in element.get("columns", []):
            for child in column["elements"]:
                if child["tag"] == "button":
                    yield child


def event(card, label, note=None, **overrides):
    item = next(b for b in controls(card) if b["text"]["content"] == label)
    raw = dict(type=feishu.ACTION, operator_id="owner", chat_id="chat", host="im_message",
               action_tag="button", event_id=str(uuid4()), message_id="om_one")
    if note is None:
        raw["action_value"] = json.dumps(item["behaviors"][0]["value"])
    else:
        raw.update(action_name=item["name"], form_value=json.dumps(dict(note=note)), action_value="")
    return feishu._decode_card_event({**raw, **overrides})


def proposal(name):
    return dict(title=name, english="Look!", detail="跟着小满看影子。", hook="从窗户向外看。")


class CardFlow(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.store = jobs.Store(root/"state", root/"content")
        self.transport = Mock()
        self.transport.send_card.return_value = "om_one"
        self.worker = worker.Worker(self.store, self.transport)
        quiet = patch.object(worker, "quiet", return_value=False)
        quiet.start()
        self.addCleanup(quiet.stop)
        self.uid = self.store.new("中国传统故事", "om_user_1")["id"]

    @property
    def job(self):
        return self.store.get(self.uid)

    def card(self):
        worker.sync_card(self.store, self.transport, self.job)
        if self.transport.patch.called:
            mid, card = self.transport.patch.call_args.args
            self.assertEqual(mid, "om_one")
            return card
        return self.transport.send_card.call_args.args[0]

    def act(self, label, note=None):
        change = self.store.button(event(self.card(), label, note), "owner", "chat")
        self.assertIsNotNone(change, label)
        return change

    def plan(self, title="小兔", inspect=None):
        def run(role, cwd, prompt, **kw):
            self.assertEqual(role, "draft")
            if inspect:
                inspect(prompt)
            return proposal(title)
        with patch.object(worker.codex, "run", side_effect=run):
            self.assertTrue(self.worker.tick())
        self.assertEqual(self.job["state"], "offer")
        return self.card()

    def test_same_card_all_the_way_through_adjustment_history_reroll_restore(self):
        first = self.card()
        self.assertIn("等待策划", str(first))
        self.assertFalse(self.store.content.exists())
        offer = self.plan(inspect=lambda prompt: self.assertIn("正在策划", str(self.card())))
        old_start = event(offer, "确认制作")
        self.act("调整选题")
        form = self.card()
        self.assertFalse(self.worker.tick())
        submit = event(form, "提交调整", "更熟悉的故事")
        self.assertIsNone(self.store.button(dict(submit, operator_id="other"), "owner", "chat"))
        self.assertIsNone(self.store.button(dict(submit, message_id="om_other"), "owner", "chat"))
        edited = self.store.button(submit, "owner", "chat")
        self.assertEqual(edited["state"], "draft")
        self.assertEqual(edited["notes"], ["更熟悉的故事"])
        self.assertIn("已收到调整意见", str(self.card()))
        self.assertIsNone(self.store.button(submit, "owner", "chat"))
        second = self.plan("小马", lambda p: self.assertIn("更熟悉的故事", p))
        self.assertIn("第 2 版", str(second))
        self.act("换一个")
        def check_prompt(prompt):
            for hint in ("换一个不同", "中国传统故事", "更熟悉的故事", "小马", "小兔"):
                self.assertIn(hint, prompt)
        third = self.plan("小鹿", check_prompt)
        self.assertIn("第 3 版", str(third))
        self.act("历史方案")
        self.assertIn("小马", str(self.card()))
        self.assertNotIn("start_production", str(self.card()))
        self.act("上一版")
        self.assertIn("小兔", str(self.card()))
        self.act("下一版")
        self.act("返回")
        self.assertEqual(self.job["title"], "小鹿")
        self.act("暂存")
        self.assertFalse(self.worker.tick())
        self.act("恢复选题")
        self.assertIsNone(self.store.button(old_start, "owner", "chat"))
        self.assertNotIn("episode", self.job)
        self.assertEqual(self.act("确认制作")["state"], "queued")
        self.assertEqual(self.job["episode"], "EP01")
        self.assertEqual(self.transport.send_card.call_count, 1)
        self.assertEqual(len(self.store.all()), 1)
        self.assertNotIn("start_production", str(self.card()))

    def test_cancel_during_model_call_cannot_be_undone_by_late_answer(self):
        self.card()
        def stop_during_planning(role, cwd, prompt, stop, **kwargs):
            self.assertFalse(stop.is_set())
            self.act("取消选题")
            self.assertTrue(stop.is_set())
            return proposal("迟到的回复")
        with patch.object(worker.codex, "run", side_effect=stop_during_planning):
            self.worker.tick()
        self.assertEqual(self.job["state"], "cancelled")
        self.assertNotIn("episode", self.job)
        self.assertFalse(self.worker.tick())
        self.assertEqual(list(controls(self.card())), [])
        self.assertFalse(self.store.content.exists())

    def test_repeated_user_request_gets_one_update_and_redelivery_is_ignored(self):
        self.plan()
        raw = dict(type=feishu.MESSAGE, sender_type="user", sender_id="owner", chat_type="p2p",
                   message_type="text", message_id="om_repeat", chat_id="chat",
                   create_time=str(jobs.now()), content="出片：中国传统故事")
        for _ in range(2):
            self.store.text(raw, "owner", "chat")
            self.assertIn("再次收到同一选题", str(self.card()))
        self.transport.patch.assert_called_once()
        self.transport.send_card.assert_called_once()
        self.assertEqual(len(self.store.all()), 1)
        self.assertEqual(self.job["state"], "offer")

    def test_ambiguous_send_retry_uses_same_key_and_corrects_stale_card(self):
        self.transport.send_card.side_effect = [worker.TransportError(), "om_one"]
        with self.assertRaises(worker.TransportError):
            self.card()
        self.plan()
        calls = self.transport.send_card.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0].args[1], calls[1].args[1])
        self.assertIn("确认制作", str(self.card()))
        self.transport.patch.assert_called_once()

    def test_form_is_bound_to_one_job_and_cannot_submit_after_back(self):
        self.plan()
        self.act("调整选题")
        original = self.card()
        for bad in ("   ", "猫" * 601, "x\0y"):
            self.assertIsNone(self.store.button(event(original, "提交调整", bad), "owner", "chat"))
        self.act("返回")
        self.act("调整选题")
        self.assertIsNone(self.store.button(event(original, "提交调整", "错版"), "owner", "chat"))
        self.assertEqual(self.job["state"], "adjust")
        self.assertNotIn("episode", self.job)
        self.act("取消选题")
        self.assertEqual(self.job["state"], "cancelled")

    def test_pause_resume_and_cancel_requires_second_action(self):
        self.plan()
        self.act("确认制作")
        self.act("查看详情")
        self.assertIn("接单时间", str(self.card()))
        self.assertEqual(self.act("暂停制作")["state"], "hold")
        self.assertFalse(self.worker.tick())
        self.act("继续制作")
        self.assertEqual(self.job["state"], "queued")
        self.act("取消制作")
        self.assertTrue(self.job["confirm_cancel"])
        self.assertFalse(self.worker.tick())
        stale = event(self.card(), "确认取消")
        self.act("保留任务")
        self.act("取消制作")
        self.assertIsNone(self.store.button(stale, "owner", "chat"))
        self.assertEqual(self.act("确认取消")["state"], "cancelled")
        self.assertFalse(self.worker.tick())
        self.assertFalse(self.store.content.exists())
        next_job = self.store.new("中国传统故事", "om_new", title="小兔")
        self.uid = next_job["id"]
        self.transport.reset_mock()
        self.assertEqual(self.act("确认制作")["episode"], "EP02")

    def test_controls_wait_for_real_checkpoint_and_keep_inflight_receipt(self):
        self.plan()
        self.act("确认制作")
        current = self.store.begin_step(self.job)
        self.assertEqual(self.act("暂停制作")["control"], "pause")
        self.assertFalse(list(controls(self.card())))
        self.store.change(current, state="create", tools={"ready": True})
        self.store.end_step(self.uid)
        self.assertEqual(self.job["hold_state"], "create")
        self.act("继续制作")
        self.assertEqual(self.job["state"], "create")
        self.assertTrue(self.job["tools"]["ready"])
        self.store.change(self.job, state="send")
        pending = self.store.begin_step(self.job)
        self.act("取消制作")
        self.assertEqual(self.act("确认取消")["control"], "cancel")
        self.store.change(pending, receipts={"first":"om_short"})
        self.store = jobs.Store(self.store.home, self.store.content)
        self.store.recover_steps()
        self.assertEqual(self.job["state"], "cancelled")
        self.assertEqual(self.job["receipts"], {"first":"om_short"})
        self.assertFalse(self.worker.tick())
        self.transport.send_video.assert_not_called()

    def test_blocked_resume_cannot_bypass_confirmation(self):
        self.plan()
        self.act("确认制作")
        self.store.change(self.job, state="blocked", resume="queued")
        self.act("取消制作")
        with self.assertRaises(ValueError):
            daemon.resume(self.store, self.uid)
        self.act("保留任务")
        self.assertEqual(daemon.resume(self.store, self.uid)["state"], "queued")

    def test_legacy_offer_is_upgraded_without_new_message_or_confirmation(self):
        old = self.store.change(self.job, mid="om_old", title="小鸟", state="parked",
                                detail="方向已更新，请看新卡。")
        new = self.store.new("中国传统故事\n本人补充要求：更熟悉的故事", "om_other", title="小马")
        self.uid = new["id"]
        with self.store.tx() as db:
            new.pop("original")
            new.update(mid="om_one", created=old["updated"]+2, synced="offer:"+str(new["updated"]))
            self.store._save(db, new)
        self.store.link_pending_history()
        self.store.link_pending_history()
        self.assertEqual(self.store.get(old["id"]), old)
        self.assertEqual(len(self.job["versions"]), 1)
        self.assertIn("第 2 版", str(self.card()))
        self.card()
        self.transport.send_card.assert_not_called()
        self.transport.patch.assert_called_once()
        self.assertEqual(self.job["state"], "offer")
        self.assertNotIn("episode", self.job)

    def test_daemon_receipt_precedes_planner_and_edits_one_card(self):
        # Real listener callbacks, notifier and worker threads. No network,
        # external model, video or production database is involved in this test.
        db = jobs.Store(self.store.home / "isolated", self.store.content)
        received, cards = {}, queue.Queue()
        ready, finished = threading.Event(), threading.Event()
        planning = threading.Event()
        stop = []
        transport = Mock(owner="owner", chat="chat")
        transport.backfill.return_value = []

        def listen(key, consume, shutdown, connected):
            stop.append(shutdown)
            received[key] = consume
            connected.set()
            if len(received) == 2:
                ready.set()
            shutdown.wait(20)

        def publish(card, key):
            cards.put(card)
            return "om_help" if key.startswith("command-hint-") else "om_one"

        def wait_for(label):
            for _ in range(8):
                card = cards.get(timeout=6)
                if label in str(card):
                    return card
            self.fail("未收到预期卡片 " + label)

        def planner(role, cwd, prompt, **kwargs):
            self.assertEqual(role, "draft")
            planning.set()
            finished.wait(10)
            return proposal("小马")

        transport.listen.side_effect = listen
        transport.send_card.side_effect = publish
        transport.patch.side_effect = lambda mid, card: cards.put(card)
        db.meta("pause", True)
        with (patch.object(daemon.signal, "signal"), patch.object(worker.codex, "run", side_effect=planner)):
            service = threading.Thread(target=daemon.serve, args=(db, transport), daemon=True)
            service.start()
            try:
                self.assertTrue(ready.wait(4))
                raw = dict(type=feishu.MESSAGE, sender_type="user", sender_id="owner", chat_type="p2p",
                           message_type="text", message_id="om_input", chat_id="chat",
                           create_time=str(jobs.now()), content="选题：传统故事")
                invalid = dict(raw, message_id="om_bad", content="帮我看看有什么故事")
                received[feishu.MESSAGE](invalid)
                received[feishu.MESSAGE](invalid)
                hint = wait_for("未识别这条指令")
                self.assertIn("选题：", str(hint))
                self.assertFalse(list(controls(hint)))
                self.assertFalse(db.all())
                received[feishu.MESSAGE](raw)
                received[feishu.MESSAGE](raw)
                wait_for("等待策划")
                self.assertFalse(planning.is_set())
                db.meta("pause", False)
                wait_for("正在策划")
                self.assertTrue(planning.is_set())
                finished.set()
                offer = wait_for("确认制作")
                received[feishu.ACTION](event(offer, "调整选题"))
                form = wait_for("提交调整")
                db.meta("pause", True)
                received[feishu.ACTION](event(form, "提交调整", "换成蓝豆先出场"))
                pending = wait_for("已收到调整意见")
                received[feishu.ACTION](event(pending, "取消选题"))
                wait_for("选题已取消")
                self.assertEqual([j["state"] for j in db.all()], ["cancelled"])
                self.assertFalse(db.content.exists())
                self.assertEqual(transport.send_card.call_count, 2)  # guidance and the one evolving card
                self.assertFalse(db.pending_hints())
                self.assertEqual({call.args[0] for call in transport.patch.call_args_list}, {"om_one"})
                transport.send_video.assert_not_called()
            finally:
                finished.set()
                for signal in stop:
                    signal.set()
                service.join(6)
            self.assertFalse(service.is_alive())


if __name__ == "__main__":
    unittest.main()
