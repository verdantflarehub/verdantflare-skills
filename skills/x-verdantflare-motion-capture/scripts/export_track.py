"""Bake a regular-rate solved track onto a neutral K14 T-pose in standalone bpy."""

import argparse
import tempfile
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Vector
from scipy.ndimage import gaussian_filter1d

X, Y, Z = np.eye(3)
C = np.array([X, -Z, Y])


def unit(x):
    length = np.linalg.norm(x)
    if length < 1e-7:
        raise ValueError("Degenerate bone axis")
    return x / length


def basis(x, y, keep_y=False):
    z = unit(np.cross(x, y))
    if keep_y:
        x = np.cross(y, z)
    return np.stack([unit(x), unit(np.cross(z, x)), z], 1)


def rotations(track):
    history = {}
    up = track["spine"]
    direction = track["directions"]
    hands = np.asarray(track.get("hand_axis", direction[:, 6:8]))
    if hands.shape != (len(up), 2, 3) or not np.isfinite(hands).all():
        raise ValueError("Expected two hand axes per sample")
    pitch = np.asarray(track.get("head_pitch", np.zeros(len(up))))
    roll = np.asarray(track.get("head_roll", np.zeros(len(up))))
    turn = np.asarray(track.get("head_turn", np.zeros(len(up))))
    toe_pitch = track.get("foot_pitch")
    if toe_pitch is not None:
        toe_pitch = np.asarray(toe_pitch, dtype=float)
        if toe_pitch.shape != (len(up), 2) or not np.isfinite(toe_pitch).all():
            raise ValueError("Expected two foot pitches in radians per sample")
    if turn.shape != (len(up),) or not np.isfinite(turn).all():
        raise ValueError("Expected one neck turn in radians per sample")
    if roll.shape != (len(up),) or not np.isfinite(roll).all():
        raise ValueError("Expected one head roll per sample")
    if pitch.shape != (len(up),) or not np.isfinite(pitch).all():
        raise ValueError("Expected one head pitch per sample")
    yaw = gaussian_filter1d(
        np.unwrap(np.arctan2(-track["axes"][:, 0, 2], track["axes"][:, 0, 0])), 2
    )
    feet = np.asarray(track.get("foot_yaw", yaw[:, None] * 0.84 + [0.115, -0.115]))
    if feet.shape != (len(up), 2) or not np.isfinite(feet).all():
        raise ValueError("Expected two foot headings per sample")
    for f, (a, c) in enumerate(track["axes"]):
        v = direction[f]
        body = basis(a + c, up[f], True)
        chest = basis(c, up[f])
        head = basis(c, up[f] * 0.65 + Y * 0.35)
        cs, sn = np.cos(turn[f]), np.sin(turn[f])
        head = head @ np.array([[cs, 0, sn], Y, [-sn, 0, cs]])
        cs, sn = np.cos(pitch[f]), np.sin(pitch[f])
        head = head @ np.array([X, [0, cs, sn], [0, -sn, cs]])
        cs, sn = np.cos(roll[f]), np.sin(roll[f])
        head = head @ np.array([[cs, -sn, 0], [sn, cs, 0], Z])
        result = {
            "pelvis": basis(a, 0.35 * up[f] + 0.65 * Y),
            "core": body,
            "chest": chest,
            "neck": head,
            "head": head,
        }
        for i, s in enumerate((1, -1)):
            k = str(s)
            for name, axis in (("thigh", -v[i]), ("shin", -v[i + 2])):
                old = history.get(name + k, a)
                guide = old + 0.28 * a
                mat = basis(guide, axis, True)
                history[name + k] = mat[:, 0]
                result[name + k] = mat
            for name, axis in (("arm", v[i + 4] * s), ("fore", v[i + 6] * s)):
                start = np.cross(Z, axis)
                if np.linalg.norm(start) < 0.1:
                    start = Y
                mat = basis(axis, history.get(name + k, start))
                history[name + k] = mat[:, 1]
                result[name + k] = mat
            result["hand" + k] = basis(hands[f, i] * s, result["fore" + k][:, 1])
            angle = feet[f, i]
            side = np.array([np.cos(angle), 0, -np.sin(angle)])
            tilt = np.clip((track["points"][f, 10 + i, 1] - 0.12) * 2.25, 0, 1.15)
            result["boot" + k] = basis(side, Y + tilt * np.cross(side, Y))
            if toe_pitch is not None:
                pitch_angle = toe_pitch[f, i]
                result["boot" + k] = basis(
                    side,
                    np.cos(pitch_angle) * Y + np.sin(pitch_angle) * np.cross(side, Y),
                )
        yield result


