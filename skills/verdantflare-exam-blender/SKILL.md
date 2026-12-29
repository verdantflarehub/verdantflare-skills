---
name: verdantflare-exam-blender
description: 仅在明确点名 verdantflare-exam-blender 或要求研读 ahujasid/mcp-for-blender 的归档时使用，学习 Blender 的贴图素材、材质搭建、真实尺寸铺贴、环境光、模型导入、看图查错、预演转视频与导出，不参与日常生产。
---

# Blender 制作学习档案

## 1. 范围与边界

仅供本工作区研究 [ahujasid/mcp-for-blender](https://github.com/ahujasid/mcp-for-blender/tree/ed60f22a78d1a30e57178622092dcb6bda0fa9e6)，[许可原文](assets/source/LICENSE.txt)。各项能力来自阅读源码，尚未实跑。

日常操作 Blender 用 `verdantflare-atomic-blender`，下载素材用 `verdantflare-atomic-3dassets`。还原实拍时不得增加原片没有的物件。绑定骨骼、三维世界生成和云端渲染暂未收录。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 分组     | 原子能力       | 能干什么                           | 入口                                                              |
| -------- | -------------- | ---------------------------------- | ----------------------------------------------------------------- |
| 贴图素材 | 找贴图素材     | 按表面、尺寸和分辨率找免费贴图     | [01.texture-search](references/01.texture-search.entrypoint.md)   |
| 贴图素材 | 搭材质         | 把颜色、粗糙度、法线正确接起来     | [02.material-build](references/02.material-build.entrypoint.md)   |
| 贴图素材 | 按真实尺寸铺贴 | 算准花纹大小，不糊、不放大         | [03.texture-scale](references/03.texture-scale.entrypoint.md)     |
| 贴图素材 | 环境光         | 用全景图做天光和窗外背景           | [04.hdri-light](references/04.hdri-light.entrypoint.md)           |
| 贴图素材 | 导入模型       | 大小正确、贴图不丢                 | [05.model-import](references/05.model-import.entrypoint.md)       |
| 贴图素材 | 生成模型       | 用文字或图片做单个道具             | [06.model-generate](references/06.model-generate.entrypoint.md)   |
| 检查     | 改完看图       | 改完场景后自动出图，自己检查对错   | [07.look](references/07.look.entrypoint.md)                       |
| 检查     | 摆放查错       | 用文字列出物件尺寸、悬空和入地     | [08.placement-check](references/08.placement-check.entrypoint.md) |
| 检查     | 查节点         | 写材质脚本前查准插口和选项         | [09.node-lookup](references/09.node-lookup.entrypoint.md)         |
| 出片交付 | 预演转视频     | 把白模运镜录成短片，交给 H3 出成片 | [10.previs-video](references/10.previs-video.entrypoint.md)       |
| 出片交付 | 导出交付       | 导出给 UE5 等软件并核对有没有丢    | [11.export](references/11.export.entrypoint.md)                   |
| 出片交付 | 脚本把关       | 运行 AI 写的脚本前，先拦下危险代码 | [12.script-guard](references/12.script-guard.entrypoint.md)       |

重做一个表面的材质，依次读 01、02、03，再用 07 检查。其他能力单独读取。

## 3. 工具与命令

用文本阅读器查看随附快照。插件主文件 `addon.py` 篇幅过大，以固定提交的行号链接为准。无需安装插件、运行上游脚本或访问付费服务。
