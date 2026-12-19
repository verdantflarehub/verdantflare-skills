---
name: verdantflare-atomic-3dassets
description: 检索、下载与准入验真免费开源 AAA 3D 场景底包、PBR 材质与 HDRI 环境光，支持 Poly Haven / ambientCG CC0 直下、Sketchfab 免费可下载 CC0/CC-BY 检索、NVIDIA ORCA 与 SimReady OpenUSD 目录索引，以及本地 GLB/glTF 几何与米制尺度准入审计。用于“找免费 3D 底包”“找城市/车库/隧道/室内 3D 模型”“下载 CC0 PBR 贴图或 HDRI”“核验 3D 底包能否进 AAA 管线”；不碰付费模型、不执行 3D 场景重建或烘焙。
---

# 免费开源 3D 资产底包与材质获取（verdantflare-atomic-3dassets）

## 1. 范围与边界

本技能是底层 3D 资产获取与准入验真原子算子，面向 `verdantflare-crew-set`、`verdantflare-crew-props`、`verdantflare-atomic-blender` 及创作者，负责在严格不碰付费版本的前提下，定位、筛选、下载并验真可直接导入 Blender 与 World 路线 B 的高精 3D 场景底包、4K/8K PBR 材质与 HDRI 环境光。

本技能不触碰付费商城或受限早期访问资产，不绕过登录/反爬限制，不负责 3DGS 训练、Blender 场景改造或项目发布（分别归 `verdantflare-atomic-world`、`verdantflare-atomic-blender`、`verdantflare-crew-set`）。

## 2. 能力清单与按任务读取

**表 2-1 能力入口**

| 原子能力     | 入口文档                                                                      |
| :----------- | :---------------------------------------------------------------------------- |
| 底包检索     | [01.source-catalog.entrypoint.md](references/01.source-catalog.entrypoint.md) |
| 材质与光环境 | [02.fetch-pbr-hdri.entrypoint.md](references/02.fetch-pbr-hdri.entrypoint.md) |
| 底包准入验真 | [03.intake-audit.entrypoint.md](references/03.intake-audit.entrypoint.md)     |

跨能力许可白名单、格式优先级与存储约定见 [00.common.rules.md](references/00.common.rules.md)（由各能力入口引用）。

## 3. 工具与命令

主脚本 [search_3d_assets.py](scripts/search_3d_assets.py)（标准库零第三方依赖，Python 3.10+）与回归测试 [test_search_3d_assets.py](scripts/test_search_3d_assets.py)：

```text
python -X utf8 scripts/search_3d_assets.py catalog --scene urban
python -X utf8 scripts/search_3d_assets.py sketchfab --query "underground parking garage" --limit 8
python -X utf8 scripts/search_3d_assets.py polyhaven --type textures --query asphalt --download ./out --res 4k
python -X utf8 scripts/search_3d_assets.py audit ./path/to/scene.glb
```
