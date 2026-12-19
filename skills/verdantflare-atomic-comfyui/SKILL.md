---
name: verdantflare-atomic-comfyui
description: 通过 Studio MCP 受控操作 VerdantFlare ComfyUI 交互实例与 comfyui-api 无头生产池，完成开源模型依赖齐套（model.*）、白盒故障诊断与单实例自愈（diag.* / repair.*）、画布冒烟及参数化工作流 API 提取发布与调用（api.*）。用于 ComfyUI 工作流排障、模型按需下载热加载、工作流固化发版与批量无头生产；不用于获取裸集群写或 exec 权限、引入付费模型、在线安装第三方节点或替代人工视觉终审。
---

# VerdantFlare ComfyUI 受控工作流与模型治理（verdantflare-atomic-comfyui）

## 1. 范围与边界

本技能封装 VerdantFlare ComfyUI（`comfyui-v1` 25 工具契约）从画布研发排障、开源模型规范供应到参数化 API 生产交付的标准五步闭环：在零裸集群写权限与零 `kubectl exec` 前提下，通过 Studio 单一网关完成模型目录核查与受控 CAS 拉取、白盒执行追踪与单实例自愈、沙箱冒烟，以及 `WorkflowAPISpec v1` 不可变版本发布与无头调用。

普通单次文生图或视频生成（已挂载至 `Image MCP` / `Video MCP` `本地` 渠道的现成模型）直接交由 `verdantflare-atomic-image`、`verdantflare-atomic-video` 执行；项目与不可变素材同步与 `verdantflare-atomic-project`、`verdantflare-atomic-artifact` 协作。本技能不请求集群写权限、不触碰需付费解锁的模型（`paidAccess` / `Early Access`）、不在运行时动态安装自定义节点，也不以接口跑通代替人工审美终审。

## 2. 能力清单与按任务读取

按要执行的原子能力直达对应入口；跨能力通道边界、安全红线与标准错误码见 `00.common.rules.md`：

**表 2-1 能力入口**

| 原子能力（能干什么活） | 入口文档                                                                  |
| :--------------------- | :------------------------------------------------------------------------ |
| 模型齐套               | [01.model-deps.entrypoint.md](references/01.model-deps.entrypoint.md)     |
| 诊断自愈               | [02.diag-repair.entrypoint.md](references/02.diag-repair.entrypoint.md)   |
| API 发布               | [03.workflow-api.entrypoint.md](references/03.workflow-api.entrypoint.md) |

先读目标能力的 `entrypoint.md`；仅做无头已发布 API 调用时直达 `03.workflow-api.entrypoint.md`，无需读取交互会话与实例重启细节。

跨能力公共文档：[00.common.rules.md](references/00.common.rules.md)（由各能力入口引用）。

## 3. 工具与命令

本技能全部操作经宿主已注册的 Studio MCP 连接执行，使用环境变量绑定的真实主体会话令牌，不内置绕过网关的独立直连脚本：

```text
# 1. 交互研发与受控排障入口（绑定指定实例，如 comfyuiA）
POST ${STUDIO_MCP_URL}/comfyuiA          # session.* / workflow.* / task.* / diag.* / repair.* / model.* / api.*

# 2. 无头生产调用入口（逻辑隔离执行池，不占用个人画布编辑锁）
POST ${STUDIO_MCP_URL}/comfyui-api       # api.list / api.describe / api.invoke / task.get / task.cancel / diag.execution_trace / model.list / model.status
```

执行前先通过当前连接执行 `tools/list` 核对实际已启用工具集与真实 `project_id`；完整工具调用顺序、参数契约与退避恢复策略见各能力入口与[公共规则](references/00.common.rules.md)。