def export(track, template, output, grounded=False, *, bridge_repeats=()):
    if len(bridge_repeats) and not {"display_seconds", "display_pose"} <= track.keys():
        raise ValueError("Bridging repeats requires the source display clock")
    camera_relative = bool(track.get("camera_relative", False))
    if camera_relative and (grounded or np.any(track["contact"])):
        raise ValueError("Cannot apply a floor to camera-relative motion")
    time = track["time"]
    fps = round(1 / np.median(np.diff(time)))
    if not 1 <= fps <= 120 or not np.allclose(np.diff(time), 1 / fps, atol=1e-6):
        raise ValueError("Sample on a regular integer-fps time grid before fitting")
    if output.exists() or output.suffix.lower() != ".glb":
        raise ValueError("Choose a new GLB")
    bpy.ops.wm.open_mainfile(filepath=str(template.resolve()), use_scripts=False)
    scene = bpy.context.scene
    (arm,) = (o for o in scene.objects if o.type == "ARMATURE")
    (mesh,) = (o for o in scene.objects if o.type == "MESH")
    if (
        arm.animation_data
        or mesh.animation_data
        or mesh.find_armature() != arm
        or any(b.constraints for b in arm.pose.bones)
        or any(not np.allclose(o.matrix_world, np.eye(4)) for o in (arm, mesh))
    ):
        raise ValueError(
            "Expected an unconstrained neutral rig with applied transforms"
        )
    scene.render.fps, scene.render.fps_base = fps, 1
    scene.frame_start, scene.frame_end = 0, len(time) - 1
    rest = {b.name: b.matrix_local.copy() for b in arm.data.bones}
    prev = {}
    root = arm.pose.bones["pelvis"]
    for f, pose in enumerate(rotations(track)):
        scene.frame_set(f)
        if set(pose) != set(rest):
            raise ValueError("K14 rig required")
        global_r = {k: Matrix((C @ r @ C.T).tolist()) for k, r in pose.items()}
        for bone in arm.pose.bones:
            k = bone.name
            delta = global_r[k]
            if bone.parent:
                delta = global_r[bone.parent.name].transposed() @ delta
            base = rest[k].to_3x3()
            q = (base.transposed() @ delta @ base).to_quaternion()
            if k in prev and prev[k].dot(q) < 0:
                q.negate()
            prev[k] = q
            bone.rotation_mode = "QUATERNION"
            bone.rotation_quaternion = q
            bone.keyframe_insert("rotation_quaternion", frame=f)
        loc = C @ track["root"][f]
        root.location = rest["pelvis"].inverted() @ Vector(loc)
        bpy.context.view_layer.update()
        ev = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
        xyz = np.empty(len(ev.data.vertices) * 3, np.float32)
        ev.data.vertices.foreach_get("co", xyz)
        low = xyz[2::3].min()
        if not np.isfinite(low):
            raise ValueError("Nonfinite mesh")
        if not camera_relative and (grounded or track["contact"][f].any() or low < 0):
            loc[2] -= low
        root.location = rest["pelvis"].inverted() @ Vector(loc)
        root.keyframe_insert("location", frame=f)
    for curve in arm.animation_data.action.fcurves:
        for key in curve.keyframe_points:
            key.interpolation = "LINEAR"
    scene.frame_set(0)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        temp = Path(work).resolve() / "motion.glb"
        bpy.ops.export_scene.gltf(
            filepath=str(temp),
            export_format="GLB",
            export_animations=True,
            export_force_sampling=True,
            export_frame_range=True,
        )
        data = temp.read_bytes()
        if "display_seconds" in track or "display_pose" in track:
            from display_time import retime_baked

            data = retime_baked(
                data, time, track["display_seconds"], track["display_pose"],
                bridge_repeats=bridge_repeats,
            )
        with output.open("xb") as stream:
            stream.write(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bridge-repeats", nargs="+", type=int, default=(),
        help="Zero-based repeated pose IDs to interpolate within one shot",
    )
    parser.add_argument(
        "--grounded", action="store_true", help="Only for verified no-flight shots"
    )
    for name in ("input", "template", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    with np.load(args.input, allow_pickle=False) as src:
        export(
            dict(src), args.template, args.output, args.grounded,
            bridge_repeats=args.bridge_repeats,
        )
