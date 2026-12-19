#!/usr/bin/env python3
"""AST-based R&D plan classifier, scaffolder, and human decision record checker."""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
MD = MarkdownIt("commonmark").enable("table")
MD.validateLink = lambda target: True

SLUG_RE = re.compile(r"^[a-z0-9]+(?:[.-][a-z0-9]+)*$")
HEADER_KV_RE = re.compile(r"^(?:-\s+)?(?:\*\*)?([^：:*\n#`]+?)(?:\*\*)?[：:]\s*(.*)$")
TASK_RE = re.compile(r"^-\s+\[([ xX])\]\s+(T\d+(?:\.\d+)?(?:-r\d+)?)[：:]\s*(.+)$")
PROGRESS_SUMMARY_RE = re.compile(r"完成\s*(?:\*\*)?(\d+)\s*/\s*(\d+)\s*项")
STAGE_COUNT_RE = re.compile(r"[（(](\d+)\s*/\s*(\d+)[）)]")
COMPLEX_STAGES = (
    ("T1", "完善计划与方案"),
    ("T2", "分析影响范围"),
    ("T3", "实施子计划"),
    ("T4", "工程自测与交付准备"),
    ("T5", "人工最终验收"),
)
KNOWN_AGENTS = ("Claude", "Codex", "Gemini", "Grok")
PRUNE_WALK_DIRS = {
    ".git",
    ".tmp",
    ".gdrive",
    ".output",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
}
APPROVAL_NEGATION_RE = re.compile(
    r"不同意|不予同意|不批准|不予批准|不通过|不予通过|不核签|不予核签|未批准|未通过|未同意|未核签|"
    r"尚未|暂不|暂缓|暂停|搁置|延期|推迟|拒绝|否决|驳回|退回|打回|撤回|撤销|作废|失效|"
    r"待定|待审批|待批准|待通过|待核签|待复议|仅记录|候选摘要|仅作候选|草拟待批|假定批准|拟批准|拟通过"
)
APPROVAL_AFFIRM_RE = re.compile(r"(?<![不未勿莫非无免难待拟缓])(?:批准|通过|核签|同意)")
NEGATION_SPAN_RE = re.compile(
    r"(?:不涉及|无需|不需要|不修改|不含|免除|不触及|不改动|不新建|不破坏|不改变|无|非|未涉及)[^，。！？；,\n]{0,26}"
)
AUTHOR_ACTION_RE = re.compile(r"编制|实现|执行|修改|新建|升级|开发|编码|扫描|重制|取证|实跑|制作|起草|生成|同步|统筹|落地")


@dataclass
class TaskItem:
    task_id: str
    stage_index: int
    checked: bool
    title: str
    line: int
    doc_links: list[str] = field(default_factory=list)
    progress_links: list[str] = field(default_factory=list)
    progress_raw: str = ""


@dataclass
class HeadingItem:
    level: int
    title: str
    line: int
    end_line: int


@dataclass
class ParsedDoc:
    path: Path
    text: str
    lines: list[str]
    h1: str
    header_fields: dict[str, str]
    duplicate_keys: list[str]
    headings: list[HeadingItem]
    fences: list[tuple[str, str, int]]
    links: list[tuple[str, int]]
    images: list[tuple[str, int]]
    tasks: list[TaskItem]
    code_lines: set[int] = field(default_factory=set)
    linked_images: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class Issue:
    code: str
    message: str
    path: str = ""
    line: int = 0


def canon_lines(text: str) -> str:
    s = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip(" \t") for line in s.split("\n")).strip("\n")


def inline_plain(token) -> str:
    return "".join(c.content for c in (token.children or []) if c.type in ("text", "code_inline", "image"))


def extract_md_links(line: str) -> list[str]:
    cleaned = re.sub(r"(`+).+?\1", "", line)
    results = []
    for raw in re.findall(r"\]\(([^)]+)\)", cleaned):
        parts = urlsplit(raw.strip().strip("<>"))
        if not parts.scheme and parts.path:
            results.append(unquote(parts.path))
    return results


class EmbeddedImages(HTMLParser):
    def __init__(self, start_line: int):
        super().__init__()
        self.start_line = start_line
        self.images: list[tuple[str, int]] = []
        self.originals: list[tuple[str, int]] = []
        self.href = ""

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "a":
            self.href = fields.get("href") or ""
        if tag == "img" and fields.get("src"):
            source = fields["src"]
            line = self.start_line + self.getpos()[0] - 1
            self.images.append((source, line))
            suffix = Path(unquote(urlsplit(self.href).path)).suffix.lower()
            if self.href != source and suffix in {".svg", ".png", ".webp", ".jpg", ".jpeg"}:
                self.originals.append((self.href, line))

    def handle_endtag(self, tag):
        if tag == "a":
            self.href = ""


