"""Authenticated loopback protocol. The UI always reads a snapshot, never waits on cloud I/O."""

import hmac
import json
import secrets
import socket
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, Queue

from cloud import LoginError
from devices import key, requires_confirm, validate

HOST, PORT = "127.0.0.1", 39861
URL = f"http://{HOST}:{PORT}/status"
LIMIT = 125 * 1024
PACK_RESERVE = 192


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def public(item):
    return {k: v for k, v in item.items() if not k.startswith("_") and k != "props"}


def pack(adapter, warn=""):
    snap = dict(
        v=1,
        bridgeVersion="1.5.3",
        state="ready",
        snapshotId=secrets.token_urlsafe(12),
        account=adapter.account,
        demo=adapter.demo,
        at=int(time.time()),
        message=warn,
        complete=not bool(warn),
        totalDevices=len(adapter.devices),
        homes=adapter.homes,
        scenes=[public(s) for s in adapter.scenes],
        devices=[],
        schemas={},
    )
    # Reserve space for a truncation warning and the receipt added by Hub.read.
    used = len(encode(snap))
    while used + 5000 > LIMIT and snap["scenes"]:
        used -= len(encode(snap["scenes"].pop()))
        snap["complete"] = False
        snap["message"] = "达到岛仔容量上限，部分数据未显示"
    used = len(encode(snap))
    if used + PACK_RESERVE > LIMIT:
        return {"state": "error", "message": "家庭列表过大", "complete": False,
                "snapshotId": snap["snapshotId"], "totalDevices": len(adapter.devices)}
    for raw in adapter.devices:
        d = public(raw)
        props = [dict(p, requiresConfirm=requires_confirm(raw, p)) if p.get("write") else p
                 for p in raw["props"]]
        while True:
            schema = [{k: v for k, v in p.items() if k != "value"} for p in props]
            ref = key(schema)
            d.update(schema=ref, values=[p.get("value") for p in props])
            cost = len(encode(d)) + 1
            if ref not in snap["schemas"]:
                cost += len(encode(schema)) + len(ref) + 4
            if used + cost + PACK_RESERVE <= LIMIT:
                snap["schemas"].setdefault(ref, schema)
                snap["devices"].append(d)
                used += cost
                break
            snap["complete"] = False
            snap["message"] = "达到岛仔容量上限，部分数据未显示"
            if not props:
                break
            props = props[: len(props) // 2]
    # Accounting above is incremental; validate the exact encoded payload and
    # drop trailing devices if JSON escaping/overhead crossed the limit.
    while len(encode(snap)) > LIMIT and snap["devices"]:
        snap["devices"].pop()
        snap["complete"] = False
        snap["message"] = "达到岛仔容量上限，部分数据未显示"
        used_refs = {d["schema"] for d in snap["devices"]}
        snap["schemas"] = {ref: schema for ref, schema in snap["schemas"].items() if ref in used_refs}
    if len(encode(snap)) > LIMIT:
        return {"state": "error", "message": "家庭列表过大", "complete": False,
                "snapshotId": snap["snapshotId"], "totalDevices": len(adapter.devices)}
    return snap


def resolve(data, devices, scenes):
    if not isinstance(data, dict):
        raise ValueError()
    target = data.get("id")
    if data.get("op") == "scene" and data.get("confirm") is True:
        for scene in scenes:
            if scene["id"] == target:
                return scene, None, None
    if data.get("op") == "set" and "value" in data:
        for d in devices:
            if d["id"] == target and d["online"] is True:
                for p in d["props"]:
                    if p["id"] == data.get("prop") and validate(p, data["value"]):
                        if requires_confirm(d, p) and data.get("confirm") is not True:
                            raise ValueError()
                        return d, p, data["value"]
    raise ValueError()


class Hub:
    def __init__(self, token):
        self.token = token
        self.lock = threading.Lock()
        self.changed = threading.Condition(self.lock)
        self.session = 0
        self.snapshot = {"state": "login", "message": "请在米家桥接程序中扫码"}
        self.worker = self.receipt = None
        self.times = deque()
        self.login_request = False
        self.login_request_at = 0.0
        self.login_dialog = False

    def switch(self, adapter=None, token=None):
        with self.changed:
            self.session += 1
            if self.worker:
                self.worker.stop.set()
            self.worker = None
            if token:
                self.token = token
            self.receipt = None
            self.login_request = False
            self.login_request_at = 0.0
            self.snapshot = {"state": "login", "message": "请在米家桥接程序中扫码"}
            if adapter:
                self.snapshot = {"state": "sync", "message": "正在同步家庭与设备"}
                self.worker = Worker(self, adapter)
                self.worker.start()
            self.changed.notify_all()

    def read(self, token):
        with self.lock:
            if not hmac.compare_digest(token, self.token):
                return 401, {"message": "请重新配对"}
            return 200, dict(self.snapshot, receipt=self.receipt, loginAvailable=True)

    def submit(self, token, data):
        with self.lock:
            if not hmac.compare_digest(token, self.token):
                return 401, {"message": "请重新配对"}
            if isinstance(data, dict) and data == {"op": "login"}:
                now = time.monotonic()
                if self.receipt and self.receipt.get("state") == "pending":
                    return 409, {"message": "设备操作进行中，请稍后重试"}
                if self.login_request or self.login_dialog or now - self.login_request_at < 2:
                    return 429, {"message": "登录窗口请求过快，请稍后重试"}
                self.login_request = True
                self.login_request_at = now
                return 202, {"op": "login", "message": "已请求打开登录窗口"}
            if self.login_request or self.login_dialog:
                return 409, {"message": "请先完成登录确认"}
            now = time.monotonic()
            s = self.snapshot
            if not self.worker or s.get("state") != "ready" or abs(time.time() - s["at"]) > 75:
                return 409, {"message": "状态已过期，请等待同步"}
            if not isinstance(data, dict) or data.get("account") != s["account"]:
                return 400, {"message": "家庭已变化，请重试"}
            try:
                visible = [dict(d, props=s["schemas"][d["schema"]]) for d in s["devices"]]
                resolve(data, visible, s["scenes"])
            except (ValueError, TypeError, OverflowError):
                return 400, {"message": "设备离线或参数无效"}
            while self.times and now - self.times[0] >= 60:
                self.times.popleft()
            if len(self.times) >= 10:
                return 429, {"message": "操作过快，请稍后重试"}
            if self.receipt and self.receipt["state"] == "pending":
                return 409, {"message": "上一条指令尚未完成"}
            self.times.append(now)
            ref = secrets.token_hex(6)
            self.receipt = dict(ref=ref, state="pending", message="正在发送指令")
            self.worker.jobs.put((ref, data, now))
            return 202, dict(self.receipt)

    def wait_for_receipt(self, ref, timeout=1.4):
        """Wait for one accepted command without holding the hub lock while idle."""
        deadline = time.monotonic() + timeout
        with self.changed:
            session = self.session
            if not self.receipt or self.receipt.get("ref") != ref:
                return None
            while self.session == session:
                receipt = self.receipt
                if receipt and receipt.get("ref") == ref and receipt.get("state") != "pending":
                    return dict(receipt)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.changed.wait(remaining)
            return None

    def take_login_request(self):
        """Transfer a queued login request to the UI thread exactly once."""
        with self.lock:
            if not self.login_request or self.login_dialog:
                return False
            self.login_request = False
            self.login_dialog = True
            return True

    def finish_login_request(self):
        with self.lock:
            self.login_dialog = False

    def reset_pairing(self, token):
        with self.lock:
            self.token = token
            self.login_request = False
            self.login_request_at = 0.0


class Worker(threading.Thread):
    def __init__(self, hub, adapter):
        super().__init__(daemon=True)
        self.hub, self.adapter = hub, adapter
        self.jobs, self.stop = Queue(), threading.Event()

    def run(self):
        a = self.adapter
        delay = 2
        next_poll = 0
        last_warn = ""
        try:
            while not self.stop.is_set():
                try:
                    if time.monotonic() >= next_poll and self.jobs.empty():
                        last_warn = a.poll()
                        snap = pack(a, last_warn)
                        with self.hub.lock:
                            if self.stop.is_set():
                                return
                            self.hub.snapshot = snap
                        delay, next_poll = 2, time.monotonic() + (5 if "识别" in last_warn else 15)
                    ref, data, queued = self.jobs.get(timeout=0.5)
                except Empty:
                    continue
                except Exception as exc:
                    msg = (
                        "授权已失效，请重新扫码" if isinstance(exc, LoginError) else "同步失败，正在重连"
                    )
                    with self.hub.lock:
                        if self.stop.is_set():
                            return
                        self.hub.snapshot = {"state": "error", "message": msg}
                        if self.hub.receipt and self.hub.receipt["state"] == "pending":
                            self.hub.receipt.update(state="error", message="同步中断，未执行")
                        self.hub.changed.notify_all()
                    while not self.jobs.empty():
                        self.jobs.get_nowait()
                    self.stop.wait(delay)
                    delay = min(delay * 2, 60)
                    continue
                result = dict(ref=ref, state="error", message="指令未确认，请检查米家")
                updated = None
                try:
                    args = resolve(data, a.devices, a.scenes)
                    if self.stop.is_set():
                        return
                    if time.monotonic() - queued < 12:
                        a.execute(*args)
                        result.update(state="ok", message="已提交，正在核对状态")
                        device, prop, value = args
                        if prop and prop["read"]:
                            actual = (
                                prop.get("value") if a.demo else a.verify(device, prop, value, self.stop)
                            )
                            if actual is not None:
                                prop["value"] = actual
                                updated = pack(a, last_warn)
                                result.update(actual=actual, id=device["id"], prop=prop["id"], account=a.account)
                            if actual is not None and actual == value:
                                result.update(state="confirmed", message="设备状态已更新")
                            else:
                                result.update(state="unconfirmed", message="设备尚未确认，请稍后核对")
                    else:
                        result.update(message="等待超时，未执行")
                except Exception:
                    result.update(state="error", message="指令未确认，请检查米家")
                with self.hub.lock:
                    if self.stop.is_set():
                        return
                    if updated is not None:
                        updated["at"] = self.hub.snapshot["at"]
                        self.hub.snapshot = updated
                        if result.get("state") == "confirmed":
                            result["snapshotId"] = updated["snapshotId"]
                    self.hub.receipt = result
                    if result["state"] != "pending":
                        self.hub.changed.notify_all()
                next_poll = time.monotonic() + (0 if a.demo else 1)
        finally:
            a.close()


class Server(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def handle_error(self, request, client_address):
        pass


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = "Isle", ""
    timeout = 4

    def log_message(self, *args):
        pass

    def reply(self, code, data):
        body = encode(data)
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authenticate(self):
        host, port = self.server.server_address
        auth = self.headers.get("Authorization", "")
        if (
            self.headers.get("Origin")
            or self.headers.get("Host") != f"{host}:{port}"
            or not auth.startswith("Bearer ")
            or not auth.isascii()
        ):
            self.reply(401, {"message": "需要配对"})
            return None
        return auth[7:]

    def do_GET(self):
        token = self.authenticate()
        if token is not None:
            if self.path != "/status":
                return self.reply(404, {})
            self.reply(*self.server.hub.read(token))

    def do_POST(self):
        token = self.authenticate()
        if token is None:
            return
        if self.path != "/control":
            return self.reply(404, {})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < length <= 8192:
                raise ValueError()
            data = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.reply(400, {"message": "请求格式有误"})
        code, body = self.server.hub.submit(token, data)
        fast_readback = (
            isinstance(data, dict)
            and data.get("fastReadback") is True
            and data.get("op") in ("set", "scene")
        )
        if code == 202 and fast_readback:
            terminal = self.server.hub.wait_for_receipt(body["ref"])
            if terminal is not None:
                body = terminal
        self.reply(code, body)


def serve(hub, port=PORT):
    server = Server((HOST, port), Handler)
    server.hub = hub
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server
