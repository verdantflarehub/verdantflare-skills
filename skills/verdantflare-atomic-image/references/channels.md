# verdantflare-atomic-image：模型与渠道参数附录（channels）

**ChatGPT 出图免询价。** 实际使用 ChatGPT（Codex）时，按原业务授权直接生成、组图或编辑，无需费用确认。用户主动询价时，如实说明 `chatgpt_budget_exempt` 表示免询价，不能推断免费或填零。仅省略引擎不能判定免询价，须核对所选模型的实际渠道。

其他计价渠道用 `python scripts/image_client.py budget --tool image.create --arguments-file request.json` 查询。文件只放目标工具的业务参数，按实际操作替换工具名。直接使用 MCP 时调用 `image.budget`，传入 `tool` 和 `arguments`。查询不建单。

试装和 PhotoCraft 也通过 `image.budget` 询价。运行 `budget --tool tryon.create --arguments-file request.json` 时去掉 `idempotency_key`，按回执报告整单金额，不再乘张数。用 `tryon.retry` 查单项重试只传原 `task_id` 和 `index`，已有锁脸请求时可能无需新增锁脸。修图时将目标换成对应的 `photocraft.*` 操作，例如 `photocraft.color_grade`。这些命令只查价，不创建、重试或修改作品。

按来源分列 `items` 的原生单位和金额，保留零值。只有 `free` 表示确认免费，部分估算或未知须说明 `reason`。有 `points` 时以平台积分为主，缺失定价时不自行换算。复用覆盖本次规格和数量的明确批准，未获批准先停在报价。执行和重试只用原业务参数及幂等键，不写入报价、上限或积分，不自行转单。


本附录承接跨能力共享的模型到渠道自动映射、渠道专属参数与自托管 GPU 租约规则，由 [公共契约](00.common.rules.md) 及各能力入口按需引用。

## 1. 逻辑模型与渠道映射

**表 1-1 模型与渠道**

| 逻辑模型 / 引擎               | 内部渠道与详细附录                                                                   |
| :---------------------------- | :----------------------------------------------------------------------------------- |
| GPT Image 2.6                 | `codex`（默认），见[公共契约](00.common.rules.md)                                    |
| Google Flow | `google-flow`（`nano3`，Nano Banana 3） |
| Nano Banana 3                 | `gemini`（`gemini-nano-banana-3`，含 `svg_layering` 分层 SVG）                       |
| Google AI Studio              | `gemini`，见[google.md](google.md)                                     |
| Grok                          | `grok`（1K/2K 文生图与单图编辑），见[grok.md](grok.md)                               |
| Midjourney v9 / v8.2 / Niji 8 | `apimart`（APIMart 渠道，`midjourney-v9` / `midjourney-v8.2` / `midjourney-niji-8`） |
| MOSS-Image                    | `moss-image`（文字海报/坐标排版），见[moss-image.md](moss-image.md)                  |

## 2. 各渠道参数边界与 GPU 租约

1. **能力发现**：先调用 `image.capabilities` 确认目标 `engine` 已启用、配置完整且支持所需 `model`、画幅、参考数量与 `rate_content`。
2. **渠道专属参数**：
   - **Google Flow（`engine="google-flow"`）**：仅 `nano3`（Nano Banana 3）；画幅 `1:1`、`16:9` 或 `9:16`，最多 3 张参考图；可选 `upscale="2k" | "4k"`（默认关闭，`4k` 需 Ultra 账号，偶发失败降级保留 1K 原图并标 `upscale_status="fallback_original"`）。用 `image.budget` 按实际操作和所选 `upscale` 查询整单积分。放大缺价时保留未知，不沿用原图价格或假定免费。
   - Google 新出图只提供 **Nano Banana 3**。指定 Google 或 Nano Banana 3 时用 Google AI Studio（`engine="gemini"`，`model="gemini-nano-banana-3"`）。指定 Google Flow 时用 `engine="google-flow"`、`model="nano3"`。这两条 Google 路径均先查 `image.budget`。直连按 USD、Flow 按 credits 报告，缺价就说明未知。获批后按原规格执行，不传费用上限，失败不自动改投。 见[Google 图像调用](google.md)。
   - **Grok（`engine="grok"`）**：模型取 `image.capabilities` 声明，`image.edit` 仅接受 1 张同项目 `source_artifact_id` 且继承画幅，不走 REST CLI，详见[grok.md](grok.md)。
   - **APIMart（`engine="apimart"`）**：提供 `midjourney-v8.2`（`apimart` 渠道默认模型，覆盖文生图与 4 图 Edit）、`midjourney-v9`（须显式指定 `--model midjourney-v9`，仅开放文生图并支持 `--thinking` 深度推理自检模式；`engine="midjourney"` 会员渠道未指定 `model` 时默认使用 `midjourney-v9`）与 `midjourney-niji-8`，支持画幅 `1:1`、`16:9`、`9:16`、`4:3`、`3:4`、`3:2`、`2:3` 与 0–4 张参考图，不支持遮罩重绘（`inpaint`）。用 `image.budget` 查询美元估算。因官方 V9 首发尚无原生 V9 Edit 模型（官网对 V9 图编辑底层回退 V8.2 Edit Model），`midjourney-v9` 仅开放文生图，`image.edit`（走 `/v1/midjourney/generations/edits`）仅开放 `midjourney-v8.2` 与 `midjourney-niji-8`（显式传 `--model midjourney-v9` 执行 Edit 直接拦截报错，不静默降级），支持通过 `image_client.py` 传入 `--source-artifact-id` 与最多 3 个 `--ref-artifact-id`（合计 1–4 张已导入参考图），以及 `--raw --hd`、`--sref`（只接受数字风格码或 `random`，禁止 URL 和 `--cref`）、`--sw`、`--weird`、`--personalize`、`--negative-prompt`，一步直出调色、光影、风格与真实质感；**禁止对同一产物多跳串联 `Edit → Edit → Edit`**，不满意一律回到干净底图重新 1 步直出。
   - **MOSS-Image（`engine="moss-image"`）**：传入显式 `width`/`height`（16 倍数、`[512, 2048]`、总像素 `<=2M`）、可选 `layout`（`meta/items`，`box_2d=[x1,y1,x2,y2]`，最多 32 项）、`steps`/`cfg_scale`/`seed` 与独立 `negative_prompt`，详见[moss-image.md](moss-image.md)。
