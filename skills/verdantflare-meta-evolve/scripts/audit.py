"""Read-only inventory for numbered method cards. Text checks cannot rate an outcome."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote


SECTIONS = ("原子能力", "工作流", "规则", "测试")
NUMBERED = re.compile(r"\d{2}\.[^/]+/\d{2}\.[^/]+\.md")
CODE = re.compile(r"^(?:`{3,}|~{3,})[^\n]*\n.*?^(?:`{3,}|~{3,})[ \t]*$", re.M | re.S)
LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^)\n#]+)(?:#[^)\n]*)?\)")
IDENTIFIER = re.compile(r"^- 编号[：:] *`([a-zA-Z0-9._-]+)` *$", re.M)


def local_links(doc):
    """Match the simple inline relative links used in numbered indexes."""
    return {unquote(url).removeprefix("./") for url in LINK.findall(CODE.sub("", doc))}


RETRIEVAL = "references/retrieval.json"
PILOT_STAGES = {"crew-acting": "board", "crew-lighting": "frame", "crew-set": "frame",
                "crew-continuity": "review", "crew-videoedit": "review"}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("检索表键重复")
    return obj


def check_retrieval(raw, role, owners, result):
    """Compare the optional host index with the actual cards and delivery links."""
    issues = result["issues"]
    if role not in PILOT_STAGES:
        issues.append(f"尚未核准检索阶段 {role}")
        return
    table = json.loads(raw, object_pairs_hook=unique_object)
    if (not isinstance(table, dict) or set(table) != {"schema", "role", "methods"}
            or table["schema"] != "vf.crew.retrieval/1" or table["role"] != role
            or not isinstance(table["methods"], list) or not table["methods"]):
        issues.append("检索表格式或岗位不符")
        return
    seen = {}
    for row in table["methods"]:
        if (not isinstance(row, dict) or set(row) != {"id", "entry", "stage", "aliases", "exclude"}
                or not isinstance(row["id"], str)):
            issues.append("检索项字段不符")
            continue
        mid = row["id"]
        if mid in seen or mid not in owners or not mid.startswith(role.replace("-", ".") + "."):
            issues.append(f"重复或未知检索编号 {mid}")
            continue
        seen[mid] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
        links = owners[mid]
        if len(links) != 1 or row["entry"] != next(iter(links)):
            issues.append(f"检索入口与交付不符 {mid}")
        else:
            dedicated = role == "crew-set" and row["entry"].startswith(("03.", "04."))
            if row["stage"] != (None if dedicated else PILOT_STAGES[role]):
                issues.append(f"检索阶段不符 {mid}")
        for name in ("aliases", "exclude"):
            terms = row[name]
            if (not isinstance(terms, list) or (name == "aliases" and not terms)
                    or any(not isinstance(t, str) or not t or t.strip() != t or not t.isprintable()
                           or len(t) > 80 for t in terms) or len(set(terms)) != len(terms)):
                issues.append(f"无效检索短语 {mid} {name}")
                break
        else:
            if set(row["aliases"]) & set(row["exclude"]):
                issues.append(f"检索与排除重叠 {mid}")
    for mid in sorted(owners.keys() - seen.keys()):
        issues.append(f"检索漏项 {mid}")
    result["retrieval"] = seen


def inventory(folder):
    base = folder.resolve()
    result = {"skill": base.name, "indexes": {}, "methods": {}, "issues": []}
    issues = result["issues"]

    def read(file):
        relative = file.relative_to(base).as_posix()
        if file.resolve() != file or not file.is_file():
            raise ValueError(f"需要目录内普通文件 {relative}")
        raw = file.read_bytes()
        return raw.decode("utf-8-sig").replace("\r\n", "\n"), hashlib.sha256(raw).hexdigest()

    root, result["indexes"]["SKILL.md"] = read(base / "SKILL.md")
    direct = local_links(root)
    refs = base / "references"
    if refs.is_symlink() or (refs / "methods").is_symlink():
        raise ValueError("不能跨链接目录盘点")
    # Compare labels as well as sets of paths: two valid links can be transposed.
    labels = {}
    for label, url in re.findall(r"^- \[([^\]\n]+)\]\((?:\./)?references/(methods/[^\n)#]+)\)",
                                 CODE.sub("", root), re.M):
        labels.setdefault(unquote(url), set()).add(label)
    indexed, entry_links = set(), {}
    profile = base / RETRIEVAL
    has_profile = profile.exists() or profile.is_symlink()
    if has_profile != (RETRIEVAL in direct):
        issues.append("检索表与首页链接不一致")
    for entry in sorted(refs.glob("[0-9][0-9].*.entrypoint.md")):
        name = entry.relative_to(base).as_posix()
        doc, result["indexes"][name] = read(entry)
        if name not in direct:
            issues.append(f"入口未链接 {name}")
        else:
            entry_links[entry.name] = local_links(doc)
            # Follow only the entry's own, explicitly linked index, never arbitrary paths.
            category = entry.with_name(entry.name.removesuffix(".entrypoint.md") + ".category.md")
            if category.name in local_links(doc):
                key = category.relative_to(base).as_posix()
                if not category.exists():
                    issues.append(f"分类页不存在 {key}")
                else:
                    extra, result["indexes"][key] = read(category)
                    doc += "\n" + extra
            indexed.update(local_links(doc))
            for label, url in re.findall(r"^- (\S+)见 \[[^\]\n]+\]\((methods/[^\n)#]+)\)",
                                         CODE.sub("", doc), re.M):
                labels.setdefault(unquote(url), set()).add(label)
    cards = refs / "methods"
    owners = {}
    for file in sorted(cards.glob("*/*.md")):
        numbered = NUMBERED.fullmatch(file.relative_to(cards).as_posix())
        if not numbered and not has_profile:
            continue
        name = file.relative_to(base).as_posix()
        text, digest = read(file)
        text = CODE.sub("", text)
        ids = IDENTIFIER.findall(text)
        if not numbered and not ids:
            continue
        if len(ids) != 1 or ids[0] in owners:
            issues.append(f"编号缺失或重复 {name}")
            continue
        key = ids[0]
        owners[key] = {entry for entry, links in entry_links.items()
                       if file.relative_to(refs).as_posix() in links}
        if not numbered:  # A legacy delivery can be indexed without being a numbered L1 exercise.
            continue
        result["methods"][key] = {"file": name, "sha256": digest}
        heading = re.search(r"^# ([^｜\n]+)｜", text, re.M)
        if heading and labels.get(file.relative_to(refs).as_posix(), set()) - {heading[1]}:
            issues.append(f"题名与方法不符 {key}")
        parts = re.split(r"^## (.+?) *$", text, flags=re.M)
        if parts[1::2] != [f"{n}. {s}" for n, s in enumerate(SECTIONS, 1)] or not all(
            body.strip() for body in parts[2::2]
        ):
            issues.append(f"四节不完整 {key}")
        if name not in direct:
            issues.append(f"无法直达 {key}")
        if file.relative_to(refs).as_posix() not in indexed:
            issues.append(f"入口未收录 {key}")
    for link in sorted({p.removeprefix("references/") for p in direct if p.startswith("references/methods/")} | indexed):
        short = link.removeprefix("methods/")
        if link.startswith("methods/") and NUMBERED.fullmatch(short) and not (cards / short).is_file():
            issues.append(f"目标不存在 {link}")
    result["count"] = len(result["methods"])
    if has_profile:
        raw, result["indexes"][RETRIEVAL] = read(profile)
        check_retrieval(raw, base.name.removeprefix("verdantflare-"), owners, result)
    return result


def compare(current, before, focus=None):
    """Reject incompatible baselines. An explicit scope never masks unrelated edits."""
    if not isinstance(before, dict) or before.get("skill") != current["skill"]:
        raise ValueError("基线与当前技能不匹配")
    for key in ("methods", "indexes"):
        if not isinstance(before.get(key), dict):
            raise ValueError("基线缺少清单")
    prior, after = before["methods"], current["methods"]
    if before.get("count") != len(prior) or "SKILL.md" not in before["indexes"]:
        raise ValueError("基线不完整")
    changed = {key for key in set(prior) & set(after) if prior[key] != after[key]}
    removed = set(prior) - set(after)
    added = set(after) - set(prior)
    current["delta"] = {
        "added": sorted(added), "changed": sorted(changed), "removed": sorted(removed),
        "indexes": sorted(k for k in set(before["indexes"]) | set(current["indexes"])
                          if before["indexes"].get(k) != current["indexes"].get(k)),
    }
    if removed:
        current["issues"].append("旧编号减少，核对迁移或误删")
    old_rows, new_rows = before.get("retrieval", {}), current.get("retrieval", {})
    if not isinstance(old_rows, dict):
        raise ValueError("基线检索清单不符")
    if old_rows or new_rows:
        diff = {key for key in old_rows.keys() | new_rows.keys() if old_rows.get(key) != new_rows.get(key)}
        current["delta"]["retrieval"] = sorted(diff)
        if old_rows.keys() - new_rows.keys():
            current["issues"].append("检索编号减少，核对遗漏或迁移")
        if focus and diff - {focus}:
            current["issues"].append("范围外检索变化 " + ", ".join(sorted(diff - {focus})))
    if focus:
        if focus not in after and focus not in new_rows:
            current["issues"].append(f"未找到指定编号 {focus}")
        extra = (changed | added | removed) - {focus}
        if extra:
            current["issues"].append("范围外变化 " + ", ".join(sorted(extra)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--before", type=Path, help="首次盘点的 JSON")
    parser.add_argument("--focus", help="单项改动的唯一编号，需与 --before 合用")
    args = parser.parse_args()
    if args.focus and not args.before:
        parser.error("--focus 需要 --before")
    try:
        data = inventory(args.folder)
        if args.before:
            compare(data, json.loads(args.before.read_text(encoding="utf-8-sig")), args.focus)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True))
    return int(bool(data["issues"]))


if __name__ == "__main__":
    sys.exit(main())
