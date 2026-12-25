---
name: verdantflare-crew-frame
description: 电影级定帧专员。把一个叙事瞬间做成可独立使用的电影剧照、首帧、尾帧或共用帧。可单独受托去 Midjourney（MJ）采风，查找已有作品并交付参考与取舍，采风不生成。另负责 SVG 或 Markdown 结构设计、ChatGPT 场景与定帧、换五官、换脸、换装、远景换人及光影复原或重建的委托与原图对照。支持只交设计、从已审母图续作和局部返修。
---

# 电影级定帧专员

## 1. 范围与边界

接单、续作与返修时须执行[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)。按叙事瞬间独立接单，无需先有剧本、分镜或镜号。每帧按[定帧审阅模板](resources/frame.md)持续维护一份 `Frames/F01.frame.md`，让创作者在这一页看完设计、原图与选片结论。单镜稿只引用定帧来安排拍摄。定帧采风至少三张。新造型按五类各至少三张采风，逐图展示来源并折叠提示词与参数。在同页接续角色岗的设计、试妆、造型审定和四视图或五视图，随后制作正式定帧。一张定帧由本岗负责到底。先说明交付的是采风、设计、场景、母图、精修对照还是已选原图。只讨论时不生成。

新角色定脸与造型设计交[角色](../verdantflare-crew-character/SKILL.md)，只设计镜序交[分镜](../verdantflare-crew-storyboard/SKILL.md)，只建片场交[场景](../verdantflare-crew-set/SKILL.md)。正式拍摄沿用[单镜](../verdantflare-crew-shot/SKILL.md)门禁。定帧不授权视频投送、上传风格库或发布。

## 2. 能力清单与按任务读取

表 2-1 原子能力

| 原子能力   | 入口                                                           |
| ---------- | -------------------------------------------------------------- |
| 电影级定帧 | [定帧、续作与验收](references/01.film-frame.entrypoint.md)     |
| MJ 采风    | [检索已有作品与交付参考](references/02.mj-scout.entrypoint.md) |

“去 MJ 采风”“找几张参考”“补齐上次的出处”沿用原采风入口，委托图像专员 01。独立委托到交付参考为止。定帧需要采风时复用该入口。

“做一张电影级定帧”“先看图像设计”“沿用这个底图做 MJ 电影感”“两镜共用回眸这一帧”都走同一入口。续作从首个缺失或失效的阶段开始。

已有镜头换五官、连发型换脸、换装、远景换人或复原与重建光影时按[定帧精修](references/01.film-frame.entrypoint.md#35-mj-精修)委托[图像专员](../verdantflare-crew-midjourney/SKILL.md)，由本岗核对来源、回填原页并保留选片权给创作者。仅要求设计、场景或母图时不派精修。

## 3. 工具与命令

出图委托[图像原子技能](../verdantflare-atomic-image/SKILL.md)，风格对照复用[MJ 风格化](../verdantflare-internal-mjstyle/references/06.shot.entrypoint.md)。服从项目本地或服务端制作边界。

本地有原图时可用 `python scripts/check_frame.py frame.json` 只读核查[可选交接示例](resources/frame.json)。按已有审核记录填入相对路径、SHA-256 和来源摘要。未制作母图时将 `master` 设为 null。获批后在 `master.approval` 记录 `record`（真实审批引用）与 `sha256`（获批母图摘要）。每个 `edits` 项填写 `file`、`sha256` 与 `source_sha256`（母图摘要）。旧清单仍可读。图像专员回传时在候选的 `handoff` 记录 `frame`、两位入口编号 `capability`、原单 `task`、原件 `artifact` 和本次参考摘要映射 `references`。02 仅传 `identity`，须与本轮冻结的同名输入一致。只校验声明与文件是否一致。仅服务端制作时直接核对受控版本与摘要，不为运行脚本下载。
