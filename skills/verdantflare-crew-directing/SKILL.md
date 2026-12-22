---
name: verdantflare-crew-directing
description: 为已有文本设计逐场分镜、立体机位预演、群戏调度、光影和表演，制作可供人审及实际生成使用的拍摄依据。
metadata:
  version: "1.0.0"
---

# 影视导演与分镜

## 1. 范围与边界

接到剧组委托、续作或返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，按本岗问题取用相关方法。独立委托沿用下列交付范围。交付逐镜导演方案，说明观众看哪里、为什么此刻切镜以及该如何演。已有项目沿用固定版本和同一份项目审核 Markdown，逐轮登记真实决定及其适用范围。需要跨专业制作时，将产物和引用交回 `verdantflare-director-shortdrama`。

**镜头交接。** 导演已定视点、还缺覆盖时，给分镜和剪辑交必要角度与保留项。拍序已定只缺机位，转摄影。单练直取方法。交镜读对应入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

**表 2-1 交付物与入口**

| 交付物       | 能力入口                                                            |
| ------------ | ------------------------------------------------------------------- |
| 逐镜导演方案 | [01.shot-plan.entrypoint.md](references/01.shot-plan.entrypoint.md) |

交导演核对首中尾画框和可剪接点，正式拍摄交单镜岗。按[汇报与停止](../_shared/crew-task.md#3-汇报与停止)处理返修和待审项。沿用同一审核记录，保留版本、证据和实际决定。

**指定单练。** 从定稿场次交机位预演需要验证的一处调度。点名就直读。只描述现象时，先对照下列题名选一项，核触发条件和第 4 节反例。不替导演改故事或替单镜岗投送。有歧义时只确认会改变做法的条件。正式委托沿用原交付。

**同场注意力**

- [观看顺序](references/methods/01.attention/01.priority.md)
- [注意力交棒](references/methods/01.attention/02.relay.md)
- [最小可见部位](references/methods/01.attention/03.minimum.md)

**调度与机位预演**

- [机位互补](references/methods/02.blocking/01.coverage.md)
- [表演余量](references/methods/02.blocking/02.corridor.md)
- [前后景让位](references/methods/02.blocking/03.passage.md)
- [相对轨迹](references/methods/02.blocking/04.relative.md)

**排演与交接**

- [接触因果](references/methods/03.handoff/01.contact.md)
- [长镜保底](references/methods/03.handoff/02.fallback.md)
- [同镜意图核对](references/methods/03.handoff/03.intent.md)

## 3. 工具与命令

<!-- image-routing:start -->

用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。

<!-- image-routing:end -->

[渠道文稿编译器](scripts/compile_prompt.py)运行 `python3 scripts/compile_prompt.py shot.json request.json preflight.json imports.json`，输入格式见[渠道提示词编译](references/channel-prompts.md)。脚本只核对实际请求参考并生成文稿，不调用生成或网络。
