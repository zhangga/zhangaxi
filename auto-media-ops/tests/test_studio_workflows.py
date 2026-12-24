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
        self.assertEqual(set(wfs), {"wan22-prod", "h3-best", "h3-upscale", "h3-turbo"})

        expected_steps = ["plan", "keyframes", "i2v", "retime", "audio", "captions", "review", "deliver"]
        for wf in wfs.values():
            self.assertEqual([n["id"] for n in wf["nodes"]], expected_steps)

        wan_nodes = {n["id"]: n for n in wfs["wan22-prod"]["nodes"]}
        h3_nodes = {n["id"]: n for n in wfs["h3-best"]["nodes"]}
        for shared_id in ("plan", "keyframes", "audio", "captions", "review", "deliver"):
            self.assertEqual(wan_nodes[shared_id]["fingerprint"], h3_nodes[shared_id]["fingerprint"])
        for diff_id in ("i2v", "retime"):
            self.assertNotEqual(wan_nodes[diff_id]["fingerprint"], h3_nodes[diff_id]["fingerprint"])

        self.assertEqual(wfs["wan22-prod"]["summary"]["avg_sec_per_shot"], 110.7)
        self.assertEqual(wfs["h3-best"]["summary"]["avg_sec_per_shot"], 659.7)
        self.assertEqual(len(wfs["h3-best"]["summary"]["playable_samples"]), 1)
        self.assertEqual(wfs["h3-turbo"]["summary"]["active_runs"], 1)
        self.assertIsNone(wfs["h3-turbo"]["summary"]["avg_sec_per_shot"])
        self.assertGreater(wfs["h3-best"]["summary"]["gpu_weights_gib"], wfs["wan22-prod"]["summary"]["gpu_weights_gib"])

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
            self.assertEqual(len(body["workflows"]), 4)
            self.assertEqual(body["default_compare"], ["wan22-prod", "h3-best"])
        finally:
            conn.close()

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
const sandbox = {
  window: {}, location: { search: "", hash: "#workflows" }, URLSearchParams,
  document: {
    body: makeEl(), title: "", createElement: makeEl,
    querySelector: makeEl, querySelectorAll: () => [], getElementById: makeEl, addEventListener() {},
  },
  console, setTimeout, clearTimeout, Promise, Set, Map, JSON, Math, Number, String, Boolean, Array, Object, Date, Error,
};
sandbox.window = sandbox;
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), sandbox);
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), sandbox);
const wfData = JSON.parse(process.argv[3]);
const apiMap = {
  "/api/studio": { service: { online: true, cards: true, messages: true, warnings: [], characters: { ready: true, label: "V4" } },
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
        wf_data = studio_workflows.snapshot()
        res = subprocess.run(
            [
                "node", "-e", script,
                str(OPS / "dashboard/static/studio_workflows.js"),
                str(OPS / "dashboard/static/studio.js"),
                json.dumps(wf_data, ensure_ascii=False),
            ],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == "__main__":
    unittest.main()
