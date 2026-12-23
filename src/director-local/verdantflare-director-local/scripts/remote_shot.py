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


def selected_image(spec, call):
    task = spec["image_task_id"]
    require(re.fullmatch(r"imgtask-[a-f0-9]{16}", task) and re.fullmatch(r"[0-9a-f]{64}", spec["sha256"]),
            "需要已选 MOSS 图的任务号和完整摘要")
    row = call("image.result", {"task_id":task})
    meta, outputs = row.get("metadata") or {}, row.get("outputs") or []
    require(row.get("task_id")==task and row.get("project_id")==spec["project_id"]
            and row.get("sha256")==spec["sha256"] and not row.get("error")
            and meta.get("engine")==vf.ENGINE and meta.get("model")==vf.IMAGE_MODEL
            and meta.get("task_id")==task and len(outputs)==1, "原图不可见或项目、模型、摘要已变化")
    out = outputs[0]
    require(out.get("artifact_id")==row.get("artifact_id") and out.get("sha256")==spec["sha256"]
            and out.get("size_bytes")==row.get("size_bytes") and type(row.get("size_bytes")) is int
            and row["size_bytes"]>0 and re.fullmatch(r"art-[a-f0-9]{16}",row.get("artifact_id",""))
            and (out.get("width"),out.get("height"))==delivery.canvas(spec["aspect_ratio"])
            and out.get("media_type") in ("image/png","image/jpeg","image/webp")
            and re.fullmatch(r"[A-Za-z0-9_-]+\.(?:png|jpg|jpeg|webp)",row.get("filename",""),re.I),
            "需同一原图、可核对的画幅和文件信息")
    return dict(project_id=spec["project_id"],image_task_id=task,sha256=spec["sha256"],
                size=row["size_bytes"],filename=row["filename"]), row.get("station_receipt")


def transfer(spec, call, schemas, folder, allow_write):
    # The binding file contains no download location, media or credentials.
    selected, receipt = selected_image(spec,call)
    key = "vf-image-"+digest(selected)
    path = folder/"image-handoff.json"
    fresh = not path.exists()
    uuid7 = r"[a-f0-9]{8}-[a-f0-9]{4}-7[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}"
    legacy = None
    ident = None
    if receipt is not None:
        require(isinstance(receipt, dict) and receipt.get("sha256") == selected["sha256"]
                and receipt.get("size") == selected["size"]
                and re.fullmatch("vfa1_" + uuid7, str(receipt.get("artifact_id"))), "原图版本回执不符")
        ident = receipt["artifact_id"]
    if fresh:
        require(allow_write,"先用 shot-prepare 完成原图交接，审核与投送不得补写")
        for name, fields in vf.HANDOFF.items():
            if ident and name == "image.archive_for_video":
                continue
            require(fields <= set(schemas.get(name, {}).get("properties", {})), name+" 尚未支持 VF 内部交接")
        if not ident:
            archive = call("image.archive_for_video", dict(project_id=spec["project_id"],
                           task_id=spec["image_task_id"], expected_sha256=spec["sha256"]))
            require(archive.get("status")=="archived" and all(archive.get(k)==v for k,v in selected.items()),
                    "归档与原图不符，停止导入")
            ident = archive.get("artifact_id")
    else:
        old = read(path)
        require(old.get("selection")==selected and old.get("revision_id")==spec["revision_id"],
                "选图或修订变化，另起镜头目录重新审核")
        if "source_content_ref" in old:
            legacy = old["source_content_ref"]
            require("artifact_id" not in old and isinstance(legacy, dict)
                    and set(legacy)=={"store_id","artifact_id","version_id"}
                    and all(isinstance(x,str) and re.fullmatch(uuid7, x) for x in legacy.values()),
                    "旧交接缺少固定版本")
            saved = "vfa1_" + legacy["version_id"]
        else:
            saved = old.get("artifact_id")
        require(not ident or ident == saved, "选图已改版，需重新审核")
        ident = saved
    require(isinstance(ident,str) and re.fullmatch("vfa1_" + uuid7, ident), "缺少中央固定版本")

    def matches(row):
        ref = row.get("source_content_ref")
        resolved = row.get("artifact_id")
        if ref is not None:
            if not isinstance(ref, dict) or ref.get("version_id") != ident[5:]:
                return False
            if resolved is None:
                resolved = "vfa1_" + ref["version_id"]
        return (row.get("status")=="committed" and row.get("source_verification")=="station_artifact"
                and resolved == ident and (legacy is None or legacy == ref) and row.get("purpose")=="reference"
                and all(row.get(k)==v for k,v in selected.items()))
    if fresh:
        imported=call("video.import_prepare",dict(selected,artifact_id=ident,
                      idempotency_key=key,purpose="reference"))
        require(matches(imported),"Video 尚未核验原图，请保留原键查询")
        imp=imported.get("import_id")
    else:
        imp=old["import_id"]
    require(isinstance(imp,str) and re.fullmatch("imp_[0-9a-f]{32}",imp),"无效的 Video 导入号")
    src=call("video.import_status",dict(project_id=spec["project_id"],import_id=imp))
    require(matches(src) and (not fresh or imported.get("artifact")==src.get("artifact")),
            "交接回读与已选原图不符")
    resolved=dict(spec,import_id=imp)
    del resolved["image_task_id"]
    frame_request(resolved,src)
    if fresh:
        vf.save(path,dict(selection=selected,artifact_id=ident,revision_id=spec["revision_id"],import_id=imp))
    return resolved,src


