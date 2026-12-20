# 微表情迁移与情境练习

[返回本课入口](expression.md)

## 1. 同一个动作怎样迁移到不同的戏

### 1.1 先扬一侧嘴角，再决定是否让另一侧跟上

- **家庭短片 · 怕打扰孩子，又想让他知道有人支持**

  **可直接用的镜头提示词**　固定双人近景。孩子把算错的数字擦掉重写；母亲一侧嘴角轻轻扬起，目光仍在本子上。孩子抬眼找她，她才看回去，把笑意放开。

  **看样片时检查**　笑意放开在孩子主动求确认之后。

- **职场短剧 · 识破对方冒领功劳，暂时保密**

  **可直接用的镜头提示词**　会议桌侧面近景。听见对方报出她写的项目名，她靠镜头一侧嘴角短暂扬起；上司转头问她，她把嘴角放平，翻开署名页。

  **看样片时检查**　观众先察觉她知情，上司只看见她翻页。

- **双人喜剧 · 笑点迟一拍才到**

  **可直接用的镜头提示词**　同事讲完双关，她仍低头记。写到同音的那个字时，笔尖停住，一侧嘴角先起；同事已走出门，她终于笑出一声。

  **看样片时检查**　笑由写下那个字触发，而非跟着台词自动起笑。

- **产品演示 · 把发现展示给观众**

  **可直接用的镜头提示词**　主播低头试第二次插扣，听到清楚的咔哒声，一侧嘴角轻扬。她先移开手露出卡扣，再抬眼对镜头笑。

  **看样片时检查**　产品成功和目光回镜头的先后清楚。

### 1.2 同一场相遇，换目标就要换眼神

走廊里，前同事从对面走来。想相认：她的目光从胸牌移到他脸上，等他抬眼后才笑。想避开：她看到胸牌继续往前走，等两人擦肩才回看。想提醒他有人跟着：她先接住他的目光，短暂看向他身后，再回到他脸上等回应。三条可共用同一人物与机位，各自的视线终点和收尾独立生成。

### 1.3 将表演交给模型

把已选动作送入模型指导中的签名栏与代答示例。其中保留 H3 的完整动态稿、Stable Diffusion 的起始／转折／回落三帧，以及 Seedance 参考示范的用途。

**迁移验收。** 给没读剧本的人看两版，问「她先看到了什么」「她想让谁察觉」「哪个瞬间改变了你的理解」。若只答得出“她很复杂”，先改一个视线落点或收住的时机再试。记录实际角色、镜号、选用条目、替换内容和失败样片。新增词条均为原创候选，尚待项目验证。

## 2. 公开来源采集

- **Google 视频提示指南**

  **原词或原句**　eyes blinking slowly

  **中文动作与用途**　缓慢眨眼。加上眨眼前后注视的对象，便于控制反应的先后。

- **同上，画外地板声案例**

  **原词或原句**　widen in a flash of alarm

  **中文动作与用途**　眼睛在声响之后骤然睁大。演得更隐蔽时，可以只试上眼睑稍抬。

- **MediaPipe 面部形态名称**

  **原词或原句**　EYE_SQUINT_LEFT / EYE_SQUINT_RIGHT

  **中文动作与用途**　单侧眼睛微眯。可用来检查左右差异，生成时直接描述哪只眼、动作大小与持续时间。

- **同上**

  **原词或原句**　MOUTH_PRESS_LEFT / MOUTH_PRESS_RIGHT

  **中文动作与用途**　一侧嘴唇轻压。可配合「想插话又等对方说完」。

- **同上**

  **原词或原句**　JAW_OPEN / MOUTH_CLOSE

  **中文动作与用途**　张颌、合唇。动作先后可用来排一次欲言又止。

- **同上**

  **原词或原句**　EYE_WIDE_LEFT / EYE_WIDE_RIGHT

  **中文动作与用途**　分别描述两眼睁大的变化。用于角色表情设计与回看。