def parse_doc_text(raw: str, path: Path) -> ParsedDoc:
    norm = raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    tokens = MD.parse(norm)

    code_line_set: set[int] = set()
    fences: list[tuple[str, str, int]] = []
    links: list[tuple[str, int]] = []
    images: list[tuple[str, int]] = []
    linked_images: list[tuple[str, int]] = []
    raw_headings: list[tuple[int, str, int]] = []
    h1 = ""

    for idx, tok in enumerate(tokens):
        if tok.type in ("fence", "code_block") and tok.map:
            for ln in range(tok.map[0], tok.map[1]):
                code_line_set.add(ln)
            if tok.type == "fence":
                fences.append((tok.info.strip(), tok.content, tok.map[0] + 1))
        elif tok.type == "heading_open":
            lvl = int(tok.tag[1:])
            ln = (tok.map[0] + 1) if tok.map else 1
            title = inline_plain(tokens[idx + 1]).strip()
            if lvl == 1 and not h1:
                h1 = title
            raw_headings.append((lvl, title, ln))
        elif tok.type in ("html_block", "inline"):
            ln = (tok.map[0] + 1) if tok.map else 1
            markup = tok.content
            if tok.type == "inline":
                children = tok.children or []
                for child in children:
                    if child.type == "link_open" and child.attrGet("href"):
                        links.append((child.attrGet("href"), ln))
                if not any(child.type in ("image", "html_inline") for child in children):
                    continue
                markup = MD.renderer.renderInline(children, MD.options, {})
            parser = EmbeddedImages(ln)
            parser.feed(markup)
            parser.close()
            images.extend(parser.images)
            linked_images.extend(parser.originals)

    headings: list[HeadingItem] = []
    for i, (lvl, title, start_ln) in enumerate(raw_headings):
        end_ln = len(lines)
        for next_lvl, _, next_ln in raw_headings[i + 1 :]:
            if next_lvl <= lvl:
                end_ln = next_ln - 1
                break
        headings.append(HeadingItem(level=lvl, title=title, line=start_ln, end_line=end_ln))

    first_h2_idx = len(lines)
    for h in headings:
        if h.level == 2:
            first_h2_idx = h.line - 1
            break

    header_fields: dict[str, str] = {}
    duplicate_keys: list[str] = []
    for idx in range(first_h2_idx):
        if idx in code_line_set:
            continue
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = HEADER_KV_RE.match(stripped)
        if m:
            key = m.group(1).strip()
            val = m.group(2).strip()
            if key in header_fields:
                duplicate_keys.append(key)
            header_fields[key] = val

    tasks: list[TaskItem] = []
    ch5 = next((h for h in headings if h.level == 2 and h.title.startswith("5.")), None)
    if ch5:
        current_stage = 0
        current_task: TaskItem | None = None
        for idx in range(ch5.line, ch5.end_line):
            if idx in code_line_set:
                continue
            raw_ln = lines[idx]
            s_ln = raw_ln.strip()
            h3_m = re.match(r"^###\s+5\.(\d+)\b", s_ln)
            if h3_m:
                current_stage = int(h3_m.group(1))
                current_task = None
                continue
            t_m = TASK_RE.match(s_ln)
            if t_m and not raw_ln.startswith("  "):
                current_task = TaskItem(
                    task_id=t_m.group(2),
                    stage_index=current_stage,
                    checked=(t_m.group(1).lower() == "x"),
                    title=t_m.group(3).strip(),
                    line=idx + 1,
                )
                tasks.append(current_task)
                continue
            if current_task and raw_ln.startswith("  - "):
                sub = raw_ln.strip()[2:].strip()
                if sub.startswith("关联文档：") or sub.startswith("关联文档:"):
                    current_task.doc_links.extend(extract_md_links(sub))
                elif sub.startswith("关联进展：") or sub.startswith("关联进展:"):
                    current_task.progress_raw = sub.split("：", 1)[-1].split(":", 1)[-1].strip()
                    current_task.progress_links.extend(extract_md_links(sub))

    return ParsedDoc(
        path=path,
        text=norm,
        lines=lines,
        h1=h1,
        header_fields=header_fields,
        duplicate_keys=duplicate_keys,
        headings=headings,
        fences=fences,
        links=links,
        images=images,
        linked_images=linked_images,
        tasks=tasks,
        code_lines=code_line_set,
    )


def parse_doc(path: Path) -> ParsedDoc:
    return parse_doc_text(path.read_text(encoding="utf-8-sig"), path)


def section_slice(doc: ParsedDoc, level: int, prefix: str, *, skip_fences: bool = False) -> str:
    for h in doc.headings:
        if h.level == level and h.title.startswith(prefix):
            if not skip_fences:
                return "\n".join(doc.lines[h.line : h.end_line])
            return "\n".join(
                doc.lines[idx]
                for idx in range(h.line, h.end_line)
                if idx not in doc.code_lines
            )
    return ""


def strip_fences(text: str) -> str:
    out, in_fence = [], False
    for ln in text.splitlines():
        if ln.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append(ln)
    return "\n".join(out)


def classify_content(text: str, *, plan_doc: ParsedDoc | None = None, ignore_header_level: bool = False) -> dict:
    clean = strip_fences(text)
    if ignore_header_level:
        clean = re.sub(r"^(?:-\s+)?(?:\*\*)?计划等级(?:\*\*)?[：:].*$", "", clean, flags=re.MULTILINE)

    clauses = re.split(r"[。！？；.!?;，,\n]+", clean)
    positive_clauses = [NEGATION_SPAN_RE.sub("", c) for c in clauses]
    joined = " | ".join(positive_clauses)

    score = 0
    matched: list[str] = []

    if not ignore_header_level and plan_doc and plan_doc.header_fields.get("计划等级") == "复杂研发计划":
        score += 100
        matched.append("header_complex_level")
    elif re.search(r"复杂研发计划|按复杂计划管控|标记为复杂计划", joined):
        score += 100
        matched.append("explicit_complex_mandate")

    ext_repos = set()
    if plan_doc:
        # Compare links from the same base before and after archival. From
        # docs/archive/plan, ../../design still points inside docs.
        archived = plan_doc.path.parent.parts[-3:] == ("docs", "archive", "plan")
        for href, _ in plan_doc.links:
            url = urlsplit(href)
            if url.scheme or url.netloc or not url.path:
                continue
            p = unquote(url.path)
            if archived and p.startswith("../"):
                p = posixpath.normpath(posixpath.join("archive", p))
            m = re.match(r"^(?:\.\./){2,}([a-zA-Z0-9._-]+)/", p)
            if m and m.group(1) not in {"docs", "agents", "scripts", ".gdrive"}:
                ext_repos.add(m.group(1))
    if (
        len(ext_repos) >= 2
        or re.search(r"跨仓|跨\s*\d+\s*个?(?:代码)?仓|多仓|多微服务", joined)
        or (re.search(r"新建(?:独立|完整)?技能", joined) and re.search(r"全局提示词", joined))
    ):
        score += 60
        matched.append("cross_repo_or_multidomain")

    if re.search(
        r"公共契约|docs/design/contracts/|状态机变更|并发(?:锁|仲裁)状态机|数据库\s*(?:Schema|表结构|迁移)|持久化数据模型|安全权限边界",
        joined,
    ):
        score += 60
        matched.append("contract_or_statemachine")

    if re.search(r"GPU\s*显存调度|跨宿主多进程|反作弊验真|集群滚动(?:状态)?切换", joined):
        score += 50
        matched.append("high_risk_anti_cheat")

    if plan_doc:
        cp_count = count_plan_checkpoints(plan_doc)
        if cp_count >= 2:
            score += 60
            matched.append("multiple_human_checkpoints")

    if score >= 50:
        level = "复杂研发计划"
        mode = "C2.complex"
    else:
        level = "简单计划"
        mode = "S1" if re.search(r"凭据|口令|人工确认|桌面体验|1\s*CP|S1-CP", joined) else "S0"

    return {
        "level": level,
        "recommended_mode": mode,
        "score": score,
        "matched_rules": matched,
    }


