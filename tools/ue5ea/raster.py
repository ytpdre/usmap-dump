import os, sys, io, math
from PIL import Image, ImageDraw
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meshops as M

W, SRC_A, SRC_B, OUT = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
os.makedirs(OUT, exist_ok=True)
MODELS = ['MIKAN','TIA','YUI','MOMO','YAMI']
VW,VH = 360,600

def load_tex(j, bin_):
    texs=[]
    for im in j.get('images',[]):
        bv=j['bufferViews'][im['bufferView']]
        off=bv.get('byteOffset',0)
        data=bytes(bin_[off:off+bv['byteLength']])
        try: texs.append(Image.open(io.BytesIO(data)).convert('RGBA'))
        except Exception: texs.append(None)
    return texs

def tri_color(j, texs, mi, uv):
    m=j['materials'][mi]; pbr=m.get('pbrMetallicRoughness',{})
    bcf=pbr.get('baseColorFactor',[1,1,1,1])
    col=[bcf[0],bcf[1],bcf[2]]
    tx=pbr.get('baseColorTexture')
    if tx is not None and uv is not None:
        src=j['textures'][tx['index']].get('source')
        t=texs[src] if (src is not None and src<len(texs)) else None
        if t is not None:
            tw,th=t.size
            u=uv[0]-math.floor(uv[0]); v=uv[1]-math.floor(uv[1])
            px=t.getpixel((min(tw-1,int(u*(tw-1))), min(th-1,int(v*(th-1)))))
            if px[3]>8:
                col=[col[0]*px[0]/255.0, col[1]*px[1]/255.0, col[2]*px[2]/255.0]
    return col

def collect(path):
    j,bin_=M.load(path); texs=load_tex(j,bin_)
    tris=[]; pts=[]; eyez=None
    for mesh in j['meshes']:
        for pr in mesh['primitives']:
            pos=M.acc_read(j,bin_,pr['attributes']['POSITION'])
            uvs=M.acc_read(j,bin_,pr['attributes']['TEXCOORD_0']) if 'TEXCOORD_0' in pr['attributes'] else None
            nrm=M.acc_read(j,bin_,pr['attributes']['NORMAL']) if 'NORMAL' in pr['attributes'] else None
            idx=[v[0] for v in M.acc_read(j,bin_,pr['indices'])]
            mi=pr.get('material',0)
            nm=j['materials'][mi].get('name','')
            for k in range(0,len(idx)-2,3):
                a,b_,c=idx[k],idx[k+1],idx[k+2]
                pa,pb,pc=pos[a],pos[b_],pos[c]
                uv=None
                if uvs is not None:
                    ua,ub,uc=uvs[a],uvs[b_],uvs[c]
                    uv=((ua[0]+ub[0]+uc[0])/3.0,(ua[1]+ub[1]+uc[1])/3.0)
                n=None
                if nrm is not None:
                    na,nb,nc=nrm[a],nrm[b_],nrm[c]
                    n=(na[0]+nb[0]+nc[0], na[1]+nb[1]+nc[1], na[2]+nb[2]+nc[2])
                else:
                    e1=(pb[0]-pa[0],pb[1]-pa[1],pb[2]-pa[2]); e2=(pc[0]-pa[0],pc[1]-pa[1],pc[2]-pa[2])
                    n=(e1[1]*e2[2]-e1[2]*e2[1], e1[2]*e2[0]-e1[0]*e2[2], e1[0]*e2[1]-e1[1]*e2[0])
                col=tri_color(j,texs,mi,uv)
                tris.append(((pa,pb,pc),n,col))
                pts.extend([pa,pb,pc])
                if eyez is None and ('eyes' in nm or 'kao' in nm or 'face' in nm):
                    eyez=(pa[2]+pb[2]+pc[2])/3.0
    xs=[p[0] for p in pts]; ys=[p[1] for p in pts]; zs=[p[2] for p in pts]
    bbox=(min(xs),max(xs),min(ys),max(ys),min(zs),max(zs))
    ctr=((bbox[0]+bbox[1])/2,(bbox[2]+bbox[3])/2,(bbox[4]+bbox[5])/2)
    facing = 1 if (eyez is None or eyez>=ctr[2]) else -1
    return tris,bbox,facing

def draw_view(tris,bbox,facing,view):
    x0,x1,y0,y1,z0,z1=bbox
    h=y1-y0; s=(VH-40)/h
    cx=(x0+x1)/2.0; cz=(z0+z1)/2.0
    if view=='front': d=( -facing*0.0, 0.0, facing); dep=lambda p:(p[2]-cz)*facing
    elif view=='back': d=(0.0,0.0,-facing); dep=lambda p:-(p[2]-cz)*facing
    else: d=(facing,0.0,0.0); dep=lambda p:(p[0]-cx)*facing*-1
    u=(1,0,0); v=(0,1,0)
    if view=='side': u=(0,0,-1); v=(0,1,0)
    light=(-0.4,0.6,0.7) if view!='back' else (0.4,0.6,-0.7)
    ln=math.sqrt(sum(c*c for c in light)); light=tuple(c/ln for c in light)
    img=Image.new('RGB',(VW,VH),(196,200,210)); dr=ImageDraw.Draw(img)
    items=[]
    for (p3,n,col) in tris:
        P=[]
        for p in p3:
            uu=(p[0]-cx) if view!='side' else ((p[2]-cz)*-1)
            vv=p[1]-(y0+y1)/2.0
            P.append((VW/2+uu*s, VH/2-vv*s))
        items.append((dep(((p3[0][0]+p3[1][0]+p3[2][0])/3,(p3[0][1]+p3[1][1]+p3[2][1])/3,(p3[0][2]+p3[1][2]+p3[2][2])/3)),P,n,col))
    items.sort(key=lambda t:t[0])
    for _,P,n,col in items:
        nl=math.sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]) or 1.0
        dt=abs((n[0]*light[0]+n[1]*light[1]+n[2]*light[2])/nl)
        sh=0.55+0.45*dt
        rgb=(int(min(255,col[0]*sh*255)),int(min(255,col[1]*sh*255)),int(min(255,col[2]*sh*255)))
        dr.polygon(P,fill=rgb)
    return img

def sheet(model,src,tag):
    tris,bbox,facing=collect(src+'/%s.glb'%model)
    ims=[draw_view(tris,bbox,facing,v) for v in ('front','back','side')]
    out=Image.new('RGB',(VW*3,VH+26),(20,22,26))
    for i,im in enumerate(ims): out.paste(im,(i*VW,26))
    d=ImageDraw.Draw(out); d.text((8,6),'%s %s  (front | back | side)'%(model,tag),fill=(220,225,235))
    p=OUT+'/%s_%s.png'%(model,tag)
    out.save(p); return p

for m in MODELS:
    a=sheet(m,SRC_A,'v6')
    b=sheet(m,SRC_B,'v7')
    print(a); print(b)
print('DONE')
