---
name: verdantflare-crew-videoedit
description: 剪辑已有短剧、创意视频、MV、广告、预告或纪实素材，处理素材选段、动作接点、声音、局部合成与可重建的时间线交付。
metadata:
  version: "1.0.0"
---

# 影视与创意视频剪辑

## 1. 范围与边界

接到剧组委托、续作或返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，按本岗问题取用相关方法。独立委托沿用下列交付范围。从素材和传播意图直接开剪。交付带源时码的剪辑决定、可替换轨道、声音版本及目标画幅的成片。

已有项目沿用固定版本和同一份项目审核 Markdown，逐轮登记真实决定及其适用范围。需要跨专业制作时，将产物和引用交回 `verdantflare-director-shortdrama`。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物       | 能力入口                                                          |
| ------------ | ----------------------------------------------------------------- |
| 成片与时间线 | [01.timeline.entrypoint.md](references/01.timeline.entrypoint.md) |

交带声工作片和可回查的源区间，标清工作片选用与正式交付各自的版本。按[汇报与停止](../_shared/crew-task.md#3-汇报与停止)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

## 3. 工具与命令

以项目已有的确定性源帧记录运行[选段检查](scripts/check_edit.py)命令 `python3 scripts/check_edit.py edit.json`，格式和例子见[采用区间](references/edit-ranges.md)。
