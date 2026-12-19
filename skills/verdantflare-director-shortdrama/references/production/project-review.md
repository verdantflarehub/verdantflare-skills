# 项目制作计划与审核记录

## 1. 开工交付

项目根使用 `project.review.md`。已有明确绑定的审核书沿用其 file_id。旧项目的 review.md 也可能是局部材料。工具列出具名候选及 file_id，执行者从项目原有绑定、创建回执或用户指明的原件取 file_id，通过 --binding 续写。只有项目依据无法消歧时才询问。README.md 仅在明确绑定时使用。首页列全片场次、当前待决事项、推荐方案和用途。每场写剧情变化、出场及画外角色、人脸、定妆服装与妆发、道具归属和前后状态；各有固定版本与待确认维度。写同版白模、昼夜与固定光源、材质、俯视站位和立体机位。每镜给景别、机高、角度和实际画框、镜内起止、动作/听者反应、剪点、声音与邻镜衔接。群戏提供各关键时刻遮挡、视线、焦点转移、机位路径和实际取景。独立剪辑用既有素材及其时间线即可。

用标准 Markdown 相对路径内嵌完整 PNG 或 JPEG 并链接原图。给每个图写用途和版本。带声预演补原速可播放文件。先验证同版图确实能在原客户端读到，交付离线包时保持 MD 和附件的相对目录。表头带图也须核对窄屏与原图。人审及实际请求都引用同一版证据。

## 2. 记录与并发

用 Project 技能打开项目。首次建档准备全场计划正文；更新时取固定 revision 的原文、原 content_ref 和 Artifact 返回的 SHA-256。运行以下命令生成现有服务可接受的请求，保存后通过宿主 Project MCP 或 studio-workspace call 执行。旧文读取输入取 UTF-8 原始字节以保留人工段落和换行。

```text
python3 scripts/project_review.py open.json event.json --commit-id <稳定UUIDv7> --initial plan.md
python3 scripts/project_review.py open.json event.json --commit-id <稳定UUIDv7> --old read.json
```

open.json 使用 project.open 返回中的 project_id、revision_id、manifest。read.json 含 revision_id、file_id、content_ref、sha256、text。明确绑定其他路径时加 --binding 和原 file_id。event.json 含稳定 id、kind、scope、dimension、purpose、source、note、materials。每项材料给实际 revision_id、file_id、sha256。source 对应用户真实原话或工作片选用/落实记录。录入 human_decision 前逐项对照原始决定、用途和版本；脚本负责完整性与去重，人类意图由原始记录证明。衣层批准只对该衣层生效。换装时复核受衣层影响的镜头，其余决定沿用。

同一事件、同样内容重放无需提交。遇同 ID 异文停止覆盖，比较两份实际意见。提交结果未知查 project.commit_status；已提交按返回修订回读，准备中续查，未知保存原请求。确认修订冲突后取最新原文合并，换 commit_id 保留 event id。首次创建冲突并入已有文件。回读并核对文件身份、正文摘要和本轮涉及图片的字节摘要，之后再报告 Studio 保存成功。

## 3. 从逐场底稿出审阅包

运行 `python3 scripts/scene_book.py scene-book.json review.zip`。用完整剧本的有序场号填写 scene_order。脚本按场核出场名单和镜头，核图的身份、类型与实际字节，输出同目录可解包预览的 Markdown 与全部引用图片。图的角色可为 identity、wardrobe、prop、space、cameras、elevation、lighting、frame。材料不全时仍可在项目 Markdown 中先审已具备的维度，完整图包补齐后再送相应阶段。每场可用空 cast 或 props 明确无人或无道具。仅声音出场的人物在场次名单设 voice_only 为 true，continuity 写声音来源、声线或待定状态，各相关镜在 offscreen_cast 登记。全场名单中的每个人至少对应一个画内或画外镜段。提供机位实拍画框、长镜头各拍点画框；同机位可在多个镜头引用同一图。下列字段均取自实际项目；同一资产可被多镜共用。

- 根对象提供 title、direction、scene_order、assets 和 scenes。assets 以稳定 ID 为键，各项给 role、path、label、sha256。
- scene 提供 id、title、dramatic_change、entry、exit、lighting、sound、cast、props、floorplan、camera_plot、elevation（立面）、light_plot、space_source（含 path、sha256、purpose 的空间原件）、events（剧本事件 ID 到可见或可听变化的映射）、shots。cast 每项有 id、presence、continuity、face、look；props 每项有 asset、continuity。
- shot 提供 id、cast、purpose、board、camera、performance、edit、events（本镜应保住的剧本事件 ID）。cast、图和道具均引用本场实际身份或素材 ID。

新制作底稿设 `bind_references` 为 true。身份图与造型图通过 `character_id` 绑定到角色，机位图与侧立面通过 `space_sha256` 关联本场白模。逐镜填写画内 cast、画外参与 offscreen_cast、camera_id 与 camera_frame；实际取景图的 role 为 camera_frame，并登记同一个 camera_id 与 space_sha256。导出的审核书逐镜展示画内外角色、构图草图和白模实际取景。原有提案可继续读取；进入实拍前补齐以上绑定。

## 4. 直接同步

本机可用 studio-workspace 时，在适用同步范围内直接运行 `python3 scripts/sync_review.py PROJECT_ID event.json --journal-dir 工作记录目录`；首次建档加 `--initial plan.md`，已绑定自定义位置加 `--binding FILE_ID`。客户端继续读取原 Studio 会话。脚本核对各材料的固定修订与摘要，保存同一事件的提交请求，合并明确的基线冲突，核验服务返回版本和实际文档内容。中断恢复用原参数。未安装 CLI 时由宿主原生 Project/Artifact 工具按第 2 节执行。

已落实的意见要同步改到计划正文时，在 proposal 或 implementation 事件中提供 `plan_edit.before` 与 `plan_edit.after`，分别取该场原段落与新段落的完整行，保留段内实际换行。工具只在审核历史之前匹配唯一的原段落，在同一次提交中替换该段、登记新旧摘要并追加本轮记录。其余人工段落及旧意见按原字节保留。两端改同一段时比较最新正文，改其他段落时可沿原请求合并。基本增量同步命令不变。

在绑定参考的逐镜方案中，props 明确列出本镜入画的道具图 ID，无道具填写空列表。导出的 ZIP 附 shot-references.json，包含逐镜应使用的身份图、造型图、道具图、实际取景图及版本摘要。导演从同一包取得审核正文与引用清单，在目标渠道编译时使用。

## 5. 为实际生成准备逐镜输入

在每位会入画的角色对象上填写 `body_views`，例如 `{"front":"xu-front","side":"xu-side","back":"xu-back"}`。三份资产沿用现有 path、label 和 sha256，并填写 `role=body_view`、对应的 character_id、look_id（该身造型的资产键），以及 front、side、back 中各自的 angle。三张含头全身图须经美术核对身份、造型、侧别和比例。仅有画外音的角色沿用 voice_only。

分图默认各占一个槽位。若渠道支持单人多视图板，在角色上设 `pack_views: true`，脚本使用 Pillow 按正、侧、背顺序无缩放拼图，审核包同时保留各原图与实际拼板。按渠道实际输入分辨率检查清晰度。摄影在 shot.camera_frame 给本镜首个画框，在 camera_keyframes 按时序附加中途遮挡及终点等关键画框，均绑定同一 camera_id 和空间摘要。旧提案可继续生成审核书，欠缺的三视图会在对应镜头列出。
