#!/usr/bin/env python3
"""VerdantFlare Image 客户端命令行工具。

支持向 VerdantFlare Studio MCP (`/mcp` JSON-RPC) 或兼容 REST 网关提交原子生图/编辑任务、
按固定版本复用参考图（`artifact.lookup` / `image.import`）、异步轮询执行状态（`image.status` / `image.result`）、
通过 Studio 受控路由（`/apps/image/artifacts/{artifact_id}/content`）下载不可变 Artifact 图片并校验 SHA-256 完整性，
以及提交生成后内容分级评估（`image.rate_content`）。
"""

from __future__ import annotations

import argparse
import artifact_reuse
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

DEFAULT_BASE_URL = ""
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
    """读取 Studio / Image MCP 基础地址与 Bearer Token。"""
    base_url = (os.environ.get("STUDIO_MCP_URL", "") or os.environ.get("IMAGE_MCP_URL", "")).strip()
    token = (os.environ.get("STUDIO_MCP_BEARER_TOKEN", "") or os.environ.get("IMAGE_MCP_BEARER_TOKEN", "")).strip()

    if not (base_url and token):
        env_file = find_env_file()
        if env_file:
            env_vars = parse_env_file(env_file)
            if not base_url:
                base_url = (env_vars.get("STUDIO_MCP_URL", "") or env_vars.get("IMAGE_MCP_URL", "")).strip()
            if not token:
                token = (env_vars.get("STUDIO_MCP_BEARER_TOKEN", "") or env_vars.get("IMAGE_MCP_BEARER_TOKEN", "")).strip()

    if not base_url:
        raise ImageClientError(
            "未检测到 STUDIO_MCP_URL 或 IMAGE_MCP_URL 配置。请在 .env 文件或环境变量中配置 STUDIO_MCP_URL。"
        )

    base_url = base_url.rstrip("/")
    return base_url, token


def is_mcp_endpoint(base_url: str) -> bool:
    """判断当前地址是否为 Studio JSON-RPC `/mcp` 端点。"""
    parsed = urllib.parse.urlsplit(base_url.rstrip("/"))
    return parsed.path.rstrip("/").endswith("/mcp")


def resolve_studio_root(base_url: str) -> str:
    """从 Studio `/mcp` 地址还原受控根地址（不含 `/mcp`）。"""
    clean = base_url.rstrip("/")
    if clean.endswith("/mcp"):
        return clean[:-4]
    return clean


def resolve_download_url(base_url: str, artifact_id: str, download_path: str = "") -> str:
    """将原生 Artifact ID 或 download_path 解析为 Studio 受控下载 URL。"""
    if is_mcp_endpoint(base_url):
        root = resolve_studio_root(base_url)
        if download_path:
            dp = download_path.strip()
            if dp.startswith("/apps/image/"):
                return f"{root}{dp}"
            if dp.startswith("/image/"):
                return f"{root}/apps{dp}"
            if dp.startswith("/artifacts/"):
                return f"{root}/apps/image{dp}"
        return f"{root}/apps/image/artifacts/{artifact_id}/content"
    return f"{base_url.rstrip('/')}/artifacts/{artifact_id}/content"


