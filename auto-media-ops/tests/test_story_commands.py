"""No live chat or real queue is accessed by this routing test."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
import story_daemon as daemon
import story_feishu as feishu
import story_jobs as jobs
import story_worker as worker


class CommandRouting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = self.reopen()
        self.transport = Mock()
        self.transport.send_card.return_value = "om_card"

    def reopen(self):
        return jobs.Store(self.root / "inbox", self.root / "content")

    def receive(self, content, mid="om_request", **overrides):
        event = dict(type=feishu.MESSAGE, chat_id="private", sender_id="owner", sender_type="user",
                     chat_type="p2p", message_type="text", message_id=mid,
                     create_time=str(jobs.now()), content=content)
        return self.store.text({**event, **overrides}, "owner", "private")

    def deliver(self):
        for source, reason in self.store.pending_hints():
            daemon.sync_hint(self.store, self.transport, source, reason)

    def test_topic_variants_share_the_existing_draft_and_never_trigger_production(self):
        content = "最近双旦要到了，有些什么选题比较适合，要求家喻户晓的故事"
        for i, prefix in enumerate(("选题：", "选题:", " 选题 ：  ", "选题 ", "选题\n", "出片：", "制作：")):
            with self.subTest(prefix=prefix):
                j = self.receive(prefix + content, "om_" + str(i))
                self.assertEqual((j["idea"], j["state"]), (content, "draft"))
                self.assertNotIn("episode", j)
        self.assertEqual(len(self.store.all()), 1)
        self.assertFalse(self.store.pending_hints())
        worker.sync_card(self.store, self.transport, j)
        self.assertIn("已收到选题", str(self.transport.send_card.call_args.args[0]))
        self.assertFalse(self.store.content.exists())

    def test_no_old_topics_or_unknown_messages_on_install_but_new_offline_events_recover(self):
        with self.store.tx() as db:
            db.execute("delete from meta where k='topic_commands_since'")
        activated = jobs.now() + 30_000
        with patch.object(jobs, "now", return_value=activated):
            self.store = self.reopen()
        for i, text in enumerate(("选题：以前的故事", "之前的聊天", "调整选题：旧消息", "修改 EP05：意见")):
            self.assertIsNone(self.receive(text, f"om_old_{i}", create_time=str(activated - 1)))
        self.assertFalse(self.store.pending_hints())
        self.assertFalse(self.store.all())
        # Do not sacrifice existing, previously supported offline commands.
        self.assertEqual(self.receive("出片：旧版指令", "om_known", create_time=str(activated-1))["state"], "draft")
        with patch.object(jobs, "now", return_value=activated+5_000):
            self.store = self.reopen()
            new = self.receive("选题：新故事", "om_new", create_time=str(activated+3))
            self.assertEqual(new["idea"], "新故事")
            self.receive("不认识的指令", "om_unknown", create_time=str(activated+2))
            self.assertEqual(self.store.pending_hints(), [("om_unknown", "unknown")])

    def test_unknown_or_incomplete_commands_get_guidance_without_any_task(self):
        cases = [("帮我找点素材，附私密内容", "unknown"), ("选题", "topic"), (" 选题 ：  ", "topic"),
                 ("选题：" + "字"*601, "long"), ("选题：？！", "topic"), ("出片：", "topic"),
                 ("帮助", "help"), ("调整选题：更童趣", "adjust"), ("修改 EP06：放慢", "revision"),
                 ("确认制作", "control"), ("请推荐一个选题", "unknown"), ("修改", "revision")]
        for i, (msg, reason) in enumerate(cases):
            self.assertIsNone(self.receive(msg, f"om_{i}"))
            self.assertEqual(self.store.pending_hints(), [(f"om_{i}", reason)])
            self.deliver()
            card = self.transport.send_card.call_args.args[0]
            self.assertEqual(card["config"]["enable_forward"], False)
            for forbidden in ("behaviors", "nonce", "私密内容", "start_production"):
                self.assertNotIn(forbidden, json.dumps(card, ensure_ascii=False))
        self.assertEqual(self.transport.send_card.call_count, len(cases))
        self.assertFalse(self.store.pending_hints())
        self.assertFalse(self.store.all())
        self.assertNotIn("私密内容".encode(), self.store.db.read_bytes())

    def test_no_feedback_for_sparks_unauthorized_or_empty_input(self):
        for i, m in enumerate(("灵感：猫", "想法: 兔", "点播：龙", "故事：月亮", "Spark : Test", "  ")):
            self.receive(m, f"om_{i}")
        for i, fields in enumerate((dict(chat_type="group"), dict(sender_type="app"),
                                    dict(sender_id="other"), dict(chat_id="other"),
                                    dict(message_type="interactive"), dict(create_time="1"))):
            for k, text in enumerate(("帮我选个题", "选题：小鹿")):
                self.receive(text, f"om_bad_{i}_{k}", **fields)
        self.assertFalse(self.store.pending_hints())
        self.assertFalse(self.store.all())

    def test_live_delivery_backfill_and_restart_share_the_same_receipt(self):
        self.receive("推荐一本")
        self.receive("推荐一本")
        self.transport.send_card.side_effect = [feishu.TransportError("timeout"), "om_help"]
        with self.assertRaises(feishu.TransportError):
            self.deliver()
        self.store = self.reopen()
        self.receive("推荐一本")
        self.deliver()
        self.store = self.reopen()
        self.receive("推荐一本")
        self.deliver()
        calls = self.transport.send_card.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertFalse(self.store.pending_hints())
        self.assertFalse(self.store.all())

    def test_adjustment_not_absorbed_by_topic_prefix(self):
        draft = self.receive("选题：春天")
        self.store.change(draft, state="offer", title="春天来了", mid="om_offer")
        revised = self.receive("调整选题：换一个开场", "om_edit")
        self.assertEqual(revised["id"], draft["id"])
        self.assertEqual(revised["notes"], ["换一个开场"])
        self.assertFalse(self.store.pending_hints())
        self.assertEqual(len(self.store.all()), 1)


if __name__ == "__main__":
    unittest.main()
