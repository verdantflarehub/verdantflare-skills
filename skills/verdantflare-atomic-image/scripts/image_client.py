#!/usr/bin/env python3
"""Studio Image MCP CLI. Artifact exclusively handles original media."""
from __future__ import annotations

import argparse
import datetime as dt
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE if (HERE / "artifact_transfer.py").is_file() else
                       HERE.parents[1] / "verdantflare-atomic-artifact/scripts"))
from artifact_transfer import Studio, TransferError, media as artifact_reuse

PROJECT_ID_PATTERN = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
IMAGE_MAX_BYTES = 20 * 1024 * 1024


class ImageClientError(Exception):
    """客户端执行异常。"""


def validate_project_id(value: str) -> str:
    """只接受 Studio 生成的 UUIDv7 Project ID。"""
    if not isinstance(value, str) or not PROJECT_ID_PATTERN.fullmatch(value):
        raise ImageClientError("project_id 必须是当前 Studio Project 生成的小写 UUIDv7，不能使用 default 或路径别名")
    return value


def find_env_file() -> Path | None:
    """寻找工作区 .env 配置文件。"""
    explicit = os.environ.get("IMAGE_MCP_ENV_FILE")
    if explicit and Path(explicit).is_file():
        return Path(explicit)

    curr = Path.cwd().resolve()
    for parent in [curr, *curr.parents]:
        env_path = parent / ".env"
        if env_path.is_file():
            return env_path

    skill_root = Path(__file__).resolve().parents[1]
    for parent in [skill_root, *skill_root.parents]:
        env_path = parent / ".env"
        if env_path.is_file():
            return env_path
    return None


def parse_env_file(path: Path) -> dict[str, str]:
    """解析 .env 键值对。"""
    res: dict[str, str] = {}
    if not path.is_file():
        return res
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip("'\"")
        res[k] = v
    return res


def load_config() -> tuple[str, str]:
    """Use a single Studio connection. Never mix credentials from different sources."""
    config = os.environ
    if not any(config.get(key) for key in ("STUDIO_MCP_URL", "STUDIO_MCP_BEARER_TOKEN")):
        env_file = find_env_file()
        config = parse_env_file(env_file) if env_file else {}
    endpoint = config.get("STUDIO_MCP_URL", "").strip().rstrip("/")
    token = config.get("STUDIO_MCP_BEARER_TOKEN", "").strip()
    if not endpoint or not token or not is_mcp_endpoint(endpoint):
        raise ImageClientError("缺少完整的 Studio MCP 工作区连接")
    return endpoint, token


def is_mcp_endpoint(base_url: str) -> bool:
    """判断当前地址是否为 Studio JSON-RPC `/mcp` 端点。"""
    parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
    return parsed.path.rstrip("/").endswith("/mcp")


def _unique_budget_fields(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ImageClientError("Duplicate budget field")
    return value


def _check_budget_content(result):
    """Never select one of two conflicting receipts for approval."""
    def canonical(value):
        if not isinstance(value, dict):
            raise ValueError
        return json.dumps(value, sort_keys=True, allow_nan=False)

    try:
        expected = canonical(result["structuredContent"]) if "structuredContent" in result else None
        blocks = result.get("content", [])
        if not isinstance(blocks, list):
            raise ValueError
        for block in blocks:
            if not isinstance(block, dict) or block.get("type") != "text" or not isinstance(block.get("text"), str):
                raise ValueError
            actual = canonical(json.loads(block["text"], object_pairs_hook=_unique_budget_fields))
            if expected is not None and actual != expected:
                raise ValueError
            expected = actual
        if expected is None:
            raise ValueError
        # Some providers mirror the same quote alongside the MCP blocks.
        fields = {"tool", "estimated_at", "basis", "items", "status", "points", "reason"}
        flat = {k: result[k] for k in fields.intersection(result)}
        if flat and canonical(flat) != expected:
            raise ValueError
        if "data" in result and canonical(result["data"]) != expected:
            raise ValueError
    except (ValueError, TypeError, RecursionError):
        raise ImageClientError("Invalid or conflicting budget receipts") from None


class BudgetQueryError(ImageClientError):
    """Only local, fixed messages can be printed as quote errors."""


def _budget_failure(result):
    messages = {
        "dependency_unavailable": "依赖服务或所需资料暂不可用",
        "invalid_argument": "请核对询价参数",
        "not_found": "未找到可用的目标或固定版本",
        "forbidden": "当前身份无权查询",
        "project_access_denied": "当前身份无权访问项目",
        "authorization_required": "请核对登录授权",
        "capability_not_supported": "当前规格不受支持",
    }
    fallback = "image.budget 询价失败，未提交生成或编辑请求。"
    try:
        _check_budget_content(result)
        data = result.get("structuredContent")
        if data is None:
            data = json.loads(result["content"][0]["text"], object_pairs_hook=_unique_budget_fields)
        error = data.get("error", data)
        if not isinstance(error, dict) or "status" in data or "items" in data:
            return fallback
        code = error.get("code")
        if isinstance(code, str) and code in messages:
            return f"image.budget 询价失败（{code}），{messages[code]}。未提交生成或编辑请求。"
    except (ImageClientError, ValueError, TypeError, KeyError, IndexError, RecursionError):
        pass
    return fallback


class ImageStudio(Studio):
    tools = Studio.tools + ("image.budget", "image.create", "image.edit", "image.inpaint", "image.create_set",
                            "image.status", "image.result", "image.wait", "image.capabilities",
                            "image.rate_content", "image.list")

    def rpc(self, method, params):
        result = super().rpc(method, params)
        if method == "tools/call":
            name = params["name"]
            if name == "studio.invoke_tool":
                name = params["arguments"]["name"]
            if name == "image.budget":
                if result.get("isError") is True:
                    raise BudgetQueryError(_budget_failure(result))
                _check_budget_content(result)
        return result


def call_mcp_tool(base_url, token, name, arguments, timeout=60.0):
    """Discover an exact route before submission. Never replay a failed submission."""
    if name.startswith("image.") and isinstance(arguments, dict):
        reject_controls(arguments)
        if name == "image.budget" and isinstance(arguments.get("arguments"), dict):
            reject_controls(arguments["arguments"])
    try:
        studio = ImageStudio(connection=(base_url, token), timeout=timeout)
        if name in Studio.tools:
            return studio.call(name, arguments)
        schema = studio.schema(name)
        if schema.get("additionalProperties") is False and arguments.keys() - schema.get("properties", {}).keys():
            raise ImageClientError(f"{name} 当前目录不支持请求参数，未提交")
        if name in studio.direct:
            return studio._tool(name, arguments)
        return studio._tool("studio.invoke_tool", dict(name=name, arguments=arguments))
    except TransferError as exc:
        if name == "image.budget":
            raise BudgetQueryError("image.budget 询价失败，未提交生成或编辑请求。") from None
        if name == "image.wait" and str(exc) in ("tool_unavailable", "exact_tool_unavailable"):
            raise ImageClientError("image.wait not registered") from exc
        raise ImageClientError(f"{name} 调用失败，请核对原任务 ({exc})") from exc
    except (OSError, ValueError, TypeError, KeyError) as exc:
        if name == "image.budget":
            raise BudgetQueryError("image.budget 未收到有效报价，未提交生成或编辑请求。") from None
        raise ImageClientError(f"{name} 响应未确认，请按原任务恢复") from exc


def calculate_sha256(data: bytes) -> str:
    """计算二进制数据的 SHA-256 十六进制值。"""
    return hashlib.sha256(data).hexdigest()


def inspect_image_bytes(data: bytes) -> dict[str, Any]:
    """零依赖解析二进制图像头部，返回 mime_type、width 与 height。"""
    info: dict[str, Any] = {"mime_type": None, "width": None, "height": None}
    if len(data) >= 24 and data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        info["mime_type"] = "image/png"
        info["width"] = int.from_bytes(data[16:20], "big")
        info["height"] = int.from_bytes(data[20:24], "big")
        return info
    if len(data) >= 4 and data.startswith(b"\xff\xd8"):
        info["mime_type"] = "image/jpeg"
        idx = 2
        n = len(data)
        sof_markers = {
            0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
            0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF,
        }
        while idx + 4 <= n:
            if data[idx] != 0xFF:
                idx += 1
                continue
            while idx < n and data[idx] == 0xFF:
                idx += 1
            if idx >= n:
                break
            marker = data[idx]
            idx += 1
            if marker in (0xD8, 0xD9) or (0xD0 <= marker <= 0xD7):
                continue
            if idx + 2 > n:
                break
            seg_len = int.from_bytes(data[idx : idx + 2], "big")
            if seg_len < 2 or idx + seg_len > n:
                break
            if marker in sof_markers and idx + 7 <= n:
                info["height"] = int.from_bytes(data[idx + 3 : idx + 5], "big")
                info["width"] = int.from_bytes(data[idx + 5 : idx + 7], "big")
                break
            idx += seg_len
        return info
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        info["mime_type"] = "image/webp"
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            info["width"] = 1 + int.from_bytes(data[24:27], "little")
            info["height"] = 1 + int.from_bytes(data[27:30], "little")
        elif chunk == b"VP8 " and len(data) >= 30:
            info["width"] = int.from_bytes(data[26:28], "little") & 0x3FFF
            info["height"] = int.from_bytes(data[28:30], "little") & 0x3FFF
        elif chunk == b"VP8L" and len(data) >= 25:
            bits = int.from_bytes(data[21:25], "little")
            info["width"] = (bits & 0x3FFF) + 1
            info["height"] = ((bits >> 14) & 0x3FFF) + 1
        return info
    return info


def check_resolution_and_aspect_ratio(
    width: int | None,
    height: int | None,
    requested_aspect_ratio: str = "",
    requested_resolution: str = "",
) -> list[str]:
    """核对实际像素宽高与请求的画幅、分辨率档位是否一致，返回偏差告警列表。"""
    warnings: list[str] = []
    if not width or not height or width <= 0 or height <= 0:
        return warnings

    if requested_aspect_ratio and ":" in requested_aspect_ratio:
        try:
            rw_s, rh_s = requested_aspect_ratio.split(":", 1)
            target_ratio = float(rw_s) / float(rh_s)
            actual_ratio = float(width) / float(height)
            if abs(actual_ratio - target_ratio) / target_ratio > 0.03:
                warnings.append(
                    f"画幅偏差: 请求 aspect_ratio={requested_aspect_ratio}，实际返回 {width}x{height} "
                    f"(实际比例 {actual_ratio:.3f} vs 目标 {target_ratio:.3f})"
                )
        except (ValueError, ZeroDivisionError):
            pass

    res_norm = (requested_resolution or "").strip().lower()
    long_edge = max(width, height)
    min_2k_long_edge = 1254 if requested_aspect_ratio.strip() == "1:1" else 1600
    if res_norm == "2k" and long_edge < min_2k_long_edge:
        warnings.append(
            f"分辨率偏差: 请求 resolution=2k，实际长边仅 {long_edge}px ({width}x{height})，低于 2K 标准"
        )
    elif res_norm == "4k" and long_edge < 3000:
        warnings.append(
            f"分辨率偏差: 请求 resolution=4k，实际长边仅 {long_edge}px ({width}x{height})，低于 4K 标准"
        )
    return warnings


def cmd_stats(args: argparse.Namespace) -> int:
    """查询服务全局任务排队统计或 MCP 渠道能力。"""
    base_url, token = load_config()
    if is_mcp_endpoint(base_url):
        try:
            res = call_mcp_tool(base_url, token, "image.capabilities", {})
            print(json.dumps(res, indent=2, ensure_ascii=False))
            return 0
        except ImageClientError as e:
            print(f"[-] 获取 MCP 能力失败: {e}", file=sys.stderr)
            return 1

    raise ImageClientError("请使用 Studio MCP")


def cmd_list(args):
    base_url, token = load_config()
    params = {k: getattr(args, k) for k in ("project_id", "engine", "status", "limit") if getattr(args, k)}
    if "project_id" in params:
        validate_project_id(params["project_id"])
    result = call_mcp_tool(base_url, token, "image.list", params)
    print(json.dumps([{key: row.get(key) for key in ("task_id", "project_id", "status", "phase")}
                      for row in result.get("tasks", [])], ensure_ascii=False))
    return 0


def _is_wait_unsupported_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        needle in msg
        for needle in (
            "not registered",
            "unknown tool",
            "method not found",
            "-32601",
            "http 404",
            "tool not found",
        )
    )


