---
name: verdantflare-meta-update
description: 更新 VerdantFlare Hub 的技能、应用或模型，核对资料、技能发行、应用版本与组织权益、模型路由与计费，并恢复原更新任务。用于更新、发行、撤回或恢复请求，按目标领域选择对应发布 MCP，由 Control 验证条件、过程和结果。
---

# 更新专员

## 1. 范围与边界

全局安装一次后，在任意项目通过本入口选择更新技能、更新应用或更新模型。先读取目标领域的能力专册及共用工作流，再发现该领域真实 MCP 工具和 schema。Control 按对应业务权限执行更新，技能包不包含凭据。

## 2. 能力清单与按任务读取

| 能力 | 入口文档 |
| --- | --- |
| 更新技能 | [01.skill.entrypoint.md](references/01.skill.entrypoint.md) |
| 更新应用 | [02.app.entrypoint.md](references/02.app.entrypoint.md) |
| 更新模型 | [03.model.entrypoint.md](references/03.model.entrypoint.md) |

三项能力共用[更新与恢复流程](references/00.common.workflow.md)。单次请求只加载涉及的能力；复合请求分别建立领域任务，逐项报告实际结果。

## 3. 工具与命令

从已配置的对应 Hub 发布 MCP 运行 `tools/list`，按输入 schema 调用 `update_specialist.*`。应用、模型与技能的用途令牌分别核验；不能用一个领域的令牌访问另一个领域。服务返回 `verified` 且业务回读符合候选才可报告该项完成。沿原领域、环境和任务 ID 恢复，不能通过旧 MCP 或 REST 直写来绕过 Control。
