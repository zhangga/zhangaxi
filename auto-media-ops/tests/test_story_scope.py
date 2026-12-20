"""Test the channel boundary without writing to the real pool, queue or ledger."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "dashboard"))
import server
import ledger
from render_queue import is_current_episode


class StoryScope(unittest.TestCase):
    def test_story_pool_and_review_are_separate_from_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pool = root / "pool.jsonl"
            old = dict(id="old", title="Archived", niche_id="life_ai", column_id="life_ai_hot", status="open")
            trial = dict(server.STORY, id="trial", slug="trial", title="Trial", review_only=True)
            pool.write_text(json.dumps(old) + "\n" + json.dumps(trial) + "\n")
            for report in (dict(old, slug="old"), trial):
                job = root / "queue/jobs" / report["slug"]
                job.mkdir(parents=True)
                (job / "episode_script.json").write_text(json.dumps(report))
                (job / "status.json").write_text('{"state":"done"}')
            with patch.multiple(server, TOPIC_POOL_JSONL=pool, CONTENT_DIR=root / "content",
                                RENDER_QUEUE_WT=root / "queue", PUBLISHED_JSONL=root / "published",
                                MANUAL_PUBLISHED_JSONL=root / "manual", METRICS_CSV=root / "ledger.csv",
                                SPARKS_MD=root / "sparks.md"):
                for blocked in (old, trial):
                    with self.assertRaises(ValueError):
                        server.add_topic_pool_item(blocked)
                    with self.assertRaises(ValueError):
                        server.promote_pool_to_spark(blocked["id"])
                item = server.add_topic_pool_item({"title": "A story"})["item"]
                self.assertTrue(is_current_episode(item))
                data = server.build_overview_payload()
                self.assertEqual([x["id"] for x in data["topic_pool"]], [item["id"]])
                self.assertEqual([x["slug"] for x in data["review"]], ["trial"])
                self.assertFalse(data["draft_queue"] or data["matrix"])
                with self.assertRaises(ValueError):
                    server.mark_draft_published("trial", "douyin")
                self.assertEqual(json.loads(pool.read_text().splitlines()[0]), old)

    def test_measurements_do_not_create_tasks_for_archived_topics(self):
        now = datetime(2026, 12, 21)
        def row(slug, hours, **kwargs):
            return {**server.STORY, "platform": "douyin", "slug": slug,
                    "published_at": (now - timedelta(hours=hours)).isoformat(), **kwargs}

        rows = [row("first", 21), row("second", 75), row("final", 164), row("expired", 260),
                row("scheduled", -4), row("restricted", 70, notes="仅自己可见"),
                row("measured", 70), row("measured", 70, checkpoint="72h", views="0"),
                row("other", 75, column_id="kids_why"), row("history", 80, niche_id="life_ai")]
        with patch.object(ledger, "load_rows", return_value=rows):
            due = ledger.due_snapshots(ledger.reporting_rows(ledger.STORY_NICHE), now)
            self.assertEqual([(d["slug"], d["due_checkpoint"]) for d in due],
                             [("first", "24h"), ("second", "72h"), ("final", "7d")])
            self.assertEqual(ledger.reporting_rows("life_ai"), [rows[-1]])
