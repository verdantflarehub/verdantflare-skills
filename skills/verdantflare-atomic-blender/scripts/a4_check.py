"""Check exported GLB UV triangles and unpack the embedded BaseColor set.

Usage: python a4_check.py <downloaded GLB>. Requires numpy, Pillow, Shapely 2.
"""
import hashlib
import io
import json
from pathlib import Path
import struct
import sys

import numpy as np
from PIL import Image
import shapely as sh


def verify(path):
    raw = path.read_bytes()
    magic,version,size,length,kind = struct.unpack_from('<4sIII4s',raw)
    assert (magic,version,size,kind)==(b'glTF',2,len(raw),b'JSON')
    doc = json.loads(raw[20:20+length])
    data = memoryview(raw)[28+length:]
    def view(i):
        v = doc['bufferViews'][i]
        start = v.get('byteOffset',0)
        return data[start:start+v['byteLength']]

    def read(i):
        a = doc['accessors'][i]
        dtype = {5121:'u1',5123:'<u2',5125:'<u4',5126:'<f4'}[a['componentType']]
        k = {'SCALAR':1,'VEC2':2,'VEC3':3}[a['type']]
        return np.frombuffer(view(a['bufferView']),dtype=dtype,offset=a.get('byteOffset',0),
                             count=a['count']*k).reshape(-1,k)

    result = dict(sha256=hashlib.sha256(raw).hexdigest(),meshes=len(doc['meshes']),sheets={})
    assert len(doc['meshes'])==242
    charts = {}
    for mesh in doc['meshes']:
        for prim in mesh['primitives']:
            m = doc['materials'][prim['material']]
            tx = m['pbrMetallicRoughness']['baseColorTexture']
            assert tx.get('texCoord',0)==0
            src = doc['textures'][tx['index']]['source']
            uv = read(prim['attributes']['TEXCOORD_0']).astype(float)
            assert np.isfinite(uv).all() and uv.min()>=0 and uv.max()<=1
            charts.setdefault(src,[]).append(uv[read(prim['indices']).reshape(-1,3)])
    folder = path.parent/(path.stem+'-textures')
    folder.mkdir(exist_ok=True)
    for src,groups in charts.items():
        im = doc['images'][src]
        image = bytes(view(im['bufferView']))
        name = Path(im['name']).stem
        assert name.startswith('BaseColor_') and im['mimeType']=='image/png'
        with Image.open(io.BytesIO(image)) as pic:
            w,h = pic.size
            pic.verify()
        assert max(w,h)<=4096
        triangles = sh.polygons(np.concatenate(groups)*[w,h])
        area = sh.area(triangles)
        assert area.min()>0
        i,j = sh.STRtree(triangles).query(triangles,predicate='intersects')
        pairs = i<j
        conflicts = sh.area(sh.intersection(triangles[i[pairs]],triangles[j[pairs]]))
        result['sheets'][name] = dict(size=[w,h],triangles=len(area),
            overlap_px2=float(conflicts.sum()),sha256=hashlib.sha256(image).hexdigest())
        (folder/(name+'.png')).write_bytes(image)
    result['overlap_px2'] = sum(t['overlap_px2'] for t in result['sheets'].values())
    path.with_suffix('.audit.json').write_text(json.dumps(result,indent=2))
    print(result['sha256'],result['meshes'],len(charts),result['overlap_px2'])
    assert result['overlap_px2']<.01

if __name__=='__main__':
    verify(Path(sys.argv[1]))
