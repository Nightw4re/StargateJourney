"""Compile WormholeModel's original rear-vortex layers for Horizon's rectangular quad UVs."""
import json
import math
import re
from PIL import Image
from stage_mesh import source,expression

class JavaRandom:
    # java.util.Random.nextFloat(), used by WormholeModel.coordinates for mesh offsets.
    def __init__(self,seed):
        self.state=(seed^0x5DEECE66D)&((1<<48)-1)
    def next_float(self):
        self.state=(self.state*0x5DEECE66D+11)&((1<<48)-1)
        return (self.state>>24)/(1<<24)

def geometry(java):
    model=source(java/"client/models/block_entity/WormholeModel.java")
    gate=source(java/"common/block_entities/stargate/AbstractStargateEntity.java")
    connection=source(java/"common/sgjourney/StargateConnection.java")
    renderer=source(java/"client/render/block_entity/stargate/MilkyWayStargateRenderer.java")
    cfg=source(java/"common/config/ClientStargateConfig.java")
    def number(pattern,text=model):return float(re.search(pattern,text)[1])
    required=("coordinates[i][2] = seed <= 0 ? defaultOffset : 2 * random.nextFloat() - 1;",
              "return (float) Math.sin(defaultOffset * distortionOffset * 2F) * maxDefaultDistortion;",
              "int strudelProgress = Math.min(kawooshProgress,  StargateConnection.KAWOOSH_DURATION + STRUDEL_TICKS);")
    if any(text not in model for text in required):
        raise ValueError("Changed original WormholeModel noise, depth or vortex timer")
    sides=int(number(r"DEFAULT_SIDES = (\d+)"))
    source_r=number(r"DEFAULT_RADIUS = ([.\d]+)")
    width=expression(re.search(r"float baseWidth = ([^;]+);",model)[1],{})
    state=[]
    for r,off,seed in re.findall(r"= coordinates\(DEFAULT_SIDES, ([\d.]+)F, (-?\d+), (-?\d+)\);",model):
        rng=JavaRandom(int(seed));offset=0 if int(seed)==0 else rng.next_float()-0.5
        radius=float(r)/source_r*width/(2*math.sin(math.pi/sides))
        layer=[]
        for i in range(sides):
            phi=math.radians(i*360/sides-float(off))
            layer.append((radius*math.sin(phi),radius*math.cos(phi),offset if int(seed)<=0 else 2*rng.next_float()-1))
        state.append(layer)
    t=int(number(r"STRUDEL_TICKS = (\d+)"))
    durations=int(number(r"KAWOOSH_DURATION = (\d+)",connection))
    amplitude=number(r"return ([\d.]+) \* Math.sin\(Math.PI",gate)
    vmax=number(r"new MilkyWayStargateModel\(\), ([\d.]+)F",renderer)
    default=int(number(r'"client.event_horizon_distortion",\s*(\d+)',cfg))
    source_v=model.split("public static float vortexMaker(")[1].split("protected void")[0]
    # These are variable references as well as coefficients: fail clearly after a changed upstream equation.
    if "totalDistortion = actualDistortion + kawooshDistortion;" not in source_v or "1 + (float)( Math.pow(Math.sin((double) multiplier /" not in source_v:
        raise ValueError("Changed original vortex depth composition")
    divisors=re.findall(r"Math.pow\(Math.sin\(\(double\) multiplier / (\d+)\), (\d+)\)",source_v)
    scale=number(r"kawooshDistortion = \(float\) \(([\d.]+) \*",source_v)
    if len(divisors)!=2 or len(state)!=6:raise ValueError("Unexpected WormholeModel vortex layers")
    rows=[]
    for extra in range(t+1):
        pulse=amplitude*math.sin(math.pi*(durations+extra)/durations)
        rows.append([(1+math.sin(i/int(divisors[0][0]))**int(divisors[0][1])*pulse,
                      scale*math.sin(i/int(divisors[1][0]))**int(divisors[1][1])*pulse) for i in range(len(state))])
    thresholds=[int(v) for v in re.findall(r"BLOCK_PROGRESS_\d = (\d+)",model)]
    interval=number(r"defaultOffset \* distortionOffset \* ([\d.]+)F")/number(r"DEFAULT_FRAMES = (\d+)")
    clip=expression(re.search(r"SHIELDING_OFFSET = ([^;]+)",model)[1],{})-number(r"totalDistortion > SHIELDING_OFFSET - ([\d.]+)F",source_v)
    return state,rows,thresholds,min(default/100,vmax),interval,clip,model

