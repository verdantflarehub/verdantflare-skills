"""One reviewed, project-scoped Video import to one free H3 take. No media I/O."""
import re

import delivery
import production_gate as gate
import routing
import vf
from validate_reference_reuse import request_digest as digest

require = vf.require
read = gate.strict_load


def text(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def frame_request(spec, source):
    project, imp = spec["project_id"], spec["import_id"]
    art = source.get("artifact") or {}
    require(source.get("status") == "committed" and source.get("project_id") == project
            and source.get("import_id") == imp and art.get("project_id") == project
            and art.get("operation") == "video.import"
            and re.fullmatch("art_[a-zA-Z0-9_-]+", art.get("artifact_id", ""))
            and art.get("media_type") in ("image/jpeg", "image/png", "image/webp")
            and art.get("sha256") == source.get("sha256") == spec["sha256"]
            and re.fullmatch("[0-9a-f]{64}", spec["sha256"])
            and art.get("size") == source.get("size") and art.get("size", 0) > 0,
            "首帧须为同项目已提交 Video 导入，核对原图和摘要")
    size = delivery.canvas(spec["aspect_ratio"])
    media = source.get("media", {})
    require(media.get("type") == "image" and (media.get("width"), media.get("height")) == size,
            "首帧画幅不匹配，不能在本地改图")
    req = {k: spec[k] for k in ("project_id", "prompt", "idempotency_key", "duration_seconds", "aspect_ratio")}
    req.update(route=vf.ROUTE, model=vf.MODEL, quality_profile=vf.PROFILE,
               mode="reference_to_video", image_guidance="first_frame",
               references={"images":[dict(artifact_id=art["artifact_id"], purpose="first frame")]})
    vf.guard("video.preflight", req)
    return req


def prepare(spec, call, schemas, manifest):
    from channel_contract import validate_schema
    require(set(spec) == {"project_id","revision_id","import_id","sha256","shot_id","prompt",
                          "duration_seconds","aspect_ratio","idempotency_key"},
            "只接受单镜文字参数和 Video 导入凭证，缺少首帧时先核对来源")
    vf.reject_transfer(spec)
    require(all(text(spec[k]) for k in spec if k != "duration_seconds")
            and re.fullmatch("imp_[a-zA-Z0-9_-]+", spec["import_id"])
            and re.fullmatch("[a-zA-Z0-9_-]{1,128}", spec["idempotency_key"])
            and type(spec["duration_seconds"]) is int and 4 <= spec["duration_seconds"] <= 15,
            "无效的项目、镜号、时长、幂等键或导入编号")
    require(vf.h3(call("video.capabilities", {})), "免费 H3 未就绪或不可唤醒")
    project = spec["project_id"]
    head = call("project.open", dict(project_id=project, require_write=True))
    require(head.get("project_id") == project and head.get("can_write") is True
            and head.get("revision_id") == spec["revision_id"], "项目不可写或修订已改变")
    src = call("video.import_status", dict(project_id=project, import_id=spec["import_id"]))
    req = frame_request(spec, src)
    pre = {k:v for k,v in req.items() if k != "idempotency_key"}
    for name, payload in (("video.preflight",pre),("video.create",req)):
        schema = schemas.get(name,{})
        require(set(payload) <= set(schema.get("properties",{})), name+" 缺少必要参数")
        validate_schema(payload, schema)
    quote = call("video.preflight", pre)
    gate.check_h3_preflight(req, quote)
    require(not quote.get("postprocess") and not quote.get("paid")
            and not quote.get("budget_limit_required") and not quote.get("requires_channel_account")
            and quote.get("can_submit",True) is True, "H3 预检未准入")
    artifact = req["references"]["images"][0]["artifact_id"]
    mapping = gate.prompt_mapping(quote, req)
    require(mapping == [(artifact,"<Picture 1>","images","first frame")], "首帧映射变化")
    out = quote["resolved_output"]
    media = quote.get("reference_media",{}).get("images",[])
    require(len(media)==1 and (out["width"],out["height"]) == delivery.canvas(req["aspect_ratio"])
            and all(media[0].get(k)==out[k] for k in ("width","height")), "实际首帧或画布变化")
    binding = dict(input_digest=quote["input_digest"], request=req, revision_id=spec["revision_id"],
                   import_id=spec["import_id"], first_frame_sha256=spec["sha256"], shot_id=spec["shot_id"],
                   output=out, package=manifest["vf_director"].rsplit(":",1)[0])
    return dict(binding, fingerprint=digest(binding), state="needs_review", generated=False)


def review(binding, unit, sem, manifest):
    req, fp = binding["request"], binding["fingerprint"]
    require({"execution","checks","rule_reads"} <= set(sem) and {"director","identity"} <= set(sem["checks"]),
            "缺少导演、身份或单镜复核记录")
    require(unit["shot_id"] == binding["shot_id"] and unit["fingerprint"] == fp,
            "导演签发与实际首帧、修订或请求不一致")
    gate.check_rule_reads(req,unit,sem)
    actors = unit["actors"]
    require(isinstance(actors,list) and all(text(name) for name in actors)
            and len(set(actors))==len(actors), "须明确画内演员")
    for role in ("director","identity"):
        check = sem["checks"][role]
        require(check.get("reviewer")==unit["sessions"][role] and check.get("passed") is True
                and check.get("fingerprint")==fp and check.get("remaining_defects")==[]
                and text(check.get("observation")) and check.get("first_frame_sha256")==binding["first_frame_sha256"],
                role+" 审核缺失、未通过或引用已改变")
    people = sem["checks"]["identity"].get("people")
    require(isinstance(people,dict) and set(people)==set(actors) and all(
        row.get("passed") is True and text(row.get("basis")) and text(row.get("observation"))
        for row in people.values()), "缺逐人定脸依据和核验意见")
    frame = dict(artifact_id=req["references"]["images"][0]["artifact_id"],sha256=binding["first_frame_sha256"])
    gate.check_execution(req,unit,dict(semantics=sem,imports=[frame]),dict(visual=fp))
    require(sem["checks"]["director"].get("unit_sha256")==digest(unit), "导演决策已变更")
    return routing.verify_choice(unit,sem,req,vf.LIB,manifest,
                                 read_handoff=lambda:(unit["events"],unit["intent"]))


def accepted(result, request):
    task = result.get("task_id")
    frame = request["references"]["images"][0]["artifact_id"]
    require(text(task) and result.get("project_id")==request["project_id"]
            and result.get("request_id")==request["idempotency_key"]
            and result.get("route")==vf.ROUTE and result.get("image_guidance")=="first_frame"
            and not result.get("error") and result.get("status") not in ("failed","cancelled","rejected")
            and gate.prompt_mapping(result,request)==[(frame,"<Picture 1>","images","first frame")],
            "受理回执与单镜不符，核对原号，不重投")
    return task


def run(args,manifest,client):
    folder = args.folder
    spec = read(folder/"shot.json")
    attempt, journal = folder/"attempt.json", folder/"journal.json"
    require(not attempt.exists() and not journal.exists(), "已有投送记录，请查原任务，不能重投")
    if args.host:
        # Host evidence is supplied by the connected agent. It is not an
        # authenticated online submission by this command.
        evidence = read(folder/"host.json")
        schemas = evidence["schemas"]
        def call(name, params):
            row=evidence[name]
            require(row["arguments"]==params, name+" 宿主回执参数不匹配")
            return row["result"]
    else:
        config = vf.config()
        schemas = vf.inventory(client,config,["video"],exact="video.create")
        require(vf.VIDEO_TOOLS | {"video.import_status","project.open"} <= set(schemas),
                "Studio 单镜工具不完整，先运行 doctor --goal shot")
        if not schemas.get("video.preflight"):
            schemas["video.preflight"]=vf.inventory(client,config,exact="video.preflight").get("video.preflight")
        def call(name, params):
            try:
                return vf.retry_read(lambda:client.call_mcp_tool(config,name,params))
            except client.MCPToolError as exc:
                raise ValueError(name+" "+exc.error["code"]+"，未投送，请核对当前服务和原项目") from exc
    binding=prepare(spec,call,schemas,manifest)
    if args.command=="shot-prepare":
        return binding
    unit = read(folder/"unit.json")
    if args.command=="shot-check" and not (folder/"semantics.json").exists():
        require(binding["fingerprint"]==unit["fingerprint"], "签发已变")
        return dict(state="needs_review",unit_sha256=digest(unit),generated=False)
    require((folder/"semantics.json").is_file(), "缺审核记录 semantics.json")
    sem = read(folder/"semantics.json")
    trace=review(binding,unit,sem,manifest)
    req=binding["request"]
    record=dict(request=req,fingerprint=binding["fingerprint"],routing=trace,
                unit_sha256=digest(unit),review_sha256=digest(sem),input_digest=binding["input_digest"])
    if args.command=="shot-check":
        return dict(state="review_checked",generated=False,**record)
    require(args.command=="shot-submit","未知操作")
    # Exclusive before dispatch, including when the response is subsequently lost.
    vf.save(attempt,record)
    if args.host:
        return dict(state="use_host_mcp",tool="video.create",arguments=req,generated=False)
    try:
        response=client.call_mcp_tool(config,"video.create",req)
        task=accepted(response,req)
        vf.save(journal,dict(record,task_id=task))
    except Exception as exc:
        raise ValueError("投送结果待核实，保留 attempt.json，按原项目和幂等键查单，禁止重投") from exc
    return dict(state="submitted",task_id=task,project_id=req["project_id"],delivery_verified=False)
