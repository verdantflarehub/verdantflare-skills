---
name: verdantflare-atomic-artifact
description: 通过 VerdantFlare Studio Artifact MCP 查重、复用、上传、读取、下载并核验不可变内容版本。用于受控文件传输、ContentRef 完整性校验与中断上传恢复；不用于通用本地文件编辑或构建产物管理。
metadata:
  version: "0.1.0"
---

# VerdantFlare Artifact

## 1. 范围与边界

本技能通过宿主 Studio `/mcp` 的 `artifact.lookup`、`artifact.write` 与 `artifact.read` 管理不可变内容版本，覆盖已绑定 Studio 项目与独立 World 草稿的受控上传、读取、下载、ContentRef 完整性核验与中断恢复；不用于通用本地文件编辑或构建产物管理。

项目或独立 World 草稿中的媒体先按[媒体复用与成对下载](../_shared/artifact-reuse.md)核验 `artifact_id`。只有本地文件时按摘要和长度查重。仅确认未命中且获准导入时预留写入。原件与同名 JSON 成对交付。项目写入沿用真实 `project_id`，写入任务继续交接 `verdantflare-atomic-project` 完成项目提交、业务关联与回读；明确仅本地、只讨论或只上传时遵循其范围。响应未知先对账恢复，不重复收费生成；同步不自动批准、选用或发布 World。按需与 `verdantflare-atomic-project` 及 World 保存流程协同。

## 2. 能力清单与按任务读取

按要执行的原子能力直达对应入口：

**表 2-1 能力入口**

| 原子能力（能干什么活） | 入口文档                                                          |
| :--------------------- | :---------------------------------------------------------------- |
| 受控传输               | [01.transfer.entrypoint.md](references/01.transfer.entrypoint.md) |

## 3. 工具与命令

使用当前工作区的 Studio MCP。直接工具缺项时，按完整名称调用 `studio.discover_tools`，核对唯一结果和输入 Schema 后通过 `studio.invoke_tool` 调用。查看图片需先核权取回原件，再使用宿主的本地图片查看工具。

有文件传输需求时，从工作区根目录运行包内 `scripts/artifact_transfer.py`。脚本从现有受控环境读取 `STUDIO_MCP_URL` 与 `STUDIO_MCP_BEARER_TOKEN`，不接收命令行凭据。输入文件和批量恢复见[受控传输](references/01.transfer.entrypoint.md)。只有确认允许导入新媒体时才附加 `--allow-import`。

```text
python -I -B <技能目录>/scripts/artifact_transfer.py --input <任务文件>
```

缺少授权文件通道时停止传输。保留已核验的固定 ID、未完成项和原写入键，不绕行其他服务。文本与既有非媒体文件按原协议处理。