def count_plan_checkpoints(doc: ParsedDoc) -> int:
    h32 = next((h for h in doc.headings if h.level == 3 and h.title.startswith("3.2")), None)
    if not h32:
        return 0
    m = re.search(r"[（(](\d+)\s*个[）)]", h32.title)
    declared = int(m.group(1)) if m else 0
    sub_h4 = sum(1 for h in doc.headings if h.level == 4 and h32.line < h.line <= h32.end_line)
    return max(declared, sub_h4)


def rel_display(path: Path, repo_root: Path | None = None) -> str:
    try:
        if repo_root is not None:
            return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        pass
    home = Path.home().resolve()
    try:
        sub = path.resolve().relative_to(home).as_posix()
        return f"%USERPROFILE%/{sub}"
    except ValueError:
        return path.name


def infer_repo_root(plan_path: Path) -> Path:
    resolved = plan_path.resolve()
    parts = resolved.parts
    if len(parts) >= 4 and parts[-3:] == ("docs", "plan", resolved.name):
        return resolved.parents[2]
    if len(parts) >= 5 and parts[-4:] == ("docs", "archive", "plan", resolved.name):
        return resolved.parents[3]
    for parent in resolved.parents:
        if (parent / "docs" / "plan").is_dir() or (parent / ".git").exists():
            return parent
    return resolved.parent


def detect_git_repo_id(repo_root: Path) -> str:
    if not (repo_root / ".git").exists():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "remote", "get-url", "origin"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if proc.returncode != 0:
        return ""
    url = proc.stdout.strip()
    m = re.search(r"[:/]([^/:]+/[^/]+?)(?:\.git)?$", url)
    return m.group(1) if m else ""


def git_ever_had_plan_level(repo_root: Path, rel_posix: str) -> tuple[bool | None, str]:
    if not (repo_root / ".git").exists():
        return None, "目标仓库缺少 .git 元数据，无法核验存量计划双棘轮 Git 历史"
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "log", "-S", "计划等级：", "--oneline", "--", rel_posix],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return None, f"Git 历史核验执行异常: {type(exc).__name__}"
    if proc.returncode != 0:
        return None, f"Git 历史查询失败 (exit={proc.returncode})"
    return bool(proc.stdout.strip()), ""


def iter_repo_markdown_files(repo_root: Path) -> list[Path]:
    root_res = repo_root.resolve()
    found: list[Path] = []
    for cur_dir, dirnames, filenames in os.walk(root_res, topdown=True, followlinks=False):
        cur_path = Path(cur_dir)
        kept_dirs: list[str] = []
        for d in sorted(dirnames):
            if d in PRUNE_WALK_DIRS:
                continue
            sub_p = cur_path / d
            if sub_p.is_symlink():
                continue
            if cur_path != root_res and (sub_p / ".git").exists():
                continue
            kept_dirs.append(d)
        dirnames[:] = kept_dirs
        for fn in sorted(filenames):
            if not fn.lower().endswith(".md"):
                continue
            fp = cur_path / fn
            if fp.is_symlink():
                continue
            found.append(fp)
    return found


def git_earliest_commit_date(repo_root: Path, rel_posix: str) -> str:
    if not (repo_root / ".git").exists():
        return ""
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_root), "log", "--diff-filter=A", "--follow", "--format=%cs", "--", rel_posix],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=8,
            check=False,
        )
    except OSError:
        return ""
    dates = [ln.strip() for ln in proc.stdout.splitlines() if re.match(r"^\d{4}-\d{2}-\d{2}$", ln.strip())]
    return dates[-1] if dates else ""


def check_no_symlink_escape(root: Path, target: Path) -> None:
    root_abs = Path(root).absolute()
    if root_abs.is_symlink():
        raise ValueError(f"Root is a symlink: {root_abs}")
    root_res = root_abs.resolve()
    rel = target.absolute().relative_to(root_abs)
    cur = root_abs
    for part in rel.parts:
        cur = cur / part
        if cur.exists() and cur.is_symlink():
            raise ValueError(f"Symlink component rejected: {cur}")
        if cur.is_symlink():
            raise ValueError(f"Broken symlink component rejected: {cur}")
    if not target.resolve().is_relative_to(root_res):
        raise ValueError(f"Target escapes root: {target}")


