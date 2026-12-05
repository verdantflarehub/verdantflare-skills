#!/usr/bin/env python3
"""
Lightweight Offline 3D Box Blockout Renderer for verdantflare-crew-camera.
Zero Blender, Zero CDN — pure offline WebGL 1.0 + Playwright Chromium.
Reads a JSON scene + camera config (metric units) and renders clean, text-free 3D blockout PNGs
with flush white eye-line stripes (zero protruding nose geometry) for downstream keyframe generation.

Usage:
  python -X utf8 scripts/render_3d_blockout.py --config scene.json --out-dir ./blockouts
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright

HTML_TEMPLATE = """<!doctype html>
<html><body style="margin:0;background:#000;overflow:hidden;">
<canvas id="gl" width="__W__" height="__H__"></canvas>
<script>
const canvas = document.getElementById('gl');
const gl = canvas.getContext('webgl', { antialias: true, preserveDrawingBuffer: true });
const vsSrc = `
  attribute vec3 aPos; attribute vec3 aNorm;
  uniform mat4 uMVP; uniform mat3 uNMat;
  varying vec3 vNorm;
  void main() { vNorm = normalize(uNMat * aNorm); gl_Position = uMVP * vec4(aPos, 1.0); }
`;
const fsSrc = `
  precision mediump float; varying vec3 vNorm; uniform vec3 uColor;
  void main() {
    vec3 l1 = normalize(vec3(-0.7, 0.8, -0.4));
    vec3 l2 = normalize(vec3(0.5, 0.4, 0.8));
    float d = max(dot(vNorm, l1), 0.0) * 0.65 + max(dot(vNorm, l2), 0.0) * 0.25 + 0.32;
    gl_FragColor = vec4(uColor * d, 1.0);
  }
`;
function comp(t, s){ const sh=gl.createShader(t); gl.shaderSource(sh,s); gl.compileShader(sh); return sh; }
const prog = gl.createProgram();
gl.attachShader(prog, comp(gl.VERTEX_SHADER, vsSrc));
gl.attachShader(prog, comp(gl.FRAGMENT_SHADER, fsSrc));
gl.linkProgram(prog); gl.useProgram(prog);

const faces = [
  [[ 1, 0, 0], [ 0.5,-0.5,-0.5],[ 0.5, 0.5,-0.5],[ 0.5, 0.5, 0.5],[ 0.5,-0.5, 0.5]],
  [[-1, 0, 0], [-0.5,-0.5, 0.5],[-0.5, 0.5, 0.5],[-0.5, 0.5,-0.5],[-0.5,-0.5,-0.5]],
  [[ 0, 1, 0], [-0.5, 0.5,-0.5],[-0.5, 0.5, 0.5],[ 0.5, 0.5, 0.5],[ 0.5, 0.5,-0.5]],
  [[ 0,-1, 0], [-0.5,-0.5, 0.5],[-0.5,-0.5,-0.5],[ 0.5,-0.5,-0.5],[ 0.5,-0.5, 0.5]],
  [[ 0, 0, 1], [-0.5,-0.5, 0.5],[ 0.5,-0.5, 0.5],[ 0.5, 0.5, 0.5],[-0.5, 0.5, 0.5]],
  [[ 0, 0,-1], [ 0.5,-0.5,-0.5],[-0.5,-0.5,-0.5],[-0.5, 0.5,-0.5],[ 0.5, 0.5,-0.5]],
];
const posArr=[], normArr=[];
for (const [n,a,b,c,d] of faces) for (const v of [a,b,c,a,c,d]) { posArr.push(...v); normArr.push(...n); }
function mb(a, loc){ const b=gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER,b); gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(a),gl.STATIC_DRAW); gl.enableVertexAttribArray(loc); gl.vertexAttribPointer(loc,3,gl.FLOAT,false,0,0); }
mb(posArr, gl.getAttribLocation(prog,'aPos')); mb(normArr, gl.getAttribLocation(prog,'aNorm'));
const uMVP = gl.getUniformLocation(prog,'uMVP'), uNMat = gl.getUniformLocation(prog,'uNMat'), uColor = gl.getUniformLocation(prog,'uColor');

