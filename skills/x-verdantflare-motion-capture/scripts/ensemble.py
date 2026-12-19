"""Stage K14 actions in a new project using a standalone Blender 4.3 Python."""

import argparse
import json
import math
from pathlib import Path

import bpy
from bake import check_clip
from choreograph import canon_frames
from mathutils import Vector


def read_cast(plan):
    dancers = json.loads(plan.read_text(encoding="utf-8"))
    if not isinstance(dancers, list) or not dancers:
        raise ValueError("expected an array of dancers")
    for d in dancers:
        if not isinstance(d, dict) or set(d) - {"cues"} != {
            "clip",
            "x",
            "y",
            "yaw",
            "delay",
            "speed",
            "lead",
        }:
            raise ValueError("invalid dancer fields")
        if (
            type(d["lead"]) is not bool
            or type(d["delay"]) is not int
            or not 0 <= d["delay"] <= 10000
        ):
            raise ValueError("expected a lead flag and nonnegative delay in frames")
        if (
            not all(
                type(d[k]) in (float, int) and math.isfinite(d[k])
                for k in ("x", "y", "yaw", "speed")
            )
            or not 0.1 <= d["speed"] <= 10
        ):
            raise ValueError("invalid position, yaw or speed")
        clip = (plan.parent / d["clip"]).resolve()
        if clip.suffix.lower() != ".glb":
            raise ValueError("embedded GLB required")
        check_clip(clip)
        d["clip"] = clip
    return dancers


def dancer(scene, name, row):
    existing = set(scene.objects)
    bpy.ops.import_scene.gltf(filepath=str(row["clip"]))
    added = set(scene.objects) - existing
    (arm,) = [o for o in added if o.type == "ARMATURE"]
    (body,) = [o for o in added if o.type == "MESH" and o.find_armature() == arm]
    if (
        arm.parent
        or len(arm.data.bones) != 17
        or not arm.animation_data
        or not arm.animation_data.action
    ):
        raise ValueError("expected an animated K14 rig")
    for o in added - {body, arm}:
        bpy.data.objects.remove(o, do_unlink=True)
    root = bpy.data.objects.new(name, None)
    scene.collection.objects.link(root)
    root.empty_display_type = "CIRCLE"
    root.empty_display_size = 0.35
    root.location = (row["x"], row["y"], 0)
    root.rotation_euler.z = math.radians(row["yaw"])
    root["clip"] = row["clip"].name
    arm.parent = root
    arm.name = name + " Rig"
    body.name = name + " Body"
    color = (0.89, 0.032, 0.017, 1) if row["lead"] else (0.85, 0.88, 0.92, 1)
    mat = bpy.data.materials.new(name + " Matte")
    mat.diffuse_color = color
    mat.roughness = 0.72
    body.data.materials.clear()
    body.data.materials.append(mat)
    anim = arm.animation_data
    action = anim.action
    action.name = name + " " + row["clip"].stem
    if abs(action.frame_range[0]) > 0.001 or action.frame_range[1] <= 0:
        raise ValueError("expected a nonempty zero-origin clip")
    anim.action = None
    # The GLB importer also stashes this single action in a muted track.
    for stash in list(anim.nla_tracks):
        anim.nla_tracks.remove(stash)
    track = anim.nla_tracks.new()
    track.name = name
    strip = track.strips.new(action.name, 1 + row["delay"], action)
    strip.extrapolation = "HOLD"
    strip.scale = 1 / row["speed"]
    if "cues" in row:
        end = action.frame_range[1]
        if row["speed"] != 1 or abs(end - round(end)) > 0.001:
            raise ValueError("local cues require normal speed and a whole final frame")
        frames = canon_frames(row["cues"], round(end))
        strip.use_animated_time = True
        curve = strip.fcurves.find("strip_time")
        points = curve.keyframe_points
        points.clear()
        points.add(len(frames))
        for i, (point, source) in enumerate(zip(points, frames)):
            point.co = (strip.frame_start + i, source)
            point.interpolation = "LINEAR"
        curve.update()
        for source, target in row["cues"][1:-1]:
            scene.timeline_markers.new(
                f"{name} / {source}", frame=int(strip.frame_start) + target
            )
    return strip.frame_end


def stage(scene, dancers):
    def bounds(key):
        values = [d[key] for d in dancers]
        return (min(values) + max(values)) / 2, max(values) - min(values)

    x, width = bounds("x")
    y, depth = bounds("y")
    target = Vector((x, y, 0.92))
    bpy.ops.object.camera_add(location=target + Vector((0, -13, 2 + depth * 1.6)))
    cam = scene.camera = bpy.context.object
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = max(
        width + 2.5, (2.7 + depth * math.cos(cam.rotation_euler.x)) * 16 / 9
    )
    bpy.ops.mesh.primitive_plane_add(size=100, location=(x, y, -0.01))
    floor = bpy.context.object
    floor.name = "Stage"
    mat = bpy.data.materials.new("Slate")
    mat.diffuse_color = (0.028, 0.048, 0.075, 1)
    floor.data.materials.append(mat)
    for offset, power in [((-3, -4, 7), 1200), ((3, 3, 5), 800)]:
        bpy.ops.object.light_add(type="AREA", location=target + Vector(offset))
        lamp = bpy.context.object
        lamp.data.energy = power
        lamp.data.size = 6
        lamp.rotation_euler = (
            (target - lamp.location).to_track_quat("-Z", "Y").to_euler()
        )
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = scene.objects["D01"]
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            view = area.spaces.active
            view.overlay.show_overlays = False
            view.region_3d.view_perspective = "CAMERA"
            view.shading.color_type = "MATERIAL"


def build(plan, output, fps=24):
    if not bpy.app.background or output.suffix != ".blend" or output.exists():
        raise ValueError("use a fresh background process and a new .blend path")
    cast = read_cast(plan)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.fps = fps
    scene.render.fps_base = 1
    scene.frame_start = 1
    scene.frame_end = math.ceil(
        max(dancer(scene, f"D{i:02d}", row) for i, row in enumerate(cast, 1))
    )
    stage(scene, cast)
    scene.frame_set(1)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(output.resolve())):
        raise RuntimeError("failed to save ensemble")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fps", type=int, choices=(24, 30), default=24)
    args = parser.parse_args()
    build(args.plan, args.output, args.fps)
