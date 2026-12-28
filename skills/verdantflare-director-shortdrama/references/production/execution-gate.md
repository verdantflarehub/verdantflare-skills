# 本地执行入口

## 1. 用途与边界

电影、广告、短剧等正式拍摄统一从[单镜门禁](../../../verdantflare-crew-shot/references/01.produce-shot.entrypoint.md#31-从场次委托提交或恢复)执行。按该入口填写三方独立会话、重读条款、身份和首帧证据。新任务一律使用该岗 scripts 目录下的 production_gate.py。短剧旧版只供历史检查与原记录恢复。离线检查不消耗 GPU。

## 2. 准备包

所有JSON严格解析，重复键、非有限数拒绝。包内文件均用`{"path":"相对路径","sha256":"文件字节摘要"}`引用；请求规范摘要另用`validate_reference_reuse.request_digest`，不可混用。被引用的请求、imports、audit、locks、action、camera、semantics置于packet同目录，素材可用相对路径引用，避免复制原资产。

上游`basis.json`由固定剧本／资产索引派生：`project_id`和`units`。每单元包含：

- `required_references`：沿用既有key、artifact_id、sha256、basis结构；即使packet删本地必需项，仍以此清单检查。
- `model`：必须精确匹配的route、model、quality_profile等实际字段；不为本地项目切换默认外部渠道。
- `provenance`：key到来源种类，白模代理为`blender_actor_proxy`，纯相机为`blender_camera`；种类在上游固定，代理只允许space／camera用途。
- `required_events`、`event_order`（前后事件ID对）及`final_state`：编剧／导演确认的因果和落态。
- `camera`：blend_sha256、parameters（位置／朝向／焦距／画幅等完整适用参数）、checkpoints事件名、moving布尔值。
- `review_requirements`：接画所需actors映射（每人original_identity与approved_look的文件摘要）、contact_shot和join_required。接画不能通过删人物、换身份或关闭接触检查弱化上游范围。
- `semantic_checks`：判断项到visual／sound依赖域。至少按镜头纳入身份、衣层、接触动作、空间、听者反应。存在同缺陷重复失败时加`repeat_defect`、`previous_core_sha256`，必须有方法改变判断；只改seed、标题或幂等键不算改方法。

调用者从独立上游索引传`basis_sha256`，不能临时由修改后的同一包自签代替固定依据。

具有固定导演方案的新Video单元，在上述`semantic_checks`声明`coverage_intent: visual`，按[选镜交接](../directing/shot-language.md#5-从决策进入真实请求)核对当前决策、实际首帧／提示词、对白归属及剪辑切点。证据须关联真实请求与决策卡，不把计划文本当实际画面已经成立。此项沿用现有语义机制，不修改MCP或自动裁决导演效果，也不阻止旧journal查询恢复。

`packet.json`含unit、basis_sha256和上述七份文件引用，可另带soundtrack文件引用（后期独立音轨）。实际请求内的音频／prompt变化仍影响表演，所以会使visual失效；只有独立后期音轨变化才复用未变视觉检查。

`action.json`含initial状态字典和有序events。每事件有id、requires状态字典、sets状态变化、description，可带after依赖。例：left_hand=seal时，“左手撑窗”要求left_hand=free会失败。系统不从文字自动推导物理真相；分析者须按[动作方法](../performance/action-analysis.md)写全状态和上游事件。

`camera.json`含blend_sha256、parameters、purpose=space_and_camera和checkpoints。每个检查点有outcome、具体observation、evidence文件引用；moving时另有path_reviewed=true及preview文件。预演是否真证明遮挡需助手看图／视频，程序只查绑定与覆盖。

`semantics.json`含checks字典：每项有fingerprint、outcome、reviewer、observation、evidence列表。用`load_inputs(...)[4]`取得依赖摘要，实际读图／读文后登记判断。任何输入或检查器变化都会改变摘要，不可批量把新摘要写回旧“通过”。程序不验证观察诚实，不能把填表当审片。

### 2.1 首帧画质与接触证据的范围

`image_guidance=first_frame`时强制检查`semantics.checks.input_quality`，即使旧上游遗漏该项也不能跳过。除通用fingerprint、outcome、reviewer、observation、evidence外，记录`subject_sha256`（实际第一图摘要）、`inspection_scale: native_pixels`、`source_lineage`（有摘要的真实来源文件引用）和`remaining_defects`。源图及输出对照时，暗部糊块、伪纹理、肤色斑驳与合理雨水／材质分别判断。检查失败或缺陷未空不能作为新生成首帧；不能用分辨率、码率、PNG格式、无损复制或技术测试代替原尺寸观察。

上游`preparation_requirements.contact_parts`声明当镜必须读清的部位关系，例如施力者近掌至受力者袖面、远掌至上背；不是固定要求所有镜头露出所有手指。接触镜头或要求`action_readability`的单元不得缺这份范围。`semantics.checks.contact_visibility`使用通用字段及`remaining_defects`，其`parts`按上游键逐项提供outcome、observation、region、evidence_kind与evidence文件引用。可用类型为`photographic_contact`（实际写实接触图）或`static_contact_projection`（同机位、明确接触点和遮挡的静态投影）；`cylinder_occupancy`只证明空间，不能用于接触。投影不批准人体或正式关键帧，也不要求制作人物运动动画。遮挡未验证就填unknown，不用“生成后会露出”作pass。

两项依赖当前visual指纹。画质缺陷、错误目标摘要、部位遗漏、未知或仅圆柱证据会在远端预检／create前拒绝；旧journal恢复仍优先执行。程序只能验证声明和作用范围，不能鉴定图片真的清晰或声明真的诚实，助手仍须看实际输入。不得为通过检查改标签、删除必需部位或清空真实缺陷。

## 3. 检查与提交

先运行入口`check`。错误码指向具体缺项；成功只说明记录完整，`visual_quality_verified`恒为false。

Python调用方式（从单镜岗 scripts 目录导入）：

```python
from production_gate import MCPAdapter, submit

adapter = MCPAdapter(video_client_path)  # 专业Video技能实际安装位置
result = submit(packet, basis, pinned_basis_sha256, original_journal, adapter)
```

真实适配器复用Video客户端发现目录／Schema／能力，要求video.preflight明确通过：报价型渠道使用can_submit=true；本地 h3-fasth3 和 h3-singularity 按实际协议核对status=validated、输入摘要、输出尺寸／帧数及prompt和image_guidance回显。明确can_submit=false、错误、未知或缺项均阻断。按现行协议预检排除仅用于创建的idempotency_key和title；create使用原冻结arguments，不重新拼装或改变模型参数。缺失能力则阻断，不能切外部渠道或重建请求绕过。

预检后重验文件和语义绑定，独占创建 journal。先持久化完整请求再创建任务，成功后记录任务号。请求异常时保留 `submission_unknown`，再次调用只查原记录。H3 受理回执丢失时由单镜岗按原项目和幂等键查找任务，再按任务号核对身份。未核实受理映射时保留 `reconciliation_required`，把查到的任务状态交回导演。不同生成单元使用独立 journal。不得删除记录或重新投送。

## 4. 接画

`adopt(report_path, selection_path, expected_selection_sha256)`复用`validate_visual_review`。report还须包含：

- 原origin_journal、basis文件引用、unit及request_sha256；current_review须绑定候选／请求／task_id，状态必须确为approved_video，不能自行填批准。
- playback.video与audio：kind分别为observed_video／observed_audio，coverage=complete_original_speed，candidate_sha256、outcome、reviewer、具体observation、evidence。播放器启动日志不等于观看／听审；无声片也须确认确实无异常音轨。
- image_quality：绑定candidate_sha256，记录outcome、remaining_defects、inspection_scale=native_and_delivery、reviewer、observation与evidence文件引用。画质未通过、仍有缺陷或引用另一候选时不能接画；表演改善或批准不自动清除画质失败。
- observed_events：上游每个事件对应实际frame、observation及evidence，检查顺序。动作自然度另由真实观察判断。

selection包含固定basis_sha256。入口检查上游／任务来源、选段清单摘要及并发锁，保留原清单备份后原子替换takes[unit]。失败保持清单不变。后期装配须读取该清单的候选路径及证据，完成重建验片；入口不渲染影片，不新增用户批准。

## 5. 验证与局限

`tests/test_production_gate.py`使用明确标记的离线替身验证副作用次数、故障拦截、恢复和接画。假素材不能证明真实审片或模型输出质量；真实接口能力也须当次发现。脚本无法阻止绕开入口，执行后须核对实际任务回执覆盖；已有未知任务不重复提交。


## 6. 1.0 工作片与采用区间

1.0 新场次的上游 unit 设 require_cut_decision 为 true。有最低可读时长时以 min_visible_frames 按事件编号给最少序列帧。审核报告的 cut_decision 提供 source（候选字节 SHA-256）、source_frames、source_fps、timeline_fps、in、out、speed。源区间左闭右开，所见事件起点取 observed_events 的 frame，延续到 end_frame_exclusive。单帧观察只覆盖那一帧。实测帧数与帧率由源片探测取得。

快捷模式可对已有原速声画观察的候选调用 adopt(..., purpose='workprint')，只写 working_takes，正式轨继续读取 takes。工作片和采用区间按相同的身份/材质/原速检查处理。通过全部正式选用条件后显式调用默认入口，逐镜采用 cut.decision 组装，记录序列起点并回看实际导出。旧单元继续支持原有 API。短剧单包内置剪辑专项的同版时基检查器，打包时逐字节核对。

新单元转入正式轨时，当前审核记录的 cut_approval 提供 review_document 及 events，各项用既有 path/sha256 引用已回读审核书及原始决定 JSON。每条决定必须来自人类原话，kind 为 human_decision，purpose 为 approved_video，decision 为 approved，材料含当前候选摘要。adoption 含 unit、basis_sha256、decision_sha256（用 validate_reference_reuse.request_digest 对实际 cut_decision 计算）。每条记录确认一个维度，至少覆盖 video、audio、cut，以及上游 unit.approval_dimensions 声明的其他维度。一次真实决定可涵盖多个维度，各维度记录引用同一原始决定。只批准衣层时记录该范围，继续沿工作轨推进。正式采用时逐条核对审核书原文、材料、制作依据及采用区间。原话的含义仍须由执行者对照原始意见判断。

## 7. 分镜索引进入实际提交

新影视镜头的 basis.units 条目填写 shot_id、book_sha256、scene_index（相对于 basis 文件的 path 和 sha256）及 camera.id。采用从已审包导出的第三版 shot-references.json，book_sha256 指向相应审核正文。review_requirements.actors 按镜头列入画角色，空镜写空对象。人物的 original_identity、approved_look 与分镜对应。生成单元的名字可与镜号不同。

新任务的 `imports` 沿用索引内资产键。每项实发素材写入已核验的 `artifact_id` 和 `sha256`。用 `receipt` 中相对于 packet 的路径和文件摘要锁定原件同名 JSON，保留其中的 `artifact_id`、`sha256`、`size` 三项。由单镜岗按请求项目核验固定号、摘要、大小与槽位类型，预检通过后再次查验权限。历史导入映射只用于核对旧记录。

图片必须占用真正的画面输入槽。保留原工具要求的幂等键、模型、提示词和输入顺序。先按实际模型和渠道区分图片与视频步骤。ChatGPT（Codex）出图沿用业务授权，免询价且无需费用确认。用户主动询价时说明豁免，不能认定免费。仅省略引擎不能判定豁免。其他渠道和后续视频仍需分别询价。

需要询价时，按实际工具向 `image.budget` 或 `video.budget` 提交 `tool` 与业务 `arguments`，按来源和单位分别报告消耗、未知项以及平台 `points`（未定价为 null）。已有批准覆盖该规格和次数时直接沿用，用户拒绝时停止新建任务。报价与批准记录独立保存，冻结请求、执行和重试均不携带费用上限、积分或批准参数。全套请求最多可容纳的参考数从本次渠道能力和预检取得；减少图片时先在审核包内改成可读的单人三视板。

用单镜岗的 `production_gate.py check` 预查，随后在相同参数上将命令换成 `submit-video` 或 `submit-image`，并附 `--client <对应客户端脚本> --journal <本单元记录.json>`。Image 冻结请求采用 `{"name":"image.edit","arguments":{...}}` 或 image.create 信封。已有固定版本按授权复用，新增素材通过 Artifact 查重并按需写入。Video 沿用既有 preflight 与 create。图像纯资产制备继续走图像技能，已有任务查原 journal。新视频选用时，visual_review.checks 中每人的“角色名/wardrobe”给 reference_views（正侧背源图摘要，键为 front、side、back），space 给 camera_frames（审核机位画框摘要序列），同时提交实际候选帧的观察与证据。
