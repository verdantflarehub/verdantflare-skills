# Cinematic Video Master · 电影级视频创作大师

**V3.2 · Muse Video 2**　[安装与升级](INSTALL-NOTES.md) · [更新记录](CHANGELOG.md) · [MIT](LICENSE)

用一句话描述想拍的画面。技能负责选择情境、表演、光影和镜头节奏，再交给 Muse 原生视频工具。也可以只要提示词或分镜。

> 拍一段 30 秒的婚礼短片。两个人刚走出仪式厅，确定没人看见后，偷偷击了个掌。保留走廊里的笑声和脚步声。

> 20 秒竖屏，一镜到底。晨雾里的人走近渡口，先听见船桨声，再看见船。只写提示词。

## 时长怎么选

[Muse Video 2](https://dev.meta.ai/models/muse-video) 支持单段 4–30 秒。具体可用时长由当前入口决定。多个镜头可以共用一次生成。需要一镜到底时保持连续调度。超出上限才需要考虑分段、接续和剪辑。镜头切点、人物一致性和声音同步需要在成片中检查。

## 安装

下载本仓库，按[安装说明](INSTALL-NOTES.md)保留以下三个技能文件的相对路径。已有 V3.1 的用户只需更新主文件，先留好本地备份。

- [SKILL.md](SKILL.md) 负责意图、节奏、生成与交付
- [摄影、光影与视觉质感](references/visual-language.md) 处理光源、空间、人物和材质
- [导演、表演与叙事](references/directing.md) 处理动作、动机和镜头关系

V3.2 沿用 V3.1 的精简结构。无需脚本或额外依赖。旧版用户可查阅 [V2.4 快照](https://github.com/tianlaiyinge/cinematic-video-master/tree/00a870af00dc5d2138cb676df7ddba048db15b07)。

## English

Describe a scene in plain language. The skill directs performance, lighting and camera movement for native Muse video generation. Ask for a prompt or storyboard alone to skip rendering. Muse Video 2 supports 4–30 seconds per clip where available. A single generation may contain several shots. Longer films can be split at natural transitions.

Install the root SKILL.md and both files under references/ together in a folder named cinematic-video-master. Back up any existing installation outside the skill discovery path. V3.1 users with unchanged references only need the new SKILL.md. See [installation notes](INSTALL-NOTES.md).

## 原始项目来源及作者致谢 / Origin & Credits

- **底本 / Base project**：[masonmosen/muse-video-prompt-skill](https://github.com/masonmosen/muse-video-prompt-skill) — 作者 / author **Mason Mosen**，MIT 协议。
- 本技能以该项目为底本独立开发：保留其六段式提示词模板、镜头语言、多段规划与质量检查流程，删除默认台湾腔对白设置与已过时的地区限制说明，并新增上述四个专业模块。
- 衷心感谢 Mason Mosen 的开源工作。没有他的底本，就没有这个技能。
- The original project is kept intact separately and is not modified by this skill. This skill is an independent derivative built on top of it.

## 开源许可证说明 / License

- 本项目采用 **MIT License**，许可证全文见 [`LICENSE`](LICENSE)。
- `LICENSE` 为原始项目（masonmosen/muse-video-prompt-skill）的 MIT 协议原文，完整保留原作者版权声明：**Copyright (c) 2026 Mason Mosen**。
- 根据 MIT 协议要求，上述版权声明与许可声明须包含在所有副本或实质性部分中。本技能的衍生内容同样遵循 MIT 协议。
- This project is licensed under the **MIT License** — see [`LICENSE`](LICENSE). The license file is the original project's MIT license, retained verbatim with its copyright notice.
