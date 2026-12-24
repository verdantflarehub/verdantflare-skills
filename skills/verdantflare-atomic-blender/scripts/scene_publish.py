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


def register_scene(invoke, head, request):
    if request["asset_type"] != "scene" or request["source_revision_id"] != head["revision_id"]:
        raise ValueError("Refresh the project and review the scene revision")
    validate_thumbnail(head["manifest"]["files"], request["file_ids"])
    return invoke("world.register", **request)
