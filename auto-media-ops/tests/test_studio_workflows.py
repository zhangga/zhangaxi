"""Unit and HTTP contract tests for the data-driven workflow flow-graph API."""
from http.client import HTTPConnection
import json
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
