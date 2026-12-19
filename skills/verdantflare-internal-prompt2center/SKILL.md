---
name: verdantflare-internal-prompt2center
description: 抓取公开链接提示词或图文知识库落盘 Google Drive，按视觉作品（美女/帅哥/动物/白模视频）与知识库（图文混排/分项图鉴）两类工作流沉淀至 VF Center，支持全量多图托管与单图扩充多图。用于个人助理灵感沉淀、知识库图文收录与多图追加任务；不用于非公开受限内容抓取或绕过视觉预览直接出图入库。
---

# 提示词与图文知识库沉淀 → VF Center（v1.2.0）

## 1. 范围与边界

本技能面向 VF 个人助理执行两类公开链接沉淀闭环：

- **视觉作品沉淀（`image` / `video`）**：“公开提示词抓取清洗 → VF Station 受控出图 → D6 预览确认 → VF Center 两级强校验分步沉淀”，覆盖新建作品组与对既有 `resource_id` 无缝追加第 2..N 张图或 Edit 迭代图。
- **知识库图文沉淀（`knowledge`）**：“公开推文 / X Article / 评论区全文与全量配图抓取 → 图文混排 Markdown 整理 → 全量配图逐张托管至 `items[]` → 回读零缺图核验”，严禁只留纯文字或仅留 1 张封面图而丢弃正文配图。

抓取清洗复用 `verdantflare-internal-download`，受控出图复用 `verdantflare-atomic-image`，最终经 `vf_center.publish_resource` 对应内部接口入库；仅处理公开链接或用户提供的提示词。本技能为仓库内个人助理技能，安装方式见 `references/install.md`。

## 2. 能力清单与按任务读取

按要执行的原子能力直达对应入口；安装说明见主题专册：

| 原子能力（能干什么活） | 入口文档                                                                      |
| :--------------------- | :---------------------------------------------------------------------------- |
| 抓词入库               | [01.ingest-publish.entrypoint.md](references/01.ingest-publish.entrypoint.md) |
| 一键安装               | [install.md](references/install.md)                                           |

## 3. 工具与命令

本技能元数据位于 [meta.json](meta.json)，依赖通用技能 `verdantflare-internal-download`、`verdantflare-atomic-image` 与接口工具 `vf_center.publish_resource`。核心分步上传端点如下（两级必填参数与幂等校验见能力入口）：

```text
POST /internal/assistant/resources
POST /internal/assistant/resources/{resource_id}/items
```
