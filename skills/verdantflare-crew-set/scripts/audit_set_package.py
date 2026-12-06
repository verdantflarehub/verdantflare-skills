#!/usr/bin/env python3
"""Deterministic pre-publish & pre-QA gate auditor for verdantflare-crew-set.

Validates:
  1. set.json (if present): schema_version, file existence, byte size & SHA-256 integrity.
  2. scene.glb: GLB v2 header, mesh/primitive counts, Dual-UV (TEXCOORD_0/TEXCOORD_1) presence,
     geometry vs image byte breakdown.
  3. poster.png & cam_thumbs/*.png: decodable image, resolution, and non-black / non-flat luma gate
     (catches occluded CAM_BEV_TOP or broken thumbnails before publishing).
  4. cameras_extrinsics.json (if present): finite positions/targets, non-zero view rays.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def inspect_glb(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    if len(raw) < 28:
        raise ValueError("GLB too small (<28 bytes)")
    magic, version, total_len = struct.unpack("<III", raw[:12])
    if magic != 0x46546C67 or version != 2:
        raise ValueError(f"Invalid GLB header: magic=0x{magic:08x}, version={version}")
    if total_len != len(raw):
        raise ValueError(f"GLB length mismatch: header={total_len}, actual={len(raw)}")
    jlen, jtype = struct.unpack("<II", raw[12:20])
    if jtype != 0x4E4F534A:
        raise ValueError("First GLB chunk is not JSON")
    doc = json.loads(raw[20 : 20 + jlen].decode("utf-8"))

    bvs = doc.get("bufferViews", [])
    img_bytes = 0
    for im in doc.get("images", []):
        if "bufferView" in im:
            img_bytes += bvs[im["bufferView"]]["byteLength"]
    tot_buf = sum(b.get("byteLength", 0) for b in doc.get("buffers", []))
    uv_channels: set[str] = set()
    prim_count = 0
    for m in doc.get("meshes", []):
        for pr in m.get("primitives", []):
            prim_count += 1
            for attr in pr.get("attributes", {}):
                if attr.startswith("TEXCOORD_"):
                    uv_channels.add(attr)
    return {
        "size_bytes": len(raw),
        "size_mib": round(len(raw) / (1024 * 1024), 2),
        "mesh_count": len(doc.get("meshes", [])),
        "primitive_count": prim_count,
        "image_count": len(doc.get("images", [])),
        "image_mb": round(img_bytes / 1e6, 2),
        "geometry_mb": round(max(0, tot_buf - img_bytes) / 1e6, 2),
        "uv_channels": sorted(uv_channels),
        "has_dual_uv": "TEXCOORD_0" in uv_channels and "TEXCOORD_1" in uv_channels,
    }


def inspect_spz_v2(spz_path: Path) -> dict[str, Any]:
    raw_gz = spz_path.read_bytes()
    if len(raw_gz) < 18:
        raise ValueError("SPZ file too small")
    raw = gzip.decompress(raw_gz)
    if len(raw) < 16:
        raise ValueError(f"SPZ decompressed header truncated ({len(raw)} bytes)")
    magic, version, num_points, sh_degree, frac_bits, flags, _reserved = struct.unpack("<IIIBBBB", raw[:16])
    if magic != 0x5053474E or version != 2:
        raise ValueError(f"Invalid SPZ header: magic=0x{magic:08x}, version={version}")
    if num_points == 0:
        raise ValueError("SPZ contains 0 gaussians")
    sh_dim_map = {0: 0, 1: 9, 2: 24, 3: 45}
    if sh_degree not in sh_dim_map:
        raise ValueError(f"Unsupported SPZ sh_degree={sh_degree}")
    expected_bytes = 16 + num_points * (19 + sh_dim_map[sh_degree])
    if len(raw) != expected_bytes:
        raise ValueError(f"SPZ v2 payload length mismatch: expected {expected_bytes}, got {len(raw)}")
    return {
        "name": spz_path.name,
        "size_mib": round(len(raw_gz) / (1024 * 1024), 2),
        "version": version,
        "num_points": num_points,
        "sh_degree": sh_degree,
        "fractional_bits": frac_bits,
        "flags": flags,
        "decodable": True,
    }


def inspect_image_luma(img_path: Path, min_mean: float = 8.0, min_std: float = 4.0) -> dict[str, Any]:
    from PIL import Image, ImageStat

    with Image.open(img_path) as im:
        im.load()
        w, h = im.size
        gray = im.convert("L")
        stat = ImageStat.Stat(gray)
        mean_luma = float(stat.mean[0])
        std_luma = float(stat.stddev[0])
    ok = mean_luma >= min_mean and std_luma >= min_std
    return {
        "path": img_path.name,
        "width": w,
        "height": h,
        "mean_luma": round(mean_luma, 2),
        "std_luma": round(std_luma, 2),
        "ok": ok,
    }


def audit_package(pkg_dir: Path, require_spz: bool = False, min_mean_luma: float = 8.0) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    report: dict[str, Any] = {"package_dir": str(pkg_dir), "errors": errors, "warnings": warnings}

    if not pkg_dir.is_dir():
        errors.append(f"Package directory does not exist: {pkg_dir}")
        report["status"] = "FAIL"
        return report

    # 1. scene.glb
    glb_path = pkg_dir / "scene.glb"
    if not glb_path.is_file():
        errors.append("Missing required scene.glb")
    else:
        try:
            glb_info = inspect_glb(glb_path)
            report["glb"] = glb_info
            if glb_info["mesh_count"] == 0:
                errors.append("scene.glb contains 0 meshes")
            if not glb_info["has_dual_uv"]:
                if require_spz:
                    errors.append("scene.glb missing required Dual-UV (TEXCOORD_0 + TEXCOORD_1) for v1.2 dual-layer package")
                else:
                    warnings.append("scene.glb does not contain Dual-UV (TEXCOORD_0 + TEXCOORD_1)")
        except Exception as exc:
            errors.append(f"scene.glb parse error: {exc}")

    # 2. Optional/required scene.spz (strict Niantic SPZ v2 decode check)
    spz_files = sorted(p for p in pkg_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".spz")
    if spz_files:
        spz_reports: list[dict[str, Any]] = []
        for p in spz_files:
            if p.stat().st_size == 0:
                spz_reports.append({"name": p.name, "size_mib": 0.0, "decodable": False, "error": "Empty .spz file"})
                errors.append("Empty .spz file")
                continue
            try:
                spz_reports.append(inspect_spz_v2(p))
            except Exception as exc:
                spz_reports.append({"name": p.name, "size_mib": round(p.stat().st_size / (1024 * 1024), 2), "decodable": False, "error": str(exc)})
                errors.append(f"{p.name}: invalid SPZ v2 ({exc})")
        report["spz"] = spz_reports
    elif require_spz:
        errors.append("Missing required 3DGS .spz realistic layer (set-package v1.2)")

    if require_spz and spz_files and len(spz_files) != 1:
        errors.append("Expected exactly one .spz file")

    # 3. poster.png + cam_thumbs/*.png
    thumb_results: list[dict[str, Any]] = []
    poster = pkg_dir / "poster.png"
    if not poster.is_file():
        errors.append("Missing required poster.png")
    else:
        try:
            p_res = inspect_image_luma(poster, min_mean=min_mean_luma)
            report["poster"] = p_res
            if not p_res["ok"]:
                errors.append(f"poster.png failed visibility check (mean={p_res['mean_luma']}, std={p_res['std_luma']})")
        except Exception as exc:
            errors.append(f"poster.png decode error: {exc}")

    thumbs_dir = pkg_dir / "cameras" if (pkg_dir / "cameras").is_dir() else pkg_dir / "cam_thumbs"
    thumbs_rel_prefix = thumbs_dir.name
    if thumbs_dir.is_dir():
        for tp in sorted(thumbs_dir.glob("*.png")):
            try:
                res = inspect_image_luma(tp, min_mean=min_mean_luma)
                thumb_results.append(res)
                if not res["ok"]:
                    errors.append(
                        f"Camera thumbnail {tp.name} is black/flat (mean={res['mean_luma']}, std={res['std_luma']})"
                    )
            except Exception as exc:
                errors.append(f"Camera thumbnail {tp.name} decode error: {exc}")
        report["cam_thumbs"] = thumb_results
        if not thumb_results:
            warnings.append(f"{thumbs_rel_prefix} directory exists but has 0 PNG thumbnails")
    else:
        warnings.append("No cameras or cam_thumbs directory found")

    # 4. cameras_extrinsics.json
    cam_json = pkg_dir / "cameras_extrinsics.json"
    if cam_json.is_file():
        try:
            cam_doc = json.loads(cam_json.read_text(encoding="utf-8"))
            cams = cam_doc.get("cameras", [])
            report["camera_count"] = len(cams)
            for c in cams:
                cid = c.get("id", "<unnamed>")
                pos = c.get("position", [])
                tgt = c.get("target", [])
                if len(pos) != 3 or len(tgt) != 3 or not all(math.isfinite(float(x)) for x in pos + tgt):
                    errors.append(f"Camera {cid} has invalid position/target")
                    continue
                dist = math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(pos, tgt)))
                if dist < 1e-4:
                    errors.append(f"Camera {cid} has zero look distance")
        except Exception as exc:
            errors.append(f"cameras_extrinsics.json parse error: {exc}")

    # 5. set.json checksum audit (if present)
    set_json = pkg_dir / "set.json"
    if set_json.is_file():
        try:
            sdoc = json.loads(set_json.read_text(encoding="utf-8"))
            files_field = sdoc.get("files", {})
            entries = (
                {item["path"]: item for item in files_field if isinstance(item, dict) and "path" in item}
                if isinstance(files_field, list)
                else (files_field if isinstance(files_field, dict) else {})
            )
            checked = 0
            for rel, meta in entries.items():
                fp = pkg_dir / rel
                if not fp.is_file():
                    errors.append(f"set.json lists missing file: {rel}")
                    continue
                exp_size = int(meta.get("size", meta.get("bytes", -1)))
                act_size = fp.stat().st_size
                if exp_size >= 0 and act_size != exp_size:
                    errors.append(f"set.json size mismatch for {rel}: expected {exp_size}, got {act_size}")
                exp_sha = str(meta.get("sha256", ""))
                if exp_sha:
                    act_sha = sha256_file(fp)
                    if act_sha != exp_sha:
                        errors.append(f"set.json sha256 mismatch for {rel}")
                checked += 1
            report["set_json_files_checked"] = checked
        except Exception as exc:
            errors.append(f"set.json parse error: {exc}")

    if require_spz or cam_json.exists() or set_json.exists():
        actual = {p.relative_to(pkg_dir).as_posix() for p in thumbs_dir.glob("*.png") if p.is_file()}
        for manifest in (set_json, cam_json):
            try:
                cameras = json.loads(manifest.read_text(encoding="utf-8"))["cameras"]
                if not isinstance(cameras, list) or not cameras:
                    raise ValueError("expected a non-empty cameras array")
                expected = set()
                for camera in cameras:
                    cid = camera["id"]
                    if not isinstance(cid, str) or not cid.strip():
                        raise ValueError("missing camera id")
                    thumb = f"{thumbs_rel_prefix}/{cid}.png"
                    if thumb in expected:
                        raise ValueError(f"duplicate camera id: {cid}")
                    if camera.get("thumbnail", thumb) != thumb:
                        raise ValueError(f"thumbnail mismatch for {cid}")
                    expected.add(thumb)
                if expected != actual:
                    errors.append(f"{manifest.name}: thumbnail mismatch: {sorted(expected ^ actual)}")
            except (OSError, ValueError, KeyError, TypeError) as exc:
                errors.append(f"{manifest.name}: invalid camera thumbnail mapping: {exc}")

    report["status"] = "PASS" if not errors else "FAIL"
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description="Audit a verdantflare-crew-set package directory before publish/QA.")
    ap.add_argument("package_dir", type=Path, help="Path to set package directory containing scene.glb / poster.png")
    ap.add_argument("--require-spz", action="store_true", help="Fail if no .spz 3DGS realistic layer is present")
    ap.add_argument("--min-luma", type=float, default=8.0, help="Minimum mean luma for non-black thumbnail check")
    args = ap.parse_args()

    res = audit_package(args.package_dir, require_spz=args.require_spz, min_mean_luma=args.min_luma)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
