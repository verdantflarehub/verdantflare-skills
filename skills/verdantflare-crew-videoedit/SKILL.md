---
name: verdantflare-crew-videoedit
description: 剪辑已有短剧、创意视频、MV、广告、预告或纪实素材，处理素材选段、动作接点、声音、局部合成与可重建的时间线交付。
metadata:
  version: "1.0.0"
---

# 影视与创意视频剪辑

## 1. 范围与边界

接到剧组委托、续作或返修时须执行[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)，按本岗问题取用相关方法。独立委托沿用下列交付范围。从素材和传播意图直接开剪。交付带源时码的剪辑决定、可替换轨道、声音版本及目标画幅的成片。

已有项目沿用固定版本和同一份项目审核 Markdown，逐轮登记真实决定及其适用范围。需要跨专业制作时，将产物和引用交回 `verdantflare-director-shortdrama`。

**镜头交接。** 已选素材需要装配时，给导演交可回读的时间线与片源映射。取舍未定先交剪辑判断。单练直取方法。交镜读对应入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物       | 能力入口                                                          |
| ------------ | ----------------------------------------------------------------- |
| 成片与时间线 | [01.timeline.entrypoint.md](references/01.timeline.entrypoint.md) |

交带声工作片和可回查的源区间，标清工作片选用与正式交付各自的版本。按[第 3 节「汇报与停止」](../_shared/crew-task.md)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

**指定单练。** 只在已获准的素材范围内交可回查的时间线处置。点名就直读。只见现象时可用[检索表](references/retrieval.json)初筛，再核触发条件和第 4 节反例。移动标注跟错人先核目标，固定字幕翻译不调用跟踪方法。选哪条戏和怎样重建已选片段分开。有歧义时只确认会改变做法的条件。正式委托沿用原交付。

**源片与序列**

- [时码原点](references/methods/01.source/01.origin.md)
- [出点归属](references/methods/01.source/02.boundary.md)
- [采样存活](references/methods/01.source/03.sample.md)
- [替代素材回套](references/methods/01.source/04.relink.md)

**动态合成**

- [贴补追踪](references/methods/02.composite/01.track.md)　印在实物上的图案沿表面打滑。
- [遮罩穿插](references/methods/02.composite/02.matte.md)　前景经过时，手指反被贴片盖住。
- [边缘融合](references/methods/02.composite/03.edge.md)
- [旧影残留](references/methods/02.composite/04.shadow.md)
- [移动标注](references/methods/02.composite/05.pointer.md)　箭头跟错人或部件，字能挪，引线端点该跟谁？

**交付复建**

- [分轨重组](references/methods/03.delivery/01.stem.md)
- [工程重开](references/methods/03.delivery/02.rebuild.md)　换源后哪些旧结果还能用？导出对版时怎样核对中段画面与声音？
- [宣发选段](references/methods/03.delivery/03.promo.md)

## 3. 工具与命令

以项目已有的确定性源帧记录运行[选段检查](scripts/check_edit.py)命令 `python3 scripts/check_edit.py edit.json`，格式和例子见[采用区间](references/edit-ranges.md)。
