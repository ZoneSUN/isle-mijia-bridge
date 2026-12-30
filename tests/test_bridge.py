import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
import requests
from cloud import Client, Cloud
from demo import Demo
from devices import Energy, capabilities, validate
from service import Hub, encode, pack, serve, time
from vault import Vault


def wait_for(fn):
    for _ in range(100):
        if fn():
            return
        time.sleep(0.025)
    raise TimeoutError()


class BridgeTests(unittest.TestCase):
    def test_account_change_isolates_pairing_cache_and_late_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            v = Vault(Path(tmp) / "session.dat")
            first = v.data["token"]
            self.assertFalse(v.replace_session({"userId": "100"}))
            v.save(energy={"sensor": 3})
            self.assertFalse(v.replace_session({"userId": 100}))
            self.assertEqual(v.data["token"], first)
            self.assertEqual(v.data["energy"]["sensor"], 3)
            old_save = v.writer()
            self.assertTrue(v.replace_session({"userId": "200"}))
            old_save(auth={"userId": "100"}, energy={"sensor": 7})
            reloaded = Vault(v.path)
            self.assertNotEqual(reloaded.data["token"], first)
            self.assertEqual(reloaded.data["auth"]["userId"], "200")
            self.assertEqual(reloaded.data["energy"], {})
            self.assertEqual(Hub(reloaded.data["token"]).read(first)[0], 401)

    def test_duplicate_launch_requests_existing_window_unless_minimized(self):
        import background
        from unittest.mock import patch
        with patch.object(background, "open_event", return_value=(1, True)), \
             patch.object(background, "kernel") as api, patch.object(background.subprocess, "call") as launch:
            background.supervise(True)
            api.SetEvent.assert_not_called()
            background.supervise(False)
            api.SetEvent.assert_called_once_with(1)
            self.assertEqual(api.CloseHandle.call_count, 2)
            launch.assert_not_called()

    def test_reconnect_after_network_loss(self):
        hub = Hub("test")
        demo = Demo()
        demo.poll = Mock(side_effect=[ConnectionError(), ""])
        hub.switch(demo)
        self.addCleanup(hub.switch)
        wait_for(lambda: hub.snapshot["state"] == "error")
        wait_for(lambda: hub.snapshot["state"] == "ready")
        self.assertEqual(demo.poll.call_count, 2)

    def test_restart_only_after_failure(self):
        import background
        from unittest.mock import patch
        with patch.object(background, "open_event", return_value=(1, False)), \
             patch.object(background, "kernel"), patch.object(background.time, "sleep") as pause, \
             patch.object(background.subprocess, "call", side_effect=[1, 1, 0]) as launch:
            background.supervise(False)
            self.assertEqual(launch.call_count, 3)
            self.assertEqual([c.args[0] for c in pause.call_args_list], [2, 4])
            self.assertIn("--minimized", launch.call_args.args[0])

    def test_vault_refresh_and_logout(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "session.dat"
            v = Vault(file)
            auth = {"serviceToken": "not-a-real-token", "cUserId": "hello", "userId": "100"}
            writer = v.writer()
            client = Client(auth, writer)
            client._save_auth_data()
            self.assertFalse(client.auth_data_path.exists())
            self.assertNotIn(b"not-a-real-token", file.read_bytes())
            self.assertEqual(Vault(file).data["auth"]["userId"], "100")
            old = v.data["token"]
            v.reset()
            writer(auth=auth)
            self.assertNotEqual(old, Vault(file).data["token"])
            self.assertFalse(Vault(file).data["auth"])

    def test_energy_and_gaps(self):
        m = Energy({})
        d = Demo().devices[2]
        t = 1700000000
        m.update(d, t)
        m.update(d, t + 60)
        self.assertEqual(d["day"], 0.0031)
        m.update(d, t + 180)
        self.assertEqual(d["day"], 0.0031)
        m.update(d, t + 86400)
        self.assertEqual(d["day"], 0)

    def test_capabilities(self):
        def prop(i, k, fmt="uint16", access=None, **kw):
            return {
                "iid": i,
                "type": "urn:miot-spec-v2:property:" + k + ":01",
                "format": fmt,
                "access": access or ["read", "write"],
                **kw,
            }

        raw = {
            "type": "urn:miot-spec-v2:device:light:01",
            "services": [
                {
                    "type": "urn:miot-spec-v2:service:light:01",
                    "iid": 2,
                    "properties": [
                        prop(1, "on", "bool"),
                        prop(2, "brightness", **{"value-range": [1, 100, 1]}),
                        prop(
                            3,
                            "mode",
                            access=["write"],
                            **{"value-list": [{"value": 5, "description": "Reading"}]},
                        ),
                        prop(4, "temperature", access=["read"]),
                        prop(5, "password", "string"),
                    ],
                }
            ],
        }
        ps = {q["key"]: q for q in capabilities(raw, "灯光")}
        self.assertEqual(len(ps), 4)
        self.assertTrue(validate(ps["on"], True))
        self.assertFalse(validate(ps["on"], 1))
        self.assertFalse(validate(ps["brightness"], 100.5))
        self.assertFalse(validate(ps["brightness"], 1.1))
        self.assertFalse(validate(ps["brightness"], True))
        self.assertTrue(validate(ps["mode"], 5))
        self.assertFalse(validate(ps["mode"], 6))
        self.assertFalse(ps["mode"]["read"])
        self.assertFalse(validate(ps["temperature"], 30))
        self.assertFalse(any(p.get("write") for p in capabilities(raw, "门锁")))

    def test_remote_mapping(self):
        api = Mock()
        api.auth_data = {"userId": "private-uid"}
        api.get_homes_list.return_value = [
            dict(id="100", name="家", roomlist=[dict(name="客厅", id=2, dids=["private-did"])])
        ]
        api.get_devices_list.return_value = [
            dict(did="private-did", name="灯", model="vendor.light.v1", isOnline=True, spec_type="mock")
        ]
        api.get_shared_devices_list.return_value = []
        api.get_scenes_list.return_value = [dict(scene_id="901", name="离家")]
        api.get_devices_prop.return_value = [
            dict(did="private-did", siid=2, piid=1, code=0, value=False)
        ]
        api.set_devices_prop.return_value = {"code": 0}
        c = Cloud(api, Path("."))
        spec = Mock()
        spec.result.return_value = {
            "services": [
                dict(
                    type="urn:miot-spec-v2:service:light:01",
                    iid=2,
                    properties=[
                        dict(
                            iid=1,
                            type="urn:miot-spec-v2:property:on:01",
                            format="bool",
                            access=["read", "write"],
                        )
                    ],
                )
            ]
        }
        c.specs["mock"] = spec
        c.poll()
        d = c.devices[0]
        self.assertEqual(d["room"], "客厅")
        self.assertIs(d["props"][0]["value"], False)
        self.assertNotIn(b"private-", encode(pack(c)))
        c.execute(d, d["props"][0], True)
        api.set_devices_prop.assert_called_once_with(dict(did="private-did", siid=2, piid=1, value=True))
        cached = api.get_devices_prop.return_value[0]
        changed = dict(cached, value=True)
        api._request.side_effect = [[cached], [changed], [changed]]
        stop = Mock()
        stop.wait.return_value = False
        self.assertIs(c.verify(d, d["props"][0], True, stop), True)
        c.poll()
        self.assertIs(d["props"][0]["value"], True)
        self.assertEqual(api.set_devices_prop.call_count, 1)
        api.run_scene.return_value = True
        c.execute(c.scenes[0], None, None)
        api.run_scene.assert_called_once_with("901", "100")
        api.set_devices_prop.return_value = {"code": -10007}
        self.assertRaises(ValueError, c.execute, d, d["props"][0], True)
        c.close()

    def test_limit(self):
        demo = Demo()
        for n in range(1200):
            d = copy.deepcopy(demo.devices[0])
            d["id"] = str(n)
            demo.devices.append(d)
        s = pack(demo)
        self.assertLess(len(encode(s)), 128 * 1024)
        self.assertIn("上限", s["message"])

    @unittest.skipUnless((ROOT / "plugins/isle.mijia/main.js").exists(), "Requires the plugin checkout")
    def test_js_to_http(self):
        hub = Hub("local-js-test")
        server = serve(hub, 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(hub.switch)
        hub.switch(Demo())
        wait_for(lambda: hub.snapshot["state"] == "ready")
        subprocess.run(
            ["node", "tests/loopback.cjs", str(server.server_port)], cwd=ROOT, check=True, timeout=10
        )
        self.assertEqual(hub.snapshot["devices"][1]["values"][1], 26.5)

    def test_loopback(self):
        h = Hub("local-testing-only")
        server = serve(h, 0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(h.switch)
        base = "http://127.0.0.1:" + str(server.server_port)
        conn = requests.Session()
        conn.trust_env = False
        self.addCleanup(conn.close)

        def get():
            return conn.get(base + "/status", timeout=2)

        def post(obj):
            return conn.post(base + "/control", json=obj, timeout=2)

        self.assertEqual(get().status_code, 401)
        conn.headers["Authorization"] = "Bearer " + h.token
        self.assertEqual(get().json()["state"], "login")
        self.assertEqual(
            conn.get(base + "/status", headers={"Origin": "https://example.org"}, timeout=2).status_code,
            401,
        )
        h.switch(Demo())
        wait_for(lambda: h.snapshot["state"] == "ready")
        cmd = dict(op="set", id="d0", prop="p2_2", value=35, account="demo")
        for bad in [
            dict(value=101),
            dict(id="nobody"),
            dict(account="old"),
            dict(id="d9", prop="p2_1", value=True),
            dict(id="d4", prop="p2_1", value=1),
            dict(op="scene", id="s2"),
            dict(prop="p2_4", value=50),
        ]:
            self.assertEqual(post(dict(cmd, **bad)).status_code, 400)
        self.assertEqual(post(cmd).status_code, 202)
        wait_for(lambda: h.snapshot["devices"][0]["values"][1] == 35)
        self.assertEqual(get().json()["receipt"]["state"], "confirmed")
        self.assertEqual(post(dict(op="scene", id="s2", account="demo", confirm=True)).status_code, 202)
        wait_for(lambda: h.snapshot["devices"][0]["values"][0] is False)
        h.times.extend([time.monotonic()] * 10)
        self.assertEqual(post(cmd).status_code, 429)
        h.switch()
        self.assertEqual(post(cmd).status_code, 409)
        self.assertNotIn("devices", get().json())
