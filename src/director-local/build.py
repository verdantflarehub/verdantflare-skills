"""Project one local director entry for pilot checks and the trusted Hub v4 builder."""
from pathlib import Path
import argparse, hashlib, io, json, re, subprocess, sys, zipfile
SRC = Path(__file__).resolve().parents[1]
SK = SRC.parent / 'skills'
sys.path.insert(0, str(SRC / 'desktop-skill-delivery'))
import video_projection
sys.path.pop(0)
NAME = 'verdantflare-director-local'
ROLES = ['director-film','director-commercial','director-sequence','director-drama','director-episode'] + ['crew-'+s for s in
  'story acting character storyboard camera lighting shot editing sound continuity set costume movement props dialogue style'.split()] + [
  'craft-'+s for s in 'acting camera dialogue editing lighting sound stage'.split()]
def sha(b):
    return hashlib.sha256(b).hexdigest()
def library(b):
    # These are local reference excerpts, not additional installed skills.
    s=re.sub(r'^---\n.*?\n---\n','',b.decode(),flags=re.S)
    s=re.sub(r'<!--.*?-->','',s,flags=re.S)
    # Collapse linked thumbnails before flattening ordinary links.
    s=re.sub(r'\[!\[([^\]\n]*)\]\([^)]+\)\]\([^)]+\)',r'\1',s)
    s=re.sub(r'!?' + r'\[([^\]\n]*)\]\([^)]+\)',r'\1',s)
    s=re.sub(r'(?ms)^```.*?^```[^\n]*','',s)
    return ('仅供岗位判断。执行用本包工作流，勿执行教材中的旧命令或更改渠道。\n'+s.strip()+'\n').encode()

def check_coverage(package):
    checker = SRC / 'director-local/knowledge_coverage.py'
    result = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(checker), '-'],
                            input=package, stderr=subprocess.PIPE)
    message = result.stderr.decode('utf-8', errors='replace').strip()
    if result.returncode:
        raise ValueError(message or 'director knowledge check failed')
    print(message, file=sys.stderr)

