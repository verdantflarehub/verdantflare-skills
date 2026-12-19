---
name: verdantflare-crew-set
description: 场景与数字片场设计专员，负责空间白模与先验导出、盲区诊断与美术母带锁定、5090 3D 重建打包交付（set-package v1.2），以及 Linux+K8s+RTX 5090 AAA 写实数字世界与神经渲染双层生产交付（3DGS .spz 写实层 + Dual-UV 高精 scene.glb）；兼容传统无人空景静图委托。在项目导演委托场景设计、数字世界建造、AAA 写实场景升级或 L1 级单道具替换时使用，按镜号、项目修订、冷启动实机截图与 G0–G5 质检结果交回。
---

# 场景与数字片场设计专员

## 1. 范围与边界

按剧本先交空间和材质试样，给摄影、灯光与道具共享尺度和开口。使用执行导演派发的同版场次简报，缺项只挂起依赖它的交付。

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

统筹数字片场从空间白模、盲区补拍到可漫游写实片场包（`set-package v1.2`）及 AAA 写实数字世界（5090 路径追踪 + 神经渲染 → 3DGS `.spz` 写实漫游层 + Dual-UV 高精 `scene.glb`）的全链路交付，并继续兼容既有静态空景图委托。片场取景由人类创作者/导演在片场查看器自由漫游，经出口 A（会话截图托盘）下载 `camera.json`（`set-review-camera` Schema）与 `render_rgb.png`，再交给摄影、运镜与单镜专员消费开拍；AAA 交付前专员须执行冷启动实机截图核验门禁。二期（L2/L3）区块划界扩建事务不在本技能一期范围内。

正式出场景图时带入选定的全片风格描述和本场白模、时段、实际光源。检查中性风格图的墙角、窗户或家具是否误入本场。 [跨镜画面风格方法](../verdantflare-crew-style/references/production-look.md)

## 2. 能力清单与按任务读取

按当前阶段或交付目标直达对应原子能力入口，无需通读其他入口；交付或重写 `deliverables/sets.md` 必须严格遵守 [公共规则与 `sets.md` 总册规范](references/00.common.rules.md)：

| 原子能力（能干什么活） | 入口文档                                                                                  |
| :--------------------- | :---------------------------------------------------------------------------------------- |
| 空间基准与白模先验     | [01.spatial-whitebox.entrypoint.md](references/01.spatial-whitebox.entrypoint.md)         |
| 盲区诊断与母带锁定     | [02.blindspot-and-look.entrypoint.md](references/02.blindspot-and-look.entrypoint.md)     |
| 3D 重建与片场包交付    | [03.world-reconstruct.entrypoint.md](references/03.world-reconstruct.entrypoint.md)       |
| AAA 写实世界交付       | [04.aaa-world-production.entrypoint.md](references/04.aaa-world-production.entrypoint.md) |

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付；白模与先验调用 `Blender MCP`（`scene.export_camera_depth_priors` / `scene.analyze_blindspots`），死角补拍与母带调用 `Image MCP` / `Video MCP`，5090 重建、作业轮询、取消回收与原子发布统一委托 [verdantflare-atomic-world](../verdantflare-atomic-world/SKILL.md)。AAA 写实世界交付附带确定性校验与采集脚本：

```text
python -X utf8 scripts/generate_capture_rig.py --center 0 0 0 --radius 12 --out .tmp/capture_rig.json
python -X utf8 scripts/audit_set_package.py <package_dir> [--require-spz]
python -X utf8 -m unittest discover -s scripts -p test_crew_set_tools.py
```
