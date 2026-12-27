"""VF task receipts and revision checks. No media transport on the host."""
import hashlib
import json
import math
import re
import time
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


def movie(result, journal):
    task = journal["task_id"]
    art = result.get("artifact_id") or result.get("output_artifact_id")
    require(result["status"] == "succeeded" and result["project_id"] == journal["request"]["project_id"]
            and result["route"] == "h3-singularity" and result["video_task_id"] == task
            and result.get("output_artifact_id", art) == art and result.get("task_id") == task,
            "视频任务、项目或产物不匹配")
    return receipt(dict(result, artifact_id=art))


FIXED = re.compile(r"vfa1_[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")


def receipt(result):
    # Whitelist simple identifiers only. Never persist signed URLs, thumbnails
    # or unbounded inline media, even when a provider adds new result fields.
    keys = ("project_id", "task_id", "video_task_id", "artifact_id", "output_artifact_id",
            "sha256", "status", "route")
    row = {k: result[k] for k in keys if k in result and result[k] is not None}
    require(all(isinstance(x, str) and re.fullmatch("[a-zA-Z0-9_.:-]{1,180}", x)
                for x in row.values()), "invalid Studio identifiers")
    require(row.get("project_id") and row.get("task_id") and row.get("artifact_id"),
            "缺少 VF 项目、任务或素材编号")
    require(FIXED.fullmatch(row["artifact_id"]) and row.get("output_artifact_id", row["artifact_id"]) == row["artifact_id"],
            "等待固定版本归档，按原任务恢复")
    return dict(row, media_location="vf", playback_verified=False, delivered=False)


def collect(call, folder, kind):
    video = kind == "video"
    start = get(folder/"start.json")
    journal = folder/"journal.json"
    recover = video and not journal.exists()
    if video:
        require(not journal.is_symlink(), "拒绝链接文件")
    if recover:
        import remote_shot
        require((folder/"attempt.json").is_file(), "缺少原投送记录")
        source = remote_shot.recover_task(call, folder, start["project_id"])
    else:
        source = get(journal if video else folder/"image-task.json")
    if video:
        require(source["request"]["project_id"] == start["project_id"], "原任务与项目不符")
    task = source["task_id"]
    args = {"video_task_id" if video else "task_id": task}
    for _ in range(240):
        status = call(kind+".status", args)
        require(status.get("task_id", task) == task, "任务号不匹配")
        if recover:
            require(status.get("task_id") == status.get("video_task_id") == task
                    and status.get("project_id") == start["project_id"]
                    and status.get("request_id") == source["request"]["idempotency_key"]
                    and status.get("image_guidance") == "first_frame" and not status.get("error"),
                    "原任务回执不匹配，停止恢复")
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
        return movie(result, source)
    slots = result.get("outputs", [result])
    require(len(slots) == 1 and not result.get("archive_required") and not result.get("can_recover"),
            "请核对原任务的候选图及归档状态")
    meta = slots[0]
    require(meta.get("delivery") != "original_only" and meta.get("artifact_id")
            and result.get("artifact_id", meta["artifact_id"]) == meta["artifact_id"], "原图未归档")
    result = dict(result, artifact_id=meta["artifact_id"], sha256=meta.get("sha256"))
    require((meta["width"], meta["height"]) == canvas(get(folder/"frame-request.json")["aspect_ratio"]),
            "首帧像素与 H3 不匹配，禁止投送")
    return dict(receipt(result), width=meta["width"], height=meta["height"])


class Sync:
    """Journal original requests, never infer write success from a local file."""
    def __init__(self, folder, project, call):
        self.root = folder/".vf-delivery"
        require(not self.root.is_symlink(), "交付目录不能是链接")
        self.root.mkdir(exist_ok=True, mode=0o700)
        self.project, self.call = project, call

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
