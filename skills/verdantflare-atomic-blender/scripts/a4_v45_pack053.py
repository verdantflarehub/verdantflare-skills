"""Pack MCP Cycles RGB16F and cube outputs for mesh-roam. Requires OpenCV and numpy."""
import zlib
from pathlib import Path
import cv2
import numpy as np

def pack(raw,out):
    rgb=np.frombuffer(zlib.decompress((raw/'rgb.z').read_bytes()),'<f2').reshape(8192,8192,3)
    for i in range(4):
        top=i*2048
        lo=max(0,top-12)
        v=rgb[lo:top+2060].astype('f')
        assert np.isfinite(v).all()
        mask=(v.max(2)>0).astype('f')
        def blur(a):
            return cv2.GaussianBlur(a,(9,9),1.55)
        mean=blur(v)/np.maximum(blur(mask),1.e-6)[:,:,None]
        # Smooth noise in flat areas while preserving strong shadow edges.
        blend=np.clip(np.abs(v-mean)/(mean+.08)-.15,0,.85)*mask[:,:,None]
        a=mean+(v-mean)*blend
        a[cv2.dilate(mask,np.ones((5,5),'uint8'))==0]=0
        words=a[top-lo:top-lo+2048].astype('<f2').view('<u2')
        words[:,1:]-=words[:,:-1]
        words[:,:,0]-=words[:,:,1]
        words[:,:,2]-=words[:,:,1]
        data=zlib.compress(words.tobytes(),6)
        (out/f'light{i}.z').write_bytes(data)
        print(i,len(data),flush=True)
    for i in range(2):
        p=f'probe{i}.z'
        data=(raw/p).read_bytes()
        cube=np.frombuffer(zlib.decompress(data),'<f2').reshape(6,256,256,4)
        assert np.isfinite(cube).all() and cube[:,:,:,:3].max()>0
        (out/p).write_bytes(data)


def package(original, model, collision, panorama, raw, dest):
    """Create a local web data directory and digest index, without publication."""
    import shutil,hashlib,json
    from PIL import Image
    dest.mkdir(parents=True,exist_ok=False)
    out=dest/'data'
    roam=out/'roam'
    shutil.copytree(original/'roam',roam)
    shutil.copyfile(model,out/'scene.glb')
    shutil.copyfile(collision,roam/'collision.json')
    shutil.copyfile(panorama,out/'8.jpg')
    Image.open(panorama).resize((4096,2048),Image.Resampling.LANCZOS).save(out/'4.jpg',quality=93)
    pack(raw,roam)
    def digest(p):
        return hashlib.sha256(p.read_bytes()).hexdigest()
    manifest=roam/'roam.json'
    r=json.loads(manifest.read_text(encoding='utf8'))
    r['model']['sha256']=digest(model)
    manifest.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8')
    files=[]
    for p in [out/'scene.glb',*sorted(roam.iterdir())]:
        role='model' if p.suffix=='.glb' else 'mesh_roam' if p==manifest else 'mesh_roam_data'
        name=p.relative_to(out).as_posix()
        files.append(dict(path=name,role=role,size=p.stat().st_size,sha256=digest(p),url='data/'+name))
    index=dict(files=files,cameraIds=[v['id'] for v in r['views']])
    (dest/'data.json').write_text(json.dumps(index,indent=2),encoding='utf8')
    other=[p for p in original.rglob('*') if p.is_file() and p.name!='scene.glb' and p.relative_to(original).parts[0]!='roam']
    assets=other+[p for p in out.rglob('*') if p.is_file()]
    if len(assets)>32 or sum(p.stat().st_size for p in assets)>160*2**20 or model.stat().st_size>48*2**20:
        raise ValueError("Package budget exceeded")

if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ('original','model','collision','panorama','raw','dest'):
        parser.add_argument(arg,type=Path)
    package(*vars(parser.parse_args()).values())
