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
        for key in ("vf","assemble","destination","project_start"):
            previous=sys.modules.pop(key,None)
            cls.addClassCleanup(lambda k=key,old=previous:
                sys.modules.pop(k,None) if old is None else sys.modules.__setitem__(k,old))
    def invoke(self,*args,ok=True):
        p=subprocess.run([sys.executable,'-B',str(self.root/'scripts/vf.py'),*args],cwd=self.base,env={},
                         capture_output=True,text=True)
        self.assertEqual(p.returncode==0,ok,p.stderr)
        return p.stdout if ok else p.stderr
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
            self.assertTrue(a["vf_director"].startswith("0.1.5:"))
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
            prefix="0.1.5:"+digest+":"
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
                    vf.run(argparse.Namespace(command="shoot",packet=None,basis=None,digest=None,journal=None))
            self.assertEqual([s["name"] for s in seen],["project.list","project.create","video.preflight"])
            self.assertEqual(seen[1]["arguments"],payload)
            self.assertEqual(seen[2]["arguments"],{"project_id":"synthetic"})
            markers=[s["_meta"]["ai.verdantflare/director"] for s in seen]
            self.assertTrue(all(m.startswith(prefix) for m in markers))
            self.assertEqual(markers[0],markers[1])
            self.assertNotEqual(markers[0],markers[2])
        finally:
            del sys.path[:3]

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
