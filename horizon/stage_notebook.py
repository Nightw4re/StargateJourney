"""Export the registered notebook item, its open packet and inherited Screen rendering."""
import json
import re
from pathlib import Path

from stage_mesh import source, body
from stage_machine_harvest import method


def require(text, expression, detail):
    match=re.search(expression,text)
    if not match:
        raise ValueError("Review the original archaeologist notebook "+detail)
    return match


def stage(java:Path, pack:Path):
    common=java/"common"
    registry=source(common/"init/ItemInit.java")
    item=require(registry,r'ITEMS\.register\("([^"]+)",\s*\(\)\s*->\s*new ArcheologistNotebook\(', "item registration")[1]
    namespace=require(source(java/"StargateJourney.java"),r'\bMODID\s*=\s*"([^"]+)"',"namespace")[1]
    use=method(source(common/"items/ArcheologistNotebook.java"),"use")
    send=require(use,r'^if\(!level\.isClientSide\(\)\)\{ItemStackstack=player\.getItemInHand\(usedHand\);'
        r'CompoundTag(\w+)=newCompoundTag\(\);PacketDistributor\.sendToPlayer\(\(ServerPlayer\)player,'
        r'new(\w+)\(usedHand==InteractionHand\.(MAIN_HAND|OFF_HAND),\1\)\);\}returnsuper\.use\(level,player,usedHand\);$',
        "server interaction")
    packet, hand=send[2],send[3]
    definition=source(common/"packets"/(packet+".java"))
    packet_id=require(definition,r'TYPE\s*=\s*new CustomPacketPayload.Type<>\(StargateJourney.sgjourneyLocation\("([^"]+)"\)\)',"payload identifier")[1]
    compact=re.sub(r'\s+','',definition)
    require(compact,rf'StreamCodec.composite\(ByteBufCodecs.BOOL,{packet}::mainHand,ByteBufCodecs.COMPOUND_TAG,{packet}::tag,{packet}::new\)',"payload schema")
    registered=re.sub(r'\s+','',source(common/"init/PacketHandlerInit.java"))
    require(registered,rf'playToClient\({packet}.TYPE,{packet}.STREAM_CODEC,{packet}::handle\)',"packet direction")
    op=require(method(definition,"handle"),r'^ctx.enqueueWork\(\(\)->\{ClientAccess\.(\w+)\(packet.mainHand,packet.tag\);\}\);$',"client receiver")[1]
    new_screen=require(method(source(java/"client/ClientAccess.java"),op),
                  r'^minecraft.setScreen\(new(\w+)\(mainHand,tag\)\);$',"opened screen")[1]
    screen=source(java/f"client/screens/{new_screen}.java")
    scope=require(screen,rf'\bclass\s+{new_screen}\s+extends\s+Screen\s*\{{',"screen superclass")
    members=body(screen,scope.end()-1)[0]
    # Static image constants are unused because upstream commented out render().
    members=re.sub(r'(?:public|private)\s+static\s+final\s+[^{};]+;','',members)
    require(re.sub(r'\s+','',members),rf'^public{new_screen}\(booleanmainHand,CompoundTagtag\)\{{super\(Component.empty\(\)\);\}}$',"screen implementation")
    item_id=namespace+":"+item
    open_id=namespace+":"+packet_id
    path=pack/"src/notebook_generated.rs"
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(f"const ITEM:&str={json.dumps(item_id)};\nconst OPEN:&str={json.dumps(open_id)};\n"
                    f"const FLAG_HAND:Hand=Hand::{'Main' if hand=='MAIN_HAND' else 'Off'};\n",encoding="utf8")
    return {"item":item_id,"packet":open_id,"screen":new_screen,
        "upstream_screen":"The Screen has no widgets or render override. It inherits the in-world menu texture and the user's default menu blur. The book artwork renderer is commented out.",
        "sdk_evidence": {"pause": "horizon-client/src/game/interface/screens.rs::Screen::is_pause_screen enumerates built-in screens and excludes Screen::Mod. client_pause_read only observes the current pause state."},
        "sdk_gaps":["The original Screen inherits single-player pause. Horizon native mod screens run without pausing the world."]}
