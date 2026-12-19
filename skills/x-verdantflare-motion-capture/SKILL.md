---
name: x-verdantflare-motion-capture
description: 从本地单镜头视频和指定人物框提取姿态，解算连续三维动作，在兼容 K14 角色上导出 GLB 并复核腿位。可独立编排多人白模队形、朝向与错拍，或从本地音频提取拍点重新编排已有动作。适用于离线动捕、动作迁移和编舞。
---

# VF 本地动捕与随乐编舞

## 1. 核对输入

只用有权处理的本地素材和可信的角色模板。要求保留原动作时只做第 1.1 节。要求随乐重排时再做第 2 至 4 节。此包无模型、素材、驻留进程或 VF Music 依赖，不自动发布和入库。

先检查 FFmpeg、Python 3.11、NumPy 和 SciPy。导出与网格复核使用独立的 `bpy` 进程，已测 Blender 4.3.0 Python 包、NumPy 1.26.4、SciPy 1.17.1。脚本会重置当前 Blender 场景，禁止在用户编辑会话里运行。以下命令从技能目录运行，各次输出选用新文件名，输入可传工作目录中的路径。

### 1.1 单镜头动捕

多人逐人分轨。先看原片，选同一人连续可见的镜头，保留原时间戳。用无表头 CSV 标记人物框，每行依次写秒数、中心横坐标、中心纵坐标、全身高度，后三项用源视频像素。至少两行，起点包含、终点不包含。移动或交叉时补框，逐段核对身份。脚本不会自动分镜或辨别舞者。

```sh
python scripts/capture_track.py source.mov end2end.onnx boxes.csv observed.npz --fps 24
python scripts/solve_track.py observed.npz solved.npz
python scripts/export_track.py solved.npz neutral.blend take.glb
```

已确认全程至少一脚着地时，可改用 `python scripts/solve_track.py observed.npz refined.npz --grounded --refine`，再以 `python scripts/export_track.py refined.npz neutral.blend refined.glb --grounded` 导出。精修按原采样时刻约束可见关节的局部转向、脚踝与大腿间距。腾空片段使用基础解算。复核时保留旧版同一组峰值，分别查看相邻动作、遮挡和支撑脚抖动。未参与解算的画面另行复测，禁止用拟合残差代替真实三维精度。

采集需要 OpenCV、ONNX Runtime 和本地已获准的 ViTPose 模型，输入 RGB 256×192，输出前 17 张 COCO 热图为 64×48。已有关节可跳过采集。解算用 CPU PyTorch 和 SciPy。输入 NPZ 包含递增秒数 `time[N]` 和 `points[N,17,3]`，每点按像素 x、y、置信度排列。镜头明显运动时先另存校正副本，保留反变换。缺测超过 0.20 秒就拆轨。短缺测保留 `observed` 掩码。可选 `yaw[N]` 为朝向弧度，正面为零、向画面右为正，用于修复左右跳变。可选 `depth[N,17]` 为已核准左右归属的相对深度，单位为像素，朝镜头为正。`contact[N,2]` 依次为左右脚支撑标记，`head_pitch[N]` 为仰头弧度。

输出肩、肘、腕、髋、膝、踝共 12 点，依次左右，坐标向右、向上、朝镜头。尺度按模板估算。导出用独立 bpy 进程和第 3 节的中性 T 姿模板。仅确定全程有脚接地时加 `--grounded`。检查导出的鞋底、膝位、躯干和遮挡侧手臂，按原速及半速对照。单目深度和遮挡补点保留估计标志。画面投影偏差不能证明三维精度。导出帧率随输入，供第 3 节使用时选择 30 fps。

可另给 `head_roll[N]` 标记头部侧倾、`foot_yaw[N,2]` 标记左右脚朝向，均用弧度。复核节奏时保留录屏原声和原速，按同一时刻并排显示原片与导出回放，按原镜头变换投影回读关节。分开量抬脚、开肘、收臂的峰值时刻和幅度，同时记录支撑滑动。低置信度和人工修正的关节单列，保留原始轨迹。

