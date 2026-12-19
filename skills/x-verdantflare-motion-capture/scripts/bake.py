"""Offline Blender 4.3 K14 preview. Run in a fresh bpy interpreter."""

import argparse
import json
import struct
import tempfile
from pathlib import Path

import bpy
import numpy as np
from choreograph import arrange, clips, decode, digest, read_json, write_json
from mathutils import Quaternion, Vector
from scipy.ndimage import gaussian_filter1d


def skeleton(arm):
    return {b.name: b.parent.name if b.parent else None for b in arm.data.bones}


def check_clip(path):
    with path.open("rb") as f:
        header = f.read(20)
        magic, version, size, length, kind = struct.unpack("<4sIII4s", header)
        if (
            magic != b"glTF"
            or kind != b"JSON"
            or version != 2
            or size != path.stat().st_size
            or length > 16_000_000
        ):
            raise ValueError("invalid GLB")
        doc = json.loads(f.read(length))
    if any("uri" in x for k in ("buffers", "images") for x in doc.get(k, [])):
        raise ValueError("expected embedded GLB")
    if len(doc.get("animations", [])) != 1:
        raise ValueError("one animation per source GLB required")


def import_glb(path):
    check_clip(path)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = 30
    bpy.ops.import_scene.gltf(filepath=str(path.resolve()))
    (arm,) = [o for o in scene.objects if o.type == "ARMATURE"]
    if not arm.animation_data or not arm.animation_data.action:
        raise ValueError("missing armature action")
    start, end = arm.animation_data.action.frame_range
    if abs(start) > 0.01 or end > 5400:
        raise ValueError("expected a short zero-origin action")
    return scene, arm, round(end) + 1


def extract(path):
    scene, arm, n = import_glb(path)
    rig = skeleton(arm)
    required = {"pelvis", "core", "chest", "neck", "head"} | {
        f"{bone}{side}"
        for bone in ("arm", "fore", "hand", "thigh", "shin", "boot")
        for side in (1, -1)
    }
    if set(rig) != required or rig["pelvis"] is not None:
        raise ValueError("K14 17-bone rig required")
    names = list(rig)
    bones = arm.pose.bones
    root = bones["pelvis"]
    positions, rotations = [], []
    for frame in range(n):
        scene.frame_set(frame)
        positions.append(np.array(root.head) / bones["thigh1"].bone.length)
        rotations.append([tuple(bones[k].rotation_quaternion) for k in names])
    q = np.array(rotations)
    if not np.isfinite(q).all() or not np.isfinite(positions).all():
        raise ValueError("nonfinite pose")
    rest = {b.name: b.matrix_local.to_quaternion().copy() for b in arm.data.bones}
    return rig, rest, np.array(positions), q


def blend(a, b, t):
    # Normalized shortest-arc interpolation avoids quaternion sign flips.
    q = (1 - t) * a + t * b * np.where((a * b).sum(axis=-1, keepdims=True) < 0, -1, 1)
    return q / np.linalg.norm(q, axis=-1, keepdims=True).clip(1e-9)


def stabilize_join(poses, boundary, radius):
    """Bridge a rotation discontinuity without touching either accent."""
    lo, hi = boundary - radius, boundary + radius
    if radius < 2 or lo < 0 or hi >= len(poses):
        return
    window = np.stack([q for _, q in poses[lo : hi + 1]])
    # Pairwise shortest arcs can reverse across the 180 degree cut. Use
    # a single arc only for bones with a step exceeding 60 degrees.
    dots = np.abs((window[1:] * window[:-1]).sum(axis=-1))
    affected = (dots < np.cos(np.pi / 6)).any(axis=0)
    if not affected.any():
        return
    for i in range(lo + 1, hi):
        w = (i - lo) / (hi - lo)
        poses[i][1][affected] = blend(
            window[0, affected], window[-1, affected], w * w * (3 - 2 * w)
        )
    # Keep quaternion signs continuous for the animation exporter.
    for i in range(lo + 1, len(poses)):
        q = poses[i][1]
        q[(q * poses[i - 1][1]).sum(axis=-1) < 0] *= -1


