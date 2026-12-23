"""Isolate directional color with a temporary SH-neutral copy of the local draft."""

import gzip
import hashlib
import json
import shutil
import struct
import sys
from pathlib import Path

src = Path(sys.argv[1])
dst = Path(sys.argv[2])
assert dst.resolve() != src.resolve()
dst.mkdir(exist_ok=True, parents=True)
doc = json.loads((src / "set.json").read_bytes())
for f in doc["files"]:
    p = src / f["path"]
    assert hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"]
    if f["path"] == "scene.spz":
        b = bytearray(gzip.decompress(p.read_bytes()))
        n = struct.unpack_from("<I", b, 8)[0]
        assert b[12] == 2 and len(b) == 16 + n * 43
        b[16 + 19 * n :] = b"\x80" * (24 * n)
        data = gzip.compress(b, compresslevel=1, mtime=0)
        (dst / p.name).write_bytes(data)
        f.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data))
    else:
        shutil.copyfile(p, dst / p.name)
(dst / "set.json").write_text(json.dumps(doc))
