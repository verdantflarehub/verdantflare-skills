import base64
import json
import struct
import sys
import zlib
from pathlib import Path

import cv2
import numpy as np
from scipy.spatial.transform import Rotation


def read(model):
    def raw(key):
        return b"".join(
            zlib.decompress(base64.b64decode(json.loads(p.read_bytes())["zlib_base64"]))
            for p in sorted((model / "sparse").glob(key + ".bin.*.json"))
        )

    if struct.unpack_from("<QiiQQ", raw("cameras")) != (1, 1, 4, 1280, 720):
        raise ValueError("Expected single 1280x720 OPENCV camera")
    params = struct.unpack_from("<8d", raw("cameras"), 32)
    data = raw("images")
    pos = 8
    cams = {}
    for _ in range(struct.unpack_from("<Q", data)[0]):
        _iid, w, x, y, z, a, b, c, _cid = struct.unpack_from("<i7di", data, pos)
        pos += 64
        end = data.index(0, pos)
        name = data[pos:end].decode()
        pos = end + 1
        count = struct.unpack_from("<Q", data, pos)[0]
        obs = np.frombuffer(
            data, dtype=[("xy", "<2f8"), ("id", "<i8")], count=count, offset=pos + 8
        )
        pos += 8 + 24 * count
        T = np.eye(4)
        T[:3, :3] = Rotation.from_quat([x, y, z, w]).as_matrix()
        T[:3, 3] = [a, b, c]
        i = int(name.split("_")[1])
        cams[i] = {
            "name": name,
            "K": list(params),
            "pose": np.linalg.inv(T).tolist(),
            "obs": obs[obs["id"] >= 0],
        }
    data = raw("points3D")
    pos = 8
    pts = {}
    for _ in range(struct.unpack_from("<Q", data)[0]):
        idx, x, y, z, _r, _g, b, err, n = struct.unpack_from("<Q3d3BdQ", data, pos)
        pos += 51 + 8 * n
        pts[idx] = [x, y, z, err, n]
    assert pos == len(data)
    return cams, pts


def extract(root):
    cv2.setNumThreads(2)
    idx = json.loads((root / "reference/submodels/index.json").read_bytes())
    dst = root / "survey"
    dst.mkdir(exist_ok=True)
    poses = {}
    for m in sorted({r["model"] for r in idx["segments"]}):
        model = root / "reference/submodels" / idx["solver"] / f"{m:04d}"
        cams, pts = read(model)
        print(m, len(pts), len(cams), np.round(next(iter(cams.values()))["K"][:2], 1))
        for row in idx["segments"]:
            if row["model"] != m:
                continue
            print(
                "segment",
                row["segment"],
                row["status"],
                len(row["indices"]),
                row["indices"][0],
                row["indices"][-1],
            )
            for i in row["indices"]:
                c = cams[i]
                name = idx["frames"][i]["frame_id"]
                assert c["name"].endswith(name + ".jpg")
                fx, fy, x, y, *dist = c["K"]
                im = cv2.imread(str(root / "original" / (name + ".jpg")))
                im = cv2.undistort(
                    im, np.array([[fx, 0, x], [0, fy, y], [0, 0, 1]]), np.array(dist)
                )
                ident = str(int(name[4:]) // 3)
                if ident in poses:
                    raise ValueError("Duplicate time in reconstruction")
                cv2.imwrite(
                    str(dst / (ident + ".jpg")),
                    cv2.resize(im, (640, 360), interpolation=cv2.INTER_AREA),
                    [1, 97],
                )
                poses[ident] = {
                    "K": c["K"],
                    "pose": c["pose"],
                    "model": m,
                    "segment": row["segment"],
                    "index": i,
                }
    (dst / "poses.json").write_text(json.dumps(poses))


if __name__ == "__main__":
    extract(Path(sys.argv[1]))
