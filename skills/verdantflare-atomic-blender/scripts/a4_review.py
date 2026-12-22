"""Verify Studio output. Arguments: T1.5 root and A4 download directory."""
from pathlib import Path
import sys
import numpy as np
from PIL import Image, ImageFilter

def review(root, out):
    for tick in (187,192):
        original = Image.open(root/f"021/survey/{tick}.jpg").convert("RGB")
        ids = np.array(Image.open(out/f"island-island_{tick}.png").convert("RGB"),float)
        edge = np.zeros(ids.shape[:2],bool)
        for axis in (0,1):
            edge |= np.linalg.norm(ids-np.roll(ids,1,axis),axis=2)>30
        mask = Image.fromarray(edge.astype("uint8")*255).resize(original.size,Image.Resampling.LANCZOS)
        original.paste("#161627",mask=mask.filter(ImageFilter.MaxFilter(3)))
        original.paste("#44ffff",mask=mask)
        original.save(out/f"kitchen_{tick}_corrected.png")

def holdouts(root,out,prefix):
    import json
    report = json.loads((out/f'{prefix}-coverage.json').read_bytes())
    assert not set(report['frames']).intersection(report['holdouts'])
    sheet = Image.new('RGB',(960,270*len(report['holdouts'])))
    for row,key in enumerate(report['holdouts']):
        group,_,tick = key.split('_')
        original = Image.open(root/group/'survey'/f'{int(tick)}.jpg').convert('RGB')
        render = Image.open(out/f'{prefix}-{key}.png').convert('RGB')
        pair = Image.new('RGB',(2*original.width,original.height))
        pair.paste(original)
        pair.paste(render.resize(original.size,Image.Resampling.LANCZOS),(original.width,0))
        pair.save(out/f'{prefix}-{key}-pair.png')
        sheet.paste(pair.resize((960,270),Image.Resampling.LANCZOS),(0,270*row))
    sheet.save(out/f'{prefix}-comparison.jpg',quality=96)
    for name,stats in report['rooms'].items():
        print(name,round(stats['area'],2),*[round(100*stats[k]/stats['area'],1) for k in ('direct','fill','placeholder')],
              ' '.join(f'{w}x{h}' for _,w,h in stats['sheets']))

if __name__=="__main__":
    root,out = map(Path,sys.argv[1:3])
    review(root,out)
    if len(sys.argv)>3:
        holdouts(root,out,sys.argv[3])
