"""Fixed-version media receipts. Callers supply authenticated MCP and PUT transports."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid
from urllib.parse import parse_qsl

UUID7 = r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"


class ReuseError(ValueError):
    """Stop and recover the original request. Never fall back to byte import."""


def check(ok, message):
    if not ok:
        raise ReuseError(message)


def fingerprint(stream):
    digest, size = hashlib.sha256(), 0
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
        size += len(block)
    check(size > 0, "empty media")
    return {"sha256": digest.hexdigest(), "size": size}


def receipt(value):
    check(isinstance(value, dict), "missing receipt")
    ident, sha, size = (value.get(k) for k in ("artifact_id", "sha256", "size"))
    check(isinstance(ident, str) and re.fullmatch("vfa1_" + UUID7, ident), "invalid artifact_id")
    check(isinstance(sha, str) and re.fullmatch("[0-9a-f]{64}", sha)
          and type(size) is int and size > 0, "invalid fingerprint")
    return {"artifact_id": ident, "sha256": sha, "size": size}


def sidecar(path):
    return Path(str(path) + ".json")


def _unique(items):
    result = dict(items)
    check(len(result) == len(items), "duplicate receipt fields")
    return result


def read_sidecar(path):
    meta = sidecar(path)
    check(not meta.is_symlink(), "unsafe receipt path")
    try:
        with meta.open("rb") as f:
            raw = f.read(4097)
    except FileNotFoundError:
        return None
    check(len(raw) <= 4096, "oversized receipt")
    value = json.loads(raw, object_pairs_hook=_unique)
    check(receipt(value) == value, "unexpected receipt fields")
    return value


def matches(info, actual):
    return all(info[k] == actual[k] for k in ("sha256", "size"))


def _publish_new(tmp, destination):
    # Windows rename refuses an existing target and works on volumes without hard links.
    if os.name == "nt":
        os.rename(tmp, destination)
    else:
        os.link(tmp, destination)


def save_receipt(path, value):
    path, info = Path(path), receipt(value)
    check(not path.is_symlink(), "unsafe media path")
    with path.open("rb") as f:
        check(matches(info, fingerprint(f)), "media changed")
    previous = read_sidecar(path)
    if previous != info:
        check(not previous or not matches(previous, info), "conflicting artifact IDs")
        meta = sidecar(path)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write((json.dumps(info, sort_keys=True) + "\n").encode())
                f.close()
                if previous:
                    check(read_sidecar(path) == previous, "receipt changed")
                    os.replace(tmp, meta)
                else:
                    _publish_new(tmp, meta)
            finally:
                f.close()
                tmp.unlink(missing_ok=True)
    check(read_sidecar(path) == info, "incomplete receipt")
    return path, sidecar(path)


def download_pair(path, value, fetch, *, validate=None):
    """fetch(stream) writes trusted original bytes. A retry can repair JSON alone."""
    path, info = Path(path), receipt(value)
    check(not path.is_symlink(), "unsafe media path")
    previous = read_sidecar(path)
    check(not previous or previous == info, "different receipt at destination")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            try:
                fetch(f)
                f.flush()
                f.seek(0)
                check(matches(info, fingerprint(f)), "download checksum mismatch")
                f.close()
                if validate:
                    validate(tmp)
                _publish_new(tmp, path)
            finally:
                f.close()
                tmp.unlink(missing_ok=True)
    elif validate:
        validate(path)
    return save_receipt(path, info)


def _id(value):
    return isinstance(value, str) and re.fullmatch(UUID7, value)


def _scope(project_id, world_draft_id):
    check((project_id is None) != (world_draft_id is None), "choose one media scope")
    if project_id is not None:
        check(_id(project_id), "invalid project")
        return {"project_id": project_id}
    check(_id(world_draft_id), "invalid draft")
    return {"world_draft_id": world_draft_id}


def _mime(value):
    check(isinstance(value, str) and re.fullmatch(
        r"(?:image|video|audio|model)/[a-zA-Z0-9.+_-]+", value), "invalid media MIME")
    return value.lower()


def _hit(value, artifact_id, mime=None):
    check(isinstance(value, dict) and value.get("status") == "hit",
          "unresolved media, resume original request")
    info = receipt(value)
    check(set(value) == set(info) | {"status", "mime"}, "unexpected lookup fields")
    actual_type = _mime(value["mime"])
    check(mime is None or actual_type == _mime(mime), "media type mismatch")
    check(not artifact_id or artifact_id == info["artifact_id"], "version mismatch")
    return info


@contextmanager
def _serialize(key):
    """Coordinate workers sharing a temp directory. Station arbitrates across hosts."""
    name = hashlib.sha256(json.dumps(key, sort_keys=True).encode()).hexdigest()
    folder = Path(tempfile.gettempdir()) / ("vf-media-locks-" + str(os.getuid() if hasattr(os, "getuid") else "user"))
    folder.mkdir(mode=0o700, exist_ok=True)
    lock = folder / (name + ".lock")
    check(not folder.is_symlink() and not lock.is_symlink(), "unsafe lock")
    if hasattr(os, "getuid"):
        check(folder.stat().st_uid == os.getuid() and folder.stat().st_mode & 0o077 == 0,
              "unsafe lock directory")
    # Keep the empty file so another opener cannot lock a different inode.
    with lock.open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
        yield


def import_write_id(folder, project_id, digest, mime, *, world_draft_id=None):
    """Persist only the idempotency key. Station remains the sole lookup index."""
    scope = _scope(project_id, world_draft_id)
    check(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest), "invalid digest")
    # Keep existing project keys readable across upgrades.
    key = hashlib.sha256(json.dumps([project_id or scope, digest, _mime(mime)]).encode()).hexdigest()
    path = Path(folder) / ("station-" + key + ".json")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    check(not path.is_symlink(), "unsafe write journal")
    if not path.exists():
        value = uuid.UUID(int=((int(time.time() * 1000) << 80) | (7 << 76) |
                              (int.from_bytes(os.urandom(2), "big") % 4096 << 64) |
                              (2 << 62) | (uuid.uuid4().int & ((1 << 62) - 1))))
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(json.dumps({"write_id": str(value)}).encode())
                stream.close()
                _publish_new(tmp, path)
            except FileExistsError:
                pass
            finally:
                stream.close()
                tmp.unlink(missing_ok=True)
    with path.open("rb") as stream:
        raw = stream.read(4097)
    check(len(raw) <= 4096, "oversized write journal")
    saved = json.loads(raw, object_pairs_hook=_unique)
    check(isinstance(saved, dict) and set(saved) == {"write_id"} and _id(saved["write_id"]),
          "invalid write journal")
    return saved["write_id"]


def resolve(call, project_id=None, *, world_draft_id=None, path=None, artifact_id=None,
            write_id=None, mime=None, put=None, confirmed_sha256=None):
    """An edited file needs confirmation bound to its new digest."""
    if path is None and artifact_id is None:
        return None
    scope = _scope(project_id, world_draft_id)
    check(callable(call), "Artifact lookup unavailable")
    if mime is not None:
        _mime(mime)
    if artifact_id is not None:
        check(isinstance(artifact_id, str) and artifact_id.startswith("vfa1_") and _id(artifact_id[5:]), "invalid ID")
    if path is None:
        return _hit(call("artifact.lookup", dict(scope, artifact_id=artifact_id)), artifact_id, mime)

    path = Path(path)
    check(path.is_file() and not path.is_symlink(), "unsafe media path")
    with path.open("rb") as stream:
        actual = fingerprint(stream)
    if confirmed_sha256 is not None:
        check(confirmed_sha256 == actual["sha256"], "confirmed content changed")
    with _serialize([scope, actual]):
        with path.open("rb") as stream:
            check(fingerprint(stream) == actual, "media changed while waiting")
        local = read_sidecar(path)
        if local:
            if matches(local, actual):
                check(artifact_id is None or artifact_id == local["artifact_id"], "conflicting artifact IDs")
                artifact_id = local["artifact_id"]
            else:
                check(confirmed_sha256 == actual["sha256"] and artifact_id is None,
                      "edited media requires confirmation")
        query = {"artifact_id": artifact_id} if artifact_id else actual
        out = call("artifact.lookup", {**scope, **query})
        if out == {"status": "miss"} and artifact_id is None:
            check(callable(put) and mime is not None, "first import requires authorized transfer")
            if callable(write_id):
                write_id = write_id(actual["sha256"])
            check(_id(write_id), "first import requires write_id")
            out = call("artifact.write", dict(scope, mode="prepare_media", write_id=write_id,
                                              mime=mime, **actual))
            if isinstance(out, dict) and out.get("status") in ("prepared", "ready"):
                upload = out.get("upload_id")
                check(_id(upload), "invalid upload")
                if out["status"] == "prepared":
                    target = "/v2/artifacts/uploads/" + upload + "/content"
                    check(out == dict(status="prepared", upload_id=upload, content_path=target),
                          "unexpected upload path")
                    with path.open("rb") as stream:
                        check(fingerprint(stream) == actual, "media changed")
                        stream.seek(0)
                        put(target, stream, actual["size"])
                else:
                    check(set(out) == {"status", "upload_id"}, "invalid recovery")
                out = call("artifact.write", dict(scope, mode="commit_media", upload_id=upload))
        info = _hit(out, artifact_id, mime)
        check(matches(info, actual), "digest mismatch")
        save_receipt(path, info)
        return info


def _download_lock_key(path):
    key = os.path.normcase(str(Path(path).resolve()))
    # Windows can retain the extended prefix if a parent appears during
    # resolution. Normalize only the lock identity, never the path used for I/O.
    if os.name == "nt":
        if key.startswith("\\\\?\\unc\\"):
            return "\\\\" + key[8:]
        if key.startswith("\\\\?\\") and key[5:7] == ":\\":
            return key[4:]
    return key


def download(call, get, path, artifact_id, *, project_id=None, revision_id=None,
             world_draft_id=None, world_draft_revision_id=None, expected=None, validate=None):
    """get(relative_path, stream, size) uses the authenticated host, without redirects."""
    scope = _scope(project_id, world_draft_id)
    if project_id is not None:
        check(_id(revision_id) and world_draft_revision_id is None, "project revision required")
        scope["revision_id"] = revision_id
        access = dict(project_id=project_id, project_revision_id=revision_id)
    else:
        check(_id(world_draft_revision_id) and revision_id is None, "draft revision required")
        scope["world_draft_revision_id"] = world_draft_revision_id
        access = scope
    check(callable(call) and isinstance(artifact_id, str) and artifact_id.startswith("vfa1_")
          and _id(artifact_id[5:]), "fixed ID and read capability required")
    out = call("artifact.read", dict(scope, mode="download", artifact_id=artifact_id))
    check(isinstance(out, dict), "missing download receipt")
    data = dict(out)
    target = data.pop("content_path", None)
    info = _hit(data, artifact_id)
    check(expected is None or info == receipt(expected), "unexpected original")
    check(isinstance(target, str) and len(target) <= 1024, "missing download path")
    endpoint, _, query = target.partition("?")
    check(endpoint == "/v2/artifacts/" + artifact_id[5:] + "/content"
          and re.fullmatch("[a-z0-9_=&-]+", query), "invalid download path")
    fields = _unique(parse_qsl(query, keep_blank_values=True, strict_parsing=True))
    check(_id(fields.pop("store_id", None)) and _id(fields.pop("artifact_id", None))
          and fields == access, "unexpected download scope")

    def fetch(stream):
        check(callable(get), "authorized download unavailable")
        get(target, stream, info["size"])

    with _serialize(["download", _download_lock_key(path)]):
        original, meta = download_pair(path, info, fetch, validate=validate)
    return dict(info, path=original, sidecar=meta)
