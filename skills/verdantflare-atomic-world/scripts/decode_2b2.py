"""Decode World sparse chunks and undistort sampled images. Arguments: result root, shard directory."""

import base64
import json
import struct
import sys
import tarfile
import zlib
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation

root = Path(sys.argv[1])
ref = root / "reference/submodels/glomap"
out = root / "survey"
out.mkdir(exist_ok=True)


def raw(m, key):
    return b"".join(
        zlib.decompress(base64.b64decode(json.loads(p.read_bytes())["zlib_base64"]))
        for p in sorted((m / "sparse").glob(key + ".bin.*.json"))
    )


cams = {}
for m in sorted(ref.iterdir()):
    if struct.unpack_from("<QiiQQ", raw(m, "cameras")) != (1, 1, 4, 1280, 720):
        raise ValueError("Expected one OPENCV camera at 1280x720")
    params = struct.unpack_from("<8d", raw(m, "cameras"), 32)
    data = raw(m, "images")
    pos = 8
    for _ in range(struct.unpack_from("<Q", data)[0]):
        iid, w, x, y, z, a, b, c, cid = struct.unpack_from("<i7di", data, pos)
        pos += 64
        end = data.index(0, pos)
        name = data[pos:end].decode()
        pos = end + 1
        pos += 8 + 24 * struct.unpack_from("<Q", data, pos)[0]
        T = np.eye(4)
        T[:3, :3] = Rotation.from_quat([x, y, z, w]).as_matrix()
        T[:3, 3] = [a, b, c]
        i = int(name.split("_")[1])
        if i in cams:
            raise ValueError("Ambiguous frame registered in multiple models")
        cams[i] = {
            "name": name,
            "model": int(m.name),
            "K": list(params),
            "pose": np.linalg.inv(T).tolist(),
        }
    assert pos == len(data)
(out / "cams.json").write_text(json.dumps(cams))
lookup = {v["name"].split("_", 2)[2]: v for v in cams.values()}
for p in Path(sys.argv[2]).glob("*.tar"):
    with tarfile.open(p) as t:
        for member in t:
            if member.name not in lookup:
                continue
            c = lookup[member.name]
            i = int(c["name"].split("_")[1])
            fx, fy, x, y, *dist = c["K"]
            im = cv2.imdecode(np.frombuffer(t.extractfile(member).read(), np.uint8), 1)
            im = cv2.undistort(
                im, np.array([[fx, 0, x], [0, fy, y], [0, 0, 1]]), np.array(dist)
            )
            cv2.imwrite(
                str(out / f"{i}.jpg"),
                cv2.resize(im, (640, 360), interpolation=cv2.INTER_AREA),
                [1, 97],
            )
if not all((out / f"{i}.jpg").exists() for i in cams):
    raise ValueError("Missing source JPEG")
print(len(cams))
