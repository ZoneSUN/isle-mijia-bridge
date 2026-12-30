"""Per-user Windows DPAPI storage. No plaintext credentials, including on refresh."""

import ctypes as c
import json
import os
import secrets
import tempfile
import threading
from pathlib import Path


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.c_void_p)]


def dpapi(data: bytes, decrypt=False) -> bytes:
    buf = c.create_string_buffer(data)
    src, dst = Blob(len(data), c.addressof(buf)), Blob()
    crypt = c.WinDLL("crypt32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(c.byref(src), None, None, None, None, 1, c.byref(dst)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(dst.data, dst.size)
    finally:
        c.memset(dst.data, 0, dst.size)
        c.windll.kernel32.LocalFree(c.c_void_p(dst.data))


def atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


class Vault:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.generation = 0
        if self.path.exists():
            self.data = json.loads(dpapi(self.path.read_bytes(), True))
        else:
            self.reset()

    def save(self, **changes):
        with self.lock:
            data = dict(self.data, **changes)
            atomic(self.path, dpapi(json.dumps(data).encode()))
            self.data = data

    def reset(self):
        with self.lock:
            self.generation += 1
            self.data = {}
            self.save(token=secrets.token_urlsafe(32), auth={}, energy={})

    def replace_session(self, auth):
        with self.lock:
            previous = self.data["auth"].get("userId")
            changed = previous is not None and str(previous) != str(auth["userId"])
            self.save(
                auth=auth,
                energy={} if changed else self.data["energy"],
                token=secrets.token_urlsafe(32) if changed else self.data["token"],
            )
            self.generation += 1
            return changed

    def writer(self):
        # A QR scan or a slow request that finishes after logout must stay discarded.
        generation = self.generation

        def persist(**changes):
            with self.lock:
                if generation == self.generation:
                    self.save(**changes)

        return persist
