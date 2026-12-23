"""Pack full atlases in chunked Studio text assets (1 MiB limit per script)."""

import base64
import hashlib
import io
import sys
import zipfile
from pathlib import Path

src, out = map(Path, sys.argv[1:])
out.mkdir(exist_ok=True, parents=True)
buf = io.BytesIO()
with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
    for f in [*sorted(src.glob("*.jpg")), src / "coverage.json"]:
        z.write(f, f.name)
parts = []
blob = buf.getvalue()
for i, offset in enumerate(range(0, len(blob), 750000)):
    data = blob[offset : offset + 750000]
    name = f"a4v3_part{i:02d}"
    parts.append((name + ".part", hashlib.sha256(data).hexdigest()))
    script = (
        "import base64,pathlib\npathlib.Path("
        + repr(name + ".part")
        + ").write_bytes(base64.b64decode("
        + repr(base64.b64encode(data))
        + "))\n"
    )
    (out / (name + ".py")).write_bytes(script.encode())
code = Path(__file__).with_name("a4_v3_install.py").read_text(encoding="utf8")
(out / "a4v3_install.py").write_bytes(
    code.replace("PARTS = []", "PARTS=" + repr(parts))
    .replace("PARTS=[]", "PARTS=" + repr(parts))
    .encode()
)
print(len(parts))
