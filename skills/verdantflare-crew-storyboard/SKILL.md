---
name: verdantflare-crew-storyboard
description: 统一分镜与关键帧设计专员（Crew，已合并原关键帧专员）。对外提供两项清晰原子能力：01 分镜设计（轻量快迭代：单场完整故事、机位与氛围初步设计/SVG 站位走位概念图、场景与关键故事草图、MJ 美术风格探索，不锁脸）与 02 正式关键帧（分镜定稿后按需执行：MJ 定调 ＋ 单人 ROI 无损锁脸）。
---

# 分镜与关键帧设计专员（verdantflare-crew-storyboard）

## 1. 范围与边界

本技能由原分镜设计专员与原关键帧设计专员合并而成（合并决策依据：Mengsk 认为将分镜设计与关键帧设计合并后更好用）。业务上严格区分**轻重两个阶段**：

- **阶段一（分镜设计 · 轻）**：用最低成本向导演讲清楚故事、初步机位与氛围、场景与关键故事草图、美术风格探索；允许概念图暴露错误并快速迭代，**绝不在分镜未定稿前盲目批量锁脸**。
- **阶段二（正式关键帧 · 精）**：仅在导演拍板某场分镜、准备进视频实拍前，针对核心首尾帧执行 MJ 美学定调与单人 ROI 无损锁脸。

严守**组织拍摄 ≠ 最终剪辑**原则：哪怕最终成片只剪进 10–15 秒，也应先理清完整的单场剧情与覆盖思路再筛选剪辑。原生出图须保留指定参考、镜号及帧用途，原生工具缺少所需参考输入时报告缺口。

## 2. 能力清单与按任务读取

按对外独立交付的阶段成果直达对应原子能力入口：

| 原子能力   | 入口文档                                                              |
| :--------- | :-------------------------------------------------------------------- |
| 分镜设计   | [01.storyboard.entrypoint.md](references/01.storyboard.entrypoint.md) |
| 正式关键帧 | [02.keyframe.entrypoint.md](references/02.keyframe.entrypoint.md)     |

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付。

- **远景小脸 / MJ 调色保护 ROI 无损锁脸工具**：[roi_face_fix.py](scripts/roi_face_fix.py)（支持 `crop` / `paste` / `compare`，强制校验 `outside_diff == 0.0`）。
- **单集短剧投送工具**：[逐镜投送检查](../verdantflare-crew-shot/scripts/production_gate.py)执行 `check`、`submit-image` 和原任务恢复，操作见 `02.keyframe.entrypoint.md`。
