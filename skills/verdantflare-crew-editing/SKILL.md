---
name: verdantflare-crew-editing
description: 剪辑与后期专员，负责段落剪辑与换镜。在项目导演委托该项设计、生产或局部返修时使用，按镜号、素材版本和质检结果交回。
---

# 剪辑与后期专员

## 1. 范围与边界

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

按段落视点和观众理解的转折选择保留、切走或让声音先行的时机。用导演选定的素材试剪、原速连看前后镜，定位误读来自剪点、声画关系、裁框还是素材缺口。维护可恢复的时间线，段落粗剪交执行导演，全片交总导演。

从[场记交接](../verdantflare-crew-continuity/references/02.script-supervision.entrypoint.md)取固定条次和源区间，原速试接前后镜。将实际采用区间、接点或欠缺的覆盖回交执行导演。

同显示条件对照原生场景图、源 Take 和剪点两侧。查跨镜肤色、黑位、亮部跳变；颗粒若在运动生成中衰减，按目标尺寸试补并连看。 [跨镜画面风格方法](../verdantflare-crew-style/references/production-look.md)

首轮分镜试接时按原对白读一遍，逐镜试删。删后谁听见、何时行动或换到了哪里变得含混，就把缺的反应或过渡连同前后格号交执行导演。 [分镜协作依据](../verdantflare-crew-storyboard/references/01.storyboard.entrypoint.md#3-工作流)

## 2. 能力清单与按任务读取

[段落剪辑与换镜](references/01.edit.entrypoint.md) 接收原委托、形成首件、执行专业质检并回传。新委托与返修沿同一入口恢复。

## 3. 工具与命令

双镜转场、锁轨试剪与导演复审见[本地剪辑工作流](references/01.edit.workflow.md)和[时间线编译器](scripts/edit_engine.py)。

对独立已有素材、MV 和短剧的恒速剪辑，使用[选段事件采样检查](scripts/check_edit.py)核对画格和最低可读帧数。对带源文件及分轨的本地工作工程，使用[工程复核](scripts/check_package.py)回读校验。命令与适用条件见[段落剪辑工作流](references/01.edit.entrypoint.md#5-验收)。

通过宿主取得固定的项目引用，按[专员接单与回交](../_shared/crew-task.md)记录输入、执行轮次和交付。
