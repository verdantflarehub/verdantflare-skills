---
name: verdantflare-internal-update
description: 发布 Hub 官方图片或视频资产，更新 VerdantFlare 的技能、应用、系统、MCP、渠道、模型或 Station 底座。应用按系统、MCP、渠道、模型运行服务分流，覆盖新应用首次打包上架、etcd 最小权限凭据签发与 Station 安装及日常升级，核对镜像、Chart、Studio 动态声明、Hub 与 Station 安装运行版本；底座覆盖 studio、station-core、station-runtime、artifact 声明式滚动更新；技能发行和模型路由计费通过对应 Hub MCP 及 Control 校验。
---

# 更新专员

受管应用升级统一见[App Update 生命周期](../../../docs/design/contracts/app-update-lifecycle.md)。 独立安装后按配套 verdantflare-design 工作区的 `docs/design/contracts/app-update-lifecycle.md` 定位。

Hub 发布业务按应用、模型、技能、官方创意资产四个流程选择下方专册。统一入口设计使用 Hub 的 `/mcp`，四项业务授权依次为 `app_publish`、`model_publish`、`skill_publish`、`asset_publish`。在目标 Hub 的「内部运营 → MCP 管理」签发 Token，按目标环境实际发现的工具执行。

## 1. 范围与边界

全局安装一次后，在任意项目通过本入口选择更新技能、更新应用、更新模型、更新系统、更新 MCP、更新渠道或更新底座。先读取目标领域的能力专册及共用工作流，再发现该领域真实 MCP 工具和 schema。Control 按对应业务权限执行更新，技能包不包含凭据。

更新应用时先按应用能力专册选择四类原子入口（含新 MCP 与新模型应用的首次打包上架与安装）；Hub 发布回执和 Station 实际安装／升级分别核验。存在运行版本漂移时先对账，正式完成必须有真实生命周期操作与功能回读。

所有运营者及其助手执行应用更新，均须遵守[发行一致性限制与完成判定](references/02.app.entrypoint.md#35-发行一致性限制与完成判定)。受管应用只经 Studio／Station 生命周期入口更新，禁止用旧 Chart 覆写镜像标签完成升级。目录、安装、Chart、运行镜像摘要及适用的控制台绑定全部核验通过后才可报告完成；关键证据未知或发现漂移时停止后续写入。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 能力         | 入口文档                                                          |
| ------------ | ----------------------------------------------------------------- |
| 更新技能     | [01.skill.entrypoint.md](references/01.skill.entrypoint.md)       |
| 更新应用     | [02.app.entrypoint.md](references/02.app.entrypoint.md)           |
| 更新模型     | [03.model.entrypoint.md](references/03.model.entrypoint.md)       |
| 更新系统     | [04.system.entrypoint.md](references/04.system.entrypoint.md)     |
| 更新MCP      | [05.mcp.entrypoint.md](references/05.mcp.entrypoint.md)           |
| 更新渠道     | [06.channel.entrypoint.md](references/06.channel.entrypoint.md)   |
| 更新模型应用 | [07.modelapp.entrypoint.md](references/07.modelapp.entrypoint.md) |
| 更新底座     | [08.platform.entrypoint.md](references/08.platform.entrypoint.md) |
| 发布资产     | [09.asset.entrypoint.md](references/09.asset.entrypoint.md)       |

应用、模型和技能的专员任务共用[更新与恢复流程](references/00.common.workflow.md)。资产按资产专册核验发布快照，底座按声明式更新流程核验。单次请求只加载涉及的能力，复合请求分别建立领域任务，逐项报告实际结果。

更新系统、更新 MCP 与更新渠道可直接进入对应专册，但仍须同时遵循 [02.app.entrypoint.md](references/02.app.entrypoint.md) 主流程；禁止用本地 `helm upgrade` 绕过 Hub/Station 升级已纳管应用。更新底座（`studio`、`station-core`、`station-runtime`、`artifact`）走受控声明式清单与滚动更新流程，不经过 Hub 应用市场。

更新应用的分类入口为[更新系统（项目、数字世界、资源、网络）](references/04.system.entrypoint.md)、[MCP 应用（含首次上架、etcd 凭据签发与日常升级）](references/05.mcp.entrypoint.md)、[渠道应用](references/06.channel.entrypoint.md)和[模型应用（含首次上架与日常升级）](references/07.modelapp.entrypoint.md)。先读应用总流程，再按类别读取对应专册。

## 3. 工具与命令

从已配置的对应 Hub 发布 MCP 运行 `tools/list`，按输入 schema 调用 `update_specialist.*`。同一枚 Token 可包含多项业务权限。共享工具按实际 schema 指定本次领域，恢复时沿用原任务。服务返回 `verified` 且业务回读符合候选才可报告该项完成。沿原领域、环境和任务 ID 恢复，不能通过旧 MCP 或 REST 直写来绕过 Control。

应用更新用 [app_update.py](scripts/app_update.py)（**纯 Python 3.11+ 标准库**，零 `kubectl` 与 kubeconfig 依赖，回归测试为 [test_app_update.py](scripts/test_app_update.py)）。写操作不带 `--apply` 时只打印请求：

```text
python -X utf8 scripts/app_update.py --env-file <项目 .env> hub-get <appId>
python -X utf8 scripts/app_update.py --env-file <项目 .env> hub-studio-policy <appId>
python -X utf8 scripts/app_update.py --env-file <项目 .env> studio-nav [appId...]
python -X utf8 scripts/app_update.py --env-file <项目 .env> studio-install <appId> --target-version <目标版本> --manifest-digest <清单摘要> --wait-candidate-seconds 60 --apply
python -X utf8 scripts/app_update.py --env-file <项目 .env> snapshot <appId> --out before.json
python -X utf8 scripts/app_update.py compare before.json after.json
```

各子命令、环境变量与判读见[更新应用的工具](references/02.app.workflow.md)。
