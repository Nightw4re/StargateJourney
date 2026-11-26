"""Read engraving layouts, plate textures, inventory slots and selection flags from Java."""
import ast
import json
import re
from shutil import copyfile
from stage_assets import stage_translations
import stage_engraved_glyphs
import stage_symbol_generation
from stage_symbol_paper import match
from stage_mesh import source


def verify_block_lifecycle(java):
    folder = java / "common/blocks"
    for family in ("Cartouche", "Symbol"):
        code = re.sub(r"\s+", "", source(folder / (family + "Block.java")))
        common = (
            "Orientation.getOrientationFromXRot(context.getPlayer())",
            "context.getHorizontalDirection().getOpposite()",
            "!player.isCreative()&&player.hasCorrectToolForDrops(state)",
            "blockentity.saveToItem(itemstack,level.registryAccess())",
            "(double)pos.getX()+0.5D,(double)pos.getY()+0.5D,(double)pos.getZ()+0.5D,itemstack",
        )
        if not all(fragment in code for fragment in common):
            raise ValueError(f"Review original {family} placement or harvested item")
        if family == "Cartouche":
            companion = (
                "pos.relative(Orientation.getCenterDirection(direction,orientation))",
                ".setValue(HALF,DoubleBlockHalf.UPPER),Block.UPDATE_ALL",
                "pos.relative(Orientation.getMultiDirection(direction,relativeDirection,orientation))",
                "pos.relative(Orientation.getMultiDirection(direction,Direction.DOWN,orientation))",
            )
            if not all(fragment in code for fragment in companion):
                raise ValueError("Review original cartouche companion placement or removal")


def symbol_chat(java, lines, keys):
    blocks = source(java / "common/blocks/SymbolBlock.java")
    use = re.search(r"public boolean use\(Level level.*?(?=@Override)", blocks, re.S)
    if not use or "player.getItemInHand(InteractionHand.MAIN_HAND).isEmpty()" not in use[0]:
        raise ValueError("Unsupported original symbol reading interaction")
    components = re.findall(r'Component.translatable\("([^"]+)"\).*?withStyle\(ChatFormatting\.(\w+)\)',
                            use[0], re.S)
    names = ("NUMBER", "ORIGIN", "SYMBOLS", "TABLE", "ORIGIN_TABLE")
    if len(components) != len(names):
        raise ValueError("Unsupported original symbol reading messages")
    for name, (translation, color) in zip(names, components):
        lines.append(f"pub const CHAT_{name}: (&str, &str) = "
                     f"({json.dumps(translation)}, {json.dumps(color.lower())});")
        keys.append(translation)
    for cls, method in (("PointOfOrigin", "pointOfOrigin"), ("Symbols", "symbols")):
        code = source(java / f"common/sgjourney/{cls}.java")
        if f'Component.literal({method} != null ? {method}.location().toString() : "-")' not in code:
            raise ValueError(f"Unsupported symbol label in {cls}")
    if use[0].count("if(symbolBlock.getSymbolTable() != null)") != 2:
        raise ValueError("Review original symbol-table labels")
    data = source(java / "common/block_entities/SymbolBlockEntity.java")
    table = match(data, r'String SYMBOL_TABLE = "([^"]+)"')
    lines.append(f"pub const CHAT_TABLE_FIELD: &str = {json.dumps(table)};")


def geometry(expr,constants):
    expr = re.sub(r'\b(?:leftPos|topPos)\s*\+\s*','',expr)
    if expr.strip() in ("leftPos","topPos"):return 0
    for key,n in constants.items():
        expr=expr.replace(key,str(n))
    def calc(node):
        if isinstance(node,ast.Constant) and isinstance(node.value,int):
            return node.value
        if isinstance(node,ast.BinOp):
            a,b=calc(node.left),calc(node.right)
            if isinstance(node.op,ast.Add):return a+b
            if isinstance(node.op,ast.Sub):return a-b
            if isinstance(node.op,ast.Div):return a//b
        raise ValueError(f"Unsupported engraving geometry {expr}")
    return calc(ast.parse(expr.strip(),mode="eval").body)


