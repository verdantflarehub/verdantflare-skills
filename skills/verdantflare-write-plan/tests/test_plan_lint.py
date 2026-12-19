"""Regression tests for verdantflare-write-plan/scripts/plan_lint.py."""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import plan_lint  # noqa: E402

def run_cli(*args: str) -> tuple[int, str, str]:
    out_buf, err_buf = io.StringIO(), io.StringIO()
    with mock.patch("sys.stdout", out_buf), mock.patch("sys.stderr", err_buf):
        try:
            rc = plan_lint.main(list(args))
        except SystemExit as exc:
            rc = int(exc.code) if isinstance(exc.code, int) else 2
    return rc, out_buf.getvalue(), err_buf.getvalue()


class PlanLintMutationTests(unittest.TestCase):

    def assert_gate(self, plan_path: Path, gate: str, expected_rc: int, expected_codes: list[str], **kwargs):
        issues, rc = plan_lint.check_plan(plan_path, gate, **kwargs)
        actual_codes = sorted({i.code for i in issues})
        self.assertEqual(rc, expected_rc, f"gate={gate} issues={issues}")
        self.assertEqual(actual_codes, sorted(expected_codes), f"gate={gate} issues={issues}")

    def test_archiving_keeps_repo_count_and_detects_two_source_repos(self):
        for folder, prefix in (("docs/plan", "../../"), ("docs/archive/plan", "../../../")):
            with self.subTest(folder=folder):
                path = Path(folder) / "2026.12.example.plan.md"
                design = prefix.removeprefix("../") + "design/overview.md"
                links = f"[Design]({design}) [Source]({prefix}repo-one/entry.py)"
                for second, expected in (("", False), (f" [Other]({prefix}repo-two/index.py)", True)):
                    doc = plan_lint.parse_doc_text(links + second, path)
                    rules = plan_lint.classify_content(doc.text, plan_doc=doc)["matched_rules"]
                    self.assertEqual("cross_repo_or_multidomain" in rules, expected)

    def test_f9_simple_plan_two_checkpoints_or_unapproved_complex_scope_blocks_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rc, _, _ = run_cli(
                "init", "--level", "simple", "--slug", "demo", "--title", "示例简单计划",
                "--owner", "Mengsk", "--date", "2026-11-15", "--root", str(root),
            )
            self.assertEqual(rc, 0)
            p = root / "docs/plan/2026.11.demo.plan.md"
            base = p.read_text("utf-8")
            self.assert_gate(p, "draft", 0, [])

            # Mutation 1: 2 checkpoints on simple plan
            two_cp = base.replace("### 3.2 人类检查点（0 个）", "### 3.2 人类检查点（2 个）\n\n#### 3.2.1 CP0\n\n#### 3.2.2 CP1")
            p.write_text(two_cp, encoding="utf-8")
            self.assert_gate(p, "draft", 1, ["PL-LVL-DOWNGRADE"])

            # Mutation 2: unapproved complex scope (cross-repo + DB Schema migration)
            p.write_text(
                base.replace("确认不涉及跨仓改造、公共契约变更或数据库迁移。", "本次需跨 3 个代码仓修改公共契约并执行数据库 Schema 迁移。"),
                encoding="utf-8",
            )
            self.assert_gate(p, "draft", 1, ["PL-LVL-DOWNGRADE"])

    def test_f10a_unlisted_or_wrong_repo_id_legacy_plan_blocks_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs/plan").mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
            p = root / "docs/plan/2026.10.old.plan.md"
            p.write_text("# 旧计划\n\n负责人：Mengsk\n计划状态：进行中\n\n## 1. 背景说明\n\n2026-10-15 立项。\n", encoding="utf-8")
            env = os.environ.copy()
            env["GIT_AUTHOR_DATE"] = "2026-10-15T10:00:00+08:00"
            env["GIT_COMMITTER_DATE"] = "2026-10-15T10:00:00+08:00"
            subprocess.run(["git", "add", "."], cwd=root, env=env, check=True)
            subprocess.run(["git", "commit", "-m", "init old legacy"], cwd=root, env=env, check=True, capture_output=True)

            # Without .legacy-plans.json -> PL-LVL-REQ
            self.assert_gate(p, "draft", 1, ["PL-LVL-REQ"], repo_id="org/repo-a")

            rc, _, _ = run_cli("freeze", "--root", str(root), "--repo-id", "org/repo-a")
            self.assertEqual(rc, 0)
            self.assert_gate(p, "draft", 0, [], repo_id="org/repo-a")

            # Unlisted plan added after freeze -> PL-LVL-REQ
            p_unlisted = root / "docs/plan/2026.11.unlisted.plan.md"
            p_unlisted.write_text("# 清单外计划\n\n负责人：Mengsk\n计划状态：草案\n\n## 1. 背景说明\n\n新立项。\n", encoding="utf-8")
            self.assert_gate(p_unlisted, "draft", 1, ["PL-LVL-REQ"], repo_id="org/repo-a")

            # Cross-repo wrong repo_id -> PL-LVL-REQ
            self.assert_gate(p, "draft", 1, ["PL-LVL-REQ"], repo_id="org/repo-b")

    def test_f10b_migrated_flag_or_git_history_ratchet_prevents_revert_escape(self):
        # Subcase A: Pure migrated: true ratchet (never committed 计划等级： to git history)
        with tempfile.TemporaryDirectory() as tmp_a:
            root_a = Path(tmp_a)
            (root_a / "docs/plan").mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=root_a, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root_a, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root_a, check=True)
            p_a = root_a / "docs/plan/2026.10.mig-flag.plan.md"
            initial_txt = "# 存量计划\n\n负责人：Mengsk\n计划状态：进行中\n\n## 1. 背景说明\n\n存量任务。\n"
            p_a.write_text(initial_txt, encoding="utf-8")
            env = os.environ.copy()
            env["GIT_AUTHOR_DATE"] = "2026-10-20T10:00:00+08:00"
            env["GIT_COMMITTER_DATE"] = "2026-10-20T10:00:00+08:00"
            subprocess.run(["git", "add", "."], cwd=root_a, env=env, check=True)
            subprocess.run(["git", "commit", "-m", "init legacy"], cwd=root_a, env=env, check=True, capture_output=True)

            rc, _, _ = run_cli("freeze", "--root", str(root_a), "--repo-id", "org/ratchet")
            self.assertEqual(rc, 0)
            rc2, _, _ = run_cli("freeze", "--root", str(root_a), "--repo-id", "org/ratchet")
            self.assertEqual(rc2, 2)
            self.assert_gate(p_a, "draft", 0, [], repo_id="org/ratchet")

            # Add 计划等级 in working tree (not committed), run migrate-legacy, then revert working tree text
            p_a.write_text(initial_txt.replace("计划状态：进行中", "计划等级：简单计划\n计划状态：进行中"), encoding="utf-8")
            rc_mig, _, _ = run_cli("migrate-legacy", str(p_a), "--root", str(root_a))
            self.assertEqual(rc_mig, 0)
            manifest_data = json.loads((root_a / "docs/plan/.legacy-plans.json").read_text("utf-8"))
            self.assertIs(manifest_data["plans"]["docs/plan/2026.10.mig-flag.plan.md"]["migrated"], True)
            p_a.write_text(initial_txt, encoding="utf-8")
            self.assert_gate(p_a, "draft", 1, ["PL-LVL-REQ"], repo_id="org/ratchet")

        # Subcase B: Pure git log -S ratchet (migrated remains False in .legacy-plans.json)
        with tempfile.TemporaryDirectory() as tmp_b:
            root_b = Path(tmp_b)
            (root_b / "docs/plan").mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=root_b, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root_b, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root_b, check=True)
            p_b = root_b / "docs/plan/2026.10.ratchet.plan.md"
            p_b.write_text(initial_txt, encoding="utf-8")
            env = os.environ.copy()
            env["GIT_AUTHOR_DATE"] = "2026-10-20T10:00:00+08:00"
            env["GIT_COMMITTER_DATE"] = "2026-10-20T10:00:00+08:00"
            subprocess.run(["git", "add", "."], cwd=root_b, env=env, check=True)
            subprocess.run(["git", "commit", "-m", "init legacy"], cwd=root_b, env=env, check=True, capture_output=True)
            run_cli("freeze", "--root", str(root_b), "--repo-id", "org/ratchet")

            p_b.write_text(initial_txt.replace("计划状态：进行中", "计划等级：简单计划\n计划状态：进行中"), encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=root_b, check=True)
            subprocess.run(["git", "commit", "-m", "grade plan"], cwd=root_b, check=True, capture_output=True)
            p_b.write_text(initial_txt, encoding="utf-8")
            manifest_b = json.loads((root_b / "docs/plan/.legacy-plans.json").read_text("utf-8"))
            self.assertIs(manifest_b["plans"]["docs/plan/2026.10.ratchet.plan.md"]["migrated"], False)
            self.assert_gate(p_b, "draft", 1, ["PL-LVL-REQ"], repo_id="org/ratchet")

    def test_p2_simple_s0_and_s1_plans_and_legacy_checkbox_update_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs/archive/plan").mkdir(parents=True)
            # (a) S0 0-CP zero-human-touch simple plan full lifecycle
            rc_s0, _, _ = run_cli(
                "init", "--level", "simple", "--slug", "s0-auto", "--title", "零人工自闭环修复",
                "--owner", "Mengsk", "--cp-mode", "s0", "--date", "2026-11-15", "--root", str(root),
            )
            self.assertEqual(rc_s0, 0)
            p_s0 = root / "docs/plan/2026.11.s0-auto.plan.md"
            self.assert_gate(p_s0, "draft", 0, [])
            txt_s0 = (
                p_s0.read_text("utf-8")
                .replace("完成 **0/2 项（0%）**", "完成 **1/2 项（50%）**")
                .replace("### 5.1 T1 实施与验证（0/1）", "### 5.1 T1 实施与验证（1/1）")
                .replace("- [ ] T1.1：", "- [x] T1.1：")
            )
            p_s0.write_text(txt_s0, encoding="utf-8")
            self.assert_gate(p_s0, "archive-preflight", 0, [])
            arc_s0 = root / "docs/archive/plan" / p_s0.name
            p_s0.write_text(
                txt_s0.replace("计划状态：草案", "计划状态：已完成")
                .replace("完成 **1/2 项（50%）**", "完成 **2/2 项（100%）**")
                .replace("### 5.2 T2 自验收与归档（0/1）", "### 5.2 T2 自验收与归档（1/1）")
                .replace("- [ ] T2.1：", "- [x] T2.1："),
                encoding="utf-8",
            )
            shutil.move(str(p_s0), str(arc_s0))
            self.assert_gate(arc_s0, "archive", 0, [])

            # (b) S1 1-CP simple plan with affirmative Ch.7 human approval
            rc, _, _ = run_cli(
                "init", "--level", "simple", "--slug", "s1-fix", "--title", "单点确认修复",
                "--owner", "Mengsk", "--cp-mode", "s1-cp1", "--date", "2026-11-15", "--root", str(root),
            )
            self.assertEqual(rc, 0)
            p = root / "docs/plan/2026.11.s1-fix.plan.md"
            self.assert_gate(p, "draft", 0, [])

            txt = (
                p.read_text("utf-8")
                .replace("完成 **0/2 项（0%）**", "完成 **1/2 项（50%）**")
                .replace("### 5.1 T1 实施与验证（0/1）", "### 5.1 T1 实施与验证（1/1）")
                .replace("- [ ] T1.1：", "- [x] T1.1：")
                .replace("当前结论**：待提交。", "当前结论**：已通过。")
                .replace(
                    "## 7. 审批记录\n\n暂无",
                    "## 7. 审批记录\n\n- **A01（2026-11-15，Mengsk 批准）**：单点体验确认通过，授权归档。",
                )
            )
            p.write_text(txt, encoding="utf-8")
            self.assert_gate(p, "archive-preflight", 0, [])

            arc_p = root / "docs/archive/plan" / p.name
            p.write_text(
                txt.replace("计划状态：草案", "计划状态：已完成")
                .replace("完成 **1/2 项（50%）**", "完成 **2/2 项（100%）**")
                .replace("### 5.2 T2 自验收与归档（0/1）", "### 5.2 T2 自验收与归档（1/1）")
                .replace("- [ ] T2.1：", "- [x] T2.1："),
                encoding="utf-8",
            )
            shutil.move(str(p), str(arc_p))
            self.assert_gate(arc_p, "archive", 0, [])

        # (c) Unmigrated frozen legacy plan normal checkbox progress update continues to pass draft
        with tempfile.TemporaryDirectory() as tmp_leg:
            leg_root = Path(tmp_leg)
            (leg_root / "docs/plan").mkdir(parents=True)
            subprocess.run(["git", "init"], cwd=leg_root, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=leg_root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=leg_root, check=True)
            leg_plan = leg_root / "docs/plan/2026.10.legacy-prog.plan.md"
            leg_txt = (
                "# 历史在途计划\n\n负责人：Mengsk\n计划状态：进行中\n\n"
                "## 1. 背景说明\n\n2026-10-18 立项。\n\n## 5. 当前进展\n\n- [ ] T1.1：存量子任务推进。\n"
            )
            leg_plan.write_text(leg_txt, encoding="utf-8")
            env = os.environ.copy()
            env["GIT_AUTHOR_DATE"] = "2026-10-18T10:00:00+08:00"
            env["GIT_COMMITTER_DATE"] = "2026-10-18T10:00:00+08:00"
            subprocess.run(["git", "add", "."], cwd=leg_root, env=env, check=True)
            subprocess.run(["git", "commit", "-m", "legacy init"], cwd=leg_root, env=env, check=True, capture_output=True)
            rc_frz, _, _ = run_cli("freeze", "--root", str(leg_root), "--repo-id", "org/legacy")
            self.assertEqual(rc_frz, 0)
            leg_plan.write_text(leg_txt.replace("- [ ] T1.1：", "- [x] T1.1："), encoding="utf-8")
            self.assert_gate(leg_plan, "draft", 0, [], repo_id="org/legacy")

    def test_p4_classify_mutual_exclusion_and_negation_immunity(self):
        rc_both, _, _ = run_cli("classify", "--text", "abc", "--plan", "x.md")
        self.assertEqual(rc_both, 2)

        rc_neg, out_neg, _ = run_cli(
            "classify",
            "--text",
            "修复单文件文案排版，不涉及跨仓改动，无需数据库 Schema 迁移，免除公共契约变更",
            "--json",
        )
        self.assertEqual(rc_neg, 0)
        res_neg = json.loads(out_neg)
        self.assertEqual(res_neg["level"], "简单计划")
        self.assertEqual(res_neg["recommended_mode"], "S0")
        self.assertEqual(res_neg["score"], 0)

        rc_pos, out_pos, _ = run_cli(
            "classify",
            "--text",
            "跨 3 个代码仓改造并发锁状态机并执行数据库 Schema 迁移",
            "--json",
        )
        self.assertEqual(rc_pos, 0)
        res_pos = json.loads(out_pos)
        self.assertEqual(res_pos["level"], "复杂研发计划")
        self.assertEqual(res_pos["recommended_mode"], "C2.complex")

    def test_m2_git_missing_or_query_failure_blocks_legacy_exemption_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs/plan").mkdir(parents=True)
            p = root / "docs/plan/2026.10.legacy-err.plan.md"
            p.write_text("# 旧计划\n\n负责人：Mengsk\n计划状态：进行中\n\n## 1. 背景说明\n\n2026-10-12 立项。\n", encoding="utf-8")
            run_cli("freeze", "--root", str(root), "--repo-id", "org/err-repo")

            # (a) Missing .git directory -> exit 2 PL-IO-ERR (never silently exempted!)
            self.assert_gate(p, "draft", 2, ["PL-IO-ERR"], repo_id="org/err-repo")

            # Initialize .git without commits (git log exits 128) -> exit 2 PL-IO-ERR
            subprocess.run(["git", "init"], cwd=root, check=True, capture_output=True)
            self.assert_gate(p, "draft", 2, ["PL-IO-ERR"], repo_id="org/err-repo")

            # Commit properly -> now passes cleanly (0)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=root, check=True)
            subprocess.run(["git", "config", "user.name", "Tester"], cwd=root, check=True)
            subprocess.run(["git", "add", "."], cwd=root, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=root, check=True, capture_output=True)
            self.assert_gate(p, "draft", 0, [], repo_id="org/err-repo")

            # (b) Simulate git subprocess timeout -> exit 2 PL-IO-ERR
            with mock.patch("plan_lint.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="git", timeout=8)):
                self.assert_gate(p, "draft", 2, ["PL-IO-ERR"], repo_id="org/err-repo")

class HumanPlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.args = ("init", "--level", "complex", "--slug", "demo", "--root", tmp.name,
                     "--title", "Demo", "--owner", "Owner", "--with-core-docs")
        self.assertEqual(run_cli(*self.args)[0], 0)
        self.plan = next(self.root.rglob("*.plan.md"))
        self.template = self.plan.read_text(encoding="utf-8")

    def check(self, gate, *events, done=4, actor="Owner"):
        text = self.template.replace("[ ]", "[x]", done).replace("0/1", "1/1", done)
        text = text.replace("0/5 项（0%）", f"{done}/5 项（{done * 20}%）")
        records = "\n".join(f"- A{i}（2026-12-18 {actor}）：{event}" for i, event in enumerate(events, 1))
        text = text.replace("## 7. 审批记录", "## 7. 审批记录\n\n" + records)
        if done == 5:
            text = text.replace("计划状态：草案", "计划状态：已完成")
        self.plan.write_text(text, encoding="utf-8")
        issues, rc = plan_lint.check_plan(self.plan, gate)
        return [i.code for i in issues]

    def test_plan_only(self):
        self.assertEqual(list(self.root.rglob("*.md")), [self.plan])
        self.assertEqual(self.check("draft", done=0), [])
        self.assertNotEqual(run_cli(*self.args)[0], 0)
        self.assertEqual(self.check("cp0", done=2), [])
        self.assertIn("PL-PROGRESS", self.check("cp0", done=1))

    def test_no_automatic_consent(self):
        for entry in ("", "CP0 已批准吗？", "CP0 未批准", "CP0 已取消", "CP0 暂停"):
            self.assertIn("PL-HUMAN", self.check("cp1", entry))
        self.assertIn("PL-HUMAN", self.check("cp1", "CP0 已批准", actor="Codex"))
        self.assertIn("PL-HUMAN", self.check("cp1", "CP0 已批准", "CP0 退回"))

    def test_intermediate(self):
        events = ["CP0 已批准。实施", "审核点[原型] 待审核", "审核点[接口] 暂停"]
        self.assertIn("PL-HUMAN", self.check("cp1", *events, "审核点[原型] 已通过"))
        self.assertEqual(self.check("cp1", *events, "审核点[原型] 已通过", "审核点[接口] 已取消"), [])

    def test_final(self):
        events = ["CP0 已批准", "CP1 已通过"]
        self.assertIn("PL-HUMAN", self.check("archive-preflight", events[0]))
        self.assertEqual(self.check("archive-preflight", *events), [])
        self.assertIn("PL-HUMAN", self.check("archive-preflight", *events, "CP1 退回"))
        self.assertIn("PL-HUMAN", self.check("archive-preflight", *events, "CP0 已批准"))
        self.plan = self.root / "docs/archive/plan" / self.plan.name
        self.plan.parent.mkdir(parents=True)
        (self.root / "docs/plan" / self.plan.name).rename(self.plan)
        self.assertEqual(self.check("archive", *events, done=5), [])

    def test_existing_approval_and_pause(self):
        self.assertEqual(self.check("cp1", "批准 CP0，按原方案实施。", actor="Owner 批准"), [])
        self.assertIn("PL-HUMAN", self.check("cp1", "CP0 已批准", "计划 暂停"))
        self.assertIn("PL-HUMAN", self.check("archive-preflight", "CP0 已批准", "CP1 已通过", "计划 暂停", "计划 恢复"))

    def test_legacy_stage_names(self):
        self.template = self.template.replace("工程自测与交付准备", "验收子计划").replace("人工最终验收", "人类验收子计划")
        self.assertEqual(self.check("cp1", "CP0 已批准"), [])

    def test_missing_stage(self):
        self.template = self.template.replace("### 5.4 T4", "### 5.4 T2")
        self.assertIn("PL-DRAFT-STRUCT", self.check("draft"))

    def test_invalid_input(self):
        for options in [("--slug", "../escape"), ("--owner", "name\nextra"), ("--title", "a\nb")]:
            self.assertEqual(run_cli(*self.args, *options)[0], 2)
