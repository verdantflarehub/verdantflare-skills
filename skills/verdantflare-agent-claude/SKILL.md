---
name: verdantflare-agent-claude
description: Claude Code（克劳德）宿主通信适配层：经本机 MCP 向 VS Code Claude Code 面板会话投递、查询、续接、取消及读取结果。由 verdantflare-meta-agent 调用；派单给克劳德请先用 verdantflare-meta-agent 按计划选定会话，不直接从本技能起步。
---

# Claude Code 智能体调度（verdantflare-agent-claude）

## 1. 编码规范

文档编码 `CC`；章节编码为两位；图表编号采用 `[CC][章节两位][字母与数字两位]`。技能可全局安装，运行服务通过本机配置定位。

## 2. 范围与边界

本技能是宿主通信适配层。派单先按 `verdantflare-meta-agent` 执行（一计划一会话、先查后建、有就排队），再调用本技能的工具并传入计划 ID `plan_key`，由服务按该规则自动复用、排队或新建面板会话。

其他智能体通过八项 MCP 工具命名会话、委托 Claude Code（克劳德），跟踪持久任务并回收结果。支持向指定的 VS Code Claude Code 面板在线会话注入任务（`panel`），也支持显式选择受管 CLI 流式会话（`managed`）。运行时自动发现最新已安装扩展与内置 CLI，不锁定扩展版本号。

新任务默认使用 `panel` 模式，使派单过程在 VS Code 面板可见；`managed` 会话被当前扩展从面板列表过滤，仅在用户明确要求时使用。用户已有面板即使空闲，也禁止擅自投递、续接、改名或取消；`panel` 派单传入 `plan_key` 后，服务只使用为该计划登记的会话：在线即复用，正忙则排队，没有或已关闭时才新开一个面板并登记；用户也在该面板对话不影响复用，忙时排队；调用方再把会话 ID 回写计划文首“协作会话”。空闲状态、同工作区或任务委托本身均不构成使用已有会话的授权。

本技能不代替人工决策或生产发布授权。调用者先确认工作区与目标会话状态，不能把离线历史 `.jsonl` 可读等同于 VS Code 面板会话在线可控。

Agent 间委托统一先应用 `verdantflare-meta-agent`：绑定计划、稳定任务身份和关联变更，登记 Session 名称、原生地址、执行及回传目标，再按本技能能力派单。通用协作规则不替代下述宿主权限、互斥、防递归和轮次校验；投递受理不等于接收方处理或任务验收。

## 3. 能力清单与按任务读取

按要执行的原子能力直达对应入口：

**表 3-1 能力入口**

| 原子能力（能干什么活） | 入口文档                                                          |
| :--------------------- | :---------------------------------------------------------------- |
| 派单续接               | [01.dispatch.entrypoint.md](references/01.dispatch.entrypoint.md) |
| 安装启动               | [02.install.entrypoint.md](references/02.install.entrypoint.md)   |

先读当前任务对应能力入口，无需通读其他能力文档。

## 4. 工具与命令

优先使用宿主已连接的 `verdantflare-agent-claude` MCP 工具。服务端包自包含于 `scripts/verdantflare_agent_claude/`，[install.py](scripts/install.py) 负责同步技能至 `~/.agents/skills/`、构建独立虚拟环境运行时并向对端智能体注册 MCP，[launch.py](scripts/launch.py) 按持久安装配置（或 `VERDANTFLARE_AGENT_CLAUDE_SERVICE`）启动服务与 CLI：

```powershell
python -X utf8 scripts/install.py --replace --register-mcp
python -X utf8 scripts/launch.py --call claude_capabilities
python -X utf8 scripts/launch.py
```