def stage(project,out):
    root=project/"src/main/java/net/povstalec/sgjourney"
    assets=project/"src/main/resources/assets/sgjourney"
    gui=root/"client/screens/graver"
    common=root/"common"
    def read(path):return path.read_text(encoding="utf-8")
    abstract=read(gui/"AbstractEngravingScreen.java")
    packet=read(common/"packets/ServerboundEngravingUpdatePacket.java")
    address=read(common/"sgjourney/AddressRules.java")
    screen_file=out/"src/engraving_generated.rs"
    q=json.dumps
    packet_id=match(packet,r'sgjourneyLocation\("([^"]+)"')
    lines=[f'pub const CHANNEL:&str="sgjourney:{packet_id}";']
    for name in ["POINT_OF_ORIGIN","TOTAL_SYMBOLS","MAX_ADDRESS_LENGTH"]:
        n=match(address,name+r' = (\d+);')
        lines.append(f"pub const {name}:i32={n};")
    modes=re.findall(r'\w+\(Component.translatable\("([^"]+)"\), (true|false), (true|false)\)',abstract)
    if not modes:raise ValueError("Unrecognized Selected enum")
    keys=[key for key,_,_ in modes]
    lines.append("pub const MODES:&[(&str,bool,bool)]=&["+",".join(f"({q(k)},{a},{b})" for k,a,b in modes)+"];")
    registry=read(common/"init/BlockEntityInit.java")
    layouts=[]
    stores=[]
    for cls,kind in [("Stargate","Gate"),("DHD","Dhd"),("SymbolBlock","Symbol"),("Cartouche","Cartouche")]:
        screen=read(gui/(cls+"EngravingScreen.java"))
        menu=read(common/("menu/graver/"+cls+"EngravingMenu.java"))
        constants=dict(re.findall(r'private static final int (\w+) = (\d+);',screen))
        def args(pattern):
            return [geometry(arg,constants) for arg in match(screen,pattern).split(",")]
        size=[int(match(screen,k+r' = (\d+);')) for k in ["this.imageWidth","this.imageHeight"]]
        button=args(r'\.bounds\(([^)]+)\)')
        select=re.search(r'widgets\.png"\), ([^,]+), ([^,]+), (\d+), (\d+)',screen)
        cycle=[geometry(v,constants) for v in select.groups()] if select else [0]*4
        field=re.search(r'new EditBox\(font, ([^,]+), ([^,]+), (\d+), (\d+)',screen)
        edit=[geometry(v,constants) for v in field.groups()] if field else [0]*4
        limit=int(match(screen,r'editBox.setMaxLength\((\d+)\)')) if field else 0
        def point(pattern):
            return list(map(int,re.search(pattern,menu).groups()))
        paper=point(r'new Slot\(tempContainer, 0, (\d+), (\d+)')
        inv=point(r'addPlayerInventory\(inventory, (\d+), (\d+)\)')
        hot=point(r'addPlayerHotbar\(inventory, (\d+), (\d+)\)')
        textures=re.findall(r'sgjourneyLocation\("textures/(gui/engraving/[^"]+_engraving_gui\.png)"\)',screen)
        if not textures:raise ValueError(f"Missing {cls} textures")
        for path in textures:
            block="sgjourney:"+path.split("/")[-1].removesuffix("_engraving_gui.png")
            if kind in ("Cartouche","Symbol"):
                if not re.search(r'BLOCK_ENTITIES\.register\("'+re.escape(block.split(":")[1])+r'"',registry):
                    raise ValueError(f"No registered Java block entity for {block}")
                stores.append(block)
            dst=out/"assets/sgjourney/textures"/path
            dst.parent.mkdir(parents=True,exist_ok=True)
            copyfile(assets/"textures"/path,dst)
            sprite="sgjourney:"+path.removesuffix(".png")
            arrays=[str(list(map(float,nums))) for nums in (size,button,cycle,edit,paper,inv,hot)]
            fields=",".join(f"{k}:{v}" for k,v in zip(("size","button","cycle","field","paper","inventory","hotbar"),arrays))
            layouts.append(f'Layout{{id:{q(block)},kind:Kind::{kind},sprite:{q(sprite)},limit:{limit},{fields}}}')
        keys.extend(re.findall(r'Component.translatable\("([^"]+)"',screen))
    lines+=["pub const STORES:&[&str]=&["+",".join(map(q,stores))+"];",
            "pub const LAYOUTS:&[Layout]=&["+",\n".join(layouts)+"];"]
    symbol_chat(root, lines, keys)
    screen_file.write_text("\n".join(lines)+"\n",encoding="utf-8")
    stage_translations(assets,out/"assets/sgjourney",keys)
    verify_block_lifecycle(project / "src/main/java/net/povstalec/sgjourney")
    glyphs = stage_engraved_glyphs.stage(project, out, stores)
    selection = stage_symbol_generation.stage(project, out)
    return {"backgrounds":len(layouts),"engravedBlockEntities":stores,"packet":"sgjourney:"+packet_id,
            "glyph_overlays": glyphs, "symbol_generation": selection}

