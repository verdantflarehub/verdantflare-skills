# Google 图像调用（Google AI Studio 与 Google Flow）

> Google 新出图只提供 **Nano Banana 3**。指定 Google 或 Nano Banana 3 时用 Google AI Studio（`engine="gemini"`，`model="gemini-nano-banana-3"`）。指定 Google Flow 时用 `engine="google-flow"`、`model="nano3"`。这两条 Google 路径均先查 `image.budget`。直连按 USD、Flow 按 credits 报告，缺价就说明未知。获批后按原规格执行，不传费用上限，失败不自动改投。

## 1. 发现与渠道归属

通过 Studio MCP 调用 `image.capabilities`，确认 `engine="gemini"`（对应渠道应用 `channel_id="google"`，渠道展示名 `Google`）已启用并配置完整。新任务显式传入真实 `project_id` 与固定 `idempotency_key`。

Google 渠道图像模型遵循 **`display_name`（展示名）与 `model_id`（真实调用编码）分离** 规范，所有模型共享香蕉标识 `nano-banana.png`：

**表 1-1 模型编码**

| 展示名（`display_name`） | 模型编码（`model_id`）                                               |
| :----------------------- | :------------------------------------------------------------------- |
| Nano Banana 3 | Google AI Studio 使用 `gemini-nano-banana-3` |
| Nano Banana 3 | Google Flow 使用 `nano3` |

## 2. 请求参数与边界

- **支持操作**：`image.create`（或已注册的 `image.generate`）支持文生图（T2I）及携带 `source_artifact_id` / `reference_artifact_ids` 的多参考生图；`image.edit` 支持图生图（I2I）与多参考融合编辑（R2I），主参考图 `source_artifact_id` 必填，连同 `reference_artifact_ids` 合计 **1–6 张参考图**，单任务参考图总容量 `<= 24MB`。
- **画幅比例（`aspect_ratio`）**：支持 `1:1`、`2:3`、`3:2`、`3:4`、`4:3`、`9:16`、`16:9`（通过 `generationConfig.imageConfig.aspectRatio` 透传）。
- **分辨率与编码格式** 以当前渠道声明为准。下载后核对文件头、像素尺寸与 SHA-256，保留原始文件，转码和裁切副本单独登记。
- **渠道与费用查询**：`channel_account_id`（可选）指定 Google 渠道账户，省略时使用渠道默认账户。向 `image.budget` 传入目标工具和本次业务参数。分列已知小计与未知费用，平台未定价时保留 `points=null`。切换渠道后重新询价，核对已有批准是否覆盖新规格与费用。执行请求不带报价或批准字段。
- **写实人物参考提示词**（仅适用于 Studio 已登记的 AI 角色或已获授权的形象）：优先调用 `image.edit`（主参考图走 `source_artifact_id`），用英文自然语言描述场景、服装与角色外观特征，人物身份交由参考图传达，不写“严格复制参考图面部身份”一类祈使句；上游返回安全拦截或未出图时如实向用户报告 `reason_code`（如 `image_safety`、`prohibited_content`、`no_image_returned`），不自动换幂等键重提，也不反复改写措辞试探过滤边界。
- **显式拒绝的边界**：Google 渠道当前声明 `max_Reference_masks: 0`，**不支持遮罩局部重绘**（不调用 `image.inpaint`，不传 `mask_artifact_id` 或 `mask`）；不传 `moss-image` 专用的 `layout`、`steps`、`guidance` 参数；不将自适应原生 1K 尺寸伪造或插值冒充为 2K / 4K。

## 3. 恢复、分级评估与交付

1. 提交后立即保存 `task_id` 与原 `idempotency_key`。遇到等待超时或 `submission_unknown` 先按原键核对已有任务，不自动换键重提。
2. 下载产物后校验实际字节数、宽高、真实 MIME（JPEG / PNG）与 SHA-256，核对输出像素是否符合请求的 `1k` / `2k` / `4k` 档位。
3. 按 [生成后内容分级评估步骤](00.common.rules.md#4-生成后内容分级评估步骤k09-强制步骤) 与 [18+ 评估规范（rubric v1.0）](content-rating-rubric.md) 执行 K09 分级评估并调用 `image.rate_content` 提交结果，仅 `general` 产物归档至当前 Studio Project。
