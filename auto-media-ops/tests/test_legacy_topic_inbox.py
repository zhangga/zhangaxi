"""Offline checks of legacy Feishu routing with a private scratch inbox."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import feishu_approval as legacy


class LegacyTopicInbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cursor = Path(tmp.name) / "cursor.json"
        self.cursor.write_text('{"last_position": 10}', encoding="utf-8")
        self.sparks = Path(tmp.name) / "sparks.md"
        self.initial = "## 待写灵感池（随时追加，格式随意）\n"
        self.sparks.write_text(self.initial, encoding="utf-8")

    def sync(self, *texts):
        messages = [dict(position=11 + i, content=text, create_time="today")
                    for i, text in enumerate(texts)]
        output = io.StringIO()
        with patch.multiple(legacy, CURSOR_FILE=self.cursor, SPARKS_FILE=self.sparks), \
                patch.object(legacy.fc, "conf_get", return_value="offline"), \
                patch.object(legacy, "get_chat_watermark", return_value=10), \
                patch.object(legacy, "fetch_recent_user_messages", return_value=messages), \
                patch.object(legacy.fc, "build_card", return_value={"offline": True}), \
                patch.object(legacy.fc, "send_card") as send, redirect_stdout(output):
            self.assertEqual(legacy.cmd_sync_inbox(argparse.Namespace()), 0)
        return json.loads(output.getvalue()), send.call_count

    def test_topic_is_exclusively_handled_by_story_service(self):
        texts = ("选题：可以讲什么故事？", "  选题:  不要重复  ", " 选题 ： \n", "选题: ",
                 "选题", "选题 取消节日限制", "选题\n继续讲小熊")
        result, notices = self.sync(*texts)
        self.assertEqual(result, dict(new_count=0, sparks_added=[], commands=[]))
        self.assertEqual(notices, 0)
        self.assertEqual(self.sparks.read_text(encoding="utf-8"), self.initial)
        self.assertEqual(json.loads(self.cursor.read_text(encoding="utf-8"))["last_position"],
                         10 + len(texts))

    def test_sparks_and_ordinary_commands_keep_their_existing_routes(self):
        texts = ("灵感：第一条", " 想法 : 第二条 ", "故事：第三条", "点播: 第四条",
                 "SPark: A\nB", "继续", "选题：第六条")
        result, notices = self.sync(*texts)
        self.assertEqual(result["new_count"], 6)
        self.assertEqual(result["sparks_added"], ["第一条", "第二条", "第三条", "第四条", "A\nB"])
        self.assertEqual(notices, 5)
        self.assertNotIn("第六条", self.sparks.read_text(encoding="utf-8"))
        self.assertEqual(result["commands"], [dict(position=16, time="today", content="继续",
                                                   verdict="APPROVED")])
        self.assertEqual(self.sync(*texts), (dict(new_count=0, sparks_added=[], commands=[]), 0))

    def test_topic_words_do_not_decide_a_legacy_approval(self):
        for text in ("选题：可以讲什么故事？", " 选题: 不要重复 ", "选题 取消冬天的限制"):
            with self.subTest(text=text):
                self.assertIsNone(legacy.classify_reply(text))
        self.assertEqual(legacy.classify_reply("可以"), "APPROVED")
        self.assertEqual(legacy.classify_reply("取消"), "REJECTED")


if __name__ == "__main__":
    unittest.main()