def discover_linked_docs(
    repo_root: Path, plan_doc: ParsedDoc, archived: bool = False
) -> tuple[Path | None, list[ParsedDoc], list[ParsedDoc]]:
    plan_res = plan_doc.path.resolve()
    design_path: Path | None = None
    for href, _ in plan_doc.links:
        u = urlsplit(href.strip())
        if u.scheme or not u.path:
            continue
        cand = (plan_doc.path.parent / unquote(u.path)).resolve()
        if cand.suffix.lower() != ".md" or cand.name in {"AGENTS.md", "README.md"}:
            continue
        try:
            rel = cand.relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            continue
        if rel.startswith("docs/design/") or rel.startswith("docs/archive/design/"):
            design_path = cand
            break

    rev_dir = repo_root / ("docs/archive/reviews" if archived else "docs/reviews")
    acc_dir = repo_root / ("docs/archive/acceptance" if archived else "docs/acceptance")
    reviews: list[ParsedDoc] = []
    accepts: list[ParsedDoc] = []

    if rev_dir.is_dir():
        for f in rev_dir.glob("*.md"):
            if f.name in {"AGENTS.md", "README.md"}:
                continue
            d = parse_doc(f)
            raw_link = d.header_fields.get("关联计划", "")
            for lk in extract_md_links(raw_link):
                if (f.parent / lk).resolve() == plan_res:
                    reviews.append(d)
                    break

    if acc_dir.is_dir():
        for f in acc_dir.glob("*.md"):
            if f.name in {"AGENTS.md", "README.md"}:
                continue
            d = parse_doc(f)
            raw_link = d.header_fields.get("关联计划", "")
            for lk in extract_md_links(raw_link):
                if (f.parent / lk).resolve() == plan_res:
                    accepts.append(d)
                    break

    return design_path, reviews, accepts


def _strip_md_link_urls(text: str) -> str:
    return re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text).replace("`", "")


def iter_ch7_human_entries(doc: ParsedDoc) -> list[tuple[str, str, str]]:
    ch7 = section_slice(doc, 2, "7.", skip_fences=True)
    if not ch7:
        return []
    entries: list[str] = []
    for ln in ch7.splitlines():
        if ln.startswith("- "):
            entries.append(ln)
        elif entries and (ln.startswith("  ") or ln.startswith("\t")) and ln.strip():
            entries[-1] += " " + ln.strip()
    out: list[tuple[str, str, str]] = []
    for item in entries:
        m = re.match(r"^-\s+(?:\*\*)?(A\d+)\s*[（(]([^）)]*)[）)](?:\*\*)?\s*[：:]\s*(.+)$", item.strip())
        if not m:
            continue
        aid, meta, body = m.group(1), m.group(2).strip(), m.group(3).strip()
        if any(re.search(rf"\b{ag}\b", meta, re.IGNORECASE) for ag in KNOWN_AGENTS):
            continue
        out.append((aid, meta, body))
    return out


def parse_ch7_human_approvals(doc: ParsedDoc) -> list[tuple[str, str, str]]:
    valid: list[tuple[str, str, str]] = []
    for aid, meta, body in iter_ch7_human_entries(doc):
        if not APPROVAL_AFFIRM_RE.search(meta) or APPROVAL_NEGATION_RE.search(meta) or "指示" in meta:
            continue
        prose = _strip_md_link_urls(body)
        if APPROVAL_NEGATION_RE.search(prose):
            continue
        valid.append((aid, meta, body))
    return valid


def has_affirmative_s1_approval(doc: ParsedDoc) -> bool:
    ch32 = section_slice(doc, 3, "3.2", skip_fences=True).replace("**", "")
    if "当前结论：已通过" not in ch32:
        return False
    cp_mode = doc.header_fields.get("管控模式", "").upper()
    wants_cp0 = ("CP0" in cp_mode) or ("CP0" in ch32 and "CP1" not in ch32)
    wants_cp1 = ("CP1" in cp_mode) or ("CP1" in ch32 and "CP0" not in ch32)
    if wants_cp0:
        cp_pat = (
            r"(?<![不未勿莫非无免难待拟缓])(?:正式)?(?:批准|通过|核签|同意)[^，,。；;\n]{0,16}\bCP0\b"
            r"|\bCP0\b[^，,。；;\n]{0,16}(?<![不未勿莫非无免难待拟缓])(?:已批准|已通过|确认通过|审批通过)"
            r"|(?:前置|单点|方案|口令|范围)确认(?:已)?通过"
        )
    elif wants_cp1:
        cp_pat = (
            r"(?<![不未勿莫非无免难待拟缓])(?:正式)?(?:批准|通过|核签|同意)[^，,。；;\n]{0,16}\bCP1\b"
            r"|\bCP1\b[^，,。；;\n]{0,16}(?<![不未勿莫非无免难待拟缓])(?:已批准|已通过|确认通过|抽检通过|验收通过)"
            r"|(?:单点|结项|交付|体验)(?:抽检|确认|验收)(?:已)?通过"
        )
    else:
        cp_pat = (
            r"(?<![不未勿莫非无免难待拟缓])(?:正式)?(?:批准|通过|核签|同意)[^，,。；;\n]{0,16}\b(?:CP0|CP1|S1)\b"
            r"|\b(?:CP0|CP1|S1)\b[^，,。；;\n]{0,16}(?<![不未勿莫非无免难待拟缓])(?:已批准|已通过|确认通过)"
            r"|(?:单点|前置|结项|交付|体验)(?:确认|抽检|验收)(?:已)?通过"
        )
    s1_ok = False
    for _, meta, body in iter_ch7_human_entries(doc):
        prose = _strip_md_link_urls(body)
        if APPROVAL_NEGATION_RE.search(meta) or APPROVAL_NEGATION_RE.search(prose) or "指示" in meta:
            s1_ok = False
            continue
        if not APPROVAL_AFFIRM_RE.search(meta):
            continue
        clauses = [c.strip() for c in re.split(r"[。；;\n]+", prose) if c.strip()]
        if any(
            re.search(cp_pat, cl) and not re.search(r"(?:提交|呈报|上报|报请|进入)\s*(?:CP0|CP1)", cl)
            for cl in clauses
        ):
            s1_ok = True
    return s1_ok