def make_request(
    url: str,
    method: str = "GET",
    token: str = "",
    data: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any] | bytes]:
    """发起 HTTP 请求并处理响应。"""
    headers = {
        "Accept": "application/json",
        "User-Agent": "VerdantFlare-ImageClient/1.1",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    body_bytes = None
    if data is not None:
        headers["Content-Type"] = "application/json; charset=utf-8"
        body_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")

    for attempt in range(4):
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = resp.status
                content_type = resp.headers.get("Content-Type", "")
                content = resp.read()
                if "application/json" in content_type:
                    try:
                        return status, json.loads(content.decode("utf-8"))
                    except Exception:
                        return status, {"raw": content.decode("utf-8", errors="replace")}
                return status, content
        except urllib.error.HTTPError as e:
            if e.code in (502, 503, 504) and attempt < 3:
                time.sleep(1.5 * (attempt + 1))
                continue
            err_body = e.read()
            try:
                parsed = json.loads(err_body.decode("utf-8"))
            except Exception:
                parsed = {"error": f"HTTP {e.code}: {e.reason}", "raw": err_body.decode("utf-8", errors="replace")}
            return e.code, parsed
        except Exception as e:
            if attempt < 3:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise ImageClientError(f"请求失败: {e}") from e
    return 502, {"error": "HTTP 502: Bad Gateway"}


def call_mcp_tool(
    base_url: str,
    token: str,
    name: str,
    arguments: dict[str, Any],
    timeout: float = 60.0,
) -> dict[str, Any]:
    """向 Studio `/mcp` JSON-RPC 网关调用指定工具并解析结果。"""
    payload = {
        "jsonrpc": "2.0",
        "id": int(time.time() * 1000) % 1000000000,
        "method": "tools/call",
        "params": {
            "name": name,
            "arguments": arguments,
        },
    }
    status_code, res = make_request(base_url, method="POST", token=token, data=payload, timeout=timeout)
    if status_code != 200 or not isinstance(res, dict):
        raise ImageClientError(f"MCP 工具 {name} 调用失败 (HTTP {status_code}): {res}")

    if "error" in res and res["error"]:
        raise ImageClientError(f"MCP 工具 {name} 返回 JSON-RPC 错误: {res['error']}")

    result = res.get("result", {})
    if not isinstance(result, dict):
        raise ImageClientError(f"MCP 工具 {name} 返回无效 result: {res}")

    if result.get("isError"):
        content_list = result.get("content", [])
        err_text = content_list[0].get("text", "") if content_list and isinstance(content_list[0], dict) else str(result)
        raise ImageClientError(f"MCP 工具 {name} 执行报错: {err_text}")

    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured

    content_list = result.get("content", [])
    if content_list and isinstance(content_list[0], dict):
        text = content_list[0].get("text", "")
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                return {"raw_text": text}
    return result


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

    stats_url = f"{base_url}/api/tasks/stats"
    status, res = make_request(stats_url, method="GET", token=token)
    if status != 200:
        print(f"[-] 获取指标失败 (HTTP {status}): {res}", file=sys.stderr)
        return 1
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    """列出任务列表（兼容 REST 接口）。"""
    base_url, token = load_config()
    if is_mcp_endpoint(base_url):
        print("[-] 当前 Studio `/mcp` 网关未注册 `image.list`，请使用 `status <task_id>` 查询已知任务。", file=sys.stderr)
        return 1

    query = {}
    if args.project_id:
        query["project_id"] = validate_project_id(args.project_id)
    if args.engine:
        query["engine"] = args.engine
    if args.status:
        query["status"] = args.status
    if args.limit:
        query["limit"] = str(args.limit)

    qs = urllib.parse.urlencode(query)
    url = f"{base_url}/api/tasks" + (f"?{qs}" if qs else "")

    status, res = make_request(url, method="GET", token=token)
    if status != 200:
        print(f"[-] 查询任务列表失败 (HTTP {status}): {res}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0

    tasks = res.get("tasks", [])
    total = res.get("total", len(tasks))
    print(f"[*] 共查询到 {total} 笔任务 (当前展示前 {len(tasks)} 笔):")
    print(f"{'TASK ID':<22} {'STATUS':<12} {'ENGINE':<8} {'MODEL':<20} {'DURATION':<10} {'PROMPT'}")
    print("-" * 90)
    for t in tasks:
        tid = t.get("task_id", "")
        st = t.get("status", "")
        eng = t.get("engine", "")
        mod = t.get("model") or "-"
        dur = f"{t.get('duration_seconds', 0.0):.1f}s"
        p = (t.get("prompt_preview") or "").replace("\n", " ")[:35]
        print(f"{tid:<22} {st:<12} {eng:<8} {mod:<20} {dur:<10} {p}")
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


def _merge_completed_status_and_result(
    base_url: str,
    token: str,
    task_id: str,
    status_res: dict[str, Any],
) -> dict[str, Any]:
    embedded = status_res.get("result")
    if isinstance(embedded, dict) and embedded.get("artifact_id"):
        res_data = embedded
    else:
        res_data = call_mcp_tool(base_url, token, "image.result", {"task_id": task_id}, timeout=30.0)
    merged = dict(status_res)
    merged.update(res_data)
    if "artifact_id" not in merged and isinstance(merged.get("artifact"), dict):
        merged["artifact_id"] = merged["artifact"].get("artifact_id")
    return merged


def poll_task_completion(
    base_url: str,
    token: str,
    task_id: str,
    project_id: str,
    timeout: float = 180.0,
    poll_interval: float = 2.0,
    use_long_poll: bool = True,
) -> dict[str, Any]:
    """等待单笔任务进入终态：MCP 模式下优先使用服务端 `image.wait` 长轮询，旧服务端自动回退 `image.status` 轮询。"""
    start_time = time.time()
    last_status = ""
    mcp_mode = is_mcp_endpoint(base_url)
    can_use_wait = mcp_mode and use_long_poll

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

            curr_status = status_res.get("status", "")
            if curr_status != last_status:
                last_status = curr_status
                print(f"[*] 任务状态: {curr_status} (已耗时 {time.time() - start_time:.1f}s)")

            if curr_status == "completed":
                return _merge_completed_status_and_result(base_url, token, task_id, status_res)
            if curr_status == "failed" and status_res.get("error_code") == "partial_persistence":
                result = status_res.get("result")
                if not isinstance(result, dict):
                    result = call_mcp_tool(base_url, token, "image.result", {"task_id": task_id})
                return {**status_res, **result}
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
        else:
            query = {"project_id": project_id, "limit": "50"}
            url = f"{base_url}/api/tasks?{urllib.parse.urlencode(query)}"
            status_code, res = make_request(url, method="GET", token=token)
            if status_code == 200 and isinstance(res, dict):
                tasks = res.get("tasks", [])
                target = next((t for t in tasks if t.get("task_id") == task_id), None)
                if target:
                    curr_status = target.get("status", "")
                    if curr_status != last_status:
                        last_status = curr_status
                        print(f"[*] 任务状态: {curr_status} (已耗时 {elapsed:.1f}s)")

                    if curr_status == "completed":
                        return target
                    if curr_status in ("failed", "canceled"):
                        err = target.get("error") or "未知错误"
                        raise ImageClientError(f"任务已终结 ({curr_status}): {err}")

        time.sleep(poll_interval)


def download_artifact(
    base_url: str,
    token: str,
    artifact_id: str,
    output_path: Path,
    expected_sha256: str = "",
    download_path: str = "",
    requested_aspect_ratio: str = "",
    requested_resolution: str = "",
    station_receipt: dict | None = None,
) -> str:
    """从服务端受控路由下载产物并校验哈希，返回实际 SHA-256。"""
    if station_receipt is not None:
        try:
            info = artifact_reuse.receipt(station_receipt)
            if expected_sha256 and info["sha256"] != expected_sha256.lower():
                raise ImageClientError("回执与所选图片不符")

            def fetch(stream):
                if artifact_id.startswith("vfa1_"):
                    path = urllib.parse.urlsplit(download_path)
                    if (not is_mcp_endpoint(base_url) or artifact_id != info["artifact_id"] or path.scheme
                            or path.netloc or path.fragment or path.path != f"/v2/artifacts/{artifact_id[5:]}/content"):
                        raise ImageClientError("无效的受控下载路径")
                    url = resolve_studio_root(base_url) + download_path
                    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
                    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=60) as response:
                        if response.status != 200:
                            raise ImageClientError("原件下载失败")
                        stream.write(response.read(info["size"] + 1))
                    return
                url = resolve_download_url(base_url, artifact_id, download_path)
                status, data = make_request(url, method="GET", token=token, timeout=60.0)
                if status != 200 or not isinstance(data, bytes):
                    raise ImageClientError("原件下载失败")
                stream.write(data)

            path, meta = artifact_reuse.download_pair(output_path, info, fetch)
            image = inspect_image_bytes(path.read_bytes())
            for warning in check_resolution_and_aspect_ratio(image["width"], image["height"],
                                                            requested_aspect_ratio, requested_resolution):
                print(f"[!] 规格偏差告警: {warning}", file=sys.stderr)
            print(json.dumps({"path": str(path), "sidecar": str(meta), **info}, ensure_ascii=False))
            return info["sha256"]
        except (ValueError, OSError) as exc:
            raise ImageClientError("图片与配套 JSON 交付不完整，请按原版本恢复") from exc
    if Path(str(output_path) + ".json").exists():
        raise ImageClientError("目标已有身份文件，缺少可信原件回执")
    print("[!] 未取得中央版本，只交付原生文件，未登记", file=sys.stderr)
    if expected_sha256 and output_path.is_file():
        existing_sha = calculate_sha256(output_path.read_bytes())
        if existing_sha.lower() == expected_sha256.lower():
            print(f"[*] 已核验现有文件: {output_path}")
            return existing_sha
    dl_url = resolve_download_url(base_url, artifact_id, download_path=download_path)
    print(f"[*] 正在下载产物: {dl_url}")
    status_code, content = make_request(dl_url, method="GET", token=token, timeout=60.0)
    if status_code != 200 or not isinstance(content, bytes):
        raise ImageClientError(f"产物下载失败 (HTTP {status_code}): {content}")

    actual_sha = calculate_sha256(content)
    if expected_sha256 and actual_sha.lower() != expected_sha256.lower():
        raise ImageClientError(
            f"SHA-256 哈希校验不匹配! 期望: {expected_sha256}, 实际: {actual_sha}"
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output_path.parent, delete=False) as pending:
        pending_path = Path(pending.name)
    try:
        pending_path.write_bytes(content)
        os.replace(pending_path, output_path)
    finally:
        pending_path.unlink(missing_ok=True)
    img_info = inspect_image_bytes(content)
    dim_str = (
        f", 尺寸: {img_info['width']}x{img_info['height']}, MIME: {img_info['mime_type']}"
        if img_info.get("width") and img_info.get("height")
        else ""
    )
    print(f"[+] 图像已保存至: {output_path} (大小: {len(content):,} bytes{dim_str}, SHA-256: {actual_sha})")
    spec_warnings = check_resolution_and_aspect_ratio(
        img_info.get("width"),
        img_info.get("height"),
        requested_aspect_ratio=requested_aspect_ratio,
        requested_resolution=requested_resolution,
    )
    for w_msg in spec_warnings:
        print(f"[!] 规格偏差告警: {w_msg}", file=sys.stderr)
    return actual_sha


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ImageClientError("拒绝转发受控传输凭据")


def _image_binding(project_id, filename, info, call):
    result = call("image.import", dict(project_id=project_id, filename=filename,
                                       expected_sha256=info["sha256"], artifact_id=info["artifact_id"]))
    asset = result.get("artifact")
    if (result.get("status") != "completed" or result.get("project_id") != project_id
            or result.get("source_verification") != "station_artifact" or result.get("artifact_id") != info["artifact_id"]
            or not isinstance(asset, dict) or not re.fullmatch(r"art-[0-9a-f]{16}", str(asset.get("artifact_id")))
            or asset.get("sha256") != info["sha256"] or asset.get("size_bytes") != info["size"]):
        raise ImageClientError("Image 绑定回执不匹配，禁止改走字节上传")
    return result


def _native_image(base_url, token, project_id, ident):
    if not ident or not ident.startswith("vfa1_"):
        return ident
    if not is_mcp_endpoint(base_url):
        raise ImageClientError("请使用支持固定版本的 Studio MCP")
    def call(name, params):
        return call_mcp_tool(base_url, token, name, params)
    try:
        response = call("artifact.lookup", {"artifact_id": ident, "project_id": project_id})
        info = artifact_reuse.receipt(response)
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(response.get("mime"))
        if not suffix or info["artifact_id"] != ident or response.get("status") != "hit":
            raise ImageClientError("无法核验图片原件")
        binding = _image_binding(project_id, "reference" + suffix, info, call)
        return binding["artifact"]["artifact_id"]
    except ValueError as exc:
        raise ImageClientError("无效的图片版本回执") from exc


def upload_artifact_file(base_url: str, token: str, project_id: str, file_path: Path,
                         timeout: float = 60.0) -> dict[str, Any]:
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
        request = urllib.request.Request(resolve_studio_root(base_url) + path, data=stream, method="PUT",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/octet-stream",
                     "Content-Length": str(size)})
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            if response.status not in (200, 201, 202, 204):
                raise ImageClientError("请按原请求恢复图片登记")

    try:
        state = Path.home() / ".cache" / "verdantflare" / "image-imports"
        info = artifact_reuse.resolve(call, project_id, path=file_path, mime=mime, put=put,
            write_id=lambda sha: artifact_reuse.import_write_id(state, project_id, sha, mime))
        return _image_binding(project_id, file_path.name, info, call)
    except (ValueError, OSError) as exc:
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


