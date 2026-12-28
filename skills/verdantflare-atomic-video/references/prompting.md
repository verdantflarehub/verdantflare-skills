# MiniMax H3 Ref2VA Prompt 编译

## 1. 先确定 Generation Unit 形态

不要把 Generation Unit 和剪辑意义上的 Shot 混为一谈。一个 4–15 秒单元只选一种形态：

- **连续单镜**：一个场景、一个主要动作链、一个连续相机行为；用 2–4 个时间 beat 描述状态变化，不写 `cut`。人物移动、复杂道具交互和连续空间动作优先使用此形态。
- **内部多镜**：最多 2–3 个 Shot，用严格递增的切点；每次切镜必须引入新的信息、空间、状态或视点。广告化蒙太奇和短对白可使用。
- **外部拆分**：换场、换装、换时间或复杂动作难以在目标单元可靠表达时，可由上层选择多个 Generation Unit。超过 10 秒本身不是拆分条件；用户明确要求 15 秒时保留该目标。

优先沿用上层明确的形态；未指定时依据目标选择并记录可逆的创作假设。只有改变用户意图、成本或关键接口的缺口才需确认；不因缺少“冻结形态”记录自动停止。用户指定连续单镜时不自行改为蒙太奇。

## 2. 使用官方六段式 Ref2VA 结构

最终传给 Ref2VA 的 Prompt 固定使用以下英文段落和顺序；对白、歌词与画面文字保留原语言：

```text
subject_definitions:
summary:
retention_analysis:
detailed_description:
overall_soundscape:
non_diegetic_music:
```

`subject_definitions` 为实际输入建立稳定标签：`<Subject 1>`、`<Picture 1>`、`<Video 1>`、`<Audio 1>`。定义可观察内容和唯一职责，不把同一张图片同时写成身份、动作和场景的万能参考。

Singularity 提交前以 `video.preflight.reference_mapping` 为编号事实：图片按列表编号；每段带声视频先占一个 Audio 编号，再出现对应 Video；独立音频接着编号。因此一段带声视频加一段独立音频时，前者音轨为 `<Audio 1>`，后者为 `<Audio 2>`。预检不修改 Prompt，MCP 不追加“approved reference”前缀。

提交 H3 Ref2VA 前运行 `python scripts/validate_h3_prompt.py request.json preflight.json`，检查六段顺序、定义与保留分析中的精确媒体标签、实际引用和预检提示是否一致。`Picture1` 等普通写法不能代替 `<Picture 1>`。此检查只证明请求按既有格式编译，不证明模型服从或人物、动作已合格；失败先修原请求并重新预检，不重新提交已在运行的任务。

`summary` 用短段落声明任务类型、目标视频和引用关系，不堆镜头细节。

`retention_analysis` 逐项写明：`fully_preserved` 表示外观、构图或源视频需完整保留；`partially_copy` 表示只复制指定音频、动作区间或环境元素；`reference` 表示用于身份、声线、服装、动作或摄影参考，但不逐帧复制。

`detailed_description` 按播放顺序写构图、人物、环境、动作、相机、光线、同步声音和引用生效点。内部切镜使用官方格式：

```text
[Shot 1] ...
[Shot 2] At 00:03.500, the camera cuts to ...
```

第一个 Shot 不写起始时间；后续切点严格递增并落在请求时长内。

`overall_soundscape` 只总结环境声、物理动作声和非语言人声。对白与歌唱写在 `detailed_description`，使用稳定说话人 ID 和 `<d>[Language] ...</d>`。`non_diegetic_music` 只描述角色听不到的配乐；无配乐时写 `N/A`。

## 3. 10 秒连续单镜模板

模板中的时间是动作 beat，不是切镜：

```text
subject_definitions:
<Subject 1> is ... in <Picture 1>.
<Picture 1> is the identity reference for <Subject 1>'s face only.
<Picture 2> is the current wardrobe and adult full-body proportion reference.
<Video 1> is the exact ten-second temporal reference for body performance and camera path.

summary:
[identity reference + wardrobe reference + temporal motion reference] The target is one uninterrupted ten-second shot ...

retention_analysis:
<Subject 1>: fully_preserved - ...
<Picture 1>: reference - face identity only.
<Picture 2>: reference - wardrobe and full-body proportions only.
<Video 1>: reference - exact action tempo, body mechanics, and camera trajectory across the full ten seconds.

detailed_description:
The target video is ...
[Shot 1] At 0.00-3.00 seconds, establish the starting composition, body state, space, visible light sources, and action onset. At 3.00-7.00 seconds, <Subject 1> completes the primary action with observable contact, weight transfer, and continuous displacement while the camera performs one named movement at a stated speed and amplitude. Foreground and background landmarks move in the specified directions with visible parallax while subject scale remains stable. At 7.00-10.00 seconds, the action causes a visible result and settles into the approved ending composition without a cut.

overall_soundscape: ...

non_diegetic_music: N/A
```

