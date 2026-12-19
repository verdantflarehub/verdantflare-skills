---
name: verdantflare-atomic-photocraft
description: 通过 VerdantFlare PhotoCraft MCP 执行非破坏性像素级后处理与分层 .psd 工程输出：真实人像肤色匀色加毛孔、五官体态微调与妆容高光、单色精准调色与电影 .cube LUT、写实伤疤刀伤叠层、分层烟雾与 ROI 局部无痕贴回。确定性像素精修走本技能，语义级重绘走 verdantflare-atomic-image。
---

# PhotoCraft 电影级后处理（verdantflare-atomic-photocraft）

## 1. 范围与边界

本技能为 `atomic` 底层原子技能，经 `verdantflare-studio` 统一 `/mcp` 入口调用独立纯 CPU 应用 `verdantflare-app-photocraft`（对外暴露 8 项工具：`photocraft.document.inspect`、`photocraft.operation.get` 及 6 项异步处理工具；不暴露原生 `command_batch`）。

**与 `verdantflare-atomic-image` 的明确路由规则**：

- 走 `verdantflare-atomic-photocraft`：确定性像素精修、AI 塑料脸匀色与加真实毛孔、眉毛/眼睛/鼻子/嘴巴及身材局部微调、妆容高光、单色调色（如让绿色更绿）、`.cube` LUT 跨镜校色、写实伤疤/刀伤/血迹、分层烟雾与 ROI 无痕贴回。
- 走 `verdantflare-atomic-image`：大角度重绘、表情或姿态重写、全新场景/物体生成等语义级改图。

## 2. 能力清单与按任务读取

按对外独立交付的后处理任务类型直达对应入口：

**表 2-1 能力入口**

| 原子能力 | 入口文档                                                                                  |
| :------- | :---------------------------------------------------------------------------------------- |
| 人像精修 | [01.portrait-retouch.entrypoint.md](references/01.portrait-retouch.entrypoint.md)         |
| 精准调色 | [02.color-grade.entrypoint.md](references/02.color-grade.entrypoint.md)                   |
| 写实伤妆 | [03.sfx-makeup.entrypoint.md](references/03.sfx-makeup.entrypoint.md)                     |
| 氛围合成 | [04.atmosphere-composite.entrypoint.md](references/04.atmosphere-composite.entrypoint.md) |

跨能力公共契约（Project 双锚定输入、五态异步台账、三件套交付与非破坏性红线）见 [00.common.rules.md](references/00.common.rules.md)。

## 3. 工具与命令

所有调用经 Studio `/mcp` 携 `STUDIO_BEARER_TOKEN` 发起，遵循 `idempotency_key` 幂等与 `photocraft.operation.get` 轮询收敛（状态枚举：`running / completed / failed / retryable / unknown`），严禁传入任意 URL 或宿主机本地路径。
