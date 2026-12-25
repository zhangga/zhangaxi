"""Unit and HTTP contract tests for the data-driven workflow flow-graph API."""
from http.client import HTTPConnection
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
for sub in ("scripts", "dashboard", "gpu-worker"):
    p = str(OPS / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import server
import studio_compare
import studio_workflows


class StudioWorkflowsTests(unittest.TestCase):
    def test_workflows_align_eight_stages_and_aggregate_live_metrics(self):
        fake_compare = {
            "pairs": [
                {
                    "slug": "xm-ep06-09-tap",
                    "episode": "EP06",
                    "title": "这次你先跳",
                    "state": "done",
                    "total": 3,
                    "sec_per_shot": 110.7,
                    "playable": True,
                },
            ],
            "runs": [
                {
                    "slug": "xm-ep06-09-tap-h3-best-audio",
                    "compare_of": "xm-ep06-09-tap",
                    "episode": "EP06",
                    "title": "[H3对比·768p标准] 这次你先跳",
                    "preset": "best",
                    "state": "done",
                    "total": 3,
                    "sec_per_shot": 659.7,
                    "playable": True,
                    "keep_native_audio": True,
                },
                {
                    "slug": "xm-ep06-09-tap-h3-upscale-audio",
                    "compare_of": "xm-ep06-09-tap",
                    "episode": "EP06",
                    "title": "[H3对比·1.5x超分] 这次你先跳",
                    "preset": "upscale",
                    "state": "done",
                    "total": 3,
                    "sec_per_shot": 1359.4,
                    "playable": True,
                    "keep_native_audio": True,
                },
                {
                    "slug": "xm-ep06-05-call-h3-turbo-audio",
                    "compare_of": "xm-ep06-09-tap",
                    "episode": "EP06",
                    "title": "[H3对比·8步Turbo] 试跑",
                    "preset": "turbo",
                    "state": "pending",
                    "total": 3,
                    "sec_per_shot": None,
                    "playable": False,
                    "keep_native_audio": True,
                },
            ],
        }
        with patch.object(studio_compare, "snapshot", return_value=fake_compare):
            data = studio_workflows.snapshot()

        wfs = {w["id"]: w for w in data["workflows"]}
        self.assertEqual(set(wfs), {"h3-tiered-prod", "wan22-prod", "h3-best", "h3-upscale", "h3-turbo"})
        self.assertEqual(data["default_workflow"], "h3-tiered-prod")
        self.assertEqual(data["default_compare"], ["h3-tiered-prod", "wan22-prod"])
        self.assertEqual(wfs["h3-tiered-prod"]["status"], "active")
        self.assertEqual(wfs["wan22-prod"]["status"], "legacy")

        expected_steps = ["plan", "keyframes", "i2v", "retime", "audio", "captions", "review", "deliver"]
        for wf in wfs.values():
            self.assertEqual([n["id"] for n in wf["nodes"]], expected_steps)

        wan_nodes = {n["id"]: n for n in wfs["wan22-prod"]["nodes"]}
        tiered_nodes = {n["id"]: n for n in wfs["h3-tiered-prod"]["nodes"]}
        for shared_id in ("plan", "keyframes", "audio", "captions", "review", "deliver"):
            self.assertEqual(wan_nodes[shared_id]["fingerprint"], tiered_nodes[shared_id]["fingerprint"])
        for diff_id in ("i2v", "retime"):
            self.assertNotEqual(wan_nodes[diff_id]["fingerprint"], tiered_nodes[diff_id]["fingerprint"])

        self.assertEqual(wfs["wan22-prod"]["summary"]["avg_sec_per_shot"], 110.7)
        self.assertEqual(wfs["h3-best"]["summary"]["avg_sec_per_shot"], 659.7)
        self.assertEqual(wfs["h3-upscale"]["summary"]["avg_sec_per_shot"], 1359.4)
        self.assertEqual(wfs["h3-tiered-prod"]["summary"]["avg_sec_per_shot"], 776.3)
        self.assertEqual(wfs["h3-tiered-prod"]["summary"]["measured_packets"], 2)
        self.assertEqual(wfs["h3-tiered-prod"]["summary"]["measured_shots"], 6)
        self.assertEqual(len(wfs["h3-tiered-prod"]["summary"]["playable_samples"]), 2)
        self.assertEqual(wfs["h3-turbo"]["summary"]["active_runs"], 1)
        self.assertIsNone(wfs["h3-turbo"]["summary"]["avg_sec_per_shot"])
        self.assertGreater(wfs["h3-tiered-prod"]["summary"]["gpu_weights_gib"], wfs["wan22-prod"]["summary"]["gpu_weights_gib"])

    def test_http_workflows_endpoint_returns_json(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        for attr, value in (("ROOT", root), ("CONTENT_DIR", root / "content")):
            ctx = patch.object(server, attr, value)
            ctx.start()
            self.addCleanup(ctx.stop)
        httpd = server.ReusableThreadingTCPServer(("127.0.0.1", 0), server.DashboardHandler)
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.03}, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        port = httpd.server_address[1]

        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", "/api/workflows")
            resp = conn.getresponse()
            body = json.loads(resp.read())
            self.assertEqual(resp.status, 200)
            self.assertEqual(len(body["workflows"]), 5)
            self.assertEqual(body["default_workflow"], "h3-tiered-prod")
            self.assertEqual(body["default_compare"], ["h3-tiered-prod", "wan22-prod"])
        finally:
            conn.close()

    def test_workflows_reflect_live_model_routing_for_plan_keyframes_and_review(self):
        from story_jobs import Store
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        store = Store(root / "state/story-service", root / "content")
        fake_compare = {"pairs": [], "runs": []}

        with patch.object(studio_compare, "snapshot", return_value=fake_compare):
            default_snap = studio_workflows.snapshot(root=root)
            nodes_default = {n["id"]: n for n in default_snap["workflows"][0]["nodes"]}
            self.assertIn("Codex CLI", nodes_default["plan"]["engine_name"])
            self.assertIn("ImageGen", nodes_default["keyframes"]["engine_name"])
            self.assertIn("gpt-6.3-astra", nodes_default["review"]["engine_name"])

            store.meta("model_routing", {
                "draft": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
                "movie": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
                "audit": {"backend": "agy", "model": "gemini-4-neon-high"},
            })
            agy_snap = studio_workflows.snapshot(root=root)
            nodes_agy = {n["id"]: n for n in agy_snap["workflows"][0]["nodes"]}
            self.assertIn("Antigravity (agy)", nodes_agy["plan"]["engine_name"])
            self.assertIn("Nano Banana", nodes_agy["keyframes"]["engine_name"])
            self.assertIn("gemini-4-neon-high", nodes_agy["review"]["engine_name"])
            self.assertIn("read_file", nodes_agy["review"]["params"]["听审要求"])
            self.assertEqual(nodes_agy["review"]["models"][0]["file"], "agy:gemini-4-neon-high")

    @unittest.skipUnless(shutil.which("node"), "Requires Node.js")
    def test_studio_and_workflow_frontend_boot_without_runtime_errors(self):
        script = r"""
const fs = require("fs");
const vm = require("vm");
const makeEl = () => ({
  dataset: {}, className: "", innerHTML: "", textContent: "", hidden: false, open: false, scrollTop: 0,
  classList: { add(){}, remove(){}, toggle(){}, contains(){ return false; } },
  setAttribute(){}, getAttribute(){}, hasAttribute(){ return false; },
  addEventListener(){}, insertBefore(){}, insertAdjacentHTML(){}, append(){}, prepend(){},
  showModal(){ this.open = true; }, close(){ this.open = false; }, focus(){},
  querySelector(){ return makeEl(); }, querySelectorAll(){ return []; }, closest(){ return null; },
});
const listeners = {};
const dialogEl = makeEl();
const sandbox = {
  window: {}, location: { search: "", hash: "#workflows" }, URLSearchParams,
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
const wfData = JSON.parse(process.argv[3]);
const modelsMeta = JSON.parse(process.argv[4]);
const apiMap = {
  "/api/studio": { service: { online: true, cards: true, messages: true, warnings: [],
                              characters: { ready: true, label: "V4" }, models: modelsMeta },
                   summary: { attention: 0, approved: 0, packages: 0 }, today: { attention: [], running: [], review: [] },
                   library: [], trials: [], packages: [] },
  "/api/studio/topics": { items: [], counts: { all: 0, own: 0, request: 0 } },
  "/api/compare": { presets: [], pairs: [], runs: [], summary: { base_count: 0, run_count: 0, active_runs: 0, ready_pairs: 0 } },
  "/api/workflows": wfData,
};
const st = sandbox.window.StoryStudio({
  esc: s => String(s ?? ""), api: async p => apiMap[p],
  toast(){}, copyText(){}, refreshData(){}, renderCurrentView(){}, switchView(){},
});
st.refresh().then(async () => {
  for (const view of ["overview", "topics", "review", "workflows"]) {
    const box = makeEl();
    if (!st.render(view, box) || !box.innerHTML.length) throw new Error("Failed to render " + view);
  }
  await listeners.click({ target: { closest: () => ({ dataset: { controls: "" }, closest: () => null }) } });
  if (!dialogEl.innerHTML.includes("stModelForm") || !dialogEl.innerHTML.includes("gpt-6.3-astra")
      || !dialogEl.innerHTML.includes('data-model-preset="all-agy"')) {
    throw new Error("Settings modal did not render model routing controls");
  }
  apiMap["/api/studio"].service.models.routing = {
    draft: { backend: "agy", model: "gemini-4-neon-xhigh" },
    movie: { backend: "agy", model: "gemini-4-neon-xhigh" },
    audit: { backend: "agy", model: "gemini-4-neon-xhigh" },
  };
  await st.refresh();
  await listeners.click({ target: { closest: () => ({ dataset: { controls: "" }, closest: () => null }) } });
  if (!dialogEl.innerHTML.includes("gemini-4-neon-xhigh")) {
    throw new Error("Settings modal did not render agy default model");
  }
  const wf = sandbox.window.StoryWorkflows({
    esc: s => String(s ?? ""), icon: () => "<svg/>", pill: t => t,
    onOpenCompare(){}, onGoCompareTab(){}, onSync(){},
  });
  wf.setData(wfData);
  const diffBox = makeEl();
  await wf.handleClick({ dataset: { wfMode: "diff" } }, diffBox);
  if (!diffBox.innerHTML.includes("核心差异节点")) throw new Error("Diff view did not render differences");
}).catch(err => { console.error(err); process.exit(1); });
"""
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        iso_root = Path(temp.name).resolve()
        wf_data = studio_workflows.snapshot(root=iso_root)
        models_meta = studio_workflows.studio.snapshot(root=iso_root)["service"]["models"]
        res = subprocess.run(
            [
                "node", "-e", script,
                str(OPS / "dashboard/static/studio_workflows.js"),
                str(OPS / "dashboard/static/studio.js"),
                json.dumps(wf_data, ensure_ascii=False),
                json.dumps(models_meta, ensure_ascii=False),
            ],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
