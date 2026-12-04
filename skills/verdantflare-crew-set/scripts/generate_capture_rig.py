#!/usr/bin/env python3
"""Deterministic 3-layer multi-view + frozen Held-out camera trajectory generator
for Linux+K8s+RTX 5090 Cycles Path-Tracing -> 3DGS (.spz) training.

Generates GLTF Y-up 4x4 row-major c2w camera matrices (Three.js -Z forward, +Y up)
with verified orthonormality and >= 3 frozen Held-out evaluation viewpoints.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any


def _sub(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    if l < 1e-8:
        raise ValueError("Zero-length vector in camera basis")
    return (v[0] / l, v[1] / l, v[2] / l)


def look_at_c2w_yup(
    pos: tuple[float, float, float],
    target: tuple[float, float, float],
    up: tuple[float, float, float] = (0.0, 1.0, 0.0),
) -> list[list[float]]:
    """Return 4x4 row-major camera-to-world matrix in GLTF Y-up (-Z forward)."""
    z_axis = _norm(_sub(pos, target))  # camera +Z points backward
    x_axis = _norm(_cross(up, z_axis))
    y_axis = _cross(z_axis, x_axis)
    return [
        [round(x_axis[0], 6), round(y_axis[0], 6), round(z_axis[0], 6), round(pos[0], 4)],
        [round(x_axis[1], 6), round(y_axis[1], 6), round(z_axis[1], 6), round(pos[1], 4)],
        [round(x_axis[2], 6), round(y_axis[2], 6), round(z_axis[2], 6), round(pos[2], 4)],
        [0.0, 0.0, 0.0, 1.0],
    ]


def check_orthonormal(m: list[list[float]], tol: float = 1e-4) -> bool:
    cols = [(m[0][j], m[1][j], m[2][j]) for j in range(3)]
    for i in range(3):
        for j in range(3):
            dot = sum(cols[i][k] * cols[j][k] for k in range(3))
            exp = 1.0 if i == j else 0.0
            if abs(dot - exp) > tol:
                return False
    return True


def generate_rig(
    center: tuple[float, float, float],
    radius: float,
    low_count: int = 80,
    mid_count: int = 60,
    high_count: int = 40,
    heldout_count: int = 6,
    focal_mm: float = 28.0,
) -> dict[str, Any]:
    cx, cy, cz = center
    layers = [
        ("low_eye", low_count, radius, 1.6, 1.4),
        ("mid_oblique", mid_count, radius * 1.12, 4.2, 1.8),
        ("high_overview", high_count, radius * 0.85, 7.5, 1.2),
    ]
    train_views: list[dict[str, Any]] = []
    heldout_views: list[dict[str, Any]] = []

    idx = 0
    for layer_name, count, rad, h_y, tgt_y in layers:
        for k in range(count):
            ang = 2.0 * math.pi * (k / float(count))
            px = cx + rad * math.cos(ang)
            py = cy + h_y
            pz = cz + rad * math.sin(ang)
            tgt = (cx, cy + tgt_y, cz)
            c2w = look_at_c2w_yup((px, py, pz), tgt)
            if not check_orthonormal(c2w):
                raise RuntimeError(f"Non-orthonormal c2w generated at {layer_name}_{k}")
            train_views.append(
                {
                    "id": f"TR_{idx:03d}_{layer_name}",
                    "layer": layer_name,
                    "split": "train",
                    "focal_length_mm": focal_mm,
                    "position": [round(px, 4), round(py, 4), round(pz, 4)],
                    "target": [round(tgt[0], 4), round(tgt[1], 4), round(tgt[2], 4)],
                    "c2w": c2w,
                }
            )
            idx += 1

    # Frozen Held-out evaluation cameras (phase-shifted by half-step so never duplicating train views)
    for k in range(heldout_count):
        ang = 2.0 * math.pi * ((k + 0.5) / float(heldout_count))
        rad = radius * (0.72 if k % 2 == 0 else 1.05)
        h_y = 1.65 if k % 2 == 0 else 3.8
        px = cx + rad * math.cos(ang)
        py = cy + h_y
        pz = cz + rad * math.sin(ang)
        tgt = (cx, cy + 1.5, cz)
        c2w = look_at_c2w_yup((px, py, pz), tgt)
        if not check_orthonormal(c2w):
            raise RuntimeError(f"Non-orthonormal held-out c2w at {k}")
        heldout_views.append(
            {
                "id": f"HO_{k:02d}",
                "layer": "heldout_frozen",
                "split": "heldout",
                "focal_length_mm": focal_mm,
                "position": [round(px, 4), round(py, 4), round(pz, 4)],
                "target": [round(tgt[0], 4), round(tgt[1], 4), round(tgt[2], 4)],
                "c2w": c2w,
            }
        )

    return {
        "schema": "vf-3dgs-capture-rig/v1",
        "coordinate_system": "gltf-y-up",
        "center": list(center),
        "radius_m": radius,
        "train_count": len(train_views),
        "heldout_count": len(heldout_views),
        "train_views": train_views,
        "heldout_views": heldout_views,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate 3-layer 3DGS capture rig + frozen Held-out cameras.")
    ap.add_argument("--center", nargs=3, type=float, default=[0.0, 0.0, 0.0], help="Scene center X Y Z (GLTF Y-up)")
    ap.add_argument("--radius", type=float, default=12.0, help="Primary capture ring radius in meters")
    ap.add_argument("--low", type=int, default=80)
    ap.add_argument("--mid", type=int, default=60)
    ap.add_argument("--high", type=int, default=40)
    ap.add_argument("--heldout", type=int, default=6)
    ap.add_argument("--out", type=Path, required=True, help="Output JSON path")
    args = ap.parse_args()

    rig = generate_rig(
        center=(args.center[0], args.center[1], args.center[2]),
        radius=args.radius,
        low_count=args.low,
        mid_count=args.mid,
        high_count=args.high,
        heldout_count=args.heldout,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rig, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"GENERATED_CAPTURE_RIG: train={rig['train_count']} heldout={rig['heldout_count']} -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
