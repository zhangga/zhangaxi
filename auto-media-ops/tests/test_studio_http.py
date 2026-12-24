"""HTTP contract with an isolated, offline inbox. Never starts the production agent."""
from http.client import HTTPConnection
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

OPS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(OPS / "dashboard"))
import server
from story_jobs import Store


class StudioHTTPTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = Store(self.root/"state/story-service", self.root/"content")
        for attr, value in (("ROOT", self.root), ("CONTENT_DIR", self.root/"content")):
            context = patch.object(server, attr, value)
            context.start()
            self.addCleanup(context.stop)
        service = server.ReusableThreadingTCPServer(("127.0.0.1",0),server.DashboardHandler)
        self.addCleanup(service.server_close)
        threading.Thread(target=service.serve_forever, kwargs={"poll_interval": .03}, daemon=True).start()
        self.addCleanup(service.shutdown)
        self.port = service.server_address[1]
        self.headers = {"Content-Type":"application/json","X-Story-Studio":"1",
                        "Origin":f"http://127.0.0.1:{self.port}"}

    def request(self, name, data=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            conn.request("POST" if data is not None else "GET", "/api/studio"+name,
                         json.dumps(data).encode() if data is not None else None,
                         self.headers if headers is None else headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if response.getheader("Content-Type","").startswith("application/json") else raw
        finally:
            conn.close()

    def test_unauthorized_requests_cannot_queue_drafts(self):
        for headers in ({}, {**self.headers,"Origin":"http://another.invalid"},
                        {**self.headers,"Host":"another.invalid"},{**self.headers,"Content-Type":"text/plain"}):
            self.assertEqual(self.request("/candidate", {"idea":"新书"}, headers)[0],403)
        for name, body in (("/candidate",{"idea":"新书","state":"queued"}),
                           ("/approve",{}),("/resume",{}),("/reveal",{"path":"../../a"}),
                           ("/start_production",{}),("/publish",{})):
            self.assertEqual(self.request(name,body)[0],400)
        self.assertEqual(self.store.all(),[])

    def test_local_candidate_is_a_draft_and_needs_a_real_button(self):
        data={"idea":"为什么月亮会跟着我走","requirements":"孩子先开口"}
        status, result = self.request("/candidate",data)
        self.assertEqual(status,200)
        self.assertTrue(result["created"])
        second=self.request("/candidate",data)[1]
        self.assertEqual(second["id"],result["id"])
        self.assertFalse(second["created"])
        job, = self.store.all()
        self.assertEqual(job["state"],"draft")
        self.assertNotIn("episode",job)
        self.assertEqual(self.request("/resume",{"id":job["id"]})[0],400)
        self.assertEqual(self.request("/intake",{"closed":True})[0],200)
        self.assertTrue(self.request("")[1]["service"]["intake_closed"])
        self.assertNotIn(job["nonce"],str(self.request("")[1]))
        self.assertFalse(self.store.content.exists())

    def test_media_whitelist_and_download_ranges(self):
        for name in ("/asset/../state/story-service/jobs.sqlite","/asset/video/release.json",
                     "/asset/%2e%2e%2fbroken","/asset/a%00b"):
            self.assertEqual(self.request(name)[0],404)
        prefix="2026-12-23/xiaoman-blue-test"
        ep = self.store.content/prefix
        folder=ep/"video/review/cut-01/deliverables-staging/videos"
        folder.mkdir(parents=True)
        (ep/"episode_script.json").write_text(json.dumps({**server.STORY,"slug":ep.name,"episode":"EP05"}))
        (folder/"EP05-42s-test.mp4").write_bytes(b"1234567890")
        url=f"/asset/{prefix}/video/review/cut-01/deliverables-staging/videos/EP05-42s-test.mp4"
        self.assertEqual(self.request(url, headers={"Range":"bytes=1-3"}),(206,b"234"))

    def test_models_settings_endpoint_enforces_local_auth_and_audio_allowlist(self):
        valid = {
            "draft": {"backend": "codex", "model": "gpt-6.2-astra"},
            "movie": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
            "audit": {"backend": "agy", "model": "gemini-4-neon-xhigh"},
        }
        self.assertEqual(self.request("/models", valid, {})[0], 403)
        status, snap = self.request("")
        self.assertEqual(status, 200)
        models_meta = snap["service"]["models"]
        self.assertEqual(models_meta["routing"]["draft"], {"backend": "codex", "model": ""})
        self.assertEqual(models_meta["routing"]["audit"], {"backend": "codex", "model": "gpt-6.3-astra"})
        self.assertEqual(models_meta["default_models"]["agy"]["movie"], "gemini-4-neon-xhigh")
        self.assertNotIn("/Users/", json.dumps(snap))

        for bad in (
            {"draft": {"backend": "codex", "model": ""}},
            {**valid, "audit": {"backend": "agy", "model": "claude-opus-5-5-high"}},
            {**valid, "audit": {"backend": "agy", "model": "gemini-pro-orchestrator-neon"}},
            {**valid, "audit": {"backend": "codex", "model": "gpt-6.2-sol"}},
            {**valid, "audit": {"backend": "codex", "model": ""}},
            {**valid, "draft": {"backend": "unknown", "model": "x"}},
            {**valid, "extra": {"backend": "codex", "model": ""}},
        ):
            self.assertEqual(self.request("/models", bad)[0], 400, bad)

        code, saved = self.request("/models", valid)
        self.assertEqual(code, 200)
        self.assertEqual(saved["routing"], valid)
        self.assertEqual(self.request("")[1]["service"]["models"]["routing"], valid)


if __name__ == "__main__":
    unittest.main()
