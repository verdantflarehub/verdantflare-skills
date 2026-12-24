"""Local VF pilot. No generation in doctor, verify or knowledge commands."""
import argparse
import secrets
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from assemble import packet
import destination
import delivery

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "assets"
RUNTIME = LIB / "runtime"
VIDEO = RUNTIME / "verdantflare-atomic-video/scripts"
SHOT = RUNTIME / "verdantflare-crew-shot/scripts"
ENGINE = "moss-image"
IMAGE_MODEL = "moss-image-sft-int8-convrot"
ROUTE = "h3-singularity"
MODEL = "minimax-h3-ref2va"
PROFILE = "du-0"
TOOLS = set("""
project.list project.open project.create project.commit project.commit_status
project.crew_task project.crew_task_list project.crew_task_opinions project.use_asset
project.review_open project.review_append project.review_status artifact.read
image.capabilities image.status image.result image.rate_content image.create image.edit
video.import_status video.capabilities video.preflight video.status video.result video.list video.rate_content
""".split())
# Only the metadata and creative work is local. Edit names are discovery
# hints, not permission to submit an unimplemented server protocol.
EDIT = set("edit.capabilities edit.inspect edit.validate edit.render edit.status edit.result".split())
IMAGE = set("image.capabilities image.status image.result image.rate_content".split())
VIDEO_TOOLS = set("video.capabilities video.preflight video.create video.status video.result video.rate_content".split())
PROJECT = set("project.open project.list project.commit project.commit_status artifact.read".split())
GOALS = ("film", "edit", "shot", "new-shot", "image")
HANDOFF = {
    "image.archive_for_video":{"project_id","task_id","expected_sha256"},
    "video.import_prepare":{"project_id","image_task_id","sha256","size","filename",
                            "artifact_id","purpose","idempotency_key"},
}


def discover_handoff(client, config, tools):
    for name in HANDOFF:
        if name in tools and not tools[name]:
            tools[name] = inventory(client, config, exact=name).get(name, {})

RETIRED = {"frame", "ingest", "deliver"}
LOCAL_GATE = {"check", "fingerprints", "shoot"}


def readiness(goal, tools, image=None, video=None, operation="image.create"):
    required = {"project.open"} if goal in ("shot","new-shot") else PROJECT.copy()
    gaps = []
    if goal in ("film", "edit"):
        required.update(EDIT)
        gaps.append("尚未接通 VF 剪辑工程、声轨、成片归档与播放核验")
    if goal in ("film", "shot", "new-shot"):
        required.update(VIDEO_TOOLS, ["video.import_status"])
        if not video:
            gaps.append("未确认免费 H3 能力")
        if goal in ("shot","new-shot") and video and not isinstance(video,dict):
            gaps.append("缺少实际线路回执")
    if goal=="new-shot":
        required.update(HANDOFF)
        for name, fields in HANDOFF.items():
            if name in tools and not fields <= set(tools[name].get("properties",{})):
                gaps.append(name+" 缺少同项目原图交接参数")
    if goal in ("film", "image", "new-shot"):
        required.update(IMAGE, [operation])
        if not image:
            gaps.append("未确认免费 MOSS 能力")
    missing = sorted(required.difference(tools))
    return dict(goal=goal, media_location="vf", missing=missing, blockers=gaps,
                state="blocked" if gaps or missing else "available",
                generated=False, delivery_verified=False)


def reject_transfer(value):
    if isinstance(value, dict):
        for key, child in value.items():
            require(not re.search(r"(?:^|_)(?:base64|bytes|blob|data_uri|local_path|url|file_path)$",
                                  key, re.I), "禁止在用户端中转媒体")
            reject_transfer(child)
    elif isinstance(value, list):
        for item in value:
            reject_transfer(item)
    elif isinstance(value, str):
        require(not re.match(r"(?i)^(?:data:|file:|https?://|[a-z]:[\\/]|[~/]|\.{1,2}/)", value.strip()),
                "仅可传 VF 素材编号，不能传媒体或路径")


def require(test, why):
    if not test:
        raise ValueError(why)

