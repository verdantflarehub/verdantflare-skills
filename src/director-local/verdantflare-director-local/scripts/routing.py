"""Offline, stage-local choices. Look up the shipped page, never copy example prose."""
import hashlib
import json
import re

STAGES = {"story": "story", "board": "storyboard", "frame": "camera",
          "shoot": "shot", "edit": "editing"}
# issue -> symptom, owner, consultant, candidate title, consultant title
EXECUTION = "一个镜头只写当下能发生的变化"
ISSUES = {
    "execution": (r"(?:首帧|起幅|首图).{0,16}(?:冲突|矛盾|已完成|已经|不符|不匹配)|"
                  r"动作.{0,5}(过多|太多|太满|塞满)|一镜多动作|提前开口|抢先开口|抢话|单镜执行",
                  "shot", "", "", ""),
    "drift": (r"纹理.{0,5}(漂|游移|闪)|静帧.{0,8}视频.{0,6}(变|漂)|穿帮|跳轴|手.{0,4}跳了位置",
              "continuity", "editing", "", ""),
    "identity": (r"换脸|脸漂|不像本人|身份漂移|人物.{0,4}(漂移|不一致)", "character", "", "", ""),
    "highlights": (r"高光.{0,6}(白|过曝|刺眼)|表面.{0,5}(全白|死白|过曝)|反光.{0,6}(强|白|过曝)|材质读不出",
                   "lighting", "lighting", "可读的表面变化", "材质读不出来先查光"),
    "edge": (r"(轮廓|外缘|边缘|暗部).{0,8}(消失|看不|分不|融|糊|丢)|融进.{0,4}(桌面|背景)|糊成一片|黑成一团",
             "lighting", "lighting", "黑车旁先保住哪一条边", "暗部糊成一片先判哪一层丢了"),
    "cause": (r"因果|动机不|先.{0,5}(落笔|写完).{0,6}(同意|答应)|为什么.{0,8}答应",
              "story", "dialogue", "分别写阻止的理由和答应的代价", "必要说明能否删"),
    "cut": (r"说完.{0,6}切|画内.{0,6}(说|讲)|切.{0,5}突兀|剪点|切早|切晚|正反打.{0,4}单一|怎么切正反打",
            "editing", "editing", "先后顺序与听者切点", "区分停顿和信息变化"),
    "gaze": (r"眼神|视线|看向|目光|航向", "storyboard", "camera", "把目光经过的地方画出来", ""),
    "beat": (r"反应.{0,6}(早|晚|慢)|抢戏|抢拍|演早|提前.{0,5}(反应|抬眼)",
             "acting", "acting", "台词还没轮到自己", "反应从哪一刻开始"),
    "acting": (r"低头|争取|被拒|等.{0,3}答复|改口|情绪|表演|听答",
               "acting", "acting", "把等待演给对手", "看懂表情却不明动机"),
    "space": (r"空间|站位|机位|景别|越轴|轴线|同框|构图|比例",
              "camera", "camera", "", ""),
    "move": (r"运镜|推镜|跟拍|转焦|移动镜头", "movement", "camera", "", ""),
    "light": (r"光影|逆光|光线|窗光|照明", "lighting", "lighting", "", ""),
    "dialogue": (r"台词|对白|潜台词|说教", "dialogue", "dialogue", "", ""),
    "stage": (r"配乐|节拍|舞台|音乐|舞蹈", "sound", "stage", "", ""),
    "sound": (r"声源|听不清|音效|脚步声|环境音|声音", "sound", "sound", "", ""),
    "costume": (r"服装|衣服|衣领", "costume", "", "", ""),
    "character": (r"定脸|角色设计|人物设定", "character", "", "", ""),
    "set": (r"布景|置景|场景设计", "set", "", "", ""),
    "props": (r"道具|票据", "props", "", "", ""),
    "style": (r"画风|复古|色调|风格", "style", "", "", ""),
}
DIRECTORS = {"ad": "commercial", "film": "film", "series": "drama", "episode": "episode"}


