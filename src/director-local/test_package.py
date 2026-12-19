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
        for key in ("vf","assemble","destination","project_start","routing","delivery","production_gate","video_client","validate_reference_reuse"):
            previous=sys.modules.pop(key,None)
            cls.addClassCleanup(lambda k=key,old=previous:
                sys.modules.pop(k,None) if old is None else sys.modules.__setitem__(k,old))
    def invoke(self,*args,ok=True):
        p=subprocess.run([sys.executable,'-B',str(self.root/'scripts/vf.py'),*args],cwd=self.base,env={},
                         capture_output=True,text=True)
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
                return subprocess.run([sys.executable,"-B",str(self.root/"scripts/vf.py"),
                    "project-start","广告",str(src),*extra],env={},cwd=folder,capture_output=True,text=True)
            first=json.loads(invoke("--host").stdout)
            self.assertEqual(first["state"],"use_host_mcp")
            self.assertEqual(first["next_tool"],"project.create")
            a=first["arguments"]
            self.assertEqual(a["vf_destination"],"auto")
            self.assertNotIn("group_id",a)
            self.assertTrue(a["vf_director"].startswith("0.1.8:"))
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
            prefix="0.1.8:"+digest+":"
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
        result=subprocess.run([sys.executable,"-B",gate,"submit-video"],env={},capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("Local media disabled",result.stderr)
        request=self.base/"bypass.json"
        for op in ("video.import_chunk","image.import_prepare","artifact.write","artifact.read","video.create"):
            request.write_text(json.dumps(dict(mode="download")))
            self.assertIn("ValueError",self.invoke("call",op,str(request),ok=False))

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
            self.assertTrue(vf.h3(dict(routes=[dict(route,operator_managed=True,readiness='scaled_to_zero')])))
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
                self.assertTrue((f.parent/ref).is_file(),ref)

if __name__=='__main__':
    unittest.main()