def image_outputs(payload, project_id, task_id):
    """Verify the whole visible output list before publishing any candidate."""
    if (not isinstance(payload, dict) or payload.get("task_id") != task_id
            or payload.get("project_id", project_id) != project_id
            or payload.get("archive_required") or payload.get("can_recover")
            or payload.get("status") not in (None, "completed") and
            payload.get("error_code") != "partial_persistence"):
        raise ImageClientError(f"结果未归档或范围不符，请按原任务 {task_id} 恢复")
    slots = payload.get("outputs", [payload])
    if not isinstance(slots, list) or not slots or any(
            payload.get(k, len(slots)) != len(slots) for k in ("received_count", "available_count")):
        raise ImageClientError(f"候选回执不完整，请按原任务 {task_id} 恢复")
    outputs = []
    seen = set()
    for position, slot in enumerate(slots):
        if not isinstance(slot, dict) or slot.get("delivery") == "original_only":
            raise ImageClientError("候选尚未通过交付核验")
        index = slot.get("index", slot.get("output_index", position))
        if type(index) is not int or index < 0 or index in seen:
            raise ImageClientError("候选序号冲突")
        seen.add(index)
        try:
            info = artifact_reuse.receipt(dict(artifact_id=slot.get("artifact_id"),
                sha256=slot.get("sha256"), size=slot.get("size_bytes", slot.get("size"))))
            for source in (slot, payload) if position == 0 else (slot,):
                if "station_receipt" in source and artifact_reuse.receipt(source["station_receipt"]) != info:
                    raise ImageClientError("图片与 Station 固定回执不一致")
        except ValueError as exc:
            raise ImageClientError(f"缺少固定回执，请查询原任务 {task_id}") from exc
        if (slot.get("size", info["size"]) != info["size"]
                or slot.get("media_type", slot.get("mime", "image/png")) not in
                ("image/png", "image/jpeg", "image/webp")):
            raise ImageClientError("图片回执不一致")
        outputs.append(dict(index=index, **info))
    for field in ("artifact_id", "sha256", "size", "size_bytes"):
        if field in payload and payload[field] != outputs[0]["size" if field == "size_bytes" else field]:
            raise ImageClientError("主图与候选回执不一致")
    return outputs


def record_outputs(project_id, task_id, outputs):
    folder = Path(".tmp/image-receipts")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink() or not folder.resolve().is_relative_to(Path.cwd()):
        raise ImageClientError("回执目录不安全")
    for item in outputs:
        key = hashlib.sha256(json.dumps([project_id, task_id, item["index"]]).encode()).hexdigest()
        target = folder / (key + ".json")
        record = dict(project_id=project_id, task_id=task_id, **item)
        data = (json.dumps(record, sort_keys=True) + "\n").encode()
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            tmp = Path(stream.name)
            try:
                stream.write(data)
                stream.close()
                try:
                    if os.name == "nt":
                        os.rename(tmp, target)
                    else:
                        os.link(tmp, target)
                except FileExistsError:
                    if target.is_symlink() or target.read_bytes() != data:
                        raise ImageClientError("固定输出与已有回执冲突")
            finally:
                stream.close()
                tmp.unlink(missing_ok=True)
        print(json.dumps(dict(record, receipt_path=target.as_posix()), ensure_ascii=False))


def _merge_completed_status_and_result(base_url, token, task_id, status_res, project_id):
    if status_res.get("task_id") != task_id or status_res.get("project_id", project_id) != project_id:
        raise ImageClientError("任务身份或项目不匹配")
    result = status_res.get("result")
    if not isinstance(result, dict) or not result.get("outputs"):
        result = call_mcp_tool(base_url, token, "image.result", {"task_id": task_id}, timeout=30.0)
    if status_res.get("engine") == "muse":
        if (not project_id or status_res.get("project_id") != project_id or not isinstance(result, dict)
                or result.get("project_id") != project_id or result.get("engine", "muse") != "muse"):
            raise ImageClientError("Muse 结果渠道或项目不匹配")
    outputs = image_outputs(result, project_id, task_id)
    record_outputs(project_id, task_id, outputs)
    return dict(task_id=task_id, project_id=project_id, status=status_res["status"],
                artifact_id=outputs[0]["artifact_id"], outputs=outputs,
                duration_seconds=result.get("duration_seconds"),
                error_code=status_res.get("error_code") or result.get("error_code"))


def collect_files(base_url, token, record, output, revision, ratio="", resolution=""):
    if not output:
        return
    primary = Path(output)
    for n, receipt in enumerate(record["outputs"]):
        dest = primary if not n else primary.with_name(
            f"{primary.stem}.candidate-{receipt['index']}{primary.suffix}")
        download_artifact(base_url, token, receipt["artifact_id"], dest,
                          project_id=record["project_id"], revision_id=revision, expected=receipt,
                          requested_aspect_ratio=ratio, requested_resolution=resolution)


def poll_task_completion(
    base_url: str,
    token: str,
    task_id: str,
    project_id: str,
    timeout: float = 180.0,
    poll_interval: float = 2.0,
    use_long_poll: bool = True,
    expected_engine: str | None = None,
) -> dict[str, Any]:
    """等待单笔任务进入终态：MCP 模式下优先使用服务端 `image.wait` 长轮询，旧服务端自动回退 `image.status` 轮询。"""
    start_time = time.time()
    last_status = ""
    mcp_mode = is_mcp_endpoint(base_url)
    if not mcp_mode:
        raise ImageClientError("请使用 Studio MCP")
    can_use_wait = use_long_poll
    initial_engine = expected_engine

    while True:
        elapsed = time.time() - start_time
        remaining = timeout - elapsed
        if remaining <= 0:
            raise ImageClientError(f"任务 {task_id} 轮询超时 ({timeout:.0f}s)")

        if mcp_mode:
            status_res: dict[str, Any]
            if can_use_wait:
                wait_slice = min(90.0, max(5.0, remaining))
                try:
                    status_res = call_mcp_tool(
                        base_url,
                        token,
                        "image.wait",
                        {"task_id": task_id, "timeout_seconds": wait_slice},
                        timeout=wait_slice + 30.0,
                    )
                except ImageClientError as exc:
                    if _is_wait_unsupported_error(exc):
                        can_use_wait = False
                        status_res = call_mcp_tool(base_url, token, "image.status", {"task_id": task_id}, timeout=30.0)
                    else:
                        raise
            else:
                status_res = call_mcp_tool(base_url, token, "image.status", {"task_id": task_id}, timeout=30.0)

            engine = status_res.get("engine")
            if initial_engine is None:
                initial_engine = engine
            if engine == "muse" or initial_engine == "muse":
                if (engine != initial_engine or status_res.get("task_id") != task_id
                        or status_res.get("project_id") != project_id):
                    raise ImageClientError("Muse 任务、渠道或项目不匹配")
                if status_res.get("phase") in ("muse_acceptance_unknown", "muse_collection_failed"):
                    raise ImageClientError(f"请按原任务 {task_id} 恢复 ({status_res['phase']})，禁止重复下单")
            curr_status = status_res.get("status", "")
            if curr_status != last_status:
                last_status = curr_status
                print(f"[*] 任务状态: {curr_status} (已耗时 {time.time() - start_time:.1f}s)")

            if curr_status == "completed" or (
                    curr_status == "failed" and status_res.get("error_code") == "partial_persistence"):
                return _merge_completed_status_and_result(base_url, token, task_id, status_res, project_id)
            if curr_status in ("collection_failed", "submission_unknown", "archive_required"):
                raise ImageClientError(f"请按原任务 {task_id} 恢复，禁止重复下单")
            if curr_status in ("failed", "canceled"):
                err = status_res.get("error") or "未知错误"
                raise ImageClientError(f"任务已终结 ({curr_status}): {err}")
            if (
                status_res.get("needs_attention") is True
                or status_res.get("phase") == "submission_unknown"
                or status_res.get("error") == "submission_unknown"
            ):
                raise ImageClientError(
                    f"任务 {task_id} 处于未决状态 (phase={status_res.get('phase')}, error={status_res.get('error')})，"
                    "请勿更换幂等键重提，先按原任务对账恢复"
                )
            if can_use_wait:
                # 服务端已阻塞等待一个窗口，未终态时立即续等，无需额外本地 sleep
                continue
        time.sleep(poll_interval)


def fixed_image(ident):
    if not isinstance(ident, str) or not ident.startswith("vfa1_") or not PROJECT_ID_PATTERN.fullmatch(ident[5:]):
        raise ImageClientError("图片必须使用固定版本 artifact_id")
    return ident


