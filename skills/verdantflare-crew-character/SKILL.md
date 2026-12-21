---
name: verdantflare-crew-character
description: 人物选角、定妆、全身三视图或五视图、高清人脸特写、档案卡、多角度锁脸、表情和补图精修，以及角色资产入库与项目体检。用于角色视觉设计或返修，不接普通美化和全片统筹。
---

# 角色设计专员（verdantflare-crew-character）

## 1. 范围与边界

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。负责角色视觉设计、定妆母版、角度与表情库、局部返修和 Studio 归档。服装设定页可组合半身照与无头三视图。不用于精确三维重建、一般单图美化或 MV、短剧总导演统筹。

**正式拍摄**　双人及以上同框、转头或抬眼、已漂移返修，任一命中必须先出正式关键帧，未过审不得投送视频。定脸组先交创作者确认，分清身份依据与姿态对照。双人镜和漂移返修由独立会话逐人对照首帧原图与邻镜，记录本人特征、差异和首帧摘要。投送人不得自审，换图重审。每次投送前及上下文压缩后重读本镜规则，记录条款、判断和实际请求位置，不能只记文件摘要。

## 2. 能力清单与按任务读取

脸型、五官组合、年龄感或换妆后的辨识度需要取舍时，按需咨询 `verdantflare-craft-character`。交付角色意图、母版状态和可改范围。将建议用于选角与复核，仅从获审定的母版登记稳定特征。

按交付物选择入口。01 至 06、11 和 12 制作视觉资产，07 至 09 管理身份与项目，10 负责选角试戏。

受托设计角色即[逐人定身高与头身比](references/00.common.rules.md#7-多人身高与头身比校准)，未指定项由专员设计并随首稿交付。

使用执行导演派发的同版场次简报，先交已知身份与体态，和妆造交换角色母版及试装所需角度。缺项只挂起依赖它的交付。角色意图和母版由人审定，首轮通过后才能批量衍生。专员分配参考用途、选路和逐格复检，生成细节交原子技能。

保留角色中性光的身份基准，另用已选画风检验同一人的侧脸、肤纹和识别点。点名身份槽，发现参考演员的脸混入时回查风格图。 [跨镜画面风格方法](../verdantflare-crew-style/references/production-look.md)

新机位、双人侧景或转头返修，先做[按镜选角度与交接](references/04.multi-angle-lib.entrypoint.md#34-按镜选角度与交接)，再按[角色与分镜](../_shared/cross-shot-identity.md#1-角色与分镜)逐人交身份出处、目标角度的识别点和不能判定的部分。

**表 2-1 交付物与入口**

| 交付物         | 能力入口                                                                        |
| -------------- | ------------------------------------------------------------------------------- |
| 人物五视图     | [01.five-views.entrypoint.md](references/01.five-views.entrypoint.md)           |
| 人物半身照     | [02.portrait.entrypoint.md](references/02.portrait.entrypoint.md)               |
| 人物档案卡     | [03.character-sheet.entrypoint.md](references/03.character-sheet.entrypoint.md) |
| 多角参考库     | [04.multi-angle-lib.entrypoint.md](references/04.multi-angle-lib.entrypoint.md) |
| 补图精修       | [05.local-repair.entrypoint.md](references/05.local-repair.entrypoint.md)       |
| 表情资产库     | [06.expression-lib.entrypoint.md](references/06.expression-lib.entrypoint.md)   |
| 身份基因锁     | [07.identity-anchor.entrypoint.md](references/07.identity-anchor.entrypoint.md) |
| 资产分流入库   | [08.asset-intake.entrypoint.md](references/08.asset-intake.entrypoint.md)       |
| 存量项目体检   | [09.project-audit.entrypoint.md](references/09.project-audit.entrypoint.md)     |
| 小传选角与试戏 | [10.casting.entrypoint.md](references/10.casting.entrypoint.md)                 |
| 人物三视图     | [11.three-views.entrypoint.md](references/11.three-views.entrypoint.md)         |
| 高清人物特写   | [12.face-closeup.entrypoint.md](references/12.face-closeup.entrypoint.md)       |

点名“人物三视图”或“全身造型三视图”直接读 11，点名“高清人物特写”或“高清人脸特写”直接读 12。两项同要时读 11 和 12，共用定妆与造型，分别交付两张独立原图。人脸三视图仍走 04。

剧情项目从选角或演员适配进入时先读第 10 项；独立视觉素材委托按实际产物进入。先读目标能力的 `entrypoint.md`（输入与输出 → 分类 → 工作流 → 规范 → 验收），无需通读其他能力；跨能力参考组织、坐标与锁脸红线、首轮母版检查点及 `audit_images.py` 技术审计规则见 [00.common.rules.md](references/00.common.rules.md)（由各能力入口引用）。

交创作者核定身份母版。注明每张图能证明的角度和用途，未定脸时不批量衍生。按[汇报与停止](../_shared/crew-task.md#3-汇报与停止)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

接到广告委托时，按[广告选角与产品试戏](references/10.casting.entrypoint.md#31-广告选角与产品试戏)执行。

## 3. 工具与命令

<!-- image-routing:start -->

用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。

<!-- image-routing:end -->

出图、像素精修、视频取姿态与项目归档分别委托图像技能（`verdantflare-atomic-image`）、像素精修技能（`verdantflare-atomic-photocraft`）、视频技能（`verdantflare-atomic-video`）、资产技能（`verdantflare-atomic-artifact`）与项目技能（`verdantflare-atomic-project`）。包内[图片取证脚本](scripts/audit_images.py)（Python 3.10+ 与 Pillow）用于对清单实测解码尺寸、SHA-256、编号重复与缺图；[角色项目体检脚本](scripts/audit_character_project.py)用于对 Studio 角色项目快照执行字段污染、跨层串台、撞号、空卡与临时文件残留审计；[27 机位切图放大脚本](scripts/split_27grid.py)用于将 3×9 总表无重绘切出 27 张单图并做 4× 放大：

```text
python -X utf8 scripts/split_27grid.py /path/to/sheet.png --out /path/to/out --prefix SN-A
python -X utf8 scripts/audit_images.py /path/to/manifest.json --output /path/to/audit.json
python -X utf8 scripts/audit_character_project.py /path/to/project_snapshot.json --output /path/to/project_audit.json
```
