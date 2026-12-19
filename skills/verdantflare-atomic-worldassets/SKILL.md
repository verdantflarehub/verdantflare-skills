---
name: verdantflare-atomic-worldassets
description: 通过 Studio MCP 查询、查重、收录和正式登记 World 人物图文资产，按版本分别取回人物与妆造提示词，支持中断恢复。
---

# 世界资产

## 1. 范围与边界

管理既有人物设定与妆造的收录和回读。角色专员确定身份，妆造专员提供造型。图像生成、母版审批和片场重建另行处理。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力 | 入口文档                                                            |
| -------- | ------------------------------------------------------------------- |
| 人物资产 | [01.character.entrypoint.md](references/01.character.entrypoint.md) |

## 3. 工具与命令

通过 Studio MCP 调用 `world.list`、`world.get`、`world.draft`、`world.register`、`artifact.write` 和 `artifact.read`。宿主适配器调用 [character.py](scripts/character.py)，在技能目录运行 `python -m unittest discover -s scripts` 做离线检查。
