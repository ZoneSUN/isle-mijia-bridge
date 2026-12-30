"""mijiaAPI 5.0 adapter. Only this process holds the Xiaomi session."""

import logging
import os
import re
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# PyInstaller --windowed has no console. The library checks stdout.isatty() on import.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

from devices import Energy, capabilities, clean, key, kind_of, load_spec, method, number
from mijiaAPI import LoginError, mijiaAPI

logging.getLogger("mijiaAPI").disabled = True


class Client(mijiaAPI):
    def __init__(self, auth, persist):
        # Never consult the library's default ~/.config/.../auth.json.
        super().__init__(str(Path(os.environ["TEMP"]) / str(uuid.uuid4())))
        self.persist = persist
        self.locale = "zh_CN"
        self.service_login_url = (
            "https://account.xiaomi.com/pass/serviceLogin?_json=true&sid=mijia&_locale=zh_CN"
        )
        self.auth_data = dict(auth)
        if auth:
            self._init_session()

    def _init_session(self):
        super()._init_session()
        original = self.session.request

        def bounded(method, url, **opts):
            opts.setdefault("timeout", (4, 10))
            return original(method, url, **opts)

        self.session.request = bounded

    def _save_auth_data(self):
        self.auth_data["saveTime"] = int(time.time() * 1000)
        self.persist(auth=dict(self.auth_data))

    def scan(self, show):
        data = self._get_qr_login_data()
        if not data.get("refreshed"):
            show(data["loginUrl"])
            self._complete_qr_login(data)
        if not self.auth_data.get("serviceToken"):
            raise LoginError(-1, "扫码授权未完成")
        self._save_auth_data()


def rooms(home):
    lookup = {}
    for r in home.get("roomlist") or []:
        room = clean(r.get("name"))
        lookup[str(r.get("id"))] = room
        for did in r.get("dids") or []:
            lookup["d" + str(did)] = room
    return lookup


def online(raw):
    for k in ("isOnline", "is_online", "online"):
        if k in raw:
            return str(raw[k]).lower() in ("true", "1", "online")
    return None


