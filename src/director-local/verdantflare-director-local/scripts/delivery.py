"""Local du-0 first frame, original-task collection and new single-shot project delivery."""
import hashlib
import json
import math
import re
import time
import urllib.request
from urllib.parse import urlencode
from assemble import uuid7


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canvas(ratio):
    # Keep in parity with Video MCP singularity.output_spec for fixed du-0 ratios.
    require(ratio in ("21:9", "16:9", "4:3", "1:1", "3:4", "9:16"), "先指定 H3 固定画幅")
    x, y = map(int, ratio.split(":"))
    w, h = (768 * x / y, 768) if x >= y else (768, 768 * y / x)
    scale = min(1, math.sqrt(768 * 1344 / (w * h)))
    return tuple(round(n * scale / 32) * 32 for n in (w, h))


def image_request(start, prompt, ratio, shot):
    require(start["state"] == "ready" and start["can_write"] is True and
            re.fullmatch("[A-Za-z0-9_-]{1,32}", shot) and prompt.strip(), "缺少建项回执、镜号或提示词")
    w, h = canvas(ratio)
    key = digest(json.dumps([start["project_id"], shot, ratio, prompt]).encode())
    return dict(project_id=start["project_id"], idempotency_key="frame-"+key[:40],
                engine="moss-image", model="moss-image-sft-int8-convrot", prompt=prompt,
                aspect_ratio=ratio, width=w, height=h, wait_seconds=0)


