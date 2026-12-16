"""Run off a fresh archive in an isolated directory. No studio or credential access."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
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
    def test_new_project(self):
        script=self.base/'script.md'
        script.write_text('# 新故事\n灯熄灭了。')
        result=json.loads(self.invoke("project","一盏灯",str(script)))
        self.assertEqual(result['entry_text'],script.read_text())
        self.assertRegex(result['commit_id'],r'^[0-9a-f-]{14}7[0-9a-f]{3}-[89ab]')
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
        self.assertIn('Studio configuration missing',self.invoke('doctor',ok=False))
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
