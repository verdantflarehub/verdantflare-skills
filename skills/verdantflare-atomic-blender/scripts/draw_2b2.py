"""Draw the traced 2.B2 plan and its wall-cap rectification, using Pillow."""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def rectify(video, out, corners, width, depth):
    import cv2
    cap=cv2.VideoCapture(str(video))
    cap.set(cv2.CAP_PROP_POS_FRAMES,6900)
    ok,img=cap.read()
    cap.release()
    if not ok or img.shape[:2]!=(1080,1920):
        raise ValueError("Expected the 30 fps 1080p sample")
    cv2.imwrite(str(out/"card_0350.png"),img)
    dest=np.float32([[0,0],[width,0],[width,depth],[0,depth]])*144+np.float32([80,230])
    homography=cv2.getPerspectiveTransform(np.float32(corners),dest)
    warped=cv2.warpPerspective(img,homography,(round(144*width+160),round(144*depth+310)),
                               flags=cv2.INTER_LANCZOS4,borderValue=(255,255,255))
    cv2.imwrite(str(out/"rectified.png"),warped)
    np.savetxt(out/"wall_homography.txt",homography,fmt="%.12g")


def plan(out,font,video,model):
    W,D=model["W"],model["D"]
    if video:
        rectify(video,out,model["CORNERS"],W,D)
    ink="#1c3440"
    slate="#526d78"
    accent="#006d69"
    teal="#0a8380"
    paper="#faf9f6"
    img=Image.new("RGB",(2240,2380),paper)
    d=ImageDraw.Draw(img)
    def txt(x,y,value,size,color=ink,anchor="mm",bold=False):
        f=ImageFont.truetype(str(font),size)
        d.text((round(x),round(y)),value,font=f,fill=color,anchor=anchor,
               stroke_width=1 if bold else 0,stroke_fill=color)
    def xy(x,y):
        return round(205+162*x),round(562+162*y)
    def rect(x,y,X,Y,color,line=None,stroke=2):
        d.rectangle([xy(x,y),xy(X,Y)],fill=color,outline=line,width=stroke)
    def line(points,col=slate,weight=3):
        d.line([xy(*p) for p in points],fill=col,width=weight,joint="curve")
    def label(x,y,value,size=28,color=ink):
        txt(*xy(x,y),value,size,color)
    def room(x,y,title,dim):
        a,b=xy(x,y)
        txt(a,b-20,title,37,ink,bold=True)
        txt(a,b+28,dim,26,slate)

    d.rectangle((0,0,2240,12),fill=accent)
    txt(98,74,"WORLD FACTORY    /    CARRAWAY TOWER    /    2.B2",30,accent,"lm",True)
    txt(98,158,"两居两卫  ·  整套户型",68,ink,"lm",True)
    txt(2140,87,"1170 ft²    /    108.70 m²",43,ink,"rm",True)
    txt(2140,158,"层高 2.66 m     ·     白模审阅图     /     01",30,slate,"rm")
    d.line([(96,233),(2144,233)],fill="#bdccc9",width=2)
    rect(0,0,W,D,"#f6ecda")
    rect(6.94,D-.20,7.91,D,paper)
    rect(4.29,-1.30,11.02,0,"#deece4",slate)
    for x in np.arange(4.35,11.01,.24):
        line([(x,-1.27),(x,0)],"#cadcd4",1)
    for a,b in [(0,3.66),(7.47,W)]:
        rect(a,0,b,4.30,"#e5efe8")
    rect(7.54,4.29,9.25,5.49,"#e5efe8")
    rect(0,4.3,1.82,7.80,"#dcecf0")
    rect(1.82,5.55,2.92,7.8,"#dcecf0")
    rect(9.25,4.3,W,7.68,"#dcecf0")
    rect(8,5.49,9.25,7.68,"#dcecf0")
    rect(.17,7.8,3.39,D-.17,"#ebe6de")
    rect(8.06,7.68,W-.17,D-.17,"#ebe6de")
    rect(2.97,5.55,4.05,8.33,"#ebe6de")
    for group,name,m,r in model["pieces"]:
        if not r: continue
        a,b,c,e,z,Z=r
        if group=="wall":
            rect(a,b,c,e,ink)
        elif "wet" in model and name in ("Wardrobe side","Wardrobe return"):
            rect(a,b,c,e,"#fffefc","#829394",2)
        elif group=="fit" and z<1.25 and name not in ("Spout","Drum","Basin","Sink"):
            rect(a,b,c,e,"#fffefc","#829394",2)
    if "wet" in model:
        for side, x, wc in [("A",.31,.626),("B",10.61,10.634)]:
            v=model["wet"][side]
            for y in v["centres"]:
                d.rounded_rectangle([xy(x,y-.255),xy(x+.34,y+.255)],radius=10,outline=slate,width=3,fill="#edf4f4")
            y=v["wc"]
            for rx,ry in [(.286,.19),(.21,.13)]:
                d.ellipse([xy(wc-rx,y-ry),xy(wc+rx,y+ry)],fill=paper,outline=slate,width=2)
    else:
        for y in [4.84,5.95]:
            for x in [.235,10.585]:
                d.rounded_rectangle([xy(x,y),xy(x+.44,y+.64)],radius=15,outline=slate,width=3,fill="#edf4f4")
                d.ellipse([xy(x+.20,y+.30),xy(x+.24,y+.34)],fill=slate)
        for x in [.65,10.62]:
            d.ellipse([xy(x-.31,7.11),xy(x+.31,7.5)],fill=paper,outline=slate,width=3)
            d.ellipse([xy(x-.22,7.17),xy(x+.22,7.44)],outline=slate,width=2)
    d.rounded_rectangle([xy(2.14,6.21),xy(2.75,7.63)],radius=36,fill="#dcecf0",outline=slate,width=3)
    label(2.445,6.95,"浴缸",23)
    line([(8.08,5.54),(9.08,7.35)],"#adc7ce",2)
    line([(9.08,5.54),(8.08,7.35)],"#adc7ce",2)
    label(8.59,6.45,"淋浴",24)
    rect(5.74,6.65,6.18,7.31,"#edf4f4",slate)
    label(5.703,6.00,"岛台",28)
    label(5.703,6.30,"1.93 × 1.07",23)
    for x in [7.52,7.78]:
        for y in [7.41,7.76]:
            d.ellipse([xy(x-.09,y-.09),xy(x+.09,y+.09)],outline=slate,width=3)
    for x,y,t in [(3.42,5.99,"Mech"),(3.49,7.02,"D"),(3.49,7.79,"W"),(6.5,9.00,"冰箱")]:
        label(x,y,t,26)
    for a,b,divs in model["windows"]:
        for y in [.05,.13]:
            line([(a,y),(b,y)],teal,4)
        for t in [0,*divs,1]:
            u=a+(b-a)*t
            line([(u,.02),(u,.16)],teal,5)
    for name,a,b,axis,fixed,hinge,swing in model["doors"]:
        def pt(u,v):
            return (u,v) if axis=="x" else (v,u)
        for j,k,rev in ([(a,(a+b)/2,0),((a+b)/2,b,1)] if name=="Laundry" else [(a,b,hinge)]):
            start=k if rev else j
            r=k-j
            path=[pt(start+(-1 if rev else 1)*r*math.cos(t),fixed+swing*r*math.sin(t))
                  for t in np.linspace(0,math.pi/2,50)]
            line(path,teal,2)
            line([pt(start,fixed),path[-1]],teal,5)
            x,y=xy(*pt(start,fixed))
            d.ellipse((x-5,y-5,x+5,y+5),fill=teal)
    # Balcony door opens onto the balcony (tour at 01:30).
    line([(5.17,.08),(5.17,-.72)],teal,5)
    line([(5.17-.80*math.cos(t),.08-.80*math.sin(t)) for t in np.linspace(0,math.pi/2,45)],teal,2)
    room(1.88,2.04,"卧室 A","3.43 × 4.06")
    room(9.32,2.04,"卧室 B","3.55 × 4.06")
    room(5.63,2.18,"客厅","净宽 3.68")
    room(5.74,4.85,"厨房","净宽 3.90")
    label(7.66,-.73,"阳台   6.73 × 1.30",34,accent)
    for x,y in [(1.32,5.79),(9.84,5.92)]:
        label(x,y,"卫浴 A" if x<3 else "卫浴 B",26,accent)
        label(x,y+.25,"双台盆",22,slate)
    label(1.83,8.68,"步入衣帽间 A",27)
    label(9.52,8.61,"步入衣帽间 B",27)
    label(4.82,8.54,"入户",27)
    label(5.72,-.27,"阳台门",23,accent)
    # Outside dimensions and major partition chains.
    def dim(x,y,X,Y,value,vertical=False):
        line([(x,y),(X,Y)],slate,2)
        for u,v in [(x,y),(X,Y)]:
            line([(u-.06,v+.06),(u+.06,v-.06)],slate,3)
        u,v=xy((x+X)/2,(y+Y)/2)
        d.rectangle((u-53,v-21,u+53,v+21),fill=paper)
        txt(u,v,value,28,ink)
    dim(0,-1.72,W,-1.72,"11.26")
    dim(-.62,0,-.62,D,"9.67",True)
    for a,b in [(0,4.30),(4.30,7.68),(7.68,D)]:
        dim(W+.60,a,W+.60,b,f"{b-a:.2f}",True)
    for a,b in [(0,3.66),(3.66,7.47),(7.47,W)]:
        dim(a,D+.31,b,D+.31,f"{b-a:.2f}")
    d.line([(96,2230),(2144,2230)],fill="#bdccc9",width=2)
    txt(98,2282,"尺寸单位 m    /    外墙包络含墙，不含阳台    /    门弧表示推定开向",29,ink,"lm")
    txt(98,2330,"片尾 03:50 图卡描线与实拍校正    ·    推算尺寸，仅供布局审阅",26,slate,"lm")
    for j in range(3):
        x=1590+j*162
        d.rectangle((x,2293,x+162,2312),fill=ink if j!=1 else paper,outline=ink,width=2)
        txt(x,2268,str(j),23)
    txt(2076,2268,"3 m",23)
    img.save(out/"00_plan.png")