## 4. 10 秒内部多镜模板

```text
detailed_description:
[Shot 1] ... establish one state and action.
[Shot 2] At 00:03.500, the camera cuts to ... reveal new information and complete one action.
[Shot 3] At 00:07.000, the camera cuts to ... deliver the payoff and hold a clean ending state.
```

不要在十秒内塞入超过三个 Shot。每个 Shot 至少有一个可观察动作，不能只生成三张漂亮静态构图再用推近和溶解连接。

## 5. 写可审核的主体运动

按“起始状态 → 接触与重心 → 动作周期 → 空间位移 → 结束状态”写。人物走跑示例：

```text
<Subject 1> completes at least two continuous jogging stride cycles: left and right feet alternately contact and push off from the pavement, the arms swing opposite the legs, the pelvis and torso advance several meters, and the stride settles into the specified final pose.
```

驾驶和物体交互同样要写因果：手先操作，机械部件响应，主体和环境随后变化。避免只写 `dynamic`、`natural movement`、`cinematic` 或 `emotional climax`。

### 5.1 H3 表演段怎样接单

沿用导演批准的动作、说话人和原句。表演岗确定人物在做什么，工艺专家按需指出误读，单镜制作再按本次输入编排。一个动作链可以包含同时或连续的自然反应。不要把每个手势都写成独立时间点。

