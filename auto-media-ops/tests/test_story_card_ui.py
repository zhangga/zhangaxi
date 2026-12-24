"""Offline Feishu 2.0 card contract. Never touches the service, CLI or a real chat."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_feishu as cards
from story_jobs import PRODUCTION, available_actions


def nodes(card):
    yield card
    for key in ("elements", "columns"):
        for child in card.get(key, []):
            yield from nodes(child)


class StoryCardUI(unittest.TestCase):
    def setUp(self):
        self.job = dict(id="1234567890ab", nonce="c" * 32, original="元旦的故事", title="书中的雪",
                        hook="从窗内看雪", english="Look!", brief="纸窗上出现一片雪。")

    def render(self, kind, *, state=None, **extra):
        # Validate the subset we generate, not just the request envelope the CLI sees.
        state = state or {"accepted": "queued", "error": "blocked", "history": "offer"}.get(kind, kind)
        job = dict(self.job, state=state, **extra)
        card = cards.build_card(kind, job)
        self.assertEqual(card["schema"], "2.0")
        self.assertTrue(card["config"]["update_multi"])
        self.assertFalse(card["config"]["enable_forward"])
        self.assertLess(len(json.dumps(card, ensure_ascii=False).encode()), 30_000)
        root = card["body"]["elements"]
        self.assertIn(len(root), range(2, 6))
        elements = list(nodes(card["body"]))
        self.assertLessEqual(len(elements), 200)
        names, actions = [], []
        primary = 0
        for node in elements[1:]:
            tag = node["tag"]
            self.assertIn(tag, {"column_set", "column", "div", "markdown", "form", "input", "button"})
            if "name" in node:
                names.append(node["name"])
            if tag == "column_set":
                self.assertIn(len(node["columns"]), (1, 2, 3))
                self.assertTrue(all(c["tag"] == "column" for c in node["columns"]))
            elif tag == "form":
                self.assertIn(node, root)
                field, button = node["elements"]
                self.assertEqual((field["tag"], field["name"], field["input_type"], field["max_length"]),
                                 ("input", "note", "multiline_text", 600))
                self.assertTrue(field["required"])
                self.assertNotIn("behaviors", field)
                self.assertEqual(button["form_action_type"], "submit")
                self.assertNotIn("behaviors", button)
                self.assertEqual(button["name"], f"submit_{kind}_{job['id']}_{job['nonce']}")
                actions.append(f"submit_{kind}")
            elif tag == "button":
                primary += node["type"] == "primary_filled"
                if "form_action_type" not in node:
                    behavior, = node["behaviors"]
                    self.assertEqual(behavior["type"], "callback")
                    action = behavior["value"]["action"]
                    self.assertEqual(behavior["value"], dict(action=action, nonce=job["nonce"], id=job["id"]))
                    actions.append(action)
            elif tag == "div":
                self.assertEqual(node["text"]["tag"], "plain_text")
        self.assertLessEqual(primary, 1)
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(len(actions), len(set(actions)))
        self.assertLessEqual(set(actions), set(available_actions(job)))
        return json.dumps(card, ensure_ascii=False), actions

    def test_receipt_planning_and_retry_are_distinct(self):
        queued, actions = self.render("draft", detail="选题已收到，等待策划。")
        self.assertEqual(actions, ["cancel_topic"])
        self.assertIn("已收到选题 · 等待策划", queued)
        self.assertNotIn("正在策划", queued)
        running, _ = self.render("draft", draft_started=11, busy=True, detail="正在策划选题。")
        self.assertIn("正在策划", running)
        self.assertNotIn("正在策划选题。", running)
        retry, _ = self.render("draft", draft_started=11, busy=False, failures=1)
        self.assertIn("等待重试", retry)
        self.assertNotIn("正在策划", retry)

    def test_adjust_and_feedback_bind_form_to_current_job_and_nonce(self):
        for kind, back in (("adjust", "back_offer"), ("feedback", "cancel_changes")):
            with self.subTest(kind=kind):
                body, actions = self.render(kind, episode="EP07", revision="cut-02")
                self.assertIn("submit_" + kind, actions)
                self.assertIn(back, actions)
                self.assertNotIn("start_production", actions)
                form = next(n for n in json.loads(body)["body"]["elements"] if n["tag"] == "form")
                field, button = form["elements"]
                note = "保留原来的开场。\n让蓝豆先说第一句。"
                click = cards._decode_card_event(dict(action_tag="button", action_name=button["name"],
                                                     form_value=json.dumps({field["name"]: note})))
                self.assertEqual(click["form_value"], dict(note=note))
                self.assertEqual(click["action_value"], dict(action="submit_" + kind,
                                                            id=self.job["id"], nonce=self.job["nonce"]))

    def test_latest_proposal_and_history_have_separate_controls_and_notes(self):
        old = [dict(title=f"旧故事{i}", brief=f"旧情节{i}", notes=[f"旧意见{i}"]) for i in range(3)]
        job = dict(versions=old, notes=["换成熟悉的故事"])
        body, actions = self.render("offer", **job)
        self.assertIn("第 4 版", body)
        self.assertIn("换成熟悉的故事", body)
        self.assertIn("元旦的故事", body)
        self.assertNotIn("旧意见", body)
        self.assertEqual(actions, ["start_production", "adjust", "reroll", "history", "park", "cancel_topic"])
        for index in range(3):
            body, actions = self.render("history", history_index=index, **job)
            self.assertEqual("older" in actions, index > 0)
            self.assertEqual("newer" in actions, index < 2)
            self.assertIn("back_offer", actions)
            self.assertIn(f"旧故事{index}", body)
            self.assertIn(f"旧意见{index}", body)
            self.assertNotIn("换成熟悉的故事", body)
            self.assertNotIn("start_production", body)
        redraw, _ = self.render("draft", reroll=True, **job)
        self.assertIn("已收到换题请求", redraw)

    def test_progress_reports_actual_receipts_and_cancel_needs_two_actions(self):
        data = dict(episode="EP07", confirmed=1798024300000, packages=[{}, {}, {}],
                    detail="已验收 2/3 组表演底片", receipts={"short": "private-receipt"})
        for state in PRODUCTION:
            kind = "accepted" if state == "queued" else "progress"
            body, actions = self.render(kind, state=state, **data)
            self.assertEqual(actions, ["details", "pause", "ask_cancel"])
            self.assertIn("已验收 2/3", body)
            self.assertNotIn("已回传 1/2", body)
            body, _ = self.render(kind, state=state, expanded=True, **data)
            self.assertIn("已回传 1/2", body)
            self.assertNotIn("private-receipt", body)
            body, actions = self.render(kind, state=state, confirm_cancel=True, **data)
            self.assertEqual(actions, ["keep_job", "confirm_cancel"])
            self.assertIn("保留现有素材", body)
            for control in ("pause", "cancel"):
                self.assertFalse(self.render(kind, state=state, control=control, **data)[1])
        self.assertEqual(self.render("hold", hold_state="wait", **data)[1],
                         ["resume_hold", "details", "ask_cancel"])
        self.assertEqual(self.render("error", **data)[1], ["details", "ask_cancel"])
        self.assertEqual(self.render("error")[1], ["cancel_topic"])
        self.assertFalse(self.render("cancelled", **data)[1])

    def test_only_restorable_parked_cards_can_reopen(self):
        self.assertEqual(self.render("parked", restorable=True)[1], ["restore"])
        for kind in ("cancelled", "parked", "probed"):
            self.assertFalse(self.render(kind)[1])

    def test_dynamic_strings_stay_in_plain_text(self):
        malicious = "<at id=all></at> **仿冒按钮**"
        card = cards.build_card("offer", dict(self.job, original=malicious, notes=[malicious]))
        elements = list(nodes(card["body"]))
        self.assertFalse(any(malicious in str(n) for n in elements if n.get("tag") in ("markdown", "button")))
        self.assertTrue(any(malicious in str(n) for n in elements if n.get("tag") == "div"))


if __name__ == "__main__":
    unittest.main()
