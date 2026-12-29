---
name: verdantflare-exam-moge
description: 仅在明确点名 verdantflare-exam-moge 或要求研读 microsoft/MoGe 的归档时使用，学习单图估视角、估距离与导入 Blender 对位，不参与日常生产。
---

# 单图反推空间学习档案

## 1. 范围与边界

仅供本工作区研究 [microsoft/MoGe](https://github.com/microsoft/MoGe/tree/7ff472ddecc2f05fa2efc5396337b3e0de5f7247)，[许可原文](assets/source/LICENSE.txt)。三项能力均来自阅读源码，尚未实跑。

代码为 MIT，其中 DINOv2 部分为 Apache 2.0。模型权重为 CC BY-NC-SA 4.0，限非商用，不进客户产品。有多帧实拍时仍以已配准相机为准。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力   | 能干什么                           | 入口                                                        |
| ---------- | ---------------------------------- | ----------------------------------------------------------- |
| 估镜头视角 | 从一张截图估算镜头有多广           | [01.fov.entrypoint.md](references/01.fov.entrypoint.md)     |
| 估距离尺寸 | 从一张截图估算物件远近和大小       | [02.depth.entrypoint.md](references/02.depth.entrypoint.md) |
| 导入对位   | 把估算结果放进 Blender，辅助搭白模 | [03.align.entrypoint.md](references/03.align.entrypoint.md) |

按要学的能力直达对应入口，互不依赖。

## 3. 工具与命令

用文本阅读器查看随附快照。无需安装依赖、下载权重或运行上游脚本。