**先认输入。** 对照 [H3 基础指南的首帧和首尾帧例子](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/references/base-en.txt#L147-L169)。文生视频先交代谁在做什么。已有首帧就从画面上的接触关系接下去。有真实首尾帧才写清中间怎样换力、换手并到达尾态。参考模式按第 2 节核对真实引用，不能把一张普通参考图当成已锁定的尾帧。

**再写表演。** 以下为原创片段。前三例假设 H3 Ref2VA 已定义人物，末例从握住把手的首帧起。按预检和主体定义替换示意编号，不覆盖签发动作或新增对白。

- **失望，原来想请人签名。** `<Subject 1> keeps the notebook open as the guest walks past. When the guest leaves, she slides the pen back into the spine and closes the book.` 复核客人尚未走过时是否已经收本。
- **对视，双方手上都在忙。** `<Subject 1> looks up from the ledger. <Subject 2> meets her gaze while still folding the cloth. <Subject 1> looks down first.` 复核两人目光有无重合，手势能否自然延续。
- **听答，只有一人说话。** `<Subject 1> (S1) says <d>[Chinese] 先别盖章。</d> On hearing the instruction, <Subject 2> stops the stamp above the paper and looks up, silent.` 复核说话人、印章是否碰纸、听者是否跟着动嘴。
- **虚弱，开门时需要支撑。** `Her right hand is already on the handle. As the door starts to move, her left forearm finds the frame for support. She leans into it and keeps the door ajar.` 复核有无重抓把手、换边或失去支撑。

[官方参考示例 R7](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/skills/h3-prompt-writing/references/ref-en.txt#L253-L283)区分主体、说话人和声音参考。对白标记跟随实际说话人，写入 `detailed_description`。听者动作另写，无对白不造台词。指定音色不等于锁定原声时序。交接、克制、倾听等写法是表演建议，不能保证生成时点或身份。先核原速，再定位刺激前后画格。

## 6. 写可审核的相机运动

相机表达包含类型、幅度、速度和主体关系。使用明确区分的术语：

- `Zoom In / Zoom Out`：机位不动，改变焦距；
- `Push In / Pull Out`：摄影机前后位移；
- `Pan / Tilt`：机位不动，镜头水平或垂直旋转；
- `Truck / Pedestal`：摄影机水平或垂直位移；
- `Arc Shot / Tracking Shot / Static Shot / POV / Roll / Shake`。

例如：

```text
The camera tracks beside her at matched speed with small amplitude and a fixed focal length, keeping her at constant scale in the middle third of frame. Door frames and path lamps translate steadily right-to-left at different speeds with visible parallax.
```

不要在一个连续单镜里同时要求正面跟拍、变侧面、超车、环绕、越过人物和回到原位。需要这些变化时改为内部多镜或外部拆分。

### 6.1 从叙事目的编译镜头

先确定这个 Shot 要让观众看见什么变化：建立空间、揭示信息、靠近人物、保持悬念或呈现动作后果。再决定相机位置和运动；不要用焦段和运镜术语代替叙事目的。

编译时依次核对：

1. **机位与视线**：相机相对主体的前后左右、实际高度和距离；主体视线、屏幕方向及必要的前景遮挡。多镜时记录上一镜的空间关系，越轴须有可读的转向或中性过渡。
2. **景别与透视**：起幅、主体在画面中的大小、可见背景和需要保留的留白；只有焦段会改变空间感或避免变形时才指定焦段。
3. **运动与表演同步**：写清起幅、触发动作、相机路径与速度、保持不变的构图锚点、落幅和停留。相机移动须由可实现的机位或运载方式支撑；人物转身、移位和焦点转移按时间顺序描述。
4. **可行性复核**：同一时刻不能既固定机位又要求机身位移；镜头不能在给定时长内瞬间穿越实体、无因果地改变朝向，或让关键动作始终被遮挡。发现冲突时先简化运动，再按本页的 Generation Unit 形态规则拆分。

只填写能改变结果或消除歧义的参数。已冻结的故事、参考图职责、时长和画幅不因镜头优化而被悄悄改写。

## 7. 写光线而不是只写气氛

说明可见光源、方向、软硬、色温和变化。例如“screen-left window provides a soft cool key; warm ceiling practicals create a restrained rim on her hair”。`cinematic lighting` 不能替代灯位。参考图已有明确光线时，优先要求保留，不叠加互相矛盾的新光源。

## 8. 针对照片插值的退化约束

先写完整的正向动作和摄影路径，再按当前风险加入少量排除：

```text
No digital zoom, pose holding, still-photo interpolation, scale jump, recentering snap, montage, dissolve, cut, slow motion, or running in place. Do not simulate forward motion by enlarging the subject; preserve a fixed focal length and show continuous ground translation and background parallax.
```

负面词不是独立控制通道。模型反复走同一退化路径时，缩短单元、减少参考冲突、换成等长动作参考或改用内部切镜；不要无限堆叠同义否定词。

## 9. 参考素材选择

- 动作参考视频可短于目标时长，注明只参考哪些动作或节奏；全长参考是可选创作手段，不是 Ref2VA 接口门槛。不静默循环、变速或拉长素材。
- 头肩身份卡只负责脸，不能定义全身比例、裤裙、鞋或复杂动作。
- 需要锁定全身造型时优先使用全身卡；驾驶、奔跑和复杂表演可选动作视频增强约束，也可由图片与文字生成动作。缺少动作视频不自动阻止提交。
- 参考冲突时减少输入或创建新的 Generation Unit Version，不用更多参考掩盖冲突。

服装卡带有人脸时，也要与唯一身份依据并看，不能只把 purpose 写成“服装”就当作模型不会复制其中的脸。确有身份冲突且该图只负责服装时，可保留原卡，派生去掉脸部的服装参考；检查领口、袖口、衣层和鞋等必要细节未被裁掉，再绑定新摘要。已有批准素材不因此自动撤销或重生，去掉竞争脸部也不等于输出身份通过。

越障等动作反复混淆左右腿或内外方向时，先对照动作参考与目标首帧的机位、支撑脚和起态。可保留原写实首帧及身份／Look，改用与目标同侧、支撑点接近的动作参考，避免只加“左／右”否定词。按静态地标做二维对齐只证明画面对应，不等于恢复真实三维相机或验证衣物碰撞；结果仍须逐段核验越障与离开过程。一条改善样片不证明跨视角是唯一根因，也不保证后续生成。

## 10. 跨镜连续性检查

从上层批准的故事、Visual Bible 和资产版本读取当前状态，再为相邻 Shot / Generation Unit 核对以下事实；本节是 Prompt 编译与质检清单，不新增独立审核门或接口字段。

- **人物与造型**：身份参考、当前服装与配饰、发型、可见标记、手持物和角色所处位置。身份图不能替代当前造型全身图。
- **空间与光线**：入口出口、人物与道具相对位置、屏幕方向、背景地标、时间天气及主光方向。换场或换时间按上层拆分，不在一个连续单镜中隐含跳变。
- **动作因果**：上一镜结束的姿态、接触点与道具状态，必须能接上下一镜的起始状态；只在剪辑有意省略动作时使用清楚的切点。
- **技术规格**：画幅、时长、镜头编号、引用资产版本和预期声音状态保持一致。需要改变已批准状态时生成新版本并回到相应审核，不覆盖原记录。

验片时只报告画面或音频中可观察的偏差，并指出对应 Shot、证据和最小返修范围；无法从当前素材判断的事实标记为待核对。

## 11. 生成后的停止条件

第一次动态代表镜头未通过完整播放和逐秒接触表时，停止同类批量生成。核对每个动作、切点、相机路径、地面位移、背景视差、主体尺度、身份、光线和声音；不能把编码成功、首尾帧好看或高帧差当作 Prompt 已验证。

## 12. 导演逐镜索引编译

从单镜任务的上游基线取已签收 `scene_index.sha256`，从同一本审核册取 `book_sha256`。用镜号及章节确定叙事意图。逐镜文件给出 `id`、`book_sha256`、`summary`、按时序排列的 `beats`、`sound`、`music`。可用 `styles` 追加已选风格。导入行采用单镜岗位的 `key`、`artifact_id`、`sha256`。最终提示自动带入签收分镜的镜头目的、机位运镜、表演与对手反应、听点剪点以及原始有序事件。逐镜补写的动作描述与它们合并。索引内参考按实际槽位自动解释。用 `reference_notes` 按导入 key 指明每张图要取的画格、脸部或衣料分区，或补充对白音频、原片的保留范围。编译后，同一槽位同时列出签收用途和本镜补充说明。换图或删槽后须同步核对对应说明。

```sh
python3 scripts/video_client.py compile-shot --shot shot.json --scene-index shot-references.json --scene-index-sha256 DIGEST --request request-template.json --imports imports.json --preflight preflight.json > compiled-request.json
```

换镜前把仍适用的取景、局部衣层、持物和对白要求写入本镜已签收的 `reference_notes`。编译器用该说明及本镜索引重写实际参考用途。H3 先用模板预检取得标签，随后对编译输出再预检，将后一次回执随输入包交接。

请求模板取当次明确选择的 Studio 渠道、模型、原幂等键及已导入的有序引用。H3 用同一组输入先做 Studio 预检取得真实媒体编号，再把编译后的完整请求交单镜岗位冻结、重新预检并投送。需要首帧引导时在逐镜文件填写已核准写实首帧的 `first_frame_sha256`，按实际尺寸检查后置于图片首槽，请求使用 `image_guidance=first_frame`。本客户端的 H3 单首帧使用 `h3-singularity`、`mode=reference_to_video` 和唯一一张 `purpose=first_frame` 的图片，不附带音视频。已签署仅供审核的设计素材按原摘要保存在 `review_only`。多参考模板中的“写实起幅参考”是描述，不能凭此通过单首帧校验。首帧控制由 `image_guidance` 与首槽真实图片决定，编译、预检和提交必须保持同一用途与顺序。普通构图白模和光照预览始终提供空间与摄影参考。

明确选择 fal Seedance 2.0 reference-to-video 时省去 `--preflight` 编译参数，保留有序引用，编译后查询报价；输出采用 `@Image1`、`@Video1`、`@Audio1`。该模式只承载软参考。若镜头必须用首帧引导，编译会指出模式冲突。正式提交前，用 `video.preflight` 核对编译后的渠道规格和引用限制，再用 `video.budget` 对同一创建请求询价。旧任务沿原 journal 恢复。

按镜头约定在逐镜文件填写 `requires_audio_timeline: true`，保留固定原声及其时序。换渠道时沿用该文件。Seedance 参考模式会退回要求直接按原声计时的镜头及残留的 H3 专有参数。允许后期回贴原声的镜头须在交接中注明，剪辑用原声核对实际口型、动作和接点。编译器将 H3 对白标记转换为包含原语言和逐字台词的导演指令。
