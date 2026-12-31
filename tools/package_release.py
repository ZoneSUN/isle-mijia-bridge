"""Build a portable folder and ZIP from an explicit allowlist. Never include runtime data."""

import hashlib
import json
from importlib import metadata
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
out = root / (sys.argv[1] if len(sys.argv) > 1 else "out")
plugin = "plugins/isle.mijia"
manifest = json.loads((root / plugin / "plugin.json").read_bytes())
version = manifest["version"]
bundle = out / f"Mijia-Daozai-{version}-win-x64.zip"
archive = f"isle.mijia-{version}.zip"
include = []


def copy(src, dst=None):
    dst = dst or src
    target = out / dst
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(root / src, target)
    include.append(dst)


for file in ("plugin.json", "main.js", "cover.png", "README.md", "LICENSE", *manifest["data"]):
    copy(f"{plugin}/{file}")
for file in (
    "LICENSE",
    "README.md",
    "快速开始.txt",
    "requirements.txt",
    "requirements-lock.txt",
    "bridge/icon.png",
):
    copy(file)
for folder, pattern in [
    ("bridge", "*.py"),
    ("tools", "*.py"),
    ("tools", "*.cjs"),
    ("tools", "*.ps1"),
    ("tests", "*.py"),
    ("tests", "*.cjs"),
    ("tests", "*.js"),
]:
    for path in sorted((root / folder).glob(pattern)):
        copy(path.relative_to(root).as_posix())
for name in ("home", "largeCards", "compact", "dense", "sorting", "board", "climate", "writeconfirm", "energy", "mode", "temperature", "scenes"):
    if (root / f"_work/{name}.png").exists():
        copy(f"_work/{name}.png", f"preview/{name}.png")
wheel = "mijiaapi-5.0.0-py3-none-any.whl"
copy("_work/wheels/" + wheel, "third-party/" + wheel)
copy(Path(sys.base_prefix) / "LICENSE.txt", "third-party/python-LICENSE.txt")
for line in (root / "requirements-lock.txt").read_text().splitlines():
    pkg = line.split("==")[0]
    dist = metadata.distribution(pkg)
    for entry in dist.files or []:
        if ".dist-info/" in str(entry) and entry.name.lower().startswith(
            ("license", "notice", "copying")
        ):
            copy(dist.locate_file(entry), f"third-party/{pkg}/{entry.name}")
        if pkg == "pystray" and str(entry).startswith("pystray/") and entry.suffix == ".py":
            copy(dist.locate_file(entry), f"third-party/{pkg}/src/{entry}")
include.extend(["MijiaBridge.exe", archive])
with ZipFile(bundle, "w", compression=ZIP_DEFLATED) as z:
    for path in sorted(set(include)):
        z.write(out / path, "Mijia/" + path)
with ZipFile(bundle) as z:
    assert z.testzip() is None
    assert all(file.startswith("Mijia/") and not file.endswith((".dat", ".log", ".pyc", ".key"))
               and "_work/" not in file and ".." not in file.split("/") for file in z.namelist())
    with ZipFile(out / archive) as plugin_zip:
        assert json.loads(plugin_zip.read("plugin.json")) == manifest
        for file in ("main.js", "cover.png", *manifest["data"]):
            assert plugin_zip.read(file) == z.read(f"Mijia/{plugin}/{file}")
for file in (bundle, out / "MijiaBridge.exe", out / archive):
    print(file.name, file.stat().st_size, hashlib.sha256(file.read_bytes()).hexdigest())
