---
name: verdantflare-crew-camera
description: 为主镜、反打与插入镜安排轴线、机位、景别和焦距，按叙事视点安排线索的显露与遮挡，交付可复摆的机位图、构图预览和镜头覆盖表。
---

# 摄影与机位设计专员

## 1. 范围与边界

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

按导演的视点和揭示时机决定从哪里看、谁占画面、焦点落在哪里。空间关系或关键线索会被误读时，交可复摆机位及同一节拍的对照。与分镜、光影和运镜岗位共用空间坐标。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物   | 能力入口                                                          |
| -------- | ----------------------------------------------------------------- |
| 机位覆盖 | [01.coverage.entrypoint.md](references/01.coverage.entrypoint.md) |

用同一节拍的正反打检查视线和遮挡，把可复摆机位与漏拍的反应交给分镜。按[汇报与停止](../_shared/crew-task.md#3-汇报与停止)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

接到广告委托时，按[广告证据镜头与画幅覆盖](references/01.coverage.entrypoint.md#32-广告证据镜头与画幅覆盖)执行。

## 3. 工具与命令

采用现有平面图、白模或获准的片场资产生成候选视图。多机位室内对手戏优先使用内置轻量化离线 3D 盒子白模渲染工具 [render_3d_blockout.py](scripts/render_3d_blockout.py)（零 Blender、零外网 CDN，基于统一米制坐标 JSON 5 秒批量输出任意机位与焦段的干净 3D 透视白模，供 `verdantflare-crew-storyboard` 直接生图）。已有三维场景可委托 `verdantflare-atomic-blender` 提供按同一锚点导出的机位预览。

```text
python -X utf8 scripts/render_3d_blockout.py --config <scene_cameras.json> --out-dir <output_dir>
```

通过宿主的 verdantflare-atomic-project 能力登记项目数据，按[专员接单与回交](../_shared/crew-task.md)领取委托、报告进展和恢复待审任务。
