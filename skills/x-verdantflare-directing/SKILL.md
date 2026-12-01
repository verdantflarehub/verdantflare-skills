---
name: x-verdantflare-directing
description: 为已有文本设计逐场分镜、立体机位预演、群戏调度、光影和表演，制作可供人审及实际生成使用的拍摄依据。
metadata:
  version: "1.0.0"
---

# 影视导演与分镜

## 1. 适用范围

交付逐镜导演方案，说明观众看哪里、为什么此刻切镜以及该如何演。

已有项目沿用固定版本与同一份项目审核 Markdown，逐轮登记真实决定及其适用范围。需要跨专业制作时将产物和引用交回 `x-verdantflare-short-drama`。

## 2. 按任务读取

- [分类与边界](references/01.base-category.md)
- [工作流程](references/01.base-workflow.md)
- [创作与返修](references/01.base-rules.md)
- [交付与验收](references/01.base-acceptance.md)
- 渠道文稿：根据实际请求选路，由[渠道提示词编译](references/channel-prompts.md)将同镜意图与固定参考转换成 H3 或 Seedance 对应文稿。
- 多机位对白、遮挡重现或群戏长镜：加载[多人长镜与反打](references/long-take.md)，同时提供导演台和可剪覆盖。

## 3. 工具与依赖

渠道文稿编译运行 `python3 scripts/compile_prompt.py shot.json request.json preflight.json imports.json`，输入格式见[渠道提示词编译](references/channel-prompts.md)。脚本只核对实际请求参考并生成文稿，不调用生成或网络。
