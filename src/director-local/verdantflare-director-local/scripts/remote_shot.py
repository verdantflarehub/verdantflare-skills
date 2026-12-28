"""One reviewed, project-scoped fixed frame to one free H3 take. No media I/O."""
import re

import delivery
import production_gate as gate
import routing
import shot_draft
import vf
from validate_reference_reuse import request_digest as digest

require = vf.require
read = gate.strict_load


def text(value):
    return isinstance(value, str) and value.strip() == value and bool(value)


def frame_request(spec, call):
    import artifact_reuse
    project, fixed = spec["project_id"], spec["artifact_id"]
    require(re.fullmatch(artifact_reuse.UUID7, spec["revision_id"]), "项目修订无效")
    def lookup(name, arguments):
        row = call(name, arguments)
        require(row.get("mime") in ("image/jpeg", "image/png", "image/webp"), "首帧须为已登记图片")
        return row
    info = artifact_reuse.resolve(lookup, project, artifact_id=fixed)
    require(info["sha256"] == spec["sha256"], "首帧摘要变化")
    if "image_task_id" in spec:
        task = spec["image_task_id"]
        result = call("image.result", dict(task_id=task))
        slots = result.get("outputs", [result])
        selected = [item for item in slots if item.get("artifact_id") == fixed]
        require(result.get("project_id") == project and result.get("task_id") == task
                and result.get("status") in (None, "completed") and not result.get("error")
                and not result.get("archive_required") and not result.get("can_recover")
                and result.get("engine", vf.ENGINE) == vf.ENGINE and result.get("model", vf.IMAGE_MODEL) == vf.IMAGE_MODEL
                and len(selected) == 1 and selected[0].get("sha256") == info["sha256"]
                and selected[0].get("size_bytes", selected[0].get("size")) == info["size"]
                and selected[0].get("delivery") != "original_only", "原图与选定版本不符，请回查原任务")
    return shot_request(spec)


def shot_request(spec):
    fixed = spec["artifact_id"]
    req = {k: spec[k] for k in ("project_id", "prompt", "idempotency_key", "duration_seconds", "aspect_ratio")}
    req.update(route=vf.ROUTE, model=vf.MODEL, quality_profile=vf.PROFILE,
               mode="reference_to_video", image_guidance="first_frame",
               references={"images":[dict(artifact_id=fixed, purpose="first_frame")]})
    vf.guard("video.preflight", req)
    return req


def recover_task(call, folder, project):
    """Resolve an unconfirmed dispatch without submitting or manufacturing a journal."""
    import artifact_reuse
    require(not any((folder/name).is_symlink() for name in ("shot.json", "attempt.json")), "拒绝链接文件")
    spec = read(folder/"shot.json")
    attempt = read(folder/"attempt.json")
    # Old attempts had a complete request in shot.json. Never recompile
    # a newer revision when locating an already dispatched task.
    if "draft" in attempt:
        validate_locator(spec)
        request = attempt["request"]
        require(attempt.get("locator_sha256") == digest(spec)
                and attempt.get("request_sha256") == digest(request), "原交接单或投送记录已改变")
        spec = dict(spec, prompt=request["prompt"], duration_seconds=request["duration_seconds"],
                    sha256=attempt["draft"]["first_sha256"])
    validate_intent(spec)
    key = spec["idempotency_key"]
    require(re.fullmatch(artifact_reuse.UUID7, project) and spec["project_id"] == project
            and delivery.FIXED.fullmatch(spec["artifact_id"]) and attempt["request"] == shot_request(spec),
            "原项目或单镜请求已改变，停止恢复")
    found = call("video.status", dict(project_id=project, idempotency_key=key))
    task = found.get("task_id")
    require(not found.get("error") and found.get("project_id") == project
            and found.get("idempotency_key") == key and text(task)
            and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,180}", task) and found.get("video_task_id") == task,
            "未确认原任务，保留投送记录，禁止重投")
    return dict(task_id=task, request=attempt["request"])


def reject_tail(spec):
    require(isinstance(spec, dict), "需要单镜交接对象")
    require(not {"last_frame", "last_frame_id", "last_frame_artifact_id"} & spec.keys(),
            "免费 H3 暂不支持指定尾帧，已停止，不降级或切换付费渠道")


def validate_locator(spec):
    reject_tail(spec)
    shot_draft.fields(spec, "project_id revision_id shot_id aspect_ratio idempotency_key artifact_id", "image_task_id")
    vf.reject_transfer(spec)
    require(all(text(v) for v in spec.values()) and delivery.FIXED.fullmatch(spec["artifact_id"])
            and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", spec["idempotency_key"])
            and re.fullmatch(r"[\w-]{1,96}", spec["shot_id"]), "单镜交接单无效")


def validate_intent(spec):
    reject_tail(spec)
    require(set(spec) - {"image_task_id"} == {"project_id","revision_id","artifact_id","sha256","shot_id","prompt",
                          "duration_seconds","aspect_ratio","idempotency_key"},
            "仅支持单首帧固定版本，多参考与指定尾帧不能混用")
    vf.reject_transfer(spec)
    require(all(text(spec[k]) for k in spec if k != "duration_seconds")
            and re.fullmatch("[a-zA-Z0-9_-]{1,128}", spec["idempotency_key"])
            and type(spec["duration_seconds"]) is int and 4 <= spec["duration_seconds"] <= 15,
            "无效的项目、镜号、时长或幂等键")


