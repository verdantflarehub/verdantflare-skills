# verdantflare-atomic-video：模型与渠道参数附录（channels）

用 `python scripts/video_client.py budget --tool video.create --arguments-file request.json` 查询。文件只放目标工具的业务参数，按实际操作替换工具名。直接使用 MCP 时调用 `video.budget`，传入 `tool` 和 `arguments`。查询不建单。

按来源分列 `items` 的原生单位和金额，保留零值。只有 `free` 表示确认免费，部分估算或未知须说明 `reason`。有 `points` 时以平台积分为主，缺失定价时不自行换算。复用覆盖本次规格和数量的明确批准，未获批准先停在报价。执行和重试只用原业务参数及幂等键，不写入报价、上限或积分，不自行转单。


本附录承接跨能力共享的模型到渠道映射、各渠道专属参数边界与配置校验，由 [公共 MCP 契约](00.common.rules.md) 及 `01~04` 能力入口按需引用。

## 1. 逻辑模型与渠道映射

**表 1-1 渠道专册**

| 渠道（`route`）                | 定位与专册                                                               |
| :----------------------------- | :----------------------------------------------------------------------- |
| `h3-fasth3` / `h3-singularity` | 5090 本地 H3，见[公共契约](00.common.rules.md)                           |
| `fal`                          | 云端 H3 Ref2VA 与 SD2，见[04.ref2v](04.ref2v.entrypoint.md)              |
| `google-flow`                  | Google 默认渠道，见[google-flow.md](google-flow.md)                      |
| `google`                       | Google AI Studio（仅显式），见[google.md](google.md)                     |
| `grok`                         | xAI Grok（T2V/I2V），见[grok.md](grok.md)                                |
| `jimeng`                       | 即梦官方全能画布 CLI，按实时目录选择 Seedance 2.6 / HappyWan / Kling 4.5 |
| `higgsfield`                   | 会员渠道与私有 CLI，见[higgsfield.md](higgsfield.md)                     |

各渠道核心规格：5090 本地 H3 默认 `h3-fasth3`（`fasth3-nvfp4` 8-NFE）、冷备 `h3-singularity`（`du-0` 4-NFE），支持 2K IC 与 RIFE 48 FPS；`fal` 含 `minimax-h3-ref2va`（480P、5–15s）与 `bytedance-seedance-2.0-reference-to-video`；`google-flow` 含 `veo-lite`/`omni-1.2-flash`；`grok` 支持 1–15s、`480p/720p`；`higgsfield` 含 `minimax_h3`（2K、4–15s，T2V/I2V/FL2V/R2V）、`wan3_0`、`seedance_2_5`、`seedance_2_5_draft` 等。历史 SD2 接口另见 [api.md](api.md)。

## 2. 各渠道专属参数与校验

