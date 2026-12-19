---
name: verdantflare-crew-camera
description: 为主镜、反打与插入镜安排轴线、机位、景别和焦距，按叙事视点安排线索的显露与遮挡，交付可复摆的机位图、构图预览和镜头覆盖表。
---

# 摄影与机位设计专员

## 1. 范围与边界

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

按导演的视点和揭示时机决定从哪里看、谁占画面、焦点落在哪里。空间关系或关键线索会被误读时，交可复摆机位及同一节拍的对照。与分镜、光影和运镜岗位共用空间坐标。

逐镜根据视点和距离定焦距与景深，在正反打检查肤色、曝光衔接与视线。光学规格写入本镜，给跨景别使用的共同风格保留空间。 [跨镜画面风格方法](../verdantflare-crew-style/references/production-look.md)

先从分镜标出要保持的画面条件。滑动变焦固定主体占幅并指定背景参照物，荷兰角注明地平线倾向，固定主体拖影镜注明机位和清晰主体。与运镜专员按同一组起中落画格复核。 [分镜协作依据](../verdantflare-crew-movement/references/01.motion-path.entrypoint.md#31-四种拍法怎样画进分镜)

## 2. 能力清单与按任务读取

| 能力     | 入口                                                              |
| -------- | ----------------------------------------------------------------- |
| 机位覆盖 | [01.coverage.entrypoint.md](references/01.coverage.entrypoint.md) |

接到广告委托时，按[广告证据镜头与画幅覆盖](references/01.coverage.entrypoint.md#32-广告证据镜头与画幅覆盖)执行。

## 3. 工具与命令

采用现有平面图、白模或获准的片场资产生成候选视图。多机位室内对手戏优先使用内置轻量化离线 3D 盒子白模渲染工具 [render_3d_blockout.py](scripts/render_3d_blockout.py)（零 Blender、零外网 CDN，基于统一米制坐标 JSON 5 秒批量输出任意机位与焦段的干净 3D 透视白模，供 `verdantflare-crew-storyboard` 直接生图）。已有三维场景可委托 `verdantflare-atomic-blender` 提供按同一锚点导出的机位预览。

```text
python -X utf8 scripts/render_3d_blockout.py --config <scene_cameras.json> --out-dir <output_dir>
```

通过宿主的 verdantflare-atomic-project 能力登记项目数据，按[专员接单与回交](../_shared/crew-task.md)领取委托、报告进展和恢复待审任务。
