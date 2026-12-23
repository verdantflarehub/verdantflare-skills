import json
import sys
from pathlib import Path

cache, payload = map(Path, sys.argv[1:3])
mode = sys.argv[3]
assert mode in ("preview", "final")
payload.mkdir(exist_ok=True)
view = json.loads((cache / "views.json").read_bytes())
view = {k: view[k] for k in ["021_809", "021_635"]}
src = Path(__file__).with_name("a4_v44_install.py").read_text(encoding="utf8")
assert "VIEW = {}" in src
(payload / "a44_install.py").write_bytes(
    src.replace("VIEW = {}", "VIEW = " + repr(view))
    .replace('MODE = "preview"', "MODE = " + repr(mode))
    .encode()
)