def verify_images(base_url, token, project_id, ids):
    for ident in dict.fromkeys(filter(None, ids)):
        hit = call_mcp_tool(base_url, token, "artifact.lookup",
                            dict(project_id=project_id, artifact_id=fixed_image(ident)))
        try:
            info = artifact_reuse.receipt(hit)
            if (info["artifact_id"] != ident or hit.get("status") != "hit"
                    or set(hit) != set(info) | {"status", "mime"}
                    or hit["mime"] not in ("image/png", "image/jpeg", "image/webp")):
                raise ValueError()
        except (TypeError, ValueError) as exc:
            raise ImageClientError("项目内无法确认固定图片版本") from exc


def download_artifact(base_url, token, artifact_id, output_path, *, project_id, revision_id,
                      expected=None, expected_sha256="", requested_aspect_ratio="", requested_resolution=""):
    fixed_image(artifact_id)
    validate_project_id(project_id)
    if not revision_id:
        raise ImageClientError("缺少获权项目修订，请保留固定回执，取得修订后用 download 取件")
    validate_project_id(revision_id)

    image = {}
    declared_mime = None

    def read(name, args):
        nonlocal declared_mime
        data = call_mcp_tool(base_url, token, name, args)
        if (data.get("mime") not in ("image/png", "image/jpeg", "image/webp")
                or type(data.get("size")) is not int or not 0 < data["size"] <= 32 << 20
                or expected_sha256 and expected_sha256.lower() != data.get("sha256")):
            raise ImageClientError("图片版本回执不匹配")
        declared_mime = data["mime"]
        return data

    def validate(path):
        # Existing files also pass through here before a missing receipt is repaired.
        with path.open("rb") as stream:
            content = stream.read((32 << 20) + 1)
        if len(content) > 32 << 20:
            raise ImageClientError("图片超过取件大小限制")
        info = inspect_image_bytes(content)
        if info["mime_type"] != declared_mime or not info["width"] or not info["height"]:
            raise ImageClientError("图片格式与固定版本不符或缺少有效尺寸，请按原版本恢复")
        image.update(info)

    def get(target, stream, size):
        Studio(connection=(base_url, token)).get(target, stream, size)

    try:
        result = artifact_reuse.download(read, get, output_path, artifact_id, project_id=project_id,
                                         revision_id=revision_id, expected=expected, validate=validate)
        for warning in check_resolution_and_aspect_ratio(image["width"], image["height"],
                                                        requested_aspect_ratio, requested_resolution):
            print(f"[!] 规格偏差告警: {warning}", file=sys.stderr)
        print(json.dumps(result, default=str, ensure_ascii=False))
        return result["sha256"]
    except (OSError, ValueError, TransferError) as exc:
        raise ImageClientError("图片与 JSON 未完成核验，请按原版本恢复") from exc


def upload_artifact_file(base_url: str, token: str, project_id: str, file_path: Path,
                         timeout: float = 60.0, *, confirmed_sha256: str | None = None) -> dict[str, Any]:
    """Bind the original; only an authorized Station reservation may receive bytes."""
    validate_project_id(project_id)
    if not is_mcp_endpoint(base_url):
        raise ImageClientError("兼容 REST 不能核验中央版本，请使用 Studio MCP，未上传")
    if not 0 < file_path.stat().st_size <= IMAGE_MAX_BYTES:
        raise ImageClientError("图片大小须在 1 字节至 20 MiB 之间")
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp"}.get(file_path.suffix.lower())
    if not mime or inspect_image_bytes(file_path.read_bytes())["mime_type"] != mime:
        raise ImageClientError("图片格式与文件名不匹配")

    def call(name, params):
        return call_mcp_tool(base_url, token, name, params, timeout=timeout)

    def put(path, stream, size):
        Studio(connection=(base_url, token), timeout=timeout).put(path, stream, size)

    try:
        state = Path.home() / ".cache" / "verdantflare" / "image-imports"
        info = artifact_reuse.resolve(call, project_id, path=file_path, mime=mime, put=put, confirmed_sha256=confirmed_sha256,
            write_id=lambda sha: artifact_reuse.import_write_id(state, project_id, sha, mime))
        return info
    except (ValueError, OSError, TransferError) as exc:
        raise ImageClientError("图片引用未确认，恢复原请求后再试") from exc


def submit_rate_content(
    base_url: str,
    token: str,
    version_id: str,
    project_id: str,
    rating: str,
    reason: str,
    rubric_version: str = "rubric v1.0",
) -> dict[str, Any]:
    """调用 `image.rate_content` 提交生成后内容分级评估。"""
    args_dict: dict[str, Any] = {
        "version_id": version_id,
        "rating": rating,
        "reason": reason,
        "rubric_version": rubric_version,
    }
    if project_id:
        args_dict["project_id"] = validate_project_id(project_id)
    return call_mcp_tool(base_url, token, "image.rate_content", args_dict, timeout=30.0)


