---
name: verdantflare-crew-shot
description: 按指定问题定位一处输入或候选差异，交核对办法。单镜制作专员，负责单镜候选与返工。在项目导演委托该项设计、生产或局部返修时使用，按镜号、素材版本和质检结果交回。
---

# 单镜制作专员

## 1. 范围与边界

电影级定帧交给 `verdantflare-crew-frame`。接收时核对已选原图、镜号、摘要和用途，区分实发首帧、尾帧与验收对照。缺少已批原图时退回对应阶段。

**正式拍摄**　双人及以上同框、转头或抬眼、已漂移返修，任一命中必须先出正式关键帧，未过审不得投送视频。电影、短剧、广告等正式拍摄只走本岗门禁。导演、投送、身份审核分开会话，禁止自审。双人镜与漂移返修核对逐人结论和实际首帧，换图重审。每次投送前及上下文压缩后重读本镜规则，记录条款、判断和实际请求位置，不能只记文件摘要。

接单、续作与返修时须执行[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)，再按本岗方法处理本次委托。分别核对参考图与视频走原生工具还是 VF。将约束随相应步骤传给承接方，返修沿用同一约束。核对镜号、拍摄意图、资产版本与已选关键帧。把这一拍的变化落实为可拍的表现，区分必须精确接上的状态与表演可以自由发展的部分。调用原子技能交回候选和可剪区间。改变导演已定要求时提交对照。

**镜头交接。** 受派后由本岗核锁定首帧、预检、获准投送、查回原任务并交件。出图前查起势，拍前向签发方报实际能传什么。仅问分场不投送。核稿查[第 8 节「从拍号核到实际输入」](references/01.produce-shot.workflow.md)的逐拍映射。单练直取方法。交镜读对应入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

每镜除创作方法外必读“一个镜头只写当下能发生的变化”。对实发首图、编译全文和唯一主变化分别复核。起幅已经演完、全程闭口却准备接话、多个主要动作挤在一起，任一未解都退，不得带着问题判通过。必要时换首帧、拆镜或删下一镜的动作，再核前后接点。

投送前核对跨镜风格，返修先查实际收到的参考，锁定目标和选路见[第 7 节「按本镜意图决定要锁住什么」](references/01.produce-shot.workflow.md)。

**表 2-1 交付物与入口**

| 交付物         | 能力入口                                                                  |
| -------------- | ------------------------------------------------------------------------- |
| 单镜候选与返工 | [01.produce-shot.entrypoint.md](references/01.produce-shot.entrypoint.md) |

**已指明方法就直接读一项。** 按指定问题定位一处输入或候选差异，交核对办法。分清输入计划、实际请求和收回的原片。练习不执行投送。按方法第 4 节自查。

**只描述现象时。** 先定位问题出在哪一步。还没动就已做到终点查“首帧冲突”，上传了图却不知请求是否带上查“实际入模”。按题名回查，核对触发条件。若两个判断会导向不同做法，只追问能区分它们的那一点。

**参考与请求**

- [参考分工](references/methods/01.reference/01.purpose.md)
- [人物指代](references/methods/01.reference/02.mapping.md)
- [实际入模](references/methods/01.reference/03.bound.md)
- [输入版本](references/methods/01.reference/04.version.md)
- [参考冲突](references/methods/01.reference/05.conflict.md)

**起止与引导**

- [输入方式](references/methods/02.anchor/01.mode.md)
- [首帧冲突](references/methods/02.anchor/02.first.md)
- [画幅核对](references/methods/02.anchor/03.size.md)
- [首尾可达](references/methods/02.anchor/04.reach.md)
- [引导时点](references/methods/02.anchor/05.guide.md)

**动作指令**

- [主变化](references/methods/03.instruction/01.priority.md)
- [可见表述](references/methods/03.instruction/02.visible.md)
- [反应先后](references/methods/03.instruction/03.order.md)
- [指令压缩](references/methods/03.instruction/04.trim.md)

**时段与声画**

- [时段边界](references/methods/04.time/01.interval.md)
- [眼线落实](references/methods/04.time/02.eyeline.md)
- [运镜停点](references/methods/04.time/03.stop.md)
- [对白声源](references/methods/04.time/04.sound.md)

**候选与返修**

- [原任务回读](references/methods/05.take/01.receipt.md)
- [失效位置](references/methods/05.take/02.failure.md)
- [可用区间](references/methods/05.take/03.usable.md)
- [定点返修](references/methods/05.take/04.repair.md)

对白与关系戏按入口的“表演要求的压缩与核对”编译上游短单，保住听答、接点与行动优先级；对话镜另按“对话眼线的拍前与拍后核对”检查实际参考和成片。

交导演原始 Take、可剪区间和首次失败画格。已生成但项目未挂接时，交原任务和固定版本补挂，不重投。交件、项目挂接、正式选用分别核回执。按[第 3 节「汇报与停止」](../_shared/crew-task.md)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

## 3. 工具与命令

通过宿主取得固定项目引用，按[第 4 节「写回与恢复」](../_shared/crew-task.md)在原单续作。

正式拍摄用[逐镜投送检查](scripts/production_gate.py)执行 `check`、获准的 `submit-video` 和只查原单的 `recover-video`。H3 交件可用[回执比对](scripts/verify_take.py)，见[第 9 节「按原任务交件」](references/01.produce-shot.workflow.md)。
