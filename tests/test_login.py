"""Synthetic tests for the authenticated plugin-to-bridge login request."""

import sys
import unittest
from pathlib import Path

BRIDGE_DIR = Path(__file__).resolve().parents[1] / "bridge"
sys.path.insert(0, str(BRIDGE_DIR))

import service  # noqa: E402


class LoginRequestTests(unittest.TestCase):
    def setUp(self):
        self.hub = service.Hub("pairing-token")

    def test_authenticated_reads_always_advertise_login(self):
        for snapshot in (
            {"state": "login", "message": "请登录"},
            {"state": "sync", "message": "同步中"},
            {"state": "error", "message": "错误"},
            {"state": "ready", "message": "完成"},
        ):
            self.hub.snapshot = snapshot
            status, body = self.hub.read("pairing-token")
            self.assertEqual(status, 200)
            self.assertTrue(body["loginAvailable"])

        self.assertEqual(self.hub.read("wrong-token")[0], 401)

    def test_login_request_is_available_before_login_and_taken_once(self):
        status, body = self.hub.submit("pairing-token", {"op": "login"})

        self.assertEqual(status, 202)
        self.assertEqual(body, {"op": "login", "message": "已请求打开登录窗口"})
        self.assertTrue(self.hub.take_login_request())
        self.assertFalse(self.hub.take_login_request())
        self.assertIsNone(self.hub.receipt)

    def test_login_request_requires_exact_shape_and_token(self):
        self.assertEqual(self.hub.submit("wrong-token", {"op": "login"})[0], 401)
        self.assertEqual(self.hub.submit("pairing-token", {"op": "login", "id": "x"})[0], 409)
        self.assertEqual(self.hub.submit("pairing-token", {"op": "LOGIN"})[0], 409)
        self.assertFalse(self.hub.login_request)

    def test_login_request_is_throttled_and_cleared_on_switch(self):
        self.assertEqual(self.hub.submit("pairing-token", {"op": "login"})[0], 202)
        self.assertEqual(self.hub.submit("pairing-token", {"op": "login"})[0], 429)

        self.hub.switch(token="new-token")

        self.assertFalse(self.hub.take_login_request())
        self.assertEqual(self.hub.submit("new-token", {"op": "login"})[0], 202)

    def test_pending_device_operation_rejects_login_without_changing_receipt(self):
        receipt = {"ref": "abc", "state": "pending", "message": "设备操作进行中"}
        self.hub.receipt = receipt.copy()

        status, body = self.hub.submit("pairing-token", {"op": "login"})

        self.assertEqual(status, 409)
        self.assertEqual(body["message"], "设备操作进行中，请稍后重试")
        self.assertEqual(self.hub.receipt, receipt)
        self.assertFalse(self.hub.login_request)


    def test_login_dialog_blocks_control_until_closed(self):
        self.assertEqual(self.hub.submit("pairing-token", {"op": "login"})[0], 202)
        self.assertTrue(self.hub.take_login_request())
        status, body = self.hub.submit("pairing-token", {"op": "set"})
        self.assertEqual(status, 409)
        self.assertIn("登录确认", body["message"])
        self.hub.finish_login_request()
        self.assertFalse(self.hub.login_dialog)

    def test_reset_pairing_drops_queued_login(self):
        self.hub.submit("pairing-token", {"op": "login"})
        self.hub.reset_pairing("replacement")
        self.assertFalse(self.hub.take_login_request())
        self.assertEqual(self.hub.submit("pairing-token", {"op": "login"})[0], 401)


if __name__ == "__main__":
    unittest.main()
