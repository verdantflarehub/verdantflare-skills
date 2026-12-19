---
name: verdantflare-atomic-world
description: 通过 World MCP 提交数字片场重建、恢复或取消作业并发布通过审计的双层片场包，并开关 5090 L1 实时活片场（调灯、切机位、DLSS 5 增强、Take 录制与 L2 回放）。
---

# VerdantFlare World

## 1. 范围与边界

通过项目授权的 World MCP 管理重建作业、不可变片场修订与 L1 实时活片场会话。模型、容器及物理卡租约由服务维护。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力   | 入口文档                                                                |
| :--------- | :---------------------------------------------------------------------- |
| 重建提交   | [01.reconstruct.entrypoint.md](references/01.reconstruct.entrypoint.md) |
| 作业控制   | [02.job.entrypoint.md](references/02.job.entrypoint.md)                 |
| 片场包发布 | [03.publish.entrypoint.md](references/03.publish.entrypoint.md)         |
| 实时活片场 | [04.live-stage.entrypoint.md](references/04.live-stage.entrypoint.md)   |

## 3. 工具与命令

通过宿主已注册的 World MCP 调用对应入口中的工具，保留项目、作业、修订、会话与 Take 回执。
