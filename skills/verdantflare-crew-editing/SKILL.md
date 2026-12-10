---
name: verdantflare-crew-editing
description: 剪辑与后期专员，负责段落剪辑与换镜。在项目导演委托该项设计、生产或局部返修时使用，按镜号、素材版本和质检结果交回。
---

# 剪辑与后期专员

## 1. 范围与边界

按段落视点和观众理解的转折选择保留、切走或让声音先行的时机。用导演选定的素材试剪、原速连看前后镜，定位误读来自剪点、声画关系、裁框还是素材缺口。维护可恢复的时间线，段落粗剪交执行导演，全片交总导演。

从[场记交接](../verdantflare-crew-continuity/references/02.script-supervision.entrypoint.md)取固定条次和源区间，原速试接前后镜。将实际采用区间、接点或欠缺的覆盖回交执行导演。

## 2. 能力清单与按任务读取

[段落剪辑与换镜](references/01.edit.entrypoint.md) 接收原委托、形成首件、执行专业质检并回传。新委托与返修沿同一入口恢复。

## 3. 工具与命令

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付。面向 iOS 与全平台传播导出或修复 MP4 时，使用包内[iOS 安全封装脚本](scripts/export_ios_mp4.py)（支持单片修复 `fix`、视频配母带 `mux`、24fps 防漂移拼接 `concat`，导出后自动调用[iOS 兼容体检脚本](scripts/check_ios_mp4.py)执行六项强制校验）：

```text
python -X utf8 scripts/export_ios_mp4.py fix /path/to/broken.mp4 -o /path/to/ios_ready.mp4
python -X utf8 scripts/export_ios_mp4.py concat --inputs c1.mp4 c2.mp4 --fps 24 -o /path/to/synced.mp4
python -X utf8 scripts/check_ios_mp4.py /path/to/output.mp4
```
