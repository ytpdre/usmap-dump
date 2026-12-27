#!/usr/bin/env python3
"""LAPIN 贴图修复：为 9 个部件生成正确贴图，重建 GLB -> output/glb_v8/LAPIN.glb"""
import json, struct, os, math, hashlib
from PIL import Image, ImageDraw, ImageFilter

import sys
ROOT = os.environ.get("UE5EA_ROOT", os.getcwd())
SRC = sys.argv[1]
OUTDIR = os.path.dirname(os.path.abspath(sys.argv[2]))
TEXDIR = os.environ.get("UE5EA_TEXDIR", os.path.join(ROOT, "lapin_tex_new"))
os.makedirs(OUTDIR, exist_ok=True); os.makedirs(TEXDIR, exist_ok=True)
S = 512  # 提升到 512，原 256 过粗

def grad_v(draw, box, c1, c2):
    x0,y0,x1,y1 = box
    for y in range(y0,y1):
        t = (y-y0)/max(1,(y1-y0-1))
        c = tuple(int(c1[k]+(c2[k]-c1[k])*t) for k in range(len(c1)))
        draw.line([(x0,y),(x1-1,y)], fill=c)

def window(fname, tint, streak_angle, heater=False, alpha=205):
    im = Image.new("RGBA",(S,S),(0,0,0,0))
    d = ImageDraw.Draw(im)
    c1 = tuple(tint[0])+ (alpha,)
    c2 = tuple(tint[1])+ (alpha,)
    grad_v(d,(0,0,S,S),c1,c2)
    # 斜向高光带
    hi = Image.new("RGBA",(S,S),(0,0,0,0)); hd=ImageDraw.Draw(hi)
    for k in range(-S,S,1):
        pass
    band = int(S*0.22)
    for x in range(-band, S+band):
        t = (x+band)/(S+2*band)
        a = int(70*math.sin(math.pi*t)**2)
        hd.line([(x,0),(x-int(S*0.35),S)], fill=(255,255,255,a))
    im = Image.alpha_composite(im, hi.filter(ImageFilter.GaussianBlur(9)))
    d = ImageDraw.Draw(im)
    # 边缘胶条
    d.rectangle([0,0,S-1,S-1], outline=(12,13,16,235), width=int(S*0.045))
    if heater:  # 后窗电热丝
        for y in range(int(S*0.12), int(S*0.88), int(S*0.075)):
            d.line([(int(S*0.08),y),(int(S*0.92),y)], fill=(150,120,95,120), width=max(1,int(S*0.006)))
    im.save(os.path.join(TEXDIR,fname))
    return fname

def emblem(fname):
    im = Image.new("RGBA",(S,S),(14,14,16,255)); d=ImageDraw.Draw(im)
    cx=cy=S//2
    r=int(S*0.40)
    d.ellipse([cx-r,cy-r,cx+r,cy+r], outline=(196,200,208,255), width=int(S*0.045))
    r2=int(S*0.30)
    d.ellipse([cx-r2,cy-r2,cx+r2,cy+r2], outline=(120,126,136,255), width=int(S*0.018))
    # 中央菱形
    k=int(S*0.20)
    d.polygon([(cx,cy-k),(cx+k,cy),(cx,cy+k),(cx-k,cy)], fill=(222,226,232,255), outline=(90,95,104,255))
    # 三角辐条
    for a in range(0,360,120):
        rad=math.radians(a)
        x1=cx+int(math.cos(rad)*r*0.62); y1=cy+int(math.sin(rad)*r*0.62)
        x2=cx+int(math.cos(rad)*r*0.95); y2=cy+int(math.sin(rad)*r*0.95)
        d.line([(x1,y1),(x2,y2)], fill=(180,184,192,255), width=int(S*0.02))
    im.save(os.path.join(TEXDIR,fname)); return fname

def rim(fname):
    im=Image.new("RGBA",(S,S),(20,21,24,255)); d=ImageDraw.Draw(im)
    cx=cy=S//2
    r=int(S*0.47)
    d.ellipse([cx-r,cy-r,cx+r,cy+r], outline=(150,154,162,255), width=int(S*0.05))
    spokes=5
    for i in range(spokes):
        a0=math.radians(i*360/spokes+18-14); a1=math.radians(i*360/spokes+18+14)
        p=[(cx+int(math.cos(a0)*r*0.30), cy+int(math.sin(a0)*r*0.30)),
           (cx+int(math.cos(a1)*r*0.30), cy+int(math.sin(a1)*r*0.30)),
           (cx+int(math.cos(a1)*r*0.90), cy+int(math.sin(a1)*r*0.90)),
           (cx+int(math.cos(a0)*r*0.90), cy+int(math.sin(a0)*r*0.90))]
        d.polygon(p, fill=(188,192,200,255), outline=(96,100,108,255))
    r3=int(S*0.17)
    d.ellipse([cx-r3,cy-r3,cx+r3,cy+r3], fill=(58,60,66,255), outline=(150,154,162,255), width=int(S*0.02))
    for i in range(5):
        a=math.radians(i*72+36)
        bx=cx+int(math.cos(a)*r3*0.55); by=cy+int(math.sin(a)*r3*0.55)
        rr=int(S*0.028)
        d.ellipse([bx-rr,by-rr,bx+rr,by+rr], fill=(22,23,26,255))
    im.save(os.path.join(TEXDIR,fname)); return fname

