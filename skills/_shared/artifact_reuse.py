"""Fixed-version media receipts. Callers supply authenticated MCP and PUT transports."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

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


def download_pair(path, value, fetch):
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
                _publish_new(tmp, path)
            finally:
                f.close()
                tmp.unlink(missing_ok=True)
    return save_receipt(path, info)


def import_write_id(folder, project_id, digest, mime):
    """Persist only the idempotency key. Station remains the sole lookup index."""
    key = hashlib.sha256(json.dumps([project_id, digest, mime]).encode()).hexdigest()
    path = Path(folder) / ("station-" + key + ".json")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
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
    return json.loads(path.read_bytes())["write_id"]


def resolve(call, project_id, *, path=None, artifact_id=None, write_id=None, mime=None, put=None):
    """No media means no RPC. Supplying write_id and put explicitly enables first import."""
    if path is None and artifact_id is None:
        return None
    check(isinstance(project_id, str) and project_id, "project required")
    actual = None
    if path is not None:
        path = Path(path)
        with path.open("rb") as f:
            actual = fingerprint(f)
        local = read_sidecar(path)
        if local and matches(local, actual):
            check(artifact_id is None or artifact_id == local["artifact_id"], "conflicting artifact IDs")
            artifact_id = local["artifact_id"]
    if artifact_id is not None:
        check(isinstance(artifact_id, str) and re.fullmatch("vfa1_" + UUID7, artifact_id), "invalid ID")
    query = {"artifact_id": artifact_id} if artifact_id else actual
    out = call("artifact.lookup", {"project_id": project_id, **query})
    if out == {"status": "miss"} and artifact_id is None:
        if callable(write_id):
            write_id = write_id(actual["sha256"])
        check(callable(put) and isinstance(write_id, str) and re.fullmatch(UUID7, write_id)
              and isinstance(mime, str) and mime, "first import requires authorization and write_id")
        out = call("artifact.write", dict(mode="prepare_media", project_id=project_id,
                                         write_id=write_id, mime=mime, **actual))
        if isinstance(out, dict) and out.get("status") in ("prepared", "ready"):
            upload = out.get("upload_id")
            check(isinstance(upload, str) and re.fullmatch(UUID7, upload), "invalid upload")
            if out["status"] == "prepared":
                target = "/v2/artifacts/uploads/" + upload + "/content"
                check(out.get("content_path") == target, "unexpected upload path")
                with path.open("rb") as f:
                    check(fingerprint(f) == actual, "media changed")
                    f.seek(0)
                    put(target, f, actual["size"])
            out = call("artifact.write", dict(mode="commit_media", project_id=project_id, upload_id=upload))
    check(isinstance(out, dict) and out.get("status") == "hit", "unresolved media, resume original request")
    info = receipt(out)
    check(not artifact_id or artifact_id == info["artifact_id"], "version mismatch")
    if path is not None:
        check(matches(info, actual), "digest mismatch")
        save_receipt(path, info)
    return info
