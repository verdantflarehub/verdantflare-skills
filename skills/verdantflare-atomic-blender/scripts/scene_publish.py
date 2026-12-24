"""Scene asset registration gate. Run after v1.2 validation, before world.register."""
from pathlib import PurePosixPath
import re


def validate_thumbnail(files, file_ids):
    """Check only files included in this asset, never a sibling project's cover."""
    index = {row["file_id"]: row for row in files}
    if not file_ids or len(set(file_ids)) != len(file_ids) or set(file_ids) - index.keys():
        raise ValueError("Invalid scene file selection")
    selected = [index[key] for key in file_ids]
    covers = [f for f in selected if f.get("role") == "thumbnail"]
    if len(covers) != 1:
        raise ValueError("Scene requires exactly one role=thumbnail cover")
    cover = covers[0]
    path = PurePosixPath(cover["path"].replace("\\", "/").lower())
    if path.stem not in {"thumbnail", "cover"} or path.suffix not in {".png", ".jpg", ".jpeg", ".webp"}:
        raise ValueError("Use a dedicated thumbnail or cover image, never a texture")
    if any(re.fullmatch(r"textures?|maps?|lightmaps?|materials?|贴图", part) for part in path.parts[:-1]):
        raise ValueError("Texture folders cannot supply the scene cover")
    ref = cover.get("content_ref") or {}
    if not ref.get("version_id"):
        raise ValueError("Missing thumbnail content reference")
    for other in selected:
        if other is cover:
            continue
        candidate = other.get("content_ref") or {}
        if candidate.get("version_id") == ref["version_id"] or (
            ref.get("sha256") and ref["sha256"] == candidate.get("sha256")
        ):
            raise ValueError("Cover reuses another scene file")
    return cover


def _display_name(value, internal_id=None):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or value == internal_id or not any(c.isalpha() for c in value)
            or re.fullmatch(r"(cam(era)?|view|shot|scene|set|untitled|default|未命名|机位)[ _.-]*\d*", value, re.I)
            or re.search(r"[/\\_]|[0-9a-f]{8}-[0-9a-f-]{27}|\.(jpg|png|glb|json)$", value, re.I)):
        raise ValueError("Replace internal identifiers with a readable title or camera label")


def validate_presentation(files, file_ids, package):
    cover = validate_thumbnail(files, file_ids)
    selected = [f for f in files if f["file_id"] in file_ids]
    manifests = [f for f in selected if f.get("role") == "set_package"]
    if len(manifests) != 1 or not re.fullmatch(r"sets/[^/\\]+/set\.json", manifests[0]["path"]):
        raise ValueError("Require sets/<name>/set.json with role=set_package")
    base = manifests[0]["path"][:-len("set.json")]
    paths = {f["path"]: f for f in selected}
    if (len(paths) != len(selected) or base.split("/")[1] in (".", "..")
            or any(not p.startswith(base) or "\\" in p or ".." in p.split("/") for p in paths)
            or not cover["path"].startswith(base)):
        raise ValueError("Keep all selected scene files in one set directory")
    _display_name(package.get("title"))
    thumbnails = {f["path"] for f in package["files"] if f.get("mime") == "image/png"}
    seen = set()
    if not package.get("cameras"):
        raise ValueError("Missing scene cameras")
    for camera in package["cameras"]:
        cid = camera["id"]
        _display_name(camera.get("label"), cid)
        if cid in seen or not re.fullmatch(r"[^/\\]+", cid):
            raise ValueError("Invalid camera ID")
        seen.add(cid)
        thumb = f"cameras/thumb-{cid}.png"
        if (camera.get("thumbnail") != thumb or thumb not in thumbnails
                or base + thumb not in paths or base + f"cameras/{cid}.jpg" not in paths):
            raise ValueError(f"Missing preview or registered thumbnail for {cid}")


def register_scene(invoke, head, request, package, open_view, evidence_dir):
    """open_view(receipt, view) must navigate and wait for the asset, returning a Playwright locator."""
    if request["asset_type"] != "scene" or request["source_revision_id"] != head["revision_id"]:
        raise ValueError("Refresh the project and review the scene revision")
    validate_presentation(head["manifest"]["files"], request["file_ids"], package)
    if not callable(open_view):
        raise ValueError("Provide a live browser verification adapter")
    receipt = invoke("world.register", **request)
    verify_views(receipt, open_view, evidence_dir)
    return receipt


def verify_views(receipt, open_view, evidence_dir):
    """Resume verification without re-registering the asset if browser checks failed."""
    from pathlib import Path
    import json
    out = Path(evidence_dir) / receipt["asset_version_id"]
    out.mkdir(parents=True, exist_ok=True)
    (out / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    images = set()
    for view in ("list", "detail", "viewer"):
        locator = open_view(receipt, view)
        locator.wait_for(state="visible")
        if not locator.page.url.startswith(("https://", "http://")):
            raise ValueError("Expected live application URL")
        image = locator.page.screenshot(type="png")
        if not image.startswith(b"\x89PNG\r\n\x1a\n") or image in images:
            raise ValueError("Missing or duplicate browser screenshot")
        images.add(image)
        (out / f"{view}.png").write_bytes(image)
