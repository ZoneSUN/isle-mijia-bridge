"""Regression tests for the local bridge protocol; all data is synthetic."""

import sys
import unittest
from pathlib import Path
from queue import Queue

BRIDGE_DIR = Path(__file__).resolve().parents[1] / "bridge"
sys.path.insert(0, str(BRIDGE_DIR))

import service  # noqa: E402


class FakeAdapter:
    account = "fake-account"
    demo = True
    homes = [{"id": "home-1", "name": "测试家庭"}]
    scenes = []

    def __init__(self, devices):
        self.devices = devices


def prop(pid, key, requires_confirm, value=False):
    return {
        "id": pid,
        "key": key,
        "label": key,
        "type": "bool",
        "read": True,
        "write": True,
        "requiresConfirm": requires_confirm,
        "value": value,
    }


def device(did="lamp", kind="灯光", properties=None):
    return {
        "id": did,
        "name": did,
        "home": "home-1",
        "online": True,
        "kind": kind,
        "props": properties or [prop("on", "on", False)],
    }


class PackTests(unittest.TestCase):
    def test_pack_marks_truncation_and_has_string_snapshot_id(self):
        # A large number of unique schemas reliably exceeds the 125 KiB budget.
        devices = []
        for index in range(140):
            properties = [
                {
                    "id": f"property-{index}",
                    "key": f"unknown-{index}",
                    "label": "属性" + ("很长" * 80),
                    "type": "string",
                    "read": True,
                    "write": False,
                    "requiresConfirm": False,
                    "value": "数据" * 120,
                }
            ]
            devices.append(device(f"device-{index}", properties=properties))

        snapshot = service.pack(FakeAdapter(devices))

        self.assertIs(type(snapshot.get("complete")), bool)
        self.assertFalse(snapshot["complete"])
        self.assertIsInstance(snapshot.get("snapshotId"), str)
        self.assertTrue(snapshot["snapshotId"])
        self.assertIn("部分数据未显示", snapshot["message"])


class ResolveTests(unittest.TestCase):
    def test_current_property_requires_confirmation(self):
        d = device(properties=[prop("heat", "target-temperature", True)])
        with self.assertRaises(ValueError):
            service.resolve(
                {"op": "set", "id": "lamp", "prop": "heat", "value": True}, [d], []
            )
        self.assertEqual(
            service.resolve(
                {
                    "op": "set",
                    "id": "lamp",
                    "prop": "heat",
                    "value": True,
                    "confirm": True,
                },
                [d],
                [],
            )[2],
            True,
        )

    def test_risk_is_rechecked_from_resolved_property(self):
        # The submitted request cannot downgrade the risk bit from a stale UI.
        d = device("heater", "暖气", [prop("on", "on", True)])
        with self.assertRaises(ValueError):
            service.resolve(
                {"op": "set", "id": "heater", "prop": "on", "value": True}, [d], []
            )

    def test_light_is_low_risk_and_unknown_outlet_is_high_risk(self):
        light = device("light", "灯光", [prop("on", "on", False)])
        result = service.resolve(
            {"op": "set", "id": "light", "prop": "on", "value": True}, [light], []
        )
        self.assertEqual(result[0]["id"], "light")

        outlet = device("socket", "插座", [prop("custom", "vendor-switch", True)])
        with self.assertRaises(ValueError):
            service.resolve(
                {"op": "set", "id": "socket", "prop": "custom", "value": True},
                [outlet],
                [],
            )


class HubSubmitTests(unittest.TestCase):
    def make_hub(self):
        hub = service.Hub("token")
        hub.snapshot = {
            "state": "ready",
            "at": __import__("time").time(),
            "account": "fake-account",
            "complete": True,
            "snapshotId": "snap-1",
            "devices": [{"id": "lamp", "kind": "灯光", "online": True, "schema": "schema-1"}],
            "schemas": {"schema-1": [prop("on", "on", False)]},
            "scenes": [],
        }
        hub.worker = type("WorkerStub", (), {"jobs": Queue()})()
        return hub

    def test_busy_rejects_second_write_without_queueing_it(self):
        hub = self.make_hub()
        first = {"account": "fake-account", "op": "set", "id": "lamp", "prop": "on", "value": True}
        second = {"account": "fake-account", "op": "set", "id": "lamp", "prop": "on", "value": False}

        status, receipt = hub.submit("token", first)
        self.assertEqual(status, 202)
        self.assertEqual(receipt["state"], "pending")
        queued = hub.worker.jobs.qsize()

        status, body = hub.submit("token", second)

        self.assertEqual(status, 409)
        self.assertEqual(body["message"], "上一条指令尚未完成")
        self.assertEqual(hub.worker.jobs.qsize(), queued)


if __name__ == "__main__":
    unittest.main()
