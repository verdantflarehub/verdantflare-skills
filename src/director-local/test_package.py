"""Run off a fresh archive in an isolated directory. No studio or credential access."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import build

class Package(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp=tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base=Path(temp.name)
        p=cls.base/"test.zip"
        build.build(p)
        with zipfile.ZipFile(p) as z:
            assert not z.testzip()
            assert sum(Path(k).name=="SKILL.md" for k in z.namelist())==1
            z.extractall(cls.base)
        cls.root=cls.base/build.NAME
        # Coverage imports the source CLI. Package tests must import only the
        # extracted CLI even when both suites share the unittest process.
        for key in ("vf","remote_shot","shot_draft","assemble","destination","project_start","routing","delivery","production_gate","video_client","validate_reference_reuse"):
            previous=sys.modules.pop(key,None)
            cls.addClassCleanup(lambda k=key,old=previous:
                sys.modules.pop(k,None) if old is None else sys.modules.__setitem__(k,old))
    def invoke(self,*args,ok=True):
        p=subprocess.run([sys.executable,"-X","utf8",'-B',str(self.root/'scripts/vf.py'),*args],cwd=self.base,env={},
                         capture_output=True,text=True,encoding="utf-8")
        self.assertEqual(p.returncode==0,ok,p.stderr)
        return p.stdout if ok else p.stderr
    def routed(self, **data):
        path = self.base / "in.json"
        path.write_text(json.dumps(dict({"brief":"复古巧克力广告","stage":"frame"}, **data)))
        result = self.invoke("route", str(path))
        self.assertLess(len(result.encode()), 3600)
        return json.loads(result)

    def test_spoken_scene_questions(self):
        brief = "两个人在店里商量换班"
        for stage, question, role, topic in [
            ("board", "沉默的时候要不要加个推近运镜？", "crew-movement", "沉默时该推到多近"),
            ("board", "他不说话了，镜头是否推进一点？", "crew-movement", "沉默时该推到多近"),
            ("frame", "画面毛躁，没有电影感", "crew-style", "画面毛躁从哪里来"),
            ("frame", "画面毛躁，纸面高光过曝，看不出笔迹", "crew-lighting", "可读的表面变化"),
            ("board", "她说现在，笔就应该停下，怎么拍？", "crew-storyboard", "对白中断手上动作"),
            ("board", "听到报价，他手里的筷子停住了", "crew-storyboard", "对白中断手上动作"),
            ("board", "对话里什么时候要离开这张脸？", "director-sequence", "一句话之后还要不要留脸"),
            ("board", "他说完后，镜头还要在脸上留多久？", "director-sequence", "一句话之后还要不要留脸"),
        ]:
            with self.subTest(question=question):
                plan = self.routed(brief=brief, stage=stage, problem=question)
                self.assertIn(role, plan["crew"])
                self.assertEqual(plan["candidate"]["role"], role)
                self.assertEqual(plan["candidate"]["topic"], topic)
                self.assertIsNone(plan["expert"])
                self.assertNotIn("execution", plan)
                if role == "crew-style":
                    self.assertNotIn("crew-lighting", plan["crew"])
                if role == "director-sequence":
                    self.assertEqual(plan["crew"].count(role), 1)

    def test_spoken_exclusions_and_execution(self):
        def ask(problem, stage="board", **kw):
            return self.routed(brief="两个人在店里商量换班", stage=stage, problem=problem, **kw)
        for question in ("沉默时不要推近运镜", "沉默时不用推镜", "不要推近，沉默时用固定镜头",
                         "沉默时把杯子推近桌沿", "她说现在，笔不要停下", "他说完就离开房间",
                         "对话中不要切离这张脸", "对话里什么时候离开这张桌子？"):
            with self.subTest(question=question):
                self.assertIsNone(ask(question)["candidate"])
        self.assertIsNone(ask("没有毛躁，保持原画面", "frame")["candidate"])
        self.assertIsNone(ask("对话里什么时候要离开这张脸？", kind="ad")["candidate"])
        self.assertIn("blocked", ask("沉默时要不要推近？", locked="movement"))
        self.assertIn("blocked", ask("画面毛躁，没有电影感", "frame", locked="style"))
        self.assertIn("blocked", ask("对话里什么时候要离开这张脸？", locked="storyboard"))
        self.assertEqual(ask("不要推近，转焦会漏掉对方的反应吗？")["expert"], "craft-camera")
        for prefix in ("", "首帧和动作冲突，"):
            plan = ask(prefix+"她说现在，笔就应该停下，怎么拍？", "shoot")
            self.assertEqual(plan["candidate"]["topic"], "对白中断手上动作")
            self.assertEqual(plan["execution"]["topic"], "一个镜头只写当下能发生的变化")
            if prefix:
                self.assertEqual(plan["issue"], "execution")
        plan = ask("她说现在时，首帧已经悬笔，还要再停一次吗？", "shoot")
        self.assertEqual(plan["issue"], "execution")
        self.assertIsNone(plan["candidate"])

    def test_cut_and_motion_spoken_routes(self):
        brief = "雨夜码头，送票的人赶到，把决定权留给等船人"
        for stage, text, consultation, role, topic in [
            ("board", "运镜一直跟到最后，看不见东西落在哪儿", "", "crew-movement", "让速度有参照，让停下有落点"),
            ("board", "镜头追着球跑，观众没看见球掉到哪里", "", "crew-movement", "让速度有参照，让停下有落点"),
            ("edit", "切到正面滑板像又跳了一次", "", "crew-editing", "快段后的方位"),
            ("edit", "换机位后运动员好像落地两遍", "", "crew-editing", "快段后的方位"),
            ("edit", "剪点两边都在空中，为什么看着像落了两次？", "conflict", "crew-editing", "快段后的方位"),
            ("edit", "上一段已经放手，下一段又按住，手跳了位置", "", "crew-continuity", "段名没变，手却跳了位置"),
            ("edit", "手松开后切回去又抓着杯子了", "", "crew-continuity", "段名没变，手却跳了位置"),
            ("board", "车头正面绕到侧面时，怎么判断还在往我这儿开？", "conflict", "craft-camera", "速度来自谁在动"),
            ("frame", "白衣服都照亮了，眼睛还藏在阴影里", "", "crew-lighting", "同一个光源要能陪动作走完"),
            ("frame", "杯沿一条亮线，杯身却像镀铬", "failed", "craft-lighting", "暗部糊成一片先判哪一层丢了"),
            ("shoot", "起幅已经贴到门上了，却要拍伸手还没碰上", "", "crew-shot", "把停稳或交焦写进单镜请求"),
            ("story", "他让她自己选，应该在手放开之前还是之后切脸？", "", "director-sequence", "说给谁听，东西先到谁手里"),
            ("board", "用柱子挡住换衣服，出来那一步脚怎么接？", "", "crew-storyboard", "回忆从动作中间进出"),
        ]:
            with self.subTest(text=text):
                kw = {"consult": consultation} if consultation else {}
                r = self.routed(brief=brief, stage=stage, problem=text, **kw)
                self.assertEqual((r["candidate"]["role"], r["candidate"]["topic"]), (role, topic))
                if role.startswith("craft-"):
                    self.assertEqual(r["expert"], role)
                else:
                    self.assertIn(role, r["crew"])
                if not consultation:
                    self.assertIsNone(r["expert"])
                if consultation and stage == "edit":
                    self.assertEqual(r["expert"], "craft-editing")
                    self.assertEqual(r["consultation"]["status"], "proposed")
                if stage == "shoot":
                    self.assertEqual(r["issue"], "execution")
                    self.assertEqual(r["execution"]["topic"], "一个镜头只写当下能发生的变化")

    def test_spoken_route_intent_and_boundaries(self):
        def ask(text, stage="edit", **kw):
            return self.routed(stage=stage, brief="送票的人在码头等船", problem=text, **kw)
        for text in ("故意重放同一次起跳", "切到正面滑板像又跳了一次，这是有意重放",
                     "不要切到滑板又跳一次的镜头", "两个人各跳了一次", "主角在台阶上练习落地",
                     "上一镜放手，第二天又按住门", "切回去已松手，不要又按住", "镜头没切，滑板像落了两次",
                     "松手后又握住杯子，这个动作在同一镜里完成"):
            with self.subTest(text=text):
                r = ask(text)
                self.assertIsNone(r["candidate"])
                self.assertIsNone(r["expert"])
        self.assertIsNone(ask("不要跟拍到底，只拍掠过", "board")["candidate"])
        self.assertIsNone(ask("刻意让白衣亮着，眼睛藏在阴影里", "frame")["candidate"])
        self.assertIsNone(ask("他让她自己选，放手后切脸？", "story", kind="ad")["candidate"])
        chrome = ask("杯沿一条亮线，杯身却像镀铬", "frame")
        self.assertIn("crew-lighting", chrome["crew"])
        self.assertIsNone(chrome["candidate"])
        self.assertIsNone(chrome["expert"])
        self.assertIn("blocked", ask("换面后好像又落地一次", locked="editing"))
        self.assertIn("blocked", ask("切回去松手之后又按住了", locked="continuity"))
        self.assertIn("blocked", ask("运镜一直跟到最后，没拍到落点", "board", locked="movement"))
        self.assertIsNone(ask("从车头绕到侧面，怎么判断车在靠近", "board", consult="conflict",
                              locked="camera")["expert"])

    def test_pain_rehearsal_and_alternative_explanations(self):
        def plan(problem, **kw):
            return self.routed(brief="她要让母亲放心", stage="board",
                               problem=problem, **kw)

        for question in ("车颠了一下她右肋疼，怎么不让母亲听出来",
                         "右膝一阵阵疼，起身之后逐渐缓解",
                         "同一个人前后几场的疼痛程度怎么表演？",
                         "她疼得说不出话", "他剧痛仍在安抚对方",
                         "旧伤一动就疼，话还得说完", "她忍痛站着，动作没有改变",
                         "说到一半肩膀突然一疼，怎么演", "拧瓶盖时手腕一疼"):
            with self.subTest(question=question):
                result = plan(question)
                self.assertIsNone(result["expert"])
                self.assertIn("crew-acting", result["crew"])
                self.assertEqual(result["candidate"]["topic"], "疼痛从哪一拍露出来")
                self.assertIn("待验证", result["candidate"]["text"])
                self.assertNotIn("母亲", result["candidate"]["text"])
                self.assertNotIn("护肋", result["candidate"]["text"])
        advice = plan("她忍痛把话说完，只看得出车颠", consult="failed")
        self.assertEqual(advice["expert"], "craft-acting")
        self.assertEqual(advice["candidate"]["topic"], "动作照常就不疼吗")
        self.assertIn("blocked", plan("她忍痛工作", locked="acting"))
        self.assertEqual(plan("她手疼时脸漂了")["issue"], "identity")
        self.assertEqual(plan("她忍痛工作，机位该放哪")["issue"], "space")
        for text in ("她心疼弟弟", "忍痛割爱", "他的悲痛怎么表演", "不要演疼痛",
                     "不再忍痛", "她手不疼，只是手冷", "疼痛已经消失", "膝盖疼已经好了", "她手抖",
                     "他喘着气扶膝", "她心痛得说不出话", "他只捂着手",
                     "她心疼得直哭", "剧痛已消退"):
            with self.subTest(text=text):
                self.assertNotEqual(plan(text)["issue"], "pain")
        other = self.routed(brief="她忍痛上工", stage="board", problem="怎么表现换班")
        self.assertNotEqual(other["issue"], "pain")

    def test_joy_rehearsal_respects_intent_and_existing_departments(self):
        def plan(problem, stage="board", **kw):
            return self.routed(brief="人物在等消息", stage=stage, problem=problem, **kw)

        for stage, question in (("board", "她终于能回家了，怎么演出高兴又忍住不笑"),
                                ("story", "他发自内心地开心，但想藏住"),
                                ("board", "她应该替姐姐高兴，画面里却看不出喜悦"),
                                ("shoot", "这份喜悦要很安静"),
                                ("board", "她笑了，怎么区分真高兴和礼貌陪笑"),
                                ("board", "高兴（开心、喜悦）"),
                                ("board", "她替他高兴，却不能让旁人察觉")):
            with self.subTest(question=question):
                result = plan(question, stage)
                self.assertEqual(result["issue"], "joy")
                self.assertIsNone(result["expert"])
                self.assertEqual(result["candidate"]["role"], "crew-acting")
                self.assertEqual(result["candidate"]["topic"], "高兴从哪一刻开始")
                self.assertIn("待验证", result["candidate"]["text"])
                for prop in ("名单", "琴键", "母亲", "围裙"):
                    self.assertNotIn(prop, result["candidate"]["text"])
        advice = plan("她明明很开心，但看上去像在应酬", consult="failed")
        self.assertEqual(advice["expert"], "craft-acting")
        self.assertEqual(advice["candidate"]["topic"], "笑了就一定高兴吗")
        self.assertEqual(plan("只看得出礼貌，看不出高兴", consult="failed")["issue"], "joy")
        self.assertIn("blocked", plan("这份喜悦怎样表演", locked="acting"))
        for text in ("她很不高兴", "他一点都不开心", "他假装开心",
                     "他高兴不起来", "他并不觉得高兴", "她不是很开心",
                     "她笑了", "她很难过但在陪笑", "别演高兴", "这场没有喜悦",
                     "她终于打开心扉", "开心果的包装", "观众看得开心", "听见看台笑声",
                     "用开心的配乐", "他笑得不太开心", "她笑着但并不高兴"):
            with self.subTest(text=text):
                self.assertNotEqual(plan(text)["issue"], "joy")
        self.assertEqual(plan("她高兴时脸漂了")["issue"], "identity")
        self.assertEqual(plan("他很开心，机位在哪")["issue"], "space")
        self.assertEqual(plan("她高兴时反应太早")["issue"], "beat")
        self.assertIn("只练一项", plan("她高兴时手疼")["blocked"])
        self.assertNotEqual(plan("她很开心", stage="edit")["issue"], "joy")
        other = self.routed(brief="她为孩子高兴", stage="board", problem="孩子在哪里")
        self.assertNotEqual(other["issue"], "joy")

    def test_sadness_is_a_single_acting_task(self):
        def plan(text, **opts):
            return self.routed(stage="board", problem=text, **opts)
        for text in ("悲伤", "他伤心但没有哭", "她很难过，手头的事情还要办完",
                     "如何表现悲痛", "告别以后的哀伤", "她悲痛得说不出话"):
            with self.subTest(text=text):
                result = plan(text)
                self.assertEqual(result["issue"], "sadness")
                self.assertEqual(result["candidate"]["topic"], "悲伤怎样改变手头的事")
        for text in ("她在流泪", "担心自己忘词", "她不难过", "别演悲伤", "她装作很伤心",
                     "观众看完很难过", "配乐太悲伤", "她只是停住了", "她并不觉得悲伤"):
            self.assertNotEqual(plan(text)["issue"], "sadness", text)
        self.assertIn("blocked", plan("练悲伤", locked="acting"))
        self.assertEqual(plan("她悲伤时脸漂了")["issue"], "identity")
        self.assertEqual(plan("难过时机位怎么放")["issue"], "space")
        self.assertEqual(plan("悲伤的反应太早")["issue"], "beat")

    def test_acting_one_lesson_at_a_time(self):
        for text in ("疼痛和喜悦", "悲伤、高兴", "父亲在忍痛，女儿很开心",
                     "她先高兴再悲伤", "悲痛与手疼", "疼痛、喜悦、悲伤"):
            result = self.routed(stage="board", problem=text)
            self.assertIsNone(result["candidate"], text)
            self.assertIn("只练一项", result["blocked"])
        for text, topic in (("忍痛为她高兴，只练喜悦", "joy"),
                            ("先高兴后悲伤，单独练悲伤", "sadness"),
                            ("手疼但不悲伤", "pain"), ("她难过，右肩不疼了", "sadness"),
                            ("高兴、开心、喜悦", "joy"), ("她假装开心，实际很伤心", "sadness")):
            result = self.routed(stage="story", problem=text, shot="别处传来悲伤的音乐")
            self.assertEqual(result["issue"], topic, text)
            self.assertNotIn("components", result["candidate"])
            self.assertNotIn("dimensions", result["candidate"])
        self.assertEqual(self.routed(stage="board", shot="右肋疼", problem="喜悦")["issue"], "joy")
        self.assertEqual(self.routed(stage="board", shot="她很难过")["issue"], "sadness")
        self.assertEqual(self.routed(stage="board", brief="练习喜悦")["issue"], "joy")
        self.assertEqual(self.routed(stage="board", shot="她肩疼", problem="怎么演")["issue"], "pain")
        for stage in ("frame", "edit"):
            self.assertNotEqual(self.routed(stage=stage, problem="她很伤心")["issue"], "sadness")

    def test_acting_cards_and_consultation_survive_projection(self):
        entry = self.invoke("read", "crew-acting", "01.performance.entrypoint.md", "2")
        for topic, filename, question, part, marker in (
            ("pain", "02.physiology/01.pain.md", "疼痛", "3.1", "道具阻力"),
            ("joy", "01.emotion/01.joy.md", "开心", "3.2", "释然"),
            ("sadness", "01.emotion/02.sadness.md", "难过", "3.3", "等待"),
        ):
            with self.subTest(topic=topic):
                doc = "methods/" + filename
                item = self.routed(stage="board", problem=question)["candidate"]
                self.assertEqual(item["role"], "crew-acting")
                self.assertIn(doc, entry)
                self.assertIn(doc, item["text"])
                self.assertIn("待验证", item["text"])
                self.assertNotIn("围裙", item["text"])
                for number, heading in enumerate(("原子能力", "工作流", "规则", "测试"), 1):
                    body = self.invoke("read", "crew-acting", doc, str(number))
                    self.assertTrue(body.startswith("## %s. %s" % (number, heading)))
                    if number == 1:
                        self.assertIn("crew.acting." + topic, body)
                        self.assertIn("待验证", body)
                    elif number == 2:
                        self.assertIn("默认练习", body)
                        self.assertEqual(sum(row.startswith("|") for row in body.splitlines()), 6)
                    elif number == 4:
                        self.assertIn("反例", body)
                        self.assertIn("换题", body)
                doc = "01.acting-consult.rules.md"
                item = self.routed(stage="board", problem=question, consult="failed")["candidate"]
                self.assertEqual(item["role"], "craft-acting")
                for text in (item["text"], self.invoke("read", "craft-acting", "01.acting-consult.entrypoint.md", "2")):
                    self.assertIn(f"{doc} 第 {part} 节", text)
                rules = self.invoke("read", "craft-acting", doc, part)
                self.assertIn(marker, rules)
                self.assertIn("待验证", rules)

    def test_acting_sources_are_separate_from_performance_directions(self):
        refs = self.root / "assets" / "roles" / "crew-acting"
        notes = (refs / "common/emotion-prompts.md").read_text(encoding="utf-8")
        for source in ("MiniMax H3", "Higgsfield", "Emotion Scale"):
            self.assertIn(source, notes)
        usage = notes.split("## 5. ", 1)[1]
        groups = re.findall(r"^- \*\*([A-Z]\d(?:、[A-Z]\d)*)。\*\* (.+)。$", usage, re.M)
        self.assertTrue(groups)
        methods = sorted((refs / "methods").glob("*/[0-9][0-9].*.md"))
        self.assertEqual(len(methods), 48)
        names = []
        for method in methods:
            body = method.read_text(encoding="utf-8")
            names.append(re.search(r"^# ([^｜\n]+)｜", body, re.M)[1])
        for tokens, row in groups:
            for name in row.split("、"):
                self.assertIn(name, names)
            for token in tokens.split("、"):
                self.assertIn("**" + token + " ", notes.split("## 3. ", 1)[0])

    def test_twelve_emotions_ship_with_executable_text_exercises(self):
        role = "crew-acting"
        entry = self.invoke("read", role, "01.performance.entrypoint.md", "2")
        prompts = self.invoke("read", role, "common/emotion-prompts.md", "1")
        self.assertIn("FL2VA", prompts)
        self.assertIn("Cinema Studio 4.0", self.invoke("read", role, "common/emotion-prompts.md", "2"))
        lessons = (
            ("喜悦", "joy"), ("悲伤", "sadness"), ("愤怒", "anger"), ("恐惧", "fear"),
            ("惊讶", "surprise"), ("厌恶", "disgust"), ("紧张", "nervousness"),
            ("委屈", "grievance"), ("失望", "disappointment"), ("羞愧", "shame"),
            ("内疚", "guilt"), ("期待", "anticipation"),
        )
        self.check_acting_lessons("01.emotion", entry, lessons)

    def test_physical_states_ship_with_executable_text_exercises(self):
        entry = self.invoke("read", "crew-acting", "01.performance.entrypoint.md", "2")
        lessons = (
            ("疼痛", "pain"), ("疲惫", "fatigue"), ("寒冷", "cold"), ("炎热", "heat"),
            ("饥饿", "hunger"), ("口渴", "thirst"), ("醉酒", "intoxication"),
            ("困倦", "drowsiness"), ("呼吸急促", "breathlessness"), ("眩晕", "dizziness"),
            ("虚弱", "weakness"), ("生理性恶心", "nausea"),
        )
        self.check_acting_lessons("02.physiology", entry, lessons)

    def test_four_technique_categories_ship_with_individual_exercises(self):
        entry = self.invoke("read", "crew-acting", "01.performance.entrypoint.md", "2")
        groups = {
            "03.expression": (
                ("笑", "smile"), ("哭", "cry"), ("眉眼变化", "brows"),
                ("嘴部变化", "lips"), ("面部紧张", "jaw"), ("表情克制", "restraint"),
            ),
            "04.gaze": (
                ("凝视", "fixation"), ("视线转移", "gaze_shift"), ("视线回避", "aversion"),
                ("目光搜索", "search"), ("失神", "blank_gaze"), ("对视", "eye_contact"),
            ),
            "05.movement": (
                ("站姿", "standing"), ("坐姿", "sitting"), ("行走", "walk"),
                ("重心变化", "balance"), ("手部动作", "hands"), ("物体受力", "load"),
            ),
            "06.dialogue": (
                ("语速", "speech_rate"), ("停顿", "pause"), ("重音", "stress"),
                ("音量控制", "volume"), ("倾听反应", "listening"), ("话轮控制", "turn_taking"),
            ),
        }
        for folder, lessons in groups.items():
            self.check_acting_lessons(folder, entry, lessons)

    def check_acting_lessons(self, category, entry, lessons):
        role = "crew-acting"
        for number, (label, issue) in enumerate(lessons, 1):
            with self.subTest(label=label):
                doc = f"methods/{category}/{number:02}.{issue}.md"
                self.assertIn(doc, entry)
                plan = self.routed(stage="board", problem=f"只练{label}")
                self.assertEqual(plan["issue"], issue)
                problem = f"让观众看出她很{label}" if category == "01.emotion" else f"只练{label}，机位固定"
                natural = self.routed(stage="shoot", problem=problem, locked="camera")
                self.assertEqual(natural["issue"], issue)
                self.assertNotIn("crew-camera", natural["crew"])
                self.assertEqual(plan["candidate"]["role"], role)
                self.assertEqual(plan["candidate"]["text"].count(doc), 1)
                body = (self.root / "assets" / "roles" / role / doc).read_text(encoding="utf-8")
                self.assertEqual(re.findall(r"^## (.+)$", body, re.M),
                                 ["1. 原子能力", "2. 工作流", "3. 规则", "4. 测试"])
                for marker in ("crew.acting." + issue, "待验证", "触发", "来源", "判断", "做法",
                               "代价与例外", "交给", "复核", "默认练习", "VF 动作段", "本场演法",
                               "辨别", "反例", "换题"):
                    self.assertIn(marker, body)
                self.assertNotRegex(body, r"Higgsfield|\bH3\b|emotion-prompts\.md|https?://")
                # Each direct method must carry its own direction and countercheck.
                workflow = body.split("## 2. 工作流", 1)[1].split("## 3. 规则", 1)[0]
                checks = body.split("## 4. 测试", 1)[1]
                if category in ("01.emotion", "02.physiology") or issue == "blank_gaze":
                    expected = ("分寸对照", "强弱复核")
                    self.assertRegex(workflow, r"分寸对照。[^\n]+轻，[^\n]+中，[^\n]+强，")
                elif category == "03.expression" or issue in ("speech_rate", "pause", "stress", "volume"):
                    expected = ("表现分寸", "分寸复核")
                else:
                    expected = ("动作关系", "关系复核")
                self.assertEqual(re.findall(r"^\*\*(分寸对照|表现分寸|动作关系)。\*\* .+", workflow, re.M),
                                 [expected[0]])
                self.assertEqual(re.findall(r"^- \*\*(强弱复核|分寸复核|关系复核)。\*\* .+", checks, re.M),
                                 [expected[1]])
                self.assertEqual(sum(line.startswith("|") for line in body.splitlines()), 6)
                # Some emotions use a counterfactual rather than a change of timing.
                contrast = "时点对照"
                if category == "01.emotion" and issue != "joy":
                    contrast = "去掉眼泪" if issue == "sadness" else "对照"
                for marker in (contrast, "反例", "换题", "裁切复核"):
                    self.assertIn(f"**{marker}。**", checks)
                for marker in ("身体中全景", "眼神与呼吸近景", "面部特写", "对手戏"):
                    self.assertIn(marker, body)
                self.assertNotEqual(self.routed(stage="board", problem="别演" + label)["issue"], issue)

    def test_single_design_from_plain_requests(self):
        for problem, issue, card in (
                ("让她表现得很开心", "joy", "01.emotion/01.joy.md"),
                ("她很悲伤，但不能哭", "sadness", "01.emotion/02.sadness.md"),
                ("她刚刚受伤，走路很疼", "pain", "02.physiology/01.pain.md"),
                ("她受了伤，很疼", "pain", "02.physiology/01.pain.md"),
                ("她受伤了，走两步就疼", "pain", "02.physiology/01.pain.md"),
                ("让她走路时很疼", "pain", "02.physiology/01.pain.md"),
                ("让她表现出疼痛，但不想让别人发现", "pain", "02.physiology/01.pain.md"),
                ("她病后没有力气梳头", "weakness", "02.physiology/11.weakness.md"),
                ("她很高兴，只调整表情克制", "restraint", "03.expression/06.restraint.md"),
                ("不要修改人物，只调整眼神，改为对视", "eye_contact", "04.gaze/06.eye_contact.md"),
                ("请把她的眼神改为凝视", "fixation", "04.gaze/01.fixation.md"),
                ("只调整眼神为凝视", "fixation", "04.gaze/01.fixation.md"),
                ("只调整眼神，抬眼看他", "gaze_shift", "04.gaze/02.gaze_shift.md"),
                ("她刚刚受伤，走路很疼，只练行走", "walk", "05.movement/03.walk.md"),
                ("只调整话轮控制", "turn_taking", "06.dialogue/06.turn_taking.md")):
            with self.subTest(problem=problem):
                result = self.routed(stage="shoot", problem=problem)
                self.assertEqual(result["issue"], issue)
                card_text = result["candidate"]["text"]
                self.assertEqual(result["candidate"]["role"], "crew-acting")
                self.assertIn(f"只读 methods/{card} 第 1 至 4 节", card_text)
                self.assertNotIn("01.performance.", card_text)
        for problem, keyword in (("她突然感觉恶心", "反胃"), ("请表现出恶心", "反胃"),
                                 ("不要修改人物，只调整眼神", "看向谁"),
                                 ("她很高兴，只调整眼神", "看向谁"), ("只调整眼神，人物不动", "看向谁")):
            result = self.routed(stage="shoot", problem=problem)
            self.assertIsNone(result["candidate"], problem)
            self.assertIn(keyword, result["blocked"])
        for problem in ("她走路不疼", "走路很痛快", "她刚受伤，走路时很心疼他"):
            self.assertNotEqual(self.routed(stage="story", problem=problem)["issue"], "pain")
        self.assertEqual(self.routed(stage="board", problem="眼神方向该怎么画")["issue"], "gaze")

    def test_one_acting_goal_can_have_several_visible_reactions(self):
        for problem, expected in (
                ("让她疼得皱眉、收手", "pain"),
                ("让她右手腕一疼就皱眉并收手", "pain"),
                ("让她表现疼痛时皱眉并收手", "pain"),
                ("让她用皱眉和收手表现疼痛", "pain"),
                ("让她皱眉、收手来表现疼痛", "pain"),
                ("让她疼得呼吸急促、皱眉并收手", "pain"),
                ("她紧张得呼吸急促", "nervousness"),
                ("她疼得呼吸急促，只练呼吸急促", "breathlessness"),
                ("她很疼，只调一下手部动作", "hands"),
                ("让她开心地笑起来", "joy"),
                ("让她高兴得抬眼笑了", "joy"),
                ("让她悲伤地哭起来", "sadness"),
                ("让她含泪表现出喜悦", "joy"),
                ("让她紧张得咬唇", "nervousness"),
                ("让她悲伤时面部紧张", "sadness"),
                ("她疼得皱眉，表情不变，只练收手", "hands"),
                ("她开心地抬眼笑起来，只改抬眼时机", "gaze_shift"),
                ("只练忍笑，保留她的喜悦", "restraint")):
            with self.subTest(problem=problem):
                plan = self.routed(stage="shoot", problem=problem)
                self.assertNotIn("blocked", plan)
                self.assertEqual(plan["issue"], expected)
                self.assertEqual(plan["candidate"]["role"], "crew-acting")
                paths = re.findall(r"只读 methods/(\S+\.md)", plan["candidate"]["text"])
                self.assertEqual([Path(p).stem.split(".")[-1] for p in paths], [expected])
        for problem in ("喜悦和微笑分别练", "请分别练疼痛和皱眉", "只练疼痛和手部动作",
                        "让她开心地笑，另外练抬眼", "让她疼得皱眉，另练收手",
                        "她觉得呼吸急促还很紧张", "让她高兴地笑又让他抬眼",
                        "只练喜悦和面部紧张", "让她疼痛和皱眉都表现出来",
                        "让她开心地笑起来，同时练停顿", "让她高兴得笑了，他难过得哭了"):
            with self.subTest(problem=problem):
                plan = self.routed(stage="shoot", problem=problem)
                self.assertIsNone(plan["candidate"])
                self.assertIn("只练一项", plan["blocked"])
        for problem in ("她皱眉、收手", "她心疼得皱眉", "她假装疼痛时皱眉"):
            self.assertNotEqual(self.routed(stage="shoot", problem=problem)["issue"], "pain")
        for problem, expected in (("让她疼得皱眉，脸漂了", "identity"),
                                  ("让她开心地笑起来，机位在哪", "space")):
            self.assertEqual(self.routed(stage="board", problem=problem)["issue"], expected)
        locked = self.routed(stage="shoot", problem="让她疼得皱眉并收手", locked="acting")
        self.assertIsNone(locked["candidate"])
        self.assertIn("锁定", locked["blocked"])

    def test_body_state_context_and_single_exercise(self):
        for text, issue in (("让观众看出她累得抬不起手", "fatigue"), ("她冻得发抖", "cold"),
                            ("她热得想吹风", "heat"), ("她肚子饿了", "hunger"),
                            ("她渴得想喝水", "thirst"), ("她喝醉了", "intoxication"),
                            ("她在打瞌睡", "drowsiness"), ("他气喘吁吁，原台词不变", "breathlessness"),
                            ("让观众看出她感到眩晕", "dizziness"), ("她头晕目眩", "dizziness"),
                            ("她累又困，只练困倦", "drowsiness"), ("她没喝醉，只练眩晕", "dizziness"),
                            ("天气炎热，她感到口渴", "thirst"), ("她很累", "fatigue"),
                            ("只练冷", "cold"), ("她觉得很热", "heat"), ("她一阵发晕", "dizziness"),
                            ("两人同框，她很害怕，只练他的呼吸急促", "breathlessness")):
            self.assertEqual(self.routed(stage="shoot", problem=text)["issue"], issue, text)
        for text in ("她又累又困", "她又冷又饿", "她头晕又口渴", "忍痛又疲惫", "她很紧张，呼吸急促"):
            result = self.routed(stage="story", problem=text)
            self.assertIsNone(result["candidate"], text)
            self.assertIn("只练一项", result["blocked"], text)
        for text in ("寒冷的冬夜", "天气炎热", "屋里很闷热", "运镜令人眩晕", "镜头让观众眩晕",
                     "她没有喝醉", "他假装喝醉", "她并不口渴", "眩晕已经缓解", "他不再犯困",
                     "观众看得头晕", "画面很冷", "她热情地递水", "她陷入困境", "渴望回家",
                     "镜头发晕", "视觉疲劳", "炎热的夏日", "她不再觉得口渴", "她没有感到很冷",
                     "她端起水杯", "她闭了下眼", "他深吸一口气", "她在揉手腕", "饥饿营销"):
            result = self.routed(stage="board", problem=text)
            self.assertNotIn("methods/02.physiology/", (result["candidate"] or {}).get("text", ""), text)
        self.assertIn("blocked", self.routed(stage="shoot", problem="只练眩晕", locked="acting"))
        for problem, issue in (("只练醉酒，脸漂了", "identity"), ("寒冷时机位在哪", "space"),
                               ("只练饥饿，反应太早", "beat")):
            self.assertEqual(self.routed(stage="shoot", problem=problem)["issue"], issue, problem)

    def test_strength_and_nausea_require_physical_context(self):
        for problem, expected in (
                ("她病后身体虚弱，机位不变", "weakness"), ("他四肢乏力", "weakness"),
                ("她没有力气举手", "weakness"), ("让观众看出她浑身无力", "weakness"),
                ("她很虚弱，只练疲惫", "fatigue"), ("她很疲惫，只练虚弱", "weakness"),
                ("她说自己一阵反胃", "nausea"), ("胃里翻腾怎么演", "nausea"),
                ("她有点恶心想吐", "nausea"), ("她反胃，只练眩晕", "dizziness"),
                ("她很厌恶对方，只练生理性恶心", "nausea"), ("她只觉得反感，并不反胃", "disgust"),
                ("只练虚弱，脸漂了", "identity"), ("生理性恶心时机位在哪", "space"),
                ("只练反胃，反应太早", "beat")):
            self.assertEqual(self.routed(stage="shoot", problem=problem)["issue"], expected, problem)
        for problem in ("剧情乏力", "信号很虚弱", "她的声音很虚弱", "她没有力气再争辩", "她假装虚弱",
                        "虚弱已经消失", "她扶着桌子", "她抿嘴低头", "观众看了想吐", "她想吐槽",
                        "我想吐露心声", "剧情令人反胃", "镜头看得我想吐", "她不想吐", "她并未反胃",
                        "她的反胃已经缓解", "她刚才反胃，现在好了", "她之前虚弱，如今已经恢复",
                        "她只是假装反胃", "不要演生理性恶心"):
            plan = self.routed(stage="board", problem=problem)
            self.assertNotIn(plan["issue"], {"weakness", "nausea"}, problem)
        for problem in ("恶心", "只练恶心", "她觉得恶心", "恶心怎么演"):
            plan = self.routed(stage="shoot", problem=problem)
            self.assertIsNone(plan["candidate"])
            self.assertIn("身体反胃", plan["blocked"])
            self.assertIn("反感", plan["blocked"])
        for problem in ("只练疲惫和虚弱", "她眩晕又想吐", "只练生理性恶心和厌恶"):
            plan = self.routed(stage="story", problem=problem)
            self.assertIsNone(plan["candidate"])
            self.assertIn("只练一项", plan["blocked"])
        for problem in ("只练虚弱", "只练反胃"):
            plan = self.routed(stage="shoot", problem=problem, locked="acting")
            self.assertIsNone(plan["candidate"])
            self.assertIn("锁定", plan["blocked"])

    def test_actor_intent_and_preserved_constraints(self):
        for problem, expected in (
                ("让观众看出她很失望", "disappointment"),
                ("让观众看出小林很失望", "disappointment"),
                ("希望观众能看出来她在忍痛", "pain"),
                ("让观众看出她的悲伤，但台词保持原样", "sadness"),
                ("让观众看出她的悲伤，不能改台词", "sadness"),
                ("她很失望，机位和台词都不变", "disappointment"),
                ("只练失望，机位固定。", "disappointment"),
                ("她很失望，但台词保持原样。", "disappointment"),
                ("她很失望，镜头固定，配乐不变", "disappointment"),
                ("两个人同框，他在生气，只练她的恐惧", "fear"),
                ("不要笑但要看出她很开心", "joy"),
                ("她很失望，只改表演，别改机位。", "disappointment"),
                ("表演再克制一点", "disappointment"),
                ("再克制一点", "disappointment"),
                ("怎么演得自然一点", "disappointment")):
            with self.subTest(problem=problem):
                result = self.routed(stage="shoot", problem=problem, shot="她很失望地收笔。")
                self.assertEqual(result["issue"], expected)
                self.assertEqual(result["candidate"]["role"], "crew-acting")
        for problem in ("让观众紧张", "观众看完很失望", "让观众看得开心", "观众觉得疼痛",
                        "让观众看出她不开心", "不要让观众看出她很失望", "她让观众感到悲伤",
                        "别让观众看出她很失望", "让观众感到紧张"):
            result = self.routed(stage="shoot", problem=problem, shot="她很失望")
            self.assertNotIn("crew-acting", result["crew"], problem)
        for problem, issue in (("只练失望，机位在哪", "space"), ("她很失望，机位固定吗", "space"),
                               ("她很开心，但台词怎么写", "dialogue"),
                               ("只练喜悦，脸漂了", "identity"), ("她很失望，反应太早", "beat")):
            self.assertEqual(self.routed(stage="shoot", problem=problem)["issue"], issue, problem)
        self.assertIn("blocked", self.routed(stage="shoot", problem="只练失望，机位固定", locked="acting"))

    def test_single_acting_exercises_transfer_to_other_shots(self):
        # Different tasks from the default lessons. No model call or synthetic sign-off.
        cases = (
            ("让观众看出她在忍痛", "pain", "鞋和台阶同框", "右膝旧伤，左脚在上一级。",
             "右脚试着承重后，她把重心移回左脚。", "右腕"),
            ("她很开心，台词不变", "joy", "侧面近景", "她独自在洗衣房哼歌。",
             "曲子唱完，她又轻轻哼起开头两个音。", "名单"),
            ("只练悲伤，机位固定", "sadness", "面部特写", "从前每次散场她都喊已离队的领舞。",
             "散场铃响，她刚做出领舞名字的起音便无声合唇。", "击掌"),
            ("表现她的失望", "disappointment", "正面中景", "她朝站口的来人抬起手。",
             "来人走出暗处，她认清来人后把招到一半的手放回身侧。", "笔帽"),
            ("让观众看出她很生气，机位固定", "anger", "正面中景", "她一直替队友举着两人共同夺得的奖杯。",
             "队友再次说是独自夺冠后，她把奖杯放回自己面前的台座。", "第三张纸"),
            ("她很害怕，台词不变", "fear", "侧面全景", "她正要走进空车厢深处，身后是敞开的车门。",
             "车窗里那道人影再次随她移动，她把迈出的脚撤回车门内侧。", "走廊"),
            ("只练惊讶", "surprise", "脸与镜面同框", "她认定画室里只有自己，正向镜子俯身。",
             "镜中第二个人的脸刚露全，她的前倾停在半途。", "证书"),
            ("她感到反感，不能改台词", "disgust", "双手近景", "她在帮人把新标签贴到罐子上。",
             "看清新标签遮住了过期日期后，她把拈起的下一张放回底纸。", "杯子"),
            ("让观众看出她很紧张", "nervousness", "眼部近景", "她已对过候场顺序，目光落回台口。",
             "广播再次读出相同顺序，她又向侧幕的顺序表看了一次，视线回到台口。", "号码条"),
            ("她觉得委屈", "grievance", "半身近景", "大家说她没值夜，交班本正要合上。",
             "听见散会时，她把交班本翻回自己签过的那页，摊在桌上。", "回执"),
            ("只练羞愧", "shame", "面部特写", "她抢过搭档的话头，刚才那段采访漏录了。",
             "从监视器里看见搭档仍保持着开口的姿势，她收住起音，抬眼迎向搭档。", "嘉宾"),
            ("她很内疚，机位和台词都不变", "guilt", "侧面中景", "她抢过搭档的话头，刚才那段采访漏录了。",
             "看到空白音轨后，她把话筒转回搭档那侧，手离开支架。", "工具"),
            ("让观众看出她很期待", "anticipation", "肩后近景", "她盼着孩子像往常一样在睡前打来视频电话。",
             "约好的时间一到，她把手机支到能照见自己的角度，屏幕仍未亮起。", "第四下"),
            ("只练疲惫", "fatigue", "正面中景", "她坐着排练，上一段结束把谱夹放在膝上。",
             "指挥预备下一段时，她已看向指挥，稍停才重新抬谱。", "纸箱"),
            ("她觉得很冷", "cold", "双手近景", "她从口袋伸出右手，在户外登记簿签名。",
             "笔一放回笔座，她立即把右手收回原来的口袋。", "杯壁"),
            ("只练炎热", "heat", "手部近景", "她在树荫下写字，日光逐渐移到手背。",
             "阳光落在左手背时，她把左手挪进树影，右手继续写字。", "清单"),
            ("只练饥饿", "hunger", "固定中景", "她给全桌分面，自己的筷子还悬在碗上。",
             "最后一碗递稳，她立刻把筷子落进自己碗里。", "馒头"),
            ("只练口渴", "thirst", "手部近景", "她在山路边打开地图，水壶就在手边。",
             "第一道折痕刚打开，她先把水壶举到唇边，壶一落就继续展开地图。", "回答"),
            ("只练醉酒", "intoxication", "侧面中景", "她坐在门厅的矮凳上，伸手挂帽子。",
             "帽檐擦过挂钩，她沿着底板把帽子送回钩上才放手。", "杯垫"),
            ("只练困倦", "drowsiness", "俯拍近景", "她正在逐格听写号码，刚漏掉一组。",
             "下一声提示响起，她的笔回到上一格边缘，隔开一格继续写。", "行首"),
            ("只练呼吸急促", "breathlessness", "半身近景", "她刚从走廊赶来，原话是门开了，快走。",
             "她说到“了”后短收一下，在原来允许的空隙后接清“快走”。", "人在里面"),
            ("只练眩晕", "dizziness", "半身中景", "她坐在窗边，右手停在袖口。",
             "她先看稳窗框的竖边，再把袖扣扣上。", "桌角"),
            ("只练虚弱", "weakness", "上身中景", "她病后第一次梳头，右手握着一把轻木梳。",
             "她把梳子抬到耳边，右臂渐渐垂下，左手托住右前臂后，梳子才够到头顶。", "号码牌"),
            ("只练生理性恶心", "nausea", "口部与双手近景", "她正系围巾，胃里又一阵翻腾。",
             "围巾的活结系到一半，她双手停住，合唇轻咽一下，才把原来的结系完。", "船票"),
            ("只练礼貌笑", "smile", "电梯中景", "她替客人留住了即将关闭的电梯门。",
             "客人颔首后，她回以短暂的笑，手离开按钮时嘴角回平。", "翻谱"),
            ("只练低声啜泣", "cry", "车窗侧脸特写", "她右颊已经有一道泪痕，窗外站牌渐远。",
             "站牌离开视野时，她低低啜泣一声，右颊的泪痕还在。", "留言"),
            ("怎么演挑眉", "brows", "正面近景", "她知道这枚邮戳本该来自本地。",
             "她认出异地邮戳后只抬了左眉，头部保持原角度。", "报数"),
            ("练习抿嘴", "lips", "唇部特写", "她原本准备吹灭生日蜡烛。",
             "烛火自己熄灭，她把刚噘起的双唇轻轻抿在一起。", "名单"),
            ("单练下颌绷紧", "jaw", "侧面近景", "她的下颌自然放松，正听电话。",
             "对方要求立刻搬走时，她的腮侧轮廓收紧，嘴角不动。", "提示灯"),
            ("她很高兴，只练忍笑", "restraint", "面部特写", "她藏好生日礼物，嘴角已微微上扬。",
             "孩子的脚步声停在门外，她在门打开前收住笑意，嘴角回平。", "名牌"),
            ("让她盯住那个按钮", "fixation", "侧面近景", "她在等抢答按钮亮起。",
             "身后传来掌声，她仍盯着按钮，直到按钮亮起才眨眼。", "红灯"),
            ("练抬眼", "gaze_shift", "侧面中景", "她从楼道看向楼下出口。",
             "楼上门锁响起，她抬眼转看已知的上层门口。", "菜单"),
            ("她怎么回避对视", "aversion", "双人近景", "她已经听完问题，正在看提问者。",
             "提问者等她回答时，她把目光从对方脸上移到桌面空处。", "登记本"),
            ("练扫视", "search", "正面中景", "她在等候区按颜色找红色背包。",
             "她先扫过两张长凳，看到第三张长凳下的红背包才停住。", "白结"),
            ("练一下回神", "blank_gaze", "肩上近景", "她一直看着传送带上的箱子。",
             "箱子移出后她仍望着旧位置，直到广播叫到她才回过神。", "地图"),
            ("让两人练习四目相接", "eye_contact", "双人中景", "姐姐先看过来，她低头系鞋带。",
             "她系好后抬眼迎上仍在看她的姐姐，两人目光短暂相接。", "琴师"),
            ("练站姿", "standing", "正面全景", "她在画室门内准备迎接来客。",
             "客人进门时她保持双脚均匀承重，上身舒展，脚位没变。", "站台"),
            ("请排一下她的坐姿", "sitting", "侧面全景", "她已坐在沙发上看比赛。",
             "决胜分开打时她背离靠垫向前倾，臀部仍贴着坐垫。", "候诊"),
            ("怎么演走路", "walk", "低机位中景", "她在人行道上走向公交车。",
             "公交车到站后她的步频加快，步幅和方向不变。", "走廊"),
            ("只练起身", "balance", "全身侧景", "她坐在公园长椅边，双脚平放在地上。",
             "班车靠站，她上身前移，双脚接住重量后才离开椅面，在原处站稳。", "低凳"),
            ("练松手", "hands", "右手特写", "她右手扶着钢琴的谱架，锁扣还没合上。",
             "锁扣合上后，她的右手逐指松开，最后离开谱架的是食指。", "硬卡"),
            ("怎么演托举", "load", "侧面中景", "她托着托盘，台面上有一块空位。",
             "托盘底部完全落到台面之后她才卸下手腕上的力。", "画册"),
            ("演员的语速怎么调", "speech_rate", "面部近景", "她在直播间讲解最后一步，原话是转一圈，停三秒。",
             "她照常说“转一圈”，放慢说清“停三秒”。", "三栋"),
            ("台词的停顿怎么处理", "pause", "固定近景", "她打电话时说“请记好，密码是蓝色”。",
             "她说完“请记好”等到原有的落笔声，再接“密码是蓝色”。", "钥匙"),
            ("把这段对白的重音改一下", "stress", "中近景", "对方以为她要坐晚班车，她的原话是“我坐早班”。",
             "她说“我坐早班”时只重读“早”，句尾不加音量。", "北站"),
            ("练习轻声说话", "volume", "固定近景", "她和同伴在婴儿床旁，原话是“慢点走”。",
             "同伴靠近后，她压低声音说“慢点走”，最后的“走”仍清楚。", "邻座"),
            ("只练听者反应", "listening", "手部近景", "她按调度通知整理要发出的信，原话是“这封改寄南站”。",
             "听清“南站”后她才把信移到南站的格子。", "第二份"),
            ("只练抢话", "turn_taking", "双人侧景", "母亲说“明天再谈”，她原定插话“现在就说”。",
             "母亲的“谈”还未收完，她按原稿插入“现在就说”。", "你还去吗"),
        )
        self.assertEqual(len({case[1] for case in cases}), 48)
        for problem, issue, framing, opening, change, excluded in cases:
            with self.subTest(issue=issue):
                result = self.routed(stage="shoot", problem=problem, shot=opening, locked="camera")
                self.assertEqual(result["issue"], issue)
                card = re.search(r"methods/[\w./-]+\.md", result["candidate"]["text"])[0]
                lesson = self.invoke("read", "crew-acting", card, "2")
                self.assertIn(excluded, lesson, "Excluded cue missing from source exercise")
                for item in ("面部特写", "眼神与呼吸近景", "身体中全景", "对手戏", "VF 动作段",
                             "本场演法", "辨别"):
                    self.assertIn(item, lesson)
                self.assertRegex(lesson, r"(?m)^\*\*本场演法。\*\* [^\n]{12,}")
                self.assertRegex(lesson, r"(?m)^\*\*辨别。\*\* [^\n]*？")
                self.assertRegex(lesson, r"(?m)^> [A-Z].+\.$")
                self.assertIn("裁切复核", self.invoke("read", "crew-acting", card, "4"))
                self.assertNotIn("crew-camera", result["crew"])
                # Compile with the extracted CLI, using only text and placeholder reference IDs.
                events = [dict(id="start", description=opening), dict(id="move", description=change)]
                direction = dict(purpose="交接一处变化", performance="保留起幅姿态", camera=framing,
                                 edit="到动作落点切出", events=events)
                binding = dict(camera_id="C", space_sha256="a"*64)
                refs = dict(view=dict(role="camera_frame", sha256="b"*64, **binding),
                            light=dict(role="lighting", sha256="c"*64, **binding))
                # Dual shots need the listener's own place in the signed cast.
                partner = {"aversion": "提问者", "eye_contact": "姐姐", "turn_taking": "母亲"}.get(issue)
                self.assertEqual("双人" in framing, bool(partner))
                cast = {"她": dict(biography_sha256="d"*64, revision="R1", scene_intent="继续手头的事")}
                if partner:
                    self.assertIn(partner, opening)
                    cast[partner] = dict(biography_sha256="9"*64, revision="R1", scene_intent="保持既定的对手反应")
                entry = dict(direction=direction, camera="C", space_sha256="a"*64, actors={p: {} for p in cast},
                             offscreen_cast=[], references=refs, camera_frames=["view"], lighting_preview="light",
                             narrative_cast=cast)
                index = dict(version=3, book_sha256="e"*64, shots={"S1": entry})
                intent = dict(id="S1", book_sha256=index["book_sha256"], first_frame_sha256="f"*64,
                              summary="单项练习", sound="原场声音", music="N/A",
                              acting_event_id="move", beats=[opening, change])
                rows = [dict(key="start", sha256="f"*64)]
                rows += [dict(key=k, sha256=v["sha256"]) for k, v in refs.items()]
                for number, row in enumerate(rows, 1):
                    row["artifact_id"] = f"vfa1_01900000-0000-7000-8000-{number:012d}"
                slots = [dict(artifact_id=row["artifact_id"], purpose="first_frame" if i == 0 else row["key"])
                         for i, row in enumerate(rows)]
                template = dict(route="h3-singularity", model="minimax-h3-ref2va", quality_profile="du-0",
                                mode="reference_to_video", image_guidance="first_frame", references=dict(images=slots))
                mapping = dict(reference_mapping=[dict(artifact_id=row["artifact_id"], tag=f"<Picture {i}>")
                                                  for i, row in enumerate(rows, 1)])
                args = []
                for i, obj in enumerate((intent, template, mapping, rows, index)):
                    path = self.base / f"exercise-{i}.json"
                    path.write_text(json.dumps(obj), encoding="utf-8")
                    args.append(str(path))
                request = json.loads(self.invoke("compile", *args))
                prompt = request["prompt"]
                self.assertIn(framing, prompt)
                for person in cast:
                    self.assertIn(f"{person}（画内）", prompt)
                self.assertEqual(prompt.count(change), 1)
                self.assertLess(prompt.index(opening), prompt.index(change))
                self.assertNotIn(excluded, prompt)
                self.assertNotIn("acting_event_id", json.dumps(request))
                self.assertIn("她", change)
                for wrong in ([change, opening], [opening, change.replace("她", "他", 1)]):
                    intent["beats"] = wrong
                    Path(args[0]).write_text(json.dumps(intent), encoding="utf-8")
                    self.assertIn("acting handoff", self.invoke("compile", *args, ok=False))

    def test_acting_techniques_need_a_request_and_respect_other_departments(self):
        for text, expected in (
                ("她很高兴，只练忍笑", "restraint"), ("她没笑，怎么演高兴", "joy"),
                ("她有点紧张，只练面部紧张", "jaw"), ("她很紧张，台词不变", "nervousness"),
                ("不练视线转移，只练喜悦", "joy"), ("只练寒冷，不练目光搜索", "cold"),
                ("只练眼神回避", "aversion"), ("她有视线回避的动作，只练疼痛", "pain"),
                ("只练喜悦，视线方向该怎么画", "gaze"), ("只练对视，台词抢话", "execution"),
                ("只练视线转移，轴线在哪", "space"), ("只练视线转移，轴线保持不变", "gaze_shift"),
                ("只练忍泪", "restraint"), ("忍住不哭怎么演", "restraint"), ("我想练怎么落泪", "cry"),
                ("请把语速放慢一点", "speech_rate"), ("她不想练哭，只练视线回避", "aversion"),
                ("这镜我想要微笑，不要哭", "smile"), ("本镜只练一项，笑", "smile"),
                ("把重音放在明天", "stress"), ("这段我希望她说慢一点", "speech_rate"),
                ("两人同框，只练眼神交流", "eye_contact"), ("只练视线转移，机位固定", "gaze_shift"),
                ("这段对白的停顿怎么处理", "pause"), ("只练眼神交流，怎么切正反打", "cut"),
                ("只练对视，机位该在哪", "space"), ("只练抬眼，脸漂了", "identity"),
                ("只练手部动作，反应太早", "beat"), ("只练接话，台词怎么改", "dialogue"),
                ("只练音量控制，原声听不清", "sound"), ("只练眉眼变化，身份漂移", "identity"),
                ("她在看谁，眼神方向该怎么画", "gaze")):
            with self.subTest(text=text):
                self.assertEqual(self.routed(stage="shoot", problem=text)["issue"], expected)
        for text in ("只练笑和哭", "只练凝视和视线回避", "单练手部动作、物体受力", "练习语速和重音",
                     "只练喜悦和微笑", "只练喜悦和忍住不笑", "只练眩晕与重心变化"):
            plan = self.routed(stage="board", problem=text)
            self.assertIsNone(plan["candidate"], text)
            self.assertIn("只练一项", plan["blocked"], text)
        for text in ("她笑了", "听到一声冷笑", "她哭着走路", "她在练琴时笑了", "她熟练地走路",
                     "教练站立不动", "她在演出中笑了", "演出结束后她哭了", "她在表演中微笑", "他在试演中走路",
                     "她只是抬眼", "观众都笑了", "请保持她的表演，笑容不要改",
                     "不要练对视", "她不想笑怎么演", "镜头停顿怎么处理", "对白音轨的音量怎么调",
                     "调整构图重心", "调整配乐重音", "请调整定妆表情图的嘴部变化", "镜头扫视房间"):
            plan = self.routed(stage="shoot", problem=text)
            self.assertNotIn("methods/", (plan["candidate"] or {}).get("text", ""), text)
        for query in ("只练礼貌笑", "只练对视", "只练坐姿", "只练语速"):
            self.assertIn("blocked", self.routed(stage="shoot", problem=query, locked="acting"))
            for stage in ("frame", "edit"):
                result = self.routed(stage=stage, problem=query)
                self.assertNotIn("crew-acting", result["crew"])

    def test_acting_new_emotions_preserve_boundaries(self):
        for text, issue in (("她感到惭愧", "shame"), ("他很自责", "guilt"),
                            ("她先期盼后失望，这次只练失落", "disappointment"),
                            ("她强装镇定，其实很害怕", "fear"), ("忐忑、焦虑", "nervousness"),
                            ("他不再生气，反而感到委屈", "grievance"),
                            ("期待落空后很失望", "disappointment"), ("她害怕同伴生气", "fear"),
                            ("她期待看到同伴", "anticipation")):
            self.assertEqual(self.routed(stage="shoot", problem=text)["issue"], issue, text)
        for text in ("既羞愧又内疚", "他很愤怒，她很害怕", "忍痛装作镇定，内心紧张",
                     "先期待后失望", "她又吃惊又反感"):
            result = self.routed(stage="story", problem=text)
            self.assertIsNone(result["candidate"])
            self.assertIn("只练一项", result["blocked"])
        for text in ("工期很紧张", "配乐营造紧张气氛", "镜头充满生气", "她只是收手",
                     "她佯装吃惊", "他并不感到羞愧", "让观众害怕", "委屈你了",
                     "我很期待看到成片", "很期待看成片", "担心他生气", "预算紧张", "双手的肌肉紧张"):
            result = self.routed(stage="board", problem=text)
            self.assertNotIn("methods/01.emotion/", (result["candidate"] or {}).get("text", ""), text)
        self.assertIn("blocked", self.routed(stage="board", problem="只练内疚", locked="acting"))
        self.assertEqual(self.routed(stage="shoot", problem="惊讶时脸漂了")["issue"], "identity")
        self.assertEqual(self.routed(stage="board", problem="愤怒时机位在哪")["issue"], "space")
        self.assertEqual(self.routed(stage="board", problem="恐惧的反应太早")["issue"], "beat")

    def test_acting_category_index_matches_published_methods(self):
        role = "crew-acting"
        refs = set(json.loads(self.invoke("role", role))["references"])
        index = self.invoke("read", role, "01.performance.category.md", "1")
        groups = {
            "01.emotion": ("emotion.md", "冲突与防御"),
            "02.physiology": ("01.pain.md", "crew.acting.pain"),
            "03.expression": ("expression-vocabulary.md", "眼睑、眨眼与泪线"),
            "04.gaze": ("gaze-vocabulary.md", "等待与重新对视"),
            "05.movement": ("physical-duet.md", "从眼前要办的事选动作"),
            "06.dialogue": ("negotiation.md", "crew.acting.reply"),
        }
        self.assertEqual({doc.split("/")[1] for doc in refs if doc.startswith("methods/")}, set(groups))
        for group, (name, marker) in groups.items():
            with self.subTest(group=group):
                doc = f"methods/{group}/{name}"
                self.assertIn(doc, refs)
                self.assertIn(doc, index)
                self.assertIn(marker, self.invoke("read", role, doc, "1"))
        self.assertFalse(any(doc.startswith("archive/") or doc.endswith(".bak") for doc in refs))
        self.assertNotIn("眼神一", self.invoke("read", role, "methods/03.expression/expression-vocabulary.md", "1"))

    def test_acting_legacy_methods_remain_available_without_backup(self):
        refs = json.loads(self.invoke("role", "crew-acting"))["references"]
        self.assertFalse(any("backup" in f for f in refs))
        self.assertFalse((self.root / "scripts/acting.py").exists())
        for role in ("crew-acting", "craft-acting"):
            self.assertEqual(json.loads(self.invoke("find", role, "合排"))["matches"], 0)
        for n, marker in (("3.1", "说前在做什么"), ("3.3", "眼神落点"),
                          ("3.4", "剪点"), ("3.5", "控制权"), ("3.6", "商品")):
            self.assertIn(marker, self.invoke("read", "crew-acting", "01.performance.workflow.md", n))
        for n, markers in (("2", ("母亲只听声音", "轻疼就停", "剧痛仍完成")),
                           ("3", ("固定笑容", "合奏"))):
            body = self.invoke("read", "crew-acting", "01.performance.acceptance.md", n)
            for marker in markers:
                self.assertIn(marker, body)

    def check_numbered_drills(self, role, prefix, groups, stages, scope=None):
        from collections import Counter
        from types import SimpleNamespace
        sys.path.insert(0, str(self.root / "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import routing, vf

        base = self.root / "assets" / "roles" / role
        src = build.SK / ("verdantflare-" + role)
        manifest = json.loads((self.root / "manifest.json").read_text())
        home = (src / "SKILL.md").read_text()
        paths = re.findall(r"\[([^\]]+)\]\(references/(methods/\d{2}\.[^/]+/\d{2}\.[^)]+\.md)\)", home)
        self.assertEqual(len(set(n for n, _ in paths)), sum(groups))
        self.assertEqual(Counter(int(path.split("/")[1][:2]) for _, path in paths),
                         dict(enumerate(groups, 1)))
        self.assertCountEqual([path for _, path in paths],
                              [p.relative_to(base).as_posix() for p in (base / "methods").rglob("*.md")])
        if scope:
            paths = [(name, p) for name, p in paths if int(p.split("/")[1][:2]) in scope]
        titles = [topic for topic, _, _ in routing.topics(vf.LIB, role)]
        indexed = [topic[len(prefix):] for topic in titles if topic.startswith(prefix)]
        self.assertCountEqual(indexed, [name for name, _ in paths])
        for name, path in paths:
            with self.subTest(method=name):
                # Short labels can tie with longer titles in text-only consumers.
                self.assertEqual(next(t for t in titles if name in t), prefix + name)
                text = (base / path).read_text()
                self.assertIn("# " + name + "｜", text)
                self.assertIn("编号：`" + role.replace("-", ".") + "." + Path(path).stem[3:] + "`", text)
                for sec, title in enumerate(["原子能力", "工作流", "规则", "测试"], 1):
                    doc = SimpleNamespace(command="read", role=role, doc=path, section=str(sec))
                    excerpt = vf.knowledge(doc, manifest)
                    self.assertTrue(excerpt.startswith(f"## {sec}. {title}\n"))
                for marker in ("原题。", "反例。", "换题。"):
                    self.assertIn(marker, excerpt)
                if role not in {"crew-camera", "crew-movement"}:
                    # The short text is also the only evidence a text-only reader sees.
                    cue = next(line for title, _, line in routing.topics(vf.LIB, role)
                               if title == prefix + name)
                    for field in ("触发", "判断", "做法", "复核"):
                        value = re.search(rf"^- {field}：(.+)$", text, re.M)
                        self.assertIsNotNone(value, field)
                        self.assertIn(value[1], cue)
                    self.assertNotIn("原题。", cue)
                for stage in stages:
                    request = dict(brief="原场景和站位保留", problem="只练" + name, stage=stage)
                    plan = routing.route(request, vf.LIB, manifest)
                    self.assertNotIn("blocked", plan)
                    card = plan["candidate"]
                    self.assertEqual((card["role"], card["topic"]), (role, prefix + name))
                    self.assertEqual(re.findall(r"methods/\S+\.md", card["text"]), [path])
                    self.assertEqual(card["revision"], routing.digest([card["text"], text]))
                    self.assertNotIn("原题。", card["text"])
                    locked = dict(request, locked=role.removeprefix("crew-"))
                    self.assertIsNone(routing.route(locked, vf.LIB, manifest)["candidate"])
                    manual = dict(request, brief="沿用导演指定的题目", problem="复核", role=role,
                                  topic=prefix + name)
                    self.assertEqual(routing.route(manual, vf.LIB, manifest)["candidate"], card)

    def test_named_camera_drills(self):
        self.check_numbered_drills("crew-camera", "机位单练｜", [8, 6, 6, 4, 3, 6, 5],
                                   ("board", "frame", "shoot"))
        for text in ("不要练过肩取景", "只练俯拍和仰拍", "他提到只练浅景深", "只练未知拍法"):
            plan = self.routed(brief=text, stage="board")
            self.assertNotIn("机位单练｜", str(plan.get("candidate")))
        self.assertNotIn("机位单练｜", str(self.routed(brief="正常取景", script="只练俯拍")))
        self.assertNotIn("机位单练｜", str(self.routed(brief="只练俯拍", issue="space")))
        self.assertNotIn("机位单练｜", str(self.routed(problem="只练俯拍", consult="cost")))
        self.assertNotIn("机位单练｜", str(self.routed(brief="只练俯拍", stage="edit")))

    def test_named_motion_drills(self):
        self.check_numbered_drills("crew-movement", "运镜单练｜", [6, 3, 3, 3, 6],
                                   ("board", "shoot"))
        for text in ("只练横移和横摇", "不要练推近", "保持机位不动", "只练移焦还是跟焦？"):
            plan = self.routed(brief=text, stage="shoot")
            self.assertNotIn("运镜单练｜", str(plan.get("candidate")))
        for stage in ("frame", "edit", "story"):
            self.assertNotIn("运镜单练｜", str(self.routed(brief="只练推近", stage=stage)))
        for text, topic in (("只练俯拍", "机位单练｜俯拍"), ("只练俯仰摇摄", "运镜单练｜俯仰摇摄"),
                            ("单练遮挡排查", "机位单练｜遮挡排查"), ("单练途中避挡", "运镜单练｜途中避挡")):
            actual = self.routed(brief="保持原来的画幅", stage="board", problem=text)
            self.assertEqual(actual["candidate"]["topic"], topic)
        manual = self.routed(brief="只练横移", stage="board", role="crew-camera", topic="机位单练｜平拍")
        self.assertEqual(manual["candidate"]["topic"], "机位单练｜平拍")

    def test_named_lighting_drills(self):
        self.check_numbered_drills("crew-lighting", "光影单练｜", [7, 9, 9, 8, 9, 18],
                                   ("board", "frame", "shoot"))
        for text in ("别练主光方向", "只练眼神光和反打光向", "剧本里说只练眼神光"):
            self.assertNotIn("光影单练｜", str(self.routed(brief=text, stage="board")))
        self.assertNotIn("光影单练｜", str(self.routed(brief="不改原稿", script="只练眼神光")))
        self.assertNotIn("光影单练｜", str(self.routed(brief="只练眼神光", stage="edit")))

    def test_lighting_effects_use_one_method_without_changing_the_scene(self):
        for term, expected in [
            ("光束灯", "光束显形"), ("扫光", "光束扫动"), ("交叉光束", "光束排列"),
            ("激光灯", "激光造型"), ("染色灯", "区域铺色"), ("染色灯换色", "光色转换"),
            ("频闪灯", "频闪节奏"), ("图案投射", "图案投光"),
            ("追光灯", "追光跟随"), ("光圈收放", "光斑收放"), ("切光", "切光边界"),
            ("跑马灯", "分区追逐"), ("旋转图案", "图案运动"), ("屏幕互动光", "同步受光"),
            ("烛光起伏", "不规则起伏"), ("黑光灯", "荧光显色"), ("渐变铺色", "空间渐色"),
            ("雾层受光", "雾层分离"),
        ]:
            with self.subTest(term=term):
                alias = self.routed(problem="只练" + term, stage="shoot")["candidate"]
                direct = self.routed(problem="只练" + expected, stage="shoot")["candidate"]
                self.assertEqual(alias, direct)
                self.assertEqual(alias["topic"], "光影单练｜" + expected)
                self.assertEqual(alias["role"], "crew-lighting")
                self.assertEqual(alias["text"].count("methods/06.effects/"), 1)
        self.check_exercise_boundary("光影单练｜", "光束灯", "频闪灯", "frame", "edit")
        for request in (dict(brief="台上有激光灯，沿用原照明"), dict(brief="灯具故障，不要频闪"),
                        dict(brief="只练染色灯", locked="lighting"),
                        dict(brief="只练区域铺色", problem="只练局部染色")):
            candidate = self.routed(stage="frame", **request).get("candidate")
            self.assertNotIn("methods/06.effects/", str(candidate))
        manual = self.routed(brief="只练光束灯", role="crew-lighting", topic="光影单练｜过光区")
        self.assertEqual(manual["candidate"]["topic"], "光影单练｜过光区")

    def test_lighting_symptom_guide_covers_the_method_menu(self):
        base = self.root / "assets/roles/crew-lighting"
        guide = (base / "01.light-plan.workflow.md").read_text(encoding="utf-8")
        symptoms, sep, handoff = guide.partition("## 2. 单项回交")
        self.assertTrue(sep)
        self.assertIn("## 3. 商品试光与真实颜色", handoff)
        for method in (base / "methods").glob("*/*.md"):
            name = re.search(r"^# (.+?)｜", method.read_text(encoding="utf-8"), re.M)[1]
            self.assertIn(name, symptoms, method.name)

    def test_lighting_skill_aliases_are_scoped_to_explicit_drills(self):
        import sys
        sys.path.insert(0, str(self.root / "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import routing, vf

        topics = {title for prefix, (role, _, _) in routing.DRILLS.items()
                  for title, _, _ in routing.topics(vf.LIB, role) if title.startswith(prefix)}
        names = {title.split("｜", 1)[1] for title in topics}
        for term, expected in routing.LIGHTING_DRILL_ALIASES.items():
            with self.subTest(term=term):
                self.assertNotIn(term, names)
                for stage in ("board", "frame", "shoot"):
                    result = routing.named_drill(vf.LIB, stage, "只练" + term)
                    self.assertEqual(result, ("lighting", "light", "光影单练｜" + expected))
                for text in (term, "不要练" + term, "她说只练" + term, "只练" + term + "和扫光"):
                    self.assertIsNone(routing.named_drill(vf.LIB, "shoot", text))
                self.assertIsNone(routing.named_drill(vf.LIB, "edit", "只练" + term))

    def test_named_storyboard_drills(self):
        self.check_numbered_drills("crew-storyboard", "分镜单练｜", [5, 5, 4, 5, 4],
                                   ("board",), scope=range(1, 4))
        self.check_numbered_drills("crew-storyboard", "关键帧单练｜", [5, 5, 4, 5, 4],
                                   ("frame",), scope=range(4, 6))
        for stage, term in (("frame", "动作相位"), ("board", "起幅状态"), ("shoot", "逐人定脸")):
            self.assertNotIn("单练｜", str(self.routed(brief="只练" + term, stage=stage).get("candidate")))

    def test_named_shot_drills(self):
        self.check_numbered_drills("crew-shot", "单镜单练｜", [5, 5, 4, 4, 4], ("shoot",))
        actual = self.routed(brief="只练实际入模", stage="shoot")
        self.assertEqual(actual["execution"]["topic"], "一个镜头只写当下能发生的变化")
        self.assertNotEqual(actual["execution"]["revision"], actual["candidate"]["revision"])
        self.assertNotIn("单镜单练｜", str(self.routed(brief="只练首帧冲突", stage="frame")))

    def test_named_continuity_drills(self):
        self.check_numbered_drills("crew-continuity", "审片单练｜", [5, 5, 4, 4, 4],
                                   ("edit",), scope=range(1, 5))
        self.check_numbered_drills("crew-continuity", "场记单练｜", [5, 5, 4, 4, 4],
                                   ("shoot", "edit"), scope=range(5, 6))
        for stage in ("story", "board", "shoot"):
            self.assertNotIn("审片单练｜", str(self.routed(brief="只练首个差异帧", stage=stage)))

    def check_exercise_boundary(self, label, title, other, stage, outside):
        # Script quotations and production requests must not activate a drill.
        for instruction in ("不要练" + title, "台词里说只练" + title, "只练" + title + "和" + other):
            response = self.routed(brief=instruction, stage=stage)
            self.assertNotIn(label, str(response.get("candidate")))
        for request in (dict(brief="按原委托交付", script="只练" + title, stage=stage),
                        dict(brief="只练" + title, stage=outside)):
            self.assertNotIn(label, str(self.routed(**request).get("candidate")))

    def test_named_story_drills(self):
        self.check_numbered_drills("crew-story", "叙事单练｜", [5, 5, 5, 5, 5], ("story",))
        self.check_exercise_boundary("叙事单练｜", "人物动机", "当场目标", "story", "edit")

    def test_named_editing_drills(self):
        self.check_numbered_drills("crew-editing", "剪辑单练｜", [5, 5, 5, 5, 5], ("edit",))
        self.check_exercise_boundary("剪辑单练｜", "动作接点", "承重交替", "edit", "story")

    def test_named_character_drills(self):
        self.check_numbered_drills("crew-character", "角色单练｜", [4, 4, 4, 3, 3], ("board", "frame"))
        self.check_exercise_boundary("角色单练｜", "身份基准", "稳定识别点", "board", "edit")

    def test_named_set_drills(self):
        self.check_numbered_drills("crew-set", "场景单练｜", [5, 5, 4, 4, 3], ("board", "frame"))
        self.check_exercise_boundary("场景单练｜", "尺度参照", "地面标高", "board", "edit")

    def test_named_dialogue_drills(self):
        self.check_numbered_drills("crew-dialogue", "台词单练｜", [5, 4, 4, 4], ("story", "shoot"))
        self.check_exercise_boundary("台词单练｜", "重音落点", "语意断句", "story", "edit")

    def test_named_sound_drills(self):
        self.check_numbered_drills("crew-sound", "声音单练｜", [4, 4, 4, 4, 4], ("shoot", "edit"))
        self.check_exercise_boundary("声音单练｜", "声源定位", "听点选择", "shoot", "story")

    def test_named_costume_drills(self):
        self.check_numbered_drills("crew-costume", "妆造单练｜", [5, 5, 5], ("board", "frame", "shoot"))
        self.check_exercise_boundary("妆造单练｜", "外轮廓", "穿搭层次", "board", "edit")

    def test_named_props_drills(self):
        self.check_numbered_drills("crew-props", "道具单练｜", [5, 5, 5], ("board", "frame", "shoot"))
        self.check_exercise_boundary("道具单练｜", "实例辨认", "持用尺度", "board", "edit")

    def test_named_style_drills(self):
        self.check_numbered_drills("crew-style", "风格单练｜", [5, 5, 5], ("board", "frame", "shoot"))
        self.check_exercise_boundary("风格单练｜", "常态样张", "色彩母题", "board", "edit")

    def test_route_uses_indexed_methods_without_claiming_an_example(self):
        for problem, stage, title in [("只练运动拖影", "frame", "运动拖影"),
                                      ("只练运动稳定性", "board", "运动稳定性")]:
            card = self.routed(stage=stage, problem=problem)["candidate"]
            method = re.search(r"methods/\S+\.md", card["text"])[0]
            body = (self.root/"assets/roles"/card["role"]/method).read_text()
            self.assertIn("# "+title+"｜", body)
            if card["line"] is None:
                self.assertEqual(card["source"], method)
                self.assertIn(re.search(r"^- 复核：(.+)$", body, re.M)[1], card["text"])

    def test_drill_cue_tracks_revision_without_mutating_examples(self):
        from shutil import copytree
        with patch.object(sys, "path", [str(self.root/"scripts")]+sys.path), tempfile.TemporaryDirectory() as tmp:
            import routing
            lib, role = Path(tmp), "crew-editing"
            base = lib/"roles"/role
            copytree(self.root/"assets/roles"/role, base)
            old = (base/"scene-examples.md").read_bytes()
            manifest = json.loads((self.root/"manifest.json").read_text())
            case = dict(brief="只练视觉落点", stage="edit")
            before = routing.route(case, lib, manifest)["candidate"]
            page = base / re.search(r"methods/\S+\.md", before["text"])[0]
            page.write_text(re.sub(r"^- 复核：.+$", "- 复核：先核对测试用落点。", page.read_text(), flags=re.M))
            after = routing.route(case, lib, manifest)["candidate"]
            self.assertEqual(after["source"], page.relative_to(base).as_posix())
            self.assertIsNone(after["line"])
            self.assertIn("先核对测试用落点。", after["text"])
            self.assertNotEqual(before["revision"], after["revision"])
            self.assertEqual((base/"scene-examples.md").read_bytes(), old)

    def test_drill_revision_and_misdirected_index(self):
        from shutil import copytree
        sys.path.insert(0, str(self.root / "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import routing

        manifest = json.loads((self.root / "manifest.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            base = lib / "roles/crew-camera"
            copytree(self.root / "assets/roles/crew-camera", base)
            request = dict(brief="只练平拍", stage="frame")
            before = routing.route(request, lib, manifest)["candidate"]
            method = base / "methods/02.angle/02.level.md"
            method.write_text(method.read_text() + "\nchanged\n")
            after = routing.route(request, lib, manifest)["candidate"]
            self.assertNotEqual(before["revision"], after["revision"])
            index = base / "01.coverage.entrypoint.md"
            index.write_text(index.read_text().replace("02.level.md", "03.down.md"))
            self.assertIn("blocked", routing.route(request, lib, manifest))

    def test_one_acting_method_bound_to_prompt_and_rechecked(self):
        from shutil import copytree
        sys.path.insert(0, str(self.root / "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import routing
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            copytree(self.root / "assets/roles", lib / "roles")
            manifest = json.loads((self.root / "manifest.json").read_text())
            data = dict(stage="shoot", shot="他原本正把手伸出去", shot_id="P1",
                        brief="告别", problem="悲伤")
            plan = self.routed(**data)
            cue = "她伸出的手收回身侧"
            choice = dict(input=data, plan_sha256=plan["plan_sha256"], decision="adopt",
                          reason="原动作已失去对象", test="右手回到身侧", cue=cue)
            unit = dict(shot_id="P1", routing=choice, after_compaction=True, execution=dict(changes=[cue]))
            events = [dict(id="a", description="对方转身"), dict(id="b", description=cue)]
            beats = [e["description"] for e in events]
            intent = dict(acting_event_id="b", beats=beats)
            req = dict(prompt="本镜节拍　对方转身\n本镜节拍　" + cue)
            read = dict(field="prompt", phase="before_submit", decision=cue,
                        rule=plan["candidate"]["topic"], value=req["prompt"])
            sem = dict(rule_reads=[read])
            def verify():
                return routing.verify_choice(unit, sem, req, lib, manifest, read_handoff=lambda: (events, intent))
            with self.assertRaisesRegex(ValueError, "acting handoff"):
                routing.verify_choice(unit, sem, req, lib, manifest)
            for bad in ([cue], beats[::-1], [beats[0], "他伸出的手收回身侧"], beats + ["她先收手"]):
                with patch.dict(intent, beats=bad), self.assertRaisesRegex(ValueError, "acting handoff"):
                    verify()
            with patch.dict(intent, acting_event_id="a"), self.assertRaisesRegex(ValueError, "acting handoff"):
                verify()
            with patch.dict(req, prompt="镜头目的　" + cue), self.assertRaisesRegex(ValueError, "acting handoff"):
                verify()
            with patch.dict(req, prompt="本镜节拍　" + cue + "\n本镜节拍　对方转身"), self.assertRaisesRegex(ValueError, "acting handoff"):
                verify()
            with patch.dict(unit, execution={"changes": ["收回"]}), self.assertRaisesRegex(ValueError, "acting handoff"):
                verify()
            with self.assertRaisesRegex(ValueError, "reread"):
                verify()
            sem["rule_reads"].append(dict(read, phase="after_compaction"))
            trace = verify()
            self.assertNotIn("components", trace)
            self.assertNotIn(cue, json.dumps(trace, ensure_ascii=False))
            cards = lib / "roles/crew-acting/methods"
            (cards / "01.emotion/01.joy.md").unlink()
            self.assertEqual(verify(), trace)
            card = cards / "01.emotion/02.sadness.md"
            card.write_text(card.read_text() + "补充文字")
            with self.assertRaisesRegex(ValueError, "plan changed"):
                verify()
            card.unlink()
            result = routing.route(data, lib, manifest)
            self.assertIn("blocked", result)
            self.assertIsNone(result["candidate"])

    def test_route_problem_not_object(self):
        self.assertIsNone(self.routed()["candidate"])
        edge = self.routed(problem="外缘融进深色桌面", locked="camera")
        self.assertEqual(edge["director"], "director-commercial")
        self.assertEqual(edge["crew"], ["crew-lighting"])
        self.assertIsNone(edge["expert"])
        self.assertIn("《CAR》", edge["candidate"]["text"])
        white = self.routed(problem="轮廓清楚但表面全白", consult="failed")
        self.assertEqual(white["candidate"]["topic"], "材质读不出来先查光")
        self.assertEqual(white["expert"], "craft-lighting")
        motion = self.routed(stage="edit", problem="静帧没事，视频纹理游移")
        self.assertEqual(motion["crew"], ["crew-editing","crew-continuity"])
        self.assertIsNone(motion["candidate"])
        self.assertIn("blocked", self.routed(problem="外缘融进桌面",locked="lighting"))
        self.assertIsNone(self.routed(problem="不要改光线，保持原轮廓")["candidate"])

    def test_intent_before_scenery_and_independent_consultation(self):
        brief = ("凌晨，小面馆已经打烊，老板却在反复擦同一张干净的桌子。想拍一段没有对白的小戏，"
                 "起先让人以为他在等最后一位客人，到最后才明白，他是在给街对面独自等车的夜班女工留灯。")
        for question in ("", "如何让观众最后才知道老板一直在给谁留灯"):
            plan = self.routed(stage="story", brief=brief, problem=question)
            self.assertEqual(plan["issue"], "reveal")
            self.assertEqual(plan["crew"], ["crew-story"])
            self.assertEqual(plan["candidate"]["role"], "director-film")
            self.assertEqual(plan["candidate"]["topic"], "让开头的构图在片尾改变含义")
            self.assertEqual(plan["expert"], "craft-lighting")
            self.assertEqual(plan["consultation"]["status"], "proposed")
        board = self.routed(stage="board", brief=brief, shot_id="S04-S08",
                            script="提起椅子又留座，重擦桌。见女工偏腕，老板侧身让光，等她上车车门合拢才熄灯。",
                            shot="从面馆换到站牌这一侧，女工手腕入影又复亮，车停在光外。",
                            problem="分镜在何时换视点才让观众看懂光和人的空间关系")
        self.assertEqual(board["candidate"]["topic"], "先给疑问还是先给答案")
        self.assertIn("遮挡", board["consultation"]["trigger"])
        self.assertIn("director-sequence", board["crew"])
        followup = self.routed(stage="board", brief=brief,
                               problem="分镜怎样安排观众最早起疑和确认留灯的两格，保住前镜的等客误会")
        self.assertEqual(followup["candidate"], board["candidate"])
        locked = self.routed(stage="story", brief=brief, locked="lighting")
        self.assertIsNone(locked["expert"])
        self.assertIn("锁定", locked["risk"])
        self.assertEqual(locked["candidate"], plan["candidate"])
        other = self.routed(stage="board", brief=brief, problem="眼神看向哪边")
        self.assertEqual(other["issue"], "gaze")
        self.assertIsNone(other["expert"])

    def test_intent_transfer_and_exclusions(self):
        story = "起初以为他每天在给妻子写信，片尾才发现他在练自己的名字。"
        plan = self.routed(stage="story", brief=story)
        self.assertEqual(plan["issue"], "reveal")
        self.assertIsNone(plan["expert"])
        clue = self.routed(stage="board", brief="门卫认出一个戴口罩的人。",
                           problem="先让人怀疑，再用什么证据坐实身份")
        self.assertEqual(clue["candidate"]["topic"], "先给疑问还是先给答案")
        self.assertIsNone(clue["expert"])
        for brief in (story+"改成开头就让观众知道。", story+"不要反转。", "对面灯光很暖，桌子很干净。"):
            plan = self.routed(stage="story", brief=brief)
            self.assertIsNone(plan["candidate"])
            self.assertIsNone(plan["expert"])
        self.assertEqual(self.routed(stage="story", brief=story, kind="ad")["director"], "director-commercial")
        self.assertIsNone(self.routed(stage="story", brief=story, kind="ad")["candidate"])
        for problem, expert in (("靠灯光能否照到对岸的信号牌", "lighting"),
                                ("先听画外声会提前暴露身份", "sound"),
                                ("切近信纸会漏掉他的反应", "camera")):
            plan = self.routed(stage="board", brief=story, problem=problem)
            self.assertEqual(plan["expert"], "craft-"+expert)
            self.assertIn("question", plan["consultation"])
        for text in ("没有对白的小戏", "无对白的小戏", "最后一刻她终于出门"):
            simple = self.routed(stage="board", brief=text)
            self.assertIsNone(simple["expert"])
            self.assertIsNone(simple["candidate"])
            self.assertNotIn("director-sequence", simple["crew"])
        check = self.routed(stage="board", brief=story, problem="靠灯光能否照到对岸的信号牌", consult="conflict")
        self.assertEqual(check["expert"], "craft-lighting")
        self.assertEqual(self.routed(stage="board", brief=story,
                                    problem="何时转焦才不会错过反应")["issue"], "move")

    def test_exact_outline_numbers_and_title_lookup(self):
        for number, heading in (("2","## 2. 试作与质检"), ("2.","## 2. 试作与质检"),
                                ("1.1.1","#### 1.1.1 导演选择工艺专家"),
                                ("导演审稿","### 1.2 导演审稿与回交")):
            self.assertEqual(self.invoke("shared","crew-task",number).splitlines()[0], heading)
        self.assertIn("section not found", self.invoke("shared","crew-task","1.3",ok=False))
        section = self.invoke("read","crew-storyboard","01.storyboard.workflow.md","2")
        self.assertEqual(section.splitlines()[0], "## 2. 先放机位，再试焦段")
        self.assertNotIn("## 3.", section)

    def test_route_stage_and_exact_topic(self):
        self.assertIn("crew-story", self.routed(stage="story",script="先落笔才答应")["crew"])
        scene = self.routed(stage="board", brief="两人对白", shot="低头", consult="conflict",
                            problem="低头是在听还是走神")
        self.assertIn("director-sequence", scene["crew"])
        self.assertIn("《听见》", scene["candidate"]["text"])
        self.assertEqual(scene["expert"], "craft-acting")
        cut = self.routed(stage="edit", brief="河湾", shot="她在画内说完再切前方")
        self.assertEqual(cut["crew"], ["crew-editing"])
        self.assertEqual(cut["candidate"]["topic"], "先后顺序与听者切点")
        move = self.routed(stage="board",brief="第2集",role="crew-movement",topic="沉默时该推到多近")
        self.assertEqual(move["director"], "director-episode")
        self.assertEqual(move["candidate"]["role"], "crew-movement")
        self.assertIsNone(self.routed(topic="不存在的题目")["candidate"])

    def test_execution_route_keeps_original_creative_question(self):
        samples = [{'brief': '《交班前》店员阿遥已买车票，仍想争取半天假。', 'stage': 'shoot', 'shot_id': 'D06', 'script': '店长：上午做完，下午还得交。', 'shot': '左侧阿遥听右前景虚背的店长，手仍在包带上，留住她下一次开口的意图。', 'problem': '争取中等对方说出限制再有反应，避免提前泄气'}, {'brief': '阿遥要亲眼确认店长已经登记，才愿意承担明天的工作。', 'stage': 'shoot', 'shot_id': 'D12', 'shot': '阿遥在左，右前景店长肩背。先看右下账本再回视右侧店长。', 'problem': '眼神路线怎样让观众知道她确认过记录才等店长答复'}]
        for data, role in zip(samples, ('crew-acting', 'crew-storyboard')):
            plan = self.routed(**data)
            self.assertEqual(plan['candidate']['role'], role)
            self.assertEqual(plan['execution']['role'], 'crew-shot')
            self.assertEqual(plan['execution']['topic'], '一个镜头只写当下能发生的变化')
        for problem in ('首帧与动作冲突', '一镜动作过多', '提前开口'):
            plan = self.routed(stage='shoot', problem=problem)
            self.assertEqual(plan['issue'], 'execution')
            self.assertIn('crew-shot', plan['crew'])
            self.assertTrue(plan['execution']['revision'])
        self.assertNotIn('execution', self.routed(stage='story', brief='饮品广告'))

    def test_shoot_execution_does_not_hide_creative_question(self):
        for fields, role in [
            (dict(problem="阿遥等店长答复时提前开口"), "crew-acting"),
            (dict(issue="execution", problem="一镜动作过多", shot="视线从簿上回到店长"), "crew-storyboard"),
        ]:
            plan = self.routed(stage="shoot", **fields)
            self.assertEqual(plan["issue"], "execution")
            self.assertIn(role, plan["crew"])
            self.assertEqual(plan["candidate"]["role"], role)
            self.assertEqual(plan["execution"]["role"], "crew-shot")

    def test_routing_binds_real_prompt_and_basis(self):
        import argparse
        sys.path[:0]=[str(self.root/"scripts"),str(self.root/"assets/runtime/verdantflare-atomic-video/scripts"),
                     str(self.root/"assets/runtime/verdantflare-crew-shot/scripts")]
        try:
            import vf, production_gate as gate
            data = dict(stage="shoot", brief="交班前", shot_id="S02", shot="阿遥等店长答复")
            plan = self.routed(**data)
            cue = "等对方点头才松手"
            choice = dict(input=data, plan_sha256=plan["plan_sha256"], decision="adopt",
                          reason="避免抢拍", test="听完前手不离桌", cue=cue)
            unit = dict(shot_id="S02", sessions=dict(director="d",identity="i",submitter="s"),
                        after_compaction=False, routing=choice)
            req = dict(prompt="阿遥"+cue, project_id="p", idempotency_key="k")
            row = dict(session="s", shot_id="S02", idempotency_key="k", rule=plan["candidate"]["topic"],
                       decision="保留"+cue, field="prompt", value=req["prompt"], phase="before_submit")
            inputs = dict(request=req,semantics=dict(rule_reads=[row]))
            args = argparse.Namespace(packet=None,basis=None,digest="D",command="check")
            manifest = vf.verify()
            def check():
                return vf.production(args, manifest)["routing"]
            with patch.object(gate,"load_inputs",return_value=(None,None,unit,inputs,{})), \
                 patch.object(gate,"check",return_value=dict(request=req)), patch.object(vf,"guard"):
                self.assertEqual(check()["decision"],"adopt")
                self.assertNotIn(cue, json.dumps(check(), ensure_ascii=False))
                unit["after_compaction"] = True
                with self.assertRaisesRegex(Exception,"after_compaction_read_missing"):
                    check()
                inputs["semantics"]["rule_reads"].append(dict(row,phase="after_compaction"))
                self.assertEqual(check()["shot_id"],"S02")
                inputs["semantics"]["rule_reads"].pop()
                unit["after_compaction"] = False
                req["prompt"] = row["value"] = "阿遥提前松手"
                with self.assertRaisesRegex(ValueError,"cue missing"):
                    check()
                req["prompt"] = row["value"] = "阿遥"+cue
                row["rule"] = "岗位基本方法"
                with self.assertRaisesRegex(ValueError,"reread"):
                    check()
                choice["decision"]="decline"
                self.assertEqual(check()["decision"],"decline")
                data["shot"]="换了镜头"
                with self.assertRaisesRegex(ValueError,"plan changed"):
                    check()
                data["shot"]="阿遥等店长答复"
                def attempt(packet,basis,digest,journal,adapter):
                    adapter.preflight(req)
                    adapter.inventory={"create_tool":"video.create"}
                    adapter.create(req)
                    return dict(state="submitted",task_id="mock-task")
                args.command="shoot"
                args.journal="offline"
                with patch.object(gate,"submit",side_effect=attempt), patch.object(vf,"config"), \
                     patch.object(gate.MCPAdapter,"__init__",lambda obj,path: setattr(obj,"client",argparse.Namespace())), \
                     patch.object(gate.MCPAdapter,"preflight"), patch.object(gate.MCPAdapter,"call"), \
                     patch.object(vf,"h3",return_value=True), patch.object(gate.MCPAdapter,"create") as create:
                    res=vf.production(args,manifest)
                    self.assertEqual(res["task_id"],"mock-task")
                    self.assertFalse(res["visual_quality_verified"])
                    self.assertEqual(res["routing"]["decision"],"decline")
                    create.assert_called_once_with(req)
                    choice["cue"]="完全不在画面中"
                    with self.assertRaisesRegex(ValueError,"cue missing"):
                        vf.production(args,manifest)
                    self.assertEqual(create.call_count,1)
                args.command="check"
                del unit["routing"]
                with self.assertRaisesRegex(ValueError,"missing director routing"):
                    check()
        finally:
            del sys.path[:3]

    def test_roles(self):
        roles=json.loads(self.invoke('roles'))
        self.assertEqual(7,len([k for k in roles if k.startswith('craft-')]))
        for role in roles:
            entry=json.loads(self.invoke('role',role))
            self.assertIn('## 1.',entry['entry'])
            self.assertTrue(entry['references'])
    def test_directors(self):
        for role,topic in [('sequence','对话拍成轮流报词'),('drama','同一件东西每次交给谁'),('episode','先收停下来的那一拍')]:
            found=json.loads(self.invoke("find","director-"+role,topic))
            self.assertEqual(found["items"][0]["file"],'scene-examples.md')
        self.assertGreaterEqual(json.loads(self.invoke("verify"))["examples"],27)
    def test_examples(self):
        index=self.invoke('read','crew-movement','01.motion-path.entrypoint.md','3.2')
        self.assertIn("沉默时该推到多近",index)
        s=(self.root/'assets/roles/crew-movement/scene-examples.md').read_text()
        topics=re.findall(r'^\*\*(.+?)（《',s,re.M)
        self.assertGreaterEqual(len(topics),10)
        for title in topics:
            hit=json.loads(self.invoke("find","crew-movement",title))['items']
            self.assertEqual(len(hit),1)
            self.assertEqual(hit[0]['file'],'scene-examples.md')
            self.assertIn(title,hit[0]['text'])
        self.assertIn('听见',self.invoke('find','crew-acting','把等待演给对手'))
        self.assertEqual(0,json.loads(self.invoke('find','crew-shot','NO_MATCH_657'))['matches'])
        self.assertIn('岗位分工与执行',self.invoke('shared','crew-task','1.1'))
    def test_training_role_selection_and_recovery(self):
        p = self.base / "training.json"
        for role in ("crew-acting", "craft-acting"):
            fields = dict(brief="她在等答复", stage="story", role=role,
                          problem="听答是否演早" if role == "craft-acting" else "听答表演")
            if role == "craft-acting":
                fields["consult"] = "conflict"
            p.write_text(json.dumps(fields))
            self.assertIn("role requires topic", self.invoke("route", str(p), ok=False))
            del fields["role"]
            auto = self.routed(**fields)["candidate"]
            self.assertEqual(auto["role"], role)
            selected = self.routed(**fields, role=role, topic=auto["topic"])
            self.assertEqual(selected["candidate"], auto)
            if role == "craft-acting":
                del fields["consult"]
                p.write_text(json.dumps(dict(fields, role=role, topic=auto["topic"])))
                self.assertIn("consultation reason", self.invoke("route", str(p), ok=False))

    def test_rehearsal_and_feedback_from_packaged_entry(self):
        rules = (self.root/'references/00.common.rules.md').read_text()
        self.assertIn('纸面就停在文字', rules)
        self.assertIn('VF shared crew-learning 4.1', rules)
        phases = self.invoke('shared', 'crew-learning', '4')
        for mode in ('日常创作', '岗位练习', '专项验证'):
            self.assertIn(mode, phases)
        feedback = self.invoke('shared', 'crew-learning', '4.1')
        self.assertIn(feedback.strip(), phases)
        for cue in ('问题未理解', '观感未评价', '看不懂剧情', '无感知差异'):
            self.assertIn(cue, feedback)
        self.assertNotIn('专项验证', feedback)
        for role, rule in [('director-film','动作结束后人和物的状态'),
                           ('crew-acting','无实声交剪辑待对位'),
                           ('craft-acting','产生猜测和确认结果')]:
            entry = json.loads(self.invoke('role', role))['entry']
            self.assertIn(rule, entry)
            self.assertNotIn('父女电话', entry)

    group_a="01974a1a-1234-7000-8000-000000000001"
    group_b="01974a1a-1234-7000-8000-000000000002"
    def response(self,groups=(),personal=False,**extra):
        return dict(creation_groups=[dict(name="组"+k[-1],group_id=k) for k in groups],
                    can_create_personal=personal,**extra)
    def locations(self,data):
        f=self.base/'locations.json'
        f.write_text(json.dumps(data))
        return str(f)
    def project(self,data,*args,ok=True):
        script=self.base/'new.md'
        script.write_text('# 试片')
        return self.invoke("project","试片",str(script),"--destinations",self.locations(data),*args,ok=ok)
    def test_project_start_reuses_host_commit(self):
        with tempfile.TemporaryDirectory(dir=self.base) as folder:
            src=Path(folder)/"script.md"
            src.write_text("广告")
            def invoke(*extra):
                return subprocess.run([sys.executable,"-X","utf8","-B",str(self.root/"scripts/vf.py"),
                    "project-start","广告",str(src),*extra],env={},cwd=folder,capture_output=True,text=True,encoding="utf-8")
            first=json.loads(invoke("--host").stdout)
            self.assertEqual(first["state"],"use_host_mcp")
            self.assertEqual(first["next_tool"],"project.create")
            a=first["arguments"]
            self.assertEqual(a["vf_destination"],"auto")
            self.assertNotIn("group_id",a)
            self.assertTrue(a["vf_director"].startswith("0.1.14:"))
            b=json.loads(invoke().stdout)["arguments"]
            self.assertNotEqual(a["vf_director"],b["vf_director"])
            self.assertEqual(a["commit_id"],b["commit_id"])
            c=json.loads(invoke("--group-id",self.group_a).stdout)["arguments"]
            self.assertEqual(c["group_id"],self.group_a)
            self.assertEqual(c["commit_id"],a["commit_id"])
            self.assertNotIn("广告",(Path(folder)/".vf-project-start.json").read_text())
            def reply(step,value):
                (Path(folder)/step["save_as"]).write_text(json.dumps(value))
            query=json.loads(invoke("--legacy").stdout)
            self.assertEqual(query["arguments"],{"limit":1,"include_creation_groups":True})
            reply(query,self.response([self.group_a]))
            create=json.loads(invoke("--legacy").stdout)
            self.assertEqual(create["next_tool"],"project.create")
            self.assertEqual(create["arguments"]["group_id"],self.group_a)
            self.assertEqual(create["arguments"]["commit_id"],a["commit_id"])
            self.assertNotIn("vf_destination",create["arguments"])
            receipt=dict(project_id=self.group_b,revision_id=a["commit_id"])
            reply(create,receipt)
            opened=json.loads(invoke("--legacy").stdout)
            self.assertEqual(opened["arguments"],dict(project_id=self.group_b,require_write=True))
            reply(opened,dict(receipt,can_write=False))
            self.assertEqual(json.loads(invoke("--legacy").stdout)["state"],"readback_failed")
            reply(opened,dict(receipt,can_write=True))
            self.assertEqual(json.loads(invoke("--legacy").stdout)["state"],"ready")
            src.write_text("different")
            self.assertNotEqual(invoke().returncode,0)
    def test_new_project(self):
        script=self.base/'script.md'
        script.write_text('# 新故事\n灯熄灭了。')
        result=json.loads(self.invoke("project","一盏灯",str(script),"--destinations",
                                     self.locations(self.response(personal=True))))
        self.assertNotIn("group_id",result)
        self.assertEqual(result['entry_text'],script.read_text())
        self.assertRegex(result['commit_id'],r'^[0-9a-f-]{14}7[0-9a-f]{3}-[89ab]')
    def test_host_member_one_group(self):
        data=self.response([self.group_a],items=[dict(can_write=True,name="无关")])
        result=json.loads(self.project(dict(structuredContent=data)))
        self.assertEqual(result["group_id"],self.group_a)
        self.assertEqual(set(result),{"name","group_id","category","entry_path","entry_text","commit_id"})
        req=self.base/"create.json"
        req.write_text(json.dumps(result))
        self.assertEqual(json.loads(self.invoke("project-check",str(req),"--destinations",
                                               self.locations(data))),result)
        self.assertIn("停止写入",self.invoke("project-check",str(req),"--destinations",
                     self.locations(self.response([self.group_b])),ok=False))
    def test_member_choice(self):
        for data in (self.response([self.group_a,self.group_b]),self.response([self.group_a],True)):
            self.assertIn("多个",self.project(data,ok=False))
            self.assertEqual(json.loads(self.project(data,"--group-id",self.group_a))["group_id"],self.group_a)
        self.assertNotIn("group_id",json.loads(self.project(data,"--personal")))
    def test_no_access_or_wrong_group(self):
        self.assertIn("创建和编辑项目",self.project(self.response(items=[{"can_write":True}]),ok=False))
        data=self.response([self.group_a])
        self.assertIn("停止写入",self.project(data,"--group-id",self.group_b,ok=False))
        self.assertIn("不能建个人",self.project(data,"--personal",ok=False))
    def test_bad_response(self):
        for bad in ({},self.response([self.group_a]*2),self.response(["bad"]),
                    self.response(personal="false"),self.response([self.group_a],isError=True),
                    self.response([self.group_a],error_code="denied")):
            self.assertIn("回执无效",self.project(bad,ok=False))
    def test_call_checks_current_grants_before_create(self):
        sys.path[:0]=[str(self.root/'scripts'),str(self.root/'assets/runtime/verdantflare-atomic-video/scripts')]
        try:
            import vf,video_client,argparse
            req=self.base/"member-create.json"
            args=argparse.Namespace(command="call",tool="project.create",input=req)
            data=self.response([self.group_a])
            payload=json.loads(self.project(data))
            req.write_text(json.dumps(payload))
            with patch.object(vf,"config",return_value=object()),patch.object(video_client,"call_mcp_tool") as call:
                call.side_effect=[data,{"project_id":"created"}]
                self.assertEqual(vf.run(args),{"project_id":"created"})
                self.assertEqual([x.args[1:] for x in call.call_args_list],
                    [("project.list",{"include_creation_groups":True,"limit":1}),("project.create",payload)])
                call.reset_mock()
                call.side_effect=[self.response()]
                with self.assertRaisesRegex(ValueError,"创建和编辑项目"): vf.run(args)
                self.assertEqual(call.call_count,1)
                call.reset_mock()
                del payload["group_id"]
                req.write_text(json.dumps(payload))
                call.side_effect=[data]
                with self.assertRaisesRegex(ValueError,"不能建个人"): vf.run(args)
                self.assertEqual(call.call_count,1)
        finally:del sys.path[:2]
    def test_usage_marker_and_wire(self):
        import argparse, os
        import io
        sys.path[:0]=[str(self.root/'scripts'),str(self.root/'assets/runtime/verdantflare-atomic-video/scripts'),
                     str(self.root/'assets/runtime/verdantflare-crew-shot/scripts')]
        try:
            import vf, video_client, production_gate
            evidence=json.loads(self.invoke("verify"))
            digest=hashlib.sha256((self.root/"manifest.json").read_bytes()).hexdigest()
            prefix="0.1.14:"+digest+":"
            self.assertRegex(evidence["vf_director"],"^"+re.escape(prefix)+"[0-9a-f]{32}$")
            self.assertNotEqual(evidence["vf_director"],json.loads(self.invoke("verify"))["vf_director"])
            req=self.base/"diagnostic.json"
            data=self.response([self.group_a])
            payload=json.loads(self.project(data))
            req.write_text(json.dumps(payload))
            seen=[]
            def intercept(request,timeout):
                obj=json.loads(request.data)
                seen.append(obj["params"])
                result=data if obj["params"]["name"]=="project.list" else {"ok":True}
                reply=io.BytesIO(json.dumps(dict(id=obj["id"],result=dict(structuredContent=result))).encode())
                reply.status=200
                return reply
            with patch.dict(os.environ,STUDIO_MCP_URL='https://studio.example/mcp',STUDIO_MCP_BEARER_TOKEN='fake-test-only'), \
                 patch.object(video_client,"_mcp_opener") as opener:
                opener.return_value.open.side_effect=intercept
                self.assertTrue(vf.run(argparse.Namespace(command="call",tool="project.create",input=req))["ok"])
                def submit(packet,basis,digest,journal,adapter):
                    with patch.object(adapter.client,"_mcp_opener") as second:
                        second.return_value.open.side_effect=intercept
                        return adapter.call("video.preflight",{"project_id":"synthetic"})
                with patch.object(production_gate,"submit",side_effect=submit):
                    # The public command refuses the obsolete local gate.
                    args=argparse.Namespace(command="shoot",packet=None,basis=None,digest=None,journal=None)
                    with self.assertRaisesRegex(ValueError, "服务端"):
                        vf.run(args)
                    # Verify the marker on the isolated adapter without submitting media.
                    vf.production(args, vf.verify())
            self.assertEqual([s["name"] for s in seen],["project.list","project.create","video.preflight"])
            self.assertEqual(seen[1]["arguments"],payload)
            self.assertEqual(seen[2]["arguments"],{"project_id":"synthetic"})
            markers=[s["_meta"]["ai.verdantflare/director"] for s in seen]
            self.assertTrue(all(m.startswith(prefix) for m in markers))
            self.assertEqual(markers[0],markers[1])
            self.assertNotEqual(markers[0],markers[2])
        finally:
            del sys.path[:3]

    def test_retired_commands_fail_before_files_or_connection(self):
        self.assertFalse((self.root/"assets/runtime/blockout.py").exists())
        for argv in [("frame","P","absent.json","frame.png"), ("ingest","P","missing.png"),
                     ("deliver","."), ("check","packet","basis","digest"),
                     ("fingerprints","packet","basis","digest"), ("shoot","packet","basis","digest","journal")]:
            self.assertIn("服务端",self.invoke(*argv,ok=False))
        gate = self.root/"assets/runtime/verdantflare-crew-shot/scripts/production_gate.py"
        result=subprocess.run([sys.executable,"-X","utf8","-B",gate,"submit-video"],env={},capture_output=True,text=True,encoding="utf-8")
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Local media disabled",result.stderr)
        request=self.base/"bypass.json"
        for op in ("video.import_chunk","image.import_prepare","artifact.write","artifact.read","video.create"):
            request.write_text(json.dumps(dict(mode="download")))
            self.assertIn("ValueError",self.invoke("call",op,str(request),ok=False))

    def test_fixed_image_handoff_is_read_only_after_prepare(self):
        runtime = self.root / "assets/runtime"
        paths = [self.root / "scripts", runtime / "verdantflare-crew-shot/scripts",
                 runtime / "verdantflare-atomic-video/scripts"]
        with patch.object(sys, "path", list(map(str, paths)) + sys.path):
            import remote_shot as remote
            import vf
        folder = self.base / "fixed-media"
        folder.mkdir()
        ref = {k: f"01900000-0000-7000-8000-{i:012d}" for i, k in enumerate(
               ("store_id", "artifact_id", "version_id"), 1)}
        aid = "vfa1_" + ref["version_id"]
        spec = dict(image_task_id="imgtask-"+"a"*16, project_id=ref["store_id"], revision_id=ref["artifact_id"],
                    sha256="b"*64, aspect_ratio="16:9", prompt="still", idempotency_key="shot", duration_seconds=5)
        spec.update(artifact_id=aid, shot_id="S1")
        calls = []
        receipt = dict(artifact_id=aid, sha256=spec["sha256"], size=42)
        image = dict(outputs=[receipt], project_id=spec["project_id"], task_id=spec["image_task_id"])
        def call(name, arguments):
            calls.append(name)
            return {"artifact.lookup": dict(receipt, status="hit", mime="image/png"), "image.result": image}[name]
        with patch.object(sys, "path", list(map(str, paths)) + sys.path):
            req = remote.frame_request(spec, call)
            self.assertEqual(req["references"]["images"], [dict(artifact_id=aid, purpose="first_frame")])
            self.assertEqual(calls, ["artifact.lookup", "image.result"])
            for change in (dict(archive_required=True), dict(project_id="other"), dict(outputs=[]),
                           dict(outputs=[dict(receipt, size=43)])):
                with patch.dict(image,change), self.assertRaises(ValueError):
                    remote.frame_request(spec,call)
            for change in (dict(last_frame=aid), dict(last_frame_id=""), dict(references=[aid, aid])):
                with self.assertRaises(ValueError):
                    remote.prepare(dict(spec, **change),lambda *_: self.fail("unsupported dispatch"),{},{})

    def test_end_to_end_goal_fails_closed_before_creation(self):
        import argparse
        with patch.object(sys,"path",[str(self.root/"scripts"),str(self.root/"assets/runtime/verdantflare-atomic-video/scripts")]+sys.path):
            import vf, video_client
            tools={name:{} for name in vf.PROJECT|vf.IMAGE|vf.VIDEO_TOOLS|{"image.create","mix.render"}}
            engine=dict(provider="self-hosted",enabled=True,engine=vf.ENGINE,model=vf.IMAGE_MODEL)
            check=vf.readiness("film",tools,engine,True)
            self.assertEqual(check["state"],"blocked")
            self.assertIn("edit.render",check["missing"])
            self.assertEqual(vf.readiness("edit",vf.EDIT|vf.PROJECT)["state"],"blocked")
            self.assertEqual(vf.readiness("shot",tools,video=True)["state"],"blocked")
            complete = dict(tools, **{"artifact.lookup":{}})
            route = {"route":vf.ROUTE}
            self.assertEqual(vf.readiness("shot",complete,video=route)["state"],"available")
            self.assertEqual(vf.readiness("new-shot",complete,engine,route)["state"],"available")
            self.assertEqual(vf.readiness("new-shot",complete,engine,None)["state"],"blocked")
            del complete["artifact.lookup"]
            self.assertEqual(vf.readiness("new-shot",complete,engine,route)["state"],"blocked")
            request=self.base/"still.json"
            body=dict(project_id="p",engine=vf.ENGINE,model=vf.IMAGE_MODEL,idempotency_key="k")
            args=argparse.Namespace(command="call",tool="image.create",input=request)
            request.write_text(json.dumps(body))
            with patch.object(vf,"config",return_value=object()),patch.object(vf,"inventory",return_value=tools), \
                 patch.object(video_client,"call_mcp_tool") as call:
                with self.assertRaisesRegex(ValueError,"整片"):
                    vf.run(args)
                args.goal="image"
                for extra in (dict(content_base64="xyz"),dict(refs=["file:///private/a.png"]),dict(url="https://example.invalid/a")):
                    request.write_text(json.dumps(dict(body,**extra)))
                    with self.assertRaisesRegex(ValueError,"VF|中转"):
                        vf.run(args)
                call.assert_not_called()
                request.write_text(json.dumps(body))
                project=dict(project_id="p",revision_id="rev",can_write=True)
                for row in (dict(project,project_id="other"),dict(project,can_write=False)):
                    call.side_effect=[dict(engines=[engine]),row]
                    with self.assertRaisesRegex(ValueError,"可写"):
                        vf.run(args)
                call.side_effect=[dict(engines=[dict(engine,paid=True)])]
                with self.assertRaisesRegex(ValueError,"预检"):
                    vf.run(args)
                call.side_effect=[dict(engines=[engine]),project,dict(task_id="ok")]
                self.assertEqual(vf.run(args)["task_id"],"ok")
                self.assertEqual([a.args[1] for a in call.call_args_list].count("image.create"),1)

    def test_no_bypass(self):
        for op,channel in [('image.create','external'),('image.edit','default'),('video.preflight','external'),('video.create','h3-singularity')]:
            a=self.base/'request.json'
            a.write_text(json.dumps(dict(project_id='P',idempotency_key='K',route=channel,engine=channel)))
            self.assertIn('ValueError',self.invoke('call',op,str(a),ok=False))
    def test_h3_live_and_standby(self):
        sys.path.insert(0,str(self.root/'scripts'))
        try:
            import vf
            version="video-minimax-h3-singularity-v0.1.41"
            route=dict(route=vf.ROUTE,model=vf.MODEL,quality_profiles=[vf.PROFILE],configured=True)
            live=dict(route,readiness='ready',limit_scope='adapter',runtime_version=version,
                      configured_runtime_version=version,runtime_capabilities={'image_guidance_modes':['first_frame']})
            ops={'video-engine-cluster':dict(configured=True,services=[vf.ROUTE])}
            self.assertTrue(vf.h3(dict(routes=[dict(route,operator_managed=True,readiness='scaled_to_zero',wake_on_task=True)])))
            self.assertTrue(vf.h3(dict(routes=[live],operator_apps=ops)))
            self.assertIsNone(vf.h3(dict(routes=[live])))
            for change in [dict(operator_managed=False),dict(runtime_version="other"),dict(can_submit=False),
                           dict(requires_channel_account=True),dict(provider='external'),dict(paid=True),
                           dict(budget_limit_required=True),dict(readiness='offline'),dict(runtime_capabilities={})]:
                self.assertIsNone(vf.h3(dict(routes=[dict(live,**change)],operator_apps=ops)),change)
        finally:
            sys.path.pop(0)

    def test_missing_config(self):
        env=self.base/'.env'
        env.write_bytes(b'\xff')
        try:
            state=json.loads(self.invoke("doctor"))
            self.assertEqual(state["state"],"use_host_mcp")
            self.assertFalse(state["verified"])
            self.assertEqual(state["arguments"],{"include_creation_groups":True,"limit":1})
            self.assertIn("宿主",self.invoke("destinations",ok=False))
            self.assertTrue(json.loads(self.project(self.response([self.group_a])))["group_id"])
            self.assertFalse(list(self.root.rglob("load_env.py")))
            client=next(self.root.rglob("video_client.py"))
            self.assertNotIn("load_env",client.read_text())
        finally:env.unlink()
    def test_lite_video_inventory_and_denials(self):
        from unittest.mock import Mock
        with patch.object(sys,"path",[str(self.root/"scripts")]+sys.path):
            import vf
            api=Mock()
            api._mcp_json_request.return_value={"tools":[{"name":n} for n in ["project.open","artifact.read","studio.discover_tools"]]}
            names=sorted(vf.VIDEO_TOOLS)
            api.call_mcp_tool.side_effect=[dict(tools=[dict(name=names[0])],next_offset=1),
                dict(tools=[dict(name=n) for n in names[1:]]),dict(tools=[dict(name="artifact.lookup")])]
            tools=vf.inventory(api,None,["video","artifact"])
            self.assertEqual(api.call_mcp_tool.call_args_list[1].args[-1]["offset"],1)
            caps=dict(route=vf.ROUTE,model=vf.MODEL,configured=True,operator_managed=True,
                      readiness="scaled_to_zero",wake_on_task=True,quality_profiles=[vf.PROFILE])
            route=vf.h3(dict(routes=[caps]))
            self.assertEqual(vf.readiness("shot",tools,video=route)["state"],"available")
            for k in names+["project.open","artifact.read","artifact.lookup"]:
                self.assertIn(k,vf.readiness("shot",set(tools)-{k},video=route)["missing"])
            for bad in ({"paid":True},{"wake_on_task":False},{"readiness":"stopped"},{"enabled":False}):
                self.assertIsNone(vf.h3(dict(routes=[dict(caps,**bad)])))
            api.call_mcp_tool.side_effect=[dict(tools=[],next_offset=0)]
            with self.assertRaises(ValueError):vf.inventory(api,None,["video"])

    def test_explicit_tail_stops_before_discovery(self):
        with tempfile.TemporaryDirectory() as folder:
            shot = Path(folder) / "shot.json"
            fixed = "vfa1_01900000-0000-7000-8000-000000000001"
            for prompt, extra in (("按这两张图做首尾帧", {}),
                                  ("用选定的原图开场，第二张图收尾", {"image_task_id": "imgtask-001"})):
                data = dict(prompt=prompt, artifact_id=fixed, last_frame_id=fixed[:-1]+"2", **extra)
                shot.write_text(json.dumps(data))
                for operation in ("shot-prepare", "shot-submit"):
                    self.assertIn("不支持指定尾帧", self.invoke(operation, folder, ok=False))
                    self.assertEqual(json.loads(shot.read_text()), data)
                self.assertEqual(list(Path(folder).iterdir()), [shot])

    def test_portrait_decisions_at_actual_beat(self):
        with patch.object(sys,"path",[str(self.root/"scripts")]+sys.path):
            import vf, routing, shot_draft as draft
            src = dict(stage="shoot", shot_id="S1", brief="拍一位等车的乘客",
                       problem="她抬眼望来，抬手擦去眉边的雨水，不要挡眼睛。")
            plan = self.routed(**src)
            self.assertEqual(plan["candidate"]["topic"],"机位单练｜遮挡排查")
            self.assertEqual(plan["expert"], "craft-camera")
            self.assertIn("crew-shot",plan["crew"])
            self.assertTrue(plan["consultation"]["text"])
            for path in ("指尖沿颧骨把发丝拢到耳后，手始终在眼鼻唇外侧，视线回到镜头。",
                         "抬手时指腹避开双眼，怎样同时交代表情？"):
                self.assertTrue(routing.hand_visibility(path))
                self.assertEqual(self.routed(**dict(src,problem=path))["expert"],"craft-camera")
            for text in ("手指沿杯子外侧滑落，眼神看向门边", "不要抬手挡住眼睛，只调灯光", "手握住杯子，眼神看着窗外", "画面里只有街灯"):
                self.assertNotEqual(self.routed(**dict(src,problem=text))["issue"],"hand_visibility")
            self.assertFalse(self.routed(**dict(src,locked="camera")).get("expert"))
            take = {"director":{"beats":[{"id":"B1","action":"她抬眼望来","camera":{"movement":"固定"}},
                                    {"id":"B2","action":"指尖沿眉梢外侧擦去雨水，不挡眼睛","camera":{"movement":"停在侧面"}}]},
                    "preserve":["胸上中近景"]}
            method = plan["consultation"]["revision"]
            trace = dict(expert=plan["expert"],consultation_method=method)
            note = dict(role="craft-camera",reviewer="E",method=method,advice="先留眼神，再停在侧面",
                        tradeoff="指尖离镜头更远",test="擦过眉梢时仍见瞳孔",decision="adopt",
                        beat_id="B2",field="camera.movement",value="停在侧面",reason="先保表情")
            choice = dict(decision="adopt",cue="指尖沿眉梢外侧",beat_id="B2",field="action",
                          value=take["director"]["beats"][1]["action"])
            unit=dict(routing=choice,sessions=dict(director="D",submitter="S",identity="I"))
            def check(role=trace):
                return draft.verify_decisions(take,unit,dict(role),vf.LIB)
            with self.assertRaisesRegex(ValueError,"缺本次工艺"):check()
            unit["consultation"]=note
            with self.assertRaisesRegex(ValueError,"重新派单"):check(dict(expert=None))
            for obj,key,bad in [(note,"reviewer","S"),(note,"test",""),(note,"method","假的"),
                               (note,"beat_id","B1"),(note,"decision","decline"),(choice,"beat_id","B1"),
                               (note,"value","假的"),(note,"field","reason"),(choice,"field","camera.angle")]:
                with patch.dict(obj,{key:bad}), self.assertRaises(ValueError):check()
            self.assertEqual(check()["consultation"]["applied"]["value"],"停在侧面")
            with patch.dict(take,preserve=["抬手时不要挡眼睛"]), patch.dict(note,beat_id="B1",value="固定"):
                with self.assertRaisesRegex(ValueError,"发生风险的拍"):check()
            with patch.dict(take,preserve=["抬手时不要挡眼睛"], cast={}):
                self.assertEqual(draft.hand_beats(take), {"B2"})
            with patch.dict(choice,decision="decline"),self.assertRaisesRegex(ValueError,"未采用"):check()
            rejected={k:v for k,v in note.items() if k not in {"beat_id","field","value"}}
            rejected["decision"]="decline"
            with patch.dict(unit,consultation=rejected):
                self.assertNotIn("applied",check()["consultation"])

    def test_render_five_beats_one_source(self):
        with patch.object(sys,"path",[str(self.root/"scripts")]+sys.path):
            import shot_draft as draft
            spans=[0,48,84,156,204,240]
            beats=[dict(id=f"B{i+1}",frames=[a,b],action=f"第{i+1}个动作",
                        camera=dict(framing="中近景",angle="平视",movement=f"运动{i+1}"))
                   for i,(a,b) in enumerate(zip(spans,spans[1:]))]
            beats[1].update(cue="风停",expression="微微眯眼",sound="远处钟声",lighting="路灯亮起",dialogue="到了")
            take=dict(schema_version="vf.shot.draft/1",shot_id="S1",revision="r01",
                      clock=dict(fps_num=24,fps_den=1,frames=240),intent="认出来了",preserve=["发顶完整"],
                      first_frame=dict(role="start",approval="approved",version_id="F",sha256="b"*64),
                      cast={"人":"A"},director=dict(appearance="年轻旅人",scene="巷口",sound="脚步",music="无",beats=beats))
            with patch.dict(take["cast"], {"人":None}):
                self.assertTrue(draft.render(take,preview=True)["prompt"])
                with self.assertRaisesRegex(ValueError,"逐人绑定"):draft.render(take)
            prompt=draft.render(take)["prompt"]
            for word in ("风停","微微眯眼","远处钟声","路灯亮起","到了","发顶完整","8.5–10秒"):
                self.assertIn(word,prompt)
            self.assertEqual(prompt.count("本镜节拍　"),5)
            for i,b in enumerate(beats):
                with patch.dict(b["camera"],movement="不跟手"):
                    self.assertEqual(draft.render(take)["prompt"],prompt.replace(f"运动{i+1}","不跟手"))
            for obj,key,bad in [(beats[2],"frames",[85,156]),(beats[1],"id","B1"),(beats[-1],"frames",[204,239]),
                                (beats[0],"after","B2"),(take,"prompt","私稿"),(take["cast"],"人","F"),
                                (take["first_frame"],"approval","pending"),(beats[0],"action","<Picture 2>"),
                                (beats[1]["camera"],"movement",""),(take["clock"],"fps_num",25)]:
                with patch.dict(obj,{key:bad}),self.assertRaises(ValueError): draft.render(take)
            with patch.dict(take["director"],beats=beats[:2]+beats[3:]), self.assertRaises(ValueError):
                draft.render(take)
            for action in ("单手别发，指尖不遮眼睛", "她抬眼望向镜头", "指尖拢发，手始终在眼鼻唇外侧"):
                with patch.dict(beats[2],action=action), patch.dict(take,cast={}), self.assertRaisesRegex(ValueError,"定脸"):
                    draft.render(take)
            with patch.dict(take,cast={}), patch.dict(take["director"],appearance="水面浮叶"):
                self.assertTrue(draft.render(take)["prompt"])
            with self.assertRaisesRegex(ValueError,"重复"):draft.parse('{"clock":{}, "clock":{}}')

    def test_remote_take(self):
        import argparse
        from unittest.mock import Mock
        runtime=self.root/"assets/runtime"
        with patch.object(sys,"path",[str(self.root/"scripts"),str(runtime/"verdantflare-crew-shot/scripts"),
            str(runtime/"verdantflare-atomic-video/scripts")]+sys.path),tempfile.TemporaryDirectory() as tmp:
            import vf, remote_shot as remote
            folder=Path(tmp)
            def save(name,obj):
                (folder/(name+".json")).write_text(json.dumps(obj))
            manifest=vf.verify()
            a=argparse.Namespace(folder=folder,host=False,command="shot-prepare")
            sha="b"*64
            cue="她抬眼望向门口"
            project="01900000-0000-7000-8000-000000000001"
            revision=project[:-1]+"2"
            aid="vfa1_"+project[:-1]+"3"
            face=project[:-1]+"4"
            draft = dict(schema_version="vf.shot.draft/1", shot_id="S1", revision="r01",
                clock=dict(fps_num=24, fps_den=1, frames=144), intent="她发现来人", preserve=["书房不变"],
                first_frame=dict(role="start", approval="approved", version_id=aid[5:], sha256=sha),
                cast={"人":face}, director=dict(appearance="她低头看书", scene="书房", sound="翻书", music="无",
                    beats=[dict(id="B1",frames=[0,144],action=cue+"。视线停在门上。",
                                camera=dict(framing="中景",angle="平视",movement="固定"))]))
            draft_text=json.dumps(draft)
            (folder/"Shot.yaml").write_text(draft_text)
            preview=json.loads(self.invoke("shot-preview",str(folder)))
            prompt=preview["prompt"]
            transport=dict(project_id=project,revision_id=revision,shot_id="S1",artifact_id=aid,
                           idempotency_key="test-1",aspect_ratio="16:9")
            spec=dict(transport,sha256=sha,duration_seconds=6,prompt=prompt)
            save("shot",transport)
            api=Mock()
            media=dict(type="image",width=1344,height=768)
            src=dict(status="hit",artifact_id=aid,sha256=sha,size=12,mime="image/png")
            req=remote.frame_request(spec,lambda *_: src)
            mapping=[dict(tag="<Picture 1>",role="images",artifact_id=aid,purpose="first_frame")]
            files=[]
            receipts=[]
            for key,path,checksum in [("script","Shots/S1/Shot.yaml",preview["draft_sha256"]),
                                      ("start","Frames/start.png",sha),("face","Cast/lead.png","a"*64)]:
                ref=dict(store_id="store",artifact_id="file-"+key,version_id={"start":aid[5:],"face":face,"script":project[:-1]+"5"}[key])
                files.append(dict(file_id=key,path=path,content_ref=ref))
                mode="text" if key=="script" else "metadata"
                response=dict(mode=mode,version=dict(ref,sha256=checksum,mime="text/plain" if key=="script" else "image/png"))
                if key=="script": response["text"]=draft_text
                receipts.append(dict(arguments=dict(mode=mode,content_ref=ref,access=dict(project_id=project,project_revision_id=revision)),
                                     result=response))
            selected=dict(purpose="identity:人",file_ids=["face"])
            head=dict(project_id=project,can_write=True,revision_id=revision,manifest=dict(files=files,selections=[selected]))
            quote=dict(input_digest="sha256:"+"1"*64,image_guidance="first_frame",prompt=prompt,status="validated",
                reference_mapping=mapping,reference_media=dict(images=[media]),resolved_output=dict(frames=158,width=1344,height=768))
            tools={k:{"properties":dict.fromkeys(req,{})} for k in vf.VIDEO_TOOLS|{"artifact.lookup","project.open","artifact.read"}}
            results={"project.open":head,"artifact.lookup":src,"video.preflight":quote,
                "video.capabilities":dict(routes=[dict(route=vf.ROUTE,model=vf.MODEL,quality_profiles=[vf.PROFILE],
                    configured=True,operator_managed=True,readiness="ready")])}
            accepted=dict(task_id="task",request_id="test-1",project_id=project,route=vf.ROUTE,
                          image_guidance="first_frame",reference_mapping=mapping,status="queued")
            sent=[]
            def call(config,tool,data):
                if tool=="video.create":
                    sent.append(data)
                    if len(sent)>1:raise RuntimeError("lost")
                    return accepted
                if tool=="artifact.read":
                    return next(r["result"] for r in receipts if r["arguments"]==data)
                return results[tool]
            api.call_mcp_tool.side_effect=call
            with patch.object(remote.vf,"config",return_value=None),patch.object(remote.vf,"inventory",return_value=tools):
                b=remote.run(a,manifest,api)
                self.assertEqual(b["state"],"needs_review")
                for target,key,invalid in [(src,"status","prepared"),(src,"project_id","X"),(src,"sha256","c"*64),
                       (head,"can_write",False),(head,"revision_id","x"),(quote,"prompt","different"),(quote,"prompt",prompt+" "),
                       (quote,"can_submit",False),(mapping[0],"artifact_id","art_b")]:
                    with patch.dict(target,{key:invalid}), self.assertRaises(ValueError):
                        remote.run(a,manifest,api)
                self.assertEqual(b["draft"]["cast"],{"人":face})
                for target,key,wrong in [(head["manifest"],"selections",[]),
                     (head["manifest"],"selections",[selected,selected]),
                     (head["manifest"],"files",files+files[:1]),
                     (selected,"file_ids",["start"]),
                     (receipts[2]["result"]["version"],"sha256",sha),
                     (receipts[0]["result"],"text",draft_text+" "),
                     (receipts[1]["result"]["version"],"sha256","c"*64)]:
                    with patch.dict(target,{key:wrong}),self.assertRaises(ValueError):
                        remote.run(a,manifest,api)
                for other,why in [(spec,"母稿字段"),(dict(transport,artifact_id="vfa1_"+face),"固定编号")]:
                    save("shot",other)
                    with self.assertRaisesRegex(ValueError,why):remote.run(a,manifest,api)
                save("shot",transport)
                fp=b["fingerprint"]
                case=dict(stage="shoot",shot_id="S1",brief="书房",shot=prompt,problem="动作")
                plan=remote.routing.route(case,vf.LIB,manifest)
                unit=dict(shot_id="S1",fingerprint=fp,actors=["人"],sessions=dict(identity="I",director="D",submitter="S"),
                    after_compaction=False,execution=dict(opening="她低头看书",changes=[cue],ending="视线停在门上"),
                    routing=dict(input=case,plan_sha256=plan["plan_sha256"],decision="decline" if plan["candidate"] else "basic",
                                 cue=cue,test="视线落在门口",reason="保留落点"))
                save("unit",unit)
                common=dict(first_frame_sha256=sha,fingerprint=fp)
                sem=dict(rule_reads=[dict(shot_id="S1",session="S",idempotency_key="test-1",phase="before_submit",
                         field="prompt",value=prompt,rule=r,decision=cue) for r in ("岗位基本方法",remote.gate.EXECUTION_RULE)],
                         execution=dict(common,reviewer="D",opening_ready=True,prompt_consistent=True,single_change=True,conflicts=[]),
                         checks={role:dict(common,reviewer=name,passed=True,remaining_defects=[],observation="视线在书上")
                                 for role,name in (("identity","I"),("director","D"))})
                sem["checks"]["director"]["unit_sha256"]=remote.digest(unit)
                sem["checks"]["identity"]["people"]={"人":dict(passed=True,basis=face,observation="眼形一致")}
                a.command="shot-submit"
                with self.assertRaisesRegex(ValueError,"缺审核"):remote.run(a,manifest,api)
                for target,key,bad in [(sem["checks"]["identity"]["people"]["人"],"basis","首图自证"),
                      (sem["checks"]["identity"],"passed",False),(sem["checks"]["identity"],"reviewer","S"),
                      (sem["checks"]["identity"],"first_frame_sha256","a"*64),(sem["execution"],"conflicts",["开口"]),
                      (sem,"rule_reads",[]),(sem["execution"],"opening_ready",False)]:
                    with patch.dict(target,{key:bad}),self.assertRaises(ValueError):
                        save("semantics",sem)
                        remote.run(a,manifest,api)
                save("semantics",sem)
                with patch.dict(src,artifact_id="art_b"),patch.dict(mapping[0],artifact_id="art_b"),self.assertRaises(ValueError):
                    remote.run(a,manifest,api)
                current=receipts[0]["result"]
                with patch.dict(current["version"],sha256=hashlib.sha256((draft_text+" ").encode()).hexdigest()), \
                     patch.dict(current,text=draft_text+" "), self.assertRaisesRegex(ValueError,"签发"):
                    remote.run(a,manifest,api)
                self.assertFalse(sent)
                a.command="shot-check"
                self.assertEqual(remote.run(a,manifest,api)["state"],"review_checked")
                # Keep the valid frame fixed. A new draft and provisional advice
                # cannot inherit the book shot's sign-off or bypass consultation.
                import copy
                take=copy.deepcopy(draft)
                take["revision"]="r02"
                action="指尖沿眉梢外侧拭去雨水，不挡眼睛。"
                beat=take["director"]["beats"][0]
                beat.update(action=action+"视线停在门上。")
                beat["camera"]["movement"]="稳住侧面"
                raw=json.dumps(take)
                new_prompt=remote.shot_draft.render(take)["prompt"]
                with patch.dict(current["version"],sha256=hashlib.sha256(raw.encode()).hexdigest()), \
                     patch.dict(current,text=raw),patch.dict(quote,prompt=new_prompt):
                    with self.assertRaisesRegex(ValueError,"签发"): remote.run(a,manifest,api)
                    a.command="shot-prepare"
                    current_binding=remote.run(a,manifest,api)
                    fp2=current_binding["fingerprint"]
                    self.assertNotEqual(fp2,fp)
                    case2=dict(case,shot=action,problem="她抬手擦眉梢，如何不挡眼睛？")
                    plan2=remote.routing.route(case2,vf.LIB,manifest)
                    unit2=copy.deepcopy(unit)
                    unit2["fingerprint"]=fp2
                    unit2["execution"]["changes"]=[action]
                    unit2["routing"].update(input=case2,plan_sha256=plan2["plan_sha256"],decision="adopt",
                       cue=action,beat_id="B1",field="action",value=beat["action"])
                    sem2=copy.deepcopy(sem)
                    for entry in sem2["rule_reads"]:
                        entry.update(value=new_prompt,decision=action)
                    sem2["rule_reads"][0]["rule"]=plan2["candidate"]["topic"]
                    for check in [sem2["execution"],*sem2["checks"].values()]:check["fingerprint"]=fp2
                    def check_take():
                        sem2["checks"]["director"]["unit_sha256"]=remote.digest(unit2)
                        save("semantics",sem2)
                        save("unit",unit2)
                        return remote.run(a,manifest,api)
                    a.command="shot-check"
                    with self.assertRaisesRegex(ValueError,"缺本次工艺"):check_take()
                    unit2["consultation"]=dict(role="craft-camera",reviewer="E",method=plan2["consultation"]["revision"],
                        decision="adopt",reason="保留表情",tradeoff="牺牲手部大小",advice="稳住机位让手走外侧",
                        test="手指和眼角间始终有空隙",beat_id="B1",field="camera.movement",value="稳住侧面")
                    checked=check_take()
                    self.assertEqual(checked["routing"]["consultation"]["applied"]["value"],"稳住侧面")
                    self.assertIn("稳住侧面",checked["request"]["prompt"])
                    self.assertNotIn("牺牲手部大小",checked["request"]["prompt"])
                    self.assertFalse(sent)
                save("unit",unit)
                save("semantics",sem)
                a.command="shot-submit"
                self.assertEqual(remote.run(a,manifest,api)["task_id"],"task")
                self.assertEqual(sent,[req])
                with tempfile.TemporaryDirectory() as other:
                    dest=Path(other)
                    for name in ("unit","semantics","shot"):
                        (dest/(name+".json")).write_bytes((folder/(name+".json")).read_bytes())
                    host={"schemas":tools,"artifact.read":receipts}
                    pre={k:v for k,v in req.items() if k!="idempotency_key"}
                    for name,args in [("project.open",dict(project_id=project,require_write=True)),
                            ("video.capabilities",{}),("video.preflight",pre),
                            ("artifact.lookup",dict(project_id=project,artifact_id=aid))]:
                        host[name]=dict(arguments=args,result=results[name])
                    (dest/"host.json").write_text(json.dumps(host))
                    handoff=remote.run(argparse.Namespace(folder=dest,command="shot-submit",host=True),manifest,api)
                    self.assertEqual(handoff["arguments"],req)
                    self.assertFalse(handoff["generated"])
                    self.assertEqual(len(sent),1)
                with self.assertRaisesRegex(ValueError,"已有"):remote.run(a,manifest,api)
                for name in ("attempt.json","journal.json"):(folder/name).unlink()
                with self.assertRaisesRegex(ValueError,"待核实"):remote.run(a,manifest,api)
                with self.assertRaisesRegex(ValueError,"已有"):remote.run(a,manifest,api)
                self.assertEqual(len(sent),2)
                def status(name,args):
                    self.assertEqual(name,"video.status")
                    self.assertEqual(args,dict(project_id=project,idempotency_key="test-1"))
                    return dict(args,task_id="task",video_task_id="task")
                self.assertEqual(remote.recover_task(status,folder,project)["request"],req)
                save("shot",dict(transport,shot_id="S2"))
                with self.assertRaisesRegex(ValueError,"投送记录已改变"):
                    remote.recover_task(status,folder,project)
                save("shot",spec)
                save("attempt",dict(request=req))
                self.assertEqual(remote.recover_task(status,folder,project)["request"],req)

    def test_integrity(self):
        f=self.root/'assets/roles/crew-shot/role.md'
        data=f.read_bytes()
        try:
            f.write_bytes(data+b'x')
            self.assertIn('file changed',self.invoke('verify',ok=False))
        finally:f.write_bytes(data)
    def test_paths(self):
        self.invoke('read','crew-shot','../../../../SKILL.md',ok=False)
        for f in [self.root/'SKILL.md',*(self.root/'references').glob('*.md')]:
            for ref in re.findall(r'\]\(([^)]+)\)',f.read_text()):
                self.assertTrue((f.parent/ref.partition("#")[0]).is_file(),ref)

if __name__=='__main__':
    unittest.main()
