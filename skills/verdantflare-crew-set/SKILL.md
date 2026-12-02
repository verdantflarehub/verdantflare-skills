---
name: verdantflare-crew-set
description: 场景与数字片场设计专员，负责空间白模与先验导出、盲区诊断与美术母带锁定、以及 5090 3D 重建打包交付（set-package v1.2）；兼容传统无人空景静图委托。在项目导演委托场景设计、数字世界建造或 L1 级单道具替换时使用，按镜号、项目修订与 G0–G5 质检结果交回。
---

# 场景与数字片场设计专员

## 1. 范围与边界

统筹数字片场从空间白模到可漫游写实片场包（`set-package v1.2`）的全链路交付，并继续兼容既有静态空景图委托。AI 智能体不直接操作浏览器：一期由人类创作者/导演在片场查看器自由漫游取景，经出口 A（会话截图托盘）下载 `camera.json`（`set-review-camera` Schema）与 `render_rgb.png`，再交给摄影、运镜与单镜专员消费开拍。二期（L2/L3）区块划界扩建事务不在本技能一期范围内。

## 2. 能力清单与按任务读取

按当前阶段直达对应原子能力入口，无需通读其他入口：

| 原子能力（能干什么活） | 入口文档                                                                              |
| :--------------------- | :------------------------------------------------------------------------------------ |
| 空间基准与白模先验     | [01.spatial-whitebox.entrypoint.md](references/01.spatial-whitebox.entrypoint.md)     |
| 盲区诊断与母带锁定     | [02.blindspot-and-look.entrypoint.md](references/02.blindspot-and-look.entrypoint.md) |
| 3D 重建与片场包交付    | [03.world-reconstruct.entrypoint.md](references/03.world-reconstruct.entrypoint.md)   |

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付；白模与先验调用 `Blender MCP`（`scene.export_camera_depth_priors` / `scene.analyze_blindspots`），死角补拍与母带调用 `Image MCP` / `Video MCP`，3D 重建统一提交至 `verdantflare-app-video`（唯一 GPU 作业所有者）。
