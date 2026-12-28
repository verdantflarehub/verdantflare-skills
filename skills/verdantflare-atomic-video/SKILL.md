---
name: verdantflare-atomic-video
description: 含 Muse Video 2 个人渠道只读报价。用户选择 VF 视频生成时，通过 Studio Video MCP 执行文生视频（T2V）、图生视频（I2V）、首尾帧视频（FL2V）与多参考全能视频（REF2V），支持按场景指定逻辑模型（即梦 Jimeng、Seedance 2.6、HappyWan、Kling 4.5、H3、SD2、Veo、Omni 1.2 Flash、Grok、Wan 3.0 等），内部按已注册能力映射渠道并核实参数、报价与 K09 内容分级。
metadata:
  version: "0.5.7"
---

# VerdantFlare Video

## 1. 范围与边界

用户明确要求不用 VF、只用指定客户端生成视频时，跳过本技能及其 Studio 调用，由宿主使用符合要求的可用工具。能力缺失时说明具体缺口。原生产物按指定方式交付，不自动同步。仅在 VF 制作中指定模型名时，沿用本技能并在提交前说明路径。

本技能通过 Studio MCP 统一网关（`video.create/status/result/rate_content/capabilities/preflight/import*` 及 `video.regenerate_2k/interpolate/character_swap`）生成、恢复与下载视频；不直连底层 Runtime 或供应商，不持有或发送供应商密钥。AI 短剧阶段成果默认同步至原 Studio 项目（沿用真实 `project_id`）；仅本地或只读讨论的限定优先。Project、Artifact 与 World 生命周期遵循[共同接入规则](https://github.com/verdantflarehub/verdantflare-skills/blob/verdantflare-video-v0.4.1/skills/_shared/project-world.md)，认证与旧令牌排查见[环境说明](https://github.com/verdantflarehub/verdantflare-skills/blob/verdantflare-video-v0.4.0/skills/ENVIRONMENT.md)。

**模型选型与自动路由**：上层专员或调用方通过 `model`（及可选 `route`）选引擎，渠道参数与 GPU 租约由本技能内部管理（失败不静默换渠道）——5090 本地 H3 默认 `h3-fasth3`（`fasth3-nvfp4`），冷备 `h3-singularity`（`du-0`）；云端 H3 Ref2VA 与 Seedance 2.0 走 `fal`；即梦官方 CLI 渠道走 **即梦**（`route=jimeng`，含 `seedance_2_6` / `seedance_2_6_flash` / `happy_wan` / `kling_4_5_preview` / `kling_4_5_preview_draft` / `kling_4_5_preview_promote`）；Google 系列（Veo / Omni 1.2 Flash）默认一律走 **Google Flow**（`route=google-flow`），仅显式指定时用 Google AI Studio（`route=google`）；另有 Grok（`route=grok`）与 Higgsfield（`wan3_0` / `seedance_2_5_draft`）。新视频交付与同步前必须完成抽帧与 K09 `video.rate_content`。本地 GPU 排队返回 `queued`（`waiting_gpu_lease`）属正常等待，严禁取消重建或手动关停其他 GPU 实例。

用户指定即梦时，固定 `route=jimeng`，按[渠道参数](references/channels.md)核对模型与模式。Seedance 2.6 标准版使用 `model=seedance_2_6`，不要套用其他渠道的 SD2 默认值。先做 `video.preflight`，仅查询或预检时到此停止。

**Muse 个人渠道**目前仅支持只读报价。指定 `route=muse` 和 `model=muse-video-2`，先核对 `video.capabilities`。定稿转视频用 video.create，将选定图片的固定版本作为 references.images 中的 first_frame。用下方 budget 查询实际操作。积分未知时停在报价，零积分无需确认，正积分须获本次批准。未开放执行时说明原因，不切换其他渠道。登录和官网代理仅由 Muse App 管理。

## 2. 能力清单与按任务读取

按要执行的视频原子能力直达对应入口（调用时通过 `model` 入参指定逻辑模型）：

**表 2-1 视频能力入口**

| 原子能力   | 入口文档                                                  |
| :--------- | :-------------------------------------------------------- |
| 文生视频   | [01.t2v](references/01.t2v.entrypoint.md)                 |
| 图生视频   | [02.i2v](references/02.i2v.entrypoint.md)                 |
| 首尾帧视频 | [03.fl2v](references/03.fl2v.entrypoint.md)               |
| 多参考视频 | [04.ref2v](references/04.ref2v.entrypoint.md)             |
| 单镜稿建议 | [05.shot-advice](references/05.shot-advice.entrypoint.md) |

动作迁移见[参考视频驱动目标角色](references/04.ref2v.entrypoint.md#34-动作迁移)。

跨能力 MCP 契约、模型/渠道路由与验收门禁见 [00.common.rules](references/00.common.rules.md)、[00.common.acceptance](references/00.common.acceptance.md) 及渠道附录 [channels](references/channels.md)（由各能力入口引用）。

## 3. 工具与命令

用 `budget --tool video.create --arguments-file request.json` 只读查询目标操作，按实际工具替换名称。逐项报告原生消耗、未知原因和可用的 `points`。复用覆盖本次规格的用户批准，未批准先停在报价。执行和重试不携带费用上限或报价结果。

主客户端为 [video_client.py](scripts/video_client.py)（需 Python 3.10+），H3 提示词静态检查器为 [validate_h3_prompt.py](scripts/validate_h3_prompt.py)，Higgsfield 管理员私有 CLI 为 [higgsfield.py](scripts/higgsfield.py)。完整参数与恢复流程见 [04.ref2v.entrypoint.md](references/04.ref2v.entrypoint.md)。

```sh
python scripts/video_client.py check

python scripts/video_client.py generate --project-id <project_id> --idempotency-key <key> --route <route> --prompt "<prompt>"
python scripts/video_client.py result <task_id> --project-id <project_id> --revision-id <revision_id> --output <out.mp4>
python scripts/validate_h3_prompt.py request.json preflight.json
```

仅在用户主动要求单镜稿优化建议时，调用[单镜稿只读建议](references/05.shot-advice.entrypoint.md)。常规转译只处理格式、素材绑定和必要的技术诊断。警告不暂停执行，不改写作者意图。

为即梦 Seedance 2.6 编写或审阅单镜提示词时，先读[提示词建设流程](references/adapters/seedance-2.6/workflow.md)，按戏份选读专题。宿主审阅稿与下方命令行输出分开核对，命令行仍按现有规则独立编译。

收到独立 Shot.yaml 时，先用 `scripts/video_client.py compile-shot --shot <Shot.yaml>` 离线预览。授权投送时用 `generate --shot` 读取同一原稿，按模型自动转译和绑定已登记的固定版本。不要手工拼接导演原稿。即梦 Seedance 2.6 的预检、素材和模型限制见[单镜稿转译](references/shot-yaml.md)。

接到执行导演逐镜索引时，通过 `scripts/video_client.py compile-shot` 读取已签收的第三版索引、逐镜行动、实际有序输入与导入记录，按所选渠道编译并冻结本镜请求。参数与参考用途见[逐镜编译](references/prompting.md#12-导演逐镜索引编译)。
