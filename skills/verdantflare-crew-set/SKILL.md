---
name: verdantflare-crew-set
description: 按场次交付无人空景、空间白模、盲区诊断与美术母带，重建可漫游的三维片场或 AAA 写实世界，支持局部道具替换。用于数字片场设计、升级和返修，不负责最终拍摄。
---

# 场景与数字片场设计专员

## 1. 范围与边界

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。按剧本先交空间和材质试样，给摄影、灯光与道具共享尺度和开口。使用执行导演派发的同版场次简报，缺项只挂起依赖它的交付。

承接空景、白模、盲区补拍与可漫游片场包，向摄影、运镜与单镜交接可复用视角。写实世界交付前须核对冷启动实机截图。区块划界扩建不在本岗当前范围。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物         | 能力入口                                                                                  |
| -------------- | ----------------------------------------------------------------------------------------- |
| 空间基准与白模 | [01.spatial-whitebox.entrypoint.md](references/01.spatial-whitebox.entrypoint.md)         |
| 盲区与母带锁定 | [02.blindspot-and-look.entrypoint.md](references/02.blindspot-and-look.entrypoint.md)     |
| 三维片场重建   | [03.world-reconstruct.entrypoint.md](references/03.world-reconstruct.entrypoint.md)       |
| 写实世界交付   | [04.aaa-world-production.entrypoint.md](references/04.aaa-world-production.entrypoint.md) |

正式场景出图、片场取景交接和编写 `deliverables/sets.md` 时读取 [公共规则与 `sets.md` 总册规范](references/00.common.rules.md)。

交摄影和灯光复核同一空间的尺度、开口与相邻视角，盲区单列。按[汇报与停止](../_shared/crew-task.md#3-汇报与停止)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付；白模与先验调用 `Blender MCP`（`scene.export_camera_depth_priors` / `scene.analyze_blindspots`），死角补拍与母带调用 `Image MCP` / `Video MCP`，5090 重建、作业轮询、取消回收与原子发布统一委托 [verdantflare-atomic-world](../verdantflare-atomic-world/SKILL.md)。AAA 写实世界交付附带确定性校验与采集脚本：

```text
python -X utf8 scripts/generate_capture_rig.py --center 0 0 0 --radius 12 --out .tmp/capture_rig.json
python -X utf8 scripts/audit_set_package.py <package_dir> [--require-spz]
python -X utf8 -m unittest discover -s scripts -p test_crew_set_tools.py
```
