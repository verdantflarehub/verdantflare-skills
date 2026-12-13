---
name: verdantflare-mj-style
description: 将参考图和原词沉淀为版本化 Style，复用金箔照影的暖金回眸封面，或以青雾流光为指定角色生成连续六镜、返修手型或处理镜头底图。
---

# MJ 风格化

## 1. 范围与边界

把用户提供的素材和已有实验归入同一份 Style 档案。配方供技能读取，研究记录保留判断依据。

## 2. 能力清单与按任务读取

| 原子能力 | 入口文档                                                                        |
| -------- | ------------------------------------------------------------------------------- |
| 沉淀风格 | [01.distill.entrypoint.md](references/01.distill.entrypoint.md)                 |
| 青雾流光 | [02.qingwu-liuguang.entrypoint.md](references/02.qingwu-liuguang.entrypoint.md) |
| 金箔照影 | [风格与封面](resources/styles/jinbo-zhaoying/style.json) |

使用金箔照影时按 `cover` 取 06 回眸，六镜按 `evidence` 顺序读取。封面复用 `cover_pose`，普通镜头保留指定动作。新人物替换身份与本场定妆参考，沿用图二光色。生成经 verdantflare-image 逐张执行。

版本及证据处理见[公共规则](references/00.common.rules.md)。

## 3. 工具与命令

读取项目资产目录并使用[配方校验脚本](scripts/check_recipe.py)核对版本、原始素材与回执。以下命令从技能目录运行，ASSET_ROOT 替换为项目资产根目录。

```text
python scripts/check_recipe.py resources/styles/qingwu-liuguang/style.json --assets ASSET_ROOT --version 0.1.0
```