def prepare(spec, call, schemas, manifest, folder=None, allow_write=False):
    from channel_contract import validate_schema
    moss = "image_task_id" in spec
    source_key = "image_task_id" if moss else "import_id"
    require(set(spec) == {"project_id","revision_id",source_key,"sha256","shot_id","prompt",
                          "duration_seconds","aspect_ratio","idempotency_key"},
            "只接受单镜文字参数和一份 MOSS 或 Video 首帧凭证")
    vf.reject_transfer(spec)
    require(all(text(spec[k]) for k in spec if k != "duration_seconds")
            and (moss or re.fullmatch("imp_[a-zA-Z0-9_-]+", spec["import_id"]))
            and re.fullmatch("[a-zA-Z0-9_-]{1,128}", spec["idempotency_key"])
            and type(spec["duration_seconds"]) is int and 4 <= spec["duration_seconds"] <= 15,
            "无效的项目、镜号、时长、幂等键或导入编号")
    require(vf.h3(call("video.capabilities", {})), "免费 H3 未就绪或不可唤醒")
    project = spec["project_id"]
    head = call("project.open", dict(project_id=project, require_write=True))
    require(head.get("project_id") == project and head.get("can_write") is True
            and head.get("revision_id") == spec["revision_id"], "项目不可写或修订已改变")
    if moss:
        require(folder is not None,"缺少本镜交接目录")
        spec,src=transfer(spec,call,schemas,folder,allow_write)
        after=call("project.open",dict(project_id=project,require_write=True))
        require(all(after.get(k)==head[k] for k in ("project_id","can_write","revision_id")),
                "交接期间项目修订或权限变化")
    else:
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
        require("image_task_id" not in spec,"仅宿主模式须从 Studio 执行同一交接并提供 Video 已核验导入号")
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
        if "image_task_id" in spec and args.command=="shot-prepare" and not (folder/"image-handoff.json").exists():
            for tool in ("image.archive_for_video","video.import_prepare"):
                schemas[tool]=vf.inventory(client,config,exact=tool).get(tool,{})
        def call(name, params):
            try:
                if name in ("image.archive_for_video","video.import_prepare"):
                    return client.call_mcp_tool(config,name,params)
                return vf.retry_read(lambda:client.call_mcp_tool(config,name,params))
            except client.MCPToolError as exc:
                raise ValueError(name+" "+exc.error["code"]+"，未投送，请核对当前服务和原项目") from exc
    binding=prepare(spec,call,schemas,manifest,folder,args.command=="shot-prepare" and not args.host)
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
