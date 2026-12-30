"""Exercise the loopback API and real worker with a delayed, memory-only device."""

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


class LoopbackTest(unittest.TestCase):
    def test_delayed_heater(self):
        release = threading.Event()

        class DelayedDemo(Demo):
            def execute(self, device, prop, value):
                if not release.wait(5):
                    raise TimeoutError()
                super().execute(device, prop, value)

        token = secrets.token_hex(24)
        hub = Hub(token)
        server = serve(hub, port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(hub.switch)
        self.addCleanup(release.set)
        hub.switch(DelayedDemo())

        def request(command=None):
            conn = HTTPConnection(*server.server_address, timeout=3)
            headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
            try:
                if command is None:
                    conn.request("GET", "/status", headers=headers)
                else:
                    conn.request("POST", "/control", json.dumps(command), headers)
                response = conn.getresponse()
                return response.status, json.loads(response.read())
            finally:
                conn.close()

        def wait_for(predicate):
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                status, snapshot = request()
                self.assertEqual(status, 200)
                if predicate(snapshot):
                    return snapshot
                time.sleep(0.02)
            self.fail("Timed out waiting for the demo worker")

        before = wait_for(lambda s: s["state"] == "ready")
        heater = next(d for d in before["devices"] if d["kind"] == "暖气")
        schema = before["schemas"][heater["schema"]]
        index = next(i for i, p in enumerate(schema) if p["key"] == "on")
        self.assertTrue(schema[index]["requiresConfirm"])
        cmd = dict(account=before["account"], op="set", id=heater["id"], prop=schema[index]["id"], value=True)
        self.assertEqual(request(cmd)[0], 400)
        cmd["confirm"] = True
        code, ack = request(cmd)
        self.assertEqual(code, 202)
        self.assertEqual(request(cmd)[0], 409)
        pending = request()[1]
        self.assertEqual(pending["receipt"]["state"], "pending")
        self.assertEqual(pending["snapshotId"], before["snapshotId"])
        release.set()
        after = wait_for(lambda s: s["receipt"]["state"] == "confirmed")
        self.assertEqual(after["receipt"]["ref"], ack["ref"])
        self.assertNotEqual(after["snapshotId"], before["snapshotId"])
        updated = next(d for d in after["devices"] if d["id"] == heater["id"])
        self.assertIs(heater["values"][index], False)
        self.assertIs(updated["values"][index], True)
