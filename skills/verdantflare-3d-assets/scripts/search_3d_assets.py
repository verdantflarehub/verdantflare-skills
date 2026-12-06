#!/usr/bin/env python3
"""Free & open-source AAA 3D asset sourcing, CC0 PBR/HDRI fetching, and GLB/glTF intake auditor.

Zero external dependencies (Python 3.10+ standard library only).
Strictly excludes paid/commercial-paywall assets.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

USER_AGENT = "VerdantFlare-3D-Assets/0.1 (+https://github.com/verdantflarehub)"

# Curated zero-cost, high-fidelity AAA 3D scene & PBR/HDRI catalog.
CURATED_CATALOG: list[dict[str, Any]] = [
    {
        "id": "nvidia-orca-emerald-square",
        "name": "NVIDIA ORCA Emerald Square",
        "platform": "NVIDIA ORCA",
        "license": "NVIDIA ORCA Free Research",
        "formats": ["FBX", "USD"],
        "tags": ["urban", "city", "intersection", "street", "ad01", "driving"],
        "url": "https://developer.nvidia.com/orca/nvidia-emerald-square",
        "notes": "北美现代城市十字路口与商业街区，红绿灯与建筑细节完整，适合 AD-01 城市十字路口。",
    },
    {
        "id": "nvidia-orca-lumberyard-bistro",
        "name": "Amazon Lumberyard Bistro",
        "platform": "NVIDIA ORCA",
        "license": "CC-BY 4.0",
        "formats": ["FBX", "glTF"],
        "tags": ["urban", "street", "bistro", "paris", "intersection", "exterior", "interior"],
        "url": "https://developer.nvidia.com/orca/amazon-lumberyard-bistro",
        "notes": "巴黎十字街口与室内外一体化影游级扫描场景，石板路与建筑细节丰富。",
    },
    {
        "id": "nvidia-simready-openusd",
        "name": "NVIDIA SimReady & Physical AI OpenUSD Assets",
        "platform": "Hugging Face / NVIDIA Omniverse",
        "license": "NVIDIA Open Asset / Free",
        "formats": ["USD", "USDC"],
        "tags": ["urban", "warehouse", "garage", "driving", "props", "vehicles", "industrial"],
        "url": "https://docs.omniverse.nvidia.com/usd/latest/usd_content_samples/downloadable_packs.html",
        "notes": "官方免费仿真级 OpenUSD 资产库，物理尺度精准，Blender 原生支持 USD 导入。",
    },
    {
        "id": "sketchfab-cc0-parking-garage",
        "name": "Sketchfab Free Downloadable Underground Parking Garages (CC0 / CC-BY)",
        "platform": "Sketchfab",
        "license": "CC0 / CC-BY",
        "formats": ["GLB", "glTF", "FBX"],
        "tags": ["garage", "parking", "underground", "ad02", "interior", "concrete"],
        "url": "https://sketchfab.com/search?features=downloadable&licenses=cc0&licenses=by&q=underground+parking+garage&type=models",
        "notes": "配合 `sketchfab` 子命令按面数与许可实时筛选地下车库（含柱网、坡道、标线），适合 AD-02。",
    },
    {
        "id": "sketchfab-cc0-highway-tunnel",
        "name": "Sketchfab Free Downloadable Highway & Road Tunnels (CC0 / CC-BY)",
        "platform": "Sketchfab",
        "license": "CC0 / CC-BY",
        "formats": ["GLB", "glTF", "FBX"],
        "tags": ["tunnel", "highway", "road", "ad03", "driving", "concrete"],
        "url": "https://sketchfab.com/search?features=downloadable&licenses=cc0&licenses=by&q=highway+tunnel&type=models",
        "notes": "配合 `sketchfab` 子命令筛选高速隧道衬砌、防撞墙与风机结构，适合 AD-03。",
    },
    {
        "id": "polyhaven-cc0-pbr-hdri",
        "name": "Poly Haven 100% CC0 4K/8K PBR Textures, HDRIs & 3D Models",
        "platform": "Poly Haven",
        "license": "CC0-1.0",
        "formats": ["EXR", "HDR", "PNG", "JPG", "glTF", "BLEND"],
        "tags": ["pbr", "texture", "hdri", "asphalt", "concrete", "tunnel", "garage", "urban", "street"],
        "url": "https://polyhaven.com/",
        "notes": "100% CC0，支持通过 `polyhaven` 子命令直下 4K 沥青/混凝土贴图与 Short Tunnel / Urban HDRI。",
    },
    {
        "id": "ambientcg-cc0-pbr",
        "name": "ambientCG 100% CC0 4K/8K PBR Materials",
        "platform": "ambientCG",
        "license": "CC0-1.0",
        "formats": ["PNG", "JPG", "USDZ"],
        "tags": ["pbr", "texture", "asphalt", "concrete", "road", "metal", "epoxy", "garage", "tunnel"],
        "url": "https://ambientcg.com/",
        "notes": "海量 100% CC0 道路标线、湿沥青、环氧地坪与工业混凝土 PBR 贴图。",
    },
    {
        "id": "carla-simulator-towns",
        "name": "CARLA Simulator Open-Source Autonomous Driving Towns (Town01-Town15)",
        "platform": "GitHub (CARLA)",
        "license": "MIT",
        "formats": ["Unreal -> USD/FBX"],
        "tags": ["urban", "intersection", "highway", "tunnel", "ad01", "ad03", "driving"],
        "url": "https://github.com/carla-simulator/carla",
        "notes": "专业自动驾驶开源地图库（含十字路口、高架、隧道），需经 UE 导出 USD/FBX 后进 Blender。",
    },
]

ALLOWED_SKETCHFAB_LICENSES = {"cc0", "by", "by-sa"}


def _http_get_json(url: str, timeout: float = 20.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dest: Path, timeout: float = 60.0) -> dict[str, Any]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    h = hashlib.sha256()
    size = 0
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as f:
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            size += len(chunk)
    return {"file": dest.name, "size": size, "sha256": h.hexdigest(), "url": url}


def cmd_catalog(args: argparse.Namespace) -> int:
    q = (args.scene or "").strip().lower()
    matches = []
    for item in CURATED_CATALOG:
        if not q:
            matches.append(item)
            continue
        hay = " ".join([item["id"], item["name"], item["platform"], item["notes"], *item["tags"]]).lower()
        if any(tok in hay for tok in q.split()):
            matches.append(item)
    print(json.dumps({"count": len(matches), "items": matches}, ensure_ascii=False, indent=2))
    return 0


def search_sketchfab(
    query: str,
    licenses: list[str],
    limit: int = 10,
    fetcher: Any = _http_get_json,
) -> list[dict[str, Any]]:
    clean_lics = [lic.strip().lower() for lic in licenses if lic.strip().lower() in ALLOWED_SKETCHFAB_LICENSES]
    if not clean_lics:
        clean_lics = ["cc0", "by"]
    params = urllib.parse.urlencode({
        "type": "models",
        "q": query,
        "downloadable": "true",
        "count": str(max(1, min(limit, 24))),
        "sort_by": "-likeCount",
    })
    # Sketchfab accepts repeated licenses=... query params
    lic_qs = "&".join(f"licenses={urllib.parse.quote(l)}" for l in clean_lics)
    url = f"https://api.sketchfab.com/v3/search?{params}&{lic_qs}"
    data = fetcher(url)
    out: list[dict[str, Any]] = []
    for m in data.get("results", []):
        if not m.get("isDownloadable"):
            continue
        if (m.get("price") or 0) > 0:
            continue
        lic_slug = str((m.get("license") or {}).get("slug") or "").lower()
        if lic_slug and lic_slug not in ALLOWED_SKETCHFAB_LICENSES:
            continue
        out.append({
            "uid": m.get("uid", ""),
            "name": m.get("name", ""),
            "license": lic_slug or "unknown",
            "author": (m.get("user") or {}).get("displayName", ""),
            "vertex_count": m.get("vertexCount", 0),
            "face_count": m.get("faceCount", 0),
            "viewer_url": m.get("viewerUrl", ""),
            "downloadable": True,
        })
    return out[:limit]


def cmd_sketchfab(args: argparse.Namespace) -> int:
    lics = [x for x in args.licenses.split(",") if x.strip()]
    try:
        items = search_sketchfab(args.query, lics, limit=args.limit)
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps({"query": args.query, "count": len(items), "items": items}, ensure_ascii=False, indent=2))
    return 0


def search_polyhaven(
    asset_type: str,
    query: str,
    limit: int = 10,
    fetcher: Any = _http_get_json,
) -> list[dict[str, Any]]:
    url = f"https://api.polyhaven.com/assets?t={urllib.parse.quote(asset_type)}"
    data = fetcher(url)
    tokens = [t for t in query.lower().split() if t]
    matches: list[dict[str, Any]] = []
    for aid, meta in data.items():
        name = str(meta.get("name", aid))
        tags = [str(t) for t in (meta.get("tags") or [])]
        cats = [str(c) for c in (meta.get("categories") or [])]
        hay = " ".join([aid, name, *tags, *cats]).lower()
        if tokens and not all(tok in hay for tok in tokens):
            continue
        matches.append({
            "id": aid,
            "name": name,
            "type": asset_type,
            "license": "CC0-1.0",
            "categories": cats,
            "tags": tags[:10],
            "download_count": meta.get("download_count", 0),
            "url": f"https://polyhaven.com/a/{aid}",
        })
    matches.sort(key=lambda x: x["download_count"], reverse=True)
    return matches[:limit]


def download_polyhaven_asset(
    asset_id: str,
    asset_type: str,
    res: str,
    out_dir: Path,
    fetcher: Any = _http_get_json,
    downloader: Any = _download_file,
) -> dict[str, Any]:
    files_meta = fetcher(f"https://api.polyhaven.com/files/{urllib.parse.quote(asset_id)}")
    downloaded: list[dict[str, Any]] = []
    target_dir = out_dir / asset_id
    target_dir.mkdir(parents=True, exist_ok=True)

    if asset_type == "hdris":
        hdri_block = files_meta.get("hdri", {})
        res_block = hdri_block.get(res) or hdri_block.get("4k") or hdri_block.get("2k") or {}
        chosen = res_block.get("exr") or res_block.get("hdr")
        if not chosen or "url" not in chosen:
            raise ValueError(f"No EXR/HDR file found for HDRI {asset_id} at resolution {res}")
        fname = Path(urllib.parse.urlparse(chosen["url"]).path).name
        downloaded.append(downloader(chosen["url"], target_dir / fname))
    elif asset_type == "textures":
        for map_name in ("Diffuse", "nor_gl", "Rough", "AO", "arm", "Displacement"):
            mblock = files_meta.get(map_name)
            if not isinstance(mblock, dict):
                continue
            res_block = mblock.get(res) or mblock.get("4k") or mblock.get("2k")
            if not isinstance(res_block, dict):
                continue
            fmt = res_block.get("png") or res_block.get("jpg") or res_block.get("exr")
            if isinstance(fmt, dict) and "url" in fmt:
                fname = Path(urllib.parse.urlparse(fmt["url"]).path).name
                downloaded.append(downloader(fmt["url"], target_dir / fname))
        if not downloaded:
            raise ValueError(f"No texture maps found for {asset_id} at resolution {res}")
    else:
        gltf_block = (files_meta.get("gltf") or {}).get(res) or (files_meta.get("gltf") or {}).get("4k") or {}
        gltf_entry = gltf_block.get("gltf")
        if not isinstance(gltf_entry, dict) or "url" not in gltf_entry:
            raise ValueError(f"No glTF model entry found for {asset_id} at resolution {res}")
        fname = Path(urllib.parse.urlparse(gltf_entry["url"]).path).name
        downloaded.append(downloader(gltf_entry["url"], target_dir / fname))
        for inc_rel, inc_info in (gltf_entry.get("include") or {}).items():
            if isinstance(inc_info, dict) and "url" in inc_info:
                downloaded.append(downloader(inc_info["url"], target_dir / inc_rel))

    manifest = {
        "asset_id": asset_id,
        "platform": "Poly Haven",
        "type": asset_type,
        "resolution": res,
        "license": "CC0-1.0",
        "source_url": f"https://polyhaven.com/a/{asset_id}",
        "files": downloaded,
    }
    (target_dir / "asset_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def cmd_polyhaven(args: argparse.Namespace) -> int:
    try:
        if args.download:
            aid = args.asset_id
            if not aid:
                found = search_polyhaven(args.type, args.query or "", limit=1)
                if not found:
                    print(json.dumps({"error": "No matching Poly Haven asset found"}, ensure_ascii=False), file=sys.stderr)
                    return 1
                aid = found[0]["id"]
            manifest = download_polyhaven_asset(aid, args.type, args.res, Path(args.download))
            print(json.dumps(manifest, ensure_ascii=False, indent=2))
            return 0
        items = search_polyhaven(args.type, args.query or "", limit=args.limit)
        print(json.dumps({"type": args.type, "query": args.query or "", "count": len(items), "items": items}, ensure_ascii=False, indent=2))
        return 0
    except (urllib.error.URLError, TimeoutError, ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


def audit_gltf_file(path: Path, min_span: float = 0.5, max_span: float = 2000.0) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if not path.is_file():
        return {"path": str(path), "status": "FAIL", "errors": ["File does not exist"], "warnings": []}

    ext = path.suffix.lower()
    raw = path.read_bytes()
    doc: dict[str, Any]
    try:
        if ext == ".glb":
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
        elif ext == ".gltf":
            doc = json.loads(raw.decode("utf-8"))
        else:
            return {
                "path": str(path),
                "status": "WARN",
                "errors": [],
                "warnings": [f"Non-glTF format ({ext}); convert via Blender to .glb before final AAA intake audit"],
            }
    except Exception as exc:
        return {"path": str(path), "status": "FAIL", "errors": [f"Parse error: {exc}"], "warnings": []}

    meshes = doc.get("meshes") or []
    materials = doc.get("materials") or []
    images = doc.get("images") or []
    accessors = doc.get("accessors") or []

    prim_count = 0
    has_position = False
    uv_channels: set[str] = set()
    bbox_min = [math.inf, math.inf, math.inf]
    bbox_max = [-math.inf, -math.inf, -math.inf]

    for m in meshes:
        for pr in m.get("primitives") or []:
            prim_count += 1
            attrs = pr.get("attributes") or {}
            if "POSITION" in attrs:
                has_position = True
                acc_idx = attrs["POSITION"]
                if isinstance(acc_idx, int) and 0 <= acc_idx < len(accessors):
                    acc = accessors[acc_idx]
                    amin = acc.get("min")
                    amax = acc.get("max")
                    if isinstance(amin, list) and len(amin) == 3 and isinstance(amax, list) and len(amax) == 3:
                        for i in range(3):
                            bbox_min[i] = min(bbox_min[i], float(amin[i]))
                            bbox_max[i] = max(bbox_max[i], float(amax[i]))
            for k in attrs:
                if k.startswith("TEXCOORD_"):
                    uv_channels.add(k)

    if len(meshes) == 0 or prim_count == 0:
        errors.append("Asset contains 0 meshes/primitives")
    if not has_position:
        errors.append("Missing POSITION attribute on primitives")
    if len(materials) == 0:
        errors.append("Asset contains 0 materials")
    if len(images) == 0:
        warnings.append("Asset has 0 embedded/referenced textures; pair with CC0 4K PBR materials before AAA rendering")
    if "TEXCOORD_0" not in uv_channels:
        warnings.append("Missing TEXCOORD_0 UV channel")
    if "TEXCOORD_1" not in uv_channels:
        warnings.append("Missing TEXCOORD_1 (Dual-UV bake channel will be generated in Stage 4)")

    bbox_size: list[float] | None = None
    if all(math.isfinite(x) for x in bbox_min + bbox_max):
        bbox_size = [round(bbox_max[i] - bbox_min[i], 3) for i in range(3)]
        max_dim = max(bbox_size)
        if max_dim < min_span:
            warnings.append(f"Max bounding span {max_dim}m < {min_span}m (possible scale mismatch)")
        if max_dim > max_span:
            warnings.append(f"Max bounding span {max_dim}m > {max_span}m (possible cm/mm exported as meters)")

    status = "FAIL" if errors else ("WARN" if warnings else "PASS")
    return {
        "path": str(path),
        "status": status,
        "size_mib": round(len(raw) / (1024 * 1024), 3),
        "mesh_count": len(meshes),
        "primitive_count": prim_count,
        "material_count": len(materials),
        "image_count": len(images),
        "uv_channels": sorted(uv_channels),
        "has_dual_uv": "TEXCOORD_0" in uv_channels and "TEXCOORD_1" in uv_channels,
        "bbox_size_m": bbox_size,
        "errors": errors,
        "warnings": warnings,
    }


def cmd_audit(args: argparse.Namespace) -> int:
    report = audit_gltf_file(Path(args.path), min_span=args.min_span, max_span=args.max_span)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] in ("PASS", "WARN") else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Free & open-source 3D asset sourcing, CC0 PBR/HDRI fetch, and intake audit.")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_cat = sub.add_parser("catalog", help="List curated free/open-source AAA 3D asset sources")
    p_cat.add_argument("--scene", default="", help="Optional scene keyword filter (e.g. urban, garage, tunnel)")
    p_cat.set_defaults(func=cmd_catalog)

    p_sf = sub.add_parser("sketchfab", help="Search free downloadable CC0/CC-BY 3D models on Sketchfab")
    p_sf.add_argument("--query", required=True, help="English search query")
    p_sf.add_argument("--licenses", default="cc0,by", help="Comma-separated allowed licenses (cc0,by,by-sa)")
    p_sf.add_argument("--limit", type=int, default=10)
    p_sf.set_defaults(func=cmd_sketchfab)

    p_ph = sub.add_parser("polyhaven", help="Search or download 100% CC0 textures/HDRIs/models from Poly Haven")
    p_ph.add_argument("--type", choices=["textures", "hdris", "models"], default="textures")
    p_ph.add_argument("--query", default="", help="Search keywords")
    p_ph.add_argument("--asset-id", default="", help="Exact Poly Haven asset ID for --download")
    p_ph.add_argument("--res", default="4k", help="Target resolution (1k, 2k, 4k, 8k)")
    p_ph.add_argument("--limit", type=int, default=10)
    p_ph.add_argument("--download", default="", help="Output directory to download asset + asset_manifest.json")
    p_ph.set_defaults(func=cmd_polyhaven)

    p_aud = sub.add_parser("audit", help="Audit a local .glb/.gltf 3D asset for AAA intake readiness")
    p_aud.add_argument("path", help="Path to .glb or .gltf file")
    p_aud.add_argument("--min-span", type=float, default=0.5)
    p_aud.add_argument("--max-span", type=float, default=2000.0)
    p_aud.set_defaults(func=cmd_audit)
    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
