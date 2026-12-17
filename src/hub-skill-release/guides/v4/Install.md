# 安装 {{skill_id}} · {{package_version}}

本指南属于此固定技能版本，不表示已安装、已获得业务权限或客户端已验收。

从 Hub 下载时，以当前账号取得的安装计划和固定版本摘要为准。`release-manifest.json` 中的 `integration-candidate`、`installable: false` 描述送审构建，不代表 Hub 的当前发行状态。单独拿到送审清单不能授权安装。包摘要不符时停止。

## 1. 固定身份

- 技能：`{{skill_id}}`
- 独立版本：`{{package_version}}`
- 包 SHA-256：`{{package_sha256}}`
- 可信构建来源号：`{{release_id}}`（不是包版本）

## 2. 依赖与下载

{{dependencies}}

**已收到完整离线包**：本节已列出全部固定依赖，按上方顺序逐个安装，最后安装本技能。各技能的 ZIP 只包含该技能。将目标和依赖 ZIP 放在同一目录，每个 ZIP 内都有 Install.md 和 offline-plan.json。无需打开 Hub、登录 Studio、配置 MCP 或查询在线安装计划。按清单核对目标和全部固定依赖的版本、摘要，先装依赖，再装目标。已展开的技能目录按 offline-plan.json 中的 files 校验（清单与指南本身除外），原始 ZIP 按包摘要校验。缺文件、摘要不符、版本冲突或已知撤回时停止并指出具体缺项。

**仅在需要下载时**：用本人账号打开独立的 [Hub 技能市场](https://hub.verdantflare.ai/skills)，进入 [本技能详情](https://hub.verdantflare.ai/skills/{{skill_id}})，在“选择版本”中选定 `{{package_version}}`。页面自动列出安装计划。下载各项固定依赖、目标包及各自同版指南。无下载资格或版本不可用时停止，不替换成其他版本。

## 3. 本机更新

Codex 用户级安装时，将完整的 `{{skill_id}}` 文件夹复制到 `~/.agents/skills/`（Windows 为 `%USERPROFILE%\.agents\skills`），检查 `~/.agents/skills/{{skill_id}}/SKILL.md` 存在。避免多套一层目录。重新打开会话后再单独验证业务连接。

使用所选客户端的实际发现根，确认每个目录直接包含 `SKILL.md`。校验 SHA-256，拒绝越界路径和符号链接，不执行包内脚本。备份放在全部发现根之外的 `~/.vf-skill-backups/<客户端>/<技能 ID>/<UTC 时间戳>-<唯一后缀>/`；本地修改先保留。失败恢复当次备份，在客户端新会话中确认发现后才报告完成。现有 MCP 配置和凭据不属于技能文件替换范围。
