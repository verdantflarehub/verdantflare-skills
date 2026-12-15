---
name: x-verdantflare-motion-capture
description: 从有权复用的本地音频提取拍点与重音，把已解算的 K14 三维动作短句按音乐重新编排，锁定短句并在兼容角色上导出 GLB 预演，排查大腿相交等网格问题。用于离线随乐编舞、换歌重排和双体型回放。缺少解算动作时说明缺口，当前不从视频画面提取人体姿态。
---

# VF 本地随乐编舞

## 1. 核对输入

只用有权处理的本地素材和可信的角色模板。确认用户需要随乐重排。要求原样复刻时保留源动作时序，跳过编排。只提供原始视频时可分析音轨，缺失的动作解算和角色绑定须单独完成。此包无模型、素材、驻留进程或 VF Music 依赖，不自动发布和入库。

先检查 FFmpeg、Python 3.11、NumPy 和 SciPy。导出与网格复核使用独立的 `bpy` 进程，已测 Blender 4.3.0 Python 包、NumPy 1.26.4、SciPy 1.17.1。脚本会重置当前 Blender 场景，禁止在用户编辑会话里运行。以下命令从技能目录运行，各次输出选用新文件名，输入可传工作目录中的路径。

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
