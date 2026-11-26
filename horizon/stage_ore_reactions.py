"""Compile NaquadriaOreBlock/NaquadahOreBlock reaction parameters and state transitions."""
import json
import re
from stage_assets import read_json,write_json
from stage_machine_harvest import method
from stage_mesh import expression,source


def one(text,pattern):
    m=re.search(pattern,text)
    if not m:raise ValueError("Unrecognized Java ore reaction: "+pattern)
    return m


def emit(stage,initializers,blocks,selected):
    parent=source(blocks/"ExplosiveBlock.java")
    ore=source(blocks/"NaquadriaOreBlock.java")
    transform=source(blocks/"NaquadahOreBlock.java")
    registry=source(blocks.parent/"init/BlockInit.java")
    names=dict(re.findall(r'DeferredBlock<\w+>\s+(\w+)\s*=\s*(?:register\w+|BLOCKS.register)\("([^"]+)"',registry))
    constants=dict(re.findall(r'float\s+(RADIATION_CHANCE|SPREAD_CHANCE)\s*=\s*([^;]+);',ore))
    num=lambda s:float(expression(s,{}))
    prop=one(ore,r'IntegerProperty.create\("(\w+)"')[1]
    unstable=one(parent,r'BooleanProperty.create\("(\w+)"\)')[1]
    threshold=one(ore,r'if\(newExcitement < (\w+)\)')[1]
    max_value=int(one(ore,rf'\b{threshold} = (\d+)')[1])
    inc=one(ore,r'newExcitement = randomSource.nextInt\((\d+), excitement\) \+ state.getValue\(EXCITEMENT\)')[1]
    chance_add=one(ore,r'nextFloat\(\) <= RADIATION_CHANCE \* \(state.getValue\(EXCITEMENT\) \+ (\d+)\)')[1]
    radius_add=one(ore,r'exciteNearbyBlocks\(level, pos, randomSource, state.getValue\(EXCITEMENT\) \+ (\d+)\)')[1]
    decay=one(ore,r'level.setBlock\(pos, state.setValue\(EXCITEMENT, state.getValue\(EXCITEMENT\) - (\d+)\)')[1]
    nume,deno=one(ore,r'nextInt\((\d+) \* excitement / (\d+), excitement\)').groups()
    radius=one(ore,r'exciteNearbyBlocks\(\(ServerLevel\) level, pos, level.getRandom\(\), (\d+)\)')[1]
    lo,hi=one(parent,r'level.scheduleTick\(pos, this, level.getRandom\(\).nextInt\((\d+), (\d+)\)').groups()
    if method(parent, "setUnstable") != (
        "level.setBlock(pos,state.setValue(UNSTABLE,true),Block.UPDATE_ALL);"
        f"level.scheduleTick(pos,this,level.getRandom().nextInt({lo},{hi}));"
    ):
        raise ValueError("Java ore behavior changed: state write before the fuse draw")
    if method(ore, "onBlockExploded") != (
        "if(level.isClientSide())return;"
        f"exciteNearbyBlocks((ServerLevel)level,pos,level.getRandom(),{radius});"
        "level.setBlock(pos,Blocks.AIR.defaultBlockState(),Block.UPDATE_ALL);"
    ):
        raise ValueError("Java ore behavior changed: Naquadria spreads before removal")
    for text,required in [(parent,"if(!level.isClientSide() && !state.getValue(UNSTABLE))"),(parent,"Level.ExplosionInteraction.BLOCK"),
                          (ore,"new AABB(pos).inflate(excitement)"),(ore,"randomSource.nextFloat() < SPREAD_CHANCE && !otherPos.equals(pos)"),
                          (ore,"return state.getValue(EXCITEMENT) > 0;"),(ore,"setUnstable(state, level, pos);"),
                          (transform,".setValue(UNSTABLE, state.getValue(UNSTABLE)).setValue(NaquadriaOreBlock.EXCITEMENT, excitement)")]:
        if required not in text:raise ValueError("Java ore behavior changed: "+required)
    lines=[f'const EXCITEMENT:&str={json.dumps(prop)};',f'const UNSTABLE:&str={json.dumps(unstable)};',
           f'const SPREAD:f32={num(constants["SPREAD_CHANCE"])};',f'const RADIATION:f32={num(constants["RADIATION_CHANCE"])};',
           f'const EXPLOSION_SPREAD:i32={radius};',f'const FUSE:(i32,i32)=({lo},{hi});',f'const INCREMENT_MIN:i32={inc};',
           f'const MAX_EXCITEMENT:i32={max_value};',f'fn conversion_min(radius:i32)->i32{{{nume}*radius/{deno}}}',
           f'fn release_chance(value:i32)->f32{{RADIATION*((value+{chance_add}) as f32)}}',
           f'fn decay(value:i32)->(i32,i32){{(value+{radius_add},value-{decay})}}',"const TYPES:&[(&str,Kind,f32)]=&["]
    for id in sorted(selected):
        name=id.split(":")[1]
        init=initializers[name]
        cls=one(init,r'new (\w+)\(')[1]
        burst=one(init,r',\s*([\d.]+)F\s*\)\s*(?:,\s*Rarity\.\w+(?:,\s*\d+)?)?\s*\)*\s*$')[1]
        if cls=="NaquadriaOreBlock":
            kind="Kind::Radiating"
            path=stage/f"data/sgjourney/horizon/block/{name}.json"
            if path.is_file():
                doc=read_json(path);doc.setdefault("properties",{})["random_ticks"]={"property":prop,"values":[str(v) for v in range(1,max_value+1)]};write_json(path,doc)
        elif cls=="NaquadahOreBlock":
            target=one(init,r',\s*(\w+)::get,')[1]
            kind=f'Kind::Convertible("{id.split(":")[0]}:{names[target]}")'
        elif cls=="ExplosiveBlock":kind="Kind::Inert"
        else:raise ValueError("Unsupported ore reaction subclass "+cls)
        lines.append(f'({json.dumps(id)},{kind},{float(burst)}),')
    lines.append("];")
    (stage/"src/ore_reactions_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf-8")