def _normalize_mj_prompt_and_flags(
    prompt: str,
    resolved_model: str,
    raw_flag: bool,
    hd_flag: bool,
    thinking_flag: bool = False,
) -> tuple[str, bool, bool, bool]:
    """剥离 Midjourney prompt 内联的 --style raw / --raw / --hd / --thinking 并归一化为布尔字段。"""
    cleaned = prompt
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
_GOOGLE_FLOW_MODELS = {"nano2", "nano21", "nano-pro"}
_GOOGLE_FLOW_MODEL_ALIASES = {
    "nano-banana-2": "nano2",
    "nano-banana-2.1": "nano21",
    "nano-banana-pro": "nano-pro",
    "gemini-nano-banana-2.1": "nano21",
    "gemini-3-pro-image": "nano-pro",
    "gemini-3.1-flash-image": "nano2",
}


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
                download_artifact(base_url, token, source_id, source)
            dest = Path(args.mask_output) if args.mask_output else Path(tmp) / "selection.png"
            build(source, dest, mode, args.face_model or os.getenv("VF_FACE_LANDMARKER_MODEL"),
                  args.face_index, custom)
            result = upload_artifact_file(base_url=base_url, token=token, project_id=project_id, file_path=dest)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        raise ImageClientError(f"无法准备选区: {exc}") from exc
    aid = result.get("artifact", {}).get("artifact_id") or result.get("artifact_id")
    if not aid:
        raise ImageClientError("遮罩导入未返回 Artifact ID")
    print(f"[+] 选区遮罩 {aid}")
    return aid