使用 COCO WholeBody 133 点模型时，采集额外保留每手 21 个观测。解算按腕距检查左右，再用可信的掌指关节估计手部朝向。低可信时按前臂方向回退。输出 `hand_axis` 和 `hand_weight` 供复核，17 骨模板不驱动独立手指。

确认全程至少有一脚接地后，可对解算命令加 `--grounded` 估计垂直构图变化，回投到输入画面时将 `floor_shift` 加回像素纵坐标。导出命令的同名选项单独控制鞋底贴地，跳跃镜头不使用这两个选项。节奏检查同时记录极值区间和逐关节速度，区分连续停留、检测抖动和真正错拍。

移动裁切、跟拍或俯拍无法可靠确定地面时，解算可指定 `--camera-relative`。此模式禁用自动接地和鞋底穿越零点时的整体上移。导出沿用该标志，禁止同时指定支撑帧或 `--grounded`。单独保留裁切、缩放、镜头转角与时间对应表，回放时反变换。角色位移位于镜头坐标系，不能直接当作舞台走位。

精修并提供 `wholebody[N,133,3]` 时可根据脸部和鞋尖估算朝向。已复核的 `head_turn[N]`、`foot_yaw[N,2]` 和 `foot_pitch[N,2]` 用弧度表示，显式标注优先。脚部按左、右排列，俯角为正。抬腿和旋转时需复核支撑足与摆动足，检查前后排是否串人。保留局部观测时标出可见部位，缺失整条肢体不作为全身动作导出。

### 1.2 局部动作

先按剪切和人物身份拆轨。裁切或遮挡导致全身解算不可靠时，可用 `scripts/partial_track.py` 的 `solve_partial(points, depth, seconds)`。输入同一人至少三个连续样本、COCO 17 点和严格递增的原片秒数，间隔超过 0.20 秒另起一轨。此接口的 `depth` 用相对髋部的模板单位，朝镜头为正。像素深度需先换算。

`xyz` 按画面向右、向上、朝镜头排列，前 12 点对应 COCO 5 至 16，最后两点为肩中点和髋中点。用 `origin` 和 `pixels_per_unit` 回投画面，纵轴取反。缺失点为 NaN。`visible` 表示可见性，绘制或导出时只取 `edges` 为真的 `START`、`END` 配对。分离的骨段独立定位，禁止把局部骨段计入全身覆盖。

### 1.3 按原片时刻导出

在解算后的 NPZ 一并提供 `display_seconds` 和 `display_pose`，前者为严格递增的显示秒数，后者为逐帧对应的零基姿态序号。必须从首姿态顺序覆盖到末姿态，每次保持或加一。连续原片帧对应同一姿态时重复该序号。解算轴 `time` 仍按固定采样率提供。导出时相对首个显示时刻写入 GLB，原片起点单独保留。若无逐帧映射，两字段均省略。重复显示的帧不计作新增姿态。下游编排若要求固定帧率，另留等间隔版本。

若已确认某些重复帧来自录屏采样，可在导出命令末尾加 `--bridge-repeats 3 7`，让第 3、7 号零基姿态从首次显示时刻连续过渡到下一姿态。保留其余停顿和末尾时长。仅限单镜头同一角色的线性动画，先排除故意定格、切镜、道具接触和身份切换。对照原导出检查双足、交叉手臂和节拍，出现穿插则撤回对应编号。原始映射不改写。

## 2. 建立拍点表

无声排练用 `counts`。每个力度值对应两拍的第二拍，取值 0 至 1。速度每分钟 40 至 200 拍。可选 `--leads` 逐句对应动作库的 `lead` 标注，指定 `left` 或 `right` 时排除未标注的动作，`any` 不限制起动侧。拍表写入 `method=counts`，不需要音频摘要。

```sh
python scripts/choreograph.py counts grid.json --bpm 100 --accents 0.45 0.7 0.45 0.94 --leads left right left right
```

使用现有音轨时选以下方式。

```sh
python scripts/choreograph.py beats song.wav beats.json
python scripts/choreograph.py beats song.wav manual.json --bpm 100 --offset 0.25
```

