---
name: verdantflare-internal-mjstyle
description: 内部风格库。用 Style、Shot、Render 三份 YAML 设计 ChatGPT 电影剧照与 MJ 精修对照。将参考图与原词沉淀为版本化 Style，复用繁花、金箔照影、青雾流光，按实际张数处理单张或多张底图与对应 MJ Edit，核验映格清单并通过 Hub MCP 发布风格。仅做本地归档时不触发生成或发布。
---

# MJ 风格化

## 1. 范围与边界

把用户提供的素材和已有实验归入同一份 Style 档案。配方供技能读取，研究记录保留判断依据。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力           | 入口文档                                                                        |
| ------------------ | ------------------------------------------------------------------------------- |
| 沉淀风格           | [01.distill.entrypoint.md](references/01.distill.entrypoint.md)                 |
| 青雾流光           | [02.qingwu-liuguang.entrypoint.md](references/02.qingwu-liuguang.entrypoint.md) |
| 金箔照影与映格     | [03.compare.entrypoint.md](references/03.compare.entrypoint.md)                 |
| 繁花               | [04.fan-hua.entrypoint.md](references/04.fan-hua.entrypoint.md)                 |
| 发布映格风格       | [05.publish.entrypoint.md](references/05.publish.entrypoint.md)                 |
| 剧照与精修对照     | [06.shot.entrypoint.md](references/06.shot.entrypoint.md)                       |
| 跨镜光色与同源核验 | [07.transfer.entrypoint.md](references/07.transfer.entrypoint.md)               |

新镜头先读第 06 项，先决定情绪、视线、光源、明暗与虚实，再选摄影参数。繁花镜头同时读第 04 项。ChatGPT 原图须可独立成片，MJ 精修从原图开始，按实际改善选片。

按本次选定的可用底图逐张处理，一张即可开始。保留原镜号和顺序，不等凑齐六张，不为凑数补图、复制或混入未选版本。六镜仅为已有案例。

映格对照交付依次核对 MJ 原图、来源原词、参数、Job 链接、角色定妆照、逐镜 ChatGPT 底图及实际 MJ Edit。封面独立选取。缺失对应回执时保留已有成果，单列缺口，其他已核实的镜头照常交付，不能把角色与底图配成 MJ 对照。

版本及证据处理见[公共规则](references/00.common.rules.md)。

## 3. 工具与命令

读取项目资产目录并使用[配方校验脚本](scripts/check_recipe.py)核对版本、原始素材与回执。以下命令从技能目录运行，ASSET_ROOT 替换为项目资产根目录。

```text
python scripts/check_recipe.py resources/styles/qingwu-liuguang/style.json --assets ASSET_ROOT --version 0.1.0
python scripts/check_recipe.py resources/styles/fan-hua/style.json --assets ASSET_ROOT --version 0.2.0
python scripts/mj_source.py SOURCE.png
python scripts/check_recipe.py resources/styles/jinbo-zhaoying/style.json --assets ASSET_ROOT --preflight
python scripts/check_recipe.py resources/styles/jinbo-zhaoying/style.json --assets ASSET_ROOT --manifest MANIFEST.json
```

普通校验只验证归档。生成前执行 `--preflight`，交付前执行 `--manifest`，输出到尚不存在的本地临时文件。上传及上线另按授权办理。