def prepare(spec, call, schemas, manifest):
    from channel_contract import validate_schema
    validate_locator(spec)
    route = vf.h3(call("video.capabilities", {}))
    require(route and "first_frame" in route.get("runtime_capabilities", {}).get("image_guidance_modes", ["first_frame"]),
            "免费 H3 首帧能力不可用")
    project = spec["project_id"]
    head = call("project.open", dict(project_id=project, require_write=True))
    spec, source, draft = shot_draft.resolve(spec, head, call)
    validate_intent(spec)
    req = frame_request(spec, call)
    pre = {k:v for k,v in req.items() if k != "idempotency_key"}
    for name, payload in (("video.preflight",pre),("video.create",req)):
        schema = schemas.get(name,{})
        require(set(payload) <= set(schema.get("properties",{})), name+" 缺少必要参数")
        validate_schema(payload, schema)
    quote = call("video.preflight", pre)
    gate.check_h3_preflight(req, quote)
    require(quote.get("prompt") == req["prompt"], "预检回显与母稿逐拍编译内容不一致")
    require(not quote.get("postprocess") and not quote.get("paid")
            and not quote.get("budget_limit_required") and not quote.get("requires_channel_account")
            and quote.get("can_submit",True) is True, "H3 预检未准入")
    artifact = req["references"]["images"][0]["artifact_id"]
    mapping = gate.prompt_mapping(quote, req)
    require(mapping == [(artifact,"<Picture 1>","images","first_frame")], "首帧映射变化")
    out = quote["resolved_output"]
    media = quote.get("reference_media",{}).get("images",[])
    require(len(media)==1 and (out["width"],out["height"]) == delivery.canvas(req["aspect_ratio"])
            and all(media[0].get(k)==out[k] for k in ("width","height")), "实际首帧或画布变化")
    binding = dict(draft=source, input_digest=quote["input_digest"], request=req, revision_id=spec["revision_id"],
                   image_task_id=spec.get("image_task_id"), first_frame_sha256=spec["sha256"], shot_id=spec["shot_id"],
                   output=out, package=manifest["vf_director"].rsplit(":",1)[0])
    return dict(binding, fingerprint=digest(binding), state="needs_review", generated=False), draft


def review(binding, unit, sem, manifest, draft):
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
    cast = binding["draft"]["cast"]
    require(isinstance(people,dict) and set(people)==set(actors)==set(cast) and all(
        row.get("passed") is True and row.get("basis")==cast[name] and text(row.get("observation"))
        for name, row in people.items()), "缺逐人定脸依据和核验意见")
    frame = dict(artifact_id=req["references"]["images"][0]["artifact_id"],sha256=binding["first_frame_sha256"])
    gate.check_execution(req,unit,dict(semantics=sem,imports=[frame]),dict(visual=fp))
    require(sem["checks"]["director"].get("unit_sha256")==digest(unit), "导演决策已变更")
    trace = routing.verify_choice(unit,sem,req,vf.LIB,manifest,
                                  read_handoff=lambda:(unit["events"],unit["intent"]))
    return shot_draft.verify_decisions(draft, unit, trace, vf.LIB)


def accepted(result, request):
    task = result.get("task_id")
    frame = request["references"]["images"][0]["artifact_id"]
    require(text(task) and result.get("project_id")==request["project_id"]
            and result.get("request_id")==request["idempotency_key"]
            and result.get("route")==vf.ROUTE and result.get("image_guidance")=="first_frame"
            and not result.get("error") and result.get("status") not in ("failed","cancelled","rejected")
            and gate.prompt_mapping(result,request)==[(frame,"<Picture 1>","images","first_frame")],
            "受理回执与单镜不符，核对原号，不重投")
    return task


def run(args,manifest,client):
    folder = args.folder
    spec = read(folder/"shot.json")
    attempt, journal = folder/"attempt.json", folder/"journal.json"
    require(not attempt.exists() and not journal.exists(), "已有投送记录，请查原任务，不能重投")
    validate_locator(spec)
    if args.host:
        # Host evidence is supplied by the connected agent. It is not an
        # authenticated online submission by this command.
        evidence = read(folder/"host.json")
        schemas = evidence["schemas"]
        def call(name, params):
            rows = evidence[name] if name == "artifact.read" else [evidence[name]]
            matches = [r for r in rows if r["arguments"] == params]
            require(len(matches) == 1, name+" 宿主回执缺失、重复或参数不匹配")
            return matches[0]["result"]
    else:
        config = vf.config()
        schemas = vf.inventory(client,config,["video","artifact"] + (["image"] if "image_task_id" in spec else []),exact="video.create")
        require(vf.VIDEO_TOOLS | {"artifact.lookup","artifact.read","project.open"} | ({"image.result"} if "image_task_id" in spec else set()) <= set(schemas),
                "Studio 单镜工具不完整，先运行 doctor --goal shot")
        if not schemas.get("video.preflight"):
            schemas["video.preflight"]=vf.inventory(client,config,exact="video.preflight").get("video.preflight")
        def call(name, params):
            try:
                return vf.retry_read(lambda:client.call_mcp_tool(config,name,params))
            except client.MCPToolError as exc:
                raise ValueError(name+" "+exc.error["code"]+"，未投送，请核对当前服务和原项目") from exc
    binding, draft = prepare(spec,call,schemas,manifest)
    if args.command=="shot-prepare":
        return binding
    unit = read(folder/"unit.json")
    if args.command=="shot-check" and not (folder/"semantics.json").exists():
        require(binding["fingerprint"]==unit["fingerprint"], "签发已变")
        return dict(state="needs_review",unit_sha256=digest(unit),generated=False)
    require((folder/"semantics.json").is_file(), "缺审核记录 semantics.json")
    sem = read(folder/"semantics.json")
    trace=review(binding,unit,sem,manifest,draft)
    req=binding["request"]
    record=dict(draft=binding["draft"], locator_sha256=digest(spec), request_sha256=digest(req),
                request=req,fingerprint=binding["fingerprint"],routing=trace,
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
