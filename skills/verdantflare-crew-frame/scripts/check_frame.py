"""Read-only local provenance check. Never submits jobs or grants approval."""

import argparse
import hashlib
import json
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(root, item):
    require(isinstance(item, dict), "缺少文件记录")
    name = item.get("file")
    require(isinstance(name, str) and name and not Path(name).is_absolute(), "请填写相对文件路径")
    path = root / name
    require(path.is_file() and path.stat().st_size, f"文件缺失或为空：{name}")
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    require(item.get("sha256") == actual, f"文件已变化：{name}")
    return actual


def check(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    require(isinstance(data, dict) and isinstance(data.get("frame"), str)
            and data["frame"].strip(), "缺少帧编号")
    inputs = data.get("inputs", {})
    edits = data.get("edits", [])
    require(isinstance(inputs, dict) and isinstance(edits, list), "输入或候选格式错误")
    current = {key: digest(path.parent, item) for key, item in inputs.items()}
    base = data.get("master")
    if base is None:
        require(not edits, "精修缺少母图 A")
        return "待制作母图 A"
    original = digest(path.parent, base)
    require(base.get("inputs") == current, "母图依据已变化，请复核 A")
    review = base.get("approval")
    if review is None:
        require(not edits, "母图未批准，不能登记精修")
        return "母图 A 待审"
    require(isinstance(review, dict) and review.get("sha256") == original
            and isinstance(review.get("record"), str) and review["record"].strip(),
            "审批依据缺失或不是当前母图")
    for edit in edits:
        digest(path.parent, edit)
        require(edit.get("source_sha256") == original, "精修来源必须为已审母图 A")
    return f"母图与来源摘要一致，精修候选 {len(edits)} 张。仍需人工核对审批与画面。"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    try:
        print(check(parser.parse_args().manifest))
    except (ValueError, OSError) as error:
        parser.exit(1, f"{error}\n")
