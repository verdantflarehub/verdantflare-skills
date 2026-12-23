# 独立单镜稿转译

## 1. 预览与投送

使用 Python 和 PyYAML。独立稿按 `generation.model` 选择适配器，当前支持即梦 Seedance 2.6 与 Flash。其他模型保留已有入口。导演索引 JSON 的摘要、预检和审批约束沿用[导演逐镜索引编译](prompting.md#12-导演逐镜索引编译)。

```sh
python scripts/video_client.py compile-shot --shot Assets/S01.Shot.yaml
python scripts/video_client.py generate --shot Assets/S01.Shot.yaml --project-id PROJECT_ID --preflight-only
python scripts/video_client.py generate --shot Assets/S01.Shot.yaml --project-id PROJECT_ID --idempotency-key UNIQUE_KEY
```

第一行离线输出请求参数、提示词、素材清单和剪辑备注。已有声音总述时，逐音演奏谱、精确帧级运镜/调色曲线和拍摄坐标系说明会单列到 `edit_notes` 供后期核对，模型提示词保留动作同步的声画节奏、镜头序号与硬切边界。第二行读取同项目导入记录并预检。第三行只在已授权生成时使用，预检允许后才提交。不得与手写提示词、额外素材或冲突的生成参数混用。

## 2. 字段与映射

`generation` 提供 model、mode、size、duration、fps 与 generate_audio。size 为宽高数组，fps 用于将导演帧号转为秒。支持 t2va、i2va、fl2va 和 ref2va。i2va 只接收一张 first_frame，fl2va 按 first_frame、last_frame 排序。无音轨模式暂不支持。

`references.images/videos/audios` 每项写 asset 与 role。相对路径以 YAML 所在目录为基准。先用本技能 import 导入获授权的文件，可复用同项目同摘要的回执或回执对应的 Video Artifact ID。编译不会上传文件。素材变化时重新导入。

`director.scene` 记录场景，sound 写声音总述。beats 按时间顺序填写 time 和 action，可选 expression、vfx、sound 与 camera。每段从上一段终点开始，合计等于总时长。continuous_shot 为真时保持连续，假时明确硬切。适配器将帧段转为秒，按景别、方位、运动、表演和声音组织各拍。精确帧数和最终效果仍须对照原稿验片。