def digest(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def example_topics(lib, role):
    page = lib / "roles" / role / "scene-examples.md"
    if not page.is_file():
        return
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        match = re.match(r"^\s*(?:[-*]\s+)?\*\*(.+?)\*\*", line)
        if match and not match[1].startswith(("作品分析｜", "待验证方法。")):
            title = re.split(r"（| · |。", match[1], maxsplit=1)[0].strip()
            yield title, number, line


# Match a requested exercise, never a technique mentioned in the script.
# Titles and paths come from the same packaged indexes as find/read.
DRILLS = {
    "审片单练｜": ("crew-continuity", "drift", ("edit",)),
    "场记单练｜": ("crew-continuity", "basic", ("shoot", "edit")),
    "单镜单练｜": ("crew-shot", "execution", ("shoot",)),
    "分镜单练｜": ("crew-storyboard", "basic", ("board",)),
    "关键帧单练｜": ("crew-storyboard", "basic", ("frame",)),
    "运镜单练｜": ("crew-movement", "move", ("board", "shoot")),
    "机位单练｜": ("crew-camera", "space", ("board", "frame", "shoot")),
    "光影单练｜": ("crew-lighting", "light", ("board", "frame", "shoot")),
    "叙事单练｜": ("crew-story", "basic", ("story",)),
    "剪辑单练｜": ("crew-editing", "cut", ("edit",)),
    "角色单练｜": ("crew-character", "character", ("board", "frame")),
    "场景单练｜": ("crew-set", "set", ("board", "frame")),
    "台词单练｜": ("crew-dialogue", "dialogue", ("story", "shoot")),
    "声音单练｜": ("crew-sound", "sound", ("shoot", "edit")),
    "妆造单练｜": ("crew-costume", "costume", ("board", "frame", "shoot")),
    "道具单练｜": ("crew-props", "props", ("board", "frame", "shoot")),
    "风格单练｜": ("crew-style", "style", ("board", "frame", "shoot")),
}


# Reading defaults only. Equipment in a scene is not a request to animate a light.
LIGHTING_DRILL_ALIASES = {
    "光束灯": "光束显形", "光柱显形": "光束显形",
    "扫光": "光束扫动", "光束灯扫动": "光束扫动",
    "交叉光束": "光束排列", "光束灯排列": "光束排列",
    "激光灯": "激光造型", "激光扇面": "激光造型",
    "染色灯": "区域铺色", "染色灯铺色": "区域铺色",
    "灯光换色": "光色转换", "染色灯换色": "光色转换",
    "频闪灯": "频闪节奏", "频闪": "频闪节奏",
    "图案灯": "图案投光", "图案投射": "图案投光",
    "追光灯": "追光跟随", "追光": "追光跟随",
    "光圈收放": "光斑收放", "光斑缩放": "光斑收放",
    "切光": "切光边界", "切光灯": "切光边界",
    "跑马灯": "分区追逐", "灯带追逐": "分区追逐",
    "旋转图案": "图案运动", "流动水纹": "图案运动",
    "屏幕互动光": "同步受光", "互动光": "同步受光",
    "烛光起伏": "不规则起伏", "火光起伏": "不规则起伏",
    "黑光灯": "荧光显色", "渐变铺色": "空间渐色", "雾层受光": "雾层分离",
    "双影": "多源投影", "亮度衰减": "远近衰减", "双人分光": "多人分光",
    "伦勃朗光": "面部影型", "蝴蝶光": "面部影型", "蝶形光": "面部影型",
    "分割光": "面部影型", "环形光": "面部影型", "投影大小": "投影尺度",
    "镜头耀斑": "镜头眩光", "亮部细节": "亮部保层", "绿偏校正": "偏色校正",
    "商品保色": "显色保真", "色光饱和度": "色光浓度", "光源交接": "双路换光",
    "灯光接戏": "亮色接续", "意外频闪": "异常闪变", "移动灯源": "移动光源",
}


def named_drill(lib, stage, exercise):
    match = re.fullmatch(r"(?:请)?(?:只练习?|单练|单独练习|练习)(?:一下)?\s*([\u4e00-\u9fff]{2,16})[。？！?!]?",
                         exercise.strip())
    if match:
        for prefix, (role, issue, stages) in DRILLS.items():
            name = match[1]
            if role == "crew-lighting":
                name = LIGHTING_DRILL_ALIASES.get(name, name)
            title = prefix + name
            if stage in stages and any(t == title for t, _, _ in topics(lib, role, title)):
                return role.removeprefix("crew-"), issue, title


def drill_index(base):
    """Paths come only from the packaged role index."""
    for index in base.glob("*.entrypoint.md"):
        text = index.read_text(encoding="utf-8")
        # A long entry can delegate its index to the matching packaged category.
        category = index.with_suffix("").with_suffix(".category.md")
        if category.name in text and category.is_file():
            text += "\n" + category.read_text(encoding="utf-8")
        for label, path in re.findall(r"^- (\S+)见 methods/(\d{2}\.[a-z_]+/\d{2}\.[a-z_]+\.md)$",
                                      text, re.M):
            yield label, path


def drill_file(lib, role, title):
    base = lib / "roles" / role
    prefix, sep, name = title.partition("｜")
    if not sep or DRILLS.get(prefix + sep, (None,))[0] != role:
        return None
    matches = [path for label, path in drill_index(base) if label == name]
    if len(matches) == 1:
        page = base / "methods" / matches[0]
        if page.is_file() and re.search(r"^# " + re.escape(name) + "｜", page.read_text(encoding="utf-8"), re.M):
            return matches[0]


def topics(lib, role, wanted=None):
    """The live drill is authoritative. Keep raw example pages intact for find/read."""
    base = lib / "roles" / role
    rows = {name: (num, line) for name, num, line in example_topics(lib, role)
            if wanted is None or name == wanted}
    prefixes = [key for key, spec in DRILLS.items() if spec[0] == role]
    # An unambiguous, independently indexed drill need not have a sample yet.
    # Never guess which of two categories a missing example belongs to.
    if len(prefixes) == 1 and (wanted is None or wanted.startswith(prefixes[0])):
        for label, _ in drill_index(base):
            title = prefixes[0] + label
            if wanted is None or title == wanted:
                rows.setdefault(title, (None, None))
    for title, (num, line) in rows.items():
        if title.startswith(tuple(prefixes)):
            path = drill_file(lib, role, title)
            if path:
                body = (base / "methods" / path).read_text(encoding="utf-8")
                parts = re.findall(r"^- (触发|判断|做法|复核)：(.+)$", body, re.M)
                if [k for k, _ in parts] == ["触发", "判断", "做法", "复核"]:
                    # Camera and movement have deliberately shorter authored cues.
                    stale = role not in ("crew-camera", "crew-movement") and line and any(
                        v not in line for _, v in parts)
                    if not line or stale:
                        # Never claim this text appeared on the sample page.
                        num, line = None, "**" + title + "。** " + "".join(v for _, v in parts)
        if line:
            yield title, num, line


def affirmative(part):
    # A-not-A questions ask for a choice. Keep genuine prohibitions local.
    part = re.sub(r"要不要|需不需要|用不用", "是否", part)
    return re.sub(r"(?:不要|无需|不改|不用|没有|并非|不是|保持原|别再|别给|别推|别切|禁止推|禁止切)"
                  r"[^，,。；;？！?!\n]*", "", part)


# Resolve a concrete relationship before falling back to a single symptom.
# A consultant can be proposed while the example still belongs to the crew.
SCENE_ROUTES = {
    # issue: owner, crew example, consultant, optional consultant example
    "follow_end": ("movement", "让速度有参照，让停下有落点", "camera", ""),
    "relative_motion": ("movement", "让速度有参照，让停下有落点", "camera", "速度来自谁在动"),
    "repeated_action": ("editing", "快段后的方位", "editing", ""),
    "hand_match": ("continuity", "段名没变，手却跳了位置", "editing", ""),
    "occluded_step": ("storyboard", "回忆从动作中间进出", "", ""),
    "eye_shadow": ("lighting", "同一个光源要能陪动作走完", "lighting", "暗部糊成一片先判哪一层丢了"),
    "reflection": ("lighting", "", "lighting", "暗部糊成一片先判哪一层丢了"),
    "contact": ("shot", "把停稳或交焦写进单镜请求", "", ""),
    "texture": ("style", "画面毛躁从哪里来", "", ""),
    "interruption": ("storyboard", "对白中断手上动作", "", ""),
    "move": ("movement", "沉默时该推到多近", "camera", ""),
    "choice_cut": ("story", "说给谁听，东西先到谁手里", "", ""),
    "hold_face": ("storyboard", "一句话之后还要不要留脸", "", ""),
    "pain": ("acting", "疼痛从哪一拍露出来", "acting", "动作照常就不疼吗"),
}

# Keep the lookup title, card and affirmative terms together. No inference from facial cues.
EMOTIONS = {
    "joy": ("01.joy.md", "高兴从哪一刻开始", r"高兴|(?<!打)开心(?!果|麻花)|喜悦|欣喜"),
    "sadness": ("02.sadness.md", "悲伤怎样改变手头的事", r"悲伤|悲痛|哀伤|难过|伤心"),
    "anger": ("03.anger.md", "愤怒在哪一步划出界限", r"愤怒|恼怒|动怒|压怒|暴怒|发怒|气愤|(?<!有)(?<!充满)(?<!富有)生气(?!勃勃|盎然)"),
    "fear": ("04.fear.md", "恐惧让人给自己留哪条退路", r"恐惧|害怕|惊恐|畏惧|恐慌"),
    "surprise": ("05.surprise.md", "惊讶在哪个字后打断预判", r"惊讶|吃惊|震惊|惊愕|难以置信"),
    "disgust": ("06.disgust.md", "厌恶让哪一次附和停下来", r"厌恶|反感|嫌弃|厌憎"),
    "nervousness": ("07.nervousness.md", "紧张时多核对的是哪一步", r"紧张|忐忑|焦虑|慌乱"),
    "grievance": ("08.grievance.md", "委屈时还想让对方听清什么", r"委屈(?!你|他|她|自己|一下)|受了冤枉"),
    "disappointment": ("09.disappointment.md", "失望让哪一步准备失去用途", r"失望|失落|灰心"),
    "shame": ("10.shame.md", "羞愧时怎样重新面对见证者", r"羞愧|羞耻|惭愧|无地自容"),
    "guilt": ("11.guilt.md", "内疚时补救的手在哪里停", r"内疚|愧疚|自责"),
    "anticipation": ("12.anticipation.md", "期待为还没发生的事留哪一步", r"期待(?!值|感|已久)|期盼|盼望"),
}
BODY_STATES = {
    "fatigue": ("02.fatigue.md", "疲惫时卸力后多久再起",
                r"疲惫|疲倦|疲劳|精疲力尽|筋疲力尽|累坏了|累得|累到|累(?=了|又|$)"),
    "cold": ("03.cold.md", "寒冷时哪一处舍不得离开暖意",
             r"寒冷|受冻|冻得|冷得|冻僵|冷(?=了|又|$)"),
    "heat": ("04.heat.md", "炎热时把哪一处让给凉风",
             r"炎热|闷热|热得|热(?=了|又|$)"),
    "hunger": ("05.hunger.md", "饥饿时被打断的那一口怎样接回",
               r"饥饿|肚子饿|饿得|饿坏了|饿(?=了|又|$)"),
    "thirst": ("06.thirst.md", "口渴时哪句话先让给一口水",
               r"口渴|渴得|渴坏了|渴(?=了|又|$)"),
    "intoxication": ("07.intoxication.md", "醉酒后熟悉的动作怎样校正",
                     r"醉酒|喝醉|酒意上头|醉醺醺|醉(?=了|又|$)"),
    "drowsiness": ("08.drowsiness.md", "困倦时从哪里找回漏掉的进度",
                   r"困倦|犯困|打瞌睡|昏昏欲睡|困得|困(?=了|又|$)"),
    "breathlessness": ("09.breathlessness.md", "呼吸急促在哪个词后换气",
                       r"呼吸(?:变得|很|有些)?急促|气喘吁吁|气促|喘着粗气|喘得|上气不接下气"),
    "dizziness": ("10.dizziness.md", "眩晕时先找哪个固定参照",
                  r"眩晕|(?<!镜)头晕(?:目眩)?|发晕|天旋地转"),
    "weakness": ("11.weakness.md", "虚弱时哪一步要借力",
                 r"(?:身体)?虚弱|体力不支|力气不足|没力气|(?:全身|浑身|四肢|手脚|双腿|两腿|身体)(?:乏力|无力|没劲|使不上劲)"),
    "nausea": ("12.nausea.md", "反胃打断哪一步",
               r"生理(?:性|上的?)?恶心|胃里(?:一阵|有点)?(?:翻腾|翻涌|恶心)|犯恶心|反胃|恶心想吐|想吐(?!槽|露|出|气|一口)"),
}
# A named rehearsal can target an observable action without specifying an emotion.
# Do not infer a rehearsal request from actions already present in a shot.
TECHNIQUES = {
    "smile": ("03.expression/01.smile.md", "笑容从哪一刻给到对方",
              r"礼貌笑|职业笑|微笑|大笑|苦笑|冷笑|笑容|(?<!忍)(?<!不)(?<!玩)笑(?!声|话|点|场|料|脸|容图)"),
    "cry": ("03.expression/02.cry.md", "哭到哪一步仍能接着办事",
            r"哭戏|含泪|落泪|流泪|啜泣|痛哭|哭泣|(?<!忍)(?<!不)哭(?!声|腔|戏海报)"),
    "brows": ("03.expression/03.brows.md", "眉峰在哪个字后改变",
              r"眉眼变化|眉间收紧|皱眉|挑眉|抬眉|眉头紧锁"),
    "lips": ("03.expression/04.lips.md", "嘴唇要开口时怎样收回",
             r"嘴部变化|唇部变化|抿[嘴唇]|咬唇|嘴角[颤抖]动|合唇"),
    "jaw": ("03.expression/05.jaw.md", "下颌何时松开",
            r"面部紧张|下颌(?:绷紧|收紧|放松)|咬紧牙关|松开下颌"),
    "restraint": ("03.expression/06.restraint.md", "表情露到哪一步被收住",
                  r"表情克制|克制表情|收住(?:表情|笑意)|忍(?:住)?(?:不[笑哭]|[笑泪])|憋笑"),
    "fixation": ("04.gaze/01.fixation.md", "目标已经停住还要看多久",
                 r"凝视|持续注视|盯视|盯住"),
    "gaze_shift": ("04.gaze/02.gaze_shift.md", "哪条线索使目光换了目标",
                   r"视线转移|转移视线|目光转移|转移目光|抬眼|垂眼|侧目|回望"),
    "aversion": ("04.gaze/03.aversion.md", "哪一次目光本可相接却让开",
                 r"(?:视线|眼神|目光)回避|回避(?:视线|目光|眼神|对视)|避开(?:视线|目光|眼神|对视)|眼神躲闪|不敢直视"),
    "search": ("04.gaze/04.search.md", "没找到时目光再往哪里找",
               r"目光搜索|搜索目光|眼神搜索|扫视|用眼睛找[人物]"),
    "blank_gaze": ("04.gaze/05.blank_gaze.md", "失神时哪一次没有跟上",
                   r"失神|发呆|目光放空|走神|回神"),
    "eye_contact": ("04.gaze/06.eye_contact.md", "两道目光何时真正接上",
                    r"对视|四目相接|目光相接|眼神接触|眼神交流"),
    "standing": ("05.movement/01.standing.md", "站定后哪只脚还留着去意",
                 r"站姿|站立姿态|站着的姿势|站立"),
    "sitting": ("05.movement/02.sitting.md", "坐下后身体交给椅子多少",
                r"坐姿|端坐|瘫坐|坐着的姿势|坐在椅沿"),
    "walk": ("05.movement/03.walk.md", "走到哪里脚步该有变化",
             r"行走|走路|步幅|步频|快走|缓行|走姿"),
    "balance": ("05.movement/04.balance.md", "重心在哪一拍交给新支点",
                r"重心变化|重心转移|转移重心|换重心|起身|换支撑脚"),
    "hands": ("05.movement/05.hands.md", "手指哪一刻才真正松开",
              r"手部动作|手指动作|握紧|松手|撤手|伸手|收手"),
    "load": ("05.movement/06.load.md", "重量或阻力何时换了去处",
             r"物体受力|道具受力|物件受力|托举|承重|推拉阻力|提重物|重量交接"),
    "speech_rate": ("06.dialogue/01.speech_rate.md", "哪一段话需要赶哪一段要听清",
                    r"语速|说话速度|加快语速|放慢语速|说[快慢]一?点"),
    "pause": ("06.dialogue/02.pause.md", "话在哪儿悬住又凭什么接回",
              r"停顿|欲言又止|停连"),
    "stress": ("06.dialogue/03.stress.md", "同一句话到底在纠正哪一处",
               r"重音|重读|逻辑重音"),
    "volume": ("06.dialogue/04.volume.md", "这句话要送到哪个人耳边",
               r"音量控制|控制音量|说话音量|轻声说话|耳语|喊话"),
    "listening": ("06.dialogue/05.listening.md", "听到哪个词才有理由改变",
                  r"倾听反应|听者反应|聆听反应|倾听|听完再反应"),
    "turn_taking": ("06.dialogue/06.turn_taking.md", "说话的机会在哪一拍换了人",
                    r"话轮控制|话轮交替|接话|抢话|插话|让话|打断对方"),
}
ACTING_EXERCISES = {**EMOTIONS, **BODY_STATES, **TECHNIQUES}
TECHNIQUE_TERMS = re.compile("|".join(
    f"(?P<{key}>{terms})" for key, (_, _, terms) in TECHNIQUES.items()
))
ACTING_TERMS = re.compile("|".join(
    f"(?P<{key}>{terms})" for key, (_, _, terms) in {**EMOTIONS, **BODY_STATES}.items()
))
EMOTION_CONSULTS = {"joy": "笑了就一定高兴吗", "sadness": "停顿就能说明悲伤吗"}
SCENE_ROUTES.update({
    key: ("acting", title, "acting", EMOTION_CONSULTS.get(key, ""))
    for key, (_, title, _) in ACTING_EXERCISES.items()
})
ACTING_CARDS = {
    SCENE_ROUTES["pain"][1]: "02.physiology/01.pain.md",
    **{title: "01.emotion/" + name for name, title, _ in EMOTIONS.values()},
    **{title: "02.physiology/" + name for name, title, _ in BODY_STATES.values()},
    **{title: name for name, title, _ in TECHNIQUES.values()},
}

# The action is the setting for this symptom, not a second request to design a walk.
PAINFUL_STEP = re.compile(r"(?:走路|走[一两几]步|迈步|落脚)(?:时|的时候)?(?:就|很|特别|有点|会|也|又)?"
                          r"(?:疼痛|[疼痛](?!快|心|爱|惜|恨|苦))")
GAZE_ONLY = r"(?:只|单独|仅)(?:练习|练|改|调整)(?:一下)?(?:她的|他的|人物的)?眼神"
GAZE_INSTRUCTION = re.compile(
    rf"(?:{GAZE_ONLY}(?:[，,：:]\s*(?:改为|改成)?|为)|眼神(?:改为|改成|调整为))"
    r"([^，,。；;？！?!\n]+)")


def pain_question(text):
    # Require a physical cue or an explicit rehearsal request, not just a gesture.
    site = r"(?:手(?:指|腕)?|腕子?|肩[膀上部]?|膝盖?|肋(?:骨|部)?|腿|脚|腰|背部?|腹部?|伤口|旧伤|用力)"
    change = r"(?:一动就|一阵阵?|隐隐(?:作)?|突然一?|忽然一?|一直(?:在|很)?|持续|还在?|开始|就|又|很|发|一)?"
    cue = rf"忍(?:着)?(?:伤痛|[痛疼])|疼痛|剧痛|(?<![心悲伤沉哀])[疼痛](?:得|出声)|{site}{change}[疼痛]"
    if re.fullmatch(r"(?:练习|演出|排演|练|演)?[疼痛][。？！?]?", text.strip()):
        return True
    for clause in re.split(r"[，,。；;？！?!\n]", text):
        clause = re.sub(r"忍痛割爱|(?:毫无|无|不再有|未感到|并无)(?:疼痛|剧痛)|(?:不再|不必|别|无须|停止).{0,4}(?:忍痛|忍疼|疼痛|剧痛)", "", clause)
        for match in re.finditer(cue, clause):
            if re.search(r"(?:毫无|并无|无|不再|不再感到|不觉|没再|假装|装作|装出)$", clause[:match.start()]):
                continue
            if not re.match(r"(?:已经|已|完全)?(?:消失|消退|好了)", clause[match.end():]):
                return True
    return False


def acting_context(text):
    """Keep the requested change separate from unchanged staging and dialogue."""
    # Restrict these rewrites to a local acting question. Never alter the shot or locks.
    # 没有 negates most symptoms, but 没有力气 describes a positive lack of strength.
    # 分别练 asks for separate exercises; its last two characters are not a veto.
    text = text.replace("没有力气", "没力气").replace("分别练", "分开练")
    # A category can introduce a specific request, e.g. 只调整眼神，改为对视.
    def gaze_detail(match):
        detail = match[1]
        if any(TECHNIQUES[key][0].startswith("04.gaze/") for key in technique_questions(detail, True)):
            return "只练" + detail
        return match[0]
    text = GAZE_INSTRUCTION.sub(gaze_detail, text)
    text = re.sub(r"受了?伤(?:了|后)?[，,]?(?:很|特别|有点)疼(?!爱|惜)", "疼痛", text)
    item = r"(?:机位|镜头|景别|构图|站位|轴线|运镜|原?台词|对白|配乐|音乐|光线|服装)"
    fixed = rf"{item}(?:[、和与及]{item})*"
    keep = (rf"{fixed}(?:都|也)?(?:保持)?(?:原样|不变|不动|一字不改|不改|固定|照旧)"
            rf"|(?:固定|锁定|保留|(?:别|不能|不得|不要|不许)(?:改动?|动|换)){fixed}")
    text = re.sub(rf"(?:{keep})(?=$|[，,。；;！!\n]|但|只练)", "", text)
    text = re.sub(r"(?:只改|只练)表演(?=$|[，,。；;？！?!\n])", "", text)
    if re.search(r"只练|单独练|仅练", text):
        text = re.sub(r"(?:两人|两个人|双人|二人)同框(?=[，,。；;])", "", text)
    return text


def body_cue(word, left, right, focused):
    """A character's physical state, not weather, camera feedback or a resolved cue."""
    if word in ("虚弱", "反胃", "想吐") and re.search(
            r"(?:剧情|剧本|台词|市场|信号|论证|声音|说话|声线|语气|节奏|气势|票房|口碑)"
            r"(?:显得|听着|变得|令人|让人|让我)?(?:很|太|真|有点)?$", left):
        return False
    if word in ("反胃", "想吐") and re.search(r"(?:令人|让人|看得我|听得我|看得人|看着就)(?:很|真|直|都)?$", left):
        return False
    if word == "没力气" and re.match(r"(?:再)?(?:反驳|解释|争论|争辩|吐槽|吵架)", right):
        return False
    if re.search(r"(?:天气|气温|气候|环境|夏日|冬日|画面|镜头|运镜|空气|屋里|室内|室外|场地|视觉|审美|金属|材料)"
                 r"(?:变得|让人|令人|十分|比较|很|太|非常|格外|有点)?$", left):
        return False
    if re.match(r"的?(?:天气|季节|夏天|夏日|冬天|冬夜|气候|环境|街道|空气|房间|场景|镜头|效果|滤镜|营销|驾驶|感的运镜)", right):
        return False
    if re.match(r"(?:感)?(?:已经|已|完全)?(?:缓解|恢复|消失|消退|解除|好了)", right):
        return False
    if re.search(r"(?:假装|装作|假扮|不再|没再|并未|装)(?:感到|觉得|有)?(?:有点|很)?$", left):
        return False
    # Short words such as 冷/热/困 need a personal subject or a direct exercise.
    if len(word) == 1:
        if focused and not left:
            return True
        return bool(re.search(r"(?:她|他|我|人物|主角|角色|女主|男主|演员|练习|排演|练|演|又)"
                              r"(?:觉得|感到|已经)?(?:有点|非常|很|太|真|好|又)?$", left))
    return True


def technique_questions(clause, focused):
    """Require a named drill, a performance direction or an explicit acting question."""
    if re.search(r"混音|音轨|增益|分贝|音效|剪辑|变速播放|播放速度|转焦|画面重心|构图重心|"
                 r"镜头停顿|运镜|表情包|表情图|定妆|海报|拍摄机位|字幕|配音软件", clause):
        return set()
    # A bare title is a valid task. In prose, require a request directed at a performer.
    prompt = focused or re.search(
        r"(?:^|请|想|先|再|来|要|连着|试着|分开|另外|另|同时)练|(?:练习|排演|表演|试演)(?!者|中|时|后|前|结束)|"
        r"^(?:请)?(?:演(?!出)|排一下|试一下)|(?:想|请|要|演员)演出|让(?:她|他|演员|主角|角色)|指导演员|"
        r"我(?:想要|希望)(?:她|他|演员|主角|角色)?|把(?:逻辑)?重音放在|说[快慢]一?点$|"
        r"(?:怎么|怎样|如何)(?:演|处理|控制|表现|调|回避|练)|放慢|加快|改一下|调整", clause)
    hits = set()
    for match in TECHNIQUE_TERMS.finditer(clause):
        left, right = clause[:match.start()], clause[match.end():]
        # "演出高兴又忍住不笑" limits the display of one emotion. A direct
        # request for restraint, or an explicit pair of drills, stays distinct.
        if (not focused and match.lastgroup == "restraint" and "不" in match[0]
                and re.search(r"(?:又|却|但|还要)$", left) and ACTING_TERMS.search(left)):
            continue
        if re.search(r"(?:不|没|无|别|避免|无需|不能|禁止|不许)(?:再|要|让|是|做|用|想|打算)?"
                     r"(?:练习|排演|练|演|表现)?(?:她|他|演员)?的?$", left):
            continue
        if re.match(r"(?:不变|照旧|保持|已定|固定|不要动|不要改|别动|别改|时的)", right):
            continue
        if prompt or match[0] == clause.strip() or re.match(r"太(?:快|慢|大|小|早|晚|长|短)", right):
            hits.add(match.lastgroup)
    return hits


def acting_goals(clause, states, techniques):
    """A named feeling can motivate several actions without adding more exercises."""
    goals = states | techniques
    if not states or len(goals) < 2 or re.search(
            r"(?:分开|单独|另外|另|同时|还要|再)(?:练|排演|调整|改)|训练|(?:又|再|还)让[他她]", clause):
        return goals
    # Only an explicit causal link makes breathing a symptom here. Keep
    # 紧张和呼吸急促 and requests in separate clauses as independent goals.
    if "breathlessness" in states:
        breath = re.search(BODY_STATES["breathlessness"][2], clause)
        cause = clause[:breath.start()]
        if ("pain" in states and re.search(r"[疼痛]得$", cause)
                or any(m.lastgroup in states and cause[m.end():] == "得"
                       for m in ACTING_TERMS.finditer(cause))):
            states = states - {"breathlessness"}
    if len(states) != 1:
        return goals
    if not techniques:
        return states
    action = next(m for m in TECHNIQUE_TERMS.finditer(clause) if m.lastgroup in techniques)
    before, after = clause[:action.start()], clause[action.end():]
    # 用皱眉和收手表现疼痛. Keep the actual wording for the actor and handoff.
    purpose = re.search(r"表现|表达|演出|体现", after)
    if purpose and not re.search(r"另|分别|分开|同时", after):
        target = after[purpose.end():]
        if ("pain" in states and pain_question(target)
                or any(m.lastgroup in states for m in ACTING_TERMS.finditer(target))):
            return states
    # 疼得皱眉、开心地笑. A list such as 喜悦和微笑 has no such link.
    if "pain" in states and re.search(r"[疼痛](?:得|时|就|后)", before):
        return states
    for term in ACTING_TERMS.finditer(before):
        if term.lastgroup in states and re.match(r"得|地|时|就|后", before[term.end():]):
            return states
    return goals


def acting_questions(text):
    """Match one explicit exercise, without inferring feelings from gestures."""
    focus = re.findall(r"(?:只|单独|仅|单)(?:练习|排演|调整|调|练|排|改|演)(?:一下)?(?:一项[，,：:]\s*)?"
                       r"([^，,。；;？！?!\n]+)", text)
    if focus:
        text = "，".join(focus)
    # Keep an immediate recovery with the preceding symptom. Do not absorb
    # another character or an explicit instruction in the next clause.
    text = re.sub(r"[，,]\s*(?:现在|如今|这会儿)(?=(?:已经|已|完全)?(?:缓解|恢复|消退|好了))", "", text)
    hits = set()
    for clause in re.split(r"[，,。；;？！?!\n]", text):
        # 让观众看出她紧张 describes her. 让观众紧张 describes the audience.
        if re.search(r"(?:别|不要|不想|不让|不能)让?观众", clause):
            continue
        clause = re.sub(r"观众也?(?:能够|可以|能)?(?:看|听|读|察觉|感受)(?:得出来|出来|得出|出|到)"
                        r"(?=她|他|角色|人物|主角|女主|男主|演员|对方|[\u4e00-\u9fff]{2,4}(?:很|正在|感到|觉得))",
                        "", clause)
        if re.search(r"观众|观影|配乐|音乐|色调|滤镜|片名|标题", clause):
            continue
        clause = PAINFUL_STEP.sub("疼痛", clause)
        techniques = technique_questions(clause, bool(focus))
        states = set()
        # A taut jaw is a visible choice, not evidence of the character's anxiety.
        state_text = clause.replace("面部紧张", " ")
        if pain_question(state_text):
            states.add("pain")
        for match in ACTING_TERMS.finditer(state_text):
            left, right = state_text[:match.start()], state_text[match.end():]
            if match.lastgroup in BODY_STATES and not body_cue(match[0], left, right, bool(focus)):
                continue
            if re.search(r"(?:不|没|无|别|假装|装作|装出|佯装|强装|谈不上)"
                         r"(?:再|是|演|显得|觉得|感到|需要|要|表现|练习|练)?(?:太|那么|这么|真的|很|的)?$", left):
                continue
            if re.match(r"不起来|(?:已|已经)?(?:消失|消退|过去了)", right):
                continue
            if match.lastgroup == "nervousness" and (
                    re.search(r"气氛|氛围|节奏|工期|时间|人手|预算|资金|关系|肌肉|局势|排期|供需", left[-6:])
                    or re.match(r"的?(?:气氛|氛围|节奏|悬念|局势|关系)", right)):
                continue
            # A hoped-for or feared response by somebody else is not a second performed beat.
            if re.search(r"(?:担心|生怕|害怕|期待|盼望)(?:我|他|她|对方|同伴|别人)(?:会|很)?$", left):
                continue
            if match.lastgroup == "anticipation":
                if re.match(r"(?:已|已经|全都)?(?:落空|破灭|成真)", right):
                    continue
                if (not left or re.search(r"(?:我|我们|大家)(?:都|很|非常|也)?$|^(?:很|很是|非常)$", left)) and re.match(
                        r"看(?:到)?成片|看到|你|成片|上线|下次|发布|更新|结果反馈", right):
                    continue
            states.add(match.lastgroup)
        hits.update(acting_goals(clause, states, techniques))
    return hits


def edit_question(text):
    if re.search(r"(?:故意|刻意|有意|特意|保留|需要|安排).{0,8}(?:重放|回放|重演|重复|再跳|两次)|"
                 r"慢动作回放|(?:明确|故意)跳时|隔天|第二天|多年后", text):
        return None
    # A release and re-grip in one continuous take can be intentional.
    if re.search(r"同一(?:个)?镜|一镜到底|(?:没|不|未)(?:有)?(?:切|换镜)", text):
        return None
    if not re.search(r"切|剪点|剪后|换(?:个)?(?:角度|机位|面|镜)|接上|接回|转到正面|"
                     r"(?:前|后|上|下)(?:一|个|一个)?(?:镜|段)|两(?:镜|段)", text):
        return None
    if re.search(r"(?:放手|松手|松开|放开|离手|手.{0,4}(?:离开|放下|拿开|移开))"
                 r".{0,20}(?:又|重新|还在|仍然|仍在).{0,5}(?:按|压|握|抓|贴|扶|拿|碰|捏|攥)", text):
        return "hand_match"
    if (re.search(r"起跳|跳起|滑板|腾空|空中|落地|着地|落下|跳跃|跨栏", text)
            and re.search(r"(?:像|仿佛|好像|似乎|感觉|看着|看起来).{0,12}(?:又|两次|两遍|重复|再来)|"
                          r"(?:重复|又|重新).{0,5}(?:起跳|落地|着地|跳了一次)", text)):
        return "repeated_action"
    return None


def scene_question(stage, kind, text):
    """Choose a method from the current shot. Never use the whole synopsis."""
    if stage == "edit":
        return edit_question(text)
    if stage == "frame":
        if (re.search(r"(?:衣服|白衣|衣领|衣襟|袖子|外套|桌面).{0,8}(?:亮|有光)", text)
                and re.search(r"(?:眼睛|眼神|眼窝|眼眶).{0,8}(?:阴影|暗|黑|看不清|看不见|藏)", text)
                and not re.search(r"刻意|有意|故意|剪影", text)):
            return "eye_shadow"
        if (re.search(r"亮线|亮带|反光|亮边|高光", text)
                and re.search(r"(?:像|变成|看成).{0,4}(?:镀铬|金属|镜面)", text)):
            return "reflection"
        if re.search(r"(画面|质感|影像|图像|镜头).{0,5}(毛躁|粗糙|有噪点|噪点多)", text):
            return "texture"
    if (stage == "shoot" and re.search(r"(?:起幅|首帧|首图).{0,9}(?:已经|已).{0,5}(?:贴|碰|压|接触)", text)
            and re.search(r"还没碰|未接触|不接触|离开一线|留.{0,3}(?:缝|间隙)|碰到之前", text)):
        return "contact"
    if stage in ("board", "shoot") and not re.search(
            r"(?:首帧|起幅|首图).{0,8}(?:已经|已在|已是|已停|已悬).{0,6}(?:悬|停|笔|手)", text):
        trigger = r"(?<!不)(?:说|听见|听到|喊|话音|对白|台词|开口)"
        stop = (r"(?:笔[尖头杆]?|手[上里中边]?的?动作|手[指腕]?|筷子|杯子)"
                r"[^。？！?!；;\n]{0,8}(?:停[下住了顿]|悬住|顿住)|停笔|停下手")
        if re.search(trigger + r"[^。？！?!；;\n]{0,20}(?:" + stop + ")", text):
            return "interruption"
    if (kind == "film" and stage in ("story", "board")
            and re.search(r"自己选|自己决定|选择权|决定权|交给.{0,3}决定", text)
            and re.search(r"放手|放开|松手|松开|交到|递到|接过", text)
            and re.search(r"切脸|切到.{0,5}脸|切回.{0,5}脸|切反应|换视点", text)):
        return "choice_cut"
    if stage != "board":
        return None
    if (re.search(r"跟(?:拍|着|随|镜|到|过|得|太|到底)|追着|一路追|跟了|一直跟", text)
            and re.search(r"落点|落在|落到|落哪|掉到|掉哪|目的地|接住|停在哪", text)
            and re.search(r"看不|看漏|丢|错过|不清|太紧|跟过|出画|跟到底|跟到最后|没看见|没拍到", text)
            and not re.search(r"故意|有意|刻意|只拍掠过", text)):
        return "follow_end"
    if (re.search(r"车|船|骑手", text) and re.search(r"绕|转侧|转到侧|侧拍|侧面", text)
            and re.search(r"靠近|接近|远近|朝我|往我|冲我|迎面|驶来|远离|开过来", text)):
        return "relative_motion"
    if (re.search(r"挡|遮|穿柱|出柱|柱子", text) and re.search(r"换装|换衣|变装|转场|换景", text)
            and re.search(r"(?:脚|步|手|动作|走路).{0,8}(?:接|连|跳|断|对齐)|接.{0,4}(?:脚|步|摆手)", text)):
        return "occluded_step"
    if (kind == "film" and re.search(r"(?<!无)(?:对话|对白)|说完|话音|台词|答完", text)
            and re.search(r"何时|什么时候|哪一刻|多久|是否|该不该|还[要留]|能不能", text)
            and re.search(r"(?:离开|切离|切走|留在|停在|留住|保留).{0,6}脸|留脸|脸上.{0,5}(?:停|留|切)", text)):
        return "hold_face"
    if (re.search(r"沉默|不说话|安静下来|停顿", text)
            and re.search(r"推近(?!桌|椅|凳|杯|门)|推镜|镜头.{0,5}推进", text)):
        return "move"
    return None


LATE = (r"(?:最后|结尾|结局|到头来|后来|末尾|末镜|片尾|收尾|末段).{0,12}"
        r"(?:明白|揭|懂|认出|知道|发现|看清|改判|看出|恍然|原来|意识到)|延迟揭示|晚揭|重新理解|才发现原来")
TIMING = r"何时|哪一(?:镜|格|刻)|什么时候|时点|视点|揭示|揭晓|改判|误以为|何处揭|泄底|揭穿|过早暴露|真正用意|先猜|起疑|看破|首次辨认"


def intent(stage, kind, parts):
    """Rank a viewer's change of mind over props, only for the current question."""
    problem = parts[0]
    if stage not in ("story", "board") or kind != "film":
        return None
    question = affirmative(problem)
    # A board can ask for the boundary between a clue and proof without
    # specifying that the answer occurs at the end of the film.
    clues = question or " ".join(map(affirmative, parts[1:]))
    boundary = (stage == "board" and re.search(r"起疑|怀疑|猜到|猜测|线索|察觉|暗示|疑问", clues)
                and re.search(r"确认|确证|坐实|证实|答案|看懂|看明白|真相|证据|揭晓", clues))
    if problem:
        if not boundary and not re.search(TIMING + "|" + LATE, question):
            return None
        if re.search(r"转焦|切近|剪点|演早|抢拍|跳轴|过曝|听不清|首帧", question):
            return None
    raw = " ".join(parts)
    if re.search(r"(?:不必|不想|不要|不用|无需|禁止|避免).{0,6}(?:反转|误导|误会|误解|误以为|晚揭|改判)|"
                 r"(?:一开始|开头|首镜|第一镜|开场).{0,9}就.{0,6}(?:知道|看清|明白|揭示|交代)", raw):
        return None
    goal = " ".join(map(affirmative, parts))
    if not boundary and not re.search(LATE, goal):
        return None
    if stage == "board":
        return "crew-storyboard", "先给疑问还是先给答案"
    if re.search(r"以为|误认|误会|改判|误解|看似|先猜|重新理解", goal):
        return "director-film", "让开头的构图在片尾改变含义"
    return None


def has_hand_gesture(text):
    return re.search(r"抬手|伸手|举手|手指|手掌|指尖|指腹|单手|手[^，。；,;]{0,6}(拢|擦|碰|别|抬|举|靠近|经过|到|划过|避开|绕开)", text) is not None


def hand_visibility(text):
    """Visible gesture and readable eyes compete within the same framing."""
    text = affirmative(re.sub(r"不要(?=遮|挡)", "不", text))
    return bool(has_hand_gesture(text)
                and re.search(r"眉|眼|脸|面颊|颧骨|耳后|五官|嘴唇", text)
                and re.search(r"不(能|要|许)?(遮|挡)|避免.{0,4}(遮|挡)|遮住|挡住|挡脸|看不清|同时看清|别挡|(手|指尖|指腹)[^，。；,;]{0,5}(避开|绕开|[在沿])[双两左右]?(眼|眉|脸|五官|面颊|鼻|唇)[鼻唇睛眉口的]{0,4}(外侧|之外|边缘)|[避绕]开[双两左右]?(眼|眉|脸|五官|面颊|鼻|唇)", text))


def difficulty(stage, parts, reveal):
    """One proposed question, separate from the creative method and its owner."""
    if stage not in ("story", "board"):
        return None
    problem, shot, script, brief = map(affirmative, parts)
    # Don't import a remote risk from the synopsis into an unrelated shot.
    local = " ".join((problem, shot, script))
    text = (local + " " + brief) if reveal or not local.strip() else local
    distance = r"隔街|对面|隔着|跨街|跨过|远处|对岸|彼岸|隔窗|另一侧|遮挡|挡住|入影|遮光|投到"
    light_action = r"留灯|让光|借光|照亮|熄灯|灯灭|复亮|挡光|遮光|入影|光.{0,5}投到"
    light_test = r"(?:靠|借|凭).{0,6}(?:光|灯|影子|倒影)|光路|复亮|让光|能否照到|照不照得"
    if re.search(distance, text) and (re.search(light_test, text) or
                                      (reveal and re.search(light_action, text))):
        return ("lighting", "跨空间或遮挡下的明暗变化可能无法交代动作因果",
                "从光源到受光处有哪些阻挡？若变化看不清，怎样保住观众改判的依据？")
    if (re.search(r"先听|声先|画外声|只听|声源", text)
            and re.search(r"暴露|穿帮|泄底|认出|盖住|听不清|误认", text)):
        return ("sound", "声音需可辨又可能提前泄露来源",
                "哪一声要听清，何时才能认出声源？比较延后和保留的损失。")
    if (re.search(r"转焦|切近|推近|特写", text)
            and re.search(r"漏掉|错过|丢失|看不到|看不清|同时看清", text)
            and re.search(r"反应|表情|眼神|目光", text)):
        return ("camera", "局部细节与同步反应争夺可见时刻",
                "保持同框和单独切入各漏掉什么？哪一刻不能丢？")
    return None


def route(data, lib, manifest):
    fields = {"brief", "script", "shot", "problem", "stage", "shot_id", "kind",
              "locked", "consult", "issue", "topic", "role"}
    if not isinstance(data, dict) or data.keys() - fields or not all(
            isinstance(v, str) and len(v) <= 4096 for v in data.values()):
        raise ValueError("route: use short string fields, one shot at a time")
    stage = data.get("stage")
    brief = data.get("brief", "").strip()
    if stage not in STAGES or not brief:
        raise ValueError("route: brief and stage required")
    kind = data.get("kind") or ("episode" if re.search(r"第.{1,4}集", brief) else
                               "series" if re.search("连续剧|短剧|全季", brief) else
                               "ad" if re.search("广告|品牌|产品卖点|带货", brief) else "film")
    if kind not in DIRECTORS:
        raise ValueError("route: invalid kind")
    director = "director-" + DIRECTORS[kind]
    consult = data.get("consult", "")
    if consult not in ("", "conflict", "failed", "cost"):
        raise ValueError("route: consult must be conflict, failed or cost")
    problem = data.get("problem", "").strip()
    if consult and not problem:
        raise ValueError("route: name the unresolved problem")
    issue = data.get("issue", "")
    if issue and issue not in ISSUES:
        raise ValueError("route: unknown issue")
    parts = [problem, data.get("shot", ""), data.get("script", ""), brief]
    locked = data.get("locked", "").split()
    if any("crew-" + name not in manifest["roles"] for name in locked):
        raise ValueError("route: unknown locked department")
    source = problem or data.get("shot", "")
    local = affirmative(source)
    # A single exercise may be the entire brief. Never mine a script for other emotions.
    exercise = source
    if not any(parts[:3]):
        exercise = brief
    elif re.fullmatch(r"(?:(?:如何|怎么|怎样)?(?:演|表演|排演)(?:得|再)?(?:(?:自然|克制)(?:一点|些)?)?"
                      r"|再(?:自然|克制)(?:一点|些))[。?？]?", problem):
        exercise = data.get("shot", "")
    # Remove a protected attribute before affirmative() strips its prohibition.
    exercise_text = re.sub(r"(?:笑容|表情|语速|音量|站姿|坐姿|重音|停顿)(?:不要|别)(?:动|改)", "", exercise)
    acting_text = affirmative(acting_context(re.sub(r"但(?:是)?(?=要|得|还要|希望|想让)", "，", exercise_text)))
    acting_stage = stage in ("story", "board", "shoot")
    hits = acting_questions(acting_text) if acting_stage else set()
    if hits and exercise == source:
        local = acting_text
    for part in parts:
        if issue:
            break
        # An explicit problem takes precedence over scenery and older context.
        text = acting_text if hits and part == exercise else affirmative(part)
        if hits and part == exercise:
            # A named gaze exercise is not a storyboard request, even when excluded
            # ("不练视线转移，只练喜悦"). Retain actual shot and timing problems.
            text = TECHNIQUE_TERMS.sub(
                lambda m: "单练" if m.lastgroup in hits or re.search(ISSUES["gaze"][0], m[0])
                else m[0], text)
            if hits.intersection(TECHNIQUES):
                text = re.sub(r"(?:原?台词|对白|眼神|目光|视线)的?(?=单练|表演|$|[，,。；;？！?!\n])", "", text)
                text = text.replace("表演", "")
        issue = next((key for key, spec in ISSUES.items() if re.search(spec[0], text)), "")
        if problem or (hits and part):
            break
    pick = None if data.get("issue") or data.get("topic") or consult else intent(stage, kind, parts)
    if pick:
        issue = "reveal"
    primary_issue = issue
    focus = affirmative(problem) if problem else " ".join(map(affirmative, parts))
    if stage == "shoot" and primary_issue == "execution":
        # Keep execution as the reported problem. Recover one creative question
        # from this shot only, without inferring it from the whole script.
        for part in (problem, data.get("shot", "")):
            text = affirmative(part)
            creative = next((k for k, spec in ISSUES.items()
                             if k != "execution" and re.search(spec[0], text)), None)
            if creative:
                issue, focus = creative, text
                break
    _, owner, expert, title, advice = ISSUES.get(issue, ("", STAGES[stage], "", "", ""))
    acting_clarification = ""
    # Preserve explicit routes, exposure/continuity diagnoses and reveal timing.
    if (not pick and not any(data.get(k) for k in ("role", "topic", "issue"))
            and issue not in ("highlights", "edge", "identity", "cause")):
        question = scene_question(stage, kind, local)
        if (not question and acting_stage and issue == "gaze" and not hits
                and re.search(GAZE_ONLY + r"(?:[，,](?:其他|其余|人物|动作|表情)不(?:变|动))?[ ，,。；;？！?!\n]*$", acting_text)):
            acting_clarification = "这次眼神要看向谁、避开谁，或停在哪个目标上？"
            owner = "acting"
        elif not question and acting_stage and issue in ("", "acting"):
            if len(hits) == 1:
                question = hits.pop()
            elif hits:
                acting_clarification = "本次只练一项，请明确要练哪一项"
            elif re.search(r"(?:^|只练|单练|只演|练习|排演|表演|表现出|怎么演|如何演|怎样演)(?:她|他|人物|角色)?"
                           r"(?:突然|忽然)?(?:感到|感觉|觉得)?(?:有点|一阵)?恶心(?:怎么演|如何演|怎样演)?[。？！?!]?$", acting_text):
                acting_clarification = "这里的恶心是身体反胃，还是对某件事反感？"
        if question and (issue != "drift" or question == "hand_match"):
            issue = question
            owner, title, expert, advice = SCENE_ROUTES[issue]
            if primary_issue != "execution":
                primary_issue = issue
    if issue == "acting":
        if "低头" in focus:
            title, advice = "", "同样低头，行动已变"
        elif "改口" in focus:
            title = advice = "改口与收势"
        elif "被拒" in focus:
            title = "同一句请求被拒之后"
        elif not re.search("争取|等|听答", focus):
            title = advice = ""
    if issue == "cause" and "动机" not in focus:
        title, advice = "找到办法和办成分开写", ""
    if issue == "space" and "桌" in focus:
        title = "桌边三种观察距离"
    if issue == "move" and re.search("推近|推镜", focus):
        title = "沉默时该推到多近"
    if issue == "move" and "转焦" in focus:
        advice = "转焦有没有丢戏"
    if issue == "stage" and "舞台" in focus:
        advice = "先动作还是先身份"
    if issue == "cut" and "正反打" in focus:
        title, advice = "有理由的重复反打", ""
    if issue == "gaze" and stage == "edit":
        owner, title = "editing", ""
    if issue == "cut" and stage == "board":
        owner, title = "storyboard", ""
    if not (pick or consult or any(data.get(k) for k in ("role", "topic", "issue"))):
        drill = named_drill(lib, stage, exercise)
        if drill:
            owner, primary_issue, title = drill
            issue = primary_issue
            acting_clarification = ""
    overlap = stage in ("board", "frame", "shoot") and hand_visibility(problem or data.get("shot") or brief)
    # A hand path relative to the face is a more specific camera question
    # than an incidental mention of a gaze. A directed choice still wins.
    if (overlap and issue in ("", "gaze") and not (pick or consult or acting_clarification)
            and not any(data.get(k) for k in ("role", "topic", "issue")) and primary_issue != "execution"):
        primary_issue, owner, title = "hand_visibility", "camera", "机位单练｜遮挡排查"
    crew = list(dict.fromkeys("crew-" + r for r in [STAGES[stage], owner] if r not in locked))
    if overlap:
        for dep in ("acting", "camera"):
            if dep not in locked and "crew-"+dep not in crew:
                crew.append("crew-"+dep)
    sequence_method = issue in ("hold_face", "choice_cut")
    if sequence_method or (kind == "film" and stage == "board" and re.search(
            r"(?<!无)(?:对话|对白)|正反打|多镜|调度|换视点", " ".join(map(affirmative, parts)))):
        crew.insert(0, "director-sequence")
    advisor = "craft-" + expert if consult and expert and owner not in locked and expert not in locked else None
    role = data.get("role") or (advisor if advisor and advice else "crew-" + owner)
    if sequence_method:
        role = "director-sequence"
    if "role" in data:
        if not data.get("topic", "").strip():
            raise ValueError("route: role requires topic. 自动派单请省略 role 和 topic，精确指定请用 VF find 查到题名后同时提供两项。")
        if role not in manifest["roles"] or role.startswith("craft-") and not consult:
            raise ValueError("route: invalid role or missing consultation reason")
    if role.startswith("director-") and role not in [director, *crew]:
        raise ValueError("route: choose the appointed director")
    if role.startswith("craft-"):
        advisor = role
    elif role.startswith("crew-") and role[5:] not in locked and role not in crew:
        crew.append(role)
    target = data.get("topic") or (advice if advisor == role else title)
    if pick:
        role, target = pick
    result = dict(version=manifest["version"], stage=stage, shot_id=data.get("shot_id"),
                  source=digest(data), director=director, crew=crew, issue=primary_issue or "basic",
                  expert=advisor, candidate=None)
    if owner in locked or (stage != "frame" and STAGES[stage] in locked) or role.removeprefix("crew-") in locked:
        result.update(expert=None, blocked="保留锁定项，改选能动的岗位或重排")
    elif acting_clarification:
        result.update(expert=None, blocked=acting_clarification)
    elif target:
        for name, number, line in topics(lib, role, target):
            if name == target:
                revision = digest(line)
                method = ACTING_CARDS.get(name) if role == "crew-acting" else None
                if name.startswith(tuple(DRILLS)):
                    method = drill_file(lib, role, name)
                    if not method:
                        result["blocked"] = "单练目录与方法不一致，请核对岗位包"
                        break
                if method:
                    page = lib / "roles" / role / "methods" / method
                    if not page.is_file():
                        result["blocked"] = "缺少表演单项方法，请恢复原文件"
                        break
                    # Bind the source the reader is asked to open, not just its short topic.
                    line += f" 只读 methods/{method} 第 1 至 4 节。"
                    revision = digest([line, page.read_text(encoding="utf-8")])
                result["candidate"] = dict(role=role, topic=name, line=number,
                                           revision=revision, text=line)
                if number is None:
                    result["candidate"]["source"] = "methods/" + method
                break
        if not result["candidate"]:
            result["missing"] = target
    if not result.get("blocked") and advisor == "craft-editing" and issue == "repeated_action":
        result["consultation"] = dict(status="proposed", trigger="换面后同一次动作疑似重复",
            question="先核是否有意重放。对齐两侧固定参照，比较保留与缩短后镜，原速看是否只落地一次。")
    if not result.get("blocked") and not advisor:
        risk = ("camera", "手部路径可能遮住需要看清的面部反应",
                "比较手从侧边进入与挪动机位，各牺牲什么？在哪一拍检查指尖与五官的间隙？") if overlap else difficulty(stage, parts, pick)
        if risk:
            field, trigger, question = risk
            if field in locked:
                result["risk"] = trigger + "。该岗已锁定，保留原项，另选可行表达。"
            elif "craft-" + field in manifest["roles"]:
                result["expert"] = "craft-" + field
                result["consultation"] = dict(status="proposed", trigger=trigger, question=question)
            else:
                result["risk"] = trigger + "。包内缺少对应专家。"
    if overlap and result.get("expert") == "craft-camera":
        for name, number, line in topics(lib, "craft-camera", "用同一取景显示变化"):
            if name == "用同一取景显示变化":
                result["consultation"] = dict(status="proposed", topic=name, line=number, text=line,
                    revision=digest(line), question="手部与眼神要同框，选择改手路还是改机位？给出取舍和可见反例。")
                break
    if stage == "shoot" or issue == "execution":
        # Independent of the creative choice. Never substitute another page.
        result["execution"] = None
        if "shot" in locked:
            result["blocked"] = "单镜已锁定，不可执行"
        else:
            for name, number, line in topics(lib, "crew-shot", EXECUTION):
                if name == EXECUTION:
                    result["execution"] = dict(role="crew-shot", topic=name, line=number,
                                               revision=digest(line), text=line)
                    break
            if result["execution"] is None:
                result["blocked"] = "缺少单镜执行规则，停止投送"
            elif result["candidate"] and result["candidate"]["topic"] == EXECUTION:
                result["candidate"] = None
    result["plan_sha256"] = digest(result)
    return result


def verify_choice(unit, semantics, request, lib, manifest, *, read_handoff=None):
    """The director pins the choice in basis. Existing gate validates rule fields and sessions."""
    choice = unit.get("routing")
    if not isinstance(choice, dict):
        raise ValueError("missing director routing: VF route then reissue basis before new shoot")
    plan = route(choice.get("input"), lib, manifest)
    if (plan["shot_id"] != unit["shot_id"] or plan["stage"] != "shoot"
            or not str(plan["shot_id"] or "").strip() or not choice["input"].get("shot", "").strip()
            or plan["plan_sha256"] != choice.get("plan_sha256") or plan.get("blocked")
            or "crew-shot" not in plan["crew"]):
        raise ValueError("routing plan changed, blocked or wrong shot")
    decision = choice.get("decision")
    candidate = plan["candidate"]
    allowed = ("adopt", "decline") if candidate else ("basic",)
    if decision not in allowed or any(not isinstance(choice.get(k), str) or not choice[k].strip()
                                      for k in ("reason", "test", "cue")):
        raise ValueError("routing: decision, reason, observable test and actual cue required")
    cue = choice["cue"]
    if len(cue.strip()) < 2 or cue not in request.get("prompt", "") or (candidate and candidate["topic"] in request["prompt"]):
        raise ValueError("routing cue missing from actual prompt")
    if decision == "adopt" and candidate["role"] == "crew-acting" and candidate["topic"] in ACTING_CARDS:
        if read_handoff is None:
            raise ValueError("acting handoff requires signed event and shot intent")
        events, intent = read_handoff()
        signed = [e["description"] for e in events]
        rendered = [line.removeprefix("本镜节拍　") for line in request["prompt"].splitlines()
                    if line.startswith("本镜节拍　")]
        selected = [e["description"] for e in events if e["id"] == intent.get("acting_event_id")]
        if (signed != intent.get("beats") or signed != rendered or signed.count(cue) != 1 or selected != [cue]
                or unit.get("execution", {}).get("changes") != [cue]):
            raise ValueError("acting handoff: preserve event order and use the signed change verbatim")
    rule = candidate["topic"] if decision == "adopt" else "岗位基本方法"
    phases = {"before_submit", "after_compaction"} if unit["after_compaction"] else {"before_submit"}
    actual = {e["phase"] for e in semantics["rule_reads"] if e.get("field") == "prompt"
              and e.get("value") == request["prompt"] and rule in e.get("rule", "")
              and cue in e.get("decision", "")}
    if phases - actual:
        raise ValueError("routing: reread rule and bind decision to prompt before submission")
    return dict(shot_id=unit["shot_id"], plan_sha256=plan["plan_sha256"],
                execution_sha256=plan["execution"]["revision"],
                consultation_method=plan.get("consultation", {}).get("revision"),
                version=plan["version"], director=plan["director"], crew=plan["crew"],
                expert=plan["expert"], issue=plan["issue"], decision=decision,
                method=candidate["revision"] if candidate else None, cue_sha256=digest(cue),
                test_sha256=digest(choice["test"]), reason_sha256=digest(choice["reason"]))
