"""Fast readback behavior over the authenticated loopback protocol."""

import json
import secrets
import sys
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
from demo import Demo
from service import Hub, serve


class FastReplyTests(unittest.TestCase):
    def setUp(self):
        self.token = secrets.token_hex(24)
        self.hub = Hub(self.token)
        self.server = serve(self.hub, port=0)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.hub.switch)
        self.hub.switch(Demo())

    def request(self, method="GET", body=None, timeout=4):
        conn = HTTPConnection(*self.server.server_address, timeout=timeout)
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        try:
            payload = json.dumps(body) if body is not None else None
            conn.request(method, "/status" if method == "GET" else "/control", payload, headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def ready(self):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            status, snapshot = self.request()
            if status == 200 and snapshot.get("state") == "ready":
                return snapshot
            time.sleep(0.01)
        self.fail("demo snapshot did not become ready")

    def command(self, snapshot, op="set"):
        if op == "scene":
            return {"account": snapshot["account"], "op": "scene", "id": "s1", "confirm": True}
        lamp = next(d for d in snapshot["devices"] if d["name"] == "客厅主灯")
        schema = snapshot["schemas"][lamp["schema"]]
        prop = next(p for p in schema if p["key"] == "on")
        return {"account": snapshot["account"], "op": "set", "id": lamp["id"], "prop": prop["id"], "value": False}

    def test_fast_set_returns_verified_data_and_new_snapshot(self):
        before = self.ready()
        command = self.command(before)
        command["fastReadback"] = True
        status, receipt = self.request("POST", command)
        self.assertEqual(status, 202)
        self.assertEqual(receipt["state"], "confirmed")
        self.assertEqual(receipt["actual"], False)
        self.assertEqual(receipt["id"], command["id"])
        self.assertEqual(receipt["prop"], command["prop"])
        self.assertEqual(receipt["account"], before["account"])
        self.assertNotEqual(receipt["snapshotId"], before["snapshotId"])

    def test_legacy_and_scene_replies_keep_202_terminal_shape(self):
        snapshot = self.ready()
        status, legacy = self.request("POST", self.command(snapshot))
        self.assertEqual(status, 202)
        self.assertIn(legacy["state"], ("pending", "ok", "confirmed", "unconfirmed", "error"))
        scene = self.command(snapshot, "scene")
        scene["fastReadback"] = True
        status, result = self.request("POST", scene)
        self.assertEqual(status, 202)
        self.assertEqual(result["state"], "ok")
        self.assertTrue(result["ref"])
        self.assertIn("message", result)

    def test_timeout_returns_pending_and_worker_finishes_later(self):
        release = threading.Event()

        class SlowDemo(Demo):
            def execute(self, device, prop, value):
                release.wait(1.7)
                super().execute(device, prop, value)

        self.hub.switch(SlowDemo())
        before = self.ready()
        command = self.command(before)
        command["fastReadback"] = True
        started = time.monotonic()
        status, receipt = self.request("POST", command, timeout=3)
        elapsed = time.monotonic() - started
        self.assertEqual(status, 202)
        self.assertEqual(receipt["state"], "pending")
        self.assertGreaterEqual(elapsed, 1.25)
        self.assertLess(elapsed, 1.65)
        release.set()
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            if self.hub.receipt and self.hub.receipt["state"] != "pending":
                break
            time.sleep(0.01)
        self.assertNotEqual(self.hub.receipt["state"], "pending")


if __name__ == "__main__":
    unittest.main()