def cmd_generate(args: argparse.Namespace) -> int:
    """提交原子生图/编辑任务（统一经由 Studio Image MCP 或兼容 REST 网关）。"""
    base_url, token = load_config()
    prompt = args.prompt.strip()
    if not prompt:
        print("[-] 错误: --prompt 不能为空", file=sys.stderr)
        return 1

    raw_engine = getattr(args, "engine", None)
    raw_model = (getattr(args, "model", "") or "").strip()
    if raw_engine:
        engine = raw_engine.lower()
    elif raw_model.lower() in _GOOGLE_FLOW_MODELS or raw_model.lower() in _GOOGLE_FLOW_MODEL_ALIASES:
        # 凡指定 Google Nano Banana 系列模型且未显式指定 --engine gemini 时，默认走 google-flow
        engine = "google-flow"
        if raw_model.lower() in _GOOGLE_FLOW_MODEL_ALIASES:
            args.model = _GOOGLE_FLOW_MODEL_ALIASES[raw_model.lower()]
    elif raw_model.lower() in _APIMART_MODELS:
        engine = "apimart"
    else:
        engine = "codex"
    if engine == "google-flow":
        if args.aspect_ratio not in ("16:9", "9:16", "1:1") or args.model not in (None, "", "nano2", "nano21", "nano-pro"):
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
    resolved_model = args.model or ("gpt-image-2.6-sunburst" if engine == "codex" else "nano2" if engine == "google-flow" else mj_default_model if engine in ("apimart", "midjourney") else "gemini-nano-banana-2.1")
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
            setattr(args, field, _native_image(base_url, token, project_id, ident))
    args.ref_artifact_ids = [_native_image(base_url, token, project_id, ref)
                             for ref in getattr(args, "ref_artifact_ids", None) or []]
    selection = prepare_selection(args, base_url, token, project_id, engine, resolved_model)
    source_artifact_id = getattr(args, "source_artifact_id", "") or ""
    if getattr(args, "image", None):
        img_path = Path(args.image).resolve()
        if not img_path.is_file():
            print(f"[-] 错误: 参考底图不存在: {img_path}", file=sys.stderr)
            return 1
        print(f"[*] 正在将本地参考图导入至 Image MCP 服务: {img_path.name}...")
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

        artifact_data = upload_res.get("artifact", {})
        source_artifact_id = artifact_data.get("artifact_id", "") or upload_res.get("artifact_id", "")
        if not source_artifact_id:
            print(f"[-] 上传响应中未包含有效的 artifact_id: {upload_res}", file=sys.stderr)
            return 1
        print(
            f"[+] 本地主参考图已通过 MCP 登记为受控 Artifact: {source_artifact_id} (SHA-256: {artifact_data.get('sha256', '')[:16]}...)"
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
            print(f"[*] 正在将附加参考图导入至 Image MCP 服务: {r_path.name}...")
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
            rid = upload_res.get("artifact", {}).get("artifact_id", "") or upload_res.get("artifact_id", "")
            if rid and rid != source_artifact_id and rid not in ref_artifact_ids:
                ref_artifact_ids.append(rid)
                print(f"[+] 附加参考图已登记为受控 Artifact: {rid}")

    if engine in ("apimart", "midjourney"):
        if engine == "apimart" and not source_artifact_id and ref_artifact_ids:
            source_artifact_id, ref_artifact_ids = ref_artifact_ids[0], ref_artifact_ids[1:]
        total_mj_refs = int(bool(source_artifact_id)) + len(ref_artifact_ids)
        if total_mj_refs > 4:
            raise ImageClientError("Midjourney Edit 最多支持 4 张参考图（主图 + 附加参考图合计不超过 4 张）")

    mcp_mode = is_mcp_endpoint(base_url)
    if engine == "midjourney" and not mcp_mode:
        raise ImageClientError("Midjourney membership requires the Studio MCP endpoint")

    if mcp_mode:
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
        if engine in ("codex", "gemini", "grok", "apimart"):
            mcp_args["budget_limit"] = getattr(args, "budget_limit", None) or "1.00"
        if engine in ("apimart", "midjourney"):
            for key in ("quality", "resolution", "background"):
                mcp_args.pop(key, None)
            if getattr(args, "upscale", None):
                mcp_args["upscale"] = args.upscale.lower()
            for attr, key in (
                ("speed", "speed"),
                ("stylize", "stylize"),
                ("chaos", "chaos"),
                ("weird", "weird"),
                ("seed", "seed"),
                ("sref", "sref"),
                ("sw", "sw"),
                ("cref", "cref"),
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
        if engine == "midjourney" and getattr(args, "budget_limit", None) is not None:
            mcp_args["budget_limit"] = args.budget_limit
            mcp_args["budget_unit"] = "gpu_minutes"
        if engine == "google-flow":
            for key in ("quality", "resolution"):
                mcp_args.pop(key)
            if args.budget_limit:
                mcp_args["budget_limit"] = args.budget_limit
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
                                     "budget_limit", "budget_unit", "channel_account_id"}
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
    else:
        ratio_size_map = {
            "16:9": "2048x1152",
            "9:16": "1152x2048",
            "1:1": "1024x1024",
            "4:3": "1792x1344",
            "3:4": "1344x1792",
            "3:2": "1536x1024",
            "2:3": "1024x1536",
        }
        target_size = ratio_size_map.get(args.aspect_ratio, "2048x1152")
        payload: dict[str, Any] = {
            "project_id": project_id,
            "idempotency_key": idempotency_key,
            "prompt": prompt,
            "engine": engine,
            "model": resolved_model,
            "size": target_size,
            "aspect_ratio": args.aspect_ratio,
            "resolution": args.resolution,
            "quality": target_quality,
            "background": background,
        }
        if engine == "google-flow":
            for key in ("quality", "resolution", "size"):
                payload.pop(key)
            if args.budget_limit:
                payload["budget_limit"] = args.budget_limit
            if getattr(args, "upscale", None):
                payload["upscale"] = args.upscale.lower()
        if engine == "apimart":
            for key in ("quality", "resolution", "background", "size"):
                payload.pop(key, None)
            payload["budget_limit"] = getattr(args, "budget_limit", None) or "1.00"
            if getattr(args, "upscale", None):
                payload["upscale"] = args.upscale.lower()
            for attr, key in (
                ("speed", "speed"),
                ("stylize", "stylize"),
                ("chaos", "chaos"),
                ("weird", "weird"),
                ("seed", "seed"),
                ("sref", "sref"),
                ("sw", "sw"),
                ("cref", "cref"),
                ("cw", "cw"),
                ("personalize", "personalize"),
                ("negative_prompt", "negative_prompt"),
                ("upscale_index", "upscale_index"),
            ):
                val = getattr(args, attr, None)
                if val is not None and val != "":
                    payload[key] = val
            if effective_raw:
                payload["raw"] = True
            if effective_hd:
                payload["hd"] = True
            if effective_thinking:
                payload["thinking"] = True
        if source_artifact_id:
            payload["source_artifact_id"] = source_artifact_id
        if ref_artifact_ids:
            payload["reference_artifact_ids"] = ref_artifact_ids

        post_url = f"{base_url}/api/tasks"
        print(f"[*] 提交生图请求 -> {post_url} (engine={engine}, ratio={args.aspect_ratio}, res={args.resolution})")
        status_code, res = make_request(post_url, method="POST", token=token, data=payload)
        if status_code not in (200, 201) or not isinstance(res, dict):
            print(f"[-] 提交失败 (HTTP {status_code}): {res}", file=sys.stderr)
            return 1

    task_id = res.get("task_id")
    initial_status = res.get("status")
    print(f"[+] 任务已成功提交! Task ID: {task_id}, 初始状态: {initial_status}")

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
        )
    except ImageClientError as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1

    partial = task_record.get("error_code") == "partial_persistence"
    if partial:
        print(f"[!] 任务 {task_id} 部分保存失败，正在收取可用图片。", file=sys.stderr)
    else:
        print(f"[+] 任务生成完成! 实际耗时: {task_record.get('duration_seconds') or 0:.2f}s")
    artifact_info = task_record.get("artifact") if isinstance(task_record.get("artifact"), dict) else {}
    artifact_id = task_record.get("artifact_id") or artifact_info.get("artifact_id")
    expected_sha256 = task_record.get("sha256") or artifact_info.get("sha256") or ""
    download_path = task_record.get("download_path") or ""
    if not artifact_id and task_record.get("outputs"):
        first = task_record["outputs"][0]
        artifact_id = first["artifact_id"]
        expected_sha256 = first.get("sha256", "")
        download_path = first.get("download_path", "")

    receipt = task_record.get("station_receipt")
    if not receipt and task_record.get("outputs") and task_record["outputs"][0].get("artifact_id") == artifact_id:
        receipt = task_record["outputs"][0].get("station_receipt")
    if args.output and artifact_id and not receipt and engine == "moss-image" and is_mcp_endpoint(base_url):
        archived = call_mcp_tool(base_url, token, "image.archive_for_video",
                                 dict(project_id=project_id, task_id=task_id, expected_sha256=expected_sha256))
        if (archived.get("status") != "archived" or archived.get("image_artifact_id") != artifact_id
                or archived.get("image_task_id") != task_id or archived.get("project_id") != project_id):
            raise ImageClientError("归档版本不匹配")
        receipt = archived
    if args.output and artifact_id:
        out_path = Path(args.output).resolve()
        try:
            download_artifact(
                base_url=base_url,
                token=token,
                artifact_id=artifact_id,
                output_path=out_path,
                station_receipt=receipt,
                expected_sha256=expected_sha256,
                download_path=download_path,
                requested_aspect_ratio=args.aspect_ratio,
                requested_resolution=args.resolution,
            )
        except ImageClientError as e:
            print(f"[-] {e}", file=sys.stderr)
            return 1
    elif artifact_id:
        print(f"[*] 产物 Artifact ID: {artifact_id}")
        print(f"[*] 下载地址: {resolve_download_url(base_url, artifact_id, download_path=download_path)}")

    metadata = task_record.get("metadata") or {}
    ordered_outputs = task_record.get("outputs")
    if ordered_outputs is None:
        ordered_outputs = sorted(metadata.get("candidates", []), key=lambda item: item["candidate_index"])
        ordered_outputs += [{"artifact_id": aid} for aid in metadata.get("extra_artifact_ids", [])]
    received_ids = {artifact_id} if artifact_id else set()
    for candidate in ordered_outputs:
        candidate_id = candidate.get("artifact_id")
        if not candidate_id or candidate_id in received_ids:
            continue
        index = len(received_ids)
        received_ids.add(candidate_id)
        if args.output:
            primary = Path(args.output).resolve()
            output = primary.with_name(f"{primary.stem}.candidate-{index}{primary.suffix}")
            try:
                download_artifact(base_url=base_url, token=token, artifact_id=candidate_id,
                    output_path=output, station_receipt=candidate.get("station_receipt"), expected_sha256=candidate.get("sha256", ""),
                    requested_aspect_ratio=args.aspect_ratio, requested_resolution=args.resolution)
            except ImageClientError as exc:
                print(f"[-] candidate {index}: {exc}", file=sys.stderr)
                return 1
        else:
            print(f"[*] 候选 {index}: {candidate_id}")

    if getattr(args, "allow_multi_image", False):
        print(f"[+] 收到 {len(received_ids)} 张")

    if getattr(args, "rate_rating", None) and (artifact_id or task_id):
        if len(received_ids) > 1:
            print("[!] 请逐张查看图片，再使用 rate --version-id <artifact_id> 分别提交分级。", file=sys.stderr)
            return 1
        target_vid = artifact_id or task_id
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
    if is_mcp_endpoint(base_url):
        try:
            status_res = call_mcp_tool(base_url, token, "image.status", {"task_id": task_id})
            if status_res.get("status") == "completed":
                try:
                    res_data = call_mcp_tool(base_url, token, "image.result", {"task_id": task_id})
                    status_res["result"] = res_data
                except ImageClientError:
                    pass
            print(json.dumps(status_res, indent=2, ensure_ascii=False))
            return 0
        except ImageClientError as e:
            print(f"[-] 查询失败: {e}", file=sys.stderr)
            return 1

    url = f"{base_url}/api/tasks?limit=100"
    status_code, res = make_request(url, method="GET", token=token)
    if status_code != 200 or not isinstance(res, dict):
        print(f"[-] 查询失败 (HTTP {status_code}): {res}", file=sys.stderr)
        return 1

    tasks = res.get("tasks", [])
    target = next((t for t in tasks if t.get("task_id") == task_id), None)
    if not target:
        print(f"[-] 未找到任务: {task_id}", file=sys.stderr)
        return 1

    print(json.dumps(target, indent=2, ensure_ascii=False))
    return 0


