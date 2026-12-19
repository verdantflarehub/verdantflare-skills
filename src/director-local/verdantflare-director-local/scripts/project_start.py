"""One authorized brief per working directory. The server selects and verifies."""
import hashlib
import json
from pathlib import Path
from assemble import uuid7
from destination import DENIED, ID, QUERY, destinations, select


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value)


def start(args, marker, call):
    name, script = args.name, args.script.read_text(encoding="utf-8")
    if not name.strip() or len(name)>256 or not script.strip() or len(script)>1048576:
        raise ValueError("项目名或剧本为空或过长。")
    if args.group_id is not None and not valid_id(args.group_id):
        raise ValueError("无效创建组。")
    request = dict(name=name, category="creative_video", entry_path="brief.md", entry_text=script)
    digest = hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest()
    # Exclusive creation. A second process must reuse the original id or stop.
    journal = Path(".vf-project-start.json")
    if journal.is_symlink():
        raise ValueError("不能使用链接作为建项记录。")
    if not journal.exists():
        with journal.open("x",encoding="utf-8") as f:
            json.dump(dict(brief_sha256=digest,commit_id=uuid7(),group_id=args.group_id,
                           personal=args.personal), f)
    prior = json.loads(journal.read_text(encoding="utf-8"))
    if prior.get("brief_sha256") != digest or not valid_id(prior.get("commit_id")):
        raise ValueError("当前目录已有不同或损坏的建项记录，核对原项目，不得另起提交。")
    if (prior["group_id"] is not None or prior["personal"]) and (
        prior["group_id"]!=args.group_id or prior["personal"]!=args.personal):
        raise ValueError("保留原指定位置，不能改投。")
    request.update(commit_id=prior["commit_id"],
                   vf_destination="group" if args.group_id else "personal" if args.personal else "auto")
    if args.group_id:
        request["group_id"] = args.group_id
    if args.legacy:
        return legacy(request, args)
    if call is None:
        return dict(state="use_host_mcp", next_tool="project.create",
                    arguments=dict(request,vf_director=marker), verified=False)
    envelope = call(request)
    result = envelope.get("structuredContent",{}) if isinstance(envelope,dict) else {}
    if not isinstance(result,dict):
        raise ValueError("建项回执无效，保留原请求核对。")
    state = result.get("state")
    if state=="choose_destination":
        return dict(state=state, **destinations(result))
    if state in ("no_destination","destination_denied"):
        return dict(state=state, verified=False, guidance=DENIED)
    if state in ("invalid_request","invalid_locations",
                 "create_unknown","readback_failed"):
        return dict(state=state, verified=False)
    if not (state=="ready" and envelope.get("isError") is False and
            result.get("commit_id")==prior["commit_id"] and result.get("can_write") is True and
            all(valid_id(result.get(k)) for k in ("project_id","revision_id","created_revision_id")) and
            ("group_id" not in result or valid_id(result["group_id"])) and
            (not args.group_id or result.get("group_id")==args.group_id) and
            (not args.personal or "group_id" not in result)):
        raise ValueError("无法确认建项和写权限，核对原提交，不重建。")
    return result


def legacy(request, args):
    """Host-only handoff for a cached tools/list. Never infer a missing grant."""
    def step(tool, arguments):
        path = Path(".vf-"+request["commit_id"]+"-"+tool+".json")
        if path.is_symlink():
            raise ValueError("旧会话回执路径异常。")
        if not path.exists():
            return None, dict(state="use_host_mcp", next_tool=tool, arguments=arguments,
                              save_as=path.name, verified=False)
        envelope = json.loads(path.read_text(encoding="utf-8"))
        value = envelope.get("structuredContent",envelope)
        if (envelope.get("isError") or not isinstance(value,dict) or
                value.get("error") or value.get("error_code")):
            raise ValueError("旧会话未取得成功回执，停止并核对该步骤。")
        return value, None

    groups, pending = step("project.list",QUERY)
    if pending:
        return pending
    places = destinations(groups)
    if not args.personal and not args.group_id:
        n = len(places["creation_groups"])+int(places["can_create_personal"])
        if n>1:
            return dict(state="choose_destination",**places)
        if not n:
            return dict(state="no_destination",verified=False,guidance=DENIED)
    target = select(places, args.group_id, args.personal)
    request.pop("vf_destination")
    request.update(target)
    created, pending = step("project.create",request)
    if pending:
        return pending
    pid = created.get("project_id")
    if not valid_id(pid) or not valid_id(created.get("revision_id")):
        return dict(state="create_unknown",verified=False)
    opened, pending = step("project.open",dict(project_id=pid,require_write=True))
    if pending:
        return pending
    if (opened.get("project_id")!=pid or opened.get("can_write") is not True or
            not valid_id(opened.get("revision_id"))):
        return dict(state="readback_failed",verified=False)
    return dict(state="ready",project_id=pid,revision_id=opened["revision_id"],
                created_revision_id=created["revision_id"],can_write=True,
                commit_id=request["commit_id"],**target)
