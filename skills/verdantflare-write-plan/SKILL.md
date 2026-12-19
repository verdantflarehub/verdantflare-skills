---
name: verdantflare-write-plan
description: 编制和推进研发计划，区分简单计划 S0/S1 与复杂计划 T1–T5。支持 FAQ 方案审核、自然语言指定或调整中间审核点、工程自测和人工最终验收。用于立项、续作、返修和归档。
---

# 研发计划（verdantflare-write-plan）

## 1. 范围与边界

用户当前要求和目标仓库规则优先于技能默认值。保留历史资料。一般咨询直接答复。研发按[分级规则](references/00.common.rules.md)选择流程。

复杂计划的方案审批、审核点、验收范围与最终验收由人决定。用户可直接用自然语言批准、退回、暂停、增改或取消中间审核点。助手不得自动启动多智能体评审、增加放行条件或扩大验收。取消考卷，禁止改用清单、矩阵、证据包等形式恢复。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 能力     | 入口                                                           |
| -------- | -------------------------------------------------------------- |
| 简单计划 | [S0 或 S1](references/01.simple-plan.entrypoint.md)            |
| 复杂计划 | [FAQ 或直接审核方案](references/02.complex-plan.entrypoint.md) |

按用户指定的节点停下，交付实际成果供人工验收。[检查说明](references/00.common.acceptance.md)仅核对结构和已有记录。脚本不解析聊天意图，不签署批准。

## 3. 工具与命令

使用 [plan_lint.py](scripts/plan_lint.py) 和 [安装器](scripts/install.py)。Python 需安装 markdown-it-py。

```text
python -X utf8 scripts/plan_lint.py classify --text "<需求>" --json
python -X utf8 scripts/plan_lint.py init --level complex --slug <topic> --title "<标题>" --owner <name>
python -X utf8 scripts/plan_lint.py check docs/plan/YYYY.MM.<topic>.plan.md --gate draft
python -X utf8 -m unittest discover -s tests
```