function sub(a,b){return [a[0]-b[0],a[1]-b[1],a[2]-b[2]];}
function cross(a,b){return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];}
function norm(a){const l=Math.hypot(...a)||1;return [a[0]/l,a[1]/l,a[2]/l];}
function dot(a,b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
function mul(a,b){ const o=new Float32Array(16); for(let c=0;c<4;c++)for(let r=0;r<4;r++) o[c*4+r]=a[r]*b[c*4]+a[4+r]*b[c*4+1]+a[8+r]*b[c*4+2]+a[12+r]*b[c*4+3]; return o; }
function persp(vfov, aspect, n, f){ const t=1/Math.tan(vfov/2), nf=1/(n-f); return new Float32Array([t/aspect,0,0,0, 0,t,0,0, 0,0,(f+n)*nf,-1, 0,0,2*f*n*nf,0]); }
function lookAt(e,t,u){ const z=norm(sub(e,t)), x=norm(cross(u,z)), y=cross(z,x); return new Float32Array([x[0],y[0],z[0],0, x[1],y[1],z[1],0, x[2],y[2],z[2],0, -dot(x,e),-dot(y,e),-dot(z,e),1]); }
function modelMat(c, s, ry){
  const co=Math.cos(ry||0), si=Math.sin(ry||0);
  return new Float32Array([
    co*s[0], 0, -si*s[0], 0,
    0, s[1], 0, 0,
    si*s[2], 0, co*s[2], 0,
    c[0], c[1], c[2], 1
  ]);
}
gl.enable(gl.DEPTH_TEST); gl.viewport(0,0,__W__,__H__);
window.renderShot = function(shot){
  gl.clearColor(0.08,0.08,0.10,1); gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
  const sensorH = (__H__ >= __W__) ? 36.0 : 24.0;
  const vfov = 2 * Math.atan(sensorH / (2 * shot.cam.focal_mm));
  const PV = mul(persp(vfov, __W__/__H__, 0.08, 40.0), lookAt(shot.cam.pos, shot.cam.target, [0,1,0]));
  for (const b of shot.boxes){
    const ry = b.ry || 0;
    const co=Math.cos(ry), si=Math.sin(ry);
    gl.uniformMatrix4fv(uMVP, false, mul(PV, modelMat(b.c, b.s, ry)));
    gl.uniformMatrix3fv(uNMat, false, new Float32Array([co,0,-si, 0,1,0, si,0,co]));
    gl.uniform3fv(uColor, b.col);
    gl.drawArrays(gl.TRIANGLES, 0, 36);
  }
};
</script></body></html>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Render clean offline 3D box blockouts from JSON config.")
    parser.add_argument("--config", required=True, help="Path to JSON config with width, height, base_boxes, shots")
    parser.add_argument("--out-dir", required=True, help="Output directory for rendered PNG blockouts")
    args = parser.parse_args()

    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    w = int(cfg.get("width", 941))
    h = int(cfg.get("height", 1672))
    base_boxes = cfg.get("base_boxes", [])
    shots = cfg.get("shots", [])

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "_blockout_renderer.html"
    html_path.write_text(HTML_TEMPLATE.replace("__W__", str(w)).replace("__H__", str(h)), encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-gl=angle", "--use-angle=swiftshader"])
        page = browser.new_page(viewport={"width": w, "height": h})
        page.goto(html_path.as_uri())
        for shot in shots:
            payload = {
                "boxes": base_boxes + shot.get("extra_boxes", []),
                "cam": shot["cam"],
            }
            page.evaluate("(x) => window.renderShot(x)", payload)
            out_png = out_dir / f"{shot['id']}.png"
            page.screenshot(path=str(out_png), full_page=False)
            print(f"[OK] {out_png}")
        browser.close()


if __name__ == "__main__":
    main()
