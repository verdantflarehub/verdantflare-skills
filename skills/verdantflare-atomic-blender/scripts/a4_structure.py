"""A4 v2 structural gate. Usage: python a4_structure.py T1.5-root T1.6-root.

Check segment 0/14 with the existing bedroom B registration, not a camera
refit. Measure the visible jamb edge horizontally at two manually marked
hinges. A failed check flags an inconsistent camera/geometry pair, not which
of those two should be moved.
"""
import hashlib
import json
import sys
import tarfile
from pathlib import Path

import cv2
import numpy as np
import trimesh
from scipy.optimize import least_squares

GLB_SHA = "225697fb5f26db71918ad4d7242c44285b7f1cb584c8bb89ef095c6e1eeebc41"
# Undistorted 1280 x 720. Middle hinge, lower hinge. 443 reserved for checking.
MARKS = {
    440: [(464, 305), (460, 486)],
    442: [(562, 298), (554, 497)],
    443: [(617, 313), (608, 526)],
    444: [(688, 317), (677, 550)],
}
FIT = (440, 442, 444)


def read(path):
    return json.loads(path.read_bytes())


def structure(glb):
    assert hashlib.sha256(glb.read_bytes()).hexdigest() == GLB_SHA
    scene = trimesh.load_scene(glb, process=False)
    walls = {}
    for node in scene.graph.nodes_geometry:
        if node[:3] not in ("071", "094", "095", "097", "099"):
            continue
        transform, key = scene.graph[node]
        geom = scene.geometry[key].copy().apply_transform(transform)
        # glTF Y up to Blender Z up
        vertices = geom.vertices[:, [0, 2, 1]] * [1, -1, 1]
        bounds = np.stack((vertices.min(0), vertices.max(0)))
        assert len(vertices) >= 8
        assert len(np.unique(vertices, axis=0)) == 8
        assert np.all((vertices == bounds[0]) | (vertices == bounds[1]))
        walls[node[:3]] = bounds
    assert len(walls) == 5
    return walls


def project(matrix, xyz):
    p = matrix @ np.r_[xyz, 1.]
    assert p[2] > 0
    return p[:2] / p[2]


def triangulate(projections, index):
    def residual(point):
        return np.concatenate([project(projections[i], point) - MARKS[i][index] for i in FIT])

    sol = least_squares(residual, [9.2, -4.46, 1.2])
    check = project(projections[443], sol.x)
    return dict(xyz=sol.x.tolist(), residual_px=sol.fun.reshape(-1, 2).tolist(),
                check_443_xy=check.tolist(),
                check_443_error_px=float(np.linalg.norm(check - MARKS[443][index])))


def run(root, output):
    target = output / "v2/structure"
    target.mkdir(parents=True, exist_ok=True)
    walls = structure(output / "final-2B2_A4.glb")
    survey = root / "021/survey"
    cams = read(survey / "cams.json")
    fit = read(survey / "fits.json")["B"]
    transform = np.array(fit["candidate"])
    segments = read(root / "021/reference/submodels/index.json")["segments"]
    ids = next(s["indices"] for s in segments if (s["model"], s["segment"]) == (0, 14))
    assert set(MARKS).issubset(ids) and fit["ref"] in ids
    hits, projections, sources = {}, {}, {}
    for i in ids:
        c = cams[str(i)]
        pose = transform @ c["pose"]
        center = pose[:3, 3]
        for name, (low, high) in walls.items():
            if np.all((low < center) & (center < high)):
                hits[i] = dict(part=name, center=center.tolist(),
                               minimum_depth_m=float(np.minimum(center-low, high-center).min()))
        fx, fy, cx, cy = c["K"][:4]
        intrinsics = np.array([[fx, 0, cx], [0, fy, cy], [0, 0, 1]])
        projections[i] = intrinsics @ np.linalg.inv(pose)[:3]
        if i in MARKS:
            sources[c["name"].split("_", 2)[2]] = i, intrinsics, c["K"][4:]
    # Compare against both depth edges of the same opening. Do not infer depth
    # from just one apparent edge on a thick wall.
    low, high = walls["097"]
    evidence = {}
    for shard in sorted((root / "020").glob("shard_*.tar")):
        with tarfile.open(shard) as archive:
            for member in archive:
                if member.name not in sources:
                    continue
                i, intrinsics, distortion = sources[member.name]
                data = archive.extractfile(member).read()
                image = cv2.imdecode(np.frombuffer(data, np.uint8), 1)
                assert image.shape[:2] == (720, 1280)
                image = cv2.undistort(image, intrinsics, np.array(distortion))
                assert cv2.imwrite(str(target / f"{i}.png"), image)
                gaps = []
                for x in (low[0], high[0]):
                    a, b = [project(projections[i], [x, low[1], z])
                            for z in (0., walls["099"][0, 2])]
                    cv2.line(image, tuple(np.rint(a).astype(int)), tuple(np.rint(b).astype(int)),
                             (0, 175, 255), 3, cv2.LINE_AA)
                    gaps.append([float(a[0]+(v-a[1])*(b[0]-a[0])/(b[1]-a[1])-u)
                                 for u, v in MARKS[i]])
                for point in MARKS[i]:
                    cv2.circle(image, point, 8, (255, 255, 0), 3, cv2.LINE_AA)
                assert cv2.imwrite(str(target / f"jamb_{i}.png"), image)
                evidence[i] = dict(source=member.name, source_sha256=hashlib.sha256(data).hexdigest(),
                                   observed=MARKS[i], delta_x_px=gaps)
    assert set(evidence) == set(MARKS)
    report = dict(glb_sha256=GLB_SHA, transform=transform.tolist(), segment=[0, 14],
                  boxes={k:v.tolist() for k,v in sorted(walls.items())}, inside=hits,
                  frame_evidence=evidence, triangulation_views=FIT,
                  hinges=[triangulate(projections, j) for j in range(2)])
    (target / "gate.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print("Inside structural solids:", sorted(hits))
    for i, value in evidence.items():
        print(i, np.round(value["delta_x_px"], 1).tolist())
    print(report["hinges"])
    if hits:
        raise SystemExit("STOP: camera centres inside structural meshes")


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