1. **渠道发现与匹配**：执行 `python scripts/video_client.py check` 或调用 `video.capabilities`，按 `route + model`（含 `models[]` 别名）`+ mode` 精确匹配能力行，确认 `configured=true`、`enabled` 与创建 `inputSchema`。
2. **渠道专属规则**：
   - **即梦（`route=jimeng`）** 使用 `video.capabilities` 返回的模型标识，例如 Seedance 2.6 标准版 `seedance_2_6`、Flash 版 `seedance_2_6_flash`。按实际素材核对模式、时长、分辨率和引用限制。精简网关用 `studio.discover_tools` 按名称发现工具，使用 `studio.invoke_tool` 调用。用与创建一致的参数去掉 `idempotency_key` 后调用 `video.preflight`。预检缺失、失败或未允许提交时停止，保留原渠道和错误。
     即梦渠道的 6 项能力参考如下，实际可用性和参数以实时目录及预检为准。`seedance_2_6`（`720p/1080p/4k`、4–30s，T2V / 首尾帧 / M2V 最多 50 参考）、`seedance_2_6_flash`（`720p/1080p`、4–30s，T2V / 首尾帧 / M2V）、`happy_wan`（`480p/720p/1080p`、4–45s，T2V / 首尾帧 / M2V 最多 70 参考：50 图 + 10 视 + 10 音）、`kling_4_5_preview`（`1080p`、4–45s，仅 T2V / 首尾帧，不支持 M2V）、`kling_4_5_preview_draft`（`480p` 样片模式、4–45s，仅 T2V / 首尾帧），以及 `kling_4_5_preview_promote`（`video.promote_sample`，按同项目已完成的样片转为 1080p）。账号授权与积分刷新均在 Studio 即梦控制台完成，Skill 不接触任何 OAuth 凭据。
     **保留原表演时先查转正。** 核对入选的即梦 480p 样片仍有效。使用 `model=kling_4_5_preview_promote`、`mode=sample_promote`、`resolution=1080p` 和 `workflow_params.source_video_task_id` 传入原样片任务号，保留项目、画幅与时长。此模式不附新图、视频或音频。渠道调用号由服务端解析。用 `video.preflight` 核对 `resolved_output.operation=video.promote_sample`。再调用 `video.budget`，目标为 `video.create`，业务参数保留原样片任务号和转正规格。取得覆盖本次消耗的批准后提交。预检通过不证明已转正、费用为零或逐帧相同。改词、换图或新增烟光属于重拍，单独编号。转正不可用时保留原样片，不能静默改发普通图生视频。
   - **Google Flow（`route=google-flow`）**：凡调用 Veo / Omni 1.2 Flash 默认走此渠道；`veo-quality` 仅 `text_to_video`（`ref_cap=0`，**严禁传参考图或 `reference_to_video`**）；多图锁脸/场景用 `veo-lite`（最多 3 图）或 `omni-1.2-flash`（最多 7 图，3–15s，且唯一支持 `video_editing` 1 段 `>=3s` `.mp4` 原片 + 最多 7 图）；`omni-1.2-flash` 可选 `upscale="1080p"`（放大缺价时整单金额未知，失败降级 720p 并标 `upscale_status="fallback_original"`，`veo-lite` 不支持）；通过 `video.budget` 按实际规格查询渠道积分。Flow CLI 0.117.0 已将 Fast、Quality 标记为退役，旧目录列出的型号不能作为可提交依据。详见[google-flow.md](google-flow.md)。
   - **Google AI Studio（`route=google`）**：仅用户显式指定时使用，退役模型返回 `model_retired` 保留原错不自动切收费模型，详见[google.md](google.md)。
   - **Grok（`route=grok`）**：1–15s 整数时长、`480p/720p`，不传 `quality_profile`/种子/音频开关或 H3 标签，最长观测 24 小时，详见[grok.md](grok.md)。
   - **Higgsfield（`route=higgsfield`）**：无宿主默认模型必须显式 `--model`；`minimax_h3` 固定 `2K`、4–15s，支持 `text_to_video`、`image_to_video`（`first_frame`）、`first_last_frame_to_video`（`first_frame` + `last_frame`，不支持纯尾帧）与 `reference_to_video`（最多 9 图 + 3 视频，不可与首尾帧混用）；`seedance_2_5_draft` 固定 `480p`、4–15s、最多 4 图 + 1 视频 R2V，不替换普通 2.5 或首尾帧；通过 `video.budget` 查询 Higgsfield Credits；管理员 OAuth 与服务器 PVC 交接通过私有运行时 `scripts/higgsfield.py`（固定 CLI 1.1.26、DMIT 出口 `127.0.0.1:19081 -> openclash:1081`）执行，详见[higgsfield.md](higgsfield.md)。
3. **配置校验与预检**：校验本地环境状态可使用 `scripts/check-config.py` / `scripts/config.py`（历史 `install-config-*.sh/ps1` 不是 Studio 认证修复入口）。用 `video.preflight` 核对参考限制和提交条件，`can_submit=false` 立即停止。另用 `video.budget` 按正式提交的目标和业务规格询价，说明原生单位及未知项。

## 3. 防混用、凭据与验收红线

- **严禁跨渠道参数混用**：不把 H3 的参考上限、24 FPS、`<Picture 1>` 标签或 `quality_profile` 套给 Grok、Google Flow、Google 或 Higgsfield；Higgsfield Credits 与其他渠道单位分列。
- **凭据隔离与报价区分**：所有供应商 Key、会员 Token 与刷新凭据留存服务端 Secret 或服务器 PVC，Skill 不读取、输出或发送任何供应商凭据；服务报价（`quoted_credits`）不等于实际扣费，未知价格保留未知。
- **错误透传与验收**：`model_retired`、`authorization_required`、`limits_unavailable`、`unsupported_references`、`mode_reference_mismatch`、`quota_exhausted`、`media_contract_mismatch` 均保留原码并停止；管理员执行 Higgsfield 私有 CLI 交接须通过 `reconcile` 核验脱敏回执且不提交 `.runtime/` 凭据。
