#!/usr/bin/env python3
"""Regression unit tests for audit_character_project.py."""

from __future__ import annotations

import unittest

from audit_character_project import audit_snapshot


def pairs(items: list[dict]) -> set[tuple[str, str]]:
    return {(item["code"], item["location"]) for item in items}


class TestAuditCharacterProject(unittest.TestCase):
    def test_reference_groups_exclude_outfit_sheets(self) -> None:
        for title, label, blocked in [
            ("角色四视图", "正面", True),
            ("基础角度", "造型四视图", True),
            ("基础角度", "人物五视图", True),
            ("基础角度", "第四视图", False),
        ]:
            with self.subTest(title=title, label=label):
                group = {
                    "key": "angles", "title": title,
                    "images": [{"key": "A01", "label": label, "file_id": "a"}],
                }
                report = audit_snapshot({"content": {"character": {"reference_groups": [group]}}})
                codes = {item["code"] for item in report["errors"]}
                self.assertEqual("REF_GROUP_NON_BASELINE_CONTENT" in codes, blocked)

    def test_clean_project_passes(self) -> None:
        snapshot = {
            "project": {"name": "晴子 · 角色设计", "cover_file_id": "f-portrait"},
            "manifest": {
                "files": [
                    {"file_id": "f-portrait", "path": "assets/portrait.png"},
                    {"file_id": "f-sheet", "path": "assets/sheet.png"},
                    {"file_id": "f-f01", "path": "assets/ref/F01.png"},
                    {"file_id": "f-ext01", "path": "assets/ext/001.png"},
                ]
            },
            "content": {
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-portrait",
                    "sheet_file_id": "f-sheet",
                    "fields": [
                        {"key": "invariants", "label": "固定特征", "value": "人物左侧酒窝深、右侧浅；柔和椭圆脸"},
                    ],
                    "reference_groups": [
                        {
                            "key": "base_angles",
                            "title": "基础角度",
                            "images": [{"key": "F01", "label": "正面平视", "file_id": "f-f01"}],
                        }
                    ],
                    "extensions": [
                        {
                            "key": "case001",
                            "title": "001 · 午后咖啡馆写真",
                            "image_file_id": "f-ext01",
                            "result_file_ids": ["f-ext01"],
                        }
                    ],
                }
            },
        }
        report = audit_snapshot(snapshot)
        self.assertTrue(report["passed"])
        self.assertEqual(report["manifest_state"], "present")
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)

    def test_explicit_empty_manifest_fails_dangling_links(self) -> None:
        snapshot = {
            "manifest": {"files": []},
            "content": {
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-portrait",
                    "sheet_file_id": "f-sheet",
                }
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])
        self.assertEqual(report["manifest_state"], "empty")
        err_pairs = pairs(report["errors"])
        self.assertIn(("PORTRAIT_FILE_DANGLING", "character.portrait_file_id"), err_pairs)
        self.assertIn(("SHEET_FILE_DANGLING", "character.sheet_file_id"), err_pairs)

    def test_missing_and_invalid_manifest_distinguished(self) -> None:
        raw_content = {
            "character": {
                "name": "晴子",
                "portrait_file_id": "f-portrait",
                "sheet_file_id": "f-sheet",
            }
        }
        r_missing = audit_snapshot(raw_content)
        self.assertEqual(r_missing["manifest_state"], "missing")
        self.assertIn(("MANIFEST_MISSING", "manifest.files"), pairs(r_missing["warnings"]))
        self.assertTrue(r_missing["skipped_checks"])

        r_invalid = audit_snapshot({"manifest": "not-an-object", "content": raw_content})
        self.assertFalse(r_invalid["passed"])
        self.assertEqual(r_invalid["manifest_state"], "invalid")
        self.assertIn(("MANIFEST_INVALID", "manifest.files"), pairs(r_invalid["errors"]))

    def test_counts_image_file_id_and_file_ids_no_false_orphan(self) -> None:
        snapshot = {
            "manifest": {
                "files": [
                    {"file_id": "f-p", "path": "p.png"},
                    {"file_id": "f-s", "path": "s.png"},
                    {"file_id": "f-img", "path": "ext/preview.png"},
                    {"file_id": "f-extra", "path": "ext/extra.png"},
                    {"file_id": "f-orphan", "path": "unused.png"},
                ]
            },
            "content": {
                "cover_file_id": "f-p",
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-p",
                    "sheet_file_id": "f-s",
                    "extensions": [
                        {
                            "key": "case001",
                            "title": "001 · 预览测试",
                            "image_file_id": "f-img",
                            "file_ids": ["f-extra"],
                            "result_file_ids": [],
                        }
                    ],
                },
            },
        }
        report = audit_snapshot(snapshot)
        self.assertEqual(report["orphan_files"], ["unused.png"])
        self.assertIn(("EXT_MISSING_RESULTS", "extensions[case001]"), pairs(report["errors"]))
        self.assertNotIn(("EXT_EMPTY_MEDIA", "extensions[case001]"), pairs(report["errors"]))

    def test_valid_costume_angle_label_is_warning_not_hard_error(self) -> None:
        snapshot = {
            "manifest": {
                "files": [
                    {"file_id": "f-p", "path": "p.png"},
                    {"file_id": "f-s", "path": "s.png"},
                    {"file_id": "f-a1", "path": "a1.png"},
                    {"file_id": "f-a2", "path": "a2.png"},
                ]
            },
            "content": {
                "cover_file_id": "f-p",
                "character": {
                    "name": "小月",
                    "portrait_file_id": "f-p",
                    "sheet_file_id": "f-s",
                    "reference_groups": [
                        {
                            "key": "eye0",
                            "title": "平视角度",
                            "images": [
                                {"key": "P01", "label": "学院风侧脸", "file_id": "f-a1"},
                                {"key": "P02", "label": "短礼服侧脸", "file_id": "f-a2"},
                            ],
                        }
                    ],
                },
            },
        }
        report = audit_snapshot(snapshot)
        self.assertTrue(report["passed"])
        warn_pairs = pairs(report["warnings"])
        self.assertIn(("REF_GROUP_COSTUME_CLUE", "reference_groups[eye0].images[P01]"), warn_pairs)
        self.assertIn(("REF_GROUP_COSTUME_CLUE", "reference_groups[eye0].images[P02]"), warn_pairs)

    def test_multi_pollution_four_way_mismatch_and_edge_cases(self) -> None:
        snapshot = {
            "manifest": {
                "files": [
                    {"file_id": "f-p", "path": "p.png"},
                    {"file_id": "f-p", "path": "p-dup.png"},
                    {"file_id": "f-s", "path": "s.png"},
                    {"file_id": "f-tmp", "path": ".tmp/lab/a.png"},
                ]
            },
            "content": {
                "cover_file_id": "f-p",
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-p",
                    "sheet_file_id": "f-s",
                    "portrait_prompt": "米白圆领针织衫、蓝色直筒牛仔裤",
                    "sheet_prompt": "横向四分无文字，精确比例待确认",
                    "fields": [
                        {"label": "基准造型", "value": "奶油白针织上衣"},
                        {"label": "体型比例", "value": "写实 7.5–8 头身，细项见第 5 章"},
                        {"label": "固定特征", "value": "微信图片_20261005203140.jpg ChatGPT gpt-image-2.5 idempotency_key=abc"},
                    ],
                    "reference_groups": [
                        {"key": "g1", "title": "组1", "images": [{"key": "A01", "label": "正面", "file_id": "f-p"}]},
                        {"key": "g2", "title": "组2", "images": [{"key": "A01", "label": "侧脸", "file_id": "f-p"}]},
                    ],
                    "extensions": [
                        {"key": "case001", "title": "001 · 咖啡馆", "result_file_ids": ["f-p"], "overview": "六渠道横向评测"},
                        {"key": "case003", "title": "003 · 书店", "result_file_ids": ["f-p"]},
                        {"key": "dimple_lab_r2", "title": "酒窝实验 r2 · E 图审通过", "result_file_ids": ["f-tmp"]},
                    ],
                },
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])

        # All 3 pollution hits on 固定特征 reported (no early break)
        field_errs = [e for e in report["errors"] if e["code"] == "FIELD_LOG_POLLUTION"]
        self.assertEqual(len(field_errs), 3)

        err_pairs = pairs(report["errors"])
        warn_pairs = pairs(report["warnings"])
        self.assertIn(("MANIFEST_DUPLICATE_FILE_ID", "manifest.files[1]"), err_pairs)
        self.assertIn(("MANIFEST_TMP_RESIDUE", "manifest.files"), err_pairs)
        self.assertIn(("EXT_L4_EXPERIMENT_POLLUTION", "extensions[dimple_lab_r2]"), err_pairs)

        self.assertIn(("PROMOTION_CANDIDATE_EXTRACT_REQUIRED", "extensions[dimple_lab_r2]"), warn_pairs)
        self.assertIn(("REF_IMAGE_KEY_CROSS_GROUP_DUPLICATE", "reference_groups[g2].images[A01]"), warn_pairs)
        self.assertIn(("EXT_NUMBER_GAP", "character.extensions"), warn_pairs)
        self.assertIn(("EXT_SUMMARY_BENCHMARK_DUMP", "extensions[case001]"), warn_pairs)
        self.assertIn(("FOUR_WAY_PROMPT_MISMATCH", "character.portrait_prompt/sheet_prompt vs fields[基准造型]"), warn_pairs)
        self.assertIn(("FOUR_WAY_PROMPT_MISMATCH", "character.sheet_prompt vs fields[体型比例]"), warn_pairs)

    def test_extensions_wrong_type_caught(self) -> None:
        snapshot = {
            "manifest": {"files": [{"file_id": "f-p", "path": "p.png"}]},
            "content": {
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-p",
                    "extensions": "bad-string",
                }
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])
        self.assertIn(("EXTENSIONS_INVALID_TYPE", "character.extensions"), pairs(report["errors"]))

    def test_nested_review_and_import_refs_protected_and_checked(self) -> None:
        snapshot = {
            "manifest": {
                "files": [
                    {"file_id": "f-p", "path": "p.png"},
                    {"file_id": "f-basis", "path": "reviews/basis.png"},
                    {"file_id": "f-rev", "path": "reviews/a.png"},
                    {"file_id": "f-imp", "path": "imports/target.png"},
                ]
            },
            "content": {
                "cover_file_id": "f-p",
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-p",
                    "sheet_file_id": "f-p",
                    "reference_reviews": [
                        {"basis_file_id": "f-basis", "files": [{"file_id": "f-rev"}]}
                    ],
                    "import_sources": [
                        {
                            "files": [
                                {"source_file_id": "src-other-proj", "target_file_id": "f-imp"},
                                {"source_file_id": "src-other-proj-2", "target_file_id": "f-missing"},
                            ]
                        }
                    ],
                },
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])
        self.assertEqual(report["orphan_files"], [])
        self.assertIn(
            ("IMPORT_TARGET_FILE_DANGLING", "character.import_sources[0].files[1].target_file_id"),
            pairs(report["errors"]),
        )

    def test_malformed_manifest_entry_fails(self) -> None:
        snapshot = {
            "manifest": {
                "files": [
                    {"file_id": "f-p", "path": "p.png"},
                    {},
                ]
            },
            "content": {
                "cover_file_id": "f-p",
                "character": {"name": "晴子", "portrait_file_id": "f-p", "sheet_file_id": "f-p"},
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])
        self.assertIn(("MANIFEST_ENTRY_INVALID", "manifest.files[1]"), pairs(report["errors"]))

    def test_extension_results_without_image_file_id_fails(self) -> None:
        snapshot = {
            "manifest": {"files": [{"file_id": "f-p", "path": "p.png"}]},
            "content": {
                "cover_file_id": "f-p",
                "character": {
                    "name": "晴子",
                    "portrait_file_id": "f-p",
                    "sheet_file_id": "f-p",
                    "extensions": [{"key": "ext001", "title": "001 · 缺封面", "result_file_ids": ["f-p"]}],
                },
            },
        }
        report = audit_snapshot(snapshot)
        self.assertFalse(report["passed"])
        self.assertIn(("EXT_COVER_IMAGE_MISSING", "extensions[ext001]"), pairs(report["errors"]))


if __name__ == "__main__":
    unittest.main()
