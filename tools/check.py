"""Run from the Mijia directory. Optional argument: the Daozai executable."""

import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path("bridge").resolve()))
from demo import Demo
from service import encode, pack

work = Path("_work")
work.mkdir(exist_ok=True)
sample = pack(Demo())
sample["loginAvailable"] = True
mock = {"sources": {"default": {"status": "ready", "text": encode(sample).decode()}}}
(work / "mock.json").write_bytes(encode(mock))
subprocess.run(["node", "tests/flows.cjs"], check=True)
subprocess.run(["node", "tests/login.cjs"], check=True)
subprocess.run(["node", "tests/plugin-regression.js", "plugins/isle.mijia/main.js"], check=True)
subprocess.run(["node", "tests/upgrade.cjs"], check=True)
if len(sys.argv) > 1:
    tests = json.loads((work / "states.json").read_bytes())
    manifest = Path("plugins/isle.mijia/plugin.json").resolve()
    exe = sys.argv[1]
    ok = 0
    live = pack(Demo())
    live["demo"] = False
    live["at"] = int(time.time())
    test_inputs = {name: dict(mock, storage=storage) for name, storage in tests.items()}
    test_inputs["login"] = {"sources": {"default": {"status": "ready", "text": '{"state":"login","loginAvailable":true}'}}}
    test_inputs["loginhelp"] = dict(mock, storage={"view": "loginhelp"})
    test_inputs["unconfigured"] = {}
    test_inputs["offline"] = {"sources": {"default": {"status": "offline"}}}
    test_inputs["live"] = {"sources": {"default": {"status": "ready", "text": encode(live).decode()}}}
    for name, data in test_inputs.items():
        file = work / "one.json"
        file.write_bytes(encode(data))
        p = subprocess.run(
            [exe, "--plugin-test", str(manifest), "--input", str(file.resolve())], capture_output=True
        )
        lines = (p.stdout + p.stderr).decode("utf8", "replace").splitlines()
        if p.returncode or not any("校验通过" in l for l in lines):
            print(name, "FAILED", p.returncode, " ".join(lines)[:400])
        else:
            ok += 1
            print(name, "OK", next((l for l in lines if "用时" in l), ""))
    print(f"Daozai {ok}/{len(test_inputs)}")
    if ok != len(test_inputs):
        sys.exit(1)