两条命令按需选一。解码第一条音轨，片段限 1 至 180 秒，时间从解码起点算。自动模式测量 42–96 Hz 低频包络，只适合稳定鼓点。至少需要 5 个可辨峰值。听辨半速、倍速、弱起和切分，静音或节拍不可靠时停止自动流程。匀速可指定 40–200 BPM 和首拍秒数。变速可分段或在副本上手标。

编辑时保留原文件 `audio_sha256` 和实际时长 `seconds`。`times` 以秒计、递增、间隔至少 0.25 秒，`strength` 是等长的 0 至 1 相对强度列表。至少两拍，最后一拍早于片尾。手标时同步更新描述字段 `method` 和 `bpm`，编排采用逐拍数据。先听对拍，再生成新编舞表。

## 3. 准备动作库

`library.json` 包含 `phrases` 数组。每项填写唯一 `id`、相对库目录的 `track`、文件 `sha256`、`frames`、`entry`、`exit`、`energy`、`use`。可用 `shasum -a 256 dance.glb` 计算摘要。示例中的摘要占位须替换。

```json
{
  "phrases": [
    {
      "id": "轻步",
      "track": "dance.glb",
      "sha256": "填入文件的64位小写十六进制摘要",
      "frames": [10, 24, 39],
      "entry": "both",
      "exit": "left",
      "energy": 0.34,
      "use": "local-preview",
      "max_rate": 2.0,
      "ending": false
    }
  ]
}
```

- 只标记已核准本地预演的短句为 `local-preview`。用途标记本身不能证明授权。源 GLB 要求单一内嵌动画，按 30 fps 从第 0 帧读取，`frames` 依次为起始、发力峰值、收势帧，包含两端。
- 支撑脚为 `left`、`right` 或 `both`。动作强度介于 0 和 1。`max_rate` 限制前后两段各自的播放倍速，默认 2。`ending` 为真时仅允许放在结尾。
- 只用兼容的 17 骨架和米制中性 `.blend` 模板。骨架须已应用对象变换，单一绑定网格，无外链、骨骼约束或已有动作。骨名为 `pelvis/core/chest/neck/head` 及 `arm/fore/hand/thigh/shin/boot` 各带 `1` 和 `-1` 后缀，父子层级和静置骨轴须兼容。当前仅验证接地动作，跳跃、翻滚、任意角色和跨场位移不适用。

## 4. 编排与回放

无声排练可用 `locks.json` 指定主题回归，如 `{"1":"横扫","3":"横扫"}`。局部返修时另存同速拍表，只改需要返修的句子。例如仅改变第 2 句力度，重排时其余短句自动锁定。动作库摘要、总帧数、句数、其余句拍点与起动侧须保持一致。排练动画在相邻接缝仍有混合，需逐帧复核。

```sh
python scripts/choreograph.py plan grid.json library.json plan.json --locks locks.json
python scripts/bake.py --counts grid.json library.json plan.json neutral.blend preview.glb
python scripts/choreograph.py counts grid2.json --bpm 100 --accents 0.45 0.35 0.45 0.94 --leads left right left right
python scripts/choreograph.py plan grid2.json library.json plan2.json --revise plan.json --change 2
python scripts/bake.py --counts grid2.json library.json plan2.json neutral.blend revised.glb
```

原轨道关节纠正后，保留旧库并另存同结构的新库。若同一修订动作出现在第 1、3 句，用 `python scripts/choreograph.py sync grid.json old/library.json new/library.json plan.json synced.json --change 1 3`。工具检查实际文件摘要、所有受影响句号、来源及编排一致性，仅另存编舞表。用新库和新表重新回放并逐帧复查接缝与保护部位。修正记录可写在动作项的 `correction` 字段。仍须人工审核。

使用音轨时按下面的命令校验原始音频。两种模式均可用 `check_mesh.py` 复核。

```sh
python scripts/choreograph.py plan beats.json library.json plan.json
python scripts/bake.py song.wav beats.json library.json plan.json neutral.blend preview.glb
python scripts/check_mesh.py preview.glb regions.json
```

每两拍一个短句，取第二拍的强度选动作，把发力峰值对齐该拍。优先检查支撑与倍速，再比较强度和重复次数。首拍前保持准备姿态，奇数尾拍保留收势。锁定时为 `plan` 增加 `--locks locks.json`，例如 `{"2":"轻步"}` 固定第 2 个短句，即第 3 至 4 拍。无法衔接时补足过渡短句或检查标注，不静默解除锁定。

