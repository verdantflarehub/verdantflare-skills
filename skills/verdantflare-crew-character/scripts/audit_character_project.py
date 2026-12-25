#!/usr/bin/env python3
"""Deterministic audit script for VF Studio character design projects.

Checks:
1. Project naming and cover presence (supports project.cover_file_id or content.cover_file_id).
2. Manifest integrity (distinguishes present / empty / missing / invalid; duplicate file_ids).
3. Profile fields & prompts hygiene (all log/path/model pollution hits, dangling chapter refs,
   four-way prompt/base-outfit/body-proportion cross-checks).
4. L1 baseline references (portrait / sheet) and manifest link integrity.
5. L2 reference_groups boundary (hard structural errors vs soft costume review clues,
   duplicate keys within/across groups, label prefix duplication, naming consistency).
6. L3 extensions hygiene (duplicate L1 sheet, empty media vs missing results, number conflicts/
   ordering/gaps, misplaced baseline multi-angle/expression libs, L4 lab/experiment/celebrity
   pollution with promotion-candidate extraction warning, benchmark dumps in summary/overview/prompt).
7. Manifest .tmp residue and unreferenced orphan media files (full reference enumeration across
   result_file_ids, reference_file_ids, cover_file_id, image_file_id, file_ids, etc.).

Exit codes:
  0 - Audit passed (0 errors; warnings or manual review items may exist)
  1 - Audit failed (>= 1 error)
  2 - Invalid input or runtime usage error
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

STANDARD_PROJECT_NAME_RE = re.compile(r"^[^·\s][^·]*\s·\s角色设计$")

FIELD_LOG_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("wechat_filename", re.compile(r"微信图片_\d+")),
    ("local_tmp_path", re.compile(r"(?:^|[\s`'\"(])\.tmp/")),
    ("local_asset_path", re.compile(r"assets/refs/")),
    ("idempotency_key", re.compile(r"idempotency_key", re.IGNORECASE)),
    ("model_name_leak", re.compile(r"\b(?:gpt-image-[\w.-]+|ChatGPT|Midjourney\s+v\d)\b", re.IGNORECASE)),
    ("lab_round_log", re.compile(r"\br[1-9]\s+[A-E]\b|\br[1-9]\s*01[—\-–]0\d")),
]

DANGLING_CHAPTER_RE = re.compile(r"见第\s*\d+\s*章")

# Hard structural violation inside L2 reference_groups (four/five-view sheets, cropped-head sheets, branch masters)
REF_GROUP_STRUCTURAL_VIOLATION_RE = re.compile(r"(?:(?<!第)[四五]视图|切头|半身照主母版|换装)")

# Soft costume review clue (only checked on image labels, never hard error by itself)
REF_IMAGE_COSTUME_CLUE_RE = re.compile(r"(?:水手服|针织开衫|浴衣|短礼服|真丝装|学院风|礼服)")

EXT_BASELINE_MISPLACED_RE = re.compile(
    r"(?:头像角度库|多角度参考|回头头肩|核心情绪表情|正面.{0,4}基准)"
)

EXT_L4_POLLUTION_RE = re.compile(
    r"(?:实验\s*r\d|复现\s*r\d|历史候选|v\d+\s*候选|重新审核|待审核|待指认|观察例图|修正\s*v\d|重生成|本人左颊加深|一致性资产与评分状态|\bdimple_lab\b)"
)

EXT_APPROVED_HINT_RE = re.compile(r"(?:图审通过|冻结条件|合格|已批|获审)")

EXT_DUPLICATE_SHEET_RE = re.compile(r"(?:人物角色固定表|角色固定表|角色设定总表)")

LEADING_NUMBER_RE = re.compile(r"^(\d{2,4})\s*[·.\-:\s]")

BENCHMARK_DUMP_RE = re.compile(r"(?:横向评测|六渠道|idempotency_key)")

JEANS_RE = re.compile(r"牛仔裤")
NO_TEXT_HORIZONTAL_RE = re.compile(r"横向.*(?:不添加文字|无文字)|(?:不添加文字|无文字).*横向", re.DOTALL)
PENDING_RATIO_RE = re.compile(r"精确比例待确认|比例待确认")
CONFIRMED_RATIO_RE = re.compile(r"\d(?:\.\d)?[—\-–~]\d(?:\.\d)?\s*头身")


def add_issue(
    bucket: list[dict[str, Any]],
    code: str,
    location: str,
    message: str,
    evidence: str | None = None,
) -> None:
    item: dict[str, Any] = {
        "code": code,
        "location": location,
        "message": message,
    }
    if evidence:
        item["evidence"] = evidence
    bucket.append(item)


def extract_snapshot(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str, list[dict[str, Any]]]:
    """Normalize snapshot and classify manifest state: present | empty | missing | invalid."""
    project_meta = raw.get("project") if isinstance(raw.get("project"), dict) else {}
    content = raw.get("content") if isinstance(raw.get("content"), dict) else raw
    character = content.get("character") if isinstance(content.get("character"), dict) else {}

    manifest_state = "missing"
    manifest_files: list[dict[str, Any]] = []

    if "manifest" in raw:
        manifest = raw.get("manifest")
        if isinstance(manifest, dict) and isinstance(manifest.get("files"), list):
            if all(isinstance(f, dict) for f in manifest["files"]):
                manifest_files = manifest["files"]
                manifest_state = "present" if manifest_files else "empty"
            else:
                manifest_state = "invalid"
        else:
            manifest_state = "invalid"
    elif "files" in raw:
        files_val = raw.get("files")
        if isinstance(files_val, list) and all(isinstance(f, dict) for f in files_val):
            manifest_files = files_val
            manifest_state = "present" if manifest_files else "empty"
        else:
            manifest_state = "invalid"

    return project_meta, content, character, manifest_state, manifest_files


def collect_fields(character: dict[str, Any]) -> list[tuple[str, str]]:
    fields_raw = character.get("fields")
    result: list[tuple[str, str]] = []
    if isinstance(fields_raw, list):
        for idx, item in enumerate(fields_raw):
            if not isinstance(item, dict):
                continue
            label = str(item.get("label") or item.get("key") or f"field[{idx}]")
            val = item.get("value")
            if isinstance(val, str):
                result.append((label, val))
            elif isinstance(val, list):
                result.append((label, " ".join(str(x) for x in val)))
    elif isinstance(fields_raw, dict):
        for k, v in fields_raw.items():
            if isinstance(v, str):
                result.append((str(k), v))
            elif isinstance(v, list):
                result.append((str(k), " ".join(str(x) for x in v)))
    return result


def collect_str_list(obj: dict[str, Any], key: str) -> list[str]:
    val = obj.get(key)
    if not isinstance(val, list):
        return []
    return [x for x in val if isinstance(x, str) and x]


def audit_snapshot(raw: dict[str, Any]) -> dict[str, Any]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    completed_checks: list[str] = []
    skipped_checks: list[str] = []
    manual_review_required: list[str] = [
        "视觉实看：核对每张入库图是否符合当前冻结零号母版的灵魂特征（按表情/可见颊/镜像/光向分条件验收）",
        "视觉实看：核对标题与实际画面一致（防图文错配、错画风 2D 图、外部明星照）",
        "视觉实看：核对半身照与设定图的实际服装、构图、无文字版式与折叠提示词一致",
    ]

    project_meta, content, character, manifest_state, manifest_files = extract_snapshot(raw)

    if not character:
        add_issue(errors, "CHARACTER_MISSING", "content.character", "Missing character object in project content.")
        return {
            "passed": False,
            "manifest_state": manifest_state,
            "summary": {
                "errors": len(errors),
                "warnings": len(warnings),
                "reference_groups": 0,
                "extensions": 0,
                "manifest_files": 0,
                "tmp_files": 0,
                "orphan_files": 0,
            },
            "completed_checks": completed_checks,
            "skipped_checks": ["all_character_checks"],
            "manual_review_required": manual_review_required,
            "errors": errors,
            "warnings": warnings,
            "tmp_files": [],
            "orphan_files": [],
        }

    # Manifest parsing & integrity
    manifest_by_id: dict[str, str] = {}
    if manifest_state == "invalid":
        add_issue(errors, "MANIFEST_INVALID", "manifest.files", "Manifest exists but is malformed (not a list of objects).")
        skipped_checks.append("manifest_link_and_orphan_checks (manifest invalid)")
    elif manifest_state == "missing":
        add_issue(
            warnings,
            "MANIFEST_MISSING",
            "manifest.files",
            "Manifest not provided; dangling file_id, .tmp residue, and orphan checks were skipped (insufficient evidence for release).",
        )
        skipped_checks.append("manifest_link_and_orphan_checks (manifest missing)")
    else:
        completed_checks.append("manifest_link_and_orphan_checks")
        for idx, f in enumerate(manifest_files):
            fid = f.get("file_id") or f.get("id")
            fpath = f.get("path")
            if not isinstance(fid, str) or not fid.strip() or not isinstance(fpath, str) or not fpath.strip():
                add_issue(
                    errors,
                    "MANIFEST_ENTRY_INVALID",
                    f"manifest.files[{idx}]",
                    "Manifest entry is missing required non-empty file_id or path.",
                    json.dumps(f, ensure_ascii=False)[:120],
                )
                continue
            if fid in manifest_by_id:
                add_issue(
                    errors,
                    "MANIFEST_DUPLICATE_FILE_ID",
                    f"manifest.files[{idx}]",
                    "Duplicate file_id in manifest.",
                    f"{fid} ({manifest_by_id[fid]} vs {fpath})",
                )
            else:
                manifest_by_id[fid] = fpath

    # Check links whenever manifest is present OR explicitly empty
    enforce_manifest_links = manifest_state in ("present", "empty")
    referenced_ids: set[str] = set()

    # Capture auxiliary references on character per project-content.schema.json
    ref_reviews = character.get("reference_reviews")
    if isinstance(ref_reviews, list):
        for r_idx, entry in enumerate(ref_reviews):
            if not isinstance(entry, dict):
                continue
            basis_id = entry.get("basis_file_id")
            if isinstance(basis_id, str) and basis_id:
                referenced_ids.add(basis_id)
                if enforce_manifest_links and basis_id not in manifest_by_id:
                    add_issue(
                        errors,
                        "REVIEW_FILE_DANGLING",
                        f"character.reference_reviews[{r_idx}].basis_file_id",
                        "Review basis_file_id not found in manifest.",
                        basis_id,
                    )
            for f_idx, f_item in enumerate(entry.get("files") or [] if isinstance(entry.get("files"), list) else []):
                if isinstance(f_item, dict):
                    rf_id = f_item.get("file_id")
                    if isinstance(rf_id, str) and rf_id:
                        referenced_ids.add(rf_id)
                        if enforce_manifest_links and rf_id not in manifest_by_id:
                            add_issue(
                                errors,
                                "REVIEW_FILE_DANGLING",
                                f"character.reference_reviews[{r_idx}].files[{f_idx}].file_id",
                                "Review file_id not found in manifest.",
                                rf_id,
                            )

    import_sources = character.get("import_sources")
    if isinstance(import_sources, list):
        for s_idx, entry in enumerate(import_sources):
            if not isinstance(entry, dict):
                continue
            # Only target_file_id belongs to current project manifest; source_file_id belongs to source project
            for f_idx, f_item in enumerate(entry.get("files") or [] if isinstance(entry.get("files"), list) else []):
                if isinstance(f_item, dict):
                    tf_id = f_item.get("target_file_id")
                    if isinstance(tf_id, str) and tf_id:
                        referenced_ids.add(tf_id)
                        if enforce_manifest_links and tf_id not in manifest_by_id:
                            add_issue(
                                errors,
                                "IMPORT_TARGET_FILE_DANGLING",
                                f"character.import_sources[{s_idx}].files[{f_idx}].target_file_id",
                                "Import target_file_id not found in current project manifest.",
                                tf_id,
                            )

    # 1. Project naming & cover
    completed_checks.append("project_name_and_cover")
    proj_name = project_meta.get("name")
    if isinstance(proj_name, str) and proj_name.strip():
        if not STANDARD_PROJECT_NAME_RE.match(proj_name.strip()):
            add_issue(
                warnings,
                "PROJECT_NAME_NONSTANDARD",
                "project.name",
                "Project name does not follow '<角色名> · 角色设计'.",
                proj_name.strip(),
            )

    cover_id = project_meta.get("cover_file_id") or content.get("cover_file_id")
    if project_meta or "cover_file_id" in content:
        if not cover_id:
            add_issue(warnings, "PROJECT_COVER_MISSING", "cover_file_id", "Project cover image is missing.")
        elif isinstance(cover_id, str):
            referenced_ids.add(cover_id)
            if enforce_manifest_links and cover_id not in manifest_by_id:
                add_issue(errors, "COVER_FILE_DANGLING", "cover_file_id", "Cover file_id not found in manifest.", cover_id)

    # 2. Profile fields hygiene (collect ALL pollution matches, no early break)
    completed_checks.append("profile_fields_and_four_way_prompts")
    fields_list = collect_fields(character)
    fields_map: dict[str, str] = {label: text for label, text in fields_list}

    for label, text in fields_list:
        for pat_name, pattern in FIELD_LOG_PATTERNS:
            match = pattern.search(text)
            if match:
                add_issue(
                    errors,
                    "FIELD_LOG_POLLUTION",
                    f"character.fields[{label}]",
                    f"Field contains process/debug/local log artifact ({pat_name}).",
                    match.group(0),
                )
        chap_match = DANGLING_CHAPTER_RE.search(text)
        if chap_match:
            add_issue(
                warnings,
                "FIELD_DANGLING_CHAPTER_REF",
                f"character.fields[{label}]",
                "Field references an external document chapter.",
                chap_match.group(0),
            )

    # 3. L1 Portrait, Sheet & four-way text cross-check
    completed_checks.append("l1_portrait_and_sheet")
    portrait_id = character.get("portrait_file_id")
    sheet_id = character.get("sheet_file_id")
    portrait_prompt = str(character.get("portrait_prompt") or "")
    sheet_prompt = str(character.get("sheet_prompt") or "")

    if not portrait_id:
        add_issue(errors, "PORTRAIT_MISSING", "character.portrait_file_id", "Master portrait file_id is missing.")
    elif isinstance(portrait_id, str):
        referenced_ids.add(portrait_id)
        if enforce_manifest_links and portrait_id not in manifest_by_id:
            add_issue(errors, "PORTRAIT_FILE_DANGLING", "character.portrait_file_id", "Portrait file_id not in manifest.", portrait_id)

    if not sheet_id:
        add_issue(warnings, "SHEET_MISSING", "character.sheet_file_id", "Character reference sheet file_id is missing.")
    elif isinstance(sheet_id, str):
        referenced_ids.add(sheet_id)
        if enforce_manifest_links and sheet_id not in manifest_by_id:
            add_issue(errors, "SHEET_FILE_DANGLING", "character.sheet_file_id", "Sheet file_id not in manifest.", sheet_id)

    base_outfit = fields_map.get("基准造型", "")
    body_prop = fields_map.get("体型比例", "")
    if (JEANS_RE.search(portrait_prompt) or JEANS_RE.search(sheet_prompt)) and base_outfit and not JEANS_RE.search(base_outfit):
        add_issue(
            warnings,
            "FOUR_WAY_PROMPT_MISMATCH",
            "character.portrait_prompt/sheet_prompt vs fields[基准造型]",
            "Prompts specify jeans (牛仔裤) while fields[基准造型] omits or differs on lower garment; verify against actual portrait & sheet images.",
            f"基准造型: {base_outfit[:60]}",
        )
    if PENDING_RATIO_RE.search(sheet_prompt) and CONFIRMED_RATIO_RE.search(body_prop):
        add_issue(
            warnings,
            "FOUR_WAY_PROMPT_MISMATCH",
            "character.sheet_prompt vs fields[体型比例]",
            "sheet_prompt still says body ratio is pending while fields[体型比例] already confirms a head-to-body ratio.",
            body_prop[:60],
        )
    if NO_TEXT_HORIZONTAL_RE.search(sheet_prompt):
        manual_review_required.append(
            "视觉实看：sheet_prompt 明确要求横向无文字构图，请确认当前 sheet_file_id 实际图片未挂错为带文字纵向总表"
        )

    # 4. L2 reference_groups
    completed_checks.append("l2_reference_groups")
    ref_groups_raw = character.get("reference_groups")
    if ref_groups_raw is not None and not isinstance(ref_groups_raw, list):
        add_issue(errors, "REF_GROUPS_INVALID_TYPE", "character.reference_groups", "reference_groups must be a list.")
        ref_groups: list[Any] = []
    else:
        ref_groups = ref_groups_raw or []

    seen_group_keys: set[str] = set()
    global_img_keys: dict[str, str] = {}

    for g_idx, group in enumerate(ref_groups):
        if not isinstance(group, dict):
            add_issue(errors, "REF_GROUP_INVALID_ITEM", f"reference_groups[{g_idx}]", "Reference group entry must be an object.")
            continue
        g_key = str(group.get("key") or f"group[{g_idx}]")
        g_title = str(group.get("title") or "")
        if g_key in seen_group_keys:
            add_issue(errors, "REF_GROUP_KEY_DUPLICATE", f"reference_groups[{g_key}]", "Duplicate reference group key.", g_key)
        seen_group_keys.add(g_key)

        images_raw = group.get("images")
        if images_raw is not None and not isinstance(images_raw, list):
            add_issue(errors, "REF_GROUP_IMAGES_INVALID_TYPE", f"reference_groups[{g_key}].images", "Group images must be a list.")
            continue
        images = images_raw or []

        seen_img_keys: set[str] = set()
        key_shapes: set[str] = set()

        for i_idx, img in enumerate(images):
            if not isinstance(img, dict):
                add_issue(errors, "REF_IMAGE_INVALID_ITEM", f"reference_groups[{g_key}].images[{i_idx}]", "Image item must be an object.")
                continue
            i_key = str(img.get("key") or f"img[{i_idx}]")
            i_label = str(img.get("label") or "")
            i_fid = img.get("file_id")
            loc = f"reference_groups[{g_key}].images[{i_key}]"

            if i_key in seen_img_keys:
                add_issue(errors, "REF_IMAGE_KEY_DUPLICATE", loc, "Duplicate image key within reference group.", i_key)
            seen_img_keys.add(i_key)

            if i_key in global_img_keys and global_img_keys[i_key] != g_key:
                add_issue(
                    warnings,
                    "REF_IMAGE_KEY_CROSS_GROUP_DUPLICATE",
                    loc,
                    f"Image key {i_key} also appears in group {global_img_keys[i_key]}.",
                    i_key,
                )
            else:
                global_img_keys[i_key] = g_key

            if isinstance(i_fid, str) and i_fid:
                referenced_ids.add(i_fid)
                if enforce_manifest_links and i_fid not in manifest_by_id:
                    add_issue(errors, "REF_IMAGE_FILE_DANGLING", loc, "Reference image file_id not in manifest.", i_fid)
            else:
                add_issue(errors, "REF_IMAGE_FILE_MISSING", loc, "Reference image has no file_id.")

            if i_key and i_label.startswith(i_key):
                add_issue(
                    warnings,
                    "REF_IMAGE_LABEL_DUPLICATES_KEY",
                    loc,
                    "Image label repeats its key prefix.",
                    f"{i_key} -> {i_label}",
                )

            # Hard structural check (four/five-view / cropped-head / branch master)
            struct_hit = REF_GROUP_STRUCTURAL_VIOLATION_RE.search(f"{g_title} {i_label}")
            if struct_hit:
                add_issue(
                    errors,
                    "REF_GROUP_NON_BASELINE_CONTENT",
                    loc,
                    "L2 reference_groups contains four- or five-view/cropped-head/branch master instead of baseline multi-angle.",
                    f"{g_title} / {i_label} (matched: {struct_hit.group(0)})",
                )
            else:
                # Soft review clue only on image label (prevents false positive on valid costume angles)
                clue_hit = REF_IMAGE_COSTUME_CLUE_RE.search(i_label)
                if clue_hit:
                    add_issue(
                        warnings,
                        "REF_GROUP_COSTUME_CLUE",
                        loc,
                        "Image label mentions a costume term; verify this is a baseline multi-angle and not a costume branch.",
                        f"{i_label} (clue: {clue_hit.group(0)})",
                    )

            parts = i_key.split("-")
            if len(parts) >= 3:
                suffix = parts[-1]
                if re.fullmatch(r"V\d+", suffix):
                    key_shapes.add("V-numbered")
                elif re.fullmatch(r"\d+", suffix):
                    key_shapes.add("bare-numbered")

        if len(key_shapes) > 1:
            add_issue(
                warnings,
                "REF_GROUP_NAMING_INCONSISTENT",
                f"reference_groups[{g_key}]",
                "Inconsistent image key numbering styles within the same group.",
                ", ".join(sorted(key_shapes)),
            )

    # 5. L3 extensions
    completed_checks.append("l3_extensions")
    extensions_raw = character.get("extensions")
    if extensions_raw is not None and not isinstance(extensions_raw, list):
        add_issue(errors, "EXTENSIONS_INVALID_TYPE", "character.extensions", "extensions must be a list.")
        extensions: list[Any] = []
    else:
        extensions = extensions_raw or []

    seen_ext_keys: set[str] = set()
    seen_numbers: dict[int, str] = {}
    ordered_numbers: list[int] = []
    last_number: int | None = None

    for e_idx, ext in enumerate(extensions):
        if not isinstance(ext, dict):
            add_issue(errors, "EXT_INVALID_ITEM", f"extensions[{e_idx}]", "Extension entry must be an object.")
            continue
        e_key = str(ext.get("key") or f"ext[{e_idx}]")
        e_title = str(ext.get("title") or ext.get("name") or "")
        e_text_blob = "\n".join(
            str(ext.get(k) or "") for k in ("summary", "overview", "description", "prompt")
        )
        loc = f"extensions[{e_key}]"

        if e_key in seen_ext_keys:
            add_issue(errors, "EXT_KEY_DUPLICATE", loc, "Duplicate extension key.", e_key)
        seen_ext_keys.add(e_key)

        res_ids = collect_str_list(ext, "result_file_ids")
        ref_ids = collect_str_list(ext, "reference_file_ids")
        extra_file_ids = collect_str_list(ext, "file_ids")
        cov_id = ext.get("cover_file_id") if isinstance(ext.get("cover_file_id"), str) and ext.get("cover_file_id") else None
        img_id = ext.get("image_file_id") if isinstance(ext.get("image_file_id"), str) and ext.get("image_file_id") else None

        all_ext_ids = res_ids + ref_ids + extra_file_ids + ([cov_id] if cov_id else []) + ([img_id] if img_id else [])
        for fid in all_ext_ids:
            referenced_ids.add(fid)
            if enforce_manifest_links and fid not in manifest_by_id:
                add_issue(errors, "EXT_FILE_DANGLING", loc, "Extension references missing file_id.", fid)

        # Duplicate L1 sheet
        if (sheet_id and (sheet_id in res_ids or sheet_id == cov_id or sheet_id == img_id)) or EXT_DUPLICATE_SHEET_RE.search(e_title):
            add_issue(
                errors,
                "EXT_DUPLICATES_SHEET",
                loc,
                "Extension duplicates L1 character sheet.",
                e_title or e_key,
            )

        # Distinguish truly empty card vs card with reference/preview media but 0 delivered results
        if not all_ext_ids:
            add_issue(
                errors,
                "EXT_EMPTY_MEDIA",
                loc,
                "Extension card has zero media files (no results, references, cover, or image_file_id).",
                e_title or e_key,
            )
        elif not res_ids:
            add_issue(
                errors,
                "EXT_MISSING_RESULTS",
                loc,
                f"Extension has no delivered result_file_ids (refs={len(ref_ids)}, file_ids={len(extra_file_ids)}, image_file_id={'yes' if img_id else 'no'}).",
                e_title or e_key,
            )
        elif not img_id:
            add_issue(
                errors,
                "EXT_COVER_IMAGE_MISSING",
                loc,
                "Extension has result_file_ids but lacks image_file_id (list card will display '未添加图片').",
                e_title or e_key,
            )

        if len(res_ids) > 99:
            add_issue(
                errors,
                "EXT_RESULT_LIMIT_EXCEEDED",
                loc,
                f"Photobook/extension has {len(res_ids)} results, exceeding max limit of 99.",
                e_title or e_key,
            )

        res_meta = ext.get("result_meta")
        if isinstance(res_meta, dict):
            for mf_id, m_obj in res_meta.items():
                if isinstance(m_obj, dict):
                    mlbl = m_obj.get("label")
                    if isinstance(mlbl, str) and len(mlbl) > 40:
                        add_issue(
                            errors,
                            "EXT_RESULT_LABEL_TOO_LONG",
                            f"{loc}.result_meta[{mf_id}].label",
                            f"result_meta label length {len(mlbl)} exceeds 40 chars (breaks Studio UI parser).",
                            mlbl[:50],
                        )

        # Misplaced L2 baseline multi-angle / expression
        base_hit = EXT_BASELINE_MISPLACED_RE.search(e_title)
        if base_hit:
            add_issue(
                errors,
                "EXT_BASELINE_MISPLACED",
                loc,
                "Baseline multi-angle/expression reference is misplaced inside L3 extensions.",
                f"{e_title} (matched: {base_hit.group(0)})",
            )

        # L4 experiment / lab / celebrity pollution
        l4_hit = EXT_L4_POLLUTION_RE.search(f"{e_title} {e_key}")
        if l4_hit:
            add_issue(
                errors,
                "EXT_L4_EXPERIMENT_POLLUTION",
                loc,
                "L4 experiment, rejected candidate, observation photo, or meta status card pollutes L3 extensions.",
                f"{e_title} (matched: {l4_hit.group(0)})",
            )
            if EXT_APPROVED_HINT_RE.search(e_title):
                add_issue(
                    warnings,
                    "PROMOTION_CANDIDATE_EXTRACT_REQUIRED",
                    loc,
                    "L4 experiment card mentions approved/frozen samples; extract approved file_id, hash & approval scope before removing card.",
                    e_title,
                )

        # Leading numeric prefix conflict, ordering & gap tracking
        num_match = LEADING_NUMBER_RE.match(e_title.strip())
        if num_match:
            num_val = int(num_match.group(1))
            ordered_numbers.append(num_val)
            if num_val in seen_numbers:
                add_issue(
                    errors,
                    "EXT_NUMBER_CONFLICT",
                    loc,
                    f"Leading number {num_match.group(1)} conflicts with {seen_numbers[num_val]}.",
                    e_title,
                )
            else:
                seen_numbers[num_val] = f"{e_key} ({e_title})"
            if last_number is not None and num_val < last_number:
                add_issue(
                    warnings,
                    "EXT_NUMBER_OUT_OF_ORDER",
                    loc,
                    f"Leading number {num_val:03d} appears after {last_number:03d}.",
                    e_title,
                )
            last_number = max(last_number or 0, num_val)

        # Benchmark / debug dump in summary / overview / prompt
        if BENCHMARK_DUMP_RE.search(e_text_blob):
            add_issue(
                warnings,
                "EXT_SUMMARY_BENCHMARK_DUMP",
                loc,
                "Extension text (summary/overview/prompt) contains model benchmark or debug dump.",
                e_title or e_key,
            )

    # Check numeric sequence gaps (e.g. 001 -> 003 missing 002)
    if len(seen_numbers) >= 2:
        sorted_nums = sorted(seen_numbers.keys())
        missing_nums = [n for n in range(sorted_nums[0], sorted_nums[-1] + 1) if n not in seen_numbers]
        if missing_nums:
            add_issue(
                warnings,
                "EXT_NUMBER_GAP",
                "character.extensions",
                f"Missing extension numbers between {sorted_nums[0]:03d} and {sorted_nums[-1]:03d}.",
                ", ".join(f"{n:03d}" for n in missing_nums),
            )

    # 6. Manifest .tmp residue & orphan files
    tmp_files: list[str] = []
    orphan_files: list[str] = []
    if enforce_manifest_links:
        tmp_files = sorted(p for p in manifest_by_id.values() if p.startswith(".tmp/") or "/.tmp/" in p)
        if tmp_files:
            add_issue(
                errors,
                "MANIFEST_TMP_RESIDUE",
                "manifest.files",
                f"Manifest contains {len(tmp_files)} temporary .tmp/ files (see report.tmp_files for full list).",
                ", ".join(tmp_files[:5]),
            )

        orphan_files = sorted(
            path
            for fid, path in manifest_by_id.items()
            if fid not in referenced_ids and not path.endswith(".json") and not path.endswith(".md")
        )
        if orphan_files:
            add_issue(
                warnings,
                "MANIFEST_ORPHAN_FILES",
                "manifest.files",
                f"Manifest contains {len(orphan_files)} unreferenced media files (see report.orphan_files for full list).",
                ", ".join(orphan_files[:5]),
            )

    return {
        "passed": len(errors) == 0,
        "manifest_state": manifest_state,
        "summary": {
            "errors": len(errors),
            "warnings": len(warnings),
            "reference_groups": len(ref_groups),
            "extensions": len(extensions),
            "manifest_files": len(manifest_by_id),
            "tmp_files": len(tmp_files),
            "orphan_files": len(orphan_files),
        },
        "completed_checks": completed_checks,
        "skipped_checks": skipped_checks,
        "manual_review_required": manual_review_required,
        "errors": errors,
        "warnings": warnings,
        "tmp_files": tmp_files,
        "orphan_files": orphan_files,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# 角色项目体检报告",
        "",
        f"- 结论：`{'PASS' if report['passed'] else 'FAIL'}`（Manifest 状态：`{report.get('manifest_state', 'unknown')}`）",
        f"- 告警统计：Errors `{s['errors']}`｜Warnings `{s['warnings']}`",
        f"- 对象统计：参考图组 `{s.get('reference_groups', 0)}`｜扩展条目 `{s.get('extensions', 0)}`｜Manifest 文件 `{s.get('manifest_files', 0)}`｜`.tmp/` 文件 `{s.get('tmp_files', 0)}`｜未引用媒体 `{s.get('orphan_files', 0)}`",
        f"- 已执行检查：`{', '.join(report.get('completed_checks', [])) or '无'}`",
        f"- 跳过检查：`{', '.join(report.get('skipped_checks', [])) or '无'}`",
        "",
    ]
    if report["errors"]:
        lines.append("## Errors（必须整改）")
        lines.append("")
        for item in report["errors"]:
            ev = f"（证据：`{item['evidence']}`）" if item.get("evidence") else ""
            lines.append(f"- `{item['code']}` @ `{item['location']}`：{item['message']}{ev}")
        lines.append("")
    if report["warnings"]:
        lines.append("## Warnings（建议清理或核查）")
        lines.append("")
        for item in report["warnings"]:
            ev = f"（证据：`{item['evidence']}`）" if item.get("evidence") else ""
            lines.append(f"- `{item['code']}` @ `{item['location']}`：{item['message']}{ev}")
        lines.append("")
    if report.get("manual_review_required"):
        lines.append("## 人工必审项（静态脚本不可替代）")
        lines.append("")
        for item in report["manual_review_required"]:
            lines.append(f"- {item}")
        lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit VF Studio character project snapshot JSON.")
    parser.add_argument("snapshot", type=Path, help="Path to project snapshot JSON or project-content.json")
    parser.add_argument("--output", type=Path, default=None, help="Optional path to write JSON report")
    parser.add_argument("--markdown", type=Path, default=None, help="Optional path to write Markdown report")
    args = parser.parse_args(argv)

    if not args.snapshot.is_file():
        print(f"ERROR: snapshot file not found: {args.snapshot}", file=sys.stderr)
        return 2

    try:
        raw = json.loads(args.snapshot.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"ERROR: failed to parse JSON: {exc}", file=sys.stderr)
        return 2

    if not isinstance(raw, dict):
        print("ERROR: snapshot root must be a JSON object", file=sys.stderr)
        return 2

    report = audit_snapshot(raw)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.markdown:
        args.markdown.parent.mkdir(parents=True, exist_ok=True)
        args.markdown.write_text(render_markdown(report), encoding="utf-8")

    print(json.dumps(report["summary"], ensure_ascii=False))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
