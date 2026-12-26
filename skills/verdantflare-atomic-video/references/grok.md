# Grok 视频调用

## 1. 发现与提交

画幅检查以渠道能力和预检的 `resolved_output.aspect_ratio` 为准。即使 `can_submit=true`，也要拦截列表外的比例及与指定画幅不符的结果。优先显式传入已匹配的标准比例。只在继承值也受支持时省略。

《别挂》原图 816×1456 继承为 51:91，预检放行后渠道拒绝。目标 9:16 时先确认边缘可裁，用 FFmpeg 的 `-n -vf crop=810:1440:3:8:exact=1 -frames:v 1` 输出新 PNG。通用算法将目标比约分为 a:b，取 k=min(宽整除 a, 高整除 b)，居中保留 ak×bk 像素。仅用于轻微偏差且主体安全的图，禁止拉伸、覆盖原图或只改比例标签。核对像素，记录源图与副本摘要和裁剪框，导入新副本并重新预检。影响构图时交摄影专员，扩图另按授权执行。

先发现 `video.capabilities`、`video.create`、`video.status`、`video.result`。显式选择 `route=grok`，仅在对应能力已启用且配置完整时提交，模型取该渠道返回的 `model`。

文生视频使用 `mode=text_to_video`、空 `references`；图生视频使用 `mode=image_to_video`，且只接受同一项目的一张 `images` 引用，`purpose=first_frame`。省略图生视频的画幅即可继承原图；显式画幅必须匹配。图像按现行 Video 导入协议登记。

适配器支持 1–15 秒整数时长、`480p/720p`。传入 `resolution`，不传 `quality_profile`、种子、音频开关或 H3 专属字段。提示词保持用户意图，不添加 H3 的素材编号标签。

CLI 使用 `generate --route grok --project-id <项目> --idempotency-key <固定尝试键> --prompt <提示词> --duration 5 --resolution 720p`；图生视频另传 `--image-ref <Artifact ID>=first_frame`。省略 `--model` 使用宿主渠道模型。

## 2. 恢复与验收

持久保存原模型、渠道、项目、尝试键和任务 ID。`submission_unknown` 不新建收费尝试，也不切换渠道；查询原任务并核对供应商记录。`collect_retry` 仅恢复结果回收，远端完成但文件尚未回收不能报告成功。

读取实际 MIME、SHA-256、宽高、时长、FPS 和音轨信息；不强制 H3 的 24 FPS，不虚构音频或费用。当前适配器最长观测 24 小时；超限终止本次观测，不自动重提。端点或凭据变更时旧任务暂停，恢复原配置后再查询；不向新端点发送旧任务 ID。

凭据仅由服务端 Secret 提供。技术完成不代表用户艺术审核通过。

## 3. 从 Shot.yaml 拍摄

Python 环境需提供 PyYAML 和 Pillow。独立单镜从视频客户端或拍摄专员的 production_gate.py 运行相同的 grok-shot 子命令。剧集任务继续通过原派单和场次索引校验。旧 JSON 继续使用 compile-shot。

```text
python scripts/video_client.py grok-shot Shot.yaml --project PROJECT --root .gdrive --first-frame output/test/demo/frame.png --receipt import.json
```

默认离线预览。图生用当前项目的 Artifact 固定版本回执，核对首帧用途、摘要与实际比例。原图另用 identity_ref 保存。文生省略图片和回执。若 ready 为假，先按 blocked 修复。追加 --online 查询 video.preflight 和 video.budget，按来源展示原生单位、金额、未知原因和 points。报价时间单独变化不影响批准。规格、素材、费用或计价依据变化时重新预览并取得批准。用户拒绝或尚未批准时停止。确认源稿、素材、模型、费用和授权后，在原命令追加 --submit-preview PREVIEW_SHA256 --attempt UNIQUE_KEY --allow-one-charge。使用在线预览的 preview_sha256。剧集投送在 arguments 外通过 grok_approval 提供 attempt 和 service_sha256。恢复时只用原键和原任务号。不要把回执或本机路径拼入提示词。

## 4. 任务 Title

任务 Title 遵循 [公共 MCP 命名规则](00.common.rules.md#5-任务-title-契约)，不加入 xAI 生成请求、preflight 或幂等摘要；已有任务继续沿原 ID 与渠道恢复。
