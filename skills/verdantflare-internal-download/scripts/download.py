"""Download an HTTP resource or resolve a media platform share."""
import argparse
import json
import mimetypes
import os
import re
from email.message import Message
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import unquote, urlsplit

import httpx

from mk_video_download import (
    classify_platform_and_category, execute_download, extract_first_url,
    extract_preview_frame, parse_media_input, sanitize_filename,
)
from research_media import collect_evidence
from xpc_canvas import download_xpc_canvas, match_xpc_canvas_project_id

HUB_RESOURCE_RE = re.compile(
    r"^/(?:prompts/(?:videos|images|knowledge)|resources)/(res_[A-Za-z0-9_]+)(?:/.*)?$"
)


def resolve_vf_hub_token():
    keys = ("HUB_MCP_BEARER_TOKEN", "VF_HUB_MCP_TOKEN", "HUB_MCP_TOKEN", "VERDANTFLARE_HUB_TOKEN")
    for key in keys:
        val = os.environ.get(key, "").strip()
        if val:
            return val
    # Fallback: scan current working directory and parent .env files for token without printing secrets.
    cwd = Path.cwd().resolve()
    for base in (cwd, *cwd.parents[:3]):
        env_file = base / ".env"
        if not env_file.is_file():
            continue
        try:
            for line in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                if k.strip() in keys:
                    cleaned = v.strip().strip('"').strip("'")
                    if cleaned:
                        return cleaned
        except OSError:
            continue
    return ""


def download_vf_hub_resource(url, directory, research):
    parts = urlsplit(url)
    match = HUB_RESOURCE_RE.match(parts.path)
    if not match:
        raise ValueError(f"Unsupported VF Hub resource URL: {url}")
    resource_id = match.group(1)
    origin = f"{parts.scheme}://{parts.netloc}"
    token = resolve_vf_hub_token()
    if not token:
        raise RuntimeError(
            "缺少 VF Hub MCP Bearer Token：请设置环境变量 VF_HUB_MCP_TOKEN（或在工作区根目录 .env 中配置 VF_HUB_MCP_TOKEN）后再拉取 Hub 创意资产。"
        )
    headers = {"Authorization": f"Bearer {token}"}
    with httpx.Client(follow_redirects=True, timeout=120, headers=headers) as client:
        meta_resp = client.get(f"{origin}/api/control/mcp/resources/{resource_id}")
        meta_resp.raise_for_status()
        meta = meta_resp.json()

        meta_path = directory / f"{resource_id}.meta.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

        prompt_lines = [
            f"# {meta.get('title') or resource_id}",
            "",
            f"- **resource_id**: `{resource_id}`",
            f"- **media_type**: `{meta.get('mediaType', '')}`",
            f"- **subject_category**: `{meta.get('subjectCategory', '')}`",
            f"- **aspect_ratio**: `{meta.get('aspectRatio', '')}`",
            f"- **source_author**: `{meta.get('sourceAuthor', '')}`",
            f"- **source_url**: {meta.get('sourceUrl', '')}",
            "",
            "## 提示词（Prompt）",
            "",
            meta.get("prompt", ""),
        ]
        if meta.get("analysisSummary"):
            prompt_lines.extend(["", "## 镜头与画面拆解（Analysis）", "", meta["analysisSummary"]])
        prompt_path = directory / f"{resource_id}.prompt.md"
        prompt_path.write_text("\n".join(prompt_lines).strip() + "\n", encoding="utf-8")

        files = {"meta": str(meta_path), "prompt": str(prompt_path)}

        def save_media(rel_or_abs_url, stem, default_ext):
            if not rel_or_abs_url:
                return None
            target = rel_or_abs_url if rel_or_abs_url.startswith("http") else f"{origin}{rel_or_abs_url}"
            with client.stream("GET", target) as resp:
                resp.raise_for_status()
                mime = resp.headers.get("content-type", "").partition(";")[0].lower()
                ext = mimetypes.guess_extension(mime) or default_ext
                if ext == ".jpe":
                    ext = ".jpg"
                out_path = directory / f"{stem}{ext}"
                with out_path.open("wb") as fh:
                    for chunk in resp.iter_bytes():
                        fh.write(chunk)
                return str(out_path)

        cover_path = save_media(meta.get("imageUrl"), f"{resource_id}_cover", ".jpg")
        if cover_path:
            files["cover"] = cover_path

        video_path = save_media(meta.get("videoUrl"), f"{resource_id}", ".mp4")
        if video_path:
            files["video"] = video_path

        items = meta.get("items") or []
        if len(items) > 1:
            item_paths = []
            for idx, item in enumerate(items, start=1):
                p = save_media(item.get("imageUrl"), f"{resource_id}_item_{idx:02d}", ".png")
                if p:
                    item_paths.append(p)
            if item_paths:
                files["items"] = item_paths

    manifest = {
        "source_url": url,
        "platform": "vf_hub_creative_resource",
        "resource_id": resource_id,
        "title": meta.get("title", ""),
        "media_type": meta.get("mediaType", ""),
        "subject_category": meta.get("subjectCategory", ""),
        "files": files,
    }
    if research and "video" in files:
        manifest["research"] = collect_evidence({"video": files["video"]}, directory, extract_preview_frame)
    elif research:
        manifest["research"] = {"prompt": files["prompt"], "meta": files["meta"]}
    return manifest


