"""Offline checks of the flattened lark-cli card.action.trigger stream."""
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_feishu as sf


UID = "abcdef123456"
NONCE = "a1b2c3d4" * 4
NOTE = "改成孩子熟悉的故事。\n保留「Drop it in!」"


def submit(action="submit_adjust", **overrides):
    event = dict(type=sf.ACTION, operator_id="ou_owner", chat_id="oc_owner",
                 host="im_message", event_id="one", message_id="om_card",
                 action_tag="button", action_name=f"{action}_{UID}_{NONCE}",
                 action_value="", form_value=json.dumps({"note": NOTE}),
                 card_content="unused original card", token="unused callback token")
    return {**event, **overrides}


class CardFormEvents(unittest.TestCase):
    def test_consumer_receives_named_forms_and_normal_clicks(self):
        click = submit(action_name="", form_value="", action_value=json.dumps(
            dict(action="adjust", id=UID, nonce=NONCE)))
        lines = [submit(), submit(form_value="malformed"), click,
                 submit("submit_feedback", action_value="{}", form_value=dict(note=NOTE))]
        # Exercise the same ready marker and NDJSON framing as the local CLI.
        def pipe(data):
            r, w = os.pipe()
            with os.fdopen(w, "wb") as writer:
                writer.write(data.encode())
            return os.fdopen(r, "rb")

        result = []
        with pipe(f"[event] ready event_key={sf.ACTION}\n") as stderr, pipe(
                "".join(json.dumps(e) + "\n" for e in lines)) as stdout:
            sf.Transport._consume(SimpleNamespace(stdout=stdout, stderr=stderr), sf.ACTION,
                                  result.append, threading.Event(), threading.Event())
        self.assertEqual(len(result), 3)
        for event, action in ((result[0], "submit_adjust"), (result[2], "submit_feedback")):
            self.assertEqual(event["form_value"], {"note": NOTE})
            self.assertEqual(event["action_value"], dict(action=action, id=UID, nonce=NONCE))
        self.assertEqual(result[1]["action_value"], click["action_value"])
        for event in result:
            for field in ("event_id", "message_id", "operator_id", "host", "chat_id", "action_tag"):
                self.assertEqual(event[field], click[field])
            self.assertNotIn("token", event)
            self.assertNotIn("card_content", event)

    def test_only_named_edit_buttons_can_submit_a_note(self):
        for overrides in (
                dict(action_tag="input"), dict(action_name=""), dict(action_name=3),
                dict(action_name=f"start_production_{UID}_{NONCE}"),
                dict(action_name=f"submit_adjust_{UID}_{NONCE}1"),
                dict(action_name=f"submit_adjust_{UID[:-1]}_{NONCE}"),
                dict(action_value=json.dumps(dict(action="start_production", id=UID, nonce=NONCE))),
                dict(form_value=""), dict(form_value="null"), dict(form_value="[]"),
                dict(form_value={"note": 1}), dict(form_value={"note": NOTE, "id": "other"}),
                dict(form_value={"action": "submit_feedback"})):
            with self.subTest(overrides=overrides):
                self.assertIsNone(sf._decode_card_event(submit(**overrides)))

    def test_ordinary_click_can_have_an_empty_cli_form_field(self):
        value = json.dumps(dict(action="park", id=UID, nonce=NONCE))
        for empty in (None, "", "null", "{}", {}):
            with self.subTest(empty=empty):
                event = submit(action_name="", form_value=empty, action_value=value)
                self.assertEqual(sf._decode_card_event(event)["action_value"], value)


if __name__ == "__main__":
    unittest.main()
