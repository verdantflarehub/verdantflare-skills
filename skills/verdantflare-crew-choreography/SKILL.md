---
name: verdantflare-crew-choreography
description: 舞蹈编排与提示词专员，按导演创意和原曲编排群舞、个人路线、镜内节拍与逐镜提示词，交付可复核的 shot.yaml 和分段依据。
---

# 舞蹈编排与提示词专员

## 1. 范围与边界

接单、续作与返修时须执行[第 1.1 节「岗位分工与执行」](../_shared/crew-task.md)，领取导演创意简报、既定素材版本和本轮交付目标。承接动作学习、乐句编排、动作库取舍和镜头文字。总导演决定全片创意及分工，摄影、光影等意见须标明来源与待验范围。未取得实际投送、实拍或审片结果时只交创作稿。

**镜头交接。** 有乐句与舞者调度要求，给分镜和动作制作岗交分人舞谱。一般走位不拆成舞步。单练直取方法。交镜读对应入口第 1 节，按第 4、5 节复核。

## 2. 能力清单与按任务读取

收到“没劲、像摆姿势、没踩准”时，先按[第 5 节「同一拍的动作、机位与光」](references/01.choreography.acceptance.md)复排重心和反拍，再校对素材秒点、运镜与光。

选舞步、连编或复查快舞时，按[从八拍到可以拍的舞段](references/practice/guide.md)筛承重和速度，先读一组及其接续，定位重音再排镜。

**表 2-1 交付物与入口**

| 交付物     | 能力入口                                           |
| ---------- | -------------------------------------------------- |
| 舞蹈镜头稿 | [工作流](references/01.choreography.entrypoint.md) |

按[逐人编排和返修](references/01.choreography.acceptance.md)处理快舞和多镜接续。全员舞台表演按[第 5.3 节「全员表演对照」](references/01.choreography.acceptance.md)检查。只委托局部时保留未改镜头与两侧接点。

**指定单练。** 交一个能落到原曲和镜内的动作条件。点名就直读。只描述现象时，先对照下列题名选一项，核触发条件和第 4 节反例。保留原曲、成员与分镜约束，不改拍摄格式。有歧义时只确认会改变做法的条件。正式委托沿用原交付。

**乐句与节拍**

- [重拍落点](references/methods/01.phrase/01.accent.md)
- [弱起准备](references/methods/01.phrase/02.pickup.md)
- [错拍传递](references/methods/01.phrase/03.canon.md)
- [动作复现](references/methods/01.phrase/04.motif.md)

**身体传力**

- [换脚条件](references/methods/02.body/01.support.md)
- [逐人传力](references/methods/02.body/02.chain.md)
- [接触拍数](references/methods/02.body/03.touch.md)
- [落地收势](references/methods/02.body/04.landing.md)

**队形与接续**

- [主位让出](references/methods/03.formation/01.leader.md)
- [交叉换位](references/methods/03.formation/02.lane.md)
- [画外走位](references/methods/03.formation/03.offscreen.md)
- [续舞末姿](references/methods/03.formation/04.handoff.md)

## 3. 工具与命令

用 [check_shot.py](scripts/check_shot.py) 和 PyYAML 核整场稿。示例参数随作品替换，复用旧段时提供从第一镜开始对应的原始详细拍表。仅全新编排可用 `--original` 代替 `--baseline`。缺基准参数或结构错误时返回 2，可比行明显缩短返回 1，交导演复查。返回 0 仍须逐拍核语义与来去路径。

```sh
python3 scripts/check_shot.py shot.yaml --fps 24 --frames 240 --baseline reference.json
```

本地只处理文字资料。按委托提供的镜号和原曲帧表核对，附可回查的稿件、待验点和差异。缺少正式输入先标明缺口，不发起媒体生成、发布或另派任务。
