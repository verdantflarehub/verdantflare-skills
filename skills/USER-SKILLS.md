# VF Center 首批用户技能清单

> 工程预览：未签名（unsigned），installable=false，public_distribution=false；十个桌面／系统环境均 not_run，不可用于正式安装。
> 固定候选：`0.2.9-integration.1`；manifest SHA-256：`65e5f6f8fd620abf279ba49439c4c1d103157fac2cb2c2413f054bb68ed5aeef`。
> 由主仓库 docs/guides/ 生成，请勿手工修改；来源和依赖见同版指南包的 guide-manifest.json。

固定发行：`0.2.9-integration.1`。安装和更新见[同版指南](Install.md)。此清单只列面向 VF 用户的 11 个稳定技能 ID，依赖以同一发行的机器清单为准。目录可见不等于已获下载授权或已完成宿主验证。

## 1. 图像与角色

- `verdantflare-image`：生成和编辑图像；B01 起步包含它及 Project、Artifact 的锁定闭包。
- `verdantflare-character-face`：建立固定角色脸部和多角度参考；所需图像／视频能力一并核对。

## 2. 视频与声音

- `verdantflare-video`：通过当前已注册能力生成、恢复和下载视频；H3 技术路由由服务实时声明，用户不配置渠道。
- `verdantflare-music`：创作歌曲、影视器乐配乐和已有音乐工程的续作。
- `verdantflare-speech`：生成对白与旁白，使用已有声线或获授权参考。
- `verdantflare-music-mv`：基于已批准歌曲组织高潮 MV 制作；不替代音乐或视频技能。

## 3. 项目与制作

- `verdantflare-project`：创建、保存及恢复创作项目与固定修订。
- `verdantflare-artifact`：受控上传、下载及校验内容版本。
- `verdantflare-reference-learning`：拆解参考资料并保存和复用分析成果。
- `x-verdantflare-short-drama`：组织编剧、导演分镜、制作与审核，实际媒体调用交给专业技能。此项仍使用 `x-` 开头的稳定 ID，没有因清单整理删除。
- `verdantflare-blender`：操作项目关联的 Blender 实例并保存场景，仍需该实例的真实业务权限。

## 4. 团队内部能力

渠道配置、供应商凭据、部署运维、内部 Agent 调度、评审治理、技能研发和目录维护都由后台／团队管理，不在本批用户发行范围。内部技能的名称前缀不能作为唯一分类依据；其他历史 `x-` 技能不能仅因前缀相同自动进入公开包。用户清单不携带后台配置入口、凭据、研发脚本或模型权重。
