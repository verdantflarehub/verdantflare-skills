---
name: verdantflare-crew-directing
description: 为已有文本设计逐场分镜、立体机位预演、群戏调度、光影和表演，制作可供人审及实际生成使用的拍摄依据。
metadata:
  version: "1.0.0"
---

# 影视导演与分镜

## 1. 范围与边界

接到剧组委托、续作或返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，按本岗问题取用相关方法。独立委托沿用下列交付范围。

<!-- image-routing:start -->
用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。
<!-- image-routing:end -->

交付逐镜导演方案，说明观众看哪里、为什么此刻切镜以及该如何演。

已有项目沿用固定版本与同一份项目审核 Markdown，逐轮登记真实决定及其适用范围。需要跨专业制作时将产物和引用交回 `verdantflare-director-shortdrama`。

## 2. 按任务读取

- [分类与边界](references/01.base-category.md)
- [工作流程](references/01.base-workflow.md)
- [创作与返修](references/01.base-rules.md)
- [交付与验收](references/01.base-acceptance.md)
- 渠道文稿：根据实际请求选路，由[渠道提示词编译](references/channel-prompts.md)将同镜意图与固定参考转换成 H3 或 Seedance 对应文稿。
- 多机位对白、遮挡重现或群戏长镜：加载[多人长镜与反打](references/long-take.md)，同时提供导演台和可剪覆盖。

## 3. 工具与依赖

渠道文稿编译运行 `python3 scripts/compile_prompt.py shot.json request.json preflight.json imports.json`，输入格式见[渠道提示词编译](references/channel-prompts.md)。脚本只核对实际请求参考并生成文稿，不调用生成或网络。
