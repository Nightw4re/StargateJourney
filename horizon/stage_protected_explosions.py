"""Resolve the original ProtectedBlock explosion filter, BE types and common permissions."""
import argparse
import json
import re
from pathlib import Path

from stage_creative_settings import Settings, import_config
from stage_machine_harvest import method
from stage_mesh import source


def classes(directory):
    result={}
    for p in directory.rglob("*.java"):
        text=source(p)
        decl=re.search(r'\b(?:abstract\s+|final\s+)?class\s+'+re.escape(p.stem)+r'\b([^{}]+)\{',text)
        if decl:
            header=decl[1]
            while re.search(r'<[^<>]*>',header): header=re.sub(r'<[^<>]*>', '',header)
            parent=re.search(r'\bextends\s+([\w.]+)',header)
            result[p.stem]=(parent[1] if parent else "", "ProtectedBlock" in re.findall(r'\b\w+\b',decl[1]),text)
    return result


def parents(cls,types):
    seen=set()
    while cls in types:
        if cls in seen:raise ValueError("Cyclic Java source hierarchy")
        yield types[cls]
        seen.add(cls);cls=types[cls][0]


def stage(java,pack):
    common=java/"common"
    ns=re.search(r'\bMODID\s*=\s*"([^"]+)"',source(java/"StargateJourney.java"))[1]
    event=method(source(common/"events/ForgeEvents.java"),"onDetonate")
    if event!="Levellevel=event.getLevel();event.getAffectedBlocks().removeIf(pos->{BlockStatestate=level.getBlockState(pos);returnstate.getBlock()instanceofProtectedBlockblock&&block.canExplode(level,pos,state,event.getExplosion());});":
        raise ValueError("Original ForgeEvents.onDetonate predicate changed")
    block=source(common/"blocks/ProtectedBlock.java")
    flag=re.fullmatch(r'if\(explosion.getIndirectSourceEntity\(\)instanceofPlayerplayer\)returnhasPermissions\(reader,pos,state,player,false\);return(!?)CommonPermissionConfig\.(\w+).get\(\);',
                      method(block,"canExplode"))
    if not flag or method(block,"hasPermissions")!=("BlockEntityblockEntity=reader.getBlockEntity(pos);"
        "if(blockEntityinstanceofProtectedBlockEntityprotectedBlockEntity)returnprotectedBlockEntity.hasPermissions(player,sendMessage);returntrue;"):
        raise ValueError("Review Java protected explosion ownership")
    schema=Settings(common)
    ignore=schema.reference("CommonPermissionConfig",flag[2])
    block_types=classes(common/"blocks");entity_types=classes(common/"block_entities")
    blocks=source(common/"init/BlockInit.java")
    registry=source(common/"init/BlockEntityInit.java")
    entities={field:cls for cls,fields in re.findall(r'Builder.of\(([\w.]+)::new,([^;]+?)\).build\(',registry)
              for field in re.findall(r'BlockInit\.(\w+)\.get\(\)',fields)}
    def owner_rule(cls,expected):
        text=source(common/"blocks/stargate"/cls)
        if method(text,"getStargate")!=expected:raise ValueError(f"Changed original {cls} owner lookup")
    be_type="if(blockentityinstanceofAbstractStargateEntity<?>stargate)returnstargate;returnnull;"
    owner_rule("AbstractStargateBaseBlock.java","BlockEntityblockentity=reader.getBlockEntity(pos);"+be_type)
    owner_rule("AbstractStargateRingBlock.java","BlockEntityblockentity=reader.getBlockEntity(getBaseBlockPos(pos,state));"+be_type)
    owner_rule("shielding/AbstractShieldingBlock.java","BlockPosbaseBlockPos=state.getValue(PART).getBaseBlockPos(pos,state.getValue(FACING),state.getValue(ORIENTATION));"
        "BlockStatestargateState=reader.getBlockState(baseBlockPos);if(stargateState.getBlock()instanceofAbstractStargateBlockstargateBlock)"
        "returnstargateBlock.getStargate(reader,baseBlockPos,stargateState);returnnull;")
    entries={}
    gate_owners=[]
    gate_bases=[]
    polarity=None
    for field,identifier,cls in re.findall(r'\b(\w+)\s*=\s*[\w.]+\("([^"]+)",\s*\(\)\s*->\s*new\s+(\w+)\(',blocks):
        tree=list(parents(cls,block_types))
        if not any(protected for _,protected,_ in tree):continue
        shield=any(re.search(r'\bboolean\s+hasPermissions\(',c) for _,_,c in tree)
        entity=entities.get(field)
        if shield:
            decl=next(c for _,_,c in tree if re.search(r'\bboolean\s+hasPermissions\(',c))
            if method(decl,"hasPermissions")!=("AbstractStargateEntity<?>stargate=getStargate(reader,pos,state);"
                "if(stargate!=null)returnstargate.hasPermissions(player,sendMessage);returntrue;"):
                raise ValueError("Changed shield owner delegation")
            gate_owners.append(identifier)
            if entity: gate_bases.append(ns+":"+identifier)
            entity="AbstractStargateEntity"
        permission=None
        if entity:
            impl=next((c for _,_,c in parents(entity,entity_types) if re.search(r'\bboolean\s+hasPermissions\(',c)),None)
            if impl is None:raise ValueError(f"Missing owner permission on {entity}")
            impl=method(impl,"hasPermissions")
            match=re.fullmatch(r'if\(isProtected\(\)&&!player.hasPermissions\(CommonPermissionConfig\.(\w+).get\(\)\)\)\{'
                r'if\(sendMessage\)player.displayClientMessage\([^;]+\);return(false|true);\}return(false|true);',impl)
            if not match:raise ValueError(f"Changed protection on {entity}")
            body=(match[2],match[3])
            if polarity and body!=polarity:raise ValueError("Divergent protected entity permissions")
            polarity=body
            permission=schema.reference("CommonPermissionConfig",match[1])
        entries[ns+":"+identifier]=(permission,shield)
    if not entries:raise ValueError("Missing registered ProtectedBlocks")
    from stage_protected_inventory import stage_inventory
    energy_items,access,limit=stage_inventory(java,schema,entity_types,blocks,registry)
    if pack is None:return schema.rows
    keys=sorted(schema.rows)
    flag_name=re.search(r'\bString\s+PROTECTED\s*=\s*"([^"]+)"',source(common/"block_entities/ProtectedBlockEntity.java"))[1]
    if not gate_bases or not polarity:raise ValueError("No registered gate base owners or permission rule")
    lines=[schema.rust(), f"const ENERGY_INVENTORIES:&[&str]=&{json.dumps(energy_items)};",
           f"const ACCESS:usize={keys.index(access)};",f"const ENERGY_SLOT_LIMIT:u32={limit};", "pub(crate) fn is_gate_base(id:&str)->bool { matches!(id,"+"|".join(map(json.dumps,sorted(gate_bases)))+") }",
           f"fn player_keeps(protected:bool,permitted:bool)->bool {{ !(if protected && !permitted {{{polarity[0]}}} else {{{polarity[1]}}}) }}",f"const PROTECTED:&str={json.dumps(flag_name)};",f"const IGNORE:usize={keys.index(ignore)};",
           "fn non_player(ignore:bool)->bool {"+flag[1]+"ignore}",
           "const RULES:&[(&str,Option<usize>,bool)]=&["]
    for identifier,(setting,shield) in sorted(entries.items()):
        index=f"Some({keys.index(setting)})" if setting is not None else "None"
        lines.append(f"    ({json.dumps(identifier)},{index},{str(shield).lower()}),")
    lines.append("];")
    (pack/"src/protected_explosions_generated.rs").write_text("\n".join(lines)+"\n",encoding="utf8")
    return {"affected_blocks":sorted(entries),"energy_inventories":energy_items,"energy_slot_limit":limit,
            "sdk_gaps":["Disabled ring energy providers expose zero addressable slots. The pinned before-game provider chain would otherwise fall back to the ordinary container. A protected ring panel opened by an authorized player still has its fixed menu layout."],
            "gate_owner_lookup":gate_owners,"gate_bases":gate_bases,"registered_options":keys}

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--import-config",type=Path,required=True)
    parser.add_argument("--settings-output",type=Path,required=True)
    args=parser.parse_args()
    java=Path(__file__).resolve().parents[1]/"src/main/java/net/povstalec/sgjourney"
    import_config(stage(java,None),args.import_config,args.settings_output)
