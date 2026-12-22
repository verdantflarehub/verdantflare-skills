---
name: verdantflare-crew-magimotion
description: 明确指定 MAGI-2 舞蹈白模实验时，使用一条 30 秒多镜头精华做视频参考生成，逐镜核对切点、动作和队形，定位需要补写的动作，或继续设计和验证四人真人 MV。
---

# MAGI-2 舞蹈白模与真人 MV 实验

## 1. 范围与边界

原实验名 `verdantflare-exam-magimotion`。仅在明确指定本实验或其原名时启用。

涉及剧组委托时，接单与回交须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)。独立实验仍只按本包与指定材料取证，岗位交接不引入其他创作方法。

测试一条参考视频能否保留整段舞蹈和剪辑。第一轮仅给全局约束，直接输出纯白人偶。保留原片与旧实验，不自动换人或追加付费对照。

**镜头交接。** 仅指定本实验时，向试验负责人分开交白模验证和真人输入核对。白模看 01，真人看 02。普通单镜不走此线。单练直取方法。交镜读对应入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

**表 2-1 舞蹈实验入口**

| 原子能力    | 入口                                                           |
| ----------- | -------------------------------------------------------------- |
| 舞蹈白模    | [整段抽模与验收](references/01.motion.entrypoint.md)           |
| 四人真人 MV | [角色设计、定装、拍摄与验收](references/02.live.entrypoint.md) |

Preview 模式默认原位更新角色设计文件 Characters.md，按[图文审核](references/02.live.rules.md)交付角色参考、造型图和带时间码的镜头对照。

**指定单练。** 仅点名本实验后，核一处镜头偏差或真人映射。点名就直读。只描述现象时，先对照下列题名选一项，核触发条件和第 4 节反例。文字练习不启动生成。白模与真人分别交回。有歧义时只确认会改变做法的条件。正式委托沿用原交付。

**多镜结构比对**

- [切点配对](references/methods/01.cuts/01.cuts.md)
- [短插镜辨别](references/methods/01.cuts/02.insert.md)
- [尾帧归因](references/methods/01.cuts/03.duration.md)

**误差定位**

- [补写层次](references/methods/02.diagnosis/01.level.md)
- [异常并集](references/methods/02.diagnosis/02.interval.md)
- [偏差来源](references/methods/02.diagnosis/03.inherit.md)

**真人映射**

- [切后认人](references/methods/03.live/01.binding.md)
- [定装对应](references/methods/03.live/02.wardrobe.md)
- [表情窗口](references/methods/03.live/03.acting.md)

## 3. 工具与命令

用 FFmpeg 或 PyAV 检查时间戳，用 Studio Video 的 Higgsfield 渠道预检、提交和取回。按本次授权使用素材和额度。
