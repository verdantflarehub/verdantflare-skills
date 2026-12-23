import json
import sys
from pathlib import Path

cache, payload = map(Path, sys.argv[1:3])
mode = sys.argv[3]
assert mode in ("preview", "final")
payload.mkdir(exist_ok=True)
view = json.loads((cache / "views.json").read_bytes())["021_402"]
src = Path(__file__).with_name("a4_v43_install.py").read_text(encoding="utf8")
assert "VIEW = {}" in src
(payload / "a43_install.py").write_bytes(
    src.replace("VIEW = {}", "VIEW = " + repr(view))
    .replace('MODE = "preview"', "MODE = " + repr(mode))
    .encode()
)
