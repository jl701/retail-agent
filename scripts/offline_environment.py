"""Restore cached wheels into a NEW project-only venv; no downloads, no global writes."""
import email
import json
import shutil
import sys
from pathlib import Path

cache = Path.home() / "AppData/Local/uv/cache/archive-v0"
dest = Path(sys.prefix) / "Lib/site-packages"
assert Path(sys.prefix).resolve().is_relative_to(Path(__file__).resolve().parents[1])
entries = list(cache.glob("*/*.dist-info"))
# Pure Python packaging first, to interpret dependencies without installing pip.
boot = next(p for p in entries if p.name.startswith("packaging-26.2."))
shutil.copytree(boot.parent / "packaging", dest / "packaging", dirs_exist_ok=True)
from packaging.requirements import Requirement
from packaging.version import Version
from packaging.tags import sys_tags
from packaging.utils import canonicalize_name
tags = {str(t) for t in sys_tags()}
index = {}
for entry in entries:
    wheel = email.message_from_string((entry / "WHEEL").read_text())
    if not tags.intersection(wheel.get_all("Tag", [])):
        continue
    meta = email.message_from_string((entry / "METADATA").read_text(encoding="utf-8"))
    name = canonicalize_name(meta["Name"])
    index.setdefault(name, []).append((Version(meta["Version"]), entry, meta))
installed = {}
def restore(req):
    r = Requirement(req)
    if r.marker and not r.marker.evaluate({"extra":""}):
        return
    name = canonicalize_name(r.name)
    if name in installed:
        assert Version(installed[name]) in r.specifier, (name, req)
        return
    candidates = [x for x in index.get(name, []) if x[0] in r.specifier]
    if not candidates:
        raise RuntimeError("Missing cached dependency: " + req)
    version, entry, meta = max(candidates, key=lambda x:x[0])
    for p in entry.parent.iterdir():
        if p.is_dir():
            shutil.copytree(p, dest/p.name, dirs_exist_ok=True)
        else:
            shutil.copy2(p, dest/p.name)
    installed[name] = str(version)
    for dep in meta.get_all("Requires-Dist", []):
        restore(dep)
for requested in ["fastapi", "uvicorn", "httpx", "pytest"]:
    restore(requested)
Path("requirements-offline.lock").write_text("\n".join(f"{n}=={v}" for n,v in sorted(installed.items()))+"\n")
print(json.dumps(installed, indent=2))
