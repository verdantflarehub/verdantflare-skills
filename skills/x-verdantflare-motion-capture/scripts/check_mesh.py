"""Classify non-adjacent triangle overlaps on a baked K14 preview."""

import argparse
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from bake import import_glb
from choreograph import digest, write_json
from mathutils.bvhtree import BVHTree


def inspect(path):
    scene, arm, n = import_glb(path)
    (obj,) = [
        obj
        for obj in scene.objects
        if obj.type == "MESH" and obj.find_armature() == arm
    ]
    mesh = obj.data
    mesh.calc_loop_triangles()
    faces = [tuple(t.vertices) for t in mesh.loop_triangles]
    # Ignore shared vertices, including duplicates created by UV and normal seams.
    vertex_ids = [tuple(round(x, 6) for x in v.co) for v in mesh.vertices]
    adjacent = [frozenset(vertex_ids[i] for i in tri) for tri in faces]
    names = [g.name for g in obj.vertex_groups]

    def label(tri):
        weights = Counter()
        for i in tri:
            for g in mesh.vertices[i].groups:
                weights[names[g.group]] += g.weight
        return weights.most_common(1)[0][0] if weights else "unbound"

    regions = [label(t) for t in faces]
    events = []
    totals = Counter()
    for f in range(n):
        scene.frame_set(f)
        ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
        if len(ev.data.vertices) != len(vertex_ids):
            raise ValueError("topology changed")
        xyz = np.empty(3 * len(vertex_ids), np.float32)
        ev.data.vertices.foreach_get("co", xyz)
        if not np.isfinite(xyz).all():
            raise ValueError("nonfinite mesh")
        tree = BVHTree.FromPolygons(
            xyz.reshape(-1, 3).tolist(), faces, all_triangles=True
        )
        pairs = Counter()
        for i, j in tree.overlap(tree):
            if i < j and adjacent[i].isdisjoint(adjacent[j]):
                key = "/".join(sorted((regions[i], regions[j])))
                pairs[key] += 1
        if pairs:
            totals.update(pairs.keys())
            events.append({"frame": f, "triangle_pairs": dict(pairs)})
    return {
        "result": digest(path),
        "frames": n,
        "frames_flagged": len(events),
        "by_region_frames": dict(totals),
        "events": events,
        "status": "review",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("preview", type=Path)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    if args.report.exists():
        parser.error("report already exists")
    write_json(args.report, inspect(args.preview))