class Cloud:
    demo = False

    def __init__(self, client, cache, energy=None):
        self.api, self.cache = client, cache
        self.energy = Energy(energy or {})
        self.catalog_at = self.save_at = 0
        self.devices, self.homes, self.scenes = [], [], []
        self.account = key("uid", client.auth_data["userId"])
        self.specs = {}
        self.recent = {}
        self.pool = ThreadPoolExecutor(max_workers=4)
        self.warn = ""

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def catalog(self):
        homes, devices, scenes, seen = [], [], [], set()
        self.warn = ""
        rows = self.api.get_homes_list()
        for raw in rows:
            hid = raw["id"]
            home = key(self.account, hid)
            homes.append(dict(id=home, name=clean(raw.get("name")) or "我的家"))
            lookup = rooms(raw)
            for row in self.api.get_devices_list(hid):
                self.add_device(devices, seen, home, lookup, row)
            try:
                for scene in self.api.get_scenes_list(hid):
                    sid = scene.get("scene_id") or scene.get("sceneId") or scene.get("id")
                    if sid is not None:
                        scenes.append(
                            dict(
                                id=key(home, sid),
                                name=clean(scene.get("name") or scene.get("scene_name")) or "手动场景",
                                home=home,
                                _sid=str(sid),
                                _hid=hid,
                            )
                        )
            except Exception:
                self.warn = "场景暂未同步"
        try:
            shared = key(self.account, "shared")
            before = len(devices)
            for row in self.api.get_shared_devices_list():
                self.add_device(devices, seen, shared, {}, row)
            if len(devices) > before:
                homes.append(dict(id=shared, name="共享设备"))
        except Exception:
            self.warn = "部分共享数据暂不可用"
        order = {d["id"]: i for i, d in enumerate(self.devices)}
        devices.sort(key=lambda d: order.get(d["id"], len(order)))
        self.devices, self.homes, self.scenes = devices, homes, scenes
        self.catalog_at = time.monotonic()

    def add_device(self, devices, seen, home, lookup, row):
        if not row.get("did"):
            return
        did = str(row["did"])
        if did in seen:
            return
        seen.add(did)
        urn = row.get("spec_type") or row.get("specType") or ""
        model = clean(row.get("model"), 55)
        room_id = str(row.get("room_id", row.get("roomId", "")))
        room = clean(
            row.get("room_name") or row.get("roomName") or lookup.get("d" + did) or lookup.get(room_id)
        )
        state = online(row)
        # MIoT split switches expose a virtual DID, but address the corresponding
        # service on the physical switch for property reads and writes.
        channel = re.fullmatch(r"(.+)\.s([1-9][0-9]*)", did)
        devices.append(
            dict(
                id=key(self.account, did),
                home=home,
                room=room or "未分房间",
                kind=kind_of(urn, model),
                name=clean(row.get("name")) or model or "设备",
                model=model,
                online=state,
                props=[],
                _did=channel[1] if channel else did,
                _channel=channel[2] if channel else None,
                _urn=urn,
                _online=state,
            )
        )
        if urn and urn not in self.specs:
            self.specs[urn] = self.pool.submit(load_spec, urn, self.cache)

    def poll(self):
        if not self.catalog_at or time.monotonic() - self.catalog_at >= 120:
            self.catalog()
        queries, targets = [], {}
        warn = self.warn
        for d in self.devices:
            d["online"] = d["_online"]
            task = self.specs.get(d["_urn"])
            if not d["props"] and task:
                if not task.done():
                    warn = "正在识别设备能力"
                else:
                    try:
                        spec = task.result()
                        if d["_channel"]:
                            spec = dict(
                                spec,
                                services=[
                                    svc
                                    for svc in spec.get("services", [])
                                    if str(svc["iid"]) == d["_channel"]
                                ],
                            )
                        d["props"] = capabilities(spec, d["kind"])
                    except Exception:
                        warn = "部分设备规格不可用"
                        self.specs.pop(d["_urn"], None)
            if d["online"] is False:
                continue
            for p in d["props"]:
                if p["read"]:
                    p.pop("value", None)
                    query = method(d["_did"], p)
                    k = (d["_did"], query["siid"], query["piid"])
                    if k not in targets:
                        queries.append(query)
                    targets.setdefault(k, []).append((d, p))
        failures = 0
        read_values = set()
        self.recent = {k: expiry for k, expiry in self.recent.items() if expiry > time.monotonic()}
        for offset in range(0, len(queries), 20):
            try:
                replies = self.api.get_devices_prop(queries[offset : offset + 20])
            except LoginError:
                raise
            except Exception:
                failures += 1
                continue
            # A cached cloud response can lag behind a successful direct read.
            for row in replies or []:
                k = (str(row.get("did")), row.get("siid"), row.get("piid"))
                value = row.get("value")
                for d, p in targets.get(k, []):
                    if row.get("code") == 0 and (type(value) is bool or number(value)):
                        p["value"] = bool(value) if p["type"] == "bool" else value
                        d["online"] = True
                        read_values.add(k)
                    elif row.get("code") in (-10007, -704042001, -704042011):
                        d["online"] = False
        for k in self.recent:
            if k in targets:
                device, prop = targets[k][0]
                val = self.direct_value(device, prop)
                if val is not None:
                    for d, p in targets[k]:
                        p["value"] = val
                    read_values.add(k)
        if targets.keys() - read_values:
            warn = "部分设备读数暂缺"
        if failures:
            if failures * 20 >= len(queries):
                raise ConnectionError()
            warn = "部分设备读数暂缺"
        now = time.time()
        parents = {d["_did"] for d in self.devices if not d["_channel"]}
        for device in self.devices:
            if not device["_channel"] or device["_did"] not in parents:
                self.energy.update(device, now)
        if now - self.save_at >= 60:
            self.api.persist(energy=self.energy.totals)
            self.save_at = now
        return warn

    def direct_value(self, device, prop):
        query = method(device["_did"], prop)
        try:
            rows = self.api._request("/miotspec/prop/get", {"params": [query], "datasource": 2})
            for row in rows:
                if row.get("code") == 0 and all(str(row.get(k)) == str(v) for k, v in query.items()):
                    v = row.get("value")
                    if type(v) is bool or number(v):
                        return bool(v) if prop["type"] == "bool" else v
        except Exception:
            pass
        return None

    def verify(self, d, prop, value, stop):
        for delay in (0.25, 0.7, 1.5):
            if stop.wait(delay):
                return None
            actual = self.direct_value(d, prop)
            if actual is not None and actual == value:
                self.recent[(d["_did"], *map(int, prop["id"][1:].split("_")))] = time.monotonic() + 60
                break
        return actual

    def execute(self, d, prop, value):
        if prop is None:
            result = self.api.run_scene(d["_sid"], d["_hid"])
            if result is False or (
                isinstance(result, dict) and (result.get("code", 0) or result.get("success") is False)
            ):
                raise ValueError("场景未成功执行")
            return
        data = method(d["_did"], prop)
        if prop["type"] == "action":
            res = self.api.run_action({**data, "in": []})
        else:
            res = self.api.set_devices_prop({**data, "value": value})
        if not isinstance(res, dict) or res.get("code") not in (0, 1):
            raise ValueError("设备未接受指令")
