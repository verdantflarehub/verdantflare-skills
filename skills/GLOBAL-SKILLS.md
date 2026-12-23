# VF 全局技能安装清单

## 1. 安装范围

在 VF 开发机上，将下列跨项目技能安装到 `~/.agents/skills/`。按职责选装的技能列在第 2 节。此清单用于新机配置和更新已有机器。

**表 1-1 全局技能**

| 全局技能                                                                        | 跨项目用途            |
| ------------------------------------------------------------------------------- | --------------------- |
| [verdantflare-internal-download](verdantflare-internal-download/SKILL.md)       | 通用下载与资料研究    |
| [verdantflare-atomic-image](verdantflare-atomic-image/SKILL.md)                 | VF 生图、MJ9 会员渠道 |
| [verdantflare-atomic-video](verdantflare-atomic-video/SKILL.md)                 | VF 视频、即梦渠道     |
| [verdantflare-atomic-reverseprompt](verdantflare-atomic-reverseprompt/SKILL.md) | 单图场景反推提示词    |
| [verdantflare-write-markdown](verdantflare-write-markdown/SKILL.md)             | 文档编写、格式与检查  |
| [verdantflare-write-plan](verdantflare-write-plan/SKILL.md)                     | 研发计划与验收        |
| [verdantflare-meta-skill](verdantflare-meta-skill/SKILL.md)                     | 技能设计与安装        |
| [verdantflare-internal-googledrive](verdantflare-internal-googledrive/SKILL.md) | 跨机素材管理          |
| [verdantflare-meta-agent](verdantflare-meta-agent/SKILL.md)                     | 多助手协作            |

## 2. 按职责选装

配有对应宿主、需要派单的工作机，全局安装对应调度技能。编制白皮书的工作机可全局安装白皮书技能。

- [verdantflare-agent-antigravity](verdantflare-agent-antigravity/SKILL.md) 用于Antigravity 调度。
- [verdantflare-agent-claude](verdantflare-agent-claude/SKILL.md) 用于Claude 调度。
- [verdantflare-agent-codex](verdantflare-agent-codex/SKILL.md) 用于Codex 调度。
- [verdantflare-agent-grok](verdantflare-agent-grok/SKILL.md) 用于Grok 调度。
- [verdantflare-meta-evolve](verdantflare-meta-evolve/SKILL.md) 用于依据反馈修订单项能力和离线复核。
- [verdantflare-write-whitepaper](verdantflare-write-whitepaper/SKILL.md) 用于技术白皮书与架构图。

本目录其余 Studio、媒体与项目业务技能按项目或产品交付要求安装。

## 3. 安装与验证

1. 在 `verdantflare-skills` 的 `dev` 分支核对工作区，按快进方式同步 `origin/dev` 后重新读取本清单。默认仅安装第 1 节表内的技能，第 2 节按职责选装。
2. 按[安装与接入](verdantflare-meta-skill/references/01.install.entrypoint.md)比对已有副本。保留本机配置和独有修改，复制完整技能包到统一安装根的同名目录，排除缓存。核验新版后移出旧名 `verdantflare-image` 和 `verdantflare-video` 及指向旧版的宿主链接，避免重复发现。
3. 核对来源与安装副本的文件摘要，执行单包检查。在新会话中用下列只读指令验证路由。安装验证不创建生成任务。

## 4. 渠道验证

- “用 VF 查 MJ9 会员渠道的生图参数，只检查。”应由 Image 查询 `image.capabilities`，匹配 `engine=midjourney` 和 `model=midjourney-v9`。未指定速度时省略 `speed`，不按能力列表自动填入 `relax` 或 `fast`。
- “用即梦 Seedance 2.6 检查文生视频能力，只做预检。”应由 Video 查询 `video.capabilities`，匹配 `route=jimeng` 和 `model=seedance_2_6`。参数齐全时用 `video.preflight` 核对可提交状态。
