"""Download and dissect Xinpianchang Shotlab public AI Canvas workflows."""
from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import mimetypes
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

XPC_CANVAS_RE = re.compile(r"^/canvas/view/(?:public-)?([0-9a-fA-F]{16,64})(?:/.*)?$")
XPC_S3_PREFIX = "s3://ucloud@cn-bj/ai-image-video"
XPC_CDN_ORIGIN = "https://uc-aigc5.xpccdn.com"
XPC_REFERER = "https://aigc.xinpianchang.com/"
XPC_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def match_xpc_canvas_project_id(url: str) -> str | None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if host != "aigc.xinpianchang.com":
        return None
    m = XPC_CANVAS_RE.match(parts.path)
    return m.group(1).lower() if m else None


def resolve_xpc_s3_url(s3_url: str | None) -> str | None:
    """Replicate Shotlab frontend S3-to-CDN mapping for unsigned public prod objects."""
    if not s3_url or not isinstance(s3_url, str):
        return None
    s = s3_url.strip()
    if not s.startswith(XPC_S3_PREFIX):
        return None
    suffix = s[len(XPC_S3_PREFIX):]
    return f"{XPC_CDN_ORIGIN}{suffix}" if suffix.startswith("/") else None


def _clean_label(text: str, fallback: str = "node") -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (text or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip(" ._")
    return (cleaned[:72] or fallback)


def resolve_xpc_node_media(node: dict[str, Any]) -> dict[str, Any]:
    """Resolve zero-401 downloadable media & cover URLs for a Shotlab React Flow node."""
    ntype = node.get("type") or ""
    nid = node.get("id") or ""
    data = node.get("data") or {}
    params = data.get("params") or {}
    sl_list = data.get("source_list") or []
    sl = sl_list[0] if sl_list and isinstance(sl_list[0], dict) else {}

    is_grid_split_cell = nid.startswith("node_grid_split_")
    result: dict[str, Any] = {
        "media_type": None,
        "media_url": None,
        "cover_url": None,
        "is_grid_split_cell": is_grid_split_cell,
        "width": sl.get("width") or (params.get("_metadata") or {}).get("width"),
        "height": sl.get("height") or (params.get("_metadata") or {}).get("height"),
        "duration": sl.get("duration") or params.get("duration"),
    }

    if ntype in ("video-node", "clip-video-node"):
        pv = (sl.get("preview_video") or "").strip()
        pv_s3 = (sl.get("preview_video_s3_url") or "").strip()
        if "UCloudPublicKey=" in pv:
            media_url = pv
        elif "/prod/" in pv_s3:
            media_url = resolve_xpc_s3_url(pv_s3) or pv
        else:
            media_url = pv or resolve_xpc_s3_url(pv_s3)

        pi_s3 = (sl.get("preview_image_s3_url") or sl.get("s3_url") or "").strip()
        pi = (sl.get("preview_image") or params.get("poster") or "").strip()
        if "/prod/" in pi_s3 and not pi_s3.endswith(".mp4"):
            cover_url = resolve_xpc_s3_url(pi_s3)
        elif "iopstyle=" in pi:
            cover_url = pi.split("?", 1)[0]
        else:
            cover_url = pi or None

        result["media_type"] = "video" if media_url else None
        result["media_url"] = media_url or None
        result["cover_url"] = cover_url
        return result

    if ntype in ("image-node", "upload-node"):
        pi = (sl.get("preview_image") or data.get("uploadPreviewUrl") or "").strip()
        pi_s3 = (
            sl.get("preview_image_s3_url")
            or sl.get("preview_s3_url")
            or sl.get("s3_url")
            or ""
        ).strip()
        if "UCloudPublicKey=" in pi and "/tmp/" in pi:
            media_url = pi
        elif "/prod/" in pi_s3:
            media_url = resolve_xpc_s3_url(pi_s3)
        elif "iopstyle=" in pi:
            media_url = pi.split("?", 1)[0]
        else:
            media_url = pi or resolve_xpc_s3_url(pi_s3)

        result["media_type"] = "image" if media_url else None
        result["media_url"] = media_url or None
        result["cover_url"] = media_url or None
        return result

    return result


def _extract_rq_snapshot_from_html(html_text: str) -> dict[str, Any] | None:
    rq_matches = re.findall(
        r'window\["__RQ[^"]*"\]\.push\((\{.*?\})\);?(?=</script>|window\[)',
        html_text,
        re.S,
    )
    for raw in rq_matches:
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for q in payload.get("queries") or []:
            qkey = q.get("queryKey") or []
            if len(qkey) >= 2 and qkey[0] == "canvas" and qkey[1] == "getPublicCanvasSnapshotDetail":
                data = (q.get("state") or {}).get("data")
                if isinstance(data, dict) and data.get("tree_nodes"):
                    return data
    return None


def fetch_xpc_canvas_payloads(
    client: httpx.Client,
    origin: str,
    project_id: str,
    source_url: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fetch snapshot detail and publication metadata via zero-auth RPC (with SSR fallback)."""
    snapshot: dict[str, Any] | None = None
    publication: dict[str, Any] = {}

    rpc_body = [{"project_id": project_id}]
    snap_resp = client.post(f"{origin}/api/rpc/canvas/getPublicCanvasSnapshotDetail", json=rpc_body)
    if snap_resp.status_code == 200:
        body = snap_resp.json()
        if isinstance(body.get("data"), dict):
            snapshot = body["data"]

    pub_resp = client.post(f"{origin}/api/rpc/canvas/getPublicCanvasPublication", json=rpc_body)
    if pub_resp.status_code == 200:
        body = pub_resp.json()
        if isinstance(body.get("data"), dict):
            publication = body["data"]

    if not snapshot:
        html_resp = client.get(source_url)
        html_resp.raise_for_status()
        snapshot = _extract_rq_snapshot_from_html(html_resp.text)

    if not snapshot:
        raise RuntimeError(f"无法获取新片场 Shotlab 画布快照数据: {source_url}")

    return snapshot, publication


def _atomic_stream_download(
    client: httpx.Client,
    target_url: str,
    dest_stem: Path,
    default_ext: str,
) -> Path:
    with client.stream("GET", target_url) as resp:
        resp.raise_for_status()
        mime = resp.headers.get("content-type", "").partition(";")[0].lower().strip()
        url_ext = Path(urlsplit(target_url).path).suffix.lower()
        if url_ext in {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".mp3", ".wav"}:
            ext = ".jpg" if url_ext == ".jpeg" else url_ext
        else:
            guessed = mimetypes.guess_extension(mime) if mime and mime != "application/octet-stream" else None
            ext = ".jpg" if guessed == ".jpe" else (guessed or default_ext)
        final_path = dest_stem.with_suffix(ext)
        part_path = dest_stem.with_suffix(ext + ".part")
        try:
            with part_path.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=262144):
                    fh.write(chunk)
            if not part_path.stat().st_size:
                raise RuntimeError(f"下载文件为空: {target_url}")
            part_path.replace(final_path)
        finally:
            part_path.unlink(missing_ok=True)
        return final_path


def build_xpc_canvas_dag(
    project_id: str,
    source_url: str,
    snapshot: dict[str, Any],
    publication: dict[str, Any],
) -> dict[str, Any]:
    raw_tree = snapshot.get("tree_nodes")
    if isinstance(raw_tree, str):
        tree = json.loads(raw_tree) if raw_tree.strip() else {"nodes": [], "edges": []}
    elif isinstance(raw_tree, dict):
        tree = raw_tree
    else:
        tree = {"nodes": [], "edges": []}

    raw_nodes = tree.get("nodes") or []
    raw_edges = tree.get("edges") or []
    node_by_id = {n["id"]: n for n in raw_nodes if isinstance(n, dict) and n.get("id")}

    in_edges: dict[str, list[str]] = defaultdict(list)
    out_edges: dict[str, list[str]] = defaultdict(list)
    lineage_counter: Counter[str] = Counter()

    def _edge_node_tag(nid: str) -> str:
        n = node_by_id.get(nid) or {}
        if nid.startswith("node_grid_split_"):
            return "upload-node[grid_split_cell]"
        nt = n.get("type") or "unknown"
        gt = ((n.get("data") or {}).get("generate_type")) or ""
        return f"{nt}({gt})" if gt else nt

    for e in raw_edges:
        src = e.get("source")
        tgt = e.get("target")
        if not src or not tgt:
            continue
        out_edges[src].append(tgt)
        in_edges[tgt].append(src)
        lineage_counter[f"{_edge_node_tag(src)} -> {_edge_node_tag(tgt)}"] += 1

    type_counter: Counter[str] = Counter()
    model_counter: Counter[str] = Counter()
    normalized_nodes: list[dict[str, Any]] = []
    clip_trims: list[dict[str, Any]] = []

    for n in raw_nodes:
        nid = n.get("id") or ""
        ntype = n.get("type") or "unknown"
        data = n.get("data") or {}
        params = data.get("params") or {}
        gtype = data.get("generate_type") or params.get("generate_type") or ""
        label = data.get("label") or data.get("defaultLabel") or nid

        key_tag = "upload-node[grid_split_cell]" if nid.startswith("node_grid_split_") else (
            f"{ntype}({gtype})" if gtype else ntype
        )
        type_counter[key_tag] += 1

        vendor = params.get("vendor") or ""
        model = params.get("model") or ""
        if vendor or model:
            model_counter[f"{vendor}/{model}".strip("/")] += 1

        media_info = resolve_xpc_node_media(n)
        prompt = (data.get("prompt") or params.get("prompt") or "").strip()

        trim_info = None
        if ntype == "clip-video-node":
            start_sec = params.get("startSec")
            end_sec = params.get("endSec")
            dur_sec = params.get("duration")
            trim_info = {
                "start_sec": round(float(start_sec), 3) if start_sec is not None else None,
                "end_sec": round(float(end_sec), 3) if end_sec is not None else None,
                "duration_sec": round(float(dur_sec), 3) if dur_sec is not None else None,
            }
            clip_trims.append(
                {
                    "node_id": nid,
                    "label": label,
                    "from_nodes": [
                        (node_by_id[s].get("data") or {}).get("label") or s
                        for s in in_edges.get(nid, [])
                        if s in node_by_id
                    ],
                    **trim_info,
                }
            )

        normalized_nodes.append(
            {
                "id": nid,
                "type": ntype,
                "generate_type": gtype,
                "is_grid_split_cell": media_info["is_grid_split_cell"],
                "label": label,
                "parent_id": n.get("parentId"),
                "position": n.get("position"),
                "state": data.get("state"),
                "vendor": vendor or None,
                "model": model or None,
                "mode": params.get("mode") or params.get("model_type") or None,
                "aspect_ratio": params.get("aspect_ratio"),
                "resolution": params.get("resolution"),
                "generate_audio": params.get("generate_audio"),
                "prompt": prompt or None,
                "reference_s3_urls": params.get("image_s3_urls") or [],
                "trim": trim_info,
                "generation_history_count": len(data.get("generation_history") or []),
                "media": {
                    "media_type": media_info["media_type"],
                    "media_url": media_info["media_url"],
                    "cover_url": media_info["cover_url"],
                    "width": media_info["width"],
                    "height": media_info["height"],
                    "duration": media_info["duration"],
                    "local_file": None,
                },
                "in_node_ids": in_edges.get(nid, []),
                "in_node_labels": [
                    (node_by_id[s].get("data") or {}).get("label") or s
                    for s in in_edges.get(nid, [])
                    if s in node_by_id
                ],
                "out_node_ids": out_edges.get(nid, []),
                "out_node_labels": [
                    (node_by_id[t].get("data") or {}).get("label") or t
                    for t in out_edges.get(nid, [])
                    if t in node_by_id
                ],
            }
        )

    groups: list[dict[str, Any]] = []
    for g in sorted(
        (x for x in normalized_nodes if x["type"] == "group"),
        key=lambda item: item["label"],
    ):
        children = [c for c in normalized_nodes if c["parent_id"] == g["id"]]
        c_counts = Counter(
            "grid_split_cell" if c["is_grid_split_cell"] else c["type"]
            for c in children
        )
        groups.append(
            {
                "id": g["id"],
                "label": g["label"],
                "child_count": len(children),
                "child_type_counts": dict(c_counts),
                "children": [
                    {"id": c["id"], "type": c["type"], "label": c["label"]}
                    for c in children
                ],
            }
        )

    work = snapshot.get("work") or {}
    master_video_url = (
        publication.get("media_preview_url")
        or resolve_xpc_s3_url(work.get("media_preview_s3_url"))
    )
    cover_s3 = work.get("cover_preview_s3_url")
    pub_cover = (publication.get("cover_preview_url") or snapshot.get("cover") or "").strip()
    master_cover_url = resolve_xpc_s3_url(cover_s3) or (
        pub_cover.split("?", 1)[0] if "iopstyle=" in pub_cover else pub_cover
    ) or None

    user_info = publication.get("user_info") or {}
    valid_starts = [c["start_sec"] for c in clip_trims if c.get("start_sec") is not None]
    valid_durs = [c["duration_sec"] for c in clip_trims if c.get("duration_sec") is not None]

    return {
        "platform": "xinpianchang_shotlab_canvas",
        "source_url": source_url,
        "project_id": project_id,
        "public_snapshot_id": snapshot.get("public_snapshot_id") or publication.get("public_snapshot_id"),
        "source_version": snapshot.get("source_version") or publication.get("source_version"),
        "synced_at": snapshot.get("synced_at") or publication.get("synced_at"),
        "created_at": publication.get("created_at"),
        "title": snapshot.get("name") or publication.get("title") or project_id,
        "author": {
            "user_id": snapshot.get("user_id") or publication.get("user_id"),
            "username": user_info.get("username") or "",
            "occupation": user_info.get("occupation") or "",
            "web_url": user_info.get("web_url") or "",
            "ip_location": user_info.get("ip_location") or "",
        },
        "count_like": publication.get("count_like"),
        "work": {
            "title": work.get("title") or publication.get("title") or "",
            "description": work.get("description") or publication.get("description") or "",
            "media_type": work.get("media_type") or publication.get("media_type") or "",
            "media_duration": work.get("media_duration") or publication.get("media_duration"),
            "master_video_url": master_video_url,
            "master_cover_url": master_cover_url,
        },
        "summary": {
            "total_nodes": len(normalized_nodes),
            "total_edges": len(raw_edges),
            "group_count": len(groups),
            "director_console_count": len(snapshot.get("director_consoles") or []),
            "workflow_count": len(snapshot.get("workflows") or []),
            "node_type_counts": dict(type_counter.most_common()),
            "edge_lineage_counts": dict(lineage_counter.most_common()),
            "model_usage_counts": dict(model_counter.most_common()),
            "clip_trim_summary": {
                "clip_count": len(clip_trims),
                "total_trimmed_duration_sec": round(sum(valid_durs), 3),
                "min_start_offset_sec": round(min(valid_starts), 3) if valid_starts else None,
                "avg_start_offset_sec": round(sum(valid_starts) / len(valid_starts), 3) if valid_starts else None,
            },
        },
        "groups": groups,
        "clip_trims": clip_trims,
        "nodes": normalized_nodes,
        "edges": raw_edges,
    }


def render_xpc_canvas_markdown(dag: dict[str, Any]) -> str:
    """Render a clean 2-column-compliant Markdown blueprint from a normalized canvas DAG."""
    author = dag.get("author") or {}
    work = dag.get("work") or {}
    summary = dag.get("summary") or {}
    lines: list[str] = [
        f"# {dag.get('title') or dag['project_id']}（Shotlab AI 画布拆解清单）",
        "",
        "## 1. 画布元数据",
        "",
        "| 字段 | 取值 |",
        "| :--- | :--- |",
        f"| `project_id` | `{dag['project_id']}` |",
        f"| `public_snapshot_id` | `{dag.get('public_snapshot_id') or ''}`（版本 `v{dag.get('source_version') or ''}`） |",
        f"| 作者 | {author.get('username') or '未知'}（UID `{author.get('user_id') or ''}` · {author.get('occupation') or '创作者'}） |",
        f"| 同步时间 | `{dag.get('synced_at') or ''}` |",
        f"| 成片规格 | `{work.get('media_type') or 'none'}` · 时长 `{work.get('media_duration') or 0}s` |",
        f"| 拓扑规模 | `{summary.get('total_nodes', 0)}` 节点 / `{summary.get('total_edges', 0)}` 有向边 / `{summary.get('group_count', 0)}` 分组 |",
        "",
        "## 2. 节点分型与边流向统计",
        "",
        "### 2.1 节点分型计数",
        "",
        "| 节点类型 | 数量 |",
        "| :--- | :--- |",
    ]
    for k, v in (summary.get("node_type_counts") or {}).items():
        lines.append(f"| `{k}` | `{v}` |")

    lines.extend(
        [
            "",
            "### 2.2 有向边流向模式",
            "",
            "| 边流向（上游 -> 下游） | 数量 |",
            "| :--- | :--- |",
        ]
    )
    for k, v in (summary.get("edge_lineage_counts") or {}).items():
        lines.append(f"| `{k}` | `{v}` |")

    if summary.get("model_usage_counts"):
        lines.extend(
            [
                "",
                "### 2.3 模型调用分布",
                "",
                "| 供应商与模型标识 | 节点数 |",
                "| :--- | :--- |",
            ]
        )
        for k, v in (summary.get("model_usage_counts") or {}).items():
            lines.append(f"| `{k}` | `{v}` |")

    if dag.get("groups"):
        lines.extend(["", "## 3. 分组模块化结构", ""])
        for g in dag["groups"]:
            dist = ", ".join(f"`{k}`×{v}" for k, v in (g.get("child_type_counts") or {}).items())
            lines.append(f"- **{g['label']}**（`{g['id']}`）：共 `{g['child_count']}` 个子节点（{dist}）。")

    img_nodes = [n for n in dag["nodes"] if n["type"] == "image-node"]
    if img_nodes:
        lines.extend(["", "## 4. 图像生成节点与提示词", ""])
        for idx, n in enumerate(img_nodes, start=1):
            lines.extend(
                [
                    f"### 4.{idx} {n['label']}",
                    "",
                    f"- **节点 ID**：`{n['id']}`",
                    f"- **模型参数**：`{n.get('vendor') or ''}/{n.get('model') or ''}` · 比例 `{n.get('aspect_ratio') or ''}` · 分辨率 `{n.get('resolution') or ''}`",
                    f"- **上游输入**：{', '.join(n['in_node_labels']) or '无'}",
                    f"- **下游节点数**：`{len(n['out_node_ids'])}`",
                    "",
                    "```text",
                    n.get("prompt") or "",
                    "```",
                    "",
                ]
            )

    vid_nodes = [n for n in dag["nodes"] if n["type"] == "video-node"]
    if vid_nodes:
        lines.extend(["## 5. 视频生成节点与分秒脚本提示词", ""])
        for idx, n in enumerate(vid_nodes, start=1):
            lines.extend(
                [
                    f"### 5.{idx} {n['label']}",
                    "",
                    f"- **节点 ID**：`{n['id']}`",
                    f"- **模型参数**：`{n.get('vendor') or ''}/{n.get('model') or ''}` · 模式 `{n.get('mode') or ''}` · 时长 `{(n.get('media') or {}).get('duration') or ''}` · 分辨率 `{n.get('resolution') or ''}` · 原生音轨 `{n.get('generate_audio')}`",
                    f"- **上游参考**：{', '.join(n['in_node_labels']) or '无'}（参考图槽位数 `{len(n.get('reference_s3_urls') or [])}`）",
                    f"- **下游流向**：{', '.join(n['out_node_labels']) or '未接线候选'}",
                    "",
                    "```text",
                    n.get("prompt") or "",
                    "```",
                    "",
                ]
            )

    if dag.get("clip_trims"):
        trim_sum = summary.get("clip_trim_summary") or {}
        lines.extend(
            [
                "## 6. 画布内视频剪裁区间（Clip Video Nodes）",
                "",
                f"共 `{trim_sum.get('clip_count', 0)}` 段裁剪节点，累计有效时长 `{trim_sum.get('total_trimmed_duration_sec', 0)}s`，平均起始裁剪偏移 `{trim_sum.get('avg_start_offset_sec') or 0}s`：",
                "",
            ]
        )
        for c in dag["clip_trims"]:
            src_txt = ", ".join(c.get("from_nodes") or []) or "未知上游"
            lines.append(
                f"- **{c['label']}**（源自 `{src_txt}`）：截取 `{c.get('start_sec')}s .. {c.get('end_sec')}s`（有效时长 `{c.get('duration_sec')}s`）。"
            )

    return "\n".join(lines).rstrip() + "\n"


def download_xpc_canvas(
    url: str,
    directory: Path,
    research: bool = False,
    canvas_assets: str = "auto",
    collect_evidence_fn=None,
    extract_frame_fn=None,
) -> dict[str, Any]:
    """Download Shotlab public AI Canvas JSON topology, Markdown blueprint, master video, and node assets."""
    project_id = match_xpc_canvas_project_id(url)
    if not project_id:
        raise ValueError(f"Unsupported Xinpianchang Shotlab Canvas URL: {url}")

    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    headers = {"Referer": XPC_REFERER, "Origin": origin, "User-Agent": XPC_UA}

    effective_assets = "key" if canvas_assets == "auto" else canvas_assets

    with httpx.Client(follow_redirects=True, timeout=120, headers=headers) as client:
        snapshot, publication = fetch_xpc_canvas_payloads(client, origin, project_id, url)

        # Parse tree_nodes inline inside saved snapshot JSON so it is directly inspectable
        snapshot_parsed = dict(snapshot)
        if isinstance(snapshot_parsed.get("tree_nodes"), str):
            try:
                snapshot_parsed["tree_nodes"] = json.loads(snapshot_parsed["tree_nodes"])
            except json.JSONDecodeError:
                pass
        full_raw = {"snapshot": snapshot_parsed, "publication": publication}
        snapshot_path = directory / f"{project_id}.snapshot.json"
        snapshot_path.write_text(
            json.dumps(full_raw, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )

        dag = build_xpc_canvas_dag(project_id, url, snapshot_parsed, publication)

        files: dict[str, Any] = {"snapshot": str(snapshot_path)}

        work = dag["work"]
        if work.get("master_cover_url"):
            cover_path = _atomic_stream_download(
                client,
                work["master_cover_url"],
                directory / f"{project_id}_cover",
                ".png",
            )
            files["cover"] = str(cover_path)

        if work.get("master_video_url"):
            video_path = _atomic_stream_download(
                client,
                work["master_video_url"],
                directory / f"{project_id}_master",
                ".mp4",
            )
            files["video"] = str(video_path)

        node_files: list[dict[str, str]] = []
        if effective_assets in ("key", "all"):
            tasks_to_fetch: list[tuple[int, dict[str, Any], Path, str]] = []
            for idx, n in enumerate(dag["nodes"], start=1):
                media = n["media"]
                murl = media.get("media_url")
                if not murl:
                    continue
                if effective_assets == "key" and n["is_grid_split_cell"]:
                    continue
                if n["is_grid_split_cell"]:
                    sub_folder = "grid_splits"
                elif n["type"] == "upload-node":
                    sub_folder = "anchors_and_frames"
                elif n["type"] == "image-node":
                    sub_folder = "generated_images"
                elif n["type"] == "video-node":
                    sub_folder = "generated_videos"
                elif n["type"] == "clip-video-node":
                    sub_folder = "trimmed_clips"
                else:
                    sub_folder = "other"

                cat_dir = directory / "nodes" / sub_folder
                cat_dir.mkdir(parents=True, exist_ok=True)
                stem = cat_dir / f"{idx:03d}_{_clean_label(n['label'], n['id'])}"
                default_ext = ".mp4" if media.get("media_type") == "video" else ".png"
                tasks_to_fetch.append((idx, n, stem, default_ext))

            def _worker(item: tuple[int, dict[str, Any], Path, str]) -> tuple[dict[str, Any], Path]:
                _, node_item, dst_stem, def_ext = item
                saved = _atomic_stream_download(client, node_item["media"]["media_url"], dst_stem, def_ext)
                return node_item, saved

            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = [pool.submit(_worker, item) for item in tasks_to_fetch]
                for fut in as_completed(futures):
                    node_obj, saved_path = fut.result()
                    rel_posix = saved_path.relative_to(directory).as_posix()
                    node_obj["media"]["local_file"] = rel_posix
                    node_files.append(
                        {
                            "node_id": node_obj["id"],
                            "type": node_obj["type"],
                            "label": node_obj["label"],
                            "file": str(saved_path),
                        }
                    )
            node_files.sort(key=lambda item: item["file"])
            files["node_assets"] = node_files

        dag_path = directory / f"{project_id}.dag.json"
        dag_path.write_text(
            json.dumps(dag, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        canvas_md_path = directory / f"{project_id}.canvas.md"
        canvas_md_path.write_text(
            render_xpc_canvas_markdown(dag),
            encoding="utf-8",
            newline="\n",
        )
        files["dag"] = str(dag_path)
        files["canvas_md"] = str(canvas_md_path)

    manifest: dict[str, Any] = {
        "source_url": url,
        "platform": "xinpianchang_shotlab_canvas",
        "project_id": project_id,
        "public_snapshot_id": dag.get("public_snapshot_id"),
        "title": dag.get("title"),
        "author": (dag.get("author") or {}).get("username"),
        "canvas_assets_mode": effective_assets,
        "summary": dag["summary"],
        "files": files,
    }
    if research:
        research_info: dict[str, Any] = {
            "canvas_md": files["canvas_md"],
            "dag": files["dag"],
            "snapshot": files["snapshot"],
            "node_assets_count": len(node_files),
        }
        if "video" in files and collect_evidence_fn and extract_frame_fn:
            research_info["master_video_evidence"] = collect_evidence_fn(
                {"video": files["video"]},
                directory,
                extract_frame_fn,
            )
        manifest["research"] = research_info
    return manifest
