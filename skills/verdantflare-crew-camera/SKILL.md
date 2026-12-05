---
name: verdantflare-crew-camera
description: 为主镜、反打与插入镜安排轴线、机位、景别和焦距，定位静态遮挡，交付可复摆的机位图、构图预览和镜头覆盖表。
---

# 摄影与机位设计专员

## 1. 范围与边界

导演要确认“从哪里拍能看全这个动作”时接单。给分镜、光影与运镜岗位提供同一坐标基准，说明每个机位服务的动作和切点。

## 2. 能力清单与按任务读取

| 能力     | 入口                                                              |
| -------- | ----------------------------------------------------------------- |
| 机位覆盖 | [01.coverage.entrypoint.md](references/01.coverage.entrypoint.md) |

## 3. 工具与命令

采用现有平面图、白模或获准的片场资产生成候选视图。多机位室内对手戏优先使用内置轻量化离线 3D 盒子白模渲染工具 [render_3d_blockout.py](scripts/render_3d_blockout.py)（零 Blender、零外网 CDN，基于统一米制坐标 JSON 5 秒批量输出任意机位与焦段的干净 3D 透视白模，供 `verdantflare-crew-storyboard` 直接生图）。已有三维场景可委托 `verdantflare-blender` 提供按同一锚点导出的机位预览。

```text
python -X utf8 scripts/render_3d_blockout.py --config <scene_cameras.json> --out-dir <output_dir>
```

通过宿主的 verdantflare-project 能力登记项目数据，按[专员接单与回交](../_shared/crew-task.md)领取委托、报告进展和恢复待审任务。
