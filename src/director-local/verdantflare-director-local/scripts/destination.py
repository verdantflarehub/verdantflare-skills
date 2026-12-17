"""Select an existing Studio project destination. Never infer rights from an editable project."""
import re
from assemble import uuid7

QUERY = {"include_creation_groups": True, "limit": 1}
ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
DENIED = "当前账号没有可新建项目的位置。请 Studio 管理员进入「账号与设置 → 组织权限管理 → 目标组织 → 组织成员」，添加已激活成员，选择「创建和编辑项目」。仅可编辑不能建项。授权后在原目录继续。"
INVALID = "建项权限回执无效。请用当前 Studio 连接重新调用 project.list，并传 include_creation_groups=true。"


def destinations(result):
    if not isinstance(result, dict) or any(result.get(k) for k in ("error", "error_code", "isError")):
        raise ValueError(INVALID)
    data = result.get("structuredContent", result)
    if (not isinstance(data, dict) or data.get("error") or data.get("error_code")
            or type(data.get("can_create_personal")) is not bool
            or not isinstance(data.get("creation_groups"), list)):
        raise ValueError(INVALID)
    groups = {}
    for item in data["creation_groups"]:
        if not isinstance(item, dict):
            raise ValueError(INVALID)
        key, name = item.get("group_id"), item.get("name")
        if (not isinstance(key, str) or not ID.fullmatch(key) or key in groups
                or not isinstance(name, str) or not name.strip()):
            raise ValueError(INVALID)
        groups[key] = name
    # Do not propagate existing titles, member data or other fields into a creation request.
    return {"creation_groups": [{"group_id": k, "name": n} for k, n in groups.items()],
            "can_create_personal": data["can_create_personal"]}


def select(result, group_id=None, personal=False):
    data = destinations(result)
    allowed = {g["group_id"] for g in data["creation_groups"]}
    if not allowed and not data["can_create_personal"]:
        raise ValueError(DENIED)
    if group_id is not None:
        if personal or not isinstance(group_id, str) or group_id not in allowed:
            raise ValueError("所选组织不在当前可建项列表，停止写入并重新核对。")
        return {"group_id": group_id}
    if personal:
        if not data["can_create_personal"]:
            raise ValueError("不能建个人项目，必须指定已授权的 group_id。")
        return {}
    if len(allowed) + int(data["can_create_personal"]) != 1:
        raise ValueError("有多个建项位置，请按名称确认归属后指定 --group-id 或 --personal。")
    return {"group_id": next(iter(allowed))} if allowed else {}


def draft(result, name, script, group_id=None, personal=False):
    target = select(result, group_id, personal)
    if not name.strip() or len(name)>256 or not script.strip() or len(script)>1048576:
        raise ValueError("项目名或剧本为空或过长。")
    return dict(name=name, category="creative_video", entry_path="brief.md",
                entry_text=script, commit_id=uuid7(), **target)


def check_create(result, request):
    # A missing field always means personal at send time. Do not retarget a saved request.
    if not isinstance(request, dict) or "group_id" in request and request["group_id"] is None:
        raise ValueError("无效建项请求。")
    select(result, request.get("group_id"), personal="group_id" not in request)
    return request
