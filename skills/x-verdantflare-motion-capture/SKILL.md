---
name: x-verdantflare-motion-capture
description: 从本地单镜头视频和指定人物框提取姿态，解算连续三维动作，在兼容 K14 角色上导出 GLB 并复核腿位。也可从本地音频提取拍点，按音乐重新编排已有动作。适用于离线动捕、动作迁移和随乐编舞。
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

## 2. 建立拍点表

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

```sh
python scripts/choreograph.py plan beats.json library.json plan.json
python scripts/bake.py song.wav beats.json library.json plan.json neutral.blend preview.glb
python scripts/check_mesh.py preview.glb regions.json
```

每两拍一个短句，取第二拍的强度选动作，把发力峰值对齐该拍。优先检查支撑与倍速，再比较强度和重复次数。首拍前保持准备姿态，奇数尾拍保留收势。锁定时为 `plan` 增加 `--locks locks.json`，例如 `{"2":"轻步"}` 固定第 2 个短句，即第 3 至 4 拍。无法衔接时补足过渡短句或检查标注，不静默解除锁定。

换音频时重做分析和编排，换体型可复用同一编舞表重新导出。输出的 `target` 为起始、峰值和下段边界帧。GLB 不含声音。保留拍点表、库、编舞表、GLB 和同名 `.audit.json`，核对摘要、总帧数和根骨最大单帧位移。单独用原音轨以 30 fps 对照回放，检查峰值、腿部方向、落脚和接缝。

`regions.json` 按三角面权重最高的骨骼归类非相邻面相交，`thigh-1/thigh1` 为左右大腿区域。按帧复查，关注相交帧数和面片对数。相交告警不代表每帧都有肉眼可见穿模，零告警也不能证明动作准确。交付时区分导出成功、动作实测与人工审片，保留待审标记。
