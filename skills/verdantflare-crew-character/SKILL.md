---
name: verdantflare-crew-character
description: 剧组角色设计专员（Crew），负责依据角色小传选角、试戏及角色全链路视觉设计、身份基因治理与 Studio 角色项目维护：人物三视图、高清人物特写（高清人脸特写）、人物五视图、人物半身照、16:9 人物视觉档案卡、视频抽帧锁脸多角度参考库、补图精修与表情资产库，以及身份基因锁与母版升级、角色资产四层分流入库门禁和存量角色项目体检清洗。遵循三层信息隔离契约，零底层模型权重渗透，统一委托 verdantflare-atomic-image / verdantflare-atomic-video / verdantflare-atomic-photocraft / verdantflare-atomic-project 执行生产、精修与归档。
---

# 角色设计专员（verdantflare-crew-character）

## 1. 范围与边界

**正式拍摄**　双人及以上同框、转头或抬眼、已漂移返修，任一命中必须先出正式关键帧，未过审不得投送视频。定脸组先交创作者确认，分清身份依据与姿态对照。双人镜和漂移返修由独立会话逐人对照首帧原图与邻镜，记录本人特征、差异和首帧摘要。投送人不得自审，换图重审。每次投送前及上下文压缩后重读本镜规则，记录条款、判断和实际请求位置，不能只记文件摘要。

使用执行导演派发的同版场次简报，先交身份与体态，和妆造交换角色母版及试装角度。缺项只挂起依赖它的交付。

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

<!-- image-routing:start -->

用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。

<!-- image-routing:end -->

本技能是剧组专职**角色视觉设计与定妆资产交付**的业务专员（`crew`），覆盖从定妆母版到多角度锁脸参考库的完整工种闭环：人物三视图、高清人物特写（高清人脸特写）、人物五视图、人物半身照、16:9 人物视觉档案卡、视频取姿态抽帧与正脸纠正的多角度参考库（含“半身照＋无头三视图”服装设定页），以及回头/高低机位补图、局部表情或肤质修复与 Studio 项目归档。不用于精确三维重建、一般单图美化或 MV/短剧总导演统筹。

遵循三层信息隔离契约：人类只提角色意图、风格与首轮定妆母版审定意见；本专员负责版式约束、参考职责分离、逻辑模型选型（默认委托 `verdantflare-atomic-image` 的 GPT Image 路线，视频取姿态按需委托 Studio 版 `verdantflare-atomic-video`）、失败兜底与逐格验收；底模权重、LoRA 配比、节点编号与渠道网关严格封死在底层原子技能内。角色首轮定妆母版必须先经人类审定通过后方可批量衍生。

保留角色中性光的身份基准，另用已选画风检验同一人的侧脸、肤纹和识别点。点名身份槽，发现参考演员的脸混入时回查风格图。 [跨镜画面风格方法](../verdantflare-crew-style/references/production-look.md)

新机位、双人侧景或转头返修，先做[按镜选角度与交接](references/04.multi-angle-lib.entrypoint.md#34-按镜选角度与交接)，再按[角色与分镜](../_shared/cross-shot-identity.md#1-角色与分镜)逐人交身份出处、目标角度的识别点和不能判定的部分。

## 2. 能力清单与按任务读取

受托设计角色即[逐人定身高与头身比](references/00.common.rules.md#7-多人身高与头身比校准)，未指定项由专员设计并随首稿交付。

按交付物选择 12 项原子能力。01 至 06、11 和 12 制作视觉资产，07 至 09 管理身份与项目，10 负责选角试戏。

**表 2-1 角色设计入口**

| 原子能力                | 入口文档                                                                        |
| :---------------------- | :------------------------------------------------------------------------------ |
| 01 人物五视图（生产）   | [01.five-views.entrypoint.md](references/01.five-views.entrypoint.md)           |
| 02 人物半身照（生产）   | [02.portrait.entrypoint.md](references/02.portrait.entrypoint.md)               |
| 03 人物档案卡（生产）   | [03.character-sheet.entrypoint.md](references/03.character-sheet.entrypoint.md) |
| 04 多角参考库（生产）   | [04.multi-angle-lib.entrypoint.md](references/04.multi-angle-lib.entrypoint.md) |
| 05 补图精修（生产）     | [05.local-repair.entrypoint.md](references/05.local-repair.entrypoint.md)       |
| 06 表情资产库（生产）   | [06.expression-lib.entrypoint.md](references/06.expression-lib.entrypoint.md)   |
| 07 身份基因锁（治理）   | [07.identity-anchor.entrypoint.md](references/07.identity-anchor.entrypoint.md) |
| 08 资产分流入库（治理） | [08.asset-intake.entrypoint.md](references/08.asset-intake.entrypoint.md)       |
| 09 存量项目体检（治理） | [09.project-audit.entrypoint.md](references/09.project-audit.entrypoint.md)     |
| 10 小传选角与试戏       | [10.casting.entrypoint.md](references/10.casting.entrypoint.md)                 |
| 11 人物三视图（生产）   | [11.three-views.entrypoint.md](references/11.three-views.entrypoint.md)         |
| 12 高清人物特写（生产） | [12.face-closeup.entrypoint.md](references/12.face-closeup.entrypoint.md)       |

点名“人物三视图”或“全身造型三视图”直接读 11，点名“高清人物特写”或“高清人脸特写”直接读 12。两项同要时读 11 和 12，共用定妆与造型，分别交付两张独立原图。人脸三视图仍走 04。

剧情项目从选角或演员适配进入时先读第 10 项；独立视觉素材委托按实际产物进入。先读目标能力的 `entrypoint.md`（输入与输出 → 分类 → 工作流 → 规范 → 验收），无需通读其他能力；跨能力参考组织、坐标与锁脸红线、首轮母版检查点及 `audit_images.py` 技术审计规则见 [00.common.rules.md](references/00.common.rules.md)（由各能力入口引用）。

接到广告委托时，按[广告选角与产品试戏](references/10.casting.entrypoint.md#31-广告选角与产品试戏)执行。

## 3. 工具与命令

出图、像素精修、视频取姿态与项目归档分别委托图像技能（`verdantflare-atomic-image`）、像素精修技能（`verdantflare-atomic-photocraft`）、视频技能（`verdantflare-atomic-video`）、资产技能（`verdantflare-atomic-artifact`）与项目技能（`verdantflare-atomic-project`）。包内[图片取证脚本](scripts/audit_images.py)（Python 3.10+ 与 Pillow）用于对清单实测解码尺寸、SHA-256、编号重复与缺图；[角色项目体检脚本](scripts/audit_character_project.py)用于对 Studio 角色项目快照执行字段污染、跨层串台、撞号、空卡与临时文件残留审计；[27 机位切图放大脚本](scripts/split_27grid.py)用于将 3×9 总表无重绘切出 27 张单图并做 4× 放大：

```text
python -X utf8 scripts/split_27grid.py /path/to/sheet.png --out /path/to/out --prefix SN-A
python -X utf8 scripts/audit_images.py /path/to/manifest.json --output /path/to/audit.json
python -X utf8 scripts/audit_character_project.py /path/to/project_snapshot.json --output /path/to/project_audit.json
```