def human_decisions(doc: ParsedDoc) -> dict[str, str]:
    """Read normalized chapter 7 entries, never infer consent from dialogue."""
    states = {}
    for _, meta, body in iter_ch7_human_entries(doc):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\s+.+", meta):
            continue
        if re.search(r"助手|智能体|AI|Codex|Claude|Gemini|Grok|机器人", meta, re.I):
            continue
        # Reuse explicit earlier decisions without requiring the old attachments.
        legacy = re.match(r"^(批准|通过|退回|暂停|撤销)\s*(CP[01])(?=[，。,.\s]|$)", body)
        if legacy:
            action, point = legacy.groups()
            if action in {"批准", "通过"}:
                if not APPROVAL_AFFIRM_RE.search(meta) or APPROVAL_NEGATION_RE.search(meta + body):
                    continue
                action = "已批准" if point == "CP0" else "已通过"
            body = f"{point} {action}"
        match = re.match(r"^(CP[01]|审核点\[[^\]]+\]|计划)\s+([^。]+)(?:。|$)", body)
        if not match:
            continue
        key, decision = match.groups()
        if key != "CP1":
            states.pop("CP1", None)
        if APPROVAL_NEGATION_RE.search(meta) or "?" in body or "？" in body:
            decision = "待确认"
        states[key] = decision.strip()
    return states