def timeline(plan, bank, tracks):
    slots = plan["phrases"]

    def sample(slot, f):
        item = bank[slot["id"]]
        a, _, c = item["frames"]
        pos, rot = tracks[item["track"]]
        if c >= len(pos):
            raise ValueError("phrase exceeds source")
        x = np.interp(f, slot["target"], item["frames"])
        lo = int(x)
        hi = min(c, lo + 1)
        w = x - lo
        p = (1 - w) * pos[lo] + w * pos[hi]
        p[:2] -= (pos[a, :2] + pos[c, :2]) / 2
        return p, blend(rot[lo], rot[hi], w)

    poses = []
    i = 0
    for f in range(plan["frames"]):
        while i + 1 < len(slots) and f >= slots[i]["target"][2]:
            i += 1
        p, q = sample(slots[i], f)
        for j in (i - 1, i + 1):
            if not 0 <= j < len(slots):
                continue
            left, right = slots[min(i, j)]["target"], slots[max(i, j)]["target"]
            radius = min(8, (left[2] - left[1]) // 2, (right[1] - right[0]) // 2)
            distance = abs(f - left[2])
            if distance < radius:
                pp, qq = sample(slots[j], f)
                w = 0.5 * (1 - np.sin(0.5 * np.pi * distance / radius))
                p, q = p * (1 - w) + pp * w, blend(q, qq, w)
        if poses:
            q *= np.where((poses[-1][1] * q).sum(1, keepdims=True) < 0, -1, 1)
        poses.append((p, q))
    for source, dest in zip(slots, slots[1:]):
        left, right = source["target"], dest["target"]
        stabilize_join(
            poses, left[2], min(8, (left[2] - left[1]) // 2, (right[1] - right[0]) // 2)
        )
    return poses


def animate(scene, arm, mesh, names, poses):
    scene.render.fps = 30
    scene.render.fps_base = 1
    scene.frame_start, scene.frame_end = 0, len(poses) - 1
    bones = arm.pose.bones
    root = bones["pelvis"]
    inv = root.bone.matrix_local.inverted()
    positions = np.stack([p for p, _ in poses]) * bones["thigh1"].bone.length
    for f, (_, rot) in enumerate(poses):
        for name, q in zip(names, rot):
            bone = bones[name]
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion = q
            bone.keyframe_insert("rotation_quaternion", frame=f)
        root.location = inv @ Vector(positions[f])
        root.keyframe_insert("location", frame=f)
    # Grounded steps only. Use the observed contact patch for short-range drift.
    prev = None
    delta = np.zeros((len(poses), 2))
    for f in range(len(poses)):
        scene.frame_set(f)
        ev = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        coords = np.empty(3 * len(ev.data.vertices), np.float32)
        ev.data.vertices.foreach_get("co", coords)
        m = np.array(ev.matrix_world)
        xyz = coords.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        low = xyz[:, 2].min()
        positions[f, 2] += 0.0005 - low
        xyz[:, 2] -= low
        if prev is not None:
            both = (xyz[:, 2] < 0.014) & (prev[:, 2] < 0.014)
            if both.sum() >= 3:
                delta[f] = np.median(prev[both, :2] - xyz[both, :2], axis=0)
        prev = xyz
    drift = np.cumsum(delta, axis=0)
    positions[:, :2] += drift - gaussian_filter1d(drift, 8, axis=0)
    for f, p in enumerate(positions):
        root.location = inv @ Vector(p)
        root.keyframe_insert("location", frame=f)
    for curve in arm.animation_data.action.fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
    scene.frame_set(0)


def run(args):
    library, grid, plan = map(read_json, (args.library, args.grid, args.plan))
    counts = grid.get("method") == "counts"
    if counts != (args.audio is None):
        raise ValueError("use --counts only with a count grid")
    if (
        (not counts and digest(args.audio) != grid["audio_sha256"])
        or digest(args.library) != plan["library_sha256"]
        or digest(args.grid) != plan["grid_sha256"]
    ):
        raise ValueError("input revision changed")
    if not counts:
        samples = decode(args.audio)
        if (
            abs(len(samples) / 48000 - grid["seconds"]) > 1 / 48000
            or np.max(np.abs(samples)) < 1e-4
        ):
            raise ValueError("duration mismatch or silent track")
    expected = arrange(grid, library, plan["locks"])
    if (counts and "audio_sha256" in plan) or any(
        plan[k] != val for k, val in expected.items()
    ):
        raise ValueError("plan changed, regenerate from the beat map and locks")
    if args.output.suffix != ".glb" or args.output.exists():
        raise ValueError("new GLB output required")
    report = args.output.with_suffix(".audit.json")
    if report.exists():
        raise ValueError("audit exists")
    bank = clips(library)
    inputs = {}
    for slot in plan["phrases"]:
        item = bank[slot["id"]]
        ident = item["track"]
        path = (args.library.parent / ident).resolve()
        if (
            not path.is_relative_to(args.library.parent.resolve())
            or path.suffix != ".glb"
        ):
            raise ValueError("track must be a GLB within the library")
        if ident not in inputs:
            inputs[ident] = (digest(path), extract(path))
        if inputs[ident][0] != item["sha256"]:
            raise ValueError("track revision changed")
    bpy.ops.wm.open_mainfile(filepath=str(args.template.resolve()), use_scripts=False)
    scene = bpy.context.scene
    (arm,) = [o for o in scene.objects if o.type == "ARMATURE"]
    (mesh,) = [
        o for o in scene.objects if o.type == "MESH" and o.find_armature() == arm
    ]
    if (
        arm.animation_data
        or mesh.animation_data
        or bpy.data.libraries
        or any(b.constraints for b in arm.pose.bones)
    ):
        raise ValueError("expected standalone neutral bound template")
    if not np.allclose(np.array(arm.matrix_world), np.eye(4), atol=1e-5):
        raise ValueError("expected neutral armature transform")
    rig = skeleton(arm)
    names = list(rig)
    tracks = {}
    for ident, (_, data) in inputs.items():
        src, rest, p, q = data
        if src != rig:
            raise ValueError("incompatible bone hierarchy")
        q = q[:, [list(src).index(k) for k in names]]
        for j, k in enumerate(names):
            fix = arm.data.bones[k].matrix_local.to_quaternion().inverted() @ rest[k]
            if k.startswith("boot"):
                q[:, j] = [tuple(fix @ Quaternion(v)) for v in q[:, j]]
            elif abs(fix.w) < 0.9999:
                raise ValueError("unsupported rest pose")
        tracks[ident] = p, q
    poses = timeline(plan, bank, tracks)
    animate(scene, arm, mesh, names, poses)
    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    mesh.select_set(True)
    with tempfile.TemporaryDirectory(dir=args.output.parent) as work:
        tmp = Path(work) / "preview.glb"
        bpy.ops.export_scene.gltf(
            filepath=str(tmp.resolve()),
            export_format="GLB",
            use_selection=True,
            export_animations=True,
            export_frame_range=True,
            export_force_sampling=True,
        )
        scene, arm, n = import_glb(tmp)
        if n != plan["frames"] or skeleton(arm) != rig:
            raise ValueError("failed animation round trip")
        root = []
        for f in range(n):
            scene.frame_set(f)
            root.append(tuple(arm.pose.bones["pelvis"].head))
        speed = np.linalg.norm(np.diff(root, axis=0), axis=1)
        if not np.isfinite(speed).all():
            raise ValueError("invalid root")
        audit = {
            "frames": n,
            "plan": digest(args.plan),
            "template": digest(args.template),
            "result": digest(tmp),
            "max_root_step_m": float(speed.max()),
            "worst_frame": int(speed.argmax() + 1),
            "status": "review",
        }
        with args.output.open("xb") as dest:
            dest.write(tmp.read_bytes())
        write_json(report, audit)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--counts", action="store_true")
    parser.add_argument("audio", type=Path, nargs="?")
    for field in ("grid", "library", "plan", "template", "output"):
        parser.add_argument(field, type=Path)
    try:
        args = parser.parse_args()
        if args.counts != (args.audio is None):
            parser.error("supply either an audio file or --counts")
        run(args)
    except (ValueError, KeyError, OSError, TypeError, RuntimeError) as exc:
        parser.error(str(exc))