def _build_batch_item_args(defaults: argparse.Namespace, item: dict[str, Any], index: int) -> argparse.Namespace:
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
        speed=item.get("speed", getattr(defaults, "speed", None)),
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
        budget_limit=item.get("budget_limit", getattr(defaults, "budget_limit", None)),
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
        rate_rating=item.get("rate_rating", getattr(defaults, "rate_rating", None)),
        rate_reason=item.get("rate_reason", getattr(defaults, "rate_reason", "")),
    )


def cmd_generate_batch(args: argparse.Namespace) -> int:
    """并发提交多笔生图任务并并行等待下载，降低多候选总等待时长。"""
    items: list[dict[str, Any]] = []
    if getattr(args, "manifest", ""):
        manifest_path = Path(args.manifest).resolve()
        if not manifest_path.is_file():
            print(f"[-] 错误: 批量清单文件不存在: {manifest_path}", file=sys.stderr)
            return 1
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and isinstance(raw.get("tasks"), list):
            items = raw["tasks"]
        elif isinstance(raw, list):
            items = raw
        else:
            print("[-] 错误: 清单 JSON 必须是任务对象数组或包含 tasks 数组的对象", file=sys.stderr)
            return 1
    elif getattr(args, "prompts", None):
        items = [{"prompt": p} for p in args.prompts]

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
            "output": item_args.output,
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

    ref_artifact_ids: list[str] = []
    for ref_img_str in (getattr(args, "ref_images", None) or []):
        r_path = Path(ref_img_str).resolve()
        if not r_path.is_file():
            print(f"[-] 错误: 参考图不存在: {r_path}", file=sys.stderr)
            return 1
        upload_res = upload_artifact_file(base_url=base_url, token=token, project_id=project_id, file_path=r_path)
        rid = upload_res.get("artifact", {}).get("artifact_id", "") or upload_res.get("artifact_id", "")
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
        "budget_limit": getattr(args, "budget_limit", None) or "1.00",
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
    for item in res.get("items") or []:
        idx = item.get("index")
        art_id = item.get("artifact_id")
        status = item.get("status")
        print(f"    [{idx:02d}] status={status} task_id={item.get('task_id')} artifact_id={art_id}")
        if output_dir and status == "completed" and art_id:
            target = output_dir / f"{idempotency_key}_{idx:02d}.png"
            download_artifact(base_url=base_url, token=token, artifact_id=art_id, output_path=target, station_receipt=item.get("station_receipt"), download_path=item.get("download_path") or "")
            for extra_i, extra_id in enumerate(item.get("extra_artifact_ids") or [], start=2):
                extra_target = output_dir / f"{idempotency_key}_{idx:02d}_{extra_i}.png"
                download_artifact(base_url=base_url, token=token, artifact_id=extra_id, output_path=extra_target)
    return 0 if not res.get("failed") else 1


