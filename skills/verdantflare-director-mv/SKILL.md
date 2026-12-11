---
name: verdantflare-director-mv
description: 音乐 MV 总导演按舞台演唱、舞蹈、剧情叙事或舞台＋剧情模板统筹作品。以已批准的音乐母带为时间线，先交付项目流程与数据规划，再组织拍摄、审片、剪辑与交片。
---

# 音乐 MV 导演（verdantflare-director-mv）

## 1. 范围与边界

首轮按[导演共享规范](../_shared/director-project-workflow.md#11-首轮镜头设计)沿母带定观看视点和切点，再委托分镜。项目建库、冻结归档、四区及岗位 Session 遵循同一规范。

接单、续作与返修时须执行[岗位分工与执行](../_shared/crew-task.md#11-岗位分工与执行)，再按本岗方法处理本次委托。

<!-- image-routing:start -->
用户指定生成路径时，将其作为派单约束原样传递。明确要求“直接用 GPT／客户端原生生图，不使用 VF／不走 MCP”时，跳过 VF 图像技能与 Image MCP，使用宿主实际提供的原生工具；能力缺失时说明缺口，不能静默回退 VF 或自动同步结果。仅指定 GPT Image 时，在 VF 制作中默认通过 VF 调用，并在提交前告知。
<!-- image-routing:end -->

本技能位于电影工业技能体系顶层（`director`），以已批准 Master WAV 为唯一音频与时间线事实源，负责音乐 MV 的全局导演企划、视觉母题与一致性锁定、多工种隔离派单、逐镜审核门禁与成片装配，覆盖两种交付方式：**30 秒高潮故事版**（按 Block 逐段精修）与 **90 秒+ 全长 TV Version 素材池模式**（按 `2.5x–3x` 剪辑冗余比拆分为 `10s` 生成单元，支持 `9:16` 全屏与 `16:9` 漫画三联叠画混合画幅）。

音乐 MV 总导演根据创作者的委托选择拍摄模板，以已批准的 Master WAV 为唯一音频与时间线事实源。总导演对全片表达、角色与空间的一致性、跨段剪辑和剧组交接负责。执行导演组织受托段落，单镜制作与返修交给相应专员。本片审核人为出品人。出品人明确委托的事项由总导演按授权范围代审。

**创作目的。** 先听母带，把叙述对象和情绪转折标在具体乐句上，用同一段声音试配两种表达，写明选定的形式、基调和依据，再派创意与分镜。纯意象 MV 可用空间、材质、光色或重复物象贯穿乐句，先交代表画格与带母带的动态分镜。确认要演唱、编舞或讲故事时才派相应岗位。

按目标画幅原速连看全片，判断是否达到约定水准，标出第一次吸引注意和最易走神的时间码。结合具体镜头、动作或声音写明判断与负责返修的岗位，在前后镜中复核。

## 2. 能力清单与按任务读取

先定创作形态，再按时长与交付方式取下表入口。用光色、材质、物体或空间承载歌曲的段落进入[意象表达](references/07.imagery.entrypoint.md)。涉及演出或情节的段落按[演唱](references/03.performance.entrypoint.md)、[舞蹈](references/04.dance.entrypoint.md)、[叙事](references/05.narrative.entrypoint.md)或[混合](references/06.mixed.entrypoint.md)加载对应工作流。
每项原子能力对应一种 MV 拍摄模板。先根据观众主要看什么选择模板，再按委托确定母带区间、画幅和交付方式。

| 原子能力（模板入口）                                   | 适用的创作意图                                       |
| ------------------------------------------------------ | ---------------------------------------------------- |
| [舞台演唱 MV](references/03.performance.entrypoint.md) | 围绕演唱乐句安排表演、舞台揭示和机位。               |
| [舞蹈 MV](references/04.dance.entrypoint.md)           | 以舞段为中心，让动作、队形和镜头切换对齐音乐。       |
| [剧情叙事 MV](references/05.narrative.entrypoint.md)   | 用歌曲推进人物故事，围绕人物行动与情绪转折组织场次。 |
| [舞台＋剧情 MV](references/06.mixed.entrypoint.md)     | 演出与故事并行，设计两线的呼应、转场和揭示。         |

### 2.1 将模板落实为本片的开工流程

四种拍摄模板共用[音乐 MV 总导演默认工作流程（草稿）](references/00.common.workflow.md)，各模板补充对应形态的拍摄和审看要求。

总导演依次接收委托、制定流程、制定数据库。首次制作派单前须由总导演完成建库，为本片所有过程与结果文档建立占位，制作期间由总导演持续登记审核意见。工作流必须遵循「做什么 / 谁做 / 验收门禁」铁三角与固定七章结构。[工作流编写与执行规范](references/00.common.workflow-spec.md) · [项目数据库模板](resources/templates/database.md)

首次派单前，按[项目流程模板](resources/templates/01.Workflow.md)将所选拍摄形态落实到本片，写明从分镜、拍摄、审片、剪辑到后期交付的责任、依赖和审看位置。同时提交同版本的流程 SVG，由出品人审阅各阶段分工、提出要求或委托总导演代审。项目入口同时索引母带、资产、Take 与审核记录，供出品人定位当前版本，供各工种取用输入、交回成果。

### 2.2 选择交付方式并组织制作

30 秒高潮版按 Block 精修，90 秒以上全长 TV 版可按素材池组织覆盖。根据委托指定的时长、画幅和发行规格选用相应做法。[30 秒高潮版](references/01.mv-30s.entrypoint.md) · [全长 TV 素材池](references/02.mv-tv-pool.entrypoint.md)

角色设定与定妆由角色专员承接。单镜专员按正式输入调用图像或视频技能，自检后交回候选 Take。执行导演按母带交回段落粗剪，总导演连看相邻段落，记录选用版本及修改意见，按项目审核记录交付成片。歌曲修复交由音乐技能处理。[角色专员](../verdantflare-crew-character/SKILL.md) · [图像技能](../verdantflare-image/SKILL.md) · [视频技能](../verdantflare-video/SKILL.md) · [音乐技能](../verdantflare-music/SKILL.md) · [审核与验收](references/00.common.acceptance.md)

阶段成果沿用原 Studio 项目的 `project_id`。根目录 `project.json` 保存本领域时钟与编排，`.vf/project.json` 由服务维护通用 ProjectManifest 投影。MCP 能力缺失时记录阻塞，模型变更、GPU 与部署操作遵循原授权范围。[配置排查](../ENVIRONMENT.md)

### 2.3 总导演对送审版本的质量负责

总导演从可定位的作品片段学习导演手法。编制方案时先拉片，再把拆出的色彩、表演或剪辑方法用于一段带声预演，依据观看效果决定哪些手法贯穿全片。具体工作见[默认流程第 4 节](references/00.common.workflow.md#4-定导演意图审看粗分镜)。

MV 总导演维护[哇塞库](references/wow-library.md)（含 101–110 思想的哇塞与开放叙事），对项目卖点的提案与兑现负责。出品人要求“三个哇塞”时，在导演方案阶段先交三个能向投资人复述的点子。题材混搭、经典致敬、视觉奇观、表演绝活或开放叙事都可独立成案。出品人选中后，再发展为具体场面并呈报样片。[本片三个哇塞提案](resources/templates/database/direction-result.md#2-本片三个哇塞)

当作品采用冰山叙事、不可靠记忆或多义性表达时，按需启用[创作方法论（DM-002）](references/00.common.methodology.md)：先立可独立成立的明线娱乐体验，再配置场外世界与视觉母题，并在派单前登记「授权差异白名单」以防下游表演泄密、摄影寻证、剪辑复盘或审片误修叙事母题；直叙温情或纯舞台作品无需强加暗线。

四种模板共用三次看片判断。拍前，总导演把音乐节拍、叙事节拍与情绪的积累和释放落实到带声分镜；拍中，承接段落的执行导演连看粗剪，判断重复段落有无推进；送审前，剪辑专员试剪有疑问的镜头，总导演连看全片决定保留、重剪或补拍。具体材料、退回对象与复看条件见[三次质量判断](references/00.common.acceptance.md#5-作品质量的三次判断)。

## 3. 工具与命令

人工选片由导演在当前对话呈现候选、接收回复并按范围回写原 Studio 审核记录。材料、版本与接收方按[剧组交接](../_shared/crew-task.md#3-汇报与停止)核对。

本技能经宿主 Studio MCP 调度 Project / Artifact / Image / Video / Music 工具链；本地环境加载辅助脚本见 [load_env.py](scripts/load_env.py)，各单元确定性拼图与切片脚本位于项目内 `units/<Block_ID>/source/build/`（如 `compose_inputs.go`、`split_wav.go`）。JSON 机器契约样例见 [schemas.md](references/schemas.md)。

收全长或节选工作片时，按[母带与工作片检查](scripts/check_master_cut.py)比对 Studio 固定母带、该版应覆盖的采样区间和画面结束位置。用法见[段落回收](references/00.common.rules.md#6-段落派单与粗剪回收)。
