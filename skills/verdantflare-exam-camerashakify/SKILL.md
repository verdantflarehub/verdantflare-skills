---
name: verdantflare-exam-camerashakify
description: 仅在明确点名 verdantflare-exam-camerashakify 或要求研读 EatTheFuture/camera_shakify 的归档时使用，学习挑选晃动、分段稳住与烘焙交付，不参与日常生产。
---

# 手持晃动学习档案

## 1. 范围与边界

仅供本工作区研究 [EatTheFuture/camera_shakify](https://github.com/EatTheFuture/camera_shakify/tree/a59d9f91dd899dd5e8539dec1e7d5d2c69516920)，[代码许可](assets/source/LICENSE_CODE.md.txt)，[数据许可](assets/source/LICENSE_DATA.md.txt)。版本 0.5.1，要求 Blender 4.4 以上。晃动幅度由数据文件算出，插件尚未实跑。

只用于新创作的镜头。还原原片时应跟踪原相机，套用现成晃动会与原帧错位。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力 | 能干什么                         | 入口                                                                    |
| -------- | -------------------------------- | ----------------------------------------------------------------------- |
| 挑选晃动 | 按镜头类型选一种合适的手持感     | [01.pick-shake.entrypoint.md](references/01.pick-shake.entrypoint.md)   |
| 分段稳住 | 走动时晃，关键动作时稳           | [02.steady-beat.entrypoint.md](references/02.steady-beat.entrypoint.md) |
| 烘焙交付 | 把晃动固定成关键帧，换机器也不丢 | [03.bake.entrypoint.md](references/03.bake.entrypoint.md)               |

按要学的能力直达对应入口，互不依赖。

## 3. 工具与命令

用文本阅读器查看随附快照。无需安装插件或运行上游脚本。