换音频时重做分析和编排，换体型可复用同一编舞表重新导出。输出的 `target` 为起始、峰值和下段边界帧。GLB 不含声音。保留拍点表、库、编舞表、GLB 和同名 `.audit.json`，核对摘要、总帧数和根骨最大单帧位移。单独用原音轨以 30 fps 对照回放，检查峰值、腿部方向、落脚和接缝。

`regions.json` 按三角面权重最高的骨骼归类非相邻面相交，`thigh-1/thigh1` 为左右大腿区域。按帧复查，关注相交帧数和面片对数。相交告警不代表每帧都有肉眼可见穿模，零告警也不能证明动作准确。交付时区分导出成功、动作实测与人工审片，保留待审标记。

## 5. 独立编排多人白模

已有 K14 单人动作时可直接从此处开始，无需音频。用独立的 Blender 4.3 Python 环境执行 `python scripts/ensemble.py cast.json ensemble.blend`。只输入可信、资源内嵌的 K14 单动作 GLB。编排表按顺序生成 D01、D02 等对象，路径相对编排表。

```json
[
  {"clip":"a.glb","x":-1,"y":0,"yaw":10,"delay":0,"speed":1,"lead":true},
  {"clip":"b.glb","x":1,"y":1,"yaw":-10,"delay":6,"speed":1,"lead":false}
]
```

平面坐标使用模板单位，正 X 向右，正 Y 向后。yaw 绕 Z 轴旋转，单位为度。delay 为排练时间线上的非负延迟帧数。默认每秒 24 帧，数拍工程可加 `--fps 30`。speed 为播放倍速，首尾保持，lead 为红色标记。

轮舞时保持 `speed=1`，在跟随者条目增加 `"cues":[[0,0],[60,60],[100,110],[140,150],[180,180],[319,319]]`。每对整数依次表示原动作帧和目标排练帧，均从动作条首帧 0 起算。对 30 fps、90 BPM、320 帧的排练，这会让第 100 和 140 帧的发力各晚半拍，第 180 帧回齐。首尾必须固定，各段平均倍速限定为 0.5 至 1.5 倍。工程第一帧为 1，另加个人 delay。重开后用各人的时间标记核对实际动作峰值。

单次下探可用骨点测时。准备同一帧率、起点和长度的 JSON 对象，以角色名为键。每人填从零起的组号 `group` 和按帧排列的离地高度数组 `z`，单位米。对同一只手腕检测一次连续至少三帧的低位，前后都要保留高位。缺帧、多次下探或调速超限时先复核取段和组间隔。

```bash
python scripts/choreograph.py reach wrists.json --height 0.4 --first 17 --gap 5 --release 96 cues.json
```

把输出中各角色的数组填入对应的 `cues`。示例让第零组在第 17 帧下探至 40 厘米，之后每组间隔 5 帧，全员在第 96 帧回升越过 40 厘米。需要同步回升时各人用相同的 delay。重开后复测同一骨点，并检查插值姿势的支撑和手腿接触。命令只生成时刻表。

在大纲视图选父对象改队形。选同名 Rig，在非线性动画编辑器移动或缩放动作条。进入微调模式后修改姿态关键帧，按需开启叠加显示。重开工程，核对各人的动作、支撑脚、间距、取景及首尾停顿。无声转绘参考片单独输出，保留原始轨道和可编辑工程。

按重音选动作时，用 `choreograph.fit_accent(heights, target, prominence=0.04)` 对单句候选试排。传入帧数 × 关节数的世界高度及从零起算的句内目标帧，突出度与高度同单位。返回关节列号、峰谷方向、原帧、目标帧、突出度和逐帧采样位置。默认保持峰谷前后各两帧原速，找不到可达峰谷则排除此候选。按同一采样位置对根平移插值、对骨骼旋转做球面插值，重新检查贴地及穿插。重开工程核对实际峰谷，同时对成片音轨复测。选定关节对拍不代表全身发力正确。

