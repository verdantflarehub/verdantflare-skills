# 安装 Cinematic Video Master V3.2

## 安装或迁移

1. 将已有版本完整备份到技能发现目录之外。保留自定义规则，避免同名技能同时生效。
2. 下载仓库 main 分支，在 Muse 可用的自定义技能目录中创建 cinematic-video-master。复制根目录的 SKILL.md 和 references 目录，保留 directing.md 及 visual-language.md 的文件名。分发副本时请保留 LICENSE。
3. 从 V2.4 迁移时使用干净目录，避免混入旧模板。标准 V3.1 只更改了 SKILL.md，若有本地修改请先对比。无需安装脚本。
4. 重新加载后查看主文件标题，确认 V3.2。GitHub 更新不会自动更新已有副本。回退时还原整份备份。

## 无渲染检查

以下各例仅要求输出方案，不生成视频。假设入口支持 4–30 秒整数时长，最后一例除外。

| 请求 | 应检查的行为 |
| --- | --- |
| 10 秒，人像回眸 | 保持 10 秒，不自动加长 |
| 20 秒，河岸一镜到底 | 连续调度，避免切镜 |
| 30 秒，同一婚礼走廊，三个镜头 | 允许一次生成，按动作自然切换 |
| 31 秒，渡口相遇 | 可拆为 16 + 15 秒，交代动作衔接 |
| 60 秒，保留原曲 | 可用两段各 30 秒硬切，核对音画时长 |
| 入口仅支持 10 秒，目标 15 秒 | 两段各 10 秒，剪辑共使用 15 秒 |

实际视频质量、声音和时长须以生成结果为准。

## Installation and rollback

Keep an offline copy of the previous folder. Put SKILL.md and references/{directing.md, visual-language.md} under cinematic-video-master in your custom skills location. Keep LICENSE with redistributed copies. Reload and check the V3.2 heading. Restore the complete backup to roll back.
