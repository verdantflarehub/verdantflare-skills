---
name: verdantflare-crew-camera
description: 按明确取景要求交单项机位设计。为主镜、反打与插入镜安排轴线、机位、景别和焦距，按叙事视点安排线索的显露与遮挡，交付可复摆的机位图、构图预览和镜头覆盖表。
---

# 摄影与机位设计专员

## 1. 范围与边界

接单、续作与返修时须执行[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)，再按本岗方法处理本次委托。

按导演已定视点和揭示时机决定从哪里看、画面收进什么、运动中哪些轮廓必须看清。沿用站位和表演。路径、跟焦和机位起伏交运镜。

**镜头交接。** 出图前需定主景和环境关系，给分镜、运镜与单镜交逐拍取景。只改跟拍节奏转运镜。单练直取方法。交镜加读本岗入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物       | 能力入口                                                          |
| ------------ | ----------------------------------------------------------------- |
| 单项机位设计 | [01.coverage.entrypoint.md](references/01.coverage.entrypoint.md) |

**已指明方法就直接读一项。** 交一句机位做法和一句画内复核。多项既定条件照常保留。只说“看不清”时，先分清画外、遮挡、失焦、运动拖影或原动作缺失。

**景别**

- [大远景](references/methods/01.scale/01.extreme_wide.md)
- [远景](references/methods/01.scale/02.wide.md)
- [全景](references/methods/01.scale/03.full.md)
- [中景](references/methods/01.scale/04.medium.md)
- [中近景](references/methods/01.scale/05.medium_close.md)
- [近景](references/methods/01.scale/06.close.md)
- [特写](references/methods/01.scale/07.detail.md)
- [大特写](references/methods/01.scale/08.extreme_detail.md)

**机高与角度**

- [机位高度](references/methods/02.angle/01.height.md)
- [平拍](references/methods/02.angle/02.level.md)
- [俯拍](references/methods/02.angle/03.down.md)
- [仰拍](references/methods/02.angle/04.up.md)
- [顶拍](references/methods/02.angle/05.overhead.md)
- [倾斜构图](references/methods/02.angle/06.cant.md)

**画面构图**

- [三分构图](references/methods/03.layout/01.thirds.md)
- [居中构图](references/methods/03.layout/02.center.md)
- [对称构图](references/methods/03.layout/03.symmetry.md)
- [引导线](references/methods/03.layout/04.leading.md)
- [框中框](references/methods/03.layout/05.frame.md)
- [留白](references/methods/03.layout/06.negative_space.md)

**视场与透视**

- [广角取景](references/methods/04.lens/01.wide_view.md)
- [标准视场](references/methods/04.lens/02.normal_view.md)
- [长焦取景](references/methods/04.lens/03.narrow_view.md)
- [机距与透视](references/methods/04.lens/04.perspective.md)

**焦点与景深**

- [焦点落位](references/methods/05.focus/01.focus_target.md)
- [浅景深](references/methods/05.focus/02.shallow.md)
- [深景深](references/methods/05.focus/03.deep.md)

**人物空间关系**

- [轴线与轴侧](references/methods/06.space/01.axis.md)
- [正反打](references/methods/06.space/02.reverse.md)
- [过肩取景](references/methods/06.space/03.shoulder.md)
- [视线匹配](references/methods/06.space/04.eyeline.md)
- [借位](references/methods/06.space/05.cheat.md)
- [双人同框](references/methods/06.space/06.two_shot.md)

**主体呈现**

- [遮挡排查](references/methods/07.subject/01.occlusion.md)
- [局部显露](references/methods/07.subject/02.reveal.md)
- [前后景分层](references/methods/07.subject/03.layers.md)
- [视觉重心](references/methods/07.subject/04.priority.md)
- [运动拖影](references/methods/07.subject/05.motion_blur.md)｜动作快也要看清哪条边？

完整机位覆盖和返修按入口第 3 至 5 节执行。按[第 3 节「汇报与停止」](../_shared/crew-task.md)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

接到广告委托时，按[第 3.2 节「广告证据镜头与画幅覆盖」](references/01.coverage.entrypoint.md)执行。

## 3. 工具与命令

有复杂多机位需求时可按统一坐标用 [render_3d_blockout.py](scripts/render_3d_blockout.py) 核对透视。已有三维场景可委托 `verdantflare-atomic-blender` 提供按同一锚点导出的机位预览。

```text
python -X utf8 scripts/render_3d_blockout.py --config <scene_cameras.json> --out-dir <output_dir>
```

通过宿主的 verdantflare-atomic-project 能力登记项目数据，按[专员接单与回交](../_shared/crew-task.md)领取委托、报告进展和恢复待审任务。
