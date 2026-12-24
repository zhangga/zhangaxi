"""Dashboard reads isolated files only. No HTTP service, worktree or ledger writes."""
from __future__ import annotations

import csv
import datetime as dt
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "dashboard"))
import server


class DashboardCounts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        names = ("METRICS_CSV", "PUBLISHED_JSONL", "TOPIC_POOL_JSONL", "HEARTBEAT_JSON",
                 "NOTIFY_LOG_JSONL", "RESOLVED_ACTIONS_JSONL", "MANUAL_PUBLISHED_JSONL",
                 "SPARKS_MD", "SERIES_MD", "PLATFORMS_YAML", "BRAND_YAML", "CONTENT_DIR",
                 "DELIVERABLES_HUB", "RENDER_QUEUE_WT")
        paths = patch.multiple(server, **{k: self.root / k for k in names})
        paths.start()
        self.addCleanup(paths.stop)
        clock = patch.object(server, "now_local", return_value=dt.datetime.fromisoformat("2026-12-25T12:00+08:00"))
        clock.start()
        self.addCleanup(clock.stop)
        self.base = dict(server.STORY, date="2026-12-20", platform="douyin", checkpoint="24h",
                         published_at="2026-12-20 09:00", views="120", likes="3", slug="book")
        server.HEARTBEAT_JSON.write_text(json.dumps({"accounts": {
            "douyin": {"status": "active"}, "shipinhao": {"status": "active", "followers": 8},
        }}))

    def ledger(self, *updates):
        rows = [dict(self.base, **u) for u in updates]
        with server.METRICS_CSV.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=sorted(set().union(*(r.keys() for r in rows))))
            writer.writeheader()
            writer.writerows(rows)

    def read(self):
        def snapshot():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        before = snapshot()
        data = server.build_overview_payload()
        self.assertEqual(snapshot(), before)
        return data

    def test_no_publication_from_schedule_review_or_unconfirmed_metrics(self):
        self.ledger(dict(slug="draft", published_at="", notes="draft"),
                    dict(slug="handoff", published_at="", publish_mode="feishu_mobile_handoff"),
                    dict(slug="scheduled", published_at="2027-01-01"),
                    dict(slug="restricted", notes="仅自己可见", avg_read_or_watch="完播率 22%"),
                    dict(slug="trial", notes="review_only:true"),
                    dict(slug="trial2", lane="trial"), dict(slug="other", column_id="not_story"))
        data = self.read()
        status = {m["slug"]: m["platforms"]["douyin"]["status"] for m in data["matrix"]}
        self.assertEqual(status, {"draft": "draft", "handoff": "handoff",
                                  "scheduled": "skipped", "restricted": "restricted"})
        for k in ("published_topics", "published_posts", "measured_posts", "total_views", "total_engagement"):
            self.assertEqual(data["summary"][k], 0)
        self.assertFalse(data["analytics"]["top_pieces"] or data["analytics"]["video_retention"])
        self.assertEqual(data["analytics"]["daily_series"][0]["views"], 0)
        self.assertIsNone(data["heartbeat"]["accounts"][0]["stats"]["avg_views"])

    def test_cumulative_snapshots_not_double_counted_and_unknown_is_not_zero(self):
        self.ledger({}, dict(checkpoint="72h", views="150", likes="9", impressions="350"),
                    dict(checkpoint="72h", views="150", likes="9"),
                    dict(checkpoint="7d", views="", likes=""),
                    dict(checkpoint="7d", views="999", likes="99", published_at="2027-01-01"),
                    dict(platform="shipinhao", views="0", likes="0"),
                    dict(slug="early", checkpoint="initial", views="10", likes="1"),
                    dict(slug="unknown", views="", likes=""),
                    dict(slug="unpublished", published_at="", views="777"))
        data = self.read()
        by_slug = {m["slug"]: m for m in data["matrix"]}
        self.assertEqual(data["summary"]["published_topics"], 3)
        self.assertEqual(data["summary"]["published_posts"], 4)
        self.assertEqual(data["summary"]["measured_posts"], 3)
        self.assertEqual(data["summary"]["total_views"], 160)
        self.assertEqual(data["summary"]["total_engagement"], 10)
        self.assertEqual(data["analytics"]["daily_series"][0]["views"], 160)
        self.assertEqual(len(data["analytics"]["top_pieces"]), 3)
        growth, = data["analytics"]["checkpoint_growth"]
        self.assertEqual(growth["delta"], 30)
        book = by_slug["book"]["platforms"]
        self.assertEqual(book["douyin"]["latest_checkpoint"], "72h")
        self.assertNotIn("ctr_pct", book["douyin"]["parsed_metrics"])
        self.assertTrue(book["shipinhao"]["has_metrics"])
        unknown = by_slug["unknown"]["platforms"]["douyin"]
        self.assertFalse(unknown["has_metrics"])
        self.assertIsNone(unknown["views"])
        dy, wx = data["heartbeat"]["accounts"]
        self.assertEqual(dy["stats"]["avg_views"], 80)
        self.assertEqual(wx["stats"]["avg_views"], 0)

    def test_manual_record_requires_actual_timestamp_one_per_post(self):
        self.ledger(dict(published_at="", publish_mode="feishu_mobile_handoff"))
        manual = dict(server.STORY, platform="douyin", published_at="2026-12-21 09:30", slug="book")
        records = [manual, manual, dict(manual, slug="record-only", platform="shipinhao"),
                   dict(manual, slug="no-date", published_at="", ts="2026-12-22 09:30"),
                   dict(manual, slug="future", published_at="2026-12-29"),
                   dict(manual, slug="trial", review_only=True), dict(manual, slug="other", platform="other")]
        server.MANUAL_PUBLISHED_JSONL.write_text("".join(json.dumps(r) + "\n" for r in records))
        data = self.read()
        self.assertEqual(data["summary"]["published_posts"], 2)
        self.assertEqual(data["summary"]["total_views"], 120)
        self.assertEqual({m["slug"] for m in data["matrix"]}, {"book", "record-only"})
        self.assertFalse(data["draft_queue"])
        self.assertEqual([a["stats"]["published"] for a in data["heartbeat"]["accounts"]], [1, 1])

    def test_no_fabricated_follower_snapshot_today(self):
        self.ledger(dict(total_followers=42, notes="后台速录快照(2026-12-23 14:30)"))
        data = self.read()
        point, = data["analytics"]["follower_timeline"]
        self.assertEqual((point["date"], point["total"]), ("2026-12-23", 42))
        self.assertEqual(data["matrix"][0]["platforms"]["douyin"]["checkpoints"][0]["snapshot_date"],
                         "2026-12-23")

    def test_reused_episode_number_and_legacy_trial_playback(self):
        day = "2026-12-21"
        for slug in ("dumpling", "santa", "santa-v2", "trial"):
            ep = server.CONTENT_DIR / day / slug
            mobile = ep / "video/review/solstice/feishu-test/mobile"
            mobile.mkdir(parents=True)
            (mobile / "old cut.mp4").write_bytes(b"review")
            report = dict(server.STORY, slug=slug, episode="EP02", review_only=slug == "trial")
            (ep / "episode_script.json").write_text(json.dumps(report))
            if slug == "trial":
                job = server.RENDER_QUEUE_WT / "jobs" / slug
                job.mkdir(parents=True)
                (job / "episode_script.json").write_text(json.dumps(report))
                (job / "status.json").write_text('{"state":"done"}')
        self.ledger(dict(slug="trial"))
        data = self.read()
        self.assertEqual(sorted(r["slug"] for r in data["review"]), ["dumpling", "santa-v2", "trial"])
        self.assertFalse(data["matrix"])
        kit = server.get_content_kit(day, "dumpling")
        self.assertIn("/feishu-test/mobile/old%20cut.mp4", kit["videos"][0]["url"])
        self.assertFalse(kit["release_ready"] or kit["deliverables_dir"])

    def test_structured_human_action_resolve_and_restore_roundtrip(self):
        act = {
            "platform": "shipinhao",
            "type": "needs_human_login",
            "detail": "视频号助手掉登，请重新扫码登录",
            "updated_at": "2026-12-24T21:23:00+08:00",
        }
        hb = json.loads(server.HEARTBEAT_JSON.read_text())
        hb["pending_human_actions"] = [act, "纯文本提醒"]
        server.HEARTBEAT_JSON.write_text(json.dumps(hb, ensure_ascii=False))

        resolved = server.resolve_human_action(0, act["detail"])["resolved"]
        self.assertEqual(resolved["text"], act["detail"])
        self.assertEqual(resolved["raw"], act)
        data = self.read()
        self.assertEqual(data["heartbeat"]["pending_human_actions"], ["纯文本提醒"])
        self.assertEqual(data["heartbeat"]["resolved_actions"][0]["text"], act["detail"])

        server.restore_human_action(resolved["ts"], resolved["text"])
        data2 = self.read()
        self.assertEqual(data2["heartbeat"]["pending_human_actions"][0], act)
        self.assertEqual(data2["heartbeat"]["resolved_actions"], [])


if __name__ == "__main__":
    unittest.main()
