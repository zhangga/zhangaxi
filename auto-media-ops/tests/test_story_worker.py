"""Exercise owner confirmation through handoff with isolated storage and fake external tools."""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import story_codex as codex
import story_daemon as daemon
import story_jobs
import story_worker as worker


DRAFT = dict(title="月亮去哪儿了", hook="云朵蒙住蓝豆的眼睛", english="Look up!", detail="孩子帮蓝豆找月亮。")
PROBE = dict(heard=True, transcript="Look up!", detail="能听清女孩的声音。")
PARTS = [dict(file=f"{cut}-001.wav", start=0, end=216000) for cut in ("short", "long")]
AUDIT = dict(action="pass", short="2 秒蓝豆抬头", long="8 秒云朵移开", opening="共用 3 秒开场",
             interaction="15 秒开始接话", full_playback=True, full_listen=True, detail="动作清楚。",
             audio_error=False, listened=["short-001.wav|抬头说 Look up!", "long-001.wav|云朵移开时有轻响"])
SESSION = "6017f375-08c7-4cd0-a0c6-b2d1ebf53950"


def movie(action, *, names=None, revision="", detail="阶段完成"):
    return dict(action=action, packages=names or [], revision=revision, detail=detail)


class WorkerTests(unittest.TestCase):
    def use(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.store = story_jobs.Store(root / "service", root / "content")
        self.t = Mock(spec=["send_card", "patch", "send_video"])
        self.t.send_card.return_value = "om_offer"
        self.t.send_video.side_effect = ["om_short", "om_long"]
        self.w = worker.Worker(self.store, self.t)
        self.quiet = self.use(patch.object(worker, "quiet", return_value=False))
        self.runtime = self.use(patch.object(worker, "runtime_report",
                                             return_value={"ok": True, "missing": [], "tools": {}}))
        self.run = self.use(patch.object(codex, "run", side_effect=self.agent))
        self.use(patch.object(worker.production, "validate_project"))
        self.preflight = self.use(patch.object(worker.production, "preflight_packages"))
        self.bundle = self.use(patch.object(worker.production.deliverables, "_package_files",
                                           return_value={"covers/3x4.png": "cover-hash"}))
        self.submit = self.use(patch.object(worker.production, "submit_packages",
                                           side_effect=lambda ep, names: [dict(slug=n, revision=f"rev-{n}") for n in names]))
        self.collect = self.use(patch.object(worker.production, "collect_packages",
                                            return_value={"ready": True, "detail": "已收片"}))
        self.check = self.use(patch.object(worker.production.story_review, "check"))
        self.retime = self.use(patch.object(worker, "retime", return_value={"index": "/cache/index.json",
                                                                          "detail": "已补帧"}))
        self.caption = self.use(patch.object(worker.story_post, "captions",
                                             return_value={"short": "sequence", "long": "sequence"}))
        self.playback = self.use(patch.object(worker, "playback_evidence", side_effect=lambda rev, files:
            dict(ok=True, revision=rev.name, cuts={k: {"sha256": v} for k, v in files.items()
                                                    if Path(k).parent == Path("videos")})))
        challenge = worker.listen.Challenge(bytes(144000), ("look", "up"))
        self.prepare = self.use(patch.object(worker.listen, "prepare", return_value=(PARTS, challenge)))
        self.verify_copies = self.use(patch.object(worker.listen, "verify_copies"))
        self.finish = self.use(patch.object(worker.production, "finish"))
        self.uid = self.store.new("帮蓝豆找月亮", "om_source")["id"]
        self.first = f"xm-ep01-{self.uid}-sky"
        self.result = movie("submit", names=[self.first])
        self.opinion = AUDIT.copy()
        self.probe = PROBE.copy()

    def agent(self, role, cwd, prompt, **kwargs):
        if role == "movie":
            if not kwargs.get("session"):
                kwargs["on_session"](SESSION)
            return codex.validate(role, self.result)
        return codex.validate(role, {"audit": self.opinion, "audio_probe": self.probe, "draft": DRAFT}[role])

    @property
    def job(self):
        return self.store.get(self.uid)

    def tick(self, state):
        self.assertTrue(self.w.tick(), self.job)
        self.assertEqual(self.job["state"], state, self.job.get("detail"))
        return self.job

    def confirm(self):
        offer = self.tick("offer")
        self.assertFalse(self.w.tick())
        self.assertFalse(self.store.content.exists())
        worker.sync_card(self.store, self.t, offer)
        click = dict(type="card.action.trigger", operator_id="owner", chat_id="private", action_tag="button",
                     host="im_message", message_id=self.job["mid"], event_id="click",
                     action_value=dict(id=self.uid, nonce=offer["nonce"], action="start_production"))
        self.assertEqual(self.store.button(click, "owner", "private")["state"], "queued")
        self.ep = worker.episode_path(self.store, self.job)

    def into_wait(self):
        self.confirm()
        self.tick("create")
        self.assertEqual(self.tick("submit")["session"], SESSION)
        self.tick("wait")

    def cut(self, revision="cut-01", limited=False):
        self.result = movie("captions", revision=revision)
        self.tick("captions")
        self.tick("edit")
        stage = self.ep / "video/review" / revision / "deliverables-staging"
        videos = []
        for length in (("41.5",) if self.job["episode"] == "EP11" else ("41.5", "73")):
            prefix = f"{self.job['episode']}-{length}s"
            for name in (f"subtitles/{prefix}.srt", f"videos/{prefix}.mp4", f"videos/mobile-feishu/{prefix}.mp4"):
                path = stage / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(f"{revision}/{name}".encode())
            videos.append(path)
        self.result = movie("playback", revision=revision)
        self.tick("playback")
        self.tick("edit")
        self.result = movie("review", revision=revision)
        self.finish.return_value = dict(videos=[str(p) for p in videos], hashes=[worker.checksum(p) for p in videos],
                                        limited=limited, detail="仅供本人审看")
        self.tick("audit")
        self.assertEqual(self.run.call_args.kwargs["session"], SESSION)
        return videos

    def into_audit(self):
        self.into_wait()
        self.tick("retime")
        self.tick("edit")
        return self.cut()

    def test_ep11_one_cut_audit_receipt_and_feedback(self):
        self.use(patch.object(self.store, "_next_episode", return_value="EP11"))
        self.first = f"xm-ep11-{self.uid}-sky"
        self.result = movie("submit", names=[self.first])
        self.caption.return_value = {"short": "sequence"}
        self.prepare.return_value = (PARTS[:1], self.prepare.return_value[1])
        self.opinion.update(long="", listened=AUDIT["listened"][:1])
        short, = self.into_audit()
        self.assertNotIn("long.json", self.run.call_args.args[2])
        self.tick("verify")
        self.assertIn("只审精华版", self.run.call_args.args[2])
        self.tick("send")
        self.tick("send")
        review = self.tick("review")
        self.assertEqual(list(review["receipts"].values()), ["om_short"])
        self.t.send_video.assert_called_once()
        self.assertEqual(self.t.send_video.call_args.args[0], short)
        click = dict(type="card.action.trigger", operator_id="owner", chat_id="private", action_tag="button",
                     host="im_message", message_id=review["mid"], event_id="edit-button",
                     action_value=dict(id=self.uid, nonce=review["nonce"], action="request_changes"))
        self.assertEqual(self.store.button(click, "owner", "private")["state"], "feedback")

    def test_durable_flow_and_missing_attachment_only_after_restart(self):
        self.into_wait()
        self.collect.return_value = {"ready": False, "detail": "已收片 0/1"}
        self.assertGreater(self.tick("wait")["due"], worker.now())
        self.assertFalse(self.w.tick())
        self.store.change(self.job, due=0)
        self.collect.return_value["ready"] = True
        self.tick("retime")
        self.tick("edit")
        short, long = self.cut()
        self.tick("verify")
        self.assertEqual(self.run.call_args.args[0], "audit")
        self.assertNotIn("session", self.run.call_args.kwargs)
        self.assertNotEqual(self.run.call_args.args[1], self.ep)
        self.tick("send")
        self.quiet.return_value = True
        self.tick("send")
        self.t.send_video.assert_not_called()
        self.quiet.return_value = False
        self.store.change(self.job, due=0)
        self.t.send_video.side_effect = ["om_first", worker.TransportError("timeout"), "om_second"]
        self.assertEqual(len(self.tick("send")["receipts"]), 1)
        self.assertGreater(self.tick("send")["due"], worker.now())
        self.store = story_jobs.Store(self.store.home, self.store.content)
        self.w = worker.Worker(self.store, self.t)
        self.store.change(self.job, due=0)
        self.assertEqual(len(self.tick("send")["receipts"]), 2)
        final = self.tick("review")
        self.assertFalse(self.w.tick())
        worker.sync_card(self.store, self.t, final)
        self.t.patch.assert_called_once()
        self.t.send_card.assert_called_once()
        calls = self.t.send_video.call_args_list
        self.assertEqual([c.args[0] for c in calls], [short, long, long])
        self.assertEqual(calls[1], calls[2])
        self.submit.assert_called_once_with(self.ep, [self.first])
        self.assertFalse((self.ep / "video/release.json").exists())
        self.assertFalse((self.ep / "deliverables").exists())

    def test_movie_may_request_new_shots_but_never_resubmit(self):
        self.into_wait()
        self.tick("retime")
        self.tick("edit")
        self.assertIn("非重复", self.tick("edit")["feedback"])
        extra = self.first + "-extra"
        self.result = movie("submit", names=[extra])
        self.tick("submit")
        batches = self.tick("wait")["packages"]
        self.assertEqual([r["slug"] for r in batches], [self.first, extra])
        self.tick("retime")
        self.tick("edit")
        self.retime.assert_called_with(self.ep, batches, {})
        self.collect.assert_called_with(self.ep, batches)
        self.assertEqual([c.args[1] for c in self.submit.call_args_list], [[self.first], [extra]])

    def test_bad_local_frame_returns_to_creative_session_before_submission(self):
        self.confirm()
        self.tick("create")
        self.preflight.side_effect = [ValueError("请修复首帧"), None]
        self.assertIn("首帧", self.tick("create")["feedback"])
        self.submit.assert_not_called()
        self.tick("submit")
        self.assertIn("请修复首帧", self.run.call_args.args[2])
        self.tick("wait")
        self.submit.assert_called_once()

    def test_cover_substitution_after_verify_prevents_delivery(self):
        self.into_audit()
        self.tick("verify")
        self.tick("send")
        self.bundle.return_value = {"covers/3x4.png": "replacement"}
        self.assertIn("封面", self.tick("blocked")["detail"])
        self.t.send_video.assert_not_called()

    def test_notification_when_original_card_cannot_be_patched(self):
        self.confirm()
        self.runtime.return_value = dict(ok=False, missing=["RIFE"])
        j = self.tick("blocked")
        self.t.patch.side_effect = worker.TransportError("已撤回")
        self.t.send_card.return_value = "om_alert"
        worker.sync_card(self.store, self.t, j)
        self.assertIn("alert", self.t.send_card.call_args.args[1])
        self.assertEqual(self.job["mid"], "om_alert")
        worker.sync_card(self.store, self.t, self.job)
        self.assertEqual(self.t.send_card.call_count, 2)  # one original and one replacement

    def test_owner_feedback_is_version_bound_and_resumes_same_episode(self):
        self.into_audit()
        for state in ("verify", "send", "send", "send", "review"):
            self.tick(state)
        review = self.job
        mid = review["mid"]
        click = dict(type="card.action.trigger", operator_id="owner", chat_id="private", action_tag="button",
                     host="im_message", message_id=mid, event_id="edit-button",
                     action_value=dict(id=self.uid, nonce=review["nonce"], action="request_changes"))
        note = dict(type="im.message.receive_v1", chat_id="private", sender_id="owner", sender_type="user",
                    chat_type="p2p", message_type="text", message_id="early", create_time=str(worker.now()),
                    content="修改 EP01：开场前移半秒")
        self.assertIsNone(self.store.text(note, "owner", "private"))
        self.assertEqual(self.store.button(click, "owner", "private")["state"], "feedback")
        self.assertFalse(self.w.tick())
        self.assertIsNone(self.store.text(note, "owner", "private"))
        self.assertIsNone(self.store.text(dict(note, message_id="wrong", content="修改 EP02：加速"), "owner", "private"))
        self.assertIsNone(self.store.text(dict(note, message_id="other", sender_id="other"), "owner", "private"))
        msg = dict(note, message_id="current", create_time=str(worker.now()))
        edited = self.store.text(msg, "owner", "private")
        self.assertEqual(edited["previous"][0]["receipts"], review["receipts"])
        self.assertEqual(edited["receipts"], {})
        self.assertEqual(edited["episode"], review["episode"])
        self.assertIn("新", self.tick("edit")["feedback"])
        self.assertIn("开场前移半秒", self.run.call_args.args[2])
        self.cut("cut-02")
        self.t.send_video.side_effect = ["om_short2", "om_long2"]
        for state in ("verify", "send", "send", "send", "review"):
            self.tick(state)
        self.assertIsNone(self.store.button(dict(click, event_id="retry"), "owner", "private"))
        self.assertIsNone(self.store.text(msg, "owner", "private"))
        self.assertEqual(self.job["revision"], "cut-02")
        self.assertEqual(len(self.store.all()), 1)
        self.assertEqual(self.t.send_video.call_count, 4)
        self.submit.assert_called_once()

    def test_waiting_for_gpu_does_not_prevent_a_new_offer(self):
        self.into_wait()
        self.collect.return_value = {"ready": False, "detail": "已收片 0/1"}
        self.tick("wait")
        another = self.store.new("读一本关于春天的故事", "om_second_idea")
        self.assertTrue(self.w.tick())
        self.assertEqual(self.store.get(another["id"])["state"], "offer")
        self.assertEqual(self.job["state"], "wait")
        self.collect.assert_called_once()

    def test_wait_progress_watchdog_allows_long_active_h3_render_and_blocks_on_12h_stall(self):
        t0 = 1_800_000_000_000
        hour = 3600_000
        clock = [t0]
        with patch.object(worker, "now", side_effect=lambda: clock[0]), \
             patch.object(daemon, "now", side_effect=lambda: clock[0]):
            self.into_wait()
            # 6 hours later: render machine picks up pack 1 -> resets stall timer.
            clock[0] = t0 + 6 * hour
            self.store.change(self.job, due=0)
            self.collect.return_value = {
                "ready": False, "done": 0, "rendering": 1,
                "progress": "0/12:1:1:2026-12-24T06:00:00Z", "detail": "已收片 0/12",
            }
            j1 = self.tick("wait")
            self.assertEqual(j1["wait_progress_at"], t0 + 6 * hour)

            # 14 hours total (>12h overall), only 8h since last progress, and new shots completed -> stays in wait.
            clock[0] = t0 + 14 * hour
            self.store.change(self.job, due=0)
            self.collect.return_value = {
                "ready": False, "done": 2, "rendering": 1,
                "progress": "2/12:1:7:2026-12-24T14:00:00Z", "detail": "已收片 2/12",
            }
            j2 = self.tick("wait")
            self.assertEqual(j2["wait_progress_at"], t0 + 14 * hour)

            # 12h + 1min with zero change in progress -> blocks cleanly with stall message.
            clock[0] = t0 + 26 * hour + 60_000
            self.store.change(self.job, due=0)
            blocked = self.tick("blocked")
            self.assertEqual(blocked["resume"], "wait")
            self.assertIn("连续 12 小时无新进展", blocked["detail"])

            # Resuming resets wait_progress_at so the next check gets a fresh 12h window.
            clock[0] = t0 + 27 * hour
            resumed = daemon.resume(self.store, self.uid)
            self.assertEqual(resumed["wait_progress_at"], t0 + 27 * hour)
            clock[0] = t0 + 27 * hour + 60_000
            self.assertEqual(self.tick("wait")["state"], "wait")

    def test_submit_review_form_keeps_receipts_and_session_on_original_card(self):
        from story_feishu import _decode_card_event
        self.into_audit()
        for state in ("verify", "send", "send", "send", "review"):
            self.tick(state)
        initial = self.job
        worker.sync_card(self.store, self.t, initial)
        card = self.t.patch.call_args.args[1]
        binding = card["body"]["elements"][-1]["columns"][0]["elements"][0]["behaviors"][0]["value"]
        base = dict(type="card.action.trigger", operator_id="owner", chat_id="private", action_tag="button",
                    host="im_message", message_id=initial["mid"])
        changed = self.store.button(dict(base, action_value=binding, event_id="ask"), "owner", "private")
        worker.sync_card(self.store, self.t, changed)
        form = next(node for node in self.t.patch.call_args.args[1]["body"]["elements"] if node["tag"] == "form")
        submit = _decode_card_event(dict(base, event_id="form", action_name=form["elements"][-1]["name"],
                                         form_value=json.dumps({"note":"第十五秒留半秒"})))
        edited = self.store.button(submit, "owner", "private")
        self.assertEqual(edited["revision_request"], "第十五秒留半秒")
        self.assertEqual(edited["previous"][0]["receipts"], initial["receipts"])
        self.assertEqual(edited["session"], initial["session"])
        self.assertIsNone(self.store.button(dict(submit, event_id="again"), "owner", "private"))
        self.cut("cut-02")
        self.t.send_video.side_effect = ["om_short2", "om_long2"]
        for state in ("verify", "send", "send", "send", "review"):
            self.tick(state)
        worker.sync_card(self.store, self.t, self.job)
        self.assertEqual(self.job["mid"], initial["mid"])
        self.assertEqual(self.job["revision"], "cut-02")
        self.t.send_card.assert_called_once()
        self.submit.assert_called_once()

    def test_no_jump_from_creation_to_review_or_without_confirmation(self):
        self.confirm()
        with self.assertRaises(ValueError):
            self.w.step(dict(self.job, confirmed=None))
        self.assertFalse(self.ep.exists())
        self.tick("create")
        self.result = movie("review", revision="cut-01")
        self.assertIn("不能跳过", self.tick("create")["feedback"])
        self.assertFalse(self.job["packages"])
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_runtime_not_ready_and_no_fake_success(self):
        self.confirm()
        self.runtime.return_value = dict(ok=False, missing=["RIFE"])
        status = self.tick("blocked")
        self.assertIn("RIFE", status["detail"])
        self.assertEqual(status["resume"], "queued")
        self.assertFalse(self.ep.exists())
        self.submit.assert_not_called()

    def test_missing_image_generation_capability_preserves_project(self):
        self.confirm()
        self.tick("create")
        self.result = movie("blocked", detail="无法提供角色首帧")
        self.assertEqual(self.tick("blocked")["resume"], "create")
        self.assertTrue(self.ep.is_dir())
        self.assertFalse(self.w.tick())
        self.submit.assert_not_called()

    def test_independent_audit_must_have_listened_to_both_cuts(self):
        self.into_audit()
        self.opinion.update(full_listen=False)
        self.assertEqual(self.tick("blocked")["resume"], "audit")
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_probe_rejects_transcript_before_playback_and_retries_once_across_restart(self):
        self.into_audit()
        self.run.reset_mock()
        self.playback.reset_mock()
        self.probe.update(transcript="An unrelated phrase.", detail="private probe diagnostics")
        first = self.tick("audit")
        self.assertGreater(first["due"], worker.now())
        self.assertEqual(first["audit_retry"], 1)
        self.assertFalse(first["audit_checkpoint"]["probe"]["matched"])
        self.assertFalse(self.w.tick())
        self.store = story_jobs.Store(self.store.home, self.store.content)
        self.w = worker.Worker(self.store, self.t)
        self.store.change(self.job, due=0)
        self.probe.update(heard=False, transcript=PROBE["transcript"])
        last = self.tick("blocked")
        self.assertFalse(self.w.tick())
        self.assertEqual(last["resume"], "audit")
        self.assertEqual(len(last["audit_checkpoint"]["errors"]), 2)
        self.assertEqual([c.args[0] for c in self.run.call_args_list], ["audio_probe"] * 2)
        self.assertEqual([c.args[3] for c in self.prepare.call_args_list], [0, 1])
        self.assertIn("private probe diagnostics", str(daemon.status(self.store)))
        self.assertNotIn("private probe diagnostics", str(worker.build_card("error", last)))
        self.playback.assert_not_called()
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()
        resumed = daemon.resume(self.store, self.uid)
        self.assertEqual(resumed["audit_retry"], 0)
        self.probe.update(PROBE)
        self.tick("verify")
        self.submit.assert_called_once()

    def test_qualified_visual_checkpoint_survives_a_failed_audio_tool(self):
        self.into_audit()
        self.playback.reset_mock()
        self.opinion.update(action="blocked", full_listen=False, audio_error=True,
                            detail="private audio error", short="抽帧见蓝豆抬头", listened=[])
        with patch.object(worker.story_playback, "reusable", return_value=True):
            first = self.tick("audit")
            self.assertNotIn("private audio error", first["detail"])
            self.assertEqual(first["audit_checkpoint"]["visual"]["short"], "抽帧见蓝豆抬头")
            self.store.change(first, due=0)
            self.opinion.update(AUDIT)
            last = self.tick("verify")
        self.assertEqual(last["audit_retry"], 0)
        self.assertIn("抽帧见蓝豆抬头", self.run.call_args.args[2])
        self.assertNotIn("private audio error", self.run.call_args.args[2])
        self.assertEqual(last["audited"], last["audit_checkpoint"]["media"])
        self.playback.assert_not_called()
        self.submit.assert_called_once()
        self.t.send_video.assert_not_called()

    def test_do_not_reuse_unbound_or_changed_visual_evidence(self):
        short, _ = self.into_audit()
        self.store.change(self.job, audit=dict(AUDIT, short="未绑定旧记录", full_listen=False))
        self.opinion.update(action="blocked", full_listen=False, audio_error=True,
                            short="旧字幕中点", listened=[])
        first = self.tick("audit")
        self.assertNotIn("未绑定旧记录", self.run.call_args.args[2])
        # The review check is stubbed as if the new subtitle had a matching review card.
        next((short.parents[2] / "subtitles").glob("*.srt")).write_bytes(b"new subtitle")
        self.store.change(first, due=0)
        self.opinion.update(AUDIT)
        self.tick("verify")
        self.assertNotIn("旧字幕中点", self.run.call_args.args[2])
        self.assertIn("逐句字幕中点", self.run.call_args.args[2])

    def test_pass_flag_cannot_replace_missing_segments_or_visual_checks(self):
        self.into_audit()
        for overrides in (dict(listened=AUDIT["listened"][:1]), dict(listened=AUDIT["listened"][::-1]),
                          dict(audio_error=True), dict(full_playback=False), dict(interaction="  ")):
            with self.subTest(overrides=overrides):
                self.opinion = dict(AUDIT, **overrides)
                self.assertEqual(self.tick("blocked")["resume"], "audit")
                self.assertFalse(self.w.tick())
                daemon.resume(self.store, self.uid)
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_probe_and_audit_share_one_retry_budget(self):
        self.into_audit()
        with patch.object(worker.listen, "probe", side_effect=RuntimeError("raw tool error")):
            first = self.tick("audit")
        self.store.change(first, due=0)
        self.opinion.update(action="blocked", full_listen=False, audio_error=True, listened=[])
        last = self.tick("blocked")
        self.assertNotIn("raw tool error", str(last))
        self.assertFalse(self.w.tick())
        self.assertEqual(last["receipts"], {})

    def test_ffmpeg_failure_uses_same_single_retry_and_has_local_diagnostics(self):
        self.into_audit()
        self.prepare.side_effect = worker.subprocess.TimeoutExpired("private media path", 90)
        first = self.tick("audit")
        self.assertGreater(first["due"], worker.now())
        self.assertIn("提取混音", str(daemon.status(self.store)))
        self.store.change(first, due=0)
        last = self.tick("blocked")
        self.assertFalse(self.w.tick())
        self.assertNotIn("private media path", str(last))
        self.finish.assert_not_called()

    def test_changed_listening_copy_cannot_enter_verification(self):
        self.into_audit()
        self.verify_copies.side_effect = ValueError("听审分段内容已改变")
        self.assertIn("分段内容已改变", self.tick("blocked")["detail"])
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_changed_file_during_listening_prevents_checkpoint_and_delivery(self):
        short, _ = self.into_audit()

        def substitute(role, *args, **kwargs):
            if role == "audit":
                short.write_bytes(b"changed phone")
            return self.agent(role, *args, **kwargs)

        self.run.side_effect = substitute
        last = self.tick("blocked")
        self.assertIn("文件有变化", last["detail"])
        self.assertNotIn("visual", last["audit_checkpoint"])
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_no_playback_no_delivery(self):
        self.into_audit()
        self.playback.side_effect = ValueError("实播卡顿")
        self.assertEqual(self.tick("blocked")["resume"], "audit")
        self.finish.assert_not_called()
        self.t.send_video.assert_not_called()

    def test_early_review_without_subtitles_and_playback_returns_to_edit(self):
        self.into_wait()
        self.tick("retime")
        self.tick("edit")
        self.result = movie("review", revision="cut-01")
        self.assertIn("Remotion", self.tick("edit")["feedback"])
        self.finish.assert_not_called()

    def test_overlay_input_error_keeps_current_session_and_gpu_job(self):
        self.into_wait()
        self.tick("retime")
        self.tick("edit")
        self.result = movie("captions", revision="cut-01")
        self.tick("captions")
        self.caption.side_effect = ValueError("字幕时间轴不连续")
        self.assertIn("时间轴", self.tick("edit")["feedback"])
        self.assertEqual(self.job["session"], SESSION)
        self.submit.assert_called_once()
        self.retime.assert_called_once()

    def test_repair_requires_new_revision_then_separate_limited_review(self):
        self.into_audit()
        self.opinion.update(action="repair", detail="让孩子先说完")
        feedback = self.tick("edit")
        self.assertIn("让孩子先说完", feedback["feedback"])
        self.assertNotIn("listened", feedback["feedback"])
        self.assertEqual(feedback["audit"], self.opinion)
        self.assertEqual(daemon.status(self.store)["jobs"][0]["listening"]["observations"], len(PARTS))
        self.verify_copies.assert_called_once()
        self.assertIn("cut-01", feedback["rejected_cuts"])
        self.tick("edit")  # the same cut cannot be used again
        self.assertIn("新", self.job["feedback"])
        self.opinion.update(action="pass")
        self.cut("cut-02", limited=True)
        self.tick("verify")
        self.tick("send")
        self.tick("send")
        self.tick("send")
        self.tick("limited")
        self.finish.assert_called_once_with(self.ep, "cut-02")

    def test_invalid_review_card_requires_repair_before_audit(self):
        self.into_audit()
        self.check.side_effect = ValueError("审片证据缺失")
        self.assertIn("证据缺失", self.tick("edit")["feedback"])
        self.assertEqual(self.run.call_args.args[0], "movie")
        self.finish.assert_not_called()

    def test_changed_master_after_audit_blocks_verification(self):
        short, _ = self.into_audit()
        self.tick("verify")
        (short.parent.parent / short.name).write_bytes(b"new HD")
        self.assertEqual(self.tick("blocked")["resume"], "verify")
        self.finish.assert_not_called()

    def test_changed_mobile_after_verification_is_never_sent(self):
        _, long = self.into_audit()
        self.tick("verify")
        self.tick("send")
        long.write_bytes(b"changed after verification")
        self.assertEqual(self.tick("blocked")["resume"], "send")
        self.t.send_video.assert_not_called()

    def test_structure_is_strict_and_no_publish_action_exists(self):
        for role, item in [("draft", DRAFT), ("movie", self.result), ("audio_probe", PROBE), ("audit", AUDIT)]:
            schema = codex.schema(role)
            self.assertEqual(set(schema["required"]), set(item))
            self.assertFalse(schema["additionalProperties"])
            for bad in ({}, None, dict(item, publish=True)):
                with self.subTest(role=role, item=bad), self.assertRaises(ValueError):
                    codex.validate(role, bad)
        for bad in [movie("approve"), movie("publish"), movie("submit", names=[1])]:
            with self.assertRaises(ValueError):
                codex.validate("movie", bad)
        with self.assertRaises(ValueError):
            codex.validate("audit", dict(AUDIT, full_listen="true"))
        with self.assertRaises(ValueError):
            codex.validate("draft", dict(DRAFT, hook="   "))

    def test_session_backend_stays_locked_when_routing_switches_mid_episode(self):
        self.into_wait()
        self.assertEqual(self.job["session_backend"], "codex")
        self.store.meta("model_routing", {
            "draft": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            "movie": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            "audit": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
        })
        self.tick("retime")
        self.tick("edit")
        self.cut()
        # Resuming the existing episode must stay pinned to codex and never mix session IDs with agy.
        self.assertEqual(self.run.call_args.kwargs["backend"], "codex")
        self.assertEqual(self.run.call_args.kwargs["model"], "")
        self.assertEqual(self.run.call_args.kwargs["session"], SESSION)
        self.assertIn("内置 ImageGen", self.run.call_args.args[2])
        # Independent audit & probe pick up the newly configured agy audio model.
        self.tick("verify")
        self.assertEqual(self.run.call_args.args[0], "audit")
        self.assertEqual(self.run.call_args.kwargs["backend"], "agy")
        self.assertEqual(self.run.call_args.kwargs["model"], "gemini-4-neon-xhigh")
        self.assertIn("read_file", self.run.call_args.args[2])
        self.assertEqual(self.job["audit_checkpoint"]["model"], "agy:gemini-4-neon-xhigh")
        # A brand-new draft uses the newly configured agy backend once the current episode reaches review.
        for state in ("send", "send", "send", "review"):
            self.tick(state)
        other = self.store.new("新故事测试路由", "om_new_route")
        self.assertTrue(self.w.tick())
        self.assertEqual(self.store.get(other["id"])["state"], "offer")
        self.assertEqual(self.run.call_args.args[0], "draft")
        self.assertEqual(self.run.call_args.kwargs["backend"], "agy")
        self.assertEqual(self.run.call_args.kwargs["model"], "gemini-4-neon-xhigh")

    def test_switching_audit_backend_invalidates_cached_visual_checkpoint(self):
        self.into_audit()
        self.opinion.update(action="blocked", full_listen=False, audio_error=True,
                            short="Codex 抽帧记录", listened=[])
        first = self.tick("audit")
        self.assertEqual(first["audit_checkpoint"]["model"], "codex:gpt-6.3-astra")
        self.assertEqual(first["audit_checkpoint"]["visual"]["short"], "Codex 抽帧记录")
        self.store.meta("model_routing", {
            "draft": {"backend": "codex", "model": ""},
            "movie": {"backend": "codex", "model": ""},
            "audit": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
        })
        self.store.change(first, due=0)
        self.opinion.update(AUDIT)
        done = self.tick("verify")
        self.assertEqual(done["audit_checkpoint"]["model"], "agy:gemini-4-neon-xhigh")
        self.assertNotIn("Codex 抽帧记录", self.run.call_args.args[2])
        self.assertIn("逐句字幕中点", self.run.call_args.args[2])


class CodexContractTests(unittest.TestCase):
    def test_only_new_audit_and_probe_sessions_pin_the_audio_model(self):
        def offline_process(argv, **kwargs):
            self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.3-astra")
            self.assertEqual(argv[argv.index("--sandbox") + 1], sandbox)
            for flag in ("--ephemeral", "--no-subagents", "--no-read-memories"):
                self.assertIn(flag, argv)
            self.assertNotIn("resume", argv)
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps(item))
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin, proc.stdout = io.BytesIO(), [b'{"type":"turn.completed"}']
            proc.returncode = 0
            return proc

        with tempfile.TemporaryDirectory() as tmp, patch.object(codex.shutil, "which", return_value="fake"), \
                patch.object(codex.subprocess, "Popen", side_effect=offline_process):
            for role, sandbox, item in (("audio_probe", "read-only", PROBE), ("audit", "workspace-write", AUDIT)):
                self.assertEqual(codex.run(role, Path(tmp), "test"), item)
                with self.assertRaises(ValueError):
                    codex.run(role, Path(tmp), "test", session=SESSION)

    def test_process_requires_completion_and_structured_result(self):
        result = movie("review", revision="cut-01")
        events = [dict(type="thread.started", thread_id=SESSION), dict(type="turn.completed")]
        observed = []

        def offline_process(argv, **kwargs):
            self.assertNotIn("--model", argv)
            self.assertEqual(kwargs["cwd"], cwd)
            self.assertNotIn("用户给出的题材", argv)
            schema = Path(argv[argv.index("--output-schema") + 1])
            self.assertEqual(json.loads(schema.read_text()), codex.schema("movie"))
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps(result))
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin = io.BytesIO()
            proc.stdout = [json.dumps(event).encode() for event in events]
            proc.returncode = 0
            return proc

        with tempfile.TemporaryDirectory() as tmp, patch.object(codex.shutil, "which", return_value="fake"), \
                patch.object(codex.subprocess, "Popen", side_effect=offline_process):
            cwd = Path(tmp)
            self.assertEqual(codex.run("movie", cwd, "用户给出的题材", on_session=observed.append), result)
            self.assertEqual(observed, [SESSION])
            events.pop()
            with self.assertRaises(RuntimeError):
                codex.run("movie", cwd, "用户给出的题材", session=SESSION)

    def test_codex_passes_explicit_per_stage_model_when_selected(self):
        def offline_process(argv, **kwargs):
            self.assertEqual(argv[argv.index("--model") + 1], "gpt-6.2-astra")
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps(DRAFT))
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin, proc.stdout = io.BytesIO(), [b'{"type":"turn.completed"}']
            proc.returncode = 0
            return proc

        with tempfile.TemporaryDirectory() as tmp, patch.object(codex.shutil, "which", return_value="fake"), \
                patch.object(codex.subprocess, "Popen", side_effect=offline_process):
            self.assertEqual(codex.run("draft", Path(tmp), "题材", backend="codex", model="gpt-6.2-astra"), DRAFT)

    def test_agy_command_stream_json_resume_and_audio_allowlist(self):
        result = movie("review", revision="cut-01")
        captured = {}
        observed = []

        def offline_agy(argv, **kwargs):
            captured["argv"] = list(argv)
            captured["cwd"] = kwargs["cwd"]
            self.assertNotIn("用户给出的题材", argv)
            self.assertEqual(argv[argv.index("--model") + 1], "gemini-4-neon-xhigh")
            self.assertEqual(argv[argv.index("--input-format") + 1], "stream-json")
            self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
            self.assertIn("--no-server", argv)
            self.assertIn("--disable-slash-commands", argv)
            self.assertIn("--sandbox", argv)
            self.assertEqual(argv[argv.index("--mode") + 1], "auto")
            schema_file = Path(argv[argv.index("--json-schema") + 1])
            self.assertEqual(json.loads(schema_file.read_text()), codex.schema(captured["role"]))
            settings_file = Path(argv[argv.index("--settings") + 1])
            captured["settings"] = json.loads(settings_file.read_text())

            class CaptureStdin(io.BytesIO):
                def close(self_buf):
                    captured["stdin"] = self_buf.getvalue().decode("utf-8")
                    super().close()

            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin = CaptureStdin()
            proc.stdout = [json.dumps(ev).encode() for ev in captured["events"]]
            proc.returncode = captured.get("returncode", 0)
            return proc

        with tempfile.TemporaryDirectory() as tmp, patch.object(codex, "find_cli", return_value="/mock/bin/agy"), \
                patch.object(codex.subprocess, "Popen", side_effect=offline_agy):
            cwd = Path(tmp)
            # First turn (movie): captures conversation_id from init and structured_output from result.
            captured["role"] = "movie"
            captured["events"] = [
                {"event": "init", "conversation_id": SESSION, "init": {"model": "gemini-4-neon-xhigh"}},
                {"event": "result", "result": {"conversation_id": SESSION, "status": "SUCCESS",
                                               "structured_output": result}},
            ]
            self.assertEqual(
                codex.run("movie", cwd, "用户给出的题材", backend="agy", on_session=observed.append),
                result,
            )
            self.assertEqual(observed, [SESSION])
            self.assertNotIn("--conversation", captured["argv"])
            wire = json.loads(captured["stdin"])
            self.assertEqual(wire, {"event": "user", "message": {"content": "用户给出的题材"}})

            # Second turn (movie resume): passes --conversation and supports JSON response fallback.
            captured["events"] = [
                {"event": "result", "result": {"conversation_id": SESSION, "status": "SUCCESS",
                                               "response": json.dumps(result)}},
            ]
            self.assertEqual(
                codex.run("movie", cwd, "继续剪辑", backend="agy", session=SESSION),
                result,
            )
            self.assertEqual(captured["argv"][captured["argv"].index("--conversation") + 1], SESSION)

            # audio_probe denies shell/writes/network and forbids session reuse.
            captured["role"] = "audio_probe"
            captured["events"] = [
                {"event": "init", "conversation_id": SESSION},
                {"event": "result", "result": {"conversation_id": SESSION, "status": "SUCCESS",
                                               "structured_output": PROBE}},
            ]
            self.assertEqual(codex.run("audio_probe", cwd, "听音", backend="agy"), PROBE)
            self.assertIn("command(*)", captured["settings"]["permissions"]["deny"])
            self.assertIn("write_file(*)", captured["settings"]["permissions"]["deny"])
            with self.assertRaises(ValueError):
                codex.run("audio_probe", cwd, "听音", backend="agy", session=SESSION)

            # Non-SUCCESS status fails cleanly.
            captured["events"] = [{"event": "result", "result": {"status": "ERROR", "error": "boom"}}]
            with self.assertRaises(RuntimeError):
                codex.run("audio_probe", cwd, "听音", backend="agy")

        # Audio allowlist blocks non-audio models for both agy and codex.
        for bad_backend, bad_model in (
            ("agy", "claude-opus-5-5-high"),
            ("agy", "claude-sonnet-5-5-medium"),
            ("agy", "gemini-pro-orchestrator-neon"),
            ("agy", ""),
            ("codex", "gpt-6.2-sol"),
            ("codex", ""),
        ):
            with self.subTest(backend=bad_backend, model=bad_model):
                for role in ("audio_probe", "audit"):
                    with self.assertRaises(ValueError):
                        codex.resolve_target(role, backend=bad_backend, model=bad_model)

    def test_backend_specific_prompts_match_tools(self):
        fake_job = dict(episode="EP09", slug="xiaoman-blue-ep09-0123456789ab", idea="测试", title="测试",
                        hook="测试", english="Hi!", brief="测试", state="create", packages=[])
        ep = Path("/tmp/ep09")
        self.assertIn("image-generator", codex.work_prompt(fake_job, {}, ep, backend="agy"))
        self.assertNotIn("内置 ImageGen", codex.work_prompt(fake_job, {}, ep, backend="agy"))
        self.assertIn("内置 ImageGen", codex.work_prompt(fake_job, {}, ep, backend="codex"))
        self.assertIn("read_file", codex.probe_prompt("agy"))
        self.assertNotIn("emitAudio", codex.probe_prompt("agy"))
        self.assertIn("emitAudio", codex.probe_prompt("codex"))
        self.assertIn("read_file", codex.audit_prompt(ep, {}, {}, PARTS, backend="agy"))
        self.assertNotIn("emitAudio", codex.audit_prompt(ep, {}, {}, PARTS, backend="agy"))

    def test_daemon_install_includes_agy_path_and_checks_configured_backends(self):
        import plistlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            plist = root / "agent.plist"
            home = root / "service"
            local_bin = root / "home/.local/bin"
            local_bin.mkdir(parents=True)
            fake_bins = {"lark-cli": "/opt/homebrew/bin/lark-cli", "git": "/usr/bin/git"}
            fake_cli = {"codex": "/opt/homebrew/bin/codex", "agy": str(local_bin / "agy")}
            with patch.object(daemon.sys, "platform", "darwin"), \
                    patch.object(daemon, "PLIST", plist), \
                    patch.object(daemon, "HOME", home), \
                    patch.object(daemon, "_read_routing_if_exists", return_value=None), \
                    patch.object(daemon.shutil, "which", side_effect=lambda n: fake_bins.get(n)), \
                    patch.object(daemon.codex, "find_cli", side_effect=lambda b: fake_cli.get(b)), \
                    patch.object(daemon.Path, "home", return_value=root / "home"), \
                    patch.object(daemon.subprocess, "run", side_effect=[
                        Mock(returncode=1), Mock(returncode=0)
                    ]):
                daemon.install(True)
            cfg = plistlib.loads(plist.read_bytes())
            path_parts = cfg["EnvironmentVariables"]["PATH"].split(":")
            self.assertIn(str(local_bin), path_parts)
            self.assertIn("/opt/homebrew/bin", path_parts)

            # Missing configured backend must block install cleanly.
            plist.unlink()
            agy_only_routing = {
                "draft": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
                "movie": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
                "audit": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            }
            with patch.object(daemon.sys, "platform", "darwin"), \
                    patch.object(daemon, "PLIST", plist), \
                    patch.object(daemon, "HOME", home), \
                    patch.object(daemon, "_read_routing_if_exists", return_value=agy_only_routing), \
                    patch.object(daemon.shutil, "which", side_effect=lambda n: fake_bins.get(n)), \
                    patch.object(daemon.codex, "find_cli", side_effect=lambda b: "/opt/homebrew/bin/codex" if b == "codex" else None), \
                    patch.object(daemon.subprocess, "run", return_value=Mock(returncode=1)):
                with self.assertRaisesRegex(ValueError, "agy"):
                    daemon.install(True)


if __name__ == "__main__":
    unittest.main()
