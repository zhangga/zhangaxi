"""Unit, integration, and frontend smoke tests for step telemetry, tokens, and diagnostics."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

OPS = Path(__file__).resolve().parents[1]
for sub in ("scripts", "dashboard"):
    p = str(OPS / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import story_codex as codex
import story_daemon as daemon
import story_jobs
import story_worker as worker
import studio
import studio_workflows

SESSION = "6017f375-08c7-4cd0-a0c6-b2d1ebf53950"
DRAFT = dict(title="月亮去哪儿了", hook="云朵蒙住蓝豆的眼睛", english="Look up!", detail="孩子帮蓝豆找月亮。")
PROBE = dict(heard=True, transcript="Look up!", detail="能听清女孩的声音。")
PARTS = [dict(file=f"{cut}-001.wav", start=0, end=216000) for cut in ("short", "long")]
AUDIT = dict(action="pass", short="2 秒蓝豆抬头", long="8 秒云朵移开", opening="共用 3 秒开场",
             interaction="15 秒开始接话", full_playback=True, full_listen=True, detail="动作清楚。",
             audio_error=False, listened=["short-001.wav|抬头说 Look up!", "long-001.wav|云朵移开时有轻响"])


def movie(action, *, names=None, revision="", detail="阶段完成"):
    return dict(action=action, packages=names or [], revision=revision, detail=detail)


class TelemetryUnitTests(unittest.TestCase):
    def test_normalize_usage_and_session_cumulative_delta(self):
        # Codex style usage
        codex_u = codex.normalize_usage({
            "input_tokens": 24763,
            "cached_input_tokens": 24448,
            "output_tokens": 122,
            "reasoning_output_tokens": 40,
        }, num_turns=1)
        self.assertEqual(codex_u, {
            "input_tokens": 24763,
            "cached_tokens": 24448,
            "output_tokens": 122,
            "thinking_tokens": 40,
            "total_tokens": 24925,
            "num_turns": 1,
        })

        # agy cumulative session usage: 1st turn -> initial; 2nd turn -> exact delta
        turn1_raw = {
            "input_tokens": 10000,
            "cache_read_tokens": 4000,
            "output_tokens": 1200,
            "thinking_tokens": 800,
            "total_tokens": 12000,
            "num_turns": 4,
        }
        d1, tot1, m1 = codex.compute_usage_delta(None, turn1_raw, "session_cumulative")
        self.assertEqual(m1, "session_initial")
        self.assertEqual(d1["total_tokens"], 12000)

        turn2_raw = {
            "input_tokens": 26000,
            "cache_read_tokens": 18000,
            "output_tokens": 2700,
            "thinking_tokens": 1300,
            "total_tokens": 30000,
            "num_turns": 9,
        }
        d2, tot2, m2 = codex.compute_usage_delta(tot1, turn2_raw, "session_cumulative")
        self.assertEqual(m2, "session_delta")
        self.assertEqual(d2, {
            "input_tokens": 16000,
            "cached_tokens": 14000,
            "output_tokens": 1500,
            "thinking_tokens": 500,
            "total_tokens": 18000,
            "num_turns": 5,
        })
        self.assertEqual(tot2["total_tokens"], 30000)

        # Non-monotonic counter reset safely falls back to turn mode without negative values
        reset_raw = {"input_tokens": 5000, "output_tokens": 400, "total_tokens": 5400}
        d3, tot3, m3 = codex.compute_usage_delta(tot2, reset_raw, "session_cumulative")
        self.assertEqual(m3, "turn_fallback")
        self.assertEqual(d3["total_tokens"], 5400)
        self.assertEqual(tot3["total_tokens"], 35400)

    def test_codex_and_agy_emit_token_telemetry_and_sanitized_progress(self):
        codex_events = [
            {"type": "thread.started", "thread_id": SESSION},
            {"type": "item.started", "item": {"type": "command_execution", "command": "secret /Users/alice/key"}},
            {"type": "turn.completed", "usage": {"input_tokens": 1200, "cached_input_tokens": 800, "output_tokens": 150}},
        ]

        def fake_codex(argv, **kwargs):
            Path(argv[argv.index("-o") + 1]).write_text(json.dumps(DRAFT))
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin = io.BytesIO()
            proc.stdout = [json.dumps(e).encode() for e in codex_events]
            proc.returncode = 0
            return proc

        tel_codex, prog_codex = {}, []
        with tempfile.TemporaryDirectory() as tmp, patch.object(codex, "find_cli", return_value="/mock/codex"), \
                patch.object(codex.subprocess, "Popen", side_effect=fake_codex):
            out = codex.run("draft", Path(tmp), "题材", backend="codex",
                            on_telemetry=tel_codex.update, on_progress=prog_codex.append)
            self.assertEqual(out, DRAFT)
        self.assertEqual(tel_codex["usage"]["input_tokens"], 1200)
        self.assertEqual(tel_codex["usage"]["cached_tokens"], 800)
        self.assertEqual(tel_codex["usage"]["output_tokens"], 150)
        self.assertEqual(tel_codex["usage_scope"], "turn")
        self.assertTrue(prog_codex)
        self.assertNotIn("/Users/", json.dumps(prog_codex))
        self.assertNotIn("secret", json.dumps(prog_codex))

        agy_events = [
            {"event": "init", "conversation_id": SESSION},
            {"event": "step_update", "step": {"tool": "image-generator", "prompt": "private path /Users/bob"}},
            {"event": "result", "result": {
                "conversation_id": SESSION, "status": "SUCCESS",
                "structured_output": movie("submit", names=["xm-ep01-a"]),
                "duration_seconds": 12.5, "num_turns": 3,
                "usage": {"input_tokens": 9000, "cache_read_tokens": 5000, "output_tokens": 600,
                          "thinking_tokens": 300, "total_tokens": 9900},
            }},
        ]

        def fake_agy(argv, **kwargs):
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.stdin = io.BytesIO()
            proc.stdout = [json.dumps(e).encode() for e in agy_events]
            proc.returncode = 0
            return proc

        tel_agy, prog_agy = {}, []
        with tempfile.TemporaryDirectory() as tmp, patch.object(codex, "find_cli", return_value="/mock/agy"), \
                patch.object(codex.subprocess, "Popen", side_effect=fake_agy):
            out = codex.run("movie", Path(tmp), "导演任务", backend="agy",
                            on_telemetry=tel_agy.update, on_progress=prog_agy.append)
            self.assertEqual(out["action"], "submit")
        self.assertEqual(tel_agy["usage"]["total_tokens"], 9900)
        self.assertEqual(tel_agy["usage"]["thinking_tokens"], 300)
        self.assertEqual(tel_agy["usage"]["num_turns"], 3)
        self.assertEqual(tel_agy["usage_scope"], "session_cumulative")
        self.assertEqual(tel_agy["cli_duration_ms"], 12500)
        self.assertNotIn("/Users/", json.dumps(prog_agy))


class WorkerAndStudioTelemetryTests(unittest.TestCase):
    def use(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = story_jobs.Store(self.root / "state/story-service", self.root / "content")
        self.store.meta("model_routing", {
            "draft": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            "movie": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            "audit": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
        })
        self.t = Mock(spec=["send_card", "patch", "send_video"])
        self.t.send_card.return_value = "om_offer"
        self.t.send_video.side_effect = ["om_short", "om_long"]
        self.w = worker.Worker(self.store, self.t)
        self.use(patch.object(worker, "quiet", return_value=False))
        self.use(patch.object(worker, "runtime_report", return_value={"ok": True, "missing": [], "tools": {}}))
        self.use(patch.object(worker.production, "validate_project"))
        self.use(patch.object(worker.production, "preflight_packages"))
        self.use(patch.object(worker.production.deliverables, "_package_files",
                              return_value={"covers/3x4.png": "cover-hash"}))
        self.use(patch.object(worker.production, "submit_packages",
                              side_effect=lambda ep, names: [dict(slug=n, revision=f"rev-{n}") for n in names]))
        self.collect = self.use(patch.object(worker.production, "collect_packages",
                                             return_value={"ready": False, "done": 0, "rendering": 1,
                                                           "detail": "已验收 0/1，制作机正在渲染 1 组",
                                                           "progress": "0/1:1:0:2026-12-25T00:00:00Z"}))
        self.use(patch.object(worker.production.story_review, "check"))
        self.use(patch.object(worker, "retime", return_value={"index": "/cache/index.json", "shots": [1, 2],
                                                              "detail": "已补帧 2 镜"}))
        self.use(patch.object(worker.story_post, "captions",
                              return_value={"short": {"frames": 900}, "long": {"frames": 1800}}))
        self.use(patch.object(worker, "playback_evidence", side_effect=lambda rev, files:
            dict(ok=True, revision=rev.name, retried={},
                 cuts={k: {"sha256": v} for k, v in files.items() if Path(k).parent == Path("videos")})))
        challenge = worker.listen.Challenge(bytes(144000), ("look", "up"))
        self.use(patch.object(worker.listen, "prepare", return_value=(PARTS, challenge)))
        self.use(patch.object(worker.listen, "verify_copies"))
        self.finish = self.use(patch.object(worker.production, "finish"))

        self.uid = self.store.new("帮蓝豆找月亮", "om_source")["id"]
        self.first = f"xm-ep01-{self.uid}-sky"
        self.movie_result = movie("submit", names=[self.first])
        self.movie_turn = 0
        self.use(patch.object(codex, "run", side_effect=self._fake_run))

    def _fake_run(self, role, cwd, prompt, **kwargs):
        on_prog = kwargs.get("on_progress")
        on_tel = kwargs.get("on_telemetry")
        if on_prog:
            on_prog({"activity": "模型处理中", "events": 3, "elapsed_ms": 500, "last_event_ms": story_jobs.now()})
        if role == "draft":
            if on_tel:
                on_tel({"backend": "agy", "model": "gemini-4-neon-xhigh", "role": "draft", "events": 4,
                        "usage_scope": "turn",
                        "usage": {"input_tokens": 2000, "cached_tokens": 500, "output_tokens": 200,
                                  "thinking_tokens": 100, "total_tokens": 2300, "num_turns": 1}})
            return DRAFT
        if role == "movie":
            self.movie_turn += 1
            if not kwargs.get("session") and kwargs.get("on_session"):
                kwargs["on_session"](SESSION)
            # Simulate agy cumulative totals growing across resumed calls
            if on_tel:
                on_tel({"backend": "agy", "model": "gemini-4-neon-xhigh", "role": "movie", "events": 8,
                        "usage_scope": "session_cumulative",
                        "usage": {
                            "input_tokens": 10000 * self.movie_turn,
                            "cached_tokens": 6000 * self.movie_turn,
                            "output_tokens": 1000 * self.movie_turn,
                            "thinking_tokens": 500 * self.movie_turn,
                            "total_tokens": 11500 * self.movie_turn,
                            "num_turns": 3 * self.movie_turn,
                        }})
            return self.movie_result
        if role == "audio_probe":
            if on_tel:
                on_tel({"backend": "agy", "model": "gemini-4-neon-xhigh", "role": "audio_probe", "events": 2,
                        "usage_scope": "turn",
                        "usage": {"input_tokens": 1500, "cached_tokens": 0, "output_tokens": 80,
                                  "thinking_tokens": 20, "total_tokens": 1600, "num_turns": 1}})
            return PROBE
        if role == "audit":
            if on_tel:
                on_tel({"backend": "agy", "model": "gemini-4-neon-xhigh", "role": "audit", "events": 12,
                        "usage_scope": "turn",
                        "usage": {"input_tokens": 18000, "cached_tokens": 4000, "output_tokens": 900,
                                  "thinking_tokens": 400, "total_tokens": 19300, "num_turns": 4}})
            return AUDIT
        raise AssertionError(role)

    def test_full_pipeline_records_coalesced_waits_delta_tokens_and_prunes_raw_inspect(self):
        # Draft -> offer -> confirm -> queued -> create -> submit
        self.assertTrue(self.w.tick())
        offer = self.store.get(self.uid)
        worker.sync_card(self.store, self.t, offer)
        click = dict(type="card.action.trigger", operator_id="owner", chat_id="private", action_tag="button",
                     host="im_message", message_id=self.store.get(self.uid)["mid"], event_id="click",
                     action_value=dict(id=self.uid, nonce=offer["nonce"], action="start_production"))
        self.store.button(click, "owner", "private")
        for expected in ("create", "submit", "wait"):
            self.assertTrue(self.w.tick())
            self.assertEqual(self.store.get(self.uid)["state"], expected)

        # Two non-ready wait polls + one ready poll must coalesce into ONE wait step_run
        self.assertTrue(self.w.tick())
        self.store.change(self.store.get(self.uid), due=0)
        self.assertTrue(self.w.tick())
        self.store.change(self.store.get(self.uid), due=0)
        self.collect.return_value = {"ready": True, "done": 1, "rendering": 0, "detail": "已验收 1/1 组表演底片"}
        self.assertTrue(self.w.tick())
        self.assertEqual(self.store.get(self.uid)["state"], "retime")

        wait_runs = [r for r in self.store.step_runs(self.uid) if r["phase"] == "wait"]
        self.assertEqual(len(wait_runs), 1)
        self.assertEqual(wait_runs[0]["outcome"], "ok")
        self.assertEqual(wait_runs[0]["meta"]["polls"], 3)

        # Retime -> edit -> captions -> edit -> playback -> edit -> audit -> verify -> send -> review
        self.assertTrue(self.w.tick())
        ep = worker.episode_path(self.store, self.store.get(self.uid))
        rev = ep / "video/review/cut-01"
        stage = rev / "deliverables-staging"
        videos = []
        for length in ("41.5", "73"):
            prefix = f"EP01-{length}s"
            for name in (f"subtitles/{prefix}.srt", f"videos/{prefix}.mp4", f"videos/mobile-feishu/{prefix}.mp4"):
                p = stage / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(f"cut-01/{name}".encode())
            videos.append(p)
        # Drop a >1 MiB raw .rgb dump and a .jpg in inspect/ to verify verify-stage auto-pruning
        insp = rev / "inspect"
        insp.mkdir(parents=True, exist_ok=True)
        raw_rgb = insp / "long-hd.rgb"
        raw_rgb.write_bytes(b"\x00" * (1_100_000))
        keep_jpg = insp / "frame-01.jpg"
        keep_jpg.write_bytes(b"jpg-bytes")

        self.movie_result = movie("captions", revision="cut-01")
        self.w.tick()  # edit -> captions (movie turn 2)
        self.w.tick()  # captions -> edit
        self.movie_result = movie("playback", revision="cut-01")
        self.w.tick()  # edit -> playback (movie turn 3)
        self.w.tick()  # playback -> edit
        self.movie_result = movie("review", revision="cut-01")
        self.finish.return_value = dict(videos=[str(p) for p in videos],
                                        hashes=[worker.checksum(p) for p in videos],
                                        limited=False, detail="仅供审看")
        self.w.tick()  # edit -> audit (movie turn 4)
        self.w.tick()  # audit (audio_probe + audit) -> verify
        self.w.tick()  # verify -> send (auto-prunes inspect/*.rgb)
        self.assertFalse(raw_rgb.exists())
        self.assertTrue(keep_jpg.exists())
        for _ in range(3):
            self.w.tick()
        self.assertEqual(self.store.get(self.uid)["state"], "review")

        runs = self.store.step_runs(self.uid)
        phases = [r["phase"] for r in runs]
        self.assertIn("audio_probe", phases)
        self.assertIn("audit", phases)
        self.assertIn("verify", phases)
        # 4 movie calls with cumulative 11500, 23000, 34500, 46000 must sum to 46000 (NOT 115000!)
        movie_runs = [r for r in runs if r["role"] == "movie"]
        self.assertEqual(len(movie_runs), 4)
        self.assertEqual([r["total_tokens"] for r in movie_runs], [11500, 11500, 11500, 11500])
        self.assertEqual(sum(r["total_tokens"] for r in movie_runs), 46000)

        # Total tokens across draft (2300) + 4 movie turns (46000) + probe (1600) + audit (19300) = 69200
        total_tokens = sum(r["total_tokens"] or 0 for r in runs)
        self.assertEqual(total_tokens, 69200)

        # Daemon status exposes compact telemetry
        st = daemon.status(self.store)
        self.assertEqual(st["jobs"][0]["telemetry"]["total_tokens"], 69200)

        # Workflows telemetry aggregates real agy runs
        wf_tel = studio.read_telemetry_summary(root=self.root)
        self.assertEqual(wf_tel["by_backend"]["agy"]["total_tokens"], 69200)
        self.assertEqual(wf_tel["by_backend"]["agy"]["runs"], 7)

        # recover_steps closes orphaned running rows as interrupted
        orphan = self.store.start_step_run(self.uid, "edit", detail="interrupted step")
        self.store.recover_steps()
        recovered = next(r for r in self.store.step_runs(self.uid) if r["id"] == orphan)
        self.assertEqual(recovered["outcome"], "interrupted")
        self.assertIsNotNone(recovered["ended_ms"])

    def test_studio_projects_live_heartbeat_diagnostics_and_privacy(self):
        # Create a blocked job with audit errors & private strings + a running step
        ep = self.root / "content/2026-12-25/xiaoman-blue-ep09-0123456789ab"
        ep.mkdir(parents=True, exist_ok=True)
        (ep / "episode_script.json").write_text(json.dumps({
            "slug": ep.name, "episode": "EP09", "niche_id": "kids_sci", "column_id": "kids_story",
            "lane": "production", "review_only": False, "title": "测试诊断剧集",
        }, ensure_ascii=False))
        jid = "0123456789ab"
        job = dict(
            id=jid, day="2026-12-25", slug=ep.name, episode="EP09", title="测试诊断剧集",
            state="blocked", resume="audit", busy=False, failures=2, fixes=1,
            session="6017f375-08c7-4cd0-a0c6-b2d1ebf53950", session_backend="agy",
            session_model="gemini-4-neon-xhigh", revision="cut-02", rejected_cuts=["cut-01"],
            feedback="音频异常 /Users/secret/file token=xyz999",
            detail="独立听审未通过 ou_secret123", updated=story_jobs.now(), packages=[], receipts={},
            audit_checkpoint=dict(
                revision="cut-02", model="agy:gemini-4-neon-xhigh", reused_playback=True,
                parts=[{"file": "short-001.wav"}, {"file": "long-001.wav"}],
                probe={"heard": False, "matched": False, "detail": "未收到音频 /Users/bob/probe.wav"},
                errors=[{"time": story_jobs.now(), "reason": "未接收音频", "detail": "ou_abc token=123"}],
            ),
        )
        with self.store.tx() as db:
            db.execute("INSERT INTO jobs VALUES(?,?,?)", (jid, "src-diag", json.dumps(job)))
        rid = self.store.start_step_run(jid, "audit", role="audit", revision="cut-02",
                                        backend="agy", model="gemini-4-neon-xhigh", detail="盲听复核")
        self.store.heartbeat_step_run(rid, meta_patch={"activity": "读取素材或听审音频", "events": 7})

        snap = studio.snapshot(root=self.root)
        task = next(t for t in snap["today"]["attention"] if t["id"] == jid)
        self.assertEqual(task["diagnostics"]["resume_phase"], "audit")
        self.assertEqual(task["diagnostics"]["resume_label"], "独立复核")
        self.assertEqual(task["diagnostics"]["audit"]["segments"], 2)
        self.assertFalse(task["diagnostics"]["audit"]["probe"]["heard"])
        self.assertEqual(task["telemetry"]["live"]["activity"], "读取素材或听审音频")
        self.assertEqual(task["telemetry"]["live"]["events"], 7)

        serialized = json.dumps(snap, ensure_ascii=False)
        for secret in ("/Users/", "ou_secret123", "ou_abc", "xyz999", SESSION):
            self.assertNotIn(secret, serialized)

    @unittest.skipUnless(shutil.which("node"), "Requires Node.js")
    def test_frontend_renders_waterfall_diagnostics_and_storage_modal(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");
const makeEl = () => {
  const el = {
    dataset: {}, className: "", innerHTML: "", textContent: "", hidden: false, open: false, scrollTop: 0,
    setAttribute(){}, getAttribute(){}, hasAttribute(){ return false; },
    addEventListener(){}, insertBefore(){}, insertAdjacentHTML(){}, append(){}, prepend(){},
    showModal(){ el.open = true; }, close(){ el.open = false; }, focus(){},
    querySelector(){ return makeEl(); }, querySelectorAll(){ return []; }, closest(){ return null; },
  };
  el.classList = { add(){}, remove(){}, toggle(){}, contains(c){ return el.className.split(/\s+/).includes(c); } };
  return el;
};
const listeners = {};
const dialogEl = makeEl();
const sandbox = {
  window: {}, location: { search: "", hash: "" }, URLSearchParams, confirm: () => true,
  document: {
    body: makeEl(), title: "", createElement: () => dialogEl,
    querySelector: makeEl, querySelectorAll: () => [], getElementById: makeEl,
    addEventListener(type, fn) { listeners[type] = fn; },
  },
  console, setTimeout, clearTimeout, Promise, Set, Map, JSON, Math, Number, String, Boolean, Array, Object, Date, Error,
};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), sandbox);

const sampleTel = {
  source: "step_runs", step_count: 2, total_duration_ms: 95000, active_duration_ms: 65000,
  wait_duration_ms: 30000, gpu_elapsed_sec: 22.0,
  tokens: { has_tokens: true, input: 12000, cached: 6000, output: 800, thinking: 300, total: 13100, turns: 4 },
  by_phase: [{ phase: "create", label: "开场比选、剧本与首帧", count: 1, duration_ms: 65000, total_tokens: 13100 }],
  by_backend: [{ backend: "agy", label: "Antigravity (agy)", count: 1, duration_ms: 65000, total_tokens: 13100 }],
  live: { phase: "audit", label: "独立复核", backend: "agy", model_label: "Antigravity (agy) · gemini-4-neon-xhigh",
          started_ms: Date.now() - 15000, elapsed_ms: 15000, activity: "读取素材或听审音频", events: 5, last_event_ms: Date.now() },
  steps: [{ id: 1, phase: "create", label: "开场比选、剧本与首帧", revision: "", backend: "agy",
            model_label: "Antigravity (agy) · gemini-4-neon-xhigh", duration_ms: 65000, outcome: "ok",
            tokens: { input: 12000, cached: 6000, output: 800, thinking: 300, total: 13100, turns: 4 },
            detail: "备妥 2 组镜头包", meta: { keyframes: 6 } }],
};
const sampleDiag = {
  state: "blocked", resume_phase: "audit", resume_label: "独立复核",
  session_backend: "agy", session_model: "Antigravity (agy) · gemini-4-neon-xhigh",
  failures: 1, fixes: 0, rejected_cuts: [], feedback: "需重测听审",
  audit: { revision: "cut-01", model: "agy:gemini-4-neon-xhigh", reused_playback: true, segments: 4, observations: 0,
           probe: { heard: false, matched: false, detail: "音频未传入" },
           errors: [{ time: Date.now(), reason: "未接收音频", detail: "probe failed" }] },
  last_error_step: null,
};
const apiMap = {
  "/api/studio": {
    service: { online: true, cards: true, messages: true, warnings: [], characters: { ready: true, label: "V4" } },
    summary: { attention: 1, approved: 0, packages: 0 },
    today: {
      attention: [{ id: "0123456789ab", episode: "EP09", title: "测试故事", state: "blocked", label: "需要处理",
                    can_resume: true, detail: "独立听审失败", updated: Date.now(), total: 1, received: 1,
                    session_target: "Antigravity (agy) · gemini-4-neon-xhigh",
                    telemetry: sampleTel, diagnostics: sampleDiag }],
      running: [], review: [],
    },
    library: [], trials: [], packages: [],
  },
  "/api/studio/topics": { items: [], counts: { all: 0, own: 0, request: 0 } },
  "/api/compare": { presets: [], pairs: [], runs: [], summary: { base_count: 0, run_count: 0, active_runs: 0, ready_pairs: 0 } },
  "/api/workflows": Object.assign(JSON.parse(process.argv[3]), {
    telemetry: { recorded_runs: 2, by_backend: { agy: { backend: "agy", runs: 2, avg_duration_sec: 42.1, avg_total_tokens: 13100 } } },
  }),
  "/api/studio/storage": {
    summary: { total_bytes: 5000000000, content_bytes: 4000000000, rife_bytes: 800000000, captions_bytes: 100000000,
               queue_bytes: 100000000, reclaimable_bytes: 3200000000, cleanable_episodes: 1,
               by_category: { inspect_media: 2000000000, work_scratch: 1000000000, rife_cache: 200000000, captions_cache: 0 } },
    category_labels: { inspect_media: "审片抽帧", work_scratch: "过程缓存", rife_cache: "补帧缓存", captions_cache: "字幕缓存" },
    episodes: [{ id: "2026-12-24/xiaoman-blue-ep06-test", episode: "EP06", title: "灰姑娘", status_label: "已取消",
                 release_ready: false, locked: false, lock_reason: "", total_bytes: 3500000000, deliverables_bytes: 0,
                 reclaimable_bytes: 3200000000,
                 categories: { inspect_media: { bytes: 2000000000, eligible: true }, work_scratch: { bytes: 1000000000, eligible: true },
                               rife_cache: { bytes: 200000000, eligible: true }, captions_cache: { bytes: 0, eligible: false } } }],
  },
};
const st = sandbox.window.StoryStudio({
  esc: s => String(s ?? ""), api: async p => apiMap[p],
  toast(){}, copyText(){}, refreshData(){}, renderCurrentView(){}, switchView(){},
});
st.refresh().then(async () => {
  const box = makeEl();
  st.render("overview", box);
  for (const needle of ["异常与复核诊断", "恢复至：独立复核", "3 秒盲听预检", "13.1K", "读取素材或听审音频", "st-tel-phases"]) {
    if (!box.innerHTML.includes(needle)) throw new Error("Overview missing: " + needle);
  }
  await listeners.click({ target: { closest: () => ({ dataset: { storage: "" }, closest: () => null }) } });
  await new Promise(r => setTimeout(r, 20));
  for (const needle of ["磁盘空间与安全清理", "一键释放", "灰姑娘", "deliverables/"]) {
    if (!dialogEl.innerHTML.includes(needle)) throw new Error("Storage modal missing: " + needle);
  }
  const wfBox = makeEl();
  st.render("workflows", wfBox);
  if (!wfBox.innerHTML.includes("st-wf-tel-strip") || !wfBox.innerHTML.includes("13.1K tok")) {
    throw new Error("Workflows view missing backend telemetry strip");
  }
}).catch(err => { console.error(err); process.exit(1); });
"""
        wf_data = studio_workflows.snapshot(root=self.root)
        res = subprocess.run(
            ["node", "-e", script,
             str(OPS / "dashboard/static/studio_workflows.js"),
             str(OPS / "dashboard/static/studio.js"),
             json.dumps(wf_data, ensure_ascii=False)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