def cmd_download(args: argparse.Namespace) -> int:
    """单独下载指定产物。"""
    base_url, token = load_config()
    out_path = Path(args.output).resolve()
    try:
        receipt = None
        if args.artifact_id.startswith("vfa1_"):
            if not is_mcp_endpoint(base_url):
                raise ImageClientError("请使用 Studio MCP 核验固定版本")
            receipt = call_mcp_tool(base_url, token, "artifact.read", {
                "mode": "download", "artifact_id": args.artifact_id,
                "project_id": validate_project_id(args.project_id),
                "revision_id": validate_project_id(args.revision_id)})
            if (receipt.get("artifact_id") != args.artifact_id or receipt.get("status") != "hit"
                    or receipt.get("mime") not in ("image/png", "image/webp", "image/jpeg")
                    or type(receipt.get("size")) is not int or not 0 < receipt["size"] <= 32 * 1024 * 1024):
                raise ImageClientError("无效的图片版本回执")
        download_artifact(
            base_url=base_url,
            token=token,
            artifact_id=args.artifact_id,
            station_receipt=receipt,
            download_path=(receipt or {}).get("content_path", ""),
            output_path=out_path,
            expected_sha256=args.expected_sha256 or "",
        )
        return 0
    except ImageClientError as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="VerdantFlare Image 客户端命令行工具 (支持 Studio /mcp JSON-RPC 与受控下载)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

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
    sub_status.set_defaults(func=cmd_status)

    # generate
    sub_gen = subparsers.add_parser("generate", help="提交生图或编辑任务")
    sub_gen.add_argument("--prompt", required=True, help="生图提示词")
    sub_gen.add_argument("--engine", choices=["codex", "gemini", "google-flow", "grok", "apimart", "midjourney", "moss-image"], default=None, help="底层引擎驱动 (未指定时：Google Nano Banana 模型默认走 google-flow，Midjourney 走 apimart，其余默认 codex)")
    sub_gen.add_argument("--model", default="", help="指定模型覆盖默认值 (google-flow 默认 nano2，可选 nano21 / nano-pro；codex 默认 gpt-image-2.6-sunburst)")
    sub_gen.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9", help="画幅比例 (默认 16:9)")
    sub_gen.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None, help="分辨率 (默认 2k)")
    sub_gen.add_argument("--upscale", choices=["2k", "4k"], default=None, help="Google Flow / APIMart 生成时可选超分/高清放大导出 (2k | 4k，默认关闭)")
    sub_gen.add_argument("--speed", choices=["fast", "relax", "turbo"], default=None, help="可选 Midjourney 速度档位覆写 (fast | relax | turbo；默认不传，由服务端决定)")
    sub_gen.add_argument("--stylize", type=int, default=None, help="APIMart Midjourney --stylize [0, 1000]")
    sub_gen.add_argument("--chaos", type=int, default=None, help="APIMart Midjourney --chaos [0, 100]")
    sub_gen.add_argument("--weird", type=int, default=None, help="APIMart Midjourney --weird [0, 3000]")
    sub_gen.add_argument("--seed", type=int, default=None, help="随机种子 (APIMart Midjourney / 本地引擎)")
    sub_gen.add_argument("--sref", default="", help="APIMart Midjourney --sref 风格参考（HTTPS URL、数字风格码或 random，可空格分隔多个）")
    sub_gen.add_argument("--sw", type=int, default=None, help="APIMart Midjourney --sw 风格权重 [0, 1000]")
    sub_gen.add_argument("--cref", default="", help="APIMart Midjourney --cref 角色参考 HTTPS 图片地址")
    sub_gen.add_argument("--cw", type=int, default=None, help="APIMart Midjourney --cw 角色权重 [0, 100]")
    sub_gen.add_argument("--personalize", default="", help="APIMart Midjourney --p 个性化/Moodboard 代码")
    sub_gen.add_argument("--negative-prompt", dest="negative_prompt", default="", help="APIMart Midjourney / 本地引擎负面提示词")
    sub_gen.add_argument("--raw", action="store_true", help="开启 Midjourney v9 / v8.2 Raw 模式 (raw=True，抑制默认过度美化)")
    sub_gen.add_argument("--hd", action="store_true", help="开启 Midjourney v9 / v8.2 HD 原生高分输出 (hd=True，如 16:9 返回 2944x1648)")
    sub_gen.add_argument("--thinking", action="store_true", help="开启 Midjourney v9 Thinking 深度推理校验模式 (thinking=True，仅 midjourney-v9 支持)")
    sub_gen.add_argument("--upscale-index", type=int, choices=[1, 2, 3, 4], default=None, help="APIMart Midjourney 放大象限 1–4 (默认 1)")
    sub_gen.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None, help="图像质量 (默认 high)")
    sub_gen.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto", help="背景模式 (transparent 生成纯透明通道 PNG)")
    sub_gen.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_gen.add_argument("--idempotency-key", default="", help="客户端幂等业务键")
    sub_gen.add_argument("--budget-limit", default=None, help="Google Flow 使用可选的非负整数积分上限。Codex、Gemini、Grok、APIMart 的 USD 上限默认 1.00")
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
    sub_gen.add_argument("--source-artifact-id", dest="source_artifact_id", default="", help="已导入的主参考图原生 Artifact ID")
    sub_gen.add_argument("--ref-artifact-id", dest="ref_artifact_ids", action="append", default=[], help="已导入的附加参考图原生 Artifact ID（可多次指定，MJ Edit 合计最多 4 张）")
    sub_gen.add_argument("--ref-image", "--ref", dest="ref_images", action="append", default=[], help="附加参考图路径（可多次指定）")
    sub_gen.add_argument("-o", "--output", default="", help="下载并保存产物的目标路径")
    sub_gen.add_argument("--rate-rating", choices=["general", "nsfw"], default=None, help="生成完成后自动调用 image.rate_content 提交分级 (K09)")
    sub_gen.add_argument("--rate-reason", default="", help="内容分级评估说明")
    sub_gen.set_defaults(func=cmd_generate)

    # generate-batch
    sub_batch = subparsers.add_parser("generate-batch", help="并发提交并等待多笔生图任务")
    sub_batch.add_argument("--manifest", default="", help="JSON 任务清单路径（数组或 {\"tasks\": [...]}）")
    sub_batch.add_argument("--prompt", dest="prompts", action="append", default=[], help="快速多条提示词（可重复指定）")
    sub_batch.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_batch.add_argument("--engine", choices=["codex", "gemini", "google-flow", "grok", "apimart", "midjourney", "moss-image"], default=None)
    sub_batch.add_argument("--model", default="")
    sub_batch.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9")
    sub_batch.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None)
    sub_batch.add_argument("--upscale", choices=["2k", "4k"], default=None)
    sub_batch.add_argument("--speed", choices=["fast", "relax", "turbo"], default=None)
    sub_batch.add_argument("--stylize", type=int, default=None)
    sub_batch.add_argument("--chaos", type=int, default=None)
    sub_batch.add_argument("--weird", type=int, default=None)
    sub_batch.add_argument("--seed", type=int, default=None)
    sub_batch.add_argument("--sref", default="")
    sub_batch.add_argument("--sw", type=int, default=None)
    sub_batch.add_argument("--cref", default="")
    sub_batch.add_argument("--cw", type=int, default=None)
    sub_batch.add_argument("--personalize", default="")
    sub_batch.add_argument("--negative-prompt", dest="negative_prompt", default="")
    sub_batch.add_argument("--raw", action="store_true")
    sub_batch.add_argument("--hd", action="store_true")
    sub_batch.add_argument("--thinking", action="store_true")
    sub_batch.add_argument("--upscale-index", type=int, choices=[1, 2, 3, 4], default=None)
    sub_batch.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None)
    sub_batch.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto")
    sub_batch.add_argument("--budget-limit", default=None)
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
    sub_set.add_argument("--project-id", required=True, help="当前 Studio Project 的小写 UUIDv7 标识")
    sub_set.add_argument("--idempotency-key", default="", help="组图基础幂等键（每张自动追加 -01, -02）")
    sub_set.add_argument("--session-id", default="", help="可选指定/续跑的会话 ID")
    sub_set.add_argument("--session-mode", choices=["auto", "ws_native", "history_replay"], default="auto", help="ChatGPT 会话续链模式 (默认 auto)")
    sub_set.add_argument("--model", default="", help="默认 gpt-image-2.6-sunburst")
    sub_set.add_argument("--aspect-ratio", choices=["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"], default="16:9")
    sub_set.add_argument("--resolution", choices=["1k", "2k", "4k"], default=None)
    sub_set.add_argument("--quality", choices=["auto", "low", "medium", "high", "xhigh", "max", "hd", "standard"], default=None)
    sub_set.add_argument("--background", choices=["auto", "transparent", "opaque"], default="auto")
    sub_set.add_argument("--budget-limit", default=None)
    sub_set.add_argument("--channel-account-id", default="")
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
    sys.exit(main())