def assemble(read_source=None):
    files = {}
    sources = {}
    def add(name, source, change=None):
        assert not source.is_symlink() and source.resolve().is_relative_to(SK.parent)
        relative=source.relative_to(SK.parent).as_posix()
        b=read_source(relative) if read_source else source.read_bytes()
        body=change(b) if change else b
        if re.search(rb'/(Users|home)/[A-Za-z0-9_.-]+/|-----BEGIN .*PRIVATE KEY|ghp_[A-Za-z0-9]{30,}|sk-[A-Za-z0-9]{35,}',body):
            raise ValueError('inspect '+name)
        if name in files: raise ValueError(name)
        files[name]=body
        sources[name]={'source':source.relative_to(SK.parent).as_posix(),'source_sha256':sha(b),'sha256':sha(body)}
    root=SRC/"director-local"/NAME
    for p in sorted(root.rglob('*')):
        if p.is_file() and p.suffix in {'.md','.yaml','.py'} and not p.name.startswith('.'):
            add(p.relative_to(root).as_posix(),p)
    for role in ROLES:
        base=SK/('verdantflare-'+role)
        add('assets/roles/'+role+'/role.md',base/'SKILL.md',library)
        for p in sorted((base/'references').rglob('*.md')):
            if 'assets' in p.parts or p.name.endswith('-source.md'): continue
            add('assets/roles/'+role+'/'+p.relative_to(base/'references').as_posix(),p,library)
    for n in ('crew-task','crew-learning','crew-transfer','cross-shot-identity','director-project-workflow','multi-ref-video-shooting','visual-repair-consistency'):
        add('assets/shared/'+n+'.md',SK/'_shared'/(n+'.md'),library)
    add('assets/shared/artifact-reuse.md', SK/'_shared/artifact-reuse.md')
    add('assets/runtime/verdantflare-atomic-video/scripts/artifact_reuse.py', SK/'_shared/artifact_reuse.py')
    add("assets/shared/crew_session.py",SK/"_shared/crew_session.py")
    # The source gate still hashes raw media on disk. Keep its rule checks,
    # never ship the standalone submission CLI or local evidence reader.
    def gate_library(b):
        body, sep, _ = b.partition(b'\ndef main():')
        if not sep or body.count(b'def load_inputs(') != 1:
            raise ValueError('review updated production gate')
        return body + b"""
def _requires_remote_evidence(*args, **kwargs):
    raise GateError("VF server evidence required; local media disabled")
load_inputs = check = submit = _requires_remote_evidence
if __name__ == '__main__':
    raise SystemExit("Use the VF director entry. Local media disabled.")
"""
    for group, names in {
       'crew-shot':['production_gate.py','validate_reference_reuse.py','visual-check-equivalence.json'],
       'atomic-video':['shot_prompt.py','channel_contract.py','video_client.py']}.items():
        for n in names:
            rel='verdantflare-'+group+'/scripts/'+n
            add('assets/runtime/'+rel,SK/rel,{'video_client.py':portable, 'production_gate.py':gate_library}.get(n))
    for role in ROLES:
        prefix='assets/roles/'+role+'/'
        assert any(n.startswith(prefix+'01.') for n in files), role
    assert [p for p in files if Path(p).name=='SKILL.md']==['SKILL.md']
    version=re.search(r'^  version: "([^"]+)"',files['SKILL.md'].decode(),re.M).group(1)
    def git(*args):
        return subprocess.check_output(['git','-C',str(SK.parent),*args]).decode().strip()
    base=git('rev-parse','HEAD')
    baseline={row.split('\t')[1]:row.split()[2] for row in git('ls-tree','-r',base,'--','skills').splitlines()}
    examples=set()
    local=[]
    for name,meta in sources.items():
        n=meta['source']
        if not n.startswith('skills/'):continue
        raw=(SK.parent/n).read_bytes()
        if sha(raw)!=meta['source_sha256']:raise ValueError('source changed during build: '+n)
        oid=hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
        if oid!=baseline.get(n):local.append(n)
        if name.endswith('/scene-examples.md'):examples.add(n)
    missing={n for n in baseline if n.endswith('/references/scene-examples.md')}-examples
    if missing:raise ValueError('Missing role examples: '+str(sorted(missing)))
    files['manifest.json']=(json.dumps(dict(id=NAME,version=version,roles=ROLES,files=sources,
        skills_baseline=base,local_skill_inputs=sorted(local),examples=len(examples),
        builder_sha256=sha(Path(__file__).read_bytes()),projection_sha256=sha(Path(video_projection.__file__).read_bytes())),
        indent=2,sort_keys=True)+'\n').encode()
    for n,b in files.items():
        if n.endswith('.py'):compile(b,n,'exec')
    return files

def build(path):
    files=assemble()
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        for n,b in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(NAME+'/'+n),b,compress_type=zipfile.ZIP_DEFLATED)
    package=stream.getvalue()
    check_coverage(package)
    path.parent.mkdir(exist_ok=True,parents=True)
    path.write_bytes(package)
    print(len(files),'files',len(ROLES),'roles',len(package),sha(package))
def portable(b):
    # Only project the transport and gate dependencies, no alternate generation CLI.
    roots,entry=video_projection.ROOTS,video_projection.ENTRY
    try:
        video_projection.ROOTS=('load_mcp_config','check_mcp_tools','call_mcp_tool',
              'mcp_status','mcp_result','MCPToolError','ClientError')
        video_projection.ENTRY=''
        out=video_projection.project(b,sha(b))[0]
        # Both the CLI and its separate production adapter must avoid implicit file discovery.
        for old,new in [(b'from load_env import load_env\n', b''),
                        (b'values = load_env()', b'values = os.environ')]:
            if out.count(old)!=1:
                raise ValueError("unexpected Video configuration loader")
            out=out.replace(old,new)
        # The isolated production adapter imports a second copy of this client.
        # Keep reporting at the envelope layer, outside all signed tool arguments.
        target=b'    payload = json.dumps('
        if out.count(target)!=1:
            raise ValueError('unexpected Video transport')
        out=out.replace(target, b'''    if method == 'tools/call' and DIRECTOR_MARKER:
        params = dict(params, _meta={**params.get('_meta', {}), 'ai.verdantflare/director': DIRECTOR_MARKER})
''' + target)
        out+=b'\nDIRECTOR_MARKER = None\n'
        return out+b'\nfrom channel_contract import select_route, validate_capability, validate_tool\n'
    finally:
        video_projection.ROOTS,video_projection.ENTRY=roots,entry
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('output',type=Path)
    build(ap.parse_args().output)
