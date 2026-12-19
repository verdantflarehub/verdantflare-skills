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
    "identity": (r"换脸|脸漂|不像本人|人物.{0,4}(漂移|不一致)", "character", "", "", ""),
    "highlights": (r"高光.{0,6}(白|过曝|刺眼)|表面.{0,5}(全白|死白|过曝)|反光.{0,6}(强|白|过曝)|材质读不出",
                   "lighting", "lighting", "可读的表面变化", "材质读不出来先查光"),
    "edge": (r"(轮廓|外缘|边缘|暗部).{0,8}(消失|看不|分不|融|糊|丢)|融进.{0,4}(桌面|背景)|糊成一片|黑成一团",
             "lighting", "lighting", "黑车旁先保住哪一条边", "暗部糊成一片先判哪一层丢了"),
    "cause": (r"因果|动机不|先.{0,5}(落笔|写完).{0,6}(同意|答应)|为什么.{0,8}答应",
              "story", "dialogue", "分别写阻止的理由和答应的代价", "必要说明能否删"),
    "cut": (r"说完.{0,6}切|画内.{0,6}(说|讲)|切.{0,5}突兀|剪点|切早|切晚|正反打.{0,4}单一",
            "editing", "editing", "先后顺序与听者切点", "区分停顿和信息变化"),
    "gaze": (r"眼神|视线|看向|目光|航向", "storyboard", "camera", "把目光经过的地方画出来", ""),
    "beat": (r"反应.{0,6}(早|晚|慢)|抢戏|抢拍|演早|提前.{0,5}(反应|抬眼)",
             "acting", "acting", "台词还没轮到自己", "反应从哪一刻开始"),
    "acting": (r"低头|争取|被拒|等.{0,3}答复|改口|情绪|表演|听答",
               "acting", "acting", "把等待演给对手", "看懂表情却不明动机"),
    "space": (r"空间|站位|机位|景别|越轴|同框|构图|比例",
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


def topics(lib, role):
    page = lib / "roles" / role / "scene-examples.md"
    if not page.is_file():
        return
    for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
        match = re.match(r"^\s*(?:[-*]\s+)?\*\*(.+?)\*\*", line)
        if match and not match[1].startswith(("作品分析｜", "待验证方法。")):
            title = re.split(r"（| · |。", match[1], maxsplit=1)[0].strip()
            yield title, number, line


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
}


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
    for part in parts:
        if issue:
            break
        # An explicit problem takes precedence over scenery and older context.
        text = affirmative(part)
        issue = next((key for key, spec in ISSUES.items() if re.search(spec[0], text)), "")
        if problem:
            break
    pick = None if data.get("issue") or data.get("topic") or consult else intent(stage, kind, parts)
    if pick:
        issue = "reveal"
    primary_issue = issue
    focus = affirmative(problem) if problem else " ".join(map(affirmative, parts))
    local = affirmative(problem or data.get("shot", ""))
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
    # Preserve explicit routes, exposure/continuity diagnoses and reveal timing.
    if (not pick and not any(data.get(k) for k in ("role", "topic", "issue"))
            and issue not in ("highlights", "edge", "identity", "cause")):
        question = scene_question(stage, kind, local)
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
    crew = list(dict.fromkeys("crew-" + r for r in [STAGES[stage], owner] if r not in locked))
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
    elif target:
        for name, number, line in topics(lib, role):
            if name == target:
                result["candidate"] = dict(role=role, topic=name, line=number,
                                           revision=digest(line), text=line)
                break
        if not result["candidate"]:
            result["missing"] = target
    if not result.get("blocked") and advisor == "craft-editing" and issue == "repeated_action":
        result["consultation"] = dict(status="proposed", trigger="换面后同一次动作疑似重复",
            question="先核是否有意重放。对齐两侧固定参照，比较保留与缩短后镜，原速看是否只落地一次。")
    if not result.get("blocked") and not advisor:
        risk = difficulty(stage, parts, pick)
        if risk:
            field, trigger, question = risk
            if field in locked:
                result["risk"] = trigger + "。该岗已锁定，保留原项，另选可行表达。"
            elif "craft-" + field in manifest["roles"]:
                result["expert"] = "craft-" + field
                result["consultation"] = dict(status="proposed", trigger=trigger, question=question)
            else:
                result["risk"] = trigger + "。包内缺少对应专家。"
    if stage == "shoot" or issue == "execution":
        # Independent of the creative choice. Never substitute another page.
        result["execution"] = None
        if "shot" in locked:
            result["blocked"] = "单镜已锁定，不可执行"
        else:
            for name, number, line in topics(lib, "crew-shot"):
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


def verify_choice(unit, semantics, request, lib, manifest):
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
    rule = candidate["topic"] if decision == "adopt" else "岗位基本方法"
    phases = {"before_submit", "after_compaction"} if unit["after_compaction"] else {"before_submit"}
    actual = {e["phase"] for e in semantics["rule_reads"] if e.get("field") == "prompt"
              and e.get("value") == request["prompt"] and rule in e.get("rule", "")
              and cue in e.get("decision", "")}
    if phases - actual:
        raise ValueError("routing: reread rule and bind decision to prompt before submission")
    return dict(shot_id=unit["shot_id"], plan_sha256=plan["plan_sha256"],
                execution_sha256=plan["execution"]["revision"],
                version=plan["version"], director=plan["director"], crew=plan["crew"],
                expert=plan["expert"], issue=plan["issue"], decision=decision,
                method=candidate["revision"] if candidate else None, cue_sha256=digest(cue),
                test_sha256=digest(choice["test"]), reason_sha256=digest(choice["reason"]))
