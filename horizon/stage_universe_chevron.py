"""Project the registered Universe chevron's original faces, boxes and lamp behavior."""
import re
from stage_mesh import source
from stage_machine_harvest import method
from stage_block_states import BlockStatePort


def read(java_blocks):
    block=source(next(java_blocks.rglob("ChevronBlock.java")))
    def need(pattern,text):
        m=re.search(pattern,text)
        if not m:raise ValueError("Changed original ChevronBlock: "+pattern)
        return m
    names={"ORIENTATION":"orientation","LIT":"lit","WATERLOGGED":"waterlogged"}
    if any(not re.search(rf'{key}\s*=\s*BlockStateProperties\.{key};',block) for key in names):
        raise ValueError("Review original chevron state declarations")
    boxes={k:[float(a.strip().rstrip("D"))/16 for a in coords.split(",")]
           for k,coords in re.findall(r'VoxelShape (\w+) = Block.box\(([^)]+)\)',block)}
    shape=method(block,"getShape")
    faces=dict(re.findall(r'orientation==FrontAndTop.(\w+)\)return(\w+);',shape))
    down=need(r'orientation.front\(\)==Direction.DOWN\)return(\w+);',shape)[1]
    up=need(r';return(\w+);$',shape)[1]
    orientations={**faces,**{f"{vertical}_{f}":key for vertical,key in (("DOWN",down),("UP",up)) for f in ("NORTH","SOUTH","EAST","WEST")}}
    survive=method(block,"canSurvive")
    backs=dict(re.findall(r'orientation==FrontAndTop.(\w+)\)returncanSupport\(state,levelReader,pos,Direction.(\w+)\);',survive))
    low=need(r'orientation.front\(\)==Direction.DOWN\)returncanSupport\(state,levelReader,pos,Direction.(\w+)\);',survive)[1]
    high=need(r';returncanSupport\(state,levelReader,pos,Direction.(\w+)\);$',survive)[1]
    support={o.lower():backs.get(o,low if o.startswith("DOWN_") else high).lower() for o in orientations}
    defaults=dict(re.findall(r'\.setValue\((\w+), (?:FrontAndTop\.)?(\w+)\)',block[:block.index("protected void createBlockStateDefinition")]))
    placement=method(block,"getStateForPlacement")
    if not all(x in placement for x in ('direction=context.getClickedFace();','context.getHorizontalDirection().getOpposite();','elsedirection1=Direction.UP;',
            'FrontAndTop.fromFrontAndTop(direction,direction1)','fluidstate.getType()==Fluids.WATER')):
        raise ValueError("Review original FaceAndTop placement")
    # Select the engine's RedstoneLamp behavior only when it matches the Java edge transitions.
    neighbor=method(block,"neighborChanged")
    if ('if(isLit!=level.hasNeighborSignal(pos1))' not in neighbor or
            'if(isLit)level.scheduleTick(pos1,this,4);elselevel.setBlock(pos1,state.cycle(LIT),2);' not in neighbor or
            'if(state.getValue(LIT)&&!level.hasNeighborSignal(pos))level.setBlock(pos,state.cycle(LIT),2);' not in method(block,"tick")):
        raise ValueError("Source no longer matches the native four-tick redstone lamp")
    if ('pos.relative(direction.getOpposite())' not in method(block,"canSupport") or
        'isFaceSturdy(levelReader,pos,direction)' not in method(block,"canSupport") or
        'level.updateNeighborsAt(pos.relative(direction),this)' not in method(block,"onPlace")):
        raise ValueError("Review chevron support and placement notifications")
    return ({o.lower():[boxes[b]] for o,b in orientations.items()},support,{names[k]:v.lower() for k,v in defaults.items()})


def state_port(java_blocks,initializer):
    shapes,_,defaults=read(java_blocks)
    emission=re.search(r'\.lightLevel\(litBlockEmission\((\d+)\)\)',initializer)
    if not emission or ".noCollission()" not in initializer or ".noOcclusion()" not in initializer:
        raise ValueError("Review original chevron collision and light settings")
    props={"orientation":{"type":"enum","values":sorted(shapes)},"waterlogged":{"type":"boolean"}}
    return BlockStatePort("minecraft:redstone_lamp",{"orientation":set(shapes),"lit":{"false","true"}},{
        "properties":{"occludes":False},"state_properties":props,"default_state":defaults,
        "state_light":{"property":"lit","values":{"false":0,"true":int(emission[1])}},
        "shapes":{"properties":["orientation"],"values":shapes},"collision_shapes":{"default":[]},
    },"")


def stage(java,pack):
    registry=source(java/"common/init/BlockInit.java")
    ids=re.findall(r'registerBlock\("([^"]+)",\s*\(\) -> new ChevronBlock\(',registry)
    if not ids:raise ValueError("Original chevron registration missing")
    _,support,_=read(java/"common/blocks")
    text="const IDS:&[&str]=&["+",".join(f'"sgjourney:{id}"' for id in ids)+"];\n"
    text+="const SUPPORT:&[(&str,&str)]=&["+",".join(f'("{ori}","{face}")' for ori,face in sorted(support.items()))+"];\n"
    dest=pack/"src/universe_chevron_generated.rs"
    dest.parent.mkdir(parents=True,exist_ok=True);dest.write_text(text,encoding="utf8")
    return {"blocks":ids,"orientations":len(support),"lamp_template":"minecraft:redstone_lamp",
            "deferred_worldgen_support":["WorldgenHost and LevelHost lack the exact sturdy-face test. Direct player placements validate it synchronously. Neighbor changes are verified on the following server level tick."],
            "deferred_engine_mirror":["The pinned BlockPart exposes rotate(StructureRotation), but no mirror hook for external structure placement."]}