def brake(fname):
    im=Image.new("RGBA",(S,S),(120,10,10,255)); d=ImageDraw.Draw(im)
    for y in range(S):
        for_block = y//(S//16)
        v = 200 if for_block%2==0 else 150
        d.line([(0,y),(S-1,y)], fill=(v, int(v*0.14), int(v*0.13), 255))
    # 中央高亮
    hi=Image.new("RGBA",(S,S),(0,0,0,0)); hd=ImageDraw.Draw(hi)
    hd.ellipse([int(S*0.12),int(S*0.30),int(S*0.88),int(S*0.70)], fill=(255,120,90,90))
    im=Image.alpha_composite(im, hi.filter(ImageFilter.GaussianBlur(14)))
    d=ImageDraw.Draw(im)
    d.rectangle([0,0,S-1,S-1], outline=(60,6,6,255), width=int(S*0.03))
    im.save(os.path.join(TEXDIR,fname)); return fname

def tire_side(fname):
    im=Image.new("RGBA",(S,S),(26,26,28,255)); d=ImageDraw.Draw(im)
    import random
    random.seed(11)
    for _ in range(2400):
        x=random.randrange(S); y=random.randrange(S)
        v=random.randrange(20,44)
        d.point((x,y), fill=(v,v,v+2,255))
    cx=cy=S//2
    for rr,w,col in [(int(S*0.47),int(S*0.012),(48,48,52,255)),
                     (int(S*0.40),int(S*0.006),(40,40,44,255)),
                     (int(S*0.30),int(S*0.008),(52,52,56,255))]:
        d.ellipse([cx-rr,cy-rr,cx+rr,cy+rr], outline=col, width=w)
    # 侧壁铭牌块
    d.rectangle([int(S*0.30),int(S*0.44),int(S*0.70),int(S*0.56)], fill=(38,38,42,255))
    for i in range(6):
        x=int(S*0.32)+i*int(S*0.062)
        d.rectangle([x,int(S*0.47),x+int(S*0.042),int(S*0.53)], fill=(96,98,104,255))
    im.save(os.path.join(TEXDIR,fname)); return fname

def tire_tread(fname):
    im=Image.new("RGBA",(S,S),(22,22,24,255)); d=ImageDraw.Draw(im)
    # 纵向主沟槽
    for cx_ in [0.20,0.42,0.62,0.84]:
        d.rectangle([int(S*cx_)-int(S*0.024),0,int(S*cx_)+int(S*0.024),S], fill=(9,9,10,255))
    # 斜向花纹块
    step=int(S*0.125); w=int(S*0.052)
    for row in range(-2, S//step+2):
        y0=row*step
        for side in (0,1):
            x0 = int(S*0.02) if side==0 else int(S*0.52)
            pts=[(x0,y0),(x0+int(S*0.30),y0+int(step*0.45)),
                 (x0+int(S*0.30),y0+int(step*0.45)+w),(x0,y0+w)]
            d.polygon(pts, fill=(44,44,48,255))
    im.save(os.path.join(TEXDIR,fname)); return fname

def tire_tread_v(fname):
    im=Image.new("RGBA",(S,S),(22,22,24,255)); d=ImageDraw.Draw(im)
    for i in range(10):
        x=int(S*(0.03+i*0.10))
        d.rectangle([x,0,x+int(S*0.045),S], fill=(46,46,50,255))
    for cy_ in range(0,S,int(S*0.09)):
        d.rectangle([0,cy_,S,cy_+int(S*0.018)], fill=(10,10,11,255))
    im.save(os.path.join(TEXDIR,fname)); return fname

# 生成 9 张
new = {}
new[2]  = window("window_front.png", ((18,22,30),(58,66,82)), 0, alpha=210)
new[3]  = window("window_roof.png",  ((26,32,42),(74,84,100)), 0, alpha=190)
new[4]  = window("window_rear.png",  ((14,17,24),(44,50,62)), 0, heater=True, alpha=215)
new[5]  = emblem("emblem.png")
new[6]  = tire_side("tire_side.png")
new[7]  = tire_tread("tire_tread.png")
new[8]  = tire_tread_v("tire_tread_v.png")
new[10] = rim("rim.png")
new[11] = brake("brake.png")

# ---- 读取 GLB ----
data = open(SRC,'rb').read()
magic, ver, total = struct.unpack_from('<III', data, 0)
off=12; g=None; bin_=None
while off < total:
    cl,ct = struct.unpack_from('<II', data, off)
    ch = data[off+8:off+8+cl]
    if ct==0x4E4F534A: g=json.loads(ch)
    elif ct==0x004E4942: bin_=ch
    off += 8+cl+((4-cl%4)%4 if cl%4 else 0)

img_bv = {}
for idx in new:
    img_bv[g['images'][idx]['bufferView']] = open(os.path.join(TEXDIR,new[idx]),'rb').read()

# ---- 重建 BIN ----
newbin = bytearray()
for i,bv in enumerate(g['bufferViews']):
    start = bv.get('byteOffset',0); length = bv['byteLength']
    content = img_bv.get(i, bin_[start:start+length])
    while len(newbin)%4: newbin.append(0)
    bv['byteOffset'] = len(newbin)
    bv['byteLength'] = len(content)
    newbin += content
while len(newbin)%4: newbin.append(0)
g['buffers'][0]['byteLength'] = len(newbin)

js = json.dumps(g, separators=(',',':'), ensure_ascii=False).encode('utf-8')
js += b' '*((4-len(js)%4)%4)
binpad = bytes(newbin)

out = bytearray()
out += struct.pack('<III', 0x46546C67, 2, 0)
out += struct.pack('<II', len(js), 0x4E4F534A) + js
out += struct.pack('<II', len(binpad), 0x004E4942) + binpad
struct.pack_into('<I', out, 8, len(out))

dst = sys.argv[2]
open(dst,'wb').write(out)
print("wrote", dst, len(out), "bytes; bin", len(binpad), "images", len(g['images']))
print("替换槽位", sorted(new.keys()))
# 保留其他 6 个模型到 v8 目录（暂不修改，仅复制以便整体打包对比）
