---
name: verdantflare-director-shortdrama
description: 统筹 VF 短剧、影视段落、创意视频与宣传片的端到端制作，维护逐场设计、参考、审核与返修。完整作品从此进入，独立剧本、导演分镜及剪辑交给对应专项。
metadata:
  version: "1.0.0"
---

# VerdantFlare 短剧

## 1. 适用范围

**仅在 VF 服务端制作。** 用户电脑只做文字编排、查回执和 Studio 在线审看。禁止下载、中转、缓存制作素材，禁止本机预演、抽帧、剪辑、混音或渲染，也不能委托其他岗位或脚本代做。按本次最终交付目标，在首次生成前、换项目或目标、恢复拍摄时核实 VF 全程可用。多镜须有服务端素材交接、剪辑、所需声轨及交片能力。缺项交回已有成果与具体缺口，禁止拆成单镜绕过。

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

**正式拍摄**　双人及以上同框、转头或抬眼、已漂移返修，任一命中必须先出正式关键帧，未过审不得投送视频。导演逐镜标明触发项，和单镜、身份审核分开会话。先定脸再审起幅与动作转折，只交单镜经门禁投送。每次投送前及上下文压缩后重读本镜条款，核对其在请求中的位置，拍后按 VF 任务号查门禁记录。

<!-- image-routing:start -->
用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。
<!-- image-routing:end -->

按当前交付进入写作、导演或制作，不要求每次加载全流程。已有项目先恢复固定身份、Look、空间、道具、声音、已批准成果及被否定引用；局部返修不解除其余约束。`x-` 是作者标记，重构与调用保留此前缀。

先读[分类与边界](references/01.base-category.md)，再按需读[工作流](references/01.base-workflow.md)、[规则](references/01.base-rules.md)和[验收](references/01.base-acceptance.md)。正确原则必须进入实际请求与产物检查，不能只写在计划里。首帧原尺寸画质和关键接触可读性分别举证；圆柱占位不能放行手掌接触，脏工作帧不能因姿态可用直接继承。

### 1.1 项目开工与专业交接

完整影视项目由本入口统筹。独立剧本委托使用 `verdantflare-crew-screenwriting`，已有文本的分镜与表演委托使用 `verdantflare-crew-directing`，已有素材或时间线的剪辑使用 `verdantflare-crew-videoedit`。按片型加载所需专业，风格用固定版本分派到写作、导演、摄影与剪辑。只改一镜时恢复同场前后接点。

快捷模式从一句话拟全片与逐场方案，自主选择工作片。专业模式先交一份逐场逐镜项目方案，由人审核方向；已有批准按材料版本、维度和用途继承。用[项目审核书](references/production/project-review.md)把图、角色与镜头、意见和处理结果放进同一个 Studio 文件。人审看到的白模、定妆和图板都要绑定到实际制作输入。每次取得素材先核实际请求，再核实际画面，最后追到时间线上具体采用的帧。

## 2. 按任务读取

- 完整制作与续作：[全流程](references/production/series-workflow-template.md)、[执行方案](references/production/execution-planning.md)
- 场次、完整对白及听者反应：[编剧](references/writing/guide.md)、[剧本包](references/writing/script-package-standard.md)
- 分镜、景别取舍与切点：[导演](references/directing/guide.md)、[场景选镜与决策卡](references/directing/shot-language.md)；空间／运镜见[白模与相机](references/production/blender-whitebox.md)
- 任意复杂动作判断与拆解：[通用动作方法](references/performance/action-analysis.md)、[表演](references/performance/performance.md)
- 身份、服装与参考：[角色一致性包](references/production/character-consistency-package.md)、[场景与关键帧](references/production/scene-keyframe-video.md)
- 制作、实际请求检查及恢复：[制作](references/production/guide.md)、[执行入口](references/production/execution-gate.md)
- 自审、局部修复与接画：[返修证据](references/performance/rework-evidence.md)、[验收](references/01.base-acceptance.md)
- 微表情／对白：[微表情](references/performance/microexpressions.md)、[对白](references/performance/dialogue.md)
- 文稿审核／广告：[审核](references/review/guide.md)、[广告](references/commercial/guide.md)
- 同步与内容分级：[同步](references/studio-sync.md)、[分级步骤](references/content-rating-step.md)、[分级规范](references/content-rating-rubric.md)
- 用户要求本机原文提取：[本机拆解](references/local-breakdown/guide.md)
- 旧名称迁移：[迁移表](references/migration.md)

## 3. 工具与依赖

文字设计可独立完成。脚本需Python 3.10+，相对于本技能目录运行：

- 分镜结构：`python3 scripts/validate_plan.py <plan.json>`。
- 正式投送沿用[执行入口](references/production/execution-gate.md)的审核条件。由 VF 校验固定分镜、原身份、逐人三视图、机位、首帧与真实请求。依赖用户电脑读图、算摘要或传输媒体的旧命令只供研发，不在正式委托执行。未接通等价校验就退回原岗。

Image／Video／Speech／Music负责真实能力、参数及媒体调用；Blender负责指定实例与空间／相机证据；Project／Artifact负责归档传输。遵循当前用户授权及限制，不增加审批，不以Token取消用户的次数、渠道或上传限制。本机拆解仅在明确要求且Ollama及模型已可用时运行，不自动下载。专项可独立安装；缺少专项时沿本包兼容入口完成其已有能力。

生成后按分级步骤调用对应域的`*.rate_content`，分级与选用／发布分别记录。
