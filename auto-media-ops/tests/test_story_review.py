"""Exercise the creative review card with local fixtures and a stubbed media probe."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import story_review as sr
import deliverables


SOLSTICE = [9.5, 9.3, 9.2, 7.2, 7.8, 7.5, 9.1, 7.2, 7.8, 7.5]
SANTA = [9, 9, 8.8, 9, 9.1, 8.8, 8.3, 9.5, 9, 9.2]


class StoryReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.ep = self.root / "content/2026-12-21/test-story"
        self.rev = self.ep / "video/review/cut-01"
        self.record = self.rev / "creative-review.json"
        self.stage = self.rev / "deliverables-staging"
        for seconds, label, phone in [(78, "B站", "B站-手机"), (44, "抖音快手视频号", "手机")]:
            key = f"EP03-{seconds}s"
            for name in [f"videos/{key}-{label}-高清.mp4", f"videos/mobile-feishu/{key}-{phone}.mp4"]:
                path = self.stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(name.encode())
            srt = self.stage / "subtitles" / f"{key}.srt"
            srt.parent.mkdir(exist_ok=True)
            srt.write_text("1\n00:00:00,100 --> 00:00:02,000\nA reindeer!\n小驯鹿！\n", encoding="utf-8")

        def probe(path):
            return dict(duration=44.0 if "44s" in path.name else 78.0, width=1080, height=1920, fps=60)

        stub = patch.object(sr, "inspect_media", side_effect=probe)
        stub.start()
        self.addCleanup(stub.stop)
        sr.prepare(self.rev)
        self.card = json.loads(self.record.read_text(encoding="utf-8"))
        self.card["checks"] = {k: f"{k}已对比逐帧画面和解码音轨" for k in self.card["checks"]}
        self.cuts = list(self.card["cuts"].values())
        for cut in self.cuts:
            cut["risk"] = "字幕挡住驯鹿落地的前蹄"
            cut["change"] = "首句移到上方，复核了落地帧"
            for i, key in enumerate(cut["scores"]):
                cut["scores"][key] = [9.5, i + 0.5, f"第 {i + 1} 镜动作可见，字幕未挡住前蹄"]

    def save(self):
        self.record.write_text(json.dumps(self.card, ensure_ascii=False), encoding="utf-8")

    def test_historical_scores(self):
        for cut, scores in zip(self.cuts, [SOLSTICE, SANTA]):
            self.assertEqual(len(cut["scores"]), 10)
            for entry, score in zip(cut["scores"].values(), scores):
                entry[0] = score
        self.save()
        results = sr.check(self.rev)
        self.assertEqual([(r["total"], r["target"]) for r in results], [(8.2, False), (9.0, True)])
        with self.assertRaises(ValueError):
            sr.check(self.rev, handoff=True)
        self.card["stop_reason"] = "两次返修均损伤了开场节奏，保留得分更高的版本供审看"
        self.save()
        self.assertEqual(sr.check(self.rev, handoff=True), results)

    def test_half_up_and_regression_despite_passing_average(self):
        self.save()
        previous = sr.check(self.rev)
        for key, entry in self.cuts[0]["scores"].items():
            entry[0] = 8.5 if key == "故事节奏" else 9
        self.save()
        row = sr.compare(sr.check(self.rev), previous)[0]
        self.assertEqual((row["total"], row["target"]), (9.0, True))
        self.assertIn("故事节奏", row["regressions"])
        self.assertEqual(row["delta"]["故事节奏"], -1)

    def test_average_cannot_hide_a_weak_dimension(self):
        entries = list(self.cuts[0]["scores"].values())
        for i, entry in enumerate(entries):
            with self.subTest(index=i):
                entry[0] = 8.4 if i in (0, 3, 5, 7, 8) else 7.9
                self.save()
                result = sr.check(self.rev)[0]
                self.assertGreater(result["total"], 9)
                self.assertFalse(result["target"])
                entry[0] = 9.5

    def test_incomplete_review(self):
        with self.assertRaises(ValueError):
            sr.check(self.rev)
        self.card["checks"][next(iter(self.card["checks"]))] = "   "
        self.save()
        with self.assertRaises(ValueError):
            sr.check(self.rev)

    def test_blocker_overrides_stop_reason(self):
        self.card.update(blockers=["手机端 14 秒出现闪白"], stop_reason="受渲染时间限制")
        self.save()
        with self.assertRaises(ValueError):
            sr.check(self.rev, handoff=True)

    def test_decode_error_prevents_card_creation(self):
        self.record.unlink()
        with patch.object(sr, "inspect_media", side_effect=ValueError("decode failed")):
            with self.assertRaisesRegex(ValueError, "decode failed"):
                sr.prepare(self.rev)
        self.assertFalse(self.record.exists())

    def test_invalid_evidence(self):
        scores = self.cuts[0]["scores"]
        for entry in ([float("nan"), 1, "落地"], [9, -1, "转头"], [9, 3.1, "回头"], [9, 1, "  "]):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                scores[next(iter(scores))] = entry
                self.save()
                sr.check(self.rev)
        entries = list(scores.values())
        entries[0][:] = [9, 0, "跃出书页"]
        entries[-1][1] = 44.0
        self.save()
        with self.assertRaises(ValueError):
            sr.check(self.rev)

    def test_modified_or_missing_delivery_invalidates_review(self):
        self.save()
        for path in self.stage.rglob("*"):
            if not path.is_file():
                continue
            original = path.read_bytes()
            path.write_bytes(b"x" * len(original))
            with self.subTest(changed=path.name), self.assertRaises(ValueError):
                sr.check(self.rev)
            path.unlink()
            with self.subTest(missing=path.name), self.assertRaises(ValueError):
                sr.check(self.rev)
            path.write_bytes(original)

    def test_prepare_preserves_previous_review(self):
        self.save()
        original = self.record.read_bytes()
        with self.assertRaises(ValueError):
            sr.prepare(self.rev)
        self.assertEqual(self.record.read_bytes(), original)

    def test_incomplete_pair_fails_before_scoring(self):
        self.record.unlink()
        next((self.stage / "subtitles").glob("*.srt")).unlink()
        with self.assertRaisesRegex(ValueError, "字幕"):
            sr.prepare(self.rev)
        self.assertFalse(self.record.exists())

    def test_duration_cannot_push_a_timestamp_past_the_actual_cut(self):
        self.cuts[0]["duration"] = 1234
        self.cuts[0]["scores"]["儿童参与感"][1] = 1000
        self.save()
        with self.assertRaisesRegex(ValueError, "时长"):
            sr.check(self.rev)

    def test_organize_rechecks_baseline_before_moving_the_review_shortcut(self):
        self.save()
        report = json.loads((Path(__file__).parents[1] / "templates/episode_script.json").read_text())
        report.update(slug=self.ep.name, episode="EP03")
        (self.ep / "episode_script.json").write_text(json.dumps(report))
        for name in ("README.md", "发布文案-分块复制.md", "covers/3x4.png", "covers/4x3.png",
                     "covers/16x9.png", "copy/抖音.txt", "copy/快手.txt", "copy/视频号.txt", "copy/B站.txt"):
            p = self.stage / name
            p.parent.mkdir(exist_ok=True)
            p.write_bytes(b"fixture")

        def organize(rev):
            return deliverables.organize_episode(
                self.ep, rev.name, content_dir=self.root / "content", desktop=self.root / "Desktop",
                hub_dir=self.root / "deliverables")

        link = organize(self.rev)
        new = self.rev.with_name("cut-02")
        stage = shutil.copytree(self.stage, new / self.stage.name)
        with self.assertRaisesRegex(ValueError, "完全相同"):
            sr.prepare(new, self.rev)
        next((stage / "videos").glob("*44s*.mp4")).write_bytes(b"new cut")
        path = sr.prepare(new, self.rev)
        card = json.loads(path.read_text())
        card.update(cuts=self.card["cuts"], checks=self.card["checks"])
        card["cuts"][next(iter(card["cuts"]))]["scores"]["情感共鸣"][0] = 8
        path.write_text(json.dumps(card))
        row = sr.check(new)[0]
        self.assertTrue(row["target"])
        self.assertEqual(row["regressions"], ["综合分"])
        with self.assertRaisesRegex(ValueError, "退步"):
            organize(new)
        self.assertTrue(link.samefile(self.stage))
        card["stop_reason"] = "本人指定对比第二版，情感共鸣下降"
        path.write_text(json.dumps(card))
        self.assertTrue(organize(new).samefile(stage))
        self.assertFalse(deliverables.inspect_approval(self.ep)["episode_approved"])
        self.assertFalse((self.ep / "deliverables").exists())
