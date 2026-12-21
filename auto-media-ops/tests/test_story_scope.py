"""Test channel boundaries, ledger guardrails, and ops_browser platform checks."""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "dashboard"))
sys.path.insert(0, str(OPS / "scripts"))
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

    def test_ledger_rejects_trials_unapproved_and_fixes_metrics_and_windows(self):
        now = datetime(2026, 12, 21, 12, 0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger_csv = root / "ledger.csv"
            content_dir = root / "content"
            queue_dir = root / "queue"
            published_jsonl = root / "published_topics.jsonl"

            # Local trial episode + unapproved queue job
            trial_ep = content_dir / "2026-12-20" / "ep01-trial"
            trial_ep.mkdir(parents=True)
            (trial_ep / "episode_script.json").write_text(
                json.dumps({**server.STORY, "slug": "ep01-trial", "review_only": True, "lane": "trial"}),
                encoding="utf-8",
            )
            pending_job = queue_dir / "jobs" / "ep02-unapproved"
            pending_job.mkdir(parents=True)
            (pending_job / "episode_script.json").write_text(
                json.dumps({**server.STORY, "slug": "ep02-unapproved", "review_only": False, "lane": "production"}),
                encoding="utf-8",
            )
            (pending_job / "status.json").write_text(json.dumps({"state": "done"}), encoding="utf-8")

            approved_job = queue_dir / "jobs" / "ep02-released"
            approved_job.mkdir(parents=True)
            (approved_job / "episode_script.json").write_text(
                json.dumps({**server.STORY, "slug": "ep02-released", "review_only": False, "lane": "production"}),
                encoding="utf-8",
            )
            (approved_job / "status.json").write_text(json.dumps({"state": "approved"}), encoding="utf-8")

            base_rec = {
                **server.STORY,
                "date": "2026-12-20",
                "platform": "douyin",
                "slug": "ep02-released",
                "title": "乌鸦喝水",
                "published_at": "2026-12-20 19:30",
            }
            with patch.multiple(
                ledger,
                LEDGER_PATH=ledger_csv,
                CONTENT_DIR=content_dir,
                RENDER_QUEUE_WT=queue_dir,
                PUBLISHED_JSONL=published_jsonl,
            ):
                # Rejects explicit review_only / lane=trial / local trial / queue state=done / missing published_at
                for bad in (
                    {**base_rec, "review_only": True},
                    {**base_rec, "lane": "trial"},
                    {**base_rec, "slug": "ep01-trial"},
                    {**base_rec, "slug": "ep02-unapproved"},
                    {**base_rec, "published_at": ""},
                ):
                    with self.assertRaises(ValueError):
                        ledger.validate_and_append(bad, now_dt=now)

                # Accepts confirmed approved publication
                out = ledger.validate_and_append(base_rec, now_dt=now)
                self.assertEqual(out["slug"], "ep02-released")
                self.assertEqual(len(ledger.reporting_rows(ledger.STORY_NICHE)), 1)

            # Published flag requires confirmed published_at (not views="0"); net_followers uses latest value
            raw_rows = [
                {**server.STORY, "platform": "kuaishou", "slug": "handoff-only", "published_at": "", "views": "0", "checkpoint": "initial"},
                {**server.STORY, "platform": "douyin", "slug": "ep-live", "published_at": "2026-12-18 17:00", "checkpoint": "24h", "views": "120", "net_followers": "5"},
                {**server.STORY, "platform": "douyin", "slug": "ep-live", "published_at": "2026-12-18 17:00", "checkpoint": "72h", "views": "180", "net_followers": "2"},
            ]
            latest = ledger.latest_by_post(raw_rows, now_dt=now)
            self.assertFalse(latest[("handoff-only", "kuaishou")]["published"])
            self.assertTrue(latest[("ep-live", "douyin")]["published"])
            self.assertEqual(latest[("ep-live", "douyin")]["row"]["net_followers"], "2")

            # Unified checkpoint window: 67h is 72h in BOTH due_snapshots and classify_checkpoint
            pub_67h = (now - timedelta(hours=67)).strftime("%Y-%m-%d %H:%M")
            pub_24h = (now - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M")
            win_rows = [
                {**server.STORY, "platform": "douyin", "slug": "age-67h", "published_at": pub_67h, "checkpoint": "initial", "views": ""},
                {**server.STORY, "platform": "douyin", "slug": "initial-10-views", "published_at": pub_24h, "checkpoint": "initial", "views": "10"},
            ]
            due = ledger.due_snapshots(win_rows, now)
            by_slug = {d["slug"]: d["due_checkpoint"] for d in due}
            self.assertEqual(by_slug["age-67h"], "72h")
            self.assertEqual(ledger.classify_checkpoint(pub_67h, now_dt=now), "72h")
            self.assertEqual(by_slug["initial-10-views"], "24h")

    def test_ops_browser_enforces_platforms_yaml_and_serial_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir = root / "bin"
            bin_dir.mkdir()
            log_file = root / "calls.log"
            mock_bin = bin_dir / "agent-browser"
            mock_bin.write_text(
                f"#!/usr/bin/env bash\n"
                f"echo \"$*\" >> \"{log_file}\"\n"
                f"if [[ \"$1\" == \"session\" && \"$2\" == \"list\" ]]; then exit 0; fi\n"
                f"exit 0\n",
                encoding="utf-8",
            )
            mock_bin.chmod(mock_bin.stat().st_mode | stat.S_IXUSR)

            env = {
                **os.environ,
                "PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
                "OPS_BROWSER_PROFILE": str(root / "profile"),
                "OPS_BROWSER_INTERVAL_SEC": "0",
                "OPS_PLATFORMS_YAML": str(OPS / "config" / "platforms.yaml"),
            }
            script = str(OPS / "scripts" / "ops_browser.sh")

            # Blocked platforms and URLs must fail BEFORE calling agent-browser
            for blocked_args in (
                ["login", "kuaishou"],
                ["login", "bilibili"],
                ["login", "wechat"],
                ["login", "portal"],
                ["open", "https://cp.kuaishou.com/article/publish/video"],
                ["open", "https://member.bilibili.com/platform/upload/video/frame"],
                ["open", "https://mp.weixin.qq.com"],
                ["tab", "new", "https://creator.xiaohongshu.com"],
            ):
                res = subprocess.run(["bash", script, *blocked_args], env=env, capture_output=True, text=True)
                self.assertNotEqual(res.returncode, 0, f"Expected block for {blocked_args}")
            self.assertFalse(log_file.exists(), "Mock agent-browser should not have been called for blocked targets")

            # login video and login all must ONLY open douyin + shipinhao (no bilibili / paused / kuaishou)
            for group in ("video", "all"):
                if log_file.exists():
                    log_file.unlink()
                res = subprocess.run(["bash", script, "login", group], env=env, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                logged = log_file.read_text(encoding="utf-8")
                self.assertIn("https://creator.douyin.com", logged)
                self.assertIn("https://channels.weixin.qq.com", logged)
                for forbidden in ("bilibili", "kuaishou", "xiaohongshu", "mp.weixin.qq.com", "zhihu", "toutiao", "baijiahao"):
                    self.assertNotIn(forbidden, logged)

            # Cross-platform serial interval is enforced when switching douyin -> shipinhao
            env_timed = {**env, "OPS_BROWSER_INTERVAL_SEC": "0.35"}
            t0 = time.monotonic()
            r1 = subprocess.run(["bash", script, "open", "https://creator.douyin.com"], env=env_timed, capture_output=True, text=True)
            r2 = subprocess.run(["bash", script, "open", "https://channels.weixin.qq.com"], env=env_timed, capture_output=True, text=True)
            elapsed = time.monotonic() - t0
            self.assertEqual(r1.returncode, 0, r1.stderr)
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertGreaterEqual(elapsed, 0.30)


if __name__ == "__main__":
    unittest.main()