def get(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    require(not path.is_symlink(), "拒绝链接文件")
    with path.open("xb") as stream:
        stream.write(data)


def store(path, obj):
    write(path, json.dumps(obj, ensure_ascii=False, allow_nan=False).encode())


def request(client, config, path, data=None, mime=None):
    require(config.url.endswith("/mcp"), "仅支持 Studio MCP")
    headers = {"Authorization": "Bearer " + config.token}
    if mime:
        headers["Content-Type"] = mime
    req = urllib.request.Request(config.url[:-4]+path, data=data, headers=headers,
                                 method="PUT" if data is not None else "GET")
    with client._mcp_opener().open(req, timeout=150) as response:
        if data is not None:
            return
        limit = 128 * 1024 * 1024
        raw = response.read(limit+1)
        require(0 < len(raw) <= limit and
                int(response.headers.get("Content-Length", len(raw))) == len(raw), "视频传输不完整或超过 128 MiB")
        return raw


def movie(client, config, result, journal, output):
    task = journal["task_id"]
    art = result["artifact_id"]
    require(result["status"] == "succeeded" and result["project_id"] == journal["request"]["project_id"]
            and result["route"] == "h3-singularity" and result["video_task_id"] == task
            and result.get("output_artifact_id", art) == art and re.fullmatch("art[-_][A-Za-z0-9_-]+", art),
            "视频任务、项目或产物不匹配")
    # App-relative download_path cannot be used as a Studio bearer URL.
    raw = request(client, config, "/artifacts/"+art+"/content")
    media = result.get("media") or {}
    require(raw[4:8] == b"ftyp" and b"mdat" in raw and b"moov" in raw and
            media.get("size", len(raw)) == len(raw) and media.get("sha256", digest(raw)) == digest(raw),
            "视频格式、大小或摘要不匹配")
    require(not output.is_symlink(), "拒绝链接文件")
    if output.exists():
        require(digest(output.read_bytes()) == digest(raw), "已保存视频不同，禁止覆盖")
    else:
        write(output, raw)
    return dict(result, local_sha256=digest(raw), local_size=len(raw))


def collect(client, config, call, folder, kind):
    video = kind == "video"
    source = get(folder/("journal.json" if video else "image-task.json"))
    task = source["task_id"]
    args = {"video_task_id" if video else "task_id": task}
    start = get(folder/"start.json")
    for _ in range(240):
        status = call(kind+".status", args)
        require(status.get("task_id", task) == task, "任务号不匹配")
        if status["status"] in ("completed", "succeeded"):
            break
        require(status["status"] not in ("cancelled","canceled","failed","error","rejected","expired"),
                "原任务失败，检查原任务，不自动重投")
        time.sleep(5)
    else:
        raise ValueError("等待超时，请继续 collect 原任务")
    result = call(kind+".result", args)
    require(result["project_id"] == start["project_id"] and result["task_id"] == task, "产物归属不匹配")
    if video:
        return movie(client, config, result, source, folder/"preview.mp4")
    meta = result["metadata"]
    require((meta["width"], meta["height"]) == canvas(get(folder/"frame-request.json")["aspect_ratio"]),
            "首帧像素与 H3 不匹配，禁止投送")
    return result


class Sync:
    """Journal original requests, never infer write success from a local file."""
    def __init__(self, folder, project, call, put):
        self.root = folder/".vf-delivery"
        require(not self.root.is_symlink(), "交付目录不能是链接")
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.project, self.call, self.put = project, call, put

    def once(self, name, tool, params, key=None):
        req, res = self.root/(name+".request"), self.root/(name+".json")
        if req.exists():
            old = get(req)
            if key:
                params[key] = old[key]
            require(params == old, "原交付输入已改变，停止写入")
        else:
            store(req, params)
        if not res.exists():
            value = self.call(tool, params)
            store(res, value)
        return get(res)

    def upload(self, name, data, mime):
        meta = dict(mime=mime, sha256=digest(data), size=len(data))
        prepared = self.once(name+"-prepare", "artifact.write", dict(mode="prepare",
            source=dict(kind="user_import", project_id=self.project), write_id=uuid7(), **meta), "write_id")
        upload = prepared["upload"]
        uid = upload["upload_id"]
        path = "/v2/artifacts/uploads/"+uid+"/content"
        require(re.fullmatch("[a-zA-Z0-9_-]+", uid) and upload["content_path"] == path, "上传地址无效")
        sent = self.root/(name+".sent")
        if not sent.exists():
            self.put(path, data, mime)
            store(sent, meta)
        require(get(sent) == meta, "上传内容已变更")
        version = self.once(name+"-commit", "artifact.write", dict(mode="commit", upload_id=uid))["version"]
        require(all(version[k] == v for k, v in meta.items()), "上传回读校验失败")
        return {k: version[k] for k in ("store_id","artifact_id","version_id")}

    def commit(self, step, revision, **changes):
        params = dict(project_id=self.project, expected_revision_id=revision, commit_id=uuid7(), changes=changes)
        # Same commit ID + exact request is idempotent. Never advance from a concurrent HEAD.
        result = self.once(step, "project.commit", params, "commit_id")
        return result["revision_id"]

    def open(self, revision):
        head = self.call("project.open", dict(project_id=self.project, require_write=True))
        require(head["project_id"] == self.project and head["revision_id"] == revision,
                "项目已变化，停止自动写入并核对原提交")
        return head["manifest"]


def deliver(folder, call, put, origin):
    from validate_reference_reuse import request_digest
    def read(name):
        return get(folder/(name+".json"))
    start, journal, imported = read("start"), read("journal"), read("imported")["artifact"]
    image, video = read("image"), read("video")
    req, shot = journal["request"], journal["unit"]
    project = start["project_id"]
    require(start["state"] == "ready" and start["can_write"] and
            start["created_revision_id"] == start["revision_id"] and
            journal["request_sha256"] == request_digest(req) and journal["state"] == "submitted"
            and re.fullmatch("[A-Za-z0-9_-]{1,32}", shot) and
            all(x["project_id"] == project for x in [req, image, imported, video])
            and video["video_task_id"] == journal["task_id"] and video["status"] == "succeeded"
            and video["route"] == req["route"] == "h3-singularity" and
            image["task_id"] == read("image-task")["task_id"] and
            imported["artifact_id"] == req["references"]["images"][0]["artifact_id"] and
            any(m["artifact_id"] == imported["artifact_id"] for m in video["reference_mapping"]),
            "原镜头、项目或任务不匹配")
    frame, clip = (folder/"K01.png").read_bytes(), (folder/"preview.mp4").read_bytes()
    require(digest(frame) == image["sha256"] == imported["sha256"] and frame.startswith(b"\x89PNG")
            and digest(clip) == video["local_sha256"], "已审媒体内容发生变化")
    for key, result in (("image",image),("video",video)):
        rating = read(key+"-rated")
        require(rating["status"] == "ok" and not rating.get("ignored") and rating["rating"] == "general"
                and rating["project_id"] == project and rating["version_id"] == result["artifact_id"],
                "先对本项目实际媒体进行分级")
    sync = Sync(folder, project, call, put)
    base = start["revision_id"]
    if not (sync.root/"media.request").exists():
        first = sync.open(base)
        require(first["category"] == "creative_video" and not first["run_refs"] and
                not first["domain_documents"] and len(first["files"]) == 1, "自动交付仅适用于刚建项的单镜")
    files = [dict(path=shot+"/镜头单.md", role="review", mime="text/markdown",
                  text=(folder/"shots.md").read_text(encoding="utf-8"))]
    for name, data, mime, path, role in (("image",frame,"image/png","首帧.png","storyboard"),
                                        ("video",clip,"video/mp4","镜头.mp4","output")):
        files.append(dict(path=shot+"/"+path, role=role, content_ref=sync.upload(name,data,mime)))
    runs = [dict(service_id=kind+"-mcp", run_id=value["task_id"])
            for kind,value in (("image",image),("video",video))]
    revision = sync.commit("media",base,upsert_files=files,set_run_refs=runs)
    if not (sync.root/"files.json").exists():
        store(sync.root/"files.json", sync.open(revision))
    saved = get(sync.root/"files.json")
    ids = {f["path"]:f["file_id"] for f in saved["files"]}
    script, board, take = [ids[f["path"]] for f in files]
    work = dict(direction="promo", brief=dict(key="brief", file_id=saved["entry_document_id"],
                goal=(folder/"goal.txt").read_text(encoding="utf-8").strip()), rights=[], concepts=[],
                selected_concept_key=None, sequences=[dict(key="first",shot_keys=[shot])],
                shots=[dict(key=shot, planned_frames=req["duration_seconds"]*24, script_file_id=script,
                            storyboard_file_id=board, take_keys=["take01"])],
                takes=[dict(key="take01",shot_key=shot,file_id=take,run_ref=runs[1],
                            input_file_ids=[board],status="candidate")],
                edits=[],delivery_variants=[],reviews=[],packages=[])
    content = dict(schema_version=1,kind="project-content",category="creative_video",
                   cover_file_id=board,creative_video=work)
    doc = dict(path="project-content.json",role="domain",mime="application/json",
               text=json.dumps(content,ensure_ascii=False))
    revision = sync.commit("document", revision, upsert_files=[doc])
    if not (sync.root/"doc-id.json").exists():
        row, = [f for f in sync.open(revision)["files"] if f["path"] == doc["path"]]
        store(sync.root/"doc-id.json", row["file_id"])
    doc["file_id"] = get(sync.root/"doc-id.json")
    docs = [dict(document_type="project-content",file_id=doc["file_id"])]
    revision = sync.commit("bind",revision,upsert_files=[doc],set_domain_documents=docs)
    result = sync.open(revision)
    paths = {f["path"]:f for f in result["files"]}
    require(result["run_refs"] == runs and result["domain_documents"] == docs and
            all(paths[f["path"]]["content_ref"] == f["content_ref"] for f in files[1:]),
            "交付回读不一致")
    return dict(project_id=project,revision_id=revision,shot=shot,runs=runs,preview="preview.mp4",
                url=origin+"/#/apps/project/projects?"+urlencode(dict(project=project,tab="shots",shot=shot)))
