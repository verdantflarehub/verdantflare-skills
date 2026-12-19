---
name: verdantflare-internal-higgsfield
description: 通过团队 Higgsfield 会员生成或恢复视频，包括 Seedance 2.5 Draft 的 R2V／ref2va 多图加视频参考生成。官方视频工作流的 VerdantFlare 适配版，统一委托自有 verdantflare-atomic-video，通过 Studio 调用服务器官方 CLI。
---

# Higgsfield 团队视频

## 1. 范围与边界

插件 ID 沿用 `verdantflare-higgsfield`。这是 Higgsfield Skills 0.13.0 的视频生成流程适配，不是官方全功能插件。固定来源、许可及修改范围见包根目录 SOURCE.md 和 LICENSE。只处理视频，图片、音频、Soul、营销工作流不自动转为视频调用。

## 2. 能力清单与按任务读取

**表 2-1 视频入口**

| 能力       | 入口                                              |
| ---------- | ------------------------------------------------- |
| 生成与恢复 | [团队视频任务](references/01.video.entrypoint.md) |

## 3. 工具与命令

从插件根目录运行 `python3 scripts/video.py check` 核对渠道。依赖发现、生成参数和按任务号恢复见入口。
