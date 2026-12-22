"""Prepare reviewed RGB and exclusion masks for a Studio A4 batch. No holdouts in payload."""
import base64
import io
import json
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

# Exclusions on a normalized 300 by 100 canvas. Dirty takes outside the allowlist
# are excluded completely. Exclude reflection including operator around mirrors.
HOLD = ['021_kitchen_012','021_kitchen_227','021_A_662','021_B_452',
        'wet021_bathA_1890','wet021_bathB_1405']
CROP = {
    '019': {'8':[(117,15,180,62)],'24':[(0,5,85,64)],'88':[], '104':[]},
    '021':{
         'A_660':[(132,6,196,66)], 'B_462':[(18,0,144,69),(92,78,173,100)],
        'kitchen_002':[(95,21,151,59)], 'kitchen_221':[(208,0,300,27)],
        'kitchen_233':[(121,10,204,62)], 'kitchen_237':[(146,9,244,63)],
        'kitchen_253':[(87,20,165,64)], 'A_665':[(146,0,220,70)], 'Areturn_798':[(126,16,177,70)],
        'A_667':[(191,0,300,85)], 'B_457':[(93,10,185,69)],
        'B_447':[(0,0,95,72)], 'balcony_351':[(178,0,300,100)],
        'entry_402':[], 'entry_412':[], 'entry_422':[], 'hall_807':[],
        'hall_820':[], 'hall_831':[(0,0,36,73)],
        'kitchen_047':[(60,12,124,56)], 'kitchen_187':[(0,35,46,100)],
        'kitchen_192':[(0,34,87,100)], 'kitchen_302':[(91,0,234,80)],
        'bathA_710':[(204,0,300,60)], 'bathB_565':[(38,0,110,65),(236,0,300,100)],
        'closetA_772':[], 'closetA_777':[],
    },
    'wet021':{
        'bathB_1402':[(98,0,166,62),(183,0,237,62)], 'bathB_1396':[(93,0,170,64),(178,0,239,62)],
        'bathB_1410':[(0,0,95,74),(112,0,167,63)],
        'bathB_1418':[(0,0,82,70),(209,0,300,100)],
        'bathB_1425':[(120,0,300,100)],
        'closetB_1486':[], 'closetB_1495':[], 'closetB_1508':[],
        'bathA_1866':[(196,0,266,59)], 'vanityA_1950':[(0,0,141,83),(153,0,209,67)],
        'entryA_2112':[(0,0,79,69),(85,0,121,65)],
        'tubA_2007':[], 'tubA_1997':[], 'closetA_2038':[],
    }
}

def prepare(root, target):
    frames = {}
    for group, views in CROP.items():
        for key, masks in views.items():
            i = int(key.split('_')[-1])
            if group == '019':
                key = f'frame_{i:05d}_img_{i:04d}'
                pair = Image.open(root/group/'reference/held_out_comparisons'/f'cmp_{key}.png')
                image = pair.crop((0,0,pair.width//2,pair.height))
                key += '.jpg'
            else:
                image = Image.open(root/group/'survey'/f'{i}.jpg')
            name = group+'_'+key
            assert name not in HOLD
            rgb = image.convert('RGB').resize((512,288),Image.Resampling.LANCZOS)
            sharpness = float(np.std(np.asarray(rgb.convert('L').filter(ImageFilter.FIND_EDGES))[4:-4,4:-4]))
            draw = ImageDraw.Draw(rgb)
            for x,y,r,b in masks:
                draw.rectangle((x*512/300,y*2.88,r*512/300,b*2.88),fill='black')
            buf = io.BytesIO()
            rgb.save(buf,'JPEG',quality=81,optimize=True,subsampling=2)
            frames[name] = [round(sharpness,3),base64.b64encode(buf.getvalue()).decode()]
    extra = {}
    poses = json.loads((root/'021/survey/cams.json').read_bytes())
    transform = np.array(json.loads((root/'021/survey/kitchen.json').read_bytes()))
    for tick in (221,233,237,253):
        c = poses[str(tick)]
        assert c['model']==poses['227']['model']
        mat = transform@np.array(c['pose'])@np.diag([1,-1,-1,1])
        mat[:3,:3] /= np.linalg.norm(mat[:3,0])
        assert abs(np.linalg.det(mat[:3,:3])-1)<1e-5
        extra[f'021_kitchen_{tick}'] = [mat.tolist(),c['K'][:4]]
    src = Path(__file__).with_name('a4_bake.py').read_text(encoding='utf8')
    src = src.replace('FRAMES = {}','FRAMES = '+repr(frames)).replace('HOLD = []','HOLD = '+repr(HOLD))
    src = src.replace('EXTRA = {}','EXTRA = '+repr(extra))
    assert len(src.encode())<1048576, len(src.encode())
    target.write_bytes((src.rstrip() + '\n\n').encode())
    print(len(frames),len(src.encode()))

if __name__=='__main__':
    prepare(*map(Path,sys.argv[1:]))
