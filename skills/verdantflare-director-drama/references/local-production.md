# 本地短剧制作库

总导演先保留创作者原话，确定本次做几集、每批给创作者看几集、哪些版本和用途要等确认。默认每集有一个最终视频步骤。总导演按项目需要招聘，以宿主真实 Session 标识绑定各岗位。临时数据库使用项目目录下的 production.sqlite3，媒体保存在同目录 objects/。本机参与者共享同一操作系统用户权限。

## 1. 开工与恢复

已安装运行环境时，直接用[本机启动入口](../scripts/run_local_production.sh)，参数为 `--workspace <项目目录> --session <当前岗位会话标识> list`；调用具体工具时将 list 换为工具名，从标准输入传 JSON。注册 stdio 服务时把 `--serve` 放在最前，并传同一工作区及对应 Session。该入口从 `VF_LOCAL_PRODUCTION_RUNTIME` 或用户数据目录下的 `verdantflare/local-production` 加载环境和 ffprobe。

宿主可为每个岗位启动本机 stdio MCP。用 Python 3.11 及以上的隔离环境安装 [运行依赖](../scripts/local-production-requirements.txt)，运行 [服务](../scripts/local_production.py)，参数为 `--workspace <项目根目录> --session <本岗位会话标识>`。支持 shell 的宿主也可用同一 Python 执行 [客户端](../scripts/local_production_client.py)，指定相同参数及工具名，从标准输入传入一个 JSON 对象。用 `list` 查看实际可用工具。工作区和会话由宿主传递，项目重新打开时复用原值。

1. 新拍短剧先用 production_draft，传已招 team、每集的场号列表 scenes、全剧物料 materials（键为物料名，kind 取 character、costume、set、props，uses 逐项列出“集号/场号”）。能复用原片的委托可直接编写剪辑与复核步骤。导演根据剧本删去无实际用途的制帧、声轨或运动步骤，并写好局部检查点。分场明确后可用 production_plan 修改未领取步骤和依赖，已进入制作的变动先退修对应版本。总导演用 production_open 原样保存 brief，原附件列入 attachments 并固定内容，以 team 对应技能名和 Session。每个 step 写 key、role、outcome、needs 及适用的 episode、scene。deliveries 将集号对应成片步骤，viewing_batches 列出观看批次。不同用途若需分别放行，拆成独立步骤。按创作者要求设置 checkpoint。若要求看过第一集才开拍后五集，明确让后续开拍步骤依赖第一集这个检查点；viewing_batches 本身只组织观看。依赖图只包含本次招聘的岗位。
2. 总导演和执行导演读取 production_state。按集委托执行导演组织各场，把当前 ready 步骤送进对应 Session，并行发送独立工作。宿主在回交、选用、反馈或任务恢复后再次读取；重开同一库先恢复 working、awaiting_director 和 awaiting_creator。持续派发到约定交付，可执行的独立分支照常继续。
3. 专员在自己的 Session 执行 production_claim，打开返回的固定文本及相对媒体，核对具体引用并用本岗位技能制作、自检。外部制作确有需要时沿已授权原子能力执行，实际任务号用 production_job 登记。恢复先核对原任务。有禁用 Studio 联动的要求时沿现有本地材料、工具制作，任何会写入 Studio 的能力须单独排期。
4. 用 production_submit 交实质内容、可定位的 qc 和工作区内的真实文件。剧本交分集分场、对白、人物目标；资产岗交相应定妆、道具或空间参考；分镜交镜号、焦段、景别、动作和时长。拍摄专员先提交基础拍摄单，表演专员基于该版细化触发与反应，拍摄再按场提交 Take、镜号及源区间、实际输入与生成模式。同场多条可分别设步骤，供剪辑查选。连续性和声音专员在相同版本标记画面和音轨位置，剪辑交实际采用的条次与区间、声音、导出及接戏状态。
5. 总导演用 production_read 打开候选，自行判定并用 production_select 写具体理由。无检查点立即放行。已设检查点由导演展示选用版本，仅在收到创作者真实回复后用 production_confirm 记录。发现问题用 production_revise 按 state 中当前 generation 指到最早出错的步骤；旧候选可读，迟到回报沿旧版本核对。再派受影响步骤，已完成的独立分支继续沿用。
6. 用 production_delivery 按集从已选导出读回并校验固定上游和媒体；由 host 在就绪批次打开导出，回收失败先定位实际缺件。按 viewing_batches 展示本批齐备的候选及其真实文件。零检查点时所有约定集均交出候选即完成本地制作，创作者正式采用另行记录。项目资料、媒体与决定均在指定工作区，Studio 归档联测按创作者后来确认的范围执行。

成片交付步骤通过 ffprobe 验证视频流和时长。若该工具未在 PATH 中，可为服务或客户端传入本机媒体工具的 `--ffprobe <路径>`。