前两项是公开生成指南用语，其余是面部形态标记，作为观察词汇使用。下列中英文镜头句均为项目原创候选。[Google 视频提示指南](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/video-gen-prompt-guide) · [MediaPipe 面部形态原始定义](https://github.com/google-ai-edge/mediapipe/blob/master/mediapipe/tasks/python/vision/face_landmarker.py)

## 3. 记录词源与样片

**续收一条时填写**：来源链接及原词／公开原例或原创改写／意图与触发／面部主动作与末态／适用景别和模型版本／样片与采用理由。现有生成句均为待测。首次验证固定角色、构图和声音，比较简单情绪词与动作句，检查动作有没有抢在触发前、脸是否稳定、切到对手能否接戏。

## 4. 十六个情境的双语原例与策略变体

**选择规则。** 同一外部刺激下，分别判断角色想让谁看见、想隐瞒什么、是否愿意回应。只给一个面部主动作及明确落点，手和道具可提供语境。\*\*迁移练习：\*\*把「旧姓」换成一个工作代号，排相认、避认和警示搭档三条；静音后请观察者指出角色在看谁。原双语词条和公开词源可在上文核对。

## 5. 察觉、辨认与试探

### 5.1 意外听见旧姓

**原场演法**　听见旧姓，目光从签名栏移到对方脸上，头留在原位。

**English**　At her former surname, her eyes lift from the signature line to his face. Her head stays still.

**B**　防人认出：听到旧姓，她仍低头写字，等脚步远去才瞥向门口。

**C**　希望相认：她听到旧姓抬眼，在对方脸上停住，嘴唇分开等第二声。

### 5.2 确认来人

**原场演法**　门缝露出熟悉的围巾，她眼睛微眯；认出人时眼睑松开。

**English**　She narrows her eyes at the scarf in the doorway. Her eyelids relax as she recognizes it.

**B**　不愿碰面：认出围巾后，她收回目光，让门继续合上。

**C**　怕认错：她先看熟悉的步态，再抬眼找那颗痣，看到才笑。

### 5.3 怀疑报价

**原场演法**　她听完数字，视线仍在对方脸上；对方低头，她才看向小数点。

**English**　She holds his gaze through the price. When he looks down, her eyes drop to the decimal point.

**B**　保护卖家：听见错价，她望向柜台价签，等客人走开才朝同事挑一下眉。

**C**　准备摊牌：她锁住对方目光，把报价单移到两张脸下方，等他先低头。

### 5.4 辨别异响

**原场演法**　第二声敲击传来，上眼睑稍抬，视线停在门缝。

**English**　On the second knock, her upper lids lift slightly. Her gaze settles on the gap beneath the door.

**B**　不让同伴害怕：敲声又响，她只把目光移向门缝，嘴角仍接着同伴刚才的笑。

**C**　终于放心：敲门节奏变成熟悉的三下，她眼睑放松，张口叫出来人的名字。

## 6. 克制、掩饰与改口

### 6.1 想替人回答

**原场演法**　弟弟停顿，她双唇刚分开；听见他继续说，轻轻合唇。

**English**　Her lips part at her brother’s pause, then close softly as he resumes.

**B**　替人解围：弟弟看向她，她才张口接过那个名字。

**C**　逼他自己说：弟弟停顿，她合唇与他对视，等他自己把句尾接上。

### 6.2 压下怒气

**原场演法**　对方打断她时，她轻压一侧嘴唇。等他说完，才松开嘴角。

**English**　One side of her mouth presses tight at the interruption and releases as he finishes.

**B**　公开纠错：被打断，她眉间刚紧，等对方停下来便看住他，清楚重复原句。

**C**　先散会：她压住嘴角看向时钟，等最后一人离开才转回对手。

### 6.3 忍笑顾及旁人

**原场演法**　朋友叫出旧绰号，一侧嘴角微扬；看见旁边的客人，她收住笑意。

**English**　One corner of her mouth lifts at the nickname, then settles when she notices the guest.

**B**　拉同伴入伙：听到绰号她嘴角上扬，先去找朋友的眼睛，碰上目光才笑开。

**C**　制止玩笑：同伴笑时她也轻笑一下，看见当事人低头，笑意随即收回。

### 6.4 社交笑意退去

**原场演法**　她送客时仍微笑。门合上的轻响过后，嘴角慢慢放平。

**English**　She holds the small smile until the door clicks shut. The corners of her mouth slowly settle.

**B**　终于可以休息：送客时她嘴角仍扬着，脚步渐远，她长长呼气，眼皮沉下来。

**C**　确有留恋：门关上后笑意仍在，听到电梯响她才垂下眼睛。

## 7. 委屈、失落与含泪

### 7.1 委屈仍要说明

单练查[委屈时还想让对方听清什么](../01.emotion/08.grievance.md)。

**原场演法**　听到质疑，下唇轻抵上唇；轮到她回答时，嘴唇松开，把数字报清。

**English**　Her lower lip presses against the upper one at the question, then releases as she gives the number.

**B**　要求倾听：她抿住唇等对方说完，再抬起目光把数字说清。

**C**　不愿解释：对方追问时她刚张口又合上，把单据推到他眼下。

### 7.2 忍泪送别

**原场演法**　她看着画外右侧的孩子，眼里渐有水光，直到孩子转身才眨眼。

**English**　Moisture gathers along her lower lids. She blinks only after the child turns away.

**B**　希望被看出：孩子转身前她仍望着他，眨眼留下泪痕，等他回头。

**C**　藏住不舍：孩子望来时她低头找围巾扣，等脚步走远才抬起湿润的眼睛。

### 7.3 读到落款

**原场演法**　读到落款，她缓慢眨一次眼。再睁开时仍看着那个名字。

**English**　She blinks slowly at the signature and opens her eyes on the same name.

**B**　意外认出：她略过签名又折回，眼睛停在最后一个字，才重新读第一行。

**C**　不愿承认：读到签名她目光移向窗外；听到信纸落桌又垂眼找回署名处。

### 7.4 发现期待落空

**原场演法**　屏幕亮起，她嘴角先扬起；看清发件人后，那一点弧度消失。

**English**　A small smile begins as the screen lights up. It fades when she reads the sender’s name.

**B**　顾及旁人：认错发件人，她仍维持着浅笑，等同伴转头才熄屏。

**C**　不肯放弃：笑意收住，她回到收件列表逐行往下找，眼睛停在刷新标志上。

## 8. 亲近、安抚与松弛

### 8.1 无声回应

**原场演法**　孩子望过来，她先接住目光，再用很小的笑回应，等他自己说完。

**English**　She meets the child’s eyes, then lets a small smile form while he finishes.

**B**　给对方空间：孩子抬头，她眉眼放松，等他自己继续才点头。

**C**　确认他需要帮助：她看向孩子又看向没打开的盒扣，抬眼等孩子示意。

### 8.2 故作轻松后真正放心

**原场演法**　电话那头传来熟悉的声音，她原本咬紧的下颌松开，嘴唇自然分开。

**English**　At the familiar voice, her jaw releases and her lips fall slightly apart.

**B**　还要维持秩序：听清平安消息，她先平静地转述，电话挂断后下颌才松开。

**C**　让家人同听：听到熟悉的声音，她嘴唇轻轻分开，抬眼示意家人靠近听筒。

### 8.3 压住庆祝

**原场演法**　看到入选名单，她眼睛一亮；看向仍在找名字的同伴，笑意只停在嘴角。

**English**　Her eyes widen slightly at her name. A small smile pauses as she looks toward her friend.

**B**　庆祝给搭档看：读到名字，她在人群里找到搭档，眼神相接才露齿笑。

**C**　还需核实：她嘴角刚扬起便看回名单，核对编号后才完全笑开。

### 8.4 重逢却保持礼貌

**原场演法**　她本已礼貌地笑着；对方说出只有两人懂的称呼，笑意才延伸到眼角。

**English**　She is already smiling politely. Only at the private nickname do the outer corners of her eyes crease.

**B**　尚有戒心：听到旧称她短暂微笑，视线落到对方伸出的手，停一拍才回看。

**C**　故意划界：听见旧称，她维持礼貌笑容，用对方的全名回礼，目光转向下一位客人。