def uv_lookup(layers,model,side):
    width,height=side
    scale=float(re.search(r"float u1 = x1 \* uScale / ([\d.]+)",model)[1])
    if "float v1 = -y1 * vScale / " not in model:raise ValueError("Unexpected original vortex UV projection")
    count=len(layers[0])
    def at(i,j):
        x,y,_=layers[i][j%count]
        return (x/scale+.5)*width,(-y/scale+.5)*height
    groups=[]
    for i in range(len(layers)-1):
        for j in range(count):
            groups.append([at(i+1,j),at(i+1,j+1),at(i,j+1),at(i,j)])
    # Sample at source texel density, with one continuous tile per pair of Java triangles.
    tile=max(2,math.ceil(max(math.dist(p[(k+1)%4],p[k]) for p in groups for k in range(4))))
    w=count*tile;h=(len(layers)-1)*tile
    lookup=[0]*(w*h)
    for n,(a,b,c,d) in enumerate(groups):
        ox,oy=n%count*tile,n//count*tile
        for y in range(tile):
            v=(y+.5)/tile
            for x in range(tile):
                u=(x+.5)/tile
                if u<=v:weights=(1-v,v-u,u,0)
                else:weights=(1-u,0,v,u-v)
                sx,sy=(sum(wt*p[k] for wt,p in zip(weights,(a,b,c,d))) for k in (0,1))
                lookup[(oy+y)*w+ox+x]=min(height-1,max(0,int(sy)))*width+min(width-1,max(0,int(sx)))
    return (w,h),lookup

def stage(java,assets,view,output,prefix,texture_frames):
    from stage_portal_stability import tinted_frames
    layers,rows,thresholds,distortion,interval,clip,model=geometry(java)
    if not view.get("has_strudel") or not view.get("strudel"):raise ValueError("Original film vortex missing")
    lines=[]
    def write(name,data,kind):
        lines.append(f"const {name}:{kind}="+data+";")
    def vectors(records):
        return "["+",".join("["+",".join(f"{v:.8f}" for v in p)+"]" for p in records)+"]"
    sides=len(layers[0])
    write("POINTS","&["+",".join("&"+vectors(layer) for layer in layers)+"]","&[&[[f32;3]]]")
    write("DEPTHS","&["+",".join("&"+vectors(row) for row in rows)+"]","&[&[[f32;2]]]")
    for side in ("front","back"):
        sheet=view["strudel"].get(side,view["strudel"])
        frames,rate=tinted_frames(java,assets,sheet,texture_frames,circular=False);size,lookup=uv_lookup(layers,model,frames[0].size)
        ids=[]
        for n,f in enumerate(frames):
            px=list(f.getdata());result=Image.new("RGBA",size);result.putdata([px[i] for i in lookup])
            name=f"strudel_{side}_{n}";result.save(output/(name+".png"));ids.append("sgjourney:"+prefix+"/"+name)
        write("VORTEX_"+side.upper(),"super::super::FrameSheet{sprites:&"+json.dumps(ids)+f",rate:{float(rate)}"+"}","super::super::FrameSheet")
    lines.append("static VORTEX:super::super::Vortex=super::super::Vortex{points:POINTS,depths:DEPTHS,thresholds:&"+str(thresholds)+f",distortion:{distortion},interval:{interval},clip:{clip},sheets:[VORTEX_FRONT,VORTEX_BACK]"+"};")
    return lines
