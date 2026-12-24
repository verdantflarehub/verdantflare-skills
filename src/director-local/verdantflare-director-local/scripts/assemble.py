"""Build file bindings from actual evidence, never invent observations or approvals."""
import json
import time
import uuid
from pathlib import Path

def uuid7():
    return str(uuid.UUID(int=((time.time_ns()//1000000)<<80) | (7<<76) |
                     (uuid.uuid4().int & ((1<<76)-1))))

def packet(folder,unit,digest,save):
    import validate_reference_reuse as refs
    def spec(key):
        p=folder/(key+".json")
        return dict(path=p.name,sha256=refs.digest(p))
    if spec("basis")["sha256"]!=digest: raise ValueError("director basis changed")
    request=json.loads((folder/"request.json").read_text(encoding="utf-8"))
    args=request.get("arguments",request)
    imports=json.loads((folder/"imports.json").read_text(encoding="utf-8"))
    slots,_=refs.input_slots(args)
    rows={row["artifact_id"]:row for row in imports}
    if len(rows)!=len(imports): raise ValueError("duplicate import")
    bindings=[dict(s,key=rows[s["artifact_id"]]["key"],sha256=rows[s["artifact_id"]]["sha256"]) for s in slots]
    locks=dict(project_id=args["project_id"],request_sha256=refs.request_digest(request),input_bindings=bindings)
    target=folder/"locks.json"
    if target.exists():
        if json.loads(target.read_text(encoding="utf-8"))!=locks: raise ValueError("request changed, start a new take")
    else:save(target,locks)
    output=dict(unit=unit,basis_sha256=digest)
    for key in ("request","imports","audit","locks","prompt_preflight","action","camera","semantics"):
        output[key]=spec(key)
    return output
