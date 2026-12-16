"""Build file bindings from actual evidence, never invent observations or approvals."""
import base64
import hashlib
import json
import time
import uuid
from pathlib import Path

def uuid7():
    return str(uuid.UUID(int=((time.time_ns()//1000000)<<80) | (7<<76) |
                     (uuid.uuid4().int & ((1<<76)-1))))

def ingest(call,project,path):
    data=path.read_bytes()
    sha=lambda b:hashlib.sha256(b).hexdigest()
    spec=dict(project_id=project,idempotency_key="vf-local-"+sha(data)[:32],filename=path.name,
              size=len(data),sha256=sha(data),purpose="reference")
    def invoke(name,args):
        out=call("video.import_"+name,args)
        if out.get("error") or out.get("error_code"):
            raise ValueError("import "+name+" rejected, reconcile import_status")
        return out
    result=invoke("prepare",spec)
    if result.get("status")!="committed":
        key=dict(project_id=project,import_id=result["import_id"])
        pos=int(result.get("offset",0))
        if not 0<=pos<=len(data):raise ValueError("invalid offset")
        while pos<len(data):
            chunk=data[pos:pos+220000]
            invoke("chunk",dict(key,offset=pos,content_base64=base64.b64encode(chunk).decode(),sha256=sha(chunk)))
            pos+=len(chunk)
        result=invoke("commit",key)
    media=result["artifact"]
    if media["sha256"]!=spec["sha256"] or media["project_id"]!=project or not media.get("artifact_id"):
        raise ValueError("import mismatch")
    return result

def packet(folder,unit,digest,save):
    import validate_reference_reuse as refs
    def spec(key):
        p=folder/(key+".json")
        return dict(path=p.name,sha256=refs.digest(p))
    if spec("basis")["sha256"]!=digest: raise ValueError("director basis changed")
    request=json.loads((folder/"request.json").read_text())
    args=request.get("arguments",request)
    imports=json.loads((folder/"imports.json").read_text())
    slots,_=refs.input_slots(args)
    rows={row["artifact_id"]:row for row in imports}
    if len(rows)!=len(imports): raise ValueError("duplicate import")
    bindings=[dict(s,key=rows[s["artifact_id"]]["key"],sha256=rows[s["artifact_id"]]["sha256"]) for s in slots]
    locks=dict(project_id=args["project_id"],request_sha256=refs.request_digest(request),input_bindings=bindings)
    target=folder/"locks.json"
    if target.exists():
        if json.loads(target.read_text())!=locks: raise ValueError("request changed, start a new take")
    else:save(target,locks)
    output=dict(unit=unit,basis_sha256=digest)
    for key in ("request","imports","audit","locks","prompt_preflight","action","camera","semantics"):
        output[key]=spec(key)
    return output
