"""Collect a character through an injected, authenticated Studio MCP caller."""
import hashlib
import json
import re
import secrets
import time
import uuid


def uid():
    # UUIDv7 for hosts predating Python 3.14.
    bits = (time.time_ns() // 1_000_000 << 80) | (7 << 76)
    return str(uuid.UUID(int=bits | (secrets.randbits(12) << 64) |
                         (2 << 62) | secrets.randbits(62)))


def documents(card, sheet):
    data = json.loads(card)
    parts = re.split(r"(?m)^## +\d+\. +", sheet)
    if len(parts) < 3 or not parts[1].startswith("人物提示词") or not parts[2].startswith("妆造"):
        raise ValueError("expected numbered identity and costume sections")
    identity = parts[1].partition("\n")[2].strip()
    costume = parts[2].strip()
    if not data["appearance"] or data["appearance"] not in identity:
        raise ValueError("appearance mismatch")
    body = costume.partition("\n")[2].strip()
    if not body or "".join(body.split()) not in "".join(data["costume"].split()):
        raise ValueError("costume mismatch")
    return {"character.json": card, "profile.md": sheet,
            "prompts/identity.txt": identity, "prompts/costume.txt": costume}


def display_notes(name, card, docs):
    def compact(text):
        return "\n".join(line for line in text.splitlines() if line.strip())
    title, _, costume = docs["prompts/costume.txt"].partition("\n")
    look = title.partition("·")[2].strip() or title
    return "\n\n".join([name, "人物档案\n" + compact(json.loads(card)["identity_notes"]),
                        "人物提示词\n" + compact(docs["prompts/identity.txt"]),
                        "妆造提示词 · " + look + "\n" + compact(costume)])


def lookup(call, names):
    found = {}
    for term in names:
        query = {"domain": "character", "q": term}
        seen = set()
        while True:
            page = call("world.list", query.copy())
            for row in page["items"]:
                if row["name"].strip().casefold() in {s.casefold() for s in names}:
                    found[row["asset_id"]] = row["head_asset_version_id"]
            cursor = page["next_cursor"]
            if not cursor:
                break
            if cursor in seen:
                raise RuntimeError("repeated cursor")
            seen.add(cursor)
            query["cursor"] = cursor
    if len(found) > 1:
        raise ValueError("ambiguous character")
    return found


def verify(call, ids, name, docs, reference=None):
    result = call("world.get", ids.copy())
    manifest = result["manifest"]
    if (any(result[k] != v for k, v in ids.items()) or manifest["name"] != name
            or manifest["asset_type"] not in ("character", "character-image")):
        raise ValueError("wrong version or identity")
    if not any(f["path"] == "identity_notes.txt" and f["role"] == "identity_notes"
               for f in manifest["files"]):
        raise ValueError("missing visible identity notes")
    if reference and not any(f["role"] == "reference" and
                             f["content_ref"] == reference["content_ref"]
                             for f in manifest["files"]):
        raise ValueError("missing portrait reference")
    refs = {f["path"]: f["content_ref"] for f in manifest["files"]}
    for path, expected in docs.items():
        if path not in refs:
            raise ValueError("existing character needs manual review")
        read = call("artifact.read", dict(mode="text", access=ids, content_ref=refs[path]))
        if read["text"] != expected:
            raise ValueError("content mismatch: " + path)
    return ids


def register(call, state, name, aliases, card, sheet, *, reference=None):
    docs = documents(card, sheet)
    docs["identity_notes.txt"] = display_notes(name, card, docs)
    if reference and (not re.fullmatch(r"[^/\\]+\.(png|jpe?g|webp)", reference["filename"], re.I)
                      or not reference["content_ref"]):
        raise ValueError("invalid portrait reference")
    names = list(dict.fromkeys([name, *aliases]))
    if not all(n and n in json.loads(card)["identity_notes"] for n in names):
        raise ValueError("unconfirmed names")
    digest = hashlib.sha256(json.dumps([names, docs, reference], sort_keys=True).encode()).hexdigest()
    found = lookup(call, names)
    if found:
        asset, version = next(iter(found.items()))
        return verify(call, dict(asset_id=asset, asset_version_id=version), name, docs, reference)

    if not state.exists():
        journal = dict(digest=digest, create=uid(), commit=uid(), register=uid(),
                       portrait=uid(), files={p: [uid(), uid()] for p in docs})
        with state.open("x", encoding="utf-8") as out:
            json.dump(journal, out)
    journal = json.loads(state.read_text(encoding="utf-8"))
    if journal["digest"] != digest:
        raise ValueError("recovery input changed")

    meta = dict(name=name, subjects=names)
    draft = call("world.draft", dict(mode="create", commit_id=journal["create"],
                                     purpose="collection", **meta))
    draft_id = draft["draft_id"]
    files = []
    for path, text in docs.items():
        file_id, write_id = journal["files"][path]
        mime = {"json": "application/json", "md": "text/markdown",
                "txt": "text/plain"}[path.rsplit(".", 1)[1]]
        written = call("artifact.write", dict(mode="text", write_id=write_id,
                       source=dict(kind="user_import", world_draft_id=draft_id),
                       mime=mime, text=text))
        role = "identity_notes" if path == "identity_notes.txt" else "source"
        files.append(dict(file_id=file_id, path=path, role=role,
                          content_ref={k: written["version"][k] for k in ("store_id", "artifact_id", "version_id")}))
    if reference:
        files.append(dict(file_id=journal["portrait"], role="reference",
                          path="references/" + reference["filename"],
                          content_ref=reference["content_ref"]))
    manifest = dict(schema_version=1, kind="world-draft", draft_id=draft_id,
                    purpose="collection", files=files, domain_documents=[],
                    source_refs=[], asset_refs=[], run_refs=[], **meta)
    saved = call("world.draft", dict(mode="commit", draft_id=draft_id,
                 expected_revision_id=draft["revision_id"], commit_id=journal["commit"],
                 manifest=manifest))
    result = call("world.register", dict(commit_id=journal["register"],
                  source_draft_id=draft_id, source_revision_id=saved["revision_id"],
                  file_ids=[f["file_id"] for f in files],
                  asset_type="character-image" if reference else "character",
                  relation="curated_in", **meta))
    ids = {k: result[k] for k in ("asset_id", "asset_version_id")}
    if lookup(call, names) != {ids["asset_id"]: ids["asset_version_id"]}:
        raise RuntimeError("registration not confirmed in list")
    return verify(call, ids, name, docs, reference)