def check_plan(plan_path: Path, gate: str, repo_id: str = "") -> tuple[list[Issue], int]:
    if not plan_path.is_file():
        return [Issue("PL-IO-ERR", f"Plan file not found: {plan_path}")], 2

    repo_root = infer_repo_root(plan_path)
    doc = parse_doc(plan_path)
    p_label = plan_path.as_posix()
    issues: list[Issue] = []

    if not doc.h1:
        issues.append(Issue("PL-DRAFT-STRUCT", "缺少一级标题", p_label, 1))
    if doc.duplicate_keys:
        issues.append(Issue("PL-DRAFT-STRUCT", f"文首存在重复元数据键: {doc.duplicate_keys}", p_label, 1))
        return issues, 1

    try:
        rel_plan = plan_path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        rel_plan = plan_path.name

    level = doc.header_fields.get("计划等级", "").strip()
    legacy_exempt = False
    if not level:
        manifest_file = repo_root / "docs" / "plan" / ".legacy-plans.json"
        effective_repo_id = repo_id or detect_git_repo_id(repo_root)
        if gate == "draft" and manifest_file.is_file() and effective_repo_id:
            try:
                manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                issues.append(Issue("PL-IO-ERR", f"存量清单 .legacy-plans.json 读取或解析失败: {exc}", p_label, 1))
                return issues, 2
            plans_map = manifest.get("plans", {}) if isinstance(manifest, dict) else {}
            entry = plans_map.get(rel_plan)
            if (
                isinstance(manifest, dict)
                and manifest.get("repo_id") == effective_repo_id
                and isinstance(entry, dict)
                and entry.get("migrated") is False
            ):
                had_level, git_err = git_ever_had_plan_level(repo_root, rel_plan)
                if had_level is None:
                    issues.append(Issue("PL-IO-ERR", f"存量豁免双棘轮核验失败（拒绝放行）: {git_err}", p_label, 1))
                    return issues, 2
                if had_level is False:
                    legacy_exempt = True
        if not legacy_exempt:
            issues.append(Issue("PL-LVL-REQ", "缺失必填文首字段 '计划等级'（或已触发双棘轮单向退出豁免）", p_label, 1))
            return issues, 1
        return issues, (1 if issues else 0)

    if level not in {"简单计划", "复杂研发计划"}:
        issues.append(Issue("PL-LVL-REQ", f"非法计划等级取值: {level!r}", p_label, 1))
        return issues, 1

    # Validate stage structure & anti-downgrade
    ch7_text = section_slice(doc, 2, "7.", skip_fences=True)
    ch5_text = section_slice(doc, 2, "5.", skip_fences=True)
    stage_h3s = [h for h in doc.headings if h.level == 3 and re.match(r"^5\.\d+\s+", h.title)]
    stage_h4s = [h for h in doc.headings if h.level == 4 and re.match(r"^4\.1\.\d+\s+", h.title)]

    if level == "简单计划":
        cp_count = count_plan_checkpoints(doc)
        scope_probe = classify_content(doc.text, plan_doc=doc, ignore_header_level=True)
        has_downgrade_approval = any(
            re.search(r"(?:批准|特批|同意)[^。\n]{0,20}(?:降级|按简单计划|简单计划)", body)
            for _, _, body in parse_ch7_human_approvals(doc)
        )
        if cp_count >= 2 or (scope_probe["score"] >= 50 and not has_downgrade_approval):
            issues.append(
                Issue(
                    "PL-LVL-DOWNGRADE",
                    f"简单计划违规: 检查点数={cp_count}，复杂判据命中={scope_probe['matched_rules']} 且无第 7 章特批降级记录",
                    p_label,
                    1,
                )
            )
        if not (2 <= len(stage_h3s) <= 3):
            issues.append(Issue("PL-DRAFT-STRUCT", f"简单计划第 5 章阶段数须为 2～3 步，当前为 {len(stage_h3s)}", p_label, 1))
        if gate in {"cp0", "cp1"}:
            issues.append(Issue("PL-DRAFT-STRUCT", f"--gate {gate} 仅适用于复杂研发计划", p_label, 1))
            return issues, 1
    else:
        if len(stage_h4s) != 5 or len(stage_h3s) != 5:
            issues.append(
                Issue(
                    "PL-DRAFT-STRUCT",
                    f"复杂研发计划必须严格包含 T1–T5 五个阶段（当前 4.1 子节={len(stage_h4s)}，5.x 子节={len(stage_h3s)}）",
                    p_label,
                    1,
                )
            )
        else:
            for idx, (tid, std_name) in enumerate(COMPLEX_STAGES):
                h4_title = stage_h4s[idx].title
                h3_title = stage_h3s[idx].title
                names = (std_name, {"T4": "验收子计划", "T5": "人类验收子计划"}.get(tid, std_name))
                if any(tid not in title or not any(name in title for name in names)
                       for title in (h4_title, h3_title)):
                    issues.append(
                        Issue(
                            "PL-DRAFT-STRUCT",
                            f"复杂研发计划阶段 {idx + 1} 标题必须固定为 '{tid} {std_name}'（实测: '{h4_title}' / '{h3_title}'）",
                            p_label,
                            stage_h3s[idx].line,
                        )
                    )
        h32 = next((h for h in doc.headings if h.level == 3 and h.title.startswith("3.2")), None)
        cp_h4_titles = [h.title for h in doc.headings if h32 and h.level == 4 and h32.line < h.line <= h32.end_line]
        if len(cp_h4_titles) < 2 or not any("CP0" in t for t in cp_h4_titles) or not any("CP1" in t for t in cp_h4_titles):
            issues.append(Issue("PL-DRAFT-STRUCT", "复杂研发计划第 3.2 节必须同时定义 CP0 与 CP1 两个检查点", p_label, 1))

    # Checkbox summary closure check
    total_tasks = len(doc.tasks)
    checked_tasks = sum(1 for t in doc.tasks if t.checked)
    sum_m = PROGRESS_SUMMARY_RE.search(ch5_text)
    if not sum_m or (int(sum_m.group(1)), int(sum_m.group(2))) != (checked_tasks, total_tasks):
        issues.append(
            Issue(
                "PL-DRAFT-STRUCT",
                f"第 5 章总进度计数与复选框不闭合（实测勾选 {checked_tasks}/{total_tasks}）",
                p_label,
                1,
            )
        )
    for s_idx, sh in enumerate(stage_h3s, 1):
        st_tasks = [t for t in doc.tasks if t.stage_index == s_idx]
        st_done = sum(1 for t in st_tasks if t.checked)
        cm = STAGE_COUNT_RE.search(sh.title)
        if cm and (int(cm.group(1)), int(cm.group(2))) != (st_done, len(st_tasks)):
            issues.append(
                Issue(
                    "PL-DRAFT-STRUCT",
                    f"阶段 '{sh.title}' 分子/分母与末级复选框不闭合（实测 {st_done}/{len(st_tasks)}）",
                    p_label,
                    sh.line,
                )
            )

    if gate == "draft":
        return issues, (1 if issues else 0)

    plan_status = doc.header_fields.get("计划状态", "").strip()
    is_deprecated = plan_status == "已废弃"
    states = human_decisions(doc)
    if not is_deprecated and states.get("计划") in {"暂停", "退回", "已废弃"}:
        issues.append(Issue("PL-HUMAN", "计划已暂停、退回或废弃", p_label, 1))
    if is_deprecated:
        if gate in {"cp0", "cp1"} or states.get("计划") != "已废弃":
            issues.append(Issue("PL-HUMAN", "须记录人工废弃决定", p_label, 1))
    elif level == "复杂研发计划":
        through = {"cp0": 2, "cp1": 4, "archive-preflight": 4, "archive": 5}[gate]
        for stage in range(1, through + 1):
            tasks = [task for task in doc.tasks if task.stage_index == stage]
            if not tasks or not all(task.checked for task in tasks):
                issues.append(Issue("PL-PROGRESS", f"T{stage} 尚未完成", p_label, 1))
        if gate != "cp0":
            if states.get("CP0") != "已批准":
                issues.append(Issue("PL-HUMAN", "缺少有效人工方案批准记录", p_label, 1))
            for key, value in states.items():
                if key.startswith("审核点[") and value not in {"已通过", "已取消"}:
                    issues.append(Issue("PL-HUMAN", f"{key} 仍待人工决定", p_label, 1))
        if gate.startswith("archive") and states.get("CP1") != "已通过":
            issues.append(Issue("PL-HUMAN", "缺少有效人工最终验收记录", p_label, 1))
    elif count_plan_checkpoints(doc) == 1 and not has_affirmative_s1_approval(doc):
        issues.append(Issue("PL-ARC-SYM", "S1 需要有效的单点批准记录", p_label, 1))

    if gate == "archive-preflight" and not is_deprecated and level == "简单计划":
        if any(not task.checked for task in doc.tasks if task.stage_index < len(stage_h3s)):
            issues.append(Issue("PL-ARC-SYM", "简单计划的归档前任务尚未完成", p_label, 1))
    if gate != "archive":
        return issues, (1 if issues else 0)

    _, reviews, accepts = discover_linked_docs(repo_root, doc, archived=True)
    if gate == "archive":
        if not rel_plan.startswith("docs/archive/plan/"):
            issues.append(Issue("PL-ARC-SYM", "archive 门禁要求计划已移入 docs/archive/plan/", p_label, 1))
            return issues, 1
        if plan_status not in {"已完成", "已废弃"}:
            issues.append(Issue("PL-ARC-SYM", f"已归档计划状态必须为 '已完成' 或 '已废弃'（实测 {plan_status!r}）", p_label, 1))

        # Active directory zero-remnant check
        if (repo_root / "docs" / "plan" / plan_path.name).exists():
            issues.append(Issue("PL-ARC-SYM", f"活动目录 docs/plan/ 仍残留副本: {plan_path.name}", p_label, 1))

        for active_sub in ("changes", "reviews", "acceptance"):
            act_dir = repo_root / "docs" / active_sub
            if not act_dir.is_dir():
                continue
            for f in act_dir.glob("*.md"):
                if f.name in {"AGENTS.md", "README.md"}:
                    continue
                txt = f.read_text(encoding="utf-8")
                if plan_path.name in txt:
                    issues.append(Issue("PL-ARC-SYM", f"活动目录 docs/{active_sub}/{f.name} 仍残留未归档关联文档", f.as_posix(), 1))

        if not is_deprecated:
            if any(not t.checked for t in doc.tasks):
                issues.append(Issue("PL-ARC-SYM", "已完成归档计划所有末级任务必须 100% 勾选 [x]", p_label, 1))

        # Outbound & Full-repo inbound broken-link verification across all managed repo *.md files
        archived_bundle = [doc] + reviews + accepts
        target_names = {d.path.name for d in archived_bundle}
        for b_doc in archived_bundle:
            for href, ln in b_doc.links:
                u = urlsplit(href.strip())
                if u.scheme or not u.path:
                    continue
                dest = (b_doc.path.parent / unquote(u.path)).resolve()
                if not dest.exists():
                    issues.append(Issue("PL-ARC-SYM", f"{b_doc.path.name}: 归档文档内部存在断链 {href}", b_doc.path.as_posix(), ln))

        for md_file in iter_repo_markdown_files(repo_root):
            try:
                raw_txt = md_file.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            if not any(name in raw_txt for name in target_names):
                continue
            m_doc = parse_doc_text(raw_txt, md_file)
            for href, ln in m_doc.links:
                u = urlsplit(href.strip())
                if u.scheme or not u.path:
                    continue
                target_p = unquote(u.path)
                if Path(target_p).name not in target_names and not any(name in target_p for name in target_names):
                    continue
                dest = (md_file.parent / target_p).resolve()
                if not dest.exists():
                    issues.append(
                        Issue(
                            "PL-ARC-SYM",
                            f"全仓入链断链: {md_file.relative_to(repo_root.resolve()).as_posix()} -> {href}",
                            md_file.as_posix(),
                            ln,
                        )
                    )

        return issues, (1 if issues else 0)

    return [Issue("PL-IO-ERR", f"Unknown gate: {gate}")], 2


