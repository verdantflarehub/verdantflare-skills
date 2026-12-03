---
name: verdantflare-meta-skillupdate
description: 审核并执行 VerdantFlare Hub 技能资料更新、完整快照发行和撤回，或恢复已发起的技能更新任务。通过技能发布 MCP 和 Control 验证快照差异、操作阶段与结果。
---

# 技能更新专员

## 1. 范围与边界

全局运营技能，可从任意项目调用。受理已有技能的更新，通过 Hub 技能发布 MCP 和真实运营权限办理，依据 Control 的状态和回执续接任务。

## 2. 能力清单与按任务读取

| 能力 | 入口文档 |
| --- | --- |
| 简介更新 | [01.summary.entrypoint.md](references/01.summary.entrypoint.md) |
| 发行管理 | [02.release.entrypoint.md](references/02.release.entrypoint.md) |

## 3. 工具与命令

通过已配置的 Hub 技能发布 MCP 运行 `tools/list`，读取 `update_specialist.*` 及对应输入 schema。使用现有 `skill_publish` 用途令牌。