def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def save(path, obj):
    path=Path(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    with path.open("x",encoding="utf-8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)

def verify():
    raw=(ROOT/"manifest.json").read_bytes()
    manifest=json.loads(raw)
    require(manifest.get("id")=="verdantflare-director-local" and
            re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}",manifest["version"]),
            "invalid director manifest")
    for name,d in manifest["files"].items():
        path=ROOT/name
        require(path.resolve().is_relative_to(ROOT) and not path.is_symlink() and
                hashlib.sha256(path.read_bytes()).hexdigest()==d["sha256"],"file changed: "+name)
    require(('  version: "' + manifest["version"] + '"') in
            (ROOT/"SKILL.md").read_text(encoding="utf-8").splitlines(), "version mismatch")
    manifest["vf_director"]=":".join((manifest["version"],hashlib.sha256(raw).hexdigest(),secrets.token_hex(16)))
    return manifest

def knowledge(args,manifest):
    cmd=args.command
    if cmd=="roles":
        return manifest["roles"]
    if cmd=="verify":
        return dict(stage_start="route input.json",new_project="project-start",resume="已建只打开。新建请重读当前执行约定第 2 节，用 project-start 保留原提交。",version=manifest["version"],vf_director=manifest["vf_director"],files=len(manifest["files"]),roles=len(manifest["roles"]),examples=manifest["examples"],
                    baseline=manifest["skills_baseline"],local_inputs=len(manifest["local_skill_inputs"]))
    if cmd=="shared":
        require(re.fullmatch('[a-z-]+',args.role),"invalid reference")
        f=LIB/"shared"/(args.role+".md")
        if not args.section:
            return [l for l in f.read_text(encoding="utf-8").splitlines() if l.startswith("#")]
    else:
        require(args.role in manifest["roles"],"unknown role")
        base=LIB/"roles"/args.role
        if cmd=="find":
            hits=[]
            for f in sorted(base.rglob("*.md"), key=lambda p:p.name!="scene-examples.md"):
                heading=""
                for num,line in enumerate(f.read_text(encoding="utf-8").splitlines(),1):
                    if line.startswith("#"):heading=line
                    elif args.term.casefold() in line.casefold():
                        hits.append(dict(file=f.relative_to(base).as_posix(),line=num,section=heading,text=line))
            return {"matches":len(hits),"items":hits[:args.limit]}
        if cmd=="role":
            return dict(entry=(base/"role.md").read_text(encoding="utf-8"),references=[
                f.relative_to(base).as_posix() for f in sorted(base.rglob("*.md")) if f.name!="role.md"])
        f=base/args.doc
        require(f.resolve().is_relative_to(base) and f.suffix==".md","unknown reference")
    lines=f.read_text(encoding="utf-8").splitlines()
    if not args.section:
        return [l for l in lines if l.startswith("#")]
    section=args.section.strip()
    # Match the full outline number, never a suffix (1.2) or prefix (2.1).
    if re.fullmatch(r"[0-9]+(?:\.[0-9]+)*[.、]?",section):
        number=re.escape(section.rstrip(".、"))
        heading=re.compile(r"^#{1,6}\s+"+number+r"(?=\s|$|[.、](?![0-9]))")
        start=next((n for n,l in enumerate(lines) if heading.match(l)),None)
    else:
        start=next((n for n,l in enumerate(lines) if l.startswith('#') and section and section in l),None)
    require(start is not None,"section not found")
    depth=len(lines[start].split()[0])
    stop=next((i for i in range(start+1,len(lines)) if re.match(r'^#{1,'+str(depth)+r'} ',lines[i])),len(lines))
    return "\n".join(lines[start:stop])

def config():
    # Use only a complete Studio pair from one source, never a legacy channel.
    import video_client as v
    require(os.environ.get("STUDIO_MCP_URL","").startswith("https://") and
            os.environ.get("STUDIO_MCP_BEARER_TOKEN","").strip(),
            "独立脚本未接入 Studio。优先用宿主已连接的 Studio MCP，无需创建 .env。")
    return v.load_mcp_config()

def retry_read(fn):
    # Only side-effect-free discovery and capability requests may be retried.
    for n in range(3):
        try:return fn()
        except RuntimeError as e:
            if n==2 or not any(x in str(e) for x in ("unavailable","HTTP 502","HTTP 503","HTTP 504")):raise
            time.sleep(1+n)

def inventory(v,c,domains=(),exact=None):
    out,params,seen={},{},set()
    while True:
        result=retry_read(lambda:v._mcp_json_request(c,"tools/list",params))
        out.update({t["name"]:t.get("inputSchema",{}) for t in result["tools"]})
        cursor=result.get("nextCursor")
        if not cursor:break
        require(cursor not in seen and len(seen)<100,"bad cursor")
        seen.add(cursor)
        params={"cursor":cursor}

    if "studio.discover_tools" in out:
        # Studio Lite keeps calls by their original names available. Query only
        # relevant domains and fetch full schemas only for explicit requests.
        for domain in domains:
            offset=0
            for _ in range(40):
                query=dict(domain=domain,limit=30,offset=offset)
                page=retry_read(lambda:v.call_mcp_tool(c,"studio.discover_tools",query))
                for item in page["tools"]:
                    if item["name"].startswith(domain+"."):
                        out.setdefault(item["name"],{})
                if "next_offset" not in page:break
                nxt=page["next_offset"]
                require(type(nxt) is int and nxt>offset, "bad Studio discovery offset")
                offset=nxt
            else:raise ValueError("Studio discovery too many pages")
        if exact and not out.get(exact):
            page=retry_read(lambda:v.call_mcp_tool(c,"studio.discover_tools",{"name":exact}))
            for item in page["tools"]:
                if item["name"]==exact:out[exact]=item["inputSchema"]
    return out

def moss(caps):
    return next((x for x in caps.get("engines",[]) if x.get("engine")==ENGINE and
        x.get("enabled") is True and x.get("provider")=="self-hosted" and x.get("model")==IMAGE_MODEL
        and not x.get("budget_limit_required") and not x.get("requires_channel_account")
        and not x.get("paid") and not x.get("channel") and x.get("can_submit",True) is True),None)

def h3(caps):
    # Running adapters may return live runtime data in place of operator_managed.
    cluster=caps.get("operator_apps",{}).get("video-engine-cluster",{})
    for x in caps.get("routes",[]):
        if (x.get("route")!=ROUTE or x.get("model")!=MODEL or PROFILE not in x.get("quality_profiles",[])
                or x.get("configured") is not True or x.get("enabled",True) is not True
                or x.get("can_submit",True) is not True or x.get("budget_limit_required")
                or x.get("requires_channel_account") or x.get("paid") or x.get("channel")
                or x.get("provider","self-hosted")!="self-hosted"):
            continue
        if x.get("operator_managed") is True:
            if x.get("readiness") in ("ready","scaled_to_zero") and (
                    x["readiness"]=="ready" or x.get("wake_on_task") is True):
                return x
            continue
        if ("operator_managed" not in x and cluster.get("configured") is True
                and ROUTE in cluster.get("services",[]) and x.get("readiness")=="ready"
                and x.get("limit_scope")=="adapter"
                and str(x.get("runtime_version","")).startswith("video-minimax-h3-singularity-v")
                and x.get("runtime_version")==x.get("configured_runtime_version")
                and "first_frame" in x.get("runtime_capabilities",{}).get("image_guidance_modes",[])):
            return x
    return None

def guard(tool,a):
    require(tool in TOOLS,"not an allowed studio operation")
    if tool=="project.commit":
        for item in a.get("changes",{}).get("upsert_files",[]):
            if item.get("mime","").startswith(("image/","audio/","video/")):
                require("text" not in item and item.get("content_ref"),"媒体仅允许 VF 固定引用")
            require(not re.search(r"(?i)data:(?:image|audio|video)/",item.get("text","")),
                    "禁止把媒体嵌入文档")
    if tool=="artifact.read":
        require(a.get("mode") in ("metadata","text"), "仅允许 VF 元数据或文字")
    if tool in ("image.create","image.edit","video.preflight"):
        reject_transfer(a)
        require(a.get("project_id") and not any(k in a for k in
                ("channel_account_id","budget_limit","price_ceiling","provider","fallback","api_key")),
                "project required, no external channels or spending parameters")
        if tool.startswith("image."):
            require(a.get("engine")==ENGINE and a.get("model")==IMAGE_MODEL and a.get("idempotency_key"),
                    "explicit local MOSS and idempotency key required")
        else:
            require((a.get("route"),a.get("model"),a.get("quality_profile"))==(ROUTE,MODEL,PROFILE)
                    and a.get("mode")=="reference_to_video" and a.get("image_guidance")=="first_frame"
                    and a.get("references",{}).get("images"),"local H3 first frame required")

def routed_take(gate, args, manifest, frozen):
    import routing
    _, _, unit, inputs, _ = gate.load_inputs(args.packet, args.basis, args.digest)
    require(inputs["request"] == frozen, "routing request changed")
    request = frozen.get("arguments", frozen)
    gate.check_rule_reads(request, unit, inputs["semantics"])
    def read_handoff():
        root = Path(args.basis).parent
        shot = gate.reviewed_shot(unit, root)
        intent = gate.strict_load(gate.verified(unit["prompt_intent"], root))
        require(intent.get("id") == unit["shot_id"] and intent.get("book_sha256") == unit["book_sha256"],
                "acting handoff: wrong shot or book")
        return shot["direction"]["events"], intent

    trace = routing.verify_choice(unit, inputs["semantics"], request, LIB, manifest, read_handoff=read_handoff)
    return dict(trace, basis_sha256=args.digest, project_id=request["project_id"])


def production(args, manifest):
    import production_gate as gate
    import video_client as v
    if args.command=="compile":
        from shot_prompt import compile_request
        return compile_request(*[read(a) for a in (args.intent,args.template,args.quote,args.imports,args.index)])
    packet,basis,digest=args.packet,args.basis,args.digest
    if args.command=="fingerprints":
        _,_,unit,inputs,fp=gate.load_inputs(packet,basis,digest)
        return gate.fingerprint_report(unit,inputs["semantics"].get("checks",{}),fp,
                                       inputs["request"].get("arguments",inputs["request"]))
    if args.command=="check":
        r=gate.check(packet,basis,digest)
        guard("video.preflight",r["request"].get("arguments",r["request"]))
        evidence = routed_take(gate, args, manifest, r["request"])
        return dict({k:r[k] for k in ("record_check_passed","unit","request_sha256") if k in r},
                    routing=evidence, visual_quality_verified=False)
    class Local(gate.MCPAdapter):
        evidence = None

        def preflight(self,saved):
            self.evidence = routed_take(gate, args, manifest, saved)
            guard("video.preflight",saved.get("arguments",saved))
            require(h3(self.call("video.capabilities",{})),"H3 unavailable")
            return super().preflight(saved)
        def create(self,saved):
            require(self.evidence == routed_take(gate, args, manifest, saved), "routing changed")
            guard("video.preflight",saved.get("arguments",saved))
            require(self.inventory["create_tool"]=="video.create","unexpected tool")
            return super().create(saved)
    config()
    a=Local(VIDEO/"video_client.py")
    a.client.DIRECTOR_MARKER=manifest["vf_director"]
    r=gate.submit(packet,basis,digest,args.journal,a)
    out = {k:r[k] for k in ("state","task_id","request_sha256","recovery","status","reference_receipt_error") if k in r}
    if a.evidence:
        out.update(routing=a.evidence, visual_quality_verified=False)
    return out

def run(args):
    manifest=verify()
    goal=getattr(args,"goal","film")
    require(goal in GOALS, "未知交付目标")
    require(args.command not in RETIRED, "仅限 VF 服务端制作。旧媒体传输命令已停用，请在 Studio 查原任务")
    if args.command in LOCAL_GATE:
        raise ValueError("旧单镜命令停用。服务端原图用 shot-prepare、shot-check、shot-submit。已有任务查原号")
    if args.command == "frame-request":
        return delivery.image_request(read(args.start),args.prompt.read_text(encoding="utf-8"),
                                      args.ratio,args.shot)
    if args.command == "route":
        import routing
        return routing.route(read(args.input), LIB, manifest)
    if args.command in ("verify","roles","role","find","read","shared"):
        return knowledge(args,manifest)
    sys.path[:0]=[str(SHOT),str(VIDEO)]
    import video_client as v
    v.DIRECTOR_MARKER=manifest["vf_director"]
    if args.command in ("shot-prepare","shot-check","shot-submit"):
        import remote_shot
        return remote_shot.run(args,manifest,v)
    if args.command=="compile":
        return production(args, manifest)
    if args.command=="packet":
        return packet(args.folder,args.unit,args.digest,save)
    if args.command=="project-start":
        import project_start
        call=None
        if not (args.host or args.legacy) and all(os.environ.get(k) for k in ("STUDIO_MCP_URL","STUDIO_MCP_BEARER_TOKEN")):
            c=config()
            def call(request):
                return v._mcp_json_request(c,"tools/call",dict(name="project.create",arguments=request))
        return project_start.start(args,v.DIRECTOR_MARKER,call)
    if args.command in ("destinations","project","project-check"):
        if args.destinations:
            result=read(args.destinations)
        else:
            c=config()
            result=retry_read(lambda:v.call_mcp_tool(c,"project.list",destination.QUERY))
        if args.command=="destinations":
            return destination.destinations(result)
        if args.command=="project-check":
            return destination.check_create(result,read(args.input))
        return destination.draft(result,args.name,args.script.read_text(encoding="utf-8"),
                                 args.group_id,args.personal)
    if args.command=="call":
        a=read(args.input)
        guard(args.tool,a)
        if args.tool in ("image.create","image.edit"):
            require(goal=="image" or (goal=="new-shot" and args.tool=="image.create"), "整片未接通。单镜新图须 --goal new-shot，独立图片用 --goal image")
        if args.tool=="project.crew_task":
            require(args.out,"save private task receipts with --out")
    if args.command=="doctor" and not any(k in os.environ for k in ("STUDIO_MCP_URL","STUDIO_MCP_BEARER_TOKEN")):
        return dict(state="use_host_mcp",goal=goal,media_location="vf",generated=False,verified=False,delivery_verified=False,
                    next_tool="project.list",arguments=destination.QUERY,
                    note="请用宿主的 Studio MCP 查询建项位置，脚本未检查模型或权限。")
    c=config()
    def invoke(name, params):
        def issue():
            try:
                return v.call_mcp_tool(c, name, params)
            except RuntimeError as exc:
                msg = str(exc).replace("Video MCP returned HTTP ", "HTTP ")
                if msg.startswith("HTTP ") and msg[5:].isdigit():
                    raise RuntimeError(name+" "+msg) from exc
                raise
        try:
            return retry_read(issue) if name.endswith((".result",".status",".open")) else issue()
        except RuntimeError as exc:
            raise ValueError(str(exc) if str(exc).startswith(name+" HTTP ") else name+" 请求失败，保留原任务核对") from exc

    if args.command=="collect":
        return delivery.collect(invoke,args.folder,args.kind)
    if args.command=="call" and args.tool=="project.create":
        fresh=retry_read(lambda:v.call_mcp_tool(c,"project.list",destination.QUERY))
        destination.check_create(fresh,a)
    if args.command=="doctor":
        domains={"new-shot":["image","video"],"shot":["video"],"image":["image"],"film":["video","image","edit"],"edit":["edit"]}
        tools=inventory(v,c,domains[goal])
        if goal=="new-shot":discover_handoff(v,c,tools)
        im=moss(retry_read(lambda:v.call_mcp_tool(c,"image.capabilities",{}))) if goal in ("film","image","new-shot") and "image.capabilities" in tools else None
        route=h3(retry_read(lambda:v.call_mcp_tool(c,"video.capabilities",{}))) if goal in ("film","shot","new-shot") and "video.capabilities" in tools else None
        locations=None
        if "project.list" in tools:
            locations=destination.destinations(retry_read(lambda:v.call_mcp_tool(c,"project.list",destination.QUERY)))
        guidance = destination.DENIED if locations and not (
            locations["creation_groups"] or locations["can_create_personal"]) else None
        return dict(readiness(goal,tools,im,route),
          scope="existing_video_import_only" if goal=="shot" else goal,
          submission_authorized=False,destinations=locations,creation_guidance=guidance,tools=len(tools),image=im and im["model"],
          video=route and {k:route.get(k) for k in ["route","quality_profiles","wake_on_task","readiness","duration_seconds"]},
          generated=False)
    if args.command=="schema":
        require(args.tool in TOOLS|{"video.create"},"unsupported schema")
        tools=inventory(v,c,exact=args.tool)
        require(args.tool in tools,"Studio 工具未发现")
        return tools[args.tool]
    if args.tool in ("image.create","image.edit"):
        tools=inventory(v,c,["image","video"] if goal=="new-shot" else ["image"])
        route=None
        if goal=="new-shot":
            discover_handoff(v,c,tools)
            if "video.capabilities" in tools:route=h3(invoke("video.capabilities",{}))
        im=moss(invoke("image.capabilities",{})) if "image.capabilities" in tools else None
        check=readiness(goal,tools,im,route,operation=args.tool)
        require(check["state"]=="available", "VF 图片预检失败 "+str(check["missing"]+check["blockers"]))
        project=invoke("project.open",dict(project_id=a["project_id"],require_write=True))
        require(project.get("project_id")==a["project_id"] and project.get("can_write") is True
                and project.get("revision_id"), "须核实同一 VF 项目及可写修订")
    if args.tool=="video.preflight":
        require(h3(retry_read(lambda:v.call_mcp_tool(c,"video.capabilities",{}))),"H3 unavailable")
    result=invoke(args.tool,a)
    if args.tool in ("image.result","video.result") and not (result.get("error") or result.get("error_code")):
        expected=a.get("video_task_id") or a.get("task_id")
        require(expected and result.get("task_id")==expected,"返回的任务号不匹配")
        return delivery.receipt(result)
    if args.tool=="video.preflight" and a.get("aspect_ratio")!="adaptive":
        specs=result.get("resolved_output") or {}
        if specs:
            require((specs["width"],specs["height"])==delivery.canvas(a["aspect_ratio"]),
                    "H3 画布与当前预检不一致，停止拍摄")
    return result

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="command",required=True)
    for name in ("shot-prepare","shot-check","shot-submit","frame-request","collect","deliver","doctor","route","roles","verify","role","shared","read","find","schema","call","destinations","project-start","project","project-check","packet","ingest","frame","check","shoot","fingerprints","compile"):
        p=sub.add_parser(name)
        if name.startswith("shot-"):
            p.add_argument("folder",type=Path)
            p.add_argument("--host",action="store_true")
        if name in ("doctor","call"):
            p.add_argument("--goal",choices=GOALS,default="film")
        if name in ("role","shared","read","find"):p.add_argument("role")
        if name=="read":p.add_argument("doc")
        if name in ("shared","read"):p.add_argument("section",nargs="?")
        if name=="find":
            p.add_argument("term")
            p.add_argument("--limit",type=int,choices=[1,2,3],default=1)
        if name in ("schema","call"):p.add_argument("tool")
        if name in ("call","route"):p.add_argument("input",type=Path)
        if name=="packet":
            p.add_argument("folder",type=Path)
            p.add_argument("unit")
            p.add_argument("digest")
        if name=="frame-request":
            p.add_argument("start",type=Path)
            p.add_argument("prompt",type=Path)
            p.add_argument("ratio")
            p.add_argument("shot")
        if name in ("collect","deliver"):
            p.add_argument("folder",type=Path)
            if name=="collect":
                p.add_argument("kind",choices=("image","video"))
        if name=="frame":
            p.add_argument("project")
            p.add_argument("result",type=Path)
            p.add_argument("target",type=Path)
        if name=="ingest":
            p.add_argument("project")
            p.add_argument("image",type=Path)
        if name in ("destinations","project","project-check"):
            p.add_argument("--destinations",type=Path,help="current host project.list result")
        if name=="project-check":
            p.add_argument("input",type=Path)
        if name=="project-start":
            p.add_argument("--legacy", action="store_true", help="resume with cached Studio tool schemas")
            p.add_argument("--host",action="store_true",help="return exact native Studio MCP arguments")
        if name in ("project","project-start"):
            choice=p.add_mutually_exclusive_group()
            choice.add_argument("--group-id")
            choice.add_argument("--personal",action="store_true")
            p.add_argument("name")
            p.add_argument("script",type=Path)
        if name in ("check","shoot","fingerprints"):
            p.add_argument("packet",type=Path)
            p.add_argument("basis",type=Path)
            p.add_argument("digest")
        if name=="shoot":p.add_argument("journal",type=Path)
        if name=="compile":
            for opt in ("intent","template","quote","imports","index"):p.add_argument(opt,type=Path)
        p.add_argument("--out",type=Path)
    a=ap.parse_args()
    if a.out:require(not a.out.exists(),"output exists, inspect prior result")
    value=run(a)
    if a.out:
        save(a.out,value)
        print("saved",a.out.name)
    else:
        print(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2))
    if a.command=="project-start" and value["state"] not in ("ready","use_host_mcp"):
        return 2
    if isinstance(value,dict) and (value.get("error") or value.get("error_code") or
        value.get("state") in ("reconciliation_required","submission_unknown") or
        a.command=="doctor" and value.get("state")=="blocked"):
        return 2
    return 0

if __name__=="__main__":
    os.umask(0o077)
    try:
        sys.exit(main())
    except Exception as exc:
        safe=str(exc) if type(exc).__name__=="ClientError" and str(exc).startswith("Video MCP returned HTTP ") or type(exc) is ValueError or type(exc).__name__=="GateError" else "Inspect local inputs and Studio connectivity. Reconcile any in-flight task before retrying."
        print(type(exc).__name__,safe[:190],file=sys.stderr)
        sys.exit(1)