def cmd_freeze(args) -> int:
    root = Path(args.root).resolve()
    manifest_path = root / "docs" / "plan" / ".legacy-plans.json"
    if manifest_path.exists():
        print(f"ERROR: legacy manifest already exists (one-time init only): {manifest_path}", file=sys.stderr)
        return 2
    plan_dir = root / "docs" / "plan"
    if not plan_dir.is_dir():
        print(f"ERROR: docs/plan directory not found under {root}", file=sys.stderr)
        return 2

    plans: dict[str, dict] = {}
    for p in sorted(plan_dir.glob("*.plan.md")):
        doc = parse_doc(p)
        if doc.header_fields.get("计划等级", "").strip():
            continue
        rel = p.relative_to(root).as_posix()
        origin = git_earliest_commit_date(root, rel)
        if not origin:
            ch1_ch7 = section_slice(doc, 2, "1.") + "\n" + section_slice(doc, 2, "7.")
            found_dates = sorted(re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", ch1_ch7))
            if found_dates:
                origin = found_dates[0]
        if origin and origin < args.before_date:
            plans[rel] = {"frozen_at": origin, "migrated": False}

    payload = {
        "repo_id": args.repo_id,
        "frozen_before": args.before_date,
        "plans": plans,
    }
    manifest_rel = rel_display(manifest_path, root)
    manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.json:
        print(json.dumps({"manifest": manifest_rel, "count": len(plans), "repo_id": args.repo_id}, ensure_ascii=False))
    else:
        print(f"FROZEN: {len(plans)} legacy plans recorded in {manifest_rel}")
    return 0


def cmd_migrate_legacy(args) -> int:
    plan_path = Path(args.plan).resolve()
    if not plan_path.is_file():
        print(f"ERROR: plan not found: {plan_path}", file=sys.stderr)
        return 2
    root = Path(args.root).resolve() if args.root else infer_repo_root(plan_path)
    manifest_path = root / "docs" / "plan" / ".legacy-plans.json"
    if not manifest_path.is_file():
        print(f"ERROR: legacy manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    doc = parse_doc(plan_path)
    if doc.header_fields.get("计划等级", "").strip() not in {"简单计划", "复杂研发计划"}:
        print("FAIL [PL-LVL-REQ]: plan must declare valid '计划等级' before migrate-legacy", file=sys.stderr)
        return 1
    rel = plan_path.relative_to(root).as_posix()
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if rel not in data.get("plans", {}):
        print(f"ERROR: {rel} is not in {manifest_path}", file=sys.stderr)
        return 2
    data["plans"][rel]["migrated"] = True
    manifest_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"MIGRATED: {rel} permanently exited legacy exemption")
    return 0


def cmd_init(args) -> int:
    if not SLUG_RE.fullmatch(args.slug):
        print(f"ERROR: invalid --slug {args.slug!r}; use lowercase [a-z0-9.-]", file=sys.stderr)
        return 2
    if not args.title.strip() or any(ch in args.title for ch in ("\r", "\n", "\x00")):
        print("ERROR: invalid --title (must be single-line non-empty text)", file=sys.stderr)
        return 2
    if not args.owner.strip() or any(ch in args.owner for ch in ("\r", "\n", "\x00", "：", ":")):
        print("ERROR: invalid --owner", file=sys.stderr)
        return 2

    today_str = args.date or date.today().isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", today_str):
        print(f"ERROR: invalid --date {today_str!r}; expected YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        date.fromisoformat(today_str)
    except ValueError:
        print(f"ERROR: invalid calendar --date {today_str!r}", file=sys.stderr)
        return 2
    ym = today_str[:7].replace("-", ".")

    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        print(f"ERROR: --root does not exist or is not a directory: {root}", file=sys.stderr)
        return 2

    tpl_dir = Path(__file__).resolve().parents[1] / "resources" / "templates"
    plan_rel = f"docs/plan/{ym}.{args.slug}.plan.md"
    outputs: dict[Path, str] = {}
    if args.level == "simple":
        cp_mode = (args.cp_mode or "s0").upper()
        tpl = (tpl_dir / "plan-simple.template.md").read_text(encoding="utf-8")
        rendered = (
            tpl.replace("@TITLE@", args.title)
            .replace("@OWNER@", args.owner)
            .replace("@DATE@", today_str)
            .replace("@CP_MODE@", cp_mode)
            .replace("(plan-simple.template.md)", f"({ym}.{args.slug}.plan.md)")
        )
        if cp_mode in {"S1-CP0", "S1-CP1"}:
            cp_tag = "CP0：前置确认" if cp_mode == "S1-CP0" else "CP1：结项体验抽检"
            cp_block = (
                "### 3.2 人类检查点（1 个）\n\n"
                f"#### 3.2.1 {cp_tag}\n\n"
                "- **何时检查**：按简单计划单点确认节点执行。\n"
                "- **检查什么**：确认关键输入或交付表现。\n"
                "- **当前结论**：待提交。"
            )
            rendered = rendered.replace(
                "### 3.2 人类检查点（0 个）\n\n本计划默认采用 `S0` 人类零参与自闭环模式；若切换为 `S1` 模式，仅保留单一 `CP0` 或 `CP1` 小节。",
                cp_block,
            )
        outputs[root / plan_rel] = rendered
    else:
        tpl_plan = (tpl_dir / "plan-complex.template.md").read_text(encoding="utf-8")
        rendered_plan = (
            tpl_plan.replace("@TITLE@", args.title)
            .replace("@OWNER@", args.owner)
            .replace("@DATE@", today_str)
            .replace("(plan-complex.template.md)", f"({ym}.{args.slug}.plan.md)")
        )
        outputs[root / plan_rel] = rendered_plan

    # Full pre-write validation in memory BEFORE creating directories or touching any target on disk
    try:
        for target, content in outputs.items():
            check_no_symlink_escape(root, target)
            if target.exists() and target.is_dir():
                print(f"ERROR: target path is a directory: {target}", file=sys.stderr)
                return 2
            if not args.force and target.exists():
                print(f"ERROR: target already exists (pass --force to overwrite): {target}", file=sys.stderr)
                return 2
            doc_check = parse_doc_text(content, target)
            if not doc_check.h1:
                print(f"ERROR: scaffold output missing H1 heading: {target.name}", file=sys.stderr)
                return 2
            if doc_check.duplicate_keys:
                print(f"ERROR: duplicate metadata keys generated in scaffold output: {doc_check.duplicate_keys}", file=sys.stderr)
                return 2
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    root_resolved = root.resolve()
    prior_state: dict[Path, bytes | None] = {
        target: (target.read_bytes() if target.exists() else None) for target in outputs
    }
    written_targets: list[Path] = []
    created: list[str] = []
    try:
        for target, content in outputs.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            encoded = content.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")
            fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent))
            tmp_path = Path(tmp_name)
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(encoded)
                os.replace(tmp_path, target)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            written_targets.append(target)
            created.append(rel_display(target.resolve(), root_resolved))
    except OSError as exc:
        for t in written_targets:
            old = prior_state[t]
            if old is None:
                t.unlink(missing_ok=True)
            else:
                t.write_bytes(old)
        print(f"ERROR: failed to write scaffold output: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps({"created": created}, ensure_ascii=False))
    else:
        for c in created:
            print(f"CREATED: {c}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_cls = sub.add_parser("classify", help="classify R&D demand text or plan file")
    grp = p_cls.add_mutually_exclusive_group(required=True)
    grp.add_argument("--text", help="demand description text")
    grp.add_argument("--plan", type=Path, help="existing plan markdown file")
    p_cls.add_argument("--json", action="store_true")

    p_frz = sub.add_parser("freeze", help="one-time freeze of pre-governance ungraded plans in target repo")
    p_frz.add_argument("--root", default=".", help="target repository root")
    p_frz.add_argument("--repo-id", required=True, help="canonical repository id, e.g. org/repo")
    p_frz.add_argument("--before-date", default="2026-11-15", help="exclusive YYYY-MM-DD cutoff date")
    p_frz.add_argument("--json", action="store_true")

    p_mig = sub.add_parser("migrate-legacy", help="permanently mark a legacy plan as migrated")
    p_mig.add_argument("plan", type=Path)
    p_mig.add_argument("--root", default="")

    p_init = sub.add_parser("init", help="scaffold a simple or complex plan")
    p_init.add_argument("--level", choices=("simple", "complex"), required=True)
    p_init.add_argument("--slug", required=True)
    p_init.add_argument("--title", required=True)
    p_init.add_argument("--owner", required=True)
    p_init.add_argument("--cp-mode", choices=("s0", "s1-cp0", "s1-cp1"), default="s0")
    p_init.add_argument("--with-core-docs", action="store_true", help=argparse.SUPPRESS)
    p_init.add_argument("--force", action="store_true")
    p_init.add_argument("--date", default="")
    p_init.add_argument("--root", default=".")
    p_init.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check", help="run 5-stage AST governance gate on a plan")
    p_chk.add_argument("plan", type=Path)
    p_chk.add_argument("--gate", choices=("draft", "cp0", "cp1", "archive-preflight", "archive"), required=True)
    p_chk.add_argument("--repo-id", default="")
    p_chk.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "classify":
        if args.plan is not None:
            if not args.plan.is_file():
                print(f"ERROR: plan file not found: {args.plan}", file=sys.stderr)
                return 2
            p_doc = parse_doc(args.plan)
            res = classify_content(p_doc.text, plan_doc=p_doc, ignore_header_level=False)
        else:
            res = classify_content(args.text)
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print(f"{res['level']} ({res['recommended_mode']}) score={res['score']} rules={res['matched_rules']}")
        return 0

    if args.command == "freeze":
        return cmd_freeze(args)

    if args.command == "migrate-legacy":
        return cmd_migrate_legacy(args)

    if args.command == "init":
        return cmd_init(args)

    if args.command == "check":
        issues, rc = check_plan(args.plan, args.gate, repo_id=args.repo_id)
        repo_root = infer_repo_root(args.plan)
        for iss in issues:
            if iss.path:
                p_obj = Path(iss.path)
                if p_obj.is_absolute():
                    iss.path = rel_display(p_obj, repo_root)
        codes = sorted({i.code for i in issues})
        p_disp = rel_display(args.plan, repo_root)
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": rc == 0,
                        "exit_code": rc,
                        "gate": args.gate,
                        "plan": p_disp,
                        "codes": codes,
                        "issues": [i.__dict__ for i in issues],
                    },
                    ensure_ascii=False,
                )
            )
        else:
            if rc == 0:
                print(f"PASS [{args.gate}]: {p_disp} (0 issues)")
            else:
                print(f"FAIL [{args.gate}] (exit={rc}, codes={codes}):")
                for iss in issues:
                    loc = f"{iss.path}:{iss.line}" if iss.path else p_disp
                    print(f"  - [{iss.code}] {loc}: {iss.message}")
        return rc

    return 2


if __name__ == "__main__":
    sys.exit(main())
