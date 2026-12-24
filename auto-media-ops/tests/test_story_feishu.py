"""Transport contract tests. No network, real bot, live listener or credential access."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_feishu as sf
import story_jobs


CONFIG = dict(identity="bot", profile="stories", recipient_open_id="ou_owner",
              p2p_chat_id="oc_dm", recipient_chat_id="")


def reply(**data):
    return subprocess.CompletedProcess([], 0, stdout=json.dumps(dict(ok=True, identity="bot", data=data)))


class CardTests(unittest.TestCase):
    def test_cards_have_only_production_or_test_actions(self):
        data = dict(id="job1", nonce="v2", title="睡着的小熊", idea="<at id=all></at>",
                    hook="金铃飞过钟楼", english="Tiptoe!", episode="EP04", revision="cut-04")
        for kind, expected in {
            "offer": [("确认制作", "start_production"), ("调整选题", "adjust"), ("换一个", "reroll"),
                      ("暂存", "park"), ("取消选题", "cancel_topic")],
            "adjust": [("返回", "back_offer"), ("取消选题", "cancel_topic")],
            "review": [("提修改", "request_changes")],
            "feedback": [("取消修改", "cancel_changes")],
            "probe": [("测试连接", "probe_only")],
            "accepted": [], "progress": [], "parked": [], "probed": [], "error": [],
        }.items():
            with self.subTest(kind=kind):
                card = sf.build_card(kind, data)
                self.assertEqual(card["schema"], "2.0")
                self.assertFalse(card["config"]["enable_forward"])
                self.assertIn("EP04", card["header"]["subtitle"]["content"])
                elements = card["body"]["elements"]
                self.assertIn(len(elements), range(2, 6))
                block = elements[0]["columns"][0]
                self.assertEqual(block["background_style"], card["header"]["template"] + "-50")
                buttons = [column["elements"][0] for row in elements[1:] for column in row.get("columns", [])]
                self.assertEqual(len(buttons), len(expected))
                for i, (button, (label, action)) in enumerate(zip(buttons, expected)):
                    self.assertEqual(button["tag"], "button")
                    self.assertEqual(button["text"]["content"], label)
                    if action == "cancel_topic":
                        self.assertEqual(button["type"], "danger")
                    else:
                        primary = not i and kind not in ("adjust", "feedback")
                        self.assertEqual(button["type"], "primary_filled" if primary else "default")
                    self.assertEqual(button["behaviors"], [
                        dict(type="callback", value=dict(id="job1", nonce="v2", action=action))])
                if kind == "offer":
                    self.assertEqual(block["elements"][1]["text"]["tag"], "plain_text")
                    self.assertIn(data["idea"], block["elements"][1]["text"]["content"])
                    self.assertIn("Tiptoe!", str(block))
                    for phrase in ("调整选题", "Windows", "镜头包", "精华版和长版", "飞书私聊", "不会发布"):
                        self.assertIn(phrase, str(card))
                if kind == "adjust":
                    self.assertIn("调整选题：…", str(card))
                    self.assertNotIn("确认制作", str(card))
                if not expected:
                    self.assertNotIn("behaviors", str(card))
                    self.assertNotIn("nonce", str(card))

    def test_unbound_buttons_and_release_actions_fail(self):
        for kind in ("offer", "probe", "adjust", "feedback", "approve", "publish"):
            with self.assertRaises(ValueError):
                sf.build_card(kind, {"id": "candidate"})

    def test_request_changes_requires_fully_bound_review(self):
        job = dict(id="job2", nonce="v3", episode="EP05", revision="cut-04", state="limited")
        self.assertIn("request_changes", str(sf.build_card("review", job)))
        for key in ("id", "nonce", "episode", "revision"):
            for missing in (None, "", "  ", 12):
                with self.subTest(key=key, missing=missing):
                    card = sf.build_card("review", {**job, key: missing})
                    self.assertNotIn("behaviors", str(card))
                    self.assertNotIn("提修改", str(card))

    def test_feedback_retains_original_review_and_uses_actual_episode(self):
        notes = "受限审看稿\n精华版 41 秒\n长版 78 秒\n铃声偏轻"
        for episode in ("EP05", "EP103"):
            job = dict(id="job2", nonce="new", episode=episode, revision="cut-04", detail="等待中",
                       package={"detail": notes})
            card = sf.build_card("feedback", job)
            self.assertIn(f"修改 {episode}：…", str(card))
            self.assertNotIn("等待中", str(card))
            lines = card["body"]["elements"][0]["columns"][0]["elements"]
            self.assertEqual([n["text"]["content"] for n in lines[1:]], notes.splitlines())
            self.assertTrue(all("lines" not in n["text"] for n in lines[1:]))
            job.pop("package")
            job["detail"] = notes
            self.assertEqual(sf.build_card("feedback", job), card)

    def test_limited_review_keeps_both_cut_notes_and_reason(self):
        card = sf.build_card("review", {"detail": "受限审看稿\n精华版 41 秒\n长版 78 秒\n铃声偏轻"})
        self.assertEqual(card["header"]["template"], "orange")
        self.assertIn("受限审看稿", card["config"]["summary"]["content"])
        lines = card["body"]["elements"][0]["columns"][0]["elements"]
        self.assertEqual([n["text"]["content"] for n in lines[1:]], ["精华版 41 秒", "长版 78 秒", "铃声偏轻"])
        self.assertTrue(all("lines" not in n["text"] for n in lines[1:]))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.config = CONFIG.copy()
        conf = patch.object(sf.fc, "conf_get", side_effect=self.config.get)
        conf.start()
        self.addCleanup(conf.stop)
        runner = patch.object(sf.subprocess, "run")
        self.run_cli = runner.start()
        self.addCleanup(runner.stop)
        self.bot = sf.Transport()

    def bind_temp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        self.store = story_jobs.Store(root / "db", root / "content")
        self.bot.bind(self.store)

    def restart(self):
        store = story_jobs.Store(self.store.home, self.store.content)
        return sf.Transport().bind(store)

    def receipt(self):
        with self.store.tx() as db:
            rows = db.execute("SELECT v FROM meta WHERE k LIKE ?", (sf.SEND_PREFIX + "%",)).fetchall()
        self.assertEqual(len(rows), 1)
        return json.loads(rows[0][0])

    def test_invalid_profiles_and_group_recipient_fail_closed(self):
        for k, v in (("identity", "user"), ("recipient_open_id", ""),
                     ("p2p_chat_id", "ou_user"), ("profile", "--help"),
                     ("recipient_chat_id", "oc_group")):
            with self.subTest(k=k), patch.dict(self.config, {k: v}), self.assertRaises(ValueError):
                sf.Transport()
        with patch.dict(self.config, profile=""):
            self.assertEqual(sf.Transport()._cli, ["lark-cli"])
        self.run_cli.assert_not_called()

    def test_owner_card_and_deterministic_key(self):
        self.run_cli.return_value = reply(chat_id="oc_dm", message_id="om_card", msg_type="interactive")
        card = sf.build_card("probe", {"nonce": "sensitive", "id": "test"})
        for key in ("x" * 100, "x" * 100, "x" * 101):
            self.assertEqual(self.bot.send_card(card, key), "om_card")
        keys = []
        for call in self.run_cli.call_args_list:
            args = call.args[0]
            self.assertEqual(args[:5], ["lark-cli", "--profile", "stories", "im", "+messages-send"])
            self.assertEqual(args[args.index("--as") + 1], "bot")
            self.assertEqual(args[args.index("--user-id") + 1], "ou_owner")
            self.assertNotIn("--chat-id", args)
            self.assertNotIn("sensitive", str(args))
            self.assertEqual(json.loads(call.kwargs["input"]), card)
            keys.append(args[args.index("--idempotency-key") + 1])
        self.assertLessEqual(len(keys[0]), 50)
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], keys[2])

    def test_binding_rejects_profile_owner_or_chat_changes_before_cli(self):
        self.bind_temp()
        pinned = self.store.meta(sf.IDENTITY_KEY)
        self.assertRegex(pinned, "^[a-f0-9]{64}$")
        for key, value in (("profile", "another"), ("recipient_open_id", "ou_other"),
                           ("p2p_chat_id", "oc_other")):
            with self.subTest(key=key), patch.dict(self.config, {key: value}):
                other = sf.Transport()
                with self.assertRaises(sf.TransportError):
                    other.bind(self.store)
                with self.assertRaises(sf.TransportError):
                    other.send_card(sf.build_card("progress", {}), "new")
                self.assertEqual(self.store.meta(sf.IDENTITY_KEY), pinned)
        self.assertEqual(self.restart().owner, "ou_owner")
        self.run_cli.assert_not_called()

    def test_receipt_persisted_before_verification_and_only_read_back_after_restart(self):
        self.bind_temp()
        card = sf.build_card("probe", {"nonce": "not-persisted", "id": "test"})
        row = dict(chat_id="oc_dm", message_id="om_sent", msg_type="interactive")

        def send_then_fail_check(args, **kwargs):
            if "+messages-send" in args:
                self.assertEqual(self.receipt(), {"started_ms": 1800000000000, "attempts": 1})
                return reply(**row)
            self.assertIn("+messages-mget", args)
            self.assertEqual(self.receipt()["mid"], "om_sent")
            raise subprocess.TimeoutExpired(args, 120)

        self.run_cli.side_effect = send_then_fail_check
        with patch.object(sf.time, "time", return_value=1800000000), self.assertRaises(sf.TransportError):
            self.bot.send_card(card, "one-card")
        self.assertNotIn(b"not-persisted", self.store.db.read_bytes())
        self.run_cli.side_effect = None
        self.run_cli.return_value = reply(messages=[dict(row, sender=dict(sender_type="app"))])
        with patch.object(sf.time, "time", return_value=1800086400):
            self.assertEqual(self.restart().send_card(card, "one-card"), "om_sent")
            self.assertEqual(self.restart().send_card(card, "one-card"), "om_sent")
            self.run_cli.return_value = reply(messages=[])
            with self.assertRaises(sf.TransportError):
                self.restart().send_card(card, "one-card")
        commands = [call.args[0][4] for call in self.run_cli.call_args_list]
        self.assertEqual(commands, ["+messages-send"] + ["+messages-mget"] * 4)

    def test_unknown_outcome_caps_attempts_and_preserves_original_key(self):
        self.bind_temp()
        self.run_cli.return_value = reply(chat_id="oc_dm")  # No message_id received.
        card = sf.build_card("error", {})
        for attempt in range(sf.MAX_ATTEMPTS):
            with patch.object(sf.time, "time", return_value=1800000000 + attempt * 60):
                with self.assertRaises(sf.TransportError):
                    self.restart().send_card(card, "alert")
                self.assertEqual(self.receipt(), {"started_ms": 1800000000000, "attempts": attempt + 1})
        with patch.object(sf.time, "time", return_value=1800000300), self.assertRaisesRegex(
                sf.TransportError, "回执不明"):
            self.restart().send_card(card, "alert")
        args = [call.args[0] for call in self.run_cli.call_args_list]
        self.assertEqual(len(args), sf.MAX_ATTEMPTS)
        self.assertEqual(len({a[a.index("--idempotency-key") + 1] for a in args}), 1)

    def test_unconfirmed_send_never_reposted_after_window_or_clock_rollback(self):
        self.bind_temp()
        self.run_cli.side_effect = subprocess.TimeoutExpired(["redacted"], 120)
        card = sf.build_card("offer", {"id": "test", "nonce": "demo"})
        with patch.object(sf.time, "time", return_value=1800000000), self.assertRaises(sf.TransportError):
            self.bot.send_card(card, "old")
        for elapsed in (sf.RETRY_WINDOW_MS // 1000, 3600, 86400, -1, 10):
            with patch.object(sf.time, "time", return_value=1800000000 + elapsed):
                with self.assertRaisesRegex(sf.TransportError, "已停止自动重发"):
                    self.restart().send_card(card, "old")
        self.assertEqual(self.receipt()["attempts"], 1)
        self.assertTrue(self.receipt()["blocked"])
        self.run_cli.assert_called_once()

    def test_mismatch_and_missing_receipts(self):
        card = sf.build_card("progress", {})
        for bad in (reply(chat_id="oc_dm", message_id="om_wrong", msg_type="text"),
                    reply(chat_id="oc_other", message_id="om_card", msg_type="interactive"),
                    reply(chat_id="oc_dm", msg_type="interactive"),
                    subprocess.CompletedProcess([], 3, stdout="secret", stderr="secret"),
                    subprocess.CompletedProcess([], 0, stdout='{"ok":false,"error":"secret"}'),
                    subprocess.CompletedProcess([], 0, stdout="secret")):
            self.run_cli.return_value = bad
            with self.assertRaises(sf.TransportError) as exc:
                self.bot.send_card(card, "key")
            self.assertNotIn("secret", str(exc.exception))
        self.run_cli.side_effect = subprocess.TimeoutExpired(["secret"], 1)
        with self.assertRaises(sf.TransportError) as exc:
            self.bot.send_card(card, "key")
        self.assertNotIn("secret", str(exc.exception))

    def test_patch_checks_owner_chat_and_does_not_post_another_card(self):
        card = sf.build_card("accepted", {"title": "蜗牛的信"})
        row = dict(message_id="om_card", chat_id="oc_dm", sender={"sender_type": "app"},
                   msg_type="interactive")
        for bad in (dict(row, chat_id="oc_other"), dict(row, deleted=True), dict(row, msg_type="text"),
                    dict(row, sender={"sender_type": "user"})):
            self.run_cli.return_value = reply(messages=[bad])
            with self.assertRaises(sf.TransportError):
                self.bot.patch("om_card", card)
        self.run_cli.side_effect = [reply(messages=[row]), reply()]
        self.bot.patch("om_card", card)
        self.assertEqual(self.run_cli.call_count, 6)
        call = self.run_cli.call_args
        self.assertIn("patch", call.args[0])
        self.assertEqual(json.loads(json.loads(call.kwargs["input"])["content"]), card)

    def test_review_media_sent_as_original_local_video_with_cover(self):
        self.bind_temp()
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "deliverables-staging"
            (stage / "covers").mkdir(parents=True)
            phone = stage / "videos/mobile-feishu"
            phone.mkdir(parents=True)
            for suffix, ratio in (("44s-手机", "3x4"), ("78s-B站-手机", "16x9")):
                video = phone / f"EP03-{suffix}.mp4"
                video.write_bytes(b"reviewed video bytes")
                (stage / "covers" / f"{ratio}.jpg").write_bytes(b"cover")
                mid = f"om_video_{ratio}"
                verify = reply(messages=[dict(message_id=mid, chat_id="oc_dm", msg_type="media",
                                              sender={"sender_type": "app"})])
                self.run_cli.side_effect = [reply(chat_id="oc_dm", message_id=mid), verify, verify]
                self.assertEqual(self.bot.send_video(video, suffix), mid)
                call = self.run_cli.call_args_list[-2]
                args = call.args[0]
                self.assertEqual(call.kwargs["cwd"], stage)
                self.assertEqual(args[args.index("--video") + 1], f"./videos/mobile-feishu/{video.name}")
                self.assertEqual(args[args.index("--video-cover") + 1], f"./covers/{ratio}.jpg")
                self.assertEqual(video.read_bytes(), b"reviewed video bytes")
                self.assertEqual(self.restart().send_video(video, suffix), mid)
                self.assertIn("+messages-mget", self.run_cli.call_args.args[0])
            with video.open("ab") as f:
                f.truncate(30_000_000)
            for bad in (video, stage / "README.md", stage / "videos/hd.mp4"):
                with self.assertRaises(ValueError):
                    self.bot.send_video(bad, "ignored")
            self.assertEqual(self.run_cli.call_count, 6)

    def test_history_uses_all_pages_and_filters_only_owner_text(self):
        base = dict(chat_id="oc_dm", sender={"sender_type": "user", "id": "ou_owner"},
                    msg_type="text", message_id="om_1", content="选题：小熊", create_time="1700000000123")
        self.run_cli.side_effect = [
            reply(messages=[base, dict(base, message_id="om_old", create_time="1699999999000"),
                            dict(base, message_id="om_bot", sender={"sender_type": "bot", "id": "ou_owner"}),
                            dict(base, message_id="om_deleted", deleted=True),
                            dict(base, message_id="om_other", sender={"sender_type": "user", "id": "ou_other"}),
                            dict(base, message_id="om_image", msg_type="image"),
                            dict(base, message_id="om_group", chat_id="oc_group")],
                  has_more=True, page_token="page2"),
            reply(messages=[base, dict(base, message_id="om_2", create_time="2023-11-14T22:13:21+00:00")],
                  has_more=False, page_token="ignored")]
        events = self.bot.backfill(1700000000123)
        self.assertEqual([e["message_id"] for e in events], ["om_1", "om_2"])
        self.assertEqual(events[0]["content"], "选题：小熊")
        self.assertEqual(events[1]["create_time"], "1700000001000")
        self.assertEqual(events[1]["type"], sf.MESSAGE)
        self.assertEqual(events[0]["sender_id"], "ou_owner")
        self.assertEqual(events[0]["chat_type"], "p2p")
        args = self.run_cli.call_args.args[0]
        self.assertIn("--no-reactions", args)
        self.assertEqual(args[args.index("--page-token") + 1], "page2")
        self.assertEqual(args[args.index("--chat-id") + 1], "oc_dm")

    def test_partial_history_never_returns_success(self):
        for token in ("", "repeated"):
            self.run_cli.return_value = reply(messages=[], has_more=True, page_token=token)
            with self.assertRaises(sf.TransportError):
                self.bot.backfill(1700000000000)
        self.assertEqual(self.run_cli.call_count, 3)

    def test_local_fake_process_waits_for_ready_and_reconnects(self):
        # Execute a local Python fixture instead of lark-cli and verify the real pipe behavior.
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp) / "restart"
            program = f"""
import pathlib, sys, json
marker = pathlib.Path({str(marker)!r})
if not marker.exists():
    marker.touch()
    print("[event] ready event_key=wrong", file=sys.stderr)
    print(json.dumps(dict(type="card.action.trigger", message_id="om_before_ready")))
    sys.exit(1)
print("[event] ready event_key=card.action.trigger", file=sys.stderr)
print("malformed")
print(json.dumps(dict(type="im.message.receive_v1")))
print(json.dumps(dict(type="card.action.trigger", message_id="om_card", token="secret")))
sys.stdin.read()
"""
            self.bot._cli = [sys.executable, "-u", "-c", program]
            stop, ready, events = threading.Event(), threading.Event(), []

            def handle(event):
                events.append((event, ready.is_set()))
                stop.set()

            safeguard = threading.Timer(5, stop.set)
            safeguard.start()
            try:
                self.bot.listen(sf.ACTION, handle, stop, ready)
            finally:
                safeguard.cancel()
            self.assertEqual(events, [({"type": sf.ACTION, "message_id": "om_card"}, True)])
            self.assertFalse(ready.is_set())


if __name__ == "__main__":
    unittest.main()
