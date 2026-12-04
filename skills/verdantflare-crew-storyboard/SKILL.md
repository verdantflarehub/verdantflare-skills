---
name: verdantflare-crew-storyboard
description: 统一分镜与关键帧设计专员（Crew，已合并原关键帧专员）。按严格五步原子流水线交付单场完整剧情迭代、俯视 SVG 站位走位与避人机位图、实拍 Take 覆盖拆单、出图前 BUG 回查门禁以及电影级关键帧（MJ 第一棒美学构图调色 ＋ 单人 ROI 无损锁脸）。前四步未过门禁严禁出图。
---

# 分镜与关键帧设计专员（verdantflare-crew-storyboard）

## 1. 范围与边界

本技能由原分镜设计专员与原关键帧设计专员合并而成（合并决策依据：Mengsk 认为将分镜设计与关键帧设计合并后更好用，可彻底消除“分镜口水化、关键帧脱节盲出图”的断层）。负责从单场剧情扩写迭代、俯视 SVG 空间站位走位、实拍 Take 覆盖拆单、出图前 BUG 查杀到最终电影级关键帧出图的完整闭环。

严守**组织拍摄 ≠ 最终剪辑**原则：哪怕最终成片只剪进 10–15 秒，也必须先设计完整的 40–50 秒单场剧情与覆盖素材，再筛选精华剪辑。前四步（剧情迭代 → SVG 站位运镜 → Take 拆单 → BUG 回查）未过门禁，**严禁进入第 5 步出图**。原生出图须保留指定参考、镜号及帧用途，原生工具缺少所需参考输入时报告缺口。

## 2. 能力清单与按任务读取

按严格五步流水线直达对应原子能力入口：

| 原子能力         | 入口文档                                                                    |
| :--------------- | :-------------------------------------------------------------------------- |
| 01 剧情设计迭代  | [01.scene-story.entrypoint.md](references/01.scene-story.entrypoint.md)     |
| 02 站位运镜 SVG  | [02.blocking-svg.entrypoint.md](references/02.blocking-svg.entrypoint.md)   |
| 03 Take 覆盖拆单 | [03.take-coverage.entrypoint.md](references/03.take-coverage.entrypoint.md) |
| 04 出图前查 BUG  | [04.pre-shoot-audit.entrypoint.md](references/04.pre-shoot-audit.entrypoint.md) |
| 05 关键帧总装    | [05.keyframe.entrypoint.md](references/05.keyframe.entrypoint.md)           |

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付。

- **远景小脸 / MJ 调色保护 ROI 无损锁脸工具**：[roi_face_fix.py](scripts/roi_face_fix.py)（支持 `crop` / `paste` / `compare`，强制校验 `outside_diff == 0.0`）。
- **单集短剧投送工具**：[逐镜投送检查](../verdantflare-crew-shot/scripts/production_gate.py)执行 `check`、`submit-image` 和原任务恢复，操作见 `05.keyframe.entrypoint.md`。
