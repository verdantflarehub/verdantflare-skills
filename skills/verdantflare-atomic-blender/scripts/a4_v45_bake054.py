"""Generate remote-only World MCP pilot and full scripts from the trusted 053 jobs.
Pass the directory produced by a4_v45_bake053.py and the approved poses.json.
Select the full factor after reviewing the pilot. No Blender execution here.
"""

import argparse
import json
from pathlib import Path


def make(orig, poses_file, root, kind, factor):
    b = (orig / "bake.py").read_text()
    p = (orig / "probe.py").read_text()
    sky = p[p.index("sky_data=") : p.index("camera=bpy.data.cameras.new('Probe')")]
    sky = sky.replace(
        "ob.visible_shadow=ob.visible_diffuse=ob.visible_volume_scatter=False",
        "ob.visible_shadow=ob.visible_volume_scatter=False",
    ).replace(
        "m.cycles.emission_sampling='NONE'", "m.cycles.emission_sampling='FRONT_BACK'"
    )
    head, tail = b.split("bpy.ops.object.select_all(action='DESELECT')", 1)
    head = head.replace("h053", "h054" + kind).replace(
        "default042.json", "h054lights.json"
    ) + sky.replace("h053", "h054")
    if kind == "pilot2":
        poses = {
            k: json.loads(poses_file.read_text(encoding="utf8"))[k]
            for k in ["living_window", "balcony_back", "bedA", "kitchen"]
        }
        head += (
            f"poses={poses!r}\n"
            + """
from mathutils import Quaternion
scene.cycles.samples=24
scene.cycles.use_denoising=True
for level in (0.7,1.,1.4):
 em.inputs[1].default_value=156*4/381*level
 for k,v in poses.items():
  x,y,z,w=v['rotation_xyzw']
  M=Quaternion((w,x,y,z)).to_matrix().to_4x4()
  M.translation=v['position_m']
  cam.matrix_world=Matrix.Rotation(math.pi/2,4,'X')@M
  cam.data.lens=v['focal_length_mm']
  scene.render.filepath=str(OUT/'h054view.png')
  bpy.ops.render.render(write_still=True)
  frames.append(base64.b64encode(Path(scene.render.filepath).read_bytes()).decode())
put('views',json.dumps(frames).encode())
"""
        )
    else:
        head += (
            f"em.inputs[1].default_value=156*4/381*{factor}\n"
            + "bpy.ops.object.select_all(action='DESELECT')"
            + tail
        )
    compile(head, kind, "exec")
    (root / (kind + ".py")).write_text(head)
    print(len(head))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("jobs053", "poses", "dest"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--factor", type=float, choices=(0.7, 1.0, 1.4))
    args = parser.parse_args()
    args.dest.mkdir(exist_ok=True, parents=True)
    kind = "pilot2" if args.factor is None else "full"
    if (args.dest / (kind + ".py")).exists():
        raise FileExistsError(kind)
    make(args.jobs053, args.poses, args.dest, kind, args.factor)