连续两次同向伸手可用 `python scripts/choreograph.py accents tracks.json --prominence 0.06 --first 24 --gap 6 --together 54 cues.json`。输入按角色名填写从零连续编号的组号 `group` 和等长数组 `signal`。用手腕相对头部的横向位移，伸出方向取正，突出度与位移同单位。首轮各组依次到位，第二轮归齐。仅用于前后完整、中间有回收的两次发力。把每人输出映射同步用于骨架和道具，重开实测峰值。

自动试排用 `python scripts/choreograph.py wave tracks.json --groups 3 --prominence 0.06 --first 23 --gap 6 --together 54 plans.json`。用起势站稳后的横坐标 `x` 代替 `group`，保留 `signal`。从输出 `candidates` 中选取一项的 `cues`，与手工分组采用相同回读步骤。首选按最大逐帧变速幅度、总移帧数排序。核对 `rejected` 里的排除原因。

单次抬膝接力用 `python scripts/choreograph.py wave tracks.json --groups 3 --prominence 0.075 --first 27 --gap 6 --protect 6 plans.json`。每人的 `signal` 用同一方向的两膝高度差，按信号单位调突出度。每人只接受一个完整峰值，将峰值前后各六帧一起移动。与 `--together` 二选一。用每人时间映射同步根骨和四肢，重开逐帧复核膝峰、保护段、支撑脚、穿插和两端过渡。两踝高度差须另测。多人相互支撑期间禁用独立错拍。

双手单膝撑地时可调用 `choreograph.floor_relay(tracks, threshold, first, gap, release, tolerance=...)`。每人提供从零开始的 `group`、逐帧左右成对的同侧踝髋高度差 `lift`、腕高 `wrist`、膝高 `knee` 和帧数 × 2 × 3 × 4 的单位四元数 `legs`。高度和容差使用同一角色坐标系及单位。大腿用角色空间，小腿和脚用父骨空间。输出 `side` 为输入侧索引，`cues` 为原帧与试排帧对，`leg` 仅含抬腿侧三骨。用目标帧骨盆朝向和静置骨轴还原局部旋转。拒绝双侧过线或腕和支撑膝高差超过容差的段落。须另验实际接地与滑移。

对已确认的持续支撑段，先消除镜头运动和角色缩放，再用 `choreograph.lock_floor_support(knee, arms)` 计算根位移增量与双臂绝对目标。输入为 Z 向上的支撑膝位置（帧数 × 3）和左右肩肘腕（帧数 × 2 × 3 × 3）。无共同可达落点、臂长变化或肘部方向不明时退回选段。回写时勿重复叠加根位移。另存后检查关节转角、网格离地与滑移，并保留原动作对照。

走步接力排练可用 `choreograph.stabilize_steps(shoes, clearance=..., smoothing=...)`。限持续着地且无主动滑步的区间。输入为固定比例舞台中的双鞋网格坐标（帧数 × 2 × 同编号顶点数 × 3），地面 Z 为零。按舞台单位给定近地容差，平滑系数越大越抑制急变。返回每帧根位置的 XY 增量，直接加在原位置上，无需再累加。缺少相邻帧共同近地点或明显穿地时重新选段。重开测量同一批鞋底点，分开报告平均、最差和变差次数，复核双支撑与队形间距。若要接回既定队形，另传原根轨迹 `root_xy`（帧数 × 2），同时锁定首尾位置。此时平滑系数作用于修正后的根轨迹，`drift` 控制偏离原站位的代价，默认 0.01。复核根移动峰值与穿插，必要时在危险段渐变回原走位。

走步中只动一臂时，在本地 Python 中调用 `choreograph.arm_relay(tracks, threshold, first, gap, release)`。每人提供从零分组的 `group`、定向腕肩伸幅列表 `extension` 和形状为帧数 × 3 × 4 的单位四元数 `arm`。肩用角色空间，肘腕用父骨局部空间，顺序一致。连续达到正阈值至少三帧，首尾在阈值下方。返回各人 `cues` 和 `arm`，用目标帧胸骨与静置骨轴还原肩部局部旋转，只写回该臂。限独立空手，回读验证伸幅过阈帧、下肢与原轨一致性和网格穿插。