def download_file(url, directory, research):
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        headers = Message()
        headers["Content-Disposition"] = response.headers.get("content-disposition", "")
        mime = response.headers.get("content-type", "").partition(";")[0].lower()
        raw_name = headers.get_filename() or unquote(response.url.path.split("/")[-1])
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", (raw_name or "download"))[:150].strip(" .")
        name = name or "download"
        if not Path(name).suffix:
            name += mimetypes.guess_extension(mime) or ".bin"
        # A fixed prefix also keeps Windows device names and manifest names distinct.
        path = directory / ("resource_" + name)
        partial = directory / "transfer.part"
        try:
            with partial.open("xb") as output:
                for chunk in response.iter_bytes():
                    output.write(chunk)
            partial.replace(path)
        finally:
            partial.unlink(missing_ok=True)
    manifest = {"source_url": url, "content_type": mime, "file": str(path), "bytes": path.stat().st_size}
    if research:
        if mime.startswith("video/") or path.suffix.lower() in {".mp4", ".webm", ".mov", ".mkv"}:
            manifest["research"] = collect_evidence({"video": str(path)}, directory, extract_preview_frame)
        else:
            manifest["research"] = {"document": str(path), "content_type": mime}
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("./.gdrive/downloads"))
    parser.add_argument("--research", action="store_true")
    parser.add_argument("--mode", choices=["auto", "file", "media"], default="auto")
    parser.add_argument(
        "--canvas-assets",
        choices=["auto", "none", "key", "all"],
        default="auto",
        help="新片场 Shotlab AI 画布节点素材落盘档位：none 仅存拓扑与成片，key（默认）存核心锚点/生图/生视频/裁剪节点，all 额外落盘全部九宫格拆分子图",
    )
    args = parser.parse_args()
    url = extract_first_url(args.input)
    parts = urlsplit(url)
    host = parts.hostname
    if not host or parts.scheme not in {"http", "https"}:
        parser.error("需要 HTTP(S) 地址")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    directory = Path(mkdtemp(prefix=sanitize_filename(host) + "_", dir=args.output_dir.resolve()))
    if host.endswith("verdantflare.ai") and HUB_RESOURCE_RE.match(parts.path):
        manifest = download_vf_hub_resource(url, directory, args.research)
    elif args.mode != "file" and match_xpc_canvas_project_id(url):
        manifest = download_xpc_canvas(
            url,
            directory,
            research=args.research,
            canvas_assets=args.canvas_assets,
            collect_evidence_fn=collect_evidence,
            extract_frame_fn=extract_preview_frame,
        )
    else:
        _, platform = classify_platform_and_category(url)
        if args.mode == "media" or (args.mode == "auto" and platform != "ytdlp_generic"):
            manifest = execute_download(parse_media_input(args.input), directory)
            if args.research:
                manifest["research"] = collect_evidence(manifest["files"], directory, extract_preview_frame)
        else:
            manifest = download_file(url, directory, args.research)
    index = directory / "manifest.json"
    index.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(index)


if __name__ == "__main__":
    main()
