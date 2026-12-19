---
name: verdantflare-agent-grok
description: Grok（古若科）宿主通信适配层：经本机 MCP 向 Grok 会话投递、查询、续接、取消及读取结果，并同步会话索引到 VS Code AFK Pilot 面板。由 verdantflare-meta-agent 调用；派单给古若科请先用 verdantflare-meta-agent 按计划选定会话，不直接从本技能起步。
---

# Grok 与 AFK Pilot 智能体调度（verdantflare-agent-grok）

## 1. 编码规范

文档编码 `GK`；章节编码为两位；图表编号采用 `[GK][章节两位][字母与数字两位]`。技能可全局安装，运行服务通过本机配置定位。

## 2. 范围与边界

本技能是宿主通信适配层。派单、续接与会话选择先按 `verdantflare-meta-agent` 执行（一计划一会话、先查后建、有就排队），再由其调用本技能的工具；不直接据本技能自行选择或新建会话。

其他智能体通过七项 MCP 工具委托 Grok（古若科），跟踪持久任务并回收生成的媒体与代码产物。由于 Grok 无官方第一方 VS Code 扩展，默认采用 `acp` 模式（`grok agent --no-leader stdio`）落盘标准会话并自动同步 `client-state/session-meta.json`，使任务在 VS Code **AFK Pilot**（`grok.chat` 与 `grok.projects` 视图）中直接展示与回放；运行时自动探测最新有效 AFK Pilot 扩展与 Grok CLI，不锁定扩展版本号。

本技能不代替最终审美拍板或生产发布授权。首轮视觉母版仍须呈交人工审定后方可批量衍生。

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

优先使用宿主已连接的 `verdantflare-agent-grok` MCP 工具。服务端包自包含于 `scripts/verdantflare_agent_grok/`，[install.py](scripts/install.py) 负责同步技能至 `~/.agents/skills/`、构建独立虚拟环境运行时并向对端智能体注册 MCP，[launch.py](scripts/launch.py) 按持久安装配置（或 `VERDANTFLARE_AGENT_GROK_SERVICE`）启动服务与 CLI：

```powershell
python -X utf8 scripts/install.py --replace --register-mcp
python -X utf8 scripts/launch.py --call grok_capabilities
python -X utf8 scripts/launch.py
```
