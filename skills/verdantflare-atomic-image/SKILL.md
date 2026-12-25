---
name: verdantflare-atomic-image
description: 用户选择 VF 图像制作时，通过 VerdantFlare Image MCP 执行文生图（T2I）、图生图/多参考编辑（I2I）与遮罩局部重绘（Inpaint），支持按场景指定逻辑模型（默认 GPT Image 2.6，可选 Nano Banana 2 / Nano Banana 3 / Grok / Midjourney V9（MJ9）与 v8.2 & Niji 8 / MOSS-Image），内部自动映射对应渠道并执行像素核验与 K09 内容分级。
---

# VerdantFlare Image

## 1. 范围与边界

<!-- image-routing:start -->

用户明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，本技能不适用。将该路径约束传递给上层导演与人物专员，使用宿主实际提供的原生生图工具；缺少原生能力时说明缺口，不能静默调用 VF、改为供应商脚本或自动上传结果。仅指定“GPT Image”表示模型偏好，在 VF 制作中沿用本技能，提交前简短说明“通过 VF 调用 GPT Image”。账号登录或 API Key 认证方式不决定执行路径。

<!-- image-routing:end -->

本技能通过 Studio Image MCP（`image.create/create_set/edit/inpaint/status/wait/result/rate_content` 及 `image.import*`）生成、编辑、同会话组图、恢复与下载具有不可变 Artifact 与 SHA-256 的图像候选。已绑定 Studio 项目的创作与返修默认完成素材传输、原项目保存及角色关联核验，沿用真实 `project_id`；仅本地、只讨论或暂不上传的明确限定优先。不负责 MV 导演或视频剪辑，不绕过 MCP/受控客户端直连供应商。

**模型选型与自动路由**：上层专员或调用方通过逻辑模型入参 `model` 选引擎，渠道网关由本技能内部自动映射（失败不静默切渠道）——默认 **GPT Image 2.6**（`engine="codex"`，`gpt-image-2.6-sunburst`）；指定 **Nano Banana 2 / 2.1 / Pro** 时默认一律走 **Google Flow**（`engine="google-flow"`，`nano2` / `nano21` / `nano-pro`，支持免费 `2k`/`4k` 超分），指定 **Nano Banana 3**（`gemini-nano-banana-3`）时走 Google AI Studio（`gemini`，支持原生 `/v1beta/interactions` `svg_layering` 5 层 SVG 输出；Google Flow `nano3` 随上游客户端开放后同步生效）；另有 **Grok**（单图轻编辑）与 **MOSS-Image**（文字海报/坐标排版，不保人脸一致）。生成产物在展示与同步前必须完成 K09 `image.rate_content`。

局部返修先按[视觉返修联合规则](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/_shared/visual-repair-consistency.md)冻结允许区/保护项；像素保留检查使用[检查器](scripts/check_protected_pixels.py)，依赖ffmpeg/ffprobe，只证明固定坐标保留，不判断几何或签发批准。

人物四视图或五视图、半身照或 16:9 档案卡先读当前版本 `verdantflare-crew-character` 的 01（半身照走 02，档案卡走 03），旧版见[人物设定技能](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/verdantflare-crew-character/SKILL.md)；Project/World 接入遵循[共同接入规则](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/_shared/project-world.md)，认证排查见[环境说明](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/ENVIRONMENT.md)。

V9 出图后需要局部精修时，固定单张候选，按[会员选区入口](references/03.inpaint.entrypoint.md#21-midjourney-会员选区)调用 V8.2 选区参考编辑。人物换脸优先按 02 第 3.4、3.5 节走 GPT Image。先核对组合能力，严禁缺遮罩改发整图。

**MJ9 会员渠道**先查 `image.capabilities`，显式使用 `engine=midjourney`、`model=midjourney-v9`。所有 MJ 请求均省略 `speed`，速度由 Studio 账号策略管理。省略引擎会走 APIMart。按[渠道参数](references/channels.md)核对账号、预算和四张候选，不自动换档、转单或重提。精简网关通过 `studio.discover_tools` 发现 `image.create` 并用 `studio.invoke_tool` 调用。

## 2. 能力清单与按任务读取

按要执行的图像原子能力直达对应入口（调用时通过 `model` 入参指定逻辑模型）：

**表 2-1 能力入口**

| 原子能力 | 入口文档                                                                          |
| :------- | :-------------------------------------------------------------------------------- |
| 文生图   | [01.t2i](references/01.t2i.entrypoint.md)                                         |
| 单轮多图 | [04.single-turn-multi-image](references/04.single-turn-multi-image.entrypoint.md) |
| 图生图   | [02.i2i-edit](references/02.i2i-edit.entrypoint.md)                               |
| 局部重绘 | [03.inpaint](references/03.inpaint.entrypoint.md)                                 |

跨能力公共契约、模型/渠道自动路由与 K09 分级见 [00.common.rules](references/00.common.rules.md) 及渠道附录 [channels](references/channels.md)（由各能力入口引用）。

写实画面出现假纹理、过锐或质感返修需求时，按[表面质感控制](references/surface-quality.md)核对原图与既有对照结论；不将未经验证的去纹理写法作为默认后缀。

## 3. 工具与命令

主客户端为 [image_client.py](scripts/image_client.py)（支持 Studio `/mcp` JSON-RPC 网关与受控下载校验），环境加载脚本为 [load_env.py](scripts/load_env.py)。完整参数与恢复流程见 [02.i2i-edit.entrypoint.md](references/02.i2i-edit.entrypoint.md)。

```text
python3 scripts/image_client.py stats
python3 scripts/image_client.py generate --project-id <project_id> --idempotency-key <key> --prompt "<prompt>" --wait -o <path>
python3 scripts/image_client.py generate-set --project-id <project_id> --idempotency-key <key> --prompt "<p1>" --prompt "<p2>" --output-dir <dir>
python3 scripts/image_client.py generate-batch --project-id <project_id> --manifest <tasks.json> --concurrency 4
python3 scripts/image_client.py status <task_id>
python3 scripts/image_client.py download <artifact_id> --output <path>
python3 scripts/image_client.py rate <task_id> --rating general --rubric-version "rubric v1.0"
```