3. **GPU 排队与恢复**：自托管本地 GPU 引擎（`moss-image` 及 CUDA 版 `face-fusion`）由 Image MCP 自动向 Station GPU 调度器（`:5056`）申请显存租约并执行按需冷启动（`0 -> 1`）；云渠道与 CPU 模式 `face-fusion` 不占用本地 GPU 租约。返回 `queued`（`waiting_gpu_lease`）或 `ENGINE_NOT_READY` 属正常排队，继续轮询原 `task_id`，严禁重提或手动卸载其他 GPU 应用。

## 3. 防混用与失败红线

- **不混用专属字段**：`gemini` 不传 `mask` / `image.inpaint` 或 `moss-image` 字段；`grok` 不传 `quality`、`instructions`、遮罩、多参考、透明背景或 4K；`moss-image` 严禁传 `channel_account_id`、`prefer_4k`、`resolution="4k"`、`mask` 或 `image.inpaint`（传入必报 `INVALID_ARGUMENT`）。
- **角色一致性边界**：`moss-image` 参考图（1–3 张实验性 R2I）不保证人物身份一致，角色 IP 一致性出图不选 `moss-image`；实测 `gemini-nano-banana-3` 在中远景真人全身多图合成中存在明显锁脸崩坏（`<5/10`），严禁将其直接用于真人角色中远景定妆或全身合成交付，须改用 ROI 人脸贴回或 PhotoCraft 精修兜底（该模型主攻单图/多轮编辑、中英文排版海报、数据图表与 `svg_layering`）。用户明确指定时如实说明限制，不自动切换收费渠道。
- **失败不静默切渠道**：上游返回 `image_safety`、`prohibited_content`、`no_image_returned` 或真实配额错误时保留原 `reason_code` 并停止；`moss-image` 无人场景 `moss_mode="edit"` 另须核对 `execution.mode=edit`、`conditioning_mode=moss_edit_reference_latents` 与 `weight_sha256_checked`。

**Midjourney 速度档位**由 Studio 的渠道账号策略管理，默认 Fast。技能不发送速度字段，不在提示词、单张、批量、配方或重试中指定档位。调整档位在 Studio 完成。

Midjourney 会员渠道须显式指定 `engine=midjourney`；`midjourney-v9` / `midjourney-v8.2` / `midjourney-niji-8` 省略引擎仍走 APIMart。可选 `channel_account_id=default` 或 `acct_<8hex>`，指定后不换号；全部账号不可用时失败，不自动转单。查询 `image.budget`，原生用量单位 `gpu_minutes`，不能与 USD 相加。按实时能力区分生成、整图编辑、选区参考编辑与放大。组合能力见[选区入口](03.inpaint.entrypoint.md#21-midjourney-会员选区)。仅受控首验可使用 validation_only，未开放时停止。四候选按 `image.result` 的 `outputs` 逐条收取固定回执，各图分别核验摘要与 K09；恢复沿原任务，只补收缺失候选，不重新生成。
