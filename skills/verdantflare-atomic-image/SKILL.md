---
name: verdantflare-atomic-image
description: 含 Muse Image 2 个人渠道只读报价。用户选择 VF 图像制作时，通过 VerdantFlare Image MCP 执行文生图（T2I）、图生图/多参考编辑（I2I）与遮罩局部重绘（Inpaint），支持按场景指定逻辑模型（默认 GPT Image 2.6，可选 Nano Banana 3 / Grok / Midjourney V9（MJ9）与 v8.2 & Niji 8 / MOSS-Image），内部自动映射对应渠道并执行像素核验与 K09 内容分级。
---

# VerdantFlare Image

## 1. 范围与边界

<!-- image-routing:start -->

用户明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，本技能不适用。将该路径约束传递给上层导演与人物专员，使用宿主实际提供的原生生图工具；缺少原生能力时说明缺口，不能静默调用 VF、改为供应商脚本或自动上传结果。仅指定“GPT Image”表示模型偏好，在 VF 制作中沿用本技能，提交前简短说明“通过 VF 调用 GPT Image”。账号登录或 API Key 认证方式不决定执行路径。

<!-- image-routing:end -->

本技能通过 Studio Image MCP（`image.create/create_set/edit/inpaint/status/wait/result/rate_content`）生成、编辑、同会话组图、恢复，并仅通过 Artifact 传输具有不可变 Artifact 与 SHA-256 的图像候选。已绑定 Studio 项目的创作与返修默认完成素材传输、原项目保存及角色关联核验，沿用真实 `project_id`；仅本地、只讨论或暂不上传的明确限定优先。不负责 MV 导演或视频剪辑，不绕过 MCP/受控客户端直连供应商。

**模型选型与自动路由**：上层专员或调用方通过逻辑模型入参 `model` 选引擎，渠道网关由本技能内部自动映射（失败不静默切渠道）——默认 **GPT Image 2.6**（`engine="codex"`，`gpt-image-2.6-sunburst`）；Google 新出图只提供 **Nano Banana 3**。指定 Google 或 Nano Banana 3 时用 Google AI Studio（`engine="gemini"`，`model="gemini-nano-banana-3"`）。指定 Google Flow 时用 `engine="google-flow"`、`model="nano3"`。这两条 Google 路径均先查 `image.budget`。直连按 USD、Flow 按 credits 报告，缺价就说明未知。获批后按原规格执行，不传费用上限，失败不自动改投。另有 **Grok**（单图轻编辑）与 **MOSS-Image**（文字海报/坐标排版，不保人脸一致）。生成产物在展示与同步前必须完成 K09 `image.rate_content`。

局部返修先按[视觉返修联合规则](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/_shared/visual-repair-consistency.md)冻结允许区/保护项；像素保留检查使用[检查器](scripts/check_protected_pixels.py)，依赖ffmpeg/ffprobe，只证明固定坐标保留，不判断几何或签发批准。

人物四视图或五视图、半身照或 16:9 档案卡先读当前版本 `verdantflare-crew-character` 的 01（半身照走 02，档案卡走 03），旧版见[人物设定技能](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/verdantflare-crew-character/SKILL.md)；Project/World 接入遵循[共同接入规则](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/_shared/project-world.md)，认证排查见[环境说明](https://github.com/verdantflarehub/verdantflare-skills/blob/1db3684f6d603231ea5de2aa476756656e99b16e/skills/ENVIRONMENT.md)。

V9 出图后需要局部精修时，固定单张候选，按[会员选区入口](references/03.inpaint.entrypoint.md#21-midjourney-会员选区)调用 V8.2 选区参考编辑。人物换脸优先按 02 第 3.4、3.5 节走 GPT Image。先核对组合能力，严禁缺遮罩改发整图。

**MJ9 会员渠道**先查 `image.capabilities`，显式使用 `engine=midjourney`、`model=midjourney-v9`。所有 MJ 请求均省略 `speed`，速度由 Studio 账号策略管理。省略引擎会走 APIMart。按[渠道参数](references/channels.md)核对账号、预算和四张候选，不自动换档、转单或重提。精简网关通过 `studio.discover_tools` 发现 `image.create` 并用 `studio.invoke_tool` 调用。

**Muse 个人渠道**目前仅支持只读报价。指定 `engine=muse` 和 `model=muse-image-2`，先核对 `image.capabilities`。改图用 image.edit，底图和参考图分别按固定版本传入。用下方 budget 查询实际操作。积分未知时停在报价，零积分无需确认，正积分须获本次批准。未开放执行时说明原因，不切换其他渠道。登录和官网代理仅由 Muse App 管理。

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

**ChatGPT 出图免询价。** 实际使用 ChatGPT（Codex）时，按原业务授权直接生成、组图或编辑，无需费用确认。用户主动询价时，如实说明 `chatgpt_budget_exempt` 表示免询价，不能推断免费或填零。仅省略引擎不能判定免询价，须核对所选模型的实际渠道。

试装和 PhotoCraft 也通过 `image.budget` 询价。运行 `budget --tool tryon.create --arguments-file request.json` 时去掉 `idempotency_key`，按回执报告整单金额，不再乘张数。用 `tryon.retry` 查单项重试只传原 `task_id` 和 `index`，已有锁脸请求时可能无需新增锁脸。修图时将目标换成对应的 `photocraft.*` 操作，例如 `photocraft.color_grade`。这些命令只查价，不创建、重试或修改作品。

其他计价渠道用 `budget --tool image.create --arguments-file request.json` 只读查询目标操作，按实际工具替换名称。逐项报告原生消耗、未知原因和可用的 `points`。复用覆盖本次规格的用户批准，未批准先停在报价。执行和重试不携带费用上限或报价结果。

主客户端为 [image_client.py](scripts/image_client.py)（支持 Studio `/mcp` JSON-RPC 网关与受控下载校验），环境加载脚本为 [load_env.py](scripts/load_env.py)。完整参数与恢复流程见 [02.i2i-edit.entrypoint.md](references/02.i2i-edit.entrypoint.md)。

先用 `generate --wait` 取得固定回执，再按获权项目修订取件。见[客户端命令](references/00.common.rules.md#5-客户端命令)。
