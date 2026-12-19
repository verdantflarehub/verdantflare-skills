# 从同一套镜头设计编译提示词

先按分镜记录 summary、按播放顺序写 beats、sound、music、styles 以及 references。refs 每项给 kind（image/video/audio）、实际 artifact_id、导入字节 sha256、用途 purpose 及需要保留的内容 retain。按实际送入顺序填写。只准录入该镜所需、已在项目执行范围内的固定素材。以实时 video.capabilities 核准目标模型、mode、输入上限和成本。运行下列命令得到渠道原生文稿。

```text
python3 scripts/compile_prompt.py shot.json request.json preflight.json imports.json
```

imports.json 取实际导入记录的 artifact_id 与 sha256，项目来源修订留在制作依据中。request.json 为实际 Studio 请求草稿，含 route、model、references；preflight.json 为该请求返回的映射。在本地 H3 的六段式中绑定预检分配的媒体标签；fal Seedance 2.0 用 @Image1 等按实际数组次序重建。每次换渠道先按原图职责重组，样片只作动作或剪点参照；定妆、道具与空间继续使用母版。对新文稿执行原渠道正式预检再提交，实际请求、格式检查和引用一致性走统筹的生产检查。未知模型读取当时渠道规范编写新变体，保留还没验证的部分。用户限定本地时，外部渠道仅可在本地离线适配。

使用逐场审阅包时，shot 填写镜号 id、与实际采用审核正文一致的 book_sha256，并在每份画面参考填写包中 asset_id。编译命令追加 `--scene-index shot-references.json`，同时核对审核书派给本镜的人脸、造型、入画道具与白模取景图，以及目标渠道的实际导入字节。音轨或额外的动作参考各自登记用途和来源。此项直接绑定适用于原图传递；需要裁切或组合的素材先走统筹的来源、派生与保留维度核验，重新确认调整后的入镜版本。

绑定场次的生成使用第二版索引。导演检查每位入画角色的 front、side、back 和白模机位。编译完成后将冻结请求交统筹提交入口，由该入口对照固定索引及 Image／Video 原生导入回执再次核对实际图片槽位。