def cmd_rate(args: argparse.Namespace) -> int:
    """独立子命令：提交内容分级评估。"""
    base_url, token = load_config()
    try:
        res = submit_rate_content(
            base_url=base_url,
            token=token,
            version_id=args.version_id,
            project_id=args.project_id or "",
            rating=args.rating,
            reason=args.reason,
            rubric_version=args.rubric_version,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    except ImageClientError as e:
        print(f"[-] 内容分级提交失败: {e}", file=sys.stderr)
        return 1


_APIMART_MODELS = {"midjourney-v9", "midjourney-v8.2", "midjourney-niji-8"}
_INLINE_MJ_STYLE_RAW = re.compile(r"(?:^|\s)--style\s+raw(?=\s|$)", re.IGNORECASE)
_INLINE_MJ_RAW = re.compile(r"(?:^|\s)--raw(?=\s|$)", re.IGNORECASE)
_INLINE_MJ_HD = re.compile(r"(?:^|\s)--hd(?=\s|$)", re.IGNORECASE)
_INLINE_MJ_THINKING = re.compile(r"(?:^|\s)--thinking(?=\s|$)", re.IGNORECASE)
_MJ_QUEUE_FLAG = re.compile(r"(?<!\S)--(?:fast|relax(?:ed)?|turbo|speed)(?=\s|=|$)", re.IGNORECASE)


def _normalize_mj_prompt_and_flags(
    prompt: str,
    resolved_model: str,
    raw_flag: bool,
    hd_flag: bool,
    thinking_flag: bool = False,
) -> tuple[str, bool, bool, bool]:
    """剥离 Midjourney prompt 内联的 --style raw / --raw / --hd / --thinking 并归一化为布尔字段。"""
    cleaned = prompt
    if _MJ_QUEUE_FLAG.search(cleaned):
        raise ImageClientError("Midjourney 速度由 Studio 配置，请移除提示词中的速度参数")
    effective_raw = bool(raw_flag)
    effective_hd = bool(hd_flag)
    effective_thinking = bool(thinking_flag)
    if resolved_model in ("midjourney-v9", "midjourney-v8.2") and _INLINE_MJ_STYLE_RAW.search(cleaned):
        cleaned = _INLINE_MJ_STYLE_RAW.sub(" ", cleaned)
        effective_raw = True
    if _INLINE_MJ_RAW.search(cleaned):
        cleaned = _INLINE_MJ_RAW.sub(" ", cleaned)
        effective_raw = True
    if _INLINE_MJ_HD.search(cleaned):
        cleaned = _INLINE_MJ_HD.sub(" ", cleaned)
        effective_hd = True
    if _INLINE_MJ_THINKING.search(cleaned):
        cleaned = _INLINE_MJ_THINKING.sub(" ", cleaned)
        effective_thinking = True
    if effective_thinking and resolved_model != "midjourney-v9":
        raise ImageClientError("Midjourney --thinking 推理模式仅支持 midjourney-v9")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned, effective_raw, effective_hd, effective_thinking

_GOOGLE_MODELS = {"google-flow": "nano3", "gemini": "gemini-nano-banana-3"}


def google_selection(engine, model):
    """Resolve the requested Google route before any media upload."""
    key = model.lower()
    if key.startswith(("nano", "gemini-")):
        engine = engine or ("google-flow" if key == "nano3" else "gemini")
        if engine not in _GOOGLE_MODELS:
            raise ImageClientError("Google model and channel do not match")
    if engine in _GOOGLE_MODELS:
        expected = _GOOGLE_MODELS[engine]
        if key not in ("", "nano-banana-3", "nano banana 3", expected):
            raise ImageClientError("请选择 Nano Banana 3，当前渠道模型编码为 " + expected)
        return engine, expected
    return engine, model


def prepare_selection(args, base_url, token, project_id, engine, model):
    mode = getattr(args, "select", None)
    mask_id = getattr(args, "mask_artifact_id", None)
    custom = getattr(args, "mask_file", None)
    if any(v is not None and not v.strip() for v in (mask_id, custom)):
        raise ImageClientError("遮罩参数不能为空")
    if not (mode or mask_id or custom):
        if any(getattr(args, k, None) is not None for k in ("face_index", "face_model", "mask_output")):
            raise ImageClientError("请先指定 --select 或 --mask-file")
        return None
    if engine != "midjourney" or model != "midjourney-v8.2" or not is_mcp_endpoint(base_url):
        raise ImageClientError("选区参考编辑仅支持会员渠道 V8.2 Edit Model")
    source_id = getattr(args, "source_artifact_id", None)
    local = getattr(args, "image", None)
    refs = (getattr(args, "ref_images", None) or []) + (getattr(args, "ref_artifact_ids", None) or [])
    if bool(source_id) == bool(local) or len(refs) != 1 or source_id and source_id in refs:
        raise ImageClientError("需要唯一底图及一张独立参考图")
    if not mode and (args.face_index is not None or args.face_model):
        raise ImageClientError("只有自动选区允许指定人脸序号或模型")
    caps = call_mcp_tool(base_url, token, "image.capabilities", {})
    states = [m.get("reference_selection") for e in caps.get("engines", [])
              if e.get("engine") == "midjourney" for m in e.get("model_catalog", [])
              if m.get("model_id") == model]
    if len(states) != 1 or states[0] not in ("enabled", "validation_only"):
        raise ImageClientError("会员渠道未开放选区参考编辑，未上传图片或提交任务")
    if mask_id:
        if mask_id in [source_id, *refs] or args.mask_output:
            raise ImageClientError("遮罩必须独立，已有遮罩 ID 不支持 --mask-output")
        return mask_id
    try:
        from mj_selection import build
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(local) if local else Path(tmp) / "source.png"
            if not local:
                download_artifact(base_url, token, source_id, source, project_id=project_id,
                                  revision_id=getattr(args, "revision_id", None))
            dest = Path(args.mask_output) if args.mask_output else Path(tmp) / "selection.png"
            build(source, dest, mode, args.face_model or os.getenv("VF_FACE_LANDMARKER_MODEL"),
                  args.face_index, custom)
            result = upload_artifact_file(base_url=base_url, token=token, project_id=project_id, file_path=dest)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        raise ImageClientError(f"无法准备选区: {exc}") from exc
    aid = fixed_image(result.get("artifact_id"))
    if not aid:
        raise ImageClientError("遮罩导入未返回 Artifact ID")
    print(f"[+] 选区遮罩 {aid}")
    return aid


def _muse_image_request(args):
    values = _muse_quote_arguments(vars(args))
    prompt, key = values.get("prompt"), values.get("idempotency_key")
    if (not isinstance(prompt, str) or not prompt.strip() or "\x00" in prompt
            or not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.:-]{0,127}", key)):
        raise ImageClientError("Muse 需要提示词和稳定的幂等键，未提交")
    if (any(values.get(k) for k in ("image", "ref_images", "resolution", "upscale", "sref", "cref",
            "personalize", "negative_prompt", "raw", "hd", "thinking", "quality", "channel_account_id",
            "session_id", "continue_from_task_id", "session_mode", "allow_multi_image", "edit_add",
            "select", "mask_file", "mask_artifact_id", "face_model", "mask_output"))
            or any(values.get(k) is not None for k in ("stylize", "chaos", "weird", "seed", "sw", "cw",
                                                      "upscale_index", "face_index"))
            or args.background != "auto"):
        raise ImageClientError("Muse 仅支持文本、固定底图和参考图，未提交")
    data = dict(engine="muse", model="muse-image-2", project_id=validate_project_id(args.project_id),
                prompt=prompt.strip(), aspect_ratio=args.aspect_ratio)
    if args.source_artifact_id:
        data["source_artifact_id"] = fixed_image(args.source_artifact_id)
    if args.ref_artifact_ids:
        data["reference_artifact_ids"] = [fixed_image(x) for x in args.ref_artifact_ids]
    return ("image.edit" if args.source_artifact_id else "image.create"), data, key


def _check_muse_image_capability(caps, operation, data):
    def rows(value):
        return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []

    engines = [e for e in rows(caps.get("engines")) if e.get("engine") == "muse"]
    if len(engines) != 1 or engines[0].get("enabled") is not True:
        raise ImageClientError("Muse 图片渠道未开放，未提交")
    engine = engines[0]
    models = [m for m in rows(engine.get("model_catalog")) if m.get("model_id") == data["model"]]
    if len(models) != 1 or models[0].get("available") is not True:
        raise ImageClientError("Muse 图片型号不可用，未提交")
    model = models[0]
    ops, ratios = model.get("operations"), engine.get("aspect_ratios")
    refs, limit = data.get("reference_artifact_ids"), engine.get("max_reference_images")
    if (not isinstance(ops, list) or operation not in ops or not isinstance(ratios, list)
            or data["aspect_ratio"] not in ratios
            or (refs and (type(limit) is not int or len(refs) > limit))
            or any(x.get("execution_state", "enabled") != "enabled" or x.get("can_submit", True) is not True
                   for x in (engine, model))):
        raise ImageClientError("Muse 未开放本次操作或规格，未提交")


def _muse_image_task(reply, project, expected=None):
    task = reply.get("task_id") if isinstance(reply, dict) else None
    if (not isinstance(task, str) or not re.fullmatch(r"imgtask-[0-9a-f]{16}", task)
            or (expected is not None and task != expected) or reply.get("engine") != "muse"
            or reply.get("project_id") != project or reply.get("status") not in
            ("queued", "running", "completed", "failed", "canceled")):
        raise ImageClientError("Muse 图片任务未确认，请按原键核查，禁止重复提交")
    return task


def _pin_muse_image_task(path, temporary, fingerprint, task):
    # Lock a stable sibling. Locking the receipt itself would lose exclusion
    # when the first writer atomically replaces the pending file.
    lock = path.with_suffix(".lock")
    if lock.is_symlink():
        raise ImageClientError("Muse 回执锁路径不安全")
    with lock.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        if path.is_symlink():
            raise ImageClientError("Muse 回执路径不安全")
        current = json.loads(path.read_bytes())
        if (not isinstance(current, dict) or current.get("digest") != fingerprint
                or "task" not in current or current["task"] not in (None, task)):
            raise ImageClientError("Muse 图片原单已变化，禁止覆盖")
        if current["task"] is None:
            os.replace(temporary, path)


def _generate_muse(args):
    tool, data, key = _muse_image_request(args)
    base, token = load_config()
    if not is_mcp_endpoint(base):
        raise ImageClientError("请使用 Studio MCP")
    project = data["project_id"]
    query = dict(project_id=project, idempotency_key=key)
    folder = Path.home() / ".cache" / "verdantflare" / "muse-image"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if folder.is_symlink():
        raise ImageClientError("Muse 回执目录不安全")

    def digest(value):
        return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()

    path = folder / (digest(query) + ".json")
    fingerprint = digest([tool, data, key])

    def save(task=None):
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
            temporary = Path(out.name)
            out.write(json.dumps(dict(digest=fingerprint, task=task)).encode())
            out.flush()
            os.fsync(out.fileno())
        try:
            if task is None:
                os.link(temporary, path)
            else:
                _pin_muse_image_task(path, temporary, fingerprint, task)
        finally:
            temporary.unlink(missing_ok=True)

    try:
        if path.is_symlink():
            raise ImageClientError("Muse 回执路径不安全")
        if path.exists():
            old = json.loads(path.read_text(encoding="ascii"))
            if not isinstance(old, dict) or old.get("digest") != fingerprint:
                raise ImageClientError("Muse 原键已用于其他参数，禁止重发")
            found = call_mcp_tool(base, token, "image.status", query)
            task = found.get("task_id")
            if (not isinstance(task, str) or not re.fullmatch(r"imgtask-[0-9a-f]{16}", task)
                    or any(found.get(k) != val for k, val in query.items()) or old.get("task") not in (None, task)):
                raise ImageClientError("Muse 原键查单不匹配")
            reply = call_mcp_tool(base, token, "image.status", dict(task_id=task))
            _muse_image_task(reply, project, task)
            if old.get("task") is None:
                save(task)
        else:
            action = "edit" if tool == "image.edit" else "generate"
            caps = call_mcp_tool(base, token, "image.capabilities", {})
            _check_muse_image_capability(caps, "image." + action, data)
            verify_images(base, token, project, [args.source_artifact_id, *args.ref_artifact_ids])
            quote = call_mcp_tool(base, token, "image.budget", dict(tool=tool, arguments=data))
            if not valid_budget_reply(quote, tool):
                raise ImageClientError("Image 报价无效，未提交")
            _check_muse_quote(data, quote)
            if quote["status"] != "free":
                points = quote["points"] if quote["points"] is not None else "未知"
                raise ImageClientError(f"Muse Image 报价 {quote['status']}，积分 {points}，未提交")
            if quote["basis"].get("action") != action:
                raise ImageClientError("Muse 报价操作不符，未提交")
            save()
            reply = call_mcp_tool(base, token, tool, dict(data, idempotency_key=key))
            task = _muse_image_task(reply, project)
            save(task)
    except (OSError, ValueError) as exc:
        raise ImageClientError("无法确认 Muse 图片记录，请用原键核查") from exc
    print(f"Muse Image 任务 {task}，状态 {reply['status']}")
    return _receive_image(args, base, token, project, task, muse=True)


def cmd_generate(args: argparse.Namespace) -> int:
    """提交 Studio Image MCP 任务。"""
    reject_controls(vars(args))
    if _personal_muse(vars(args)):
        return _generate_muse(args)
    base_url, token = load_config()
    if not is_mcp_endpoint(base_url):
        raise ImageClientError("请使用 Studio MCP，禁止旧接口传输图片")
    if getattr(args, "cref", "") or any(not re.fullmatch(r"[0-9]+|random", code, re.I)
                                        for code in (getattr(args, "sref", "") or "").split()):
        raise ImageClientError("不接受 URL 参考，只支持数字风格码或 random")
    if getattr(args, "source_artifact_id", "") and getattr(args, "image", ""):
        raise ImageClientError("底图只能指定文件或固定 ID 之一")
    prompt = args.prompt.strip()
    if not prompt:
        print("[-] 错误: --prompt 不能为空", file=sys.stderr)
        return 1

    raw_engine = getattr(args, "engine", None)
    raw_model = (getattr(args, "model", "") or "").strip()
    engine, args.model = google_selection((raw_engine or "").lower(), raw_model)
    if not engine:
        engine = "apimart" if raw_model.lower() in _APIMART_MODELS else "codex"
    if engine == "google-flow":
        if args.aspect_ratio not in ("16:9", "9:16", "1:1"):
            raise ImageClientError("Google Flow model or aspect ratio unsupported")
        if (len(getattr(args, "ref_images", None) or []) + int(bool(getattr(args, "image", None)
                or getattr(args, "source_artifact_id", None)))) > 3:
            raise ImageClientError("Google Flow supports at most three reference images")
        if args.resolution or args.quality or getattr(args, "background", "auto") != "auto":
            raise ImageClientError("Google Flow selects output resolution and quality")
        if getattr(args, "upscale", None) and args.upscale.lower() not in ("2k", "4k"):
            raise ImageClientError("Google Flow image upscale only supports 2k or 4k")
    else:
        args.resolution = args.resolution or "2k"
    project_id = validate_project_id(args.project_id)
    idempotency_key = args.idempotency_key or f"cli-{int(time.time() * 1000)}-{os.urandom(3).hex()}"
    has_mj_edit_refs = bool(
        getattr(args, "image", None)
        or getattr(args, "source_artifact_id", None)
        or (engine == "apimart" and (getattr(args, "ref_images", None) or getattr(args, "ref_artifact_ids", None)))
    )
    mj_default_model = "midjourney-v8.2" if (engine == "apimart" or has_mj_edit_refs) else "midjourney-v9"
    resolved_model = args.model or ("gpt-image-2.6-sunburst" if engine == "codex" else "nano3" if engine == "google-flow" else mj_default_model if engine in ("apimart", "midjourney") else "gemini-nano-banana-3")
    if engine in ("apimart", "midjourney") and has_mj_edit_refs and resolved_model == "midjourney-v9":
        raise ImageClientError(
            "Midjourney V9 首发暂不支持原生 V9 Edit 模型（官方对 V9 图编辑底层回退 V8.2 Edit Model）；图生图/多图 Edit 请指定 --model midjourney-v8.2（或省略 --model 自动走 midjourney-v8.2）"
        )

    effective_raw = bool(getattr(args, "raw", False))
    effective_hd = bool(getattr(args, "hd", False))
    effective_thinking = bool(getattr(args, "thinking", False))
    if engine in ("apimart", "midjourney"):
        prompt, effective_raw, effective_hd, effective_thinking = _normalize_mj_prompt_and_flags(
            prompt,
            resolved_model,
            effective_raw,
            effective_hd,
            effective_thinking,
        )
        if not prompt:
            print("[-] 错误: 剥离 Midjourney 内联标记后 --prompt 不能为空", file=sys.stderr)
            return 1

    target_quality = getattr(args, "quality", "high") or "high"
    background = getattr(args, "background", "auto") or "auto"

    if getattr(args, "edit_add", False) and (engine != "midjourney" or resolved_model != "midjourney-v8.2"
                                          or not has_mj_edit_refs or not is_mcp_endpoint(base_url)):
        raise ImageClientError("Add 需要会员渠道 V8.2 和底图")
    for field in ("source_artifact_id", "mask_artifact_id"):
        ident = getattr(args, field, None)
        if ident:
            setattr(args, field, fixed_image(ident))
    args.ref_artifact_ids = [fixed_image(ref)
                             for ref in getattr(args, "ref_artifact_ids", None) or []]
    verify_images(base_url, token, project_id, [getattr(args, "source_artifact_id", None),
                  getattr(args, "mask_artifact_id", None), *args.ref_artifact_ids])
    selection = prepare_selection(args, base_url, token, project_id, engine, resolved_model)
    source_artifact_id = getattr(args, "source_artifact_id", "") or ""
    if getattr(args, "image", None):
        img_path = Path(args.image).resolve()
        if not img_path.is_file():
            print(f"[-] 错误: 参考底图不存在: {img_path}", file=sys.stderr)
            return 1
        print(f"[*] 正在将本地参考图交给 Artifact 核验: {img_path.name}...")
        try:
            upload_res = upload_artifact_file(
                base_url=base_url,
                token=token,
                project_id=project_id,
                file_path=img_path,
            )
        except ImageClientError as e:
            print(f"[-] 上传参考底图失败: {e}", file=sys.stderr)
            return 1

        source_artifact_id = fixed_image(upload_res.get("artifact_id"))
        if not source_artifact_id:
            print(f"[-] 上传响应中未包含有效的 artifact_id: {upload_res}", file=sys.stderr)
            return 1
        print(
            f"[+] 本地主参考图已通过 MCP 登记为受控 Artifact: {source_artifact_id} (SHA-256: {upload_res.get('sha256', '')[:16]}...)"
        )

    ref_artifact_ids: list[str] = []
    for preset_rid in getattr(args, "ref_artifact_ids", None) or []:
        rid_clean = str(preset_rid).strip()
        if rid_clean and rid_clean != source_artifact_id and rid_clean not in ref_artifact_ids:
            ref_artifact_ids.append(rid_clean)
    if getattr(args, "ref_images", None):
        for ref_img_str in args.ref_images:
            r_path = Path(ref_img_str).resolve()
            if not r_path.is_file():
                print(f"[-] 错误: 附加参考底图不存在: {r_path}", file=sys.stderr)
                return 1
            print(f"[*] 正在将附加参考图交给 Artifact 核验: {r_path.name}...")
            try:
                upload_res = upload_artifact_file(
                    base_url=base_url,
                    token=token,
                    project_id=project_id,
                    file_path=r_path,
                )
            except ImageClientError as e:
                print(f"[-] 上传附加参考图失败: {e}", file=sys.stderr)
                return 1
            rid = fixed_image(upload_res.get("artifact_id"))
            if rid and rid != source_artifact_id and rid not in ref_artifact_ids:
                ref_artifact_ids.append(rid)
                print(f"[+] 附加参考图已登记为受控 Artifact: {rid}")

    if engine in ("apimart", "midjourney"):
        if engine == "apimart" and not source_artifact_id and ref_artifact_ids:
            source_artifact_id, ref_artifact_ids = ref_artifact_ids[0], ref_artifact_ids[1:]
        total_mj_refs = int(bool(source_artifact_id)) + len(ref_artifact_ids)
        if total_mj_refs > 4:
            raise ImageClientError("Midjourney Edit 最多支持 4 张参考图（主图 + 附加参考图合计不超过 4 张）")

    tool_name = "image.edit" if source_artifact_id else "image.create"
    mcp_args: dict[str, Any] = {
        "project_id": project_id,
        "idempotency_key": idempotency_key,
        "prompt": prompt,
        "engine": engine,
        "model": resolved_model,
        "aspect_ratio": args.aspect_ratio,
        "resolution": args.resolution,
        "quality": target_quality,
        "background": background,
    }
    if source_artifact_id:
        mcp_args["source_artifact_id"] = source_artifact_id
    if ref_artifact_ids:
        mcp_args["reference_artifact_ids"] = ref_artifact_ids
    if engine in ("apimart", "midjourney"):
        for key in ("quality", "resolution", "background"):
            mcp_args.pop(key, None)
        if getattr(args, "upscale", None):
            mcp_args["upscale"] = args.upscale.lower()
        for attr, key in (
            ("stylize", "stylize"),
            ("chaos", "chaos"),
            ("weird", "weird"),
            ("seed", "seed"),
            ("sref", "sref"),
            ("sw", "sw"),
            ("cw", "cw"),
            ("personalize", "personalize"),
            ("negative_prompt", "negative_prompt"),
            ("upscale_index", "upscale_index"),
        ):
            val = getattr(args, attr, None)
            if val is not None and val != "":
                mcp_args[key] = val
        if effective_raw:
            mcp_args["raw"] = True
        if effective_hd:
            mcp_args["hd"] = True
        if effective_thinking:
            mcp_args["thinking"] = True
    if engine == "google-flow":
        for key in ("quality", "resolution"):
            mcp_args.pop(key)
        if getattr(args, "upscale", None):
            mcp_args["upscale"] = args.upscale.lower()
    if getattr(args, "channel_account_id", ""):
        mcp_args["channel_account_id"] = args.channel_account_id
    if getattr(args, "session_id", ""):
        mcp_args["session_id"] = args.session_id.strip()
    if getattr(args, "continue_from_task_id", ""):
        mcp_args["continue_from_task_id"] = args.continue_from_task_id.strip()
    if getattr(args, "session_mode", None):
        mcp_args["session_mode"] = args.session_mode
    if getattr(args, "allow_multi_image", False):
        mcp_args["allow_multi_image"] = True

    if getattr(args, "edit_add", False):
        if len(ref_artifact_ids) != 1:
            raise ImageClientError("Add 需要一张独立参考图")
        mcp_args["edit_add"] = True
        mcp_args.pop("aspect_ratio", None)
    if selection:
        if len(ref_artifact_ids) != 1 or selection in [source_artifact_id, *ref_artifact_ids]:
            raise ImageClientError("选区、底图和身份参考必须是三个独立输入")
        tool_name = "image.inpaint"
        mcp_args.pop("aspect_ratio", None)
        mcp_args["mask_artifact_id"] = selection
        extra = set(mcp_args) - {"engine", "model", "project_id", "idempotency_key", "prompt",
                                 "source_artifact_id", "mask_artifact_id", "reference_artifact_ids",
                                 "channel_account_id"}
        if extra:
            raise ImageClientError(f"选区编辑不支持参数 {sorted(extra)}")
    print(
        f"[*] 提交 MCP 生图请求 -> {base_url} [{tool_name}] (engine={engine}, model={resolved_model}, ratio={args.aspect_ratio}, res={args.resolution})"
    )
    try:
        res = call_mcp_tool(base_url, token, tool_name, mcp_args, timeout=60.0)
    except ImageClientError as e:
        print(f"[-] 提交失败: {e}", file=sys.stderr)
        return 1

    task_id = res.get("task_id")
    if not isinstance(task_id, str) or not task_id or res.get("project_id", project_id) != project_id:
        raise ImageClientError("提交回执未确认，请按原幂等键核对，不要重新生成")
    initial_status = res.get("status")
    print(f"[+] 任务已成功提交! Task ID: {task_id}, 初始状态: {initial_status}")

    return _receive_image(args, base_url, token, project_id, task_id)


def _receive_image(args, base_url, token, project_id, task_id, *, muse=False):
    should_wait = args.wait or bool(args.output)
    if not should_wait:
        print(f"[*] 可使用以下命令查询状态:")
        print(f"    python3 {sys.argv[0]} status {task_id}")
        return 0

    print(f"[*] 正在等待任务完成 (超时时间: {args.timeout}s)...")
    try:
        task_record = poll_task_completion(
            base_url=base_url,
            token=token,
            task_id=task_id,
            project_id=project_id,
            timeout=args.timeout,
            **({"expected_engine": "muse"} if muse else {}),
        )
    except ImageClientError as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1

    partial = task_record.get("error_code") == "partial_persistence"
    if partial:
        print(f"[!] 任务 {task_id} 部分保存失败，正在收取可用图片。", file=sys.stderr)
    else:
        print(f"[+] 任务生成完成! 实际耗时: {task_record.get('duration_seconds') or 0:.2f}s")
    artifact_id = task_record["artifact_id"]
    received_ids = [item["artifact_id"] for item in task_record["outputs"]]
    args.receipts = task_record["outputs"]
    collect_files(base_url, token, task_record, args.output, getattr(args, "revision_id", None),
                  args.aspect_ratio, args.resolution)

    if getattr(args, "allow_multi_image", False):
        print(f"[+] 收到 {len(received_ids)} 张")

    if getattr(args, "rate_rating", None) and (artifact_id or task_id):
        if len(received_ids) > 1:
            print("[!] 请逐张查看图片，再使用 rate --version-id <artifact_id> 分别提交分级。", file=sys.stderr)
            return 1
        target_vid = task_id
        reason_str = getattr(args, "rate_reason", "") or "未触发 18+ 类别（S1-S4、V1），符合全年龄标准"
        try:
            rate_res = submit_rate_content(
                base_url=base_url,
                token=token,
                version_id=target_vid,
                project_id=project_id,
                rating=args.rate_rating,
                reason=reason_str,
            )
            print(f"[+] 已完成内容分级评估提交 (K09): version_id={target_vid}, rating={args.rate_rating}, res={rate_res}")
        except ImageClientError as e:
            print(f"[-] 内容分级评估提交失败: {e}", file=sys.stderr)
            return 1

    return 1 if partial else 0


def cmd_status(args: argparse.Namespace) -> int:
    """查询单笔任务状态。"""
    base_url, token = load_config()
    task_id = args.task_id
    state = call_mcp_tool(base_url, token, "image.status", {"task_id": task_id})
    if state.get("task_id") != task_id:
        raise ImageClientError("任务号不匹配")
    if state.get("status") == "completed":
        project = validate_project_id(getattr(args, "project_id", None) or state.get("project_id"))
        state = _merge_completed_status_and_result(base_url, token, task_id, state, project)
    print(json.dumps({key: state.get(key) for key in ("task_id", "status", "phase", "outputs")},
                     ensure_ascii=False))
    return 0


def _build_batch_item_args(defaults: argparse.Namespace, item: dict[str, Any], index: int) -> argparse.Namespace:
    reject_controls(item)
    out_path = item.get("output") or ""
    if not out_path and getattr(defaults, "output_dir", ""):
        out_dir = Path(defaults.output_dir)
        name = item.get("filename") or f"batch_{index + 1:02d}.png"
        out_path = str(out_dir / name)
    return argparse.Namespace(
        prompt=item.get("prompt", ""),
        engine=item.get("engine", getattr(defaults, "engine", None)),
        model=item.get("model", getattr(defaults, "model", "")),
        aspect_ratio=item.get("aspect_ratio", getattr(defaults, "aspect_ratio", "16:9")),
        resolution=item.get("resolution", getattr(defaults, "resolution", None)),
        upscale=item.get("upscale", getattr(defaults, "upscale", None)),
        stylize=item.get("stylize", getattr(defaults, "stylize", None)),
        chaos=item.get("chaos", getattr(defaults, "chaos", None)),
        weird=item.get("weird", getattr(defaults, "weird", None)),
        seed=item.get("seed", getattr(defaults, "seed", None)),
        sref=item.get("sref", getattr(defaults, "sref", "")),
        sw=item.get("sw", getattr(defaults, "sw", None)),
        cref=item.get("cref", getattr(defaults, "cref", "")),
        cw=item.get("cw", getattr(defaults, "cw", None)),
        personalize=item.get("personalize", getattr(defaults, "personalize", "")),
        negative_prompt=item.get("negative_prompt", getattr(defaults, "negative_prompt", "")),
        raw=bool(item.get("raw", getattr(defaults, "raw", False))),
        hd=bool(item.get("hd", getattr(defaults, "hd", False))),
        thinking=bool(item.get("thinking", getattr(defaults, "thinking", False))),
        upscale_index=item.get("upscale_index", getattr(defaults, "upscale_index", None)),
        quality=item.get("quality", getattr(defaults, "quality", None)),
        background=item.get("background", getattr(defaults, "background", "auto")),
        project_id=item.get("project_id", defaults.project_id),
        idempotency_key=item.get("idempotency_key", ""),
        channel_account_id=item.get("channel_account_id", getattr(defaults, "channel_account_id", "")),
        wait=True,
        timeout=float(item.get("timeout", defaults.timeout)),
        image=item.get("image", getattr(defaults, "image", "")),
        source_artifact_id=item.get("source_artifact_id", getattr(defaults, "source_artifact_id", "")),
        ref_artifact_ids=list(
            item.get(
                "ref_artifact_ids",
                item.get("reference_artifact_ids", getattr(defaults, "ref_artifact_ids", []) or []),
            )
        ),
        ref_images=list(item.get("ref_images", getattr(defaults, "ref_images", []) or [])),
        output=out_path,
        revision_id=item.get("revision_id", getattr(defaults, "revision_id", None)),
        mask_artifact_id=item.get("mask_artifact_id"),
        mask_file=item.get("mask_file"),
        mask_output=None, face_index=None, face_model=None,
        rate_rating=item.get("rate_rating", getattr(defaults, "rate_rating", None)),
        rate_reason=item.get("rate_reason", getattr(defaults, "rate_reason", "")),
    )


def cmd_generate_batch(args: argparse.Namespace) -> int:
    """并发提交多笔生图任务并并行等待下载，降低多候选总等待时长。"""
    reject_controls(vars(args))
    if _personal_muse(vars(args)):
        raise ImageClientError("Muse Image 2 目前仅支持报价，未提交生成请求")
    items: list[dict[str, Any]] = []
    if getattr(args, "manifest", ""):
        manifest_path = Path(args.manifest).resolve()
        if not manifest_path.is_file():
            print(f"[-] 错误: 批量清单文件不存在: {manifest_path}", file=sys.stderr)
            return 1
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            reject_controls(raw)
        if isinstance(raw, dict) and isinstance(raw.get("tasks"), list):
            items = raw["tasks"]
        elif isinstance(raw, list):
            items = raw
        else:
            print("[-] 错误: 清单 JSON 必须是任务对象数组或包含 tasks 数组的对象", file=sys.stderr)
            return 1
    elif getattr(args, "prompts", None):
        items = [{"prompt": p} for p in args.prompts]

    for item in items or []:
        if isinstance(item, dict):
            reject_controls(item)
            if _personal_muse(item):
                raise ImageClientError("Muse Image 2 目前仅支持报价，未提交批量请求")
    if not items:
        print("[-] 错误: 请通过 --manifest 或至少一个 --prompt 提供批量任务", file=sys.stderr)
        return 1

    max_workers = max(1, min(int(getattr(args, "concurrency", 4) or 4), len(items)))
    wall_start = time.time()
    print(f"[*] 启动批量并发出图: 共 {len(items)} 笔任务，并发度 {max_workers}")

    results: list[dict[str, Any]] = [{} for _ in range(len(items))]

    def _run_one(idx: int, item: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        item_args = _build_batch_item_args(args, item, idx)
        t0 = time.time()
        rc = cmd_generate(item_args)
        return idx, {
            "index": idx,
            "ok": rc == 0,
            "output": item_args.output if rc == 0 else None,
            "receipts": getattr(item_args, "receipts", []),
            "idempotency_key": item_args.idempotency_key,
            "wall_seconds": round(time.time() - t0, 2),
        }

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(_run_one, idx, item) for idx, item in enumerate(items)]
        for fut in as_completed(futures):
            idx, rec = fut.result()
            results[idx] = rec

    ok_count = sum(1 for r in results if r.get("ok"))
    wall_total = round(time.time() - wall_start, 2)
    summary = {
        "total": len(items),
        "succeeded": ok_count,
        "failed": len(items) - ok_count,
        "wall_seconds": wall_total,
        "items": results,
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0 if ok_count == len(items) else 1


def cmd_generate_set(args: argparse.Namespace) -> int:
    """在同一 ChatGPT 会话上下文中顺序生成一组风格与身份连贯的图片（image.create_set）。"""
    reject_controls(vars(args))
    if _personal_muse(vars(args)):
        raise ImageClientError("Muse Image 2 目前仅支持报价，未提交生成请求")
    base_url, token = load_config()
    if not is_mcp_endpoint(base_url):
        print("[-] 错误: generate-set 需要 Studio MCP 端点 (/mcp)", file=sys.stderr)
        return 1
    project_id = validate_project_id(args.project_id)
    prompts = [p.strip() for p in (getattr(args, "prompts", None) or []) if isinstance(p, str) and p.strip()]
    if getattr(args, "manifest", ""):
        manifest_path = Path(args.manifest).resolve()
        if not manifest_path.is_file():
            print(f"[-] 错误: manifest 文件不存在: {manifest_path}", file=sys.stderr)
            return 1
        raw_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        entries = raw_manifest.get("prompts") if isinstance(raw_manifest, dict) else raw_manifest
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, str) and entry.strip():
                    prompts.append(entry.strip())
                elif isinstance(entry, dict) and isinstance(entry.get("prompt"), str) and entry["prompt"].strip():
                    prompts.append(entry["prompt"].strip())
    if not 1 <= len(prompts) <= 12:
        print("[-] 错误: generate-set 需要 1 至 12 条非空 prompt（通过 --prompt 或 --manifest 提供）", file=sys.stderr)
        return 1

    ref_artifact_ids = [fixed_image(v) for v in getattr(args, "ref_artifact_ids", None) or []]
    verify_images(base_url, token, project_id, ref_artifact_ids)
    for ref_img_str in (getattr(args, "ref_images", None) or []):
        r_path = Path(ref_img_str).resolve()
        if not r_path.is_file():
            print(f"[-] 错误: 参考图不存在: {r_path}", file=sys.stderr)
            return 1
        upload_res = upload_artifact_file(base_url=base_url, token=token, project_id=project_id, file_path=r_path)
        rid = fixed_image(upload_res.get("artifact_id"))
        if rid:
            ref_artifact_ids.append(rid)

    idempotency_key = args.idempotency_key or f"set-{int(time.time() * 1000)}-{os.urandom(3).hex()}"
    mcp_args: dict[str, Any] = {
        "project_id": project_id,
        "idempotency_key": idempotency_key,
        "prompts": prompts,
        "session_mode": getattr(args, "session_mode", "auto") or "auto",
        "engine": "codex",
        "model": getattr(args, "model", "") or "gpt-image-2.6-sunburst",
        "aspect_ratio": args.aspect_ratio,
        "resolution": getattr(args, "resolution", None) or "2k",
        "quality": getattr(args, "quality", None) or "high",
        "background": getattr(args, "background", "auto") or "auto",
        "per_image_timeout_seconds": float(getattr(args, "per_image_timeout", 240.0) or 240.0),
    }
    if getattr(args, "session_id", ""):
        mcp_args["session_id"] = args.session_id.strip()
    if getattr(args, "channel_account_id", ""):
        mcp_args["channel_account_id"] = args.channel_account_id
    if ref_artifact_ids:
        mcp_args["reference_artifact_ids"] = ref_artifact_ids

    total_timeout = max(120.0, len(prompts) * mcp_args["per_image_timeout_seconds"] + 60.0)
    print(f"[*] 提交同会话组图请求 -> {base_url} [image.create_set] (count={len(prompts)}, mode={mcp_args['session_mode']})")
    try:
        res = call_mcp_tool(base_url, token, "image.create_set", mcp_args, timeout=total_timeout)
    except ImageClientError as e:
        print(f"[-] 组图执行失败: {e}", file=sys.stderr)
        return 1

    session_id = res.get("session_id", "")
    print(f"[+] 组图完成: session_id={session_id}, completed={res.get('completed', 0)}/{res.get('total', len(prompts))}, failed={res.get('failed', 0)}")
    output_dir = Path(args.output_dir).resolve() if getattr(args, "output_dir", "") else None
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
    items = res.get("items") or []
    incomplete = len(items) != len(prompts) or bool(res.get("failed"))
    if not isinstance(items, list):
        raise ImageClientError("组图回执格式异常，请按原幂等键恢复")
    seen_tasks = set()
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or item.get("index") != n:
            incomplete = True
            continue
        task = item.get("task_id")
        if not isinstance(task, str) or task in seen_tasks:
            incomplete = True
            continue
        seen_tasks.add(task)
        print(f"[{n}] task_id={task} status={item.get('status')}")
        if not task or item.get("status") != "completed":
            incomplete = True
            continue
        try:
            result = _merge_completed_status_and_result(base_url, token, task, item, project_id)
            target = output_dir / f"turn-{n:02d}.png" if output_dir else None
            collect_files(base_url, token, result, target, getattr(args, "revision_id", None))
        except (ImageClientError, OSError) as exc:
            print(f"请单独恢复任务 {task}: {exc}", file=sys.stderr)
            incomplete = True
    return int(incomplete)


def cmd_download(args: argparse.Namespace) -> int:
    base_url, token = load_config()
    download_artifact(base_url, token, args.artifact_id, Path(args.output),
                      project_id=args.project_id, revision_id=args.revision_id,
                      expected_sha256=args.expected_sha256)
    return 0



def reject_controls(values):
    fields = set(values)
    workflow = values.get("workflow_params")
    if isinstance(workflow, dict):
        fields.update(workflow)
    removed = fields & {"budget_limit", "budget_unit", "price_ceiling", "total_budget", "budget_per_call",
                "points", "platform_points", "budget", "quote_id", "approval", "approved",
                "approval_id", "budget_approved"}
    if removed:
        raise ImageClientError("unsupported_parameter: " + sorted(removed)[0] + ". Execution accepts no budget controls.")


def _personal_muse(values):
    selector = str(values.get("engine") or "").strip().lower()
    model = str(values.get("model") or "").strip().lower()
    return selector == "muse" or model in ("muse", "muse-image-2", "muse image 2")


def _muse_quote_arguments(values):
    if not _personal_muse(values):
        return values
    channel = str(values.get("engine") or "").strip().lower()
    model = str(values.get("model") or "").strip().lower()
    if channel not in ("", "muse") or model not in ("", "muse", "muse-image-2", "muse image 2"):
        raise ImageClientError("Muse Image channel and model must match")
    return dict(values, engine="muse", model="muse-image-2")


def _check_muse_quote(values, receipt):
    if not _personal_muse(values):
        return
    basis = receipt.get("basis") or {}
    # Free receipts have no item source. Require explicit model and request
    # specifications in the basis before displaying them as no-cost.
    free = receipt.get("status") == "free"
    if free:
        if receipt.get("tool") == "image.create_set":
            prompts = values.get("prompts")
            if not isinstance(prompts, list) or not prompts:
                raise ImageClientError("Invalid Muse image set")
            count = len(prompts)
        else:
            count = values.get("count", 1)
        specs = ("aspect_ratio", "resolution", "size", "width", "height", "quality")
        if (receipt.get("items") != [] or receipt.get("points", False) is not None
                or receipt.get("reason", False) is not None or basis.get("model") != "muse-image-2"
                or type(count) is not int or count < 1 or type(basis.get("count")) is not int
                or basis["count"] != count or type(basis.get("reference_count")) is not int
                or any(k in values and (k not in basis or type(basis[k]) is not type(values[k])
                                        or basis[k] != values[k]) for k in specs)):
            raise ImageClientError("Incomplete or mismatched free Muse quote")
    if (basis.get("engine") != "muse" or basis.get("model", "muse-image-2") != "muse-image-2"
            or (not free and not receipt.get("items"))
            or any(item.get("source") != "muse" for item in receipt["items"])):
        raise ImageClientError("Muse Image quote does not match the requested channel")
    refs = values.get("reference_artifact_ids") or []
    if not isinstance(refs, list) or basis.get("reference_count") != len(refs):
        raise ImageClientError("Muse Image reference count changed")


def valid_budget_reply(result, tool):
    """Validate the public mcp-budget-v1 receipt before displaying it for approval."""
    def decimal(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value) is not None

    def text(value):
        return isinstance(value, str) and bool(value.strip())

    if not isinstance(result, dict) or set(result) != {
        "tool", "estimated_at", "status", "basis", "items", "reason", "points"
    } or result["tool"] != tool:
        return False
    if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+", tool) or tool.endswith(".budget"):
        return False
    stamp = result["estimated_at"]
    utc = r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?Z"
    if not isinstance(stamp, str) or not re.fullmatch(utc, stamp):
        return False
    try:
        dt.datetime.fromisoformat(stamp[:19])
    except ValueError:
        return False
    basis = result["basis"]
    if not isinstance(basis, dict) or type(basis.get("count")) is not int or basis["count"] < 1:
        return False
    private_fields = {"prompt", "negativeprompt", "accountid", "channelaccountid", "token",
                      "apikey", "password", "accesstoken", "refreshtoken", "authorization", "platformpoints"}
    pending = [basis]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            if any(not isinstance(key, str) or key.lower().replace("_", "").replace("-", "") in private_fields for key in value):
                return False
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    if result["points"] is not None and not decimal(result["points"]):
        return False
    reason, items, status = result["reason"], result["items"], result["status"]
    if not isinstance(items, list) or (reason is not None and not text(reason)):
        return False
    seen = set()
    known = 0
    for item in items:
        if not isinstance(item, dict) or set(item) != {"source", "unit", "amount"}:
            return False
        if any(item[key] is not None and not text(item[key]) for key in ("source", "unit")):
            return False
        if item["source"] is not None and item["unit"] is not None:
            # A subtotal and its unpriced remainder may share a native unit.
            key = (item["source"], item["unit"], item["amount"] is None)
            if key in seen:
                return False
            seen.add(key)
        if item["amount"] is not None:
            if item["unit"] is None or not decimal(item["amount"]):
                return False
            known += 1
    if status == "free":
        return not items and reason is None and result["points"] is None
    if status == "estimated":
        return known == len(items) > 0
    if status == "partial":
        return reason is not None and 0 < known < len(items)
    return status == "unknown" and reason is not None and known == 0 and bool(items)


# These Studio operations are quoted through image.budget only.
RELATED_BUDGET_TARGETS = frozenset({
    "tryon.create", "tryon.retry",
    "photocraft.document.inspect", "photocraft.operation.get", "photocraft.portrait_retouch",
    "photocraft.color_grade", "photocraft.apply_sfx_makeup", "photocraft.add_atmosphere",
    "photocraft.composite_patch", "photocraft.export_review",
})


def _check_tryon_quote(tool, values, result):
    basis = result["basis"]
    count = values.get("count", 1) if tool == "tryon.create" else 1
    faces = basis.get("face_count")
    if (type(count) is not int or not 1 <= count <= 4 or basis["count"] != count
            or type(faces) is not int or faces not in (0, count)):
        raise ImageClientError("Unexpected TryOn operation count")
    if tool == "tryon.create":
        requested = values.get("engine", "google")
        engine = {"google": "gemini", "openai": "codex"}.get(requested) if isinstance(requested, str) else None
        if not engine or basis.get("engine") != engine or faces != (count if values.get("face_lock") else 0):
            raise ImageClientError("Unexpected TryOn engine or face count")


def cmd_budget(args):
    try:
        values = json.loads(Path(args.arguments_file).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ImageClientError("Invalid arguments file") from exc
    related = args.tool in RELATED_BUDGET_TARGETS
    native = re.fullmatch(r"image(?:[.][a-z][a-z0-9_]*)+", args.tool) and not args.tool.endswith(".budget")
    if not isinstance(values, dict) or not (related or native):
        raise ImageClientError("Expected an Image budget target and its JSON arguments")
    reject_controls(values)
    if args.tool == "tryon.create" and "idempotency_key" in values:
        raise ImageClientError("Omit idempotency_key when quoting tryon.create")
    if args.tool == "tryon.retry" and set(values) != {"task_id", "index"}:
        raise ImageClientError("Expected only task_id and index when quoting tryon.retry")
    if not related:
        values = _muse_quote_arguments(values)
    envelope = {"tool": args.tool, "arguments": values}
    base_url, token = load_config()
    if not is_mcp_endpoint(base_url):
        raise ImageClientError("Image MCP required")
    result = call_mcp_tool(base_url, token, "image.budget", envelope)
    if not valid_budget_reply(result, args.tool):
        raise ImageClientError("Invalid image.budget reply")
    if args.tool in ("tryon.create", "tryon.retry"):
        _check_tryon_quote(args.tool, values, result)
    elif not related:
        _check_muse_quote(values, result)
    print(json.dumps(result, ensure_ascii=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="VerdantFlare Image 客户端命令行工具 (支持 Studio /mcp JSON-RPC 与受控下载)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    budget_parser = subparsers.add_parser("budget", help="Read-only native cost estimate")
    budget_parser.add_argument("--tool", required=True)
    budget_parser.add_argument("--arguments-file", required=True)
    budget_parser.set_defaults(func=cmd_budget)

    # stats
    sub_stats = subparsers.add_parser("stats", help="查看服务端排队指标统计或 MCP 渠道能力")
    sub_stats.set_defaults(func=cmd_stats)

    # list
    sub_list = subparsers.add_parser("list", help="列出任务列表")
    sub_list.add_argument("--project-id", default=None, help="按项目筛选")
    sub_list.add_argument("--engine", choices=["codex", "gemini", "google-flow", "apimart", "midjourney"], default=None, help="按引擎筛选")
    sub_list.add_argument("--status", choices=["queued", "running", "completed", "failed", "canceled"], default=None, help="按状态筛选")
    sub_list.add_argument("--limit", type=int, default=20, help="展示条数")
    sub_list.add_argument("--json", action="store_true", help="以完整 JSON 输出")
    sub_list.set_defaults(func=cmd_list)

    # status
    sub_status = subparsers.add_parser("status", help="查询单笔任务状态")
    sub_status.add_argument("task_id", help="任务 ID")
    sub_status.add_argument("--project-id")
    sub_status.set_defaults(func=cmd_status)

    # generate
    sub_gen = subparsers.add_parser("generate", help="提交生图或编辑任务")
    sub_gen.add_argument("--prompt", required=True, help="生图提示词")
    sub_gen.add_argument("--engine", choices=["codex", "gemini", "google-flow", "grok", "apimart", "midjourney", "moss-image", "muse"], default=None, help="底层引擎驱动 (未指定时：Google Nano Banana 模型默认走 google-flow，Midjourney 走 apimart，其余默认 codex)")
    sub_gen.add_argument("--model", default="", help="指定模型覆盖默认值 (google-flow 仅 nano3，gemini 仅 gemini-nano-banana-3；codex 默认 gpt-image-2.6-sunburst)")
    sub_gen.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9", help="画幅比例 (默认 16:9)")
    sub_gen.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None, help="分辨率 (默认 2k)")
    sub_gen.add_argument("--upscale", choices=["2k", "4k"], default=None, help="Google Flow / APIMart 生成时可选超分/高清放大导出 (2k | 4k，默认关闭)")
    sub_gen.add_argument("--stylize", type=int, default=None, help="APIMart Midjourney --stylize [0, 1000]")
    sub_gen.add_argument("--chaos", type=int, default=None, help="APIMart Midjourney --chaos [0, 100]")
    sub_gen.add_argument("--weird", type=int, default=None, help="APIMart Midjourney --weird [0, 3000]")
    sub_gen.add_argument("--seed", type=int, default=None, help="随机种子 (APIMart Midjourney / 本地引擎)")
    sub_gen.add_argument("--sref", default="", help="APIMart Midjourney --sref 风格参考（数字风格码或 random，可空格分隔多个）")
    sub_gen.add_argument("--sw", type=int, default=None, help="APIMart Midjourney --sw 风格权重 [0, 1000]")
    sub_gen.add_argument("--cw", type=int, default=None, help="APIMart Midjourney --cw 角色权重 [0, 100]")
    sub_gen.add_argument("--personalize", default="", help="APIMart Midjourney --p 个性化/Moodboard 代码")
    sub_gen.add_argument("--negative-prompt", dest="negative_prompt", default="", help="APIMart Midjourney / 本地引擎负面提示词")
    sub_gen.add_argument("--raw", action="store_true", help="开启 Midjourney v9 / v8.2 Raw 模式 (raw=True，抑制默认过度美化)")
    sub_gen.add_argument("--hd", action="store_true", help="开启 Midjourney v9 / v8.2 HD 原生高分输出 (hd=True，如 16:9 返回 2944x1648)")
    sub_gen.add_argument("--thinking", action="store_true", help="开启 Midjourney v9 Thinking 深度推理校验模式 (thinking=True，仅 midjourney-v9 支持)")
    sub_gen.add_argument("--upscale-index", type=int, choices=[1, 2, 3, 4], default=None, help="APIMart Midjourney 放大象限 1–4 (默认 1)")
    sub_gen.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None, help="图像质量 (默认 high)")
    sub_gen.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto", help="背景模式 (transparent 生成纯透明通道 PNG)")
    sub_gen.add_argument("--revision-id", help="取件使用的已授权项目修订")
    sub_gen.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_gen.add_argument("--idempotency-key", default="", help="客户端幂等业务键")
    sub_gen.add_argument("--channel-account-id", default="", help="可选渠道账号 ID")
    sub_gen.add_argument("--session-id", default="", help="可选 ChatGPT 会话 ID（同会话自动续接上下文并锁号）")
    sub_gen.add_argument("--continue-from-task-id", default="", help="可选前序 task_id（自动续接其 ChatGPT 会话与上下文）")
    sub_gen.add_argument("--session-mode", choices=["auto", "ws_native", "history_replay"], default=None, help="ChatGPT 会话续链模式（默认 auto）")
    sub_gen.add_argument("--allow-multi-image", action="store_true", help="允许 ChatGPT 单次响应产出多张图")
    sub_gen.add_argument("--wait", action="store_true", help="等待任务生成完成")
    sub_gen.add_argument("--timeout", type=float, default=600.0, help="轮询超时时间 (秒，默认 600)")
    sub_gen.add_argument("--image", "--reference", dest="image", default="", help="主参考底图本地路径")
    selection = sub_gen.add_mutually_exclusive_group()
    selection.add_argument("--edit-add", action="store_true", help="会员整图编辑，参考图作为 Edit 附件")
    selection.add_argument("--select", choices=["features", "face"], help="会员选区编辑，五官或全脸")
    selection.add_argument("--mask-file", help="与底图同尺寸的二值灰度 PNG，白色可编辑")
    selection.add_argument("--mask-artifact-id", help="同项目遮罩 Artifact")
    sub_gen.add_argument("--face-index", type=int, help="从左至右的人脸序号，从 1 开始")
    sub_gen.add_argument("--face-model", help="本地 MediaPipe Face Landmarker 模型")
    sub_gen.add_argument("--mask-output", help="另存本地选区预览 PNG，不覆盖已有文件")
    sub_gen.add_argument("--source-artifact-id", dest="source_artifact_id", default="", help="已导入的主参考图固定版本 ID")
    sub_gen.add_argument("--ref-artifact-id", dest="ref_artifact_ids", action="append", default=[], help="已导入的附加参考图固定版本 ID（可多次指定，MJ Edit 合计最多 4 张）")
    sub_gen.add_argument("--ref-image", "--ref", dest="ref_images", action="append", default=[], help="附加参考图路径（可多次指定）")
    sub_gen.add_argument("-o", "--output", default="", help="下载并保存产物的目标路径")
    sub_gen.add_argument("--rate-rating", choices=["general", "nsfw"], default=None, help="生成完成后自动调用 image.rate_content 提交分级 (K09)")
    sub_gen.add_argument("--rate-reason", default="", help="内容分级评估说明")
    sub_gen.set_defaults(func=cmd_generate)

    # generate-batch
    sub_batch = subparsers.add_parser("generate-batch", help="并发提交并等待多笔生图任务")
    sub_batch.add_argument("--manifest", default="", help="JSON 任务清单路径（数组或 {\"tasks\": [...]}）")
    sub_batch.add_argument("--prompt", dest="prompts", action="append", default=[], help="快速多条提示词（可重复指定）")
    sub_batch.add_argument("--revision-id", help="取件使用的已授权项目修订")
    sub_batch.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_batch.add_argument("--engine", choices=["codex", "gemini", "google-flow", "grok", "apimart", "midjourney", "moss-image", "muse"], default=None)
    sub_batch.add_argument("--model", default="")
    sub_batch.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9")
    sub_batch.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None)
    sub_batch.add_argument("--upscale", choices=["2k", "4k"], default=None)
    sub_batch.add_argument("--stylize", type=int, default=None)
    sub_batch.add_argument("--chaos", type=int, default=None)
    sub_batch.add_argument("--weird", type=int, default=None)
    sub_batch.add_argument("--seed", type=int, default=None)
    sub_batch.add_argument("--sref", default="")
    sub_batch.add_argument("--sw", type=int, default=None)
    sub_batch.add_argument("--cw", type=int, default=None)
    sub_batch.add_argument("--personalize", default="")
    sub_batch.add_argument("--negative-prompt", dest="negative_prompt", default="")
    sub_batch.add_argument("--raw", action="store_true")
    sub_batch.add_argument("--hd", action="store_true")
    sub_batch.add_argument("--thinking", action="store_true")
    sub_batch.add_argument("--upscale-index", type=int, choices=[1, 2, 3, 4], default=None)
    sub_batch.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None)
    sub_batch.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto")
    sub_batch.add_argument("--channel-account-id", default="")
    sub_batch.add_argument("--image", "--reference", dest="image", default="")
    sub_batch.add_argument("--source-artifact-id", dest="source_artifact_id", default="")
    sub_batch.add_argument("--ref-artifact-id", dest="ref_artifact_ids", action="append", default=[])
    sub_batch.add_argument("--ref-image", "--ref", dest="ref_images", action="append", default=[])
    sub_batch.add_argument("--output-dir", default="", help="未单独指定 output 时的默认输出目录")
    sub_batch.add_argument("--concurrency", type=int, default=4, help="并发任务数 (默认 4)")
    sub_batch.add_argument("--timeout", type=float, default=600.0, help="单笔任务超时时间 (秒，默认 600)")
    sub_batch.add_argument("--rate-rating", choices=["general", "nsfw"], default=None)
    sub_batch.add_argument("--rate-reason", default="")
    sub_batch.set_defaults(func=cmd_generate_batch)

    # generate-set
    sub_set = subparsers.add_parser("generate-set", help="在同一 ChatGPT 会话中顺序生成一组连贯图片 (image.create_set)")
    sub_set.add_argument("--manifest", default="", help="JSON 提示词清单路径（数组或 {\"prompts\": [...]}）")
    sub_set.add_argument("--prompt", dest="prompts", action="append", default=[], help="按序生图提示词（可重复指定 1-12 次）")
    sub_set.add_argument("--revision-id", help="取件使用的已授权项目修订")
    sub_set.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_set.add_argument("--idempotency-key", default="", help="组图基础幂等键（每张自动追加 -01, -02）")
    sub_set.add_argument("--session-id", default="", help="可选指定/续跑的会话 ID")
    sub_set.add_argument("--session-mode", choices=["auto", "ws_native", "history_replay"], default="auto", help="ChatGPT 会话续链模式 (默认 auto)")
    sub_set.add_argument("--model", default="", help="默认 gpt-image-2.6-sunburst")
    sub_set.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9")
    sub_set.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None)
    sub_set.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None)
    sub_set.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto")
    sub_set.add_argument("--channel-account-id", default="")
    sub_set.add_argument("--ref-artifact-id", dest="ref_artifact_ids", action="append", default=[])
    sub_set.add_argument("--ref-image", "--ref", dest="ref_images", action="append", default=[], help="可选首轮参考图路径")
    sub_set.add_argument("--output-dir", default="", help="下载保存整组图片的目标目录")
    sub_set.add_argument("--per-image-timeout", type=float, default=240.0, help="单张等待超时秒数 (默认 240)")
    sub_set.set_defaults(func=cmd_generate_set)

    # download
    sub_dl = subparsers.add_parser("download", help="下载指定 Artifact 图像")
    sub_dl.add_argument("--artifact-id", required=True, help="Artifact ID")
    sub_dl.add_argument("--project-id", help="中央版本所属项目")
    sub_dl.add_argument("--revision-id", help="中央版本的项目修订")
    sub_dl.add_argument("-o", "--output", required=True, help="保存目标路径")
    sub_dl.add_argument("--expected-sha256", default="", help="预期校验的 SHA-256")
    sub_dl.set_defaults(func=cmd_download)

    # rate
    sub_rate = subparsers.add_parser("rate", help="提交生成后内容分级评估 (image.rate_content)")
    sub_rate.add_argument("--version-id", required=True, help="目标 artifact_id 或 task_id")
    sub_rate.add_argument("--project-id", default="", help="所属 Studio Project ID")
    sub_rate.add_argument("--rating", choices=["general", "nsfw"], required=True, help="分级结论")
    sub_rate.add_argument("--reason", required=True, help="分级理由")
    sub_rate.add_argument("--rubric-version", default="rubric v1.0", help="评估规范版本 (默认 rubric v1.0)")
    sub_rate.set_defaults(func=cmd_rate)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BudgetQueryError as exc:
        sys.exit(str(exc))
