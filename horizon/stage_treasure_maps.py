"""Translate the original trade constructors and map-use search parameters."""
import json
import re
from stage_assets import read_json, write_json, stage_translations
from stage_generation_config import load_generation_settings
from stage_mesh import source


def use_rules(item):
    """Translate the two state predicates in SchrodingersMapItem.use."""
    body = "".join(item.split()).split("InteractionResultHolder<ItemStack>use(",1)[1]
    guard = re.search(r"if\(expectedDimension!=null&&(!?)level\.dimension\(\)\.equals\(expectedDimension\)\)",body)
    shrink = re.search(r"if\((!?)player\.getAbilities\(\)\.instabuild\)itemStack\.shrink\((\d+)\);",body)
    search = body.find("ItemStacknewMapStack=tryCreateMapItem(")
    if not guard or not shrink or not 0 < guard.start() < search < shrink.start():
        raise ValueError("Review the source order of map dimension check, search and consumption")
    drop = re.search(r"if\(!player\.getInventory\(\)\.add\(newMapStack\.copy\(\)\)\)player\.drop\(newMapStack,(true|false)\);",body)
    if not drop:
        raise ValueError("Review upstream map overflow delivery")
    equal = "!=" if guard[1] else "=="
    return (f"pub const DROP_BY_PLAYER:bool={drop[1]};\n"
            f"pub fn wrong_dimension(expected:&str,current:&str)->bool{{current {equal} expected}}\n"
            f"pub fn consume_count(infinite:bool)->u32{{if {shrink[1]}infinite {{{shrink[2]}}} else {{0}}}}\n")


def search_center(map_item, settings):
    body = re.search(r'public static BlockPos getSearchStartPos\([^)]*\)\s*\{(.+?)return defaultSearchStartPos;',map_item,re.S)
    if not body or "return new BlockPos(xOffset, 0, zOffset);" not in body[1]:
        raise ValueError("Review the Java map search origin")
    origin = []
    for axis in ("x", "z"):
        field = re.search(r"int "+axis+r"Offset\s*=\s*(\d+)\s*\*\s*CommonGenerationConfig\.(\w+)\.get\(\);",body[1])
        if not field:
            raise ValueError(f"Review the Java map {axis} origin")
        origin.append(int(field[1])*settings.value(field[2]))
    return origin


def failure_messages(map_item):
    conditions = {"WRONG_DIMENSION": (r"if\(expectedDimension != null && !level\.dimension\(\)\.equals\(expectedDimension\)\)\s*\{", ", expectedDimension.location()"),
                  "MISSING_STRUCTURE": (r"if\(expectedPos == null\)", "")}
    messages = {}
    for name,(guard,args) in conditions.items():
        method = r'\s*player\.displayClientMessage\(Component\.translatable\("([^"]+)"' + re.escape(args) + r'\)\.withStyle\(ChatFormatting\.(\w+)\), true\);'
        match = re.search(guard + method,map_item)
        if not match:
            raise ValueError(f"Review Java map action bar for {name}")
        messages[name] = (match[1],match[2].lower())
    return messages


class Maps:
    def __init__(self, java, project, out, namespace, config_file=None):
        self.namespace, self.out = namespace, out
        self.rules = {}
        self.titles = set()
        self.offers = 0
        map_item = source(java/"items/SchrodingersMapItem.java")
        trade = source(java/"misc/TreasureMapForEmeraldsTrade.java")
        self.item = namespace + ":" + re.search(r'SCHRODINGERS_MAP\s*=\s*ITEMS.register\("([^"]+)"',source(java/"init/ItemInit.java"))[1]
        tag_source = source(java/"init/TagInit.java").split("class Structures",1)[1]
        self.tags = dict(re.findall(r'TagKey<Structure>\s+(\w+)\s*=\s*tag\("([^"]+)"\)', tag_source))
        self.center_tag = re.search(r'TagInit.Structures.(\w+).equals\(target\)',map_item)[1]
        self.assets = project / "src/main/resources/assets" / namespace
        self.center = search_center(map_item, load_generation_settings(java, config_file))
        self.decoration = "minecraft:" + re.search(r'getOrDefault\(DataComponentInit\.DECORATION_TYPE, MapDecorationTypes\.(\w+)\)',map_item)[1].lower()
        self.use_rules = use_rules(map_item)
        self.messages = failure_messages(map_item)
        self.components = dict(re.findall(r'\s(\w+)\s*=\s*register\("([\w_]+)"',source(java/"init/DataComponentInit.java")))
        self.components = {k:namespace+":"+self.components[k] for k in ("TARGET_STRUCTURE","DIMENSION","DECORATION_TYPE","SKIP_LOADED_CHUNKS")}
        self.stargate = re.search(r'super\(emeraldCost, TagInit.Structures.(\w+), displayName, MapDecorationTypes.(\w+), (\d+), villagerXp\)',trade).groups()
        modes = re.findall(r'withDestination\(Component.translatable\(this.displayName\), this.destination, this.destinationType, entity.level\(\).dimension\(\), (true|false)\)',trade)
        if len(modes) != 2:
            raise ValueError("Unsupported Java trade dimension or discovery policy")
        self.skip = [v=="true" for v in modes]
        cost = re.findall(r'new MerchantOffer\(new ItemCost\(Items.(\w+), this.emeraldCost\), Optional.of\(new ItemCost\(Items.(\w+)\)\), mapStack, this.maxUses, this.villagerXp, ([\d.]+)F\)',trade)
        if len(cost)!=2 or cost[0]!=cost[1]:
            raise ValueError("Unsupported treasure-map trade costs")
        self.a,self.b,self.discount = cost[0]
        self.radius = int(re.search(r'findNearestMapStructure\(target, searchStartPos, (\d+), skipLoadedChunks\)',map_item)[1])
        self.zoom = int(re.search(r'MapItem.create\(level, blockpos.getX\(\), blockpos.getZ\(\), \(byte\) (\d+), true, true\)',map_item)[1])
        self.cooldown = int(re.search(r'addCooldown\(this, (\d+)\)',map_item)[1])
        sound = re.search(r'SoundEvents\.(\w+), player.getSoundSource\(\), 1.0F, 1.0F',map_item)[1]
        self.sound = {"UI_CARTOGRAPHY_TABLE_TAKE_RESULT":"minecraft:ui.cartography_table.take_result"}[sound]
        source_item = source(java/"init/ItemInit.java")
        if not re.search(r'new SchrodingersMapItem\(new Item.Properties\(\).stacksTo\(1\)\)',source_item):
            raise ValueError("Map stack limit changed; revisit held-stack exchange")
        if not re.search(r'if\(target == null\)\s*return MapItem.create\(level, defaultSearchStartPos.getX\(\), defaultSearchStartPos.getZ\(\), \(byte\) 0, true, false\);',map_item):
            raise ValueError("Unbound Java map no longer uses vanilla empty-map semantics")
        self.stamp = namespace+":bind_map_dimension"

    def add(self, expression, profession, tier):
        simple = re.fullmatch(r'new TreasureMapForEmeraldsTrade\((\d+), TagInit.Structures.(\w+), "([^"]+)", MapDecorationTypes.(\w+), (\d+), (\d+)\)',expression)
        special = re.fullmatch(r'new TreasureMapForEmeraldsTrade.StargateMapTrade\((\d+), "([^"]+)", (\d+)\)',expression)
        if simple:
            price,tag,title,decoration,uses,xp = simple.groups()
            skip = self.skip[0]
        elif special:
            price,title,xp = special.groups()
            tag,decoration,uses = self.stargate
            skip = self.skip[1]
        else:
            raise ValueError(f"Unsupported Java map trade: {expression}")
        ns = self.namespace
        key = self.tags[tag]
        table = f"{ns}:maps/{key}_{decoration.lower()}_{int(skip)}"
        self.rules[table] = (f"{ns}:{key}","minecraft:"+decoration.lower(),skip,tag==self.center_tag)
        self.titles.add(title)
        route, icon, *_ = self.rules[table]
        c = self.components
        name = f"{profession}/{tier}/{key}"
        write_json(self.out/f"data/{ns}/villager_trade/{name}.json", {
            "wants":{"id":"minecraft:"+self.a.lower(),"count":int(price)},"additional_wants":{"id":"minecraft:"+self.b.lower()},
            "gives":{"id":self.item,"components":{c["TARGET_STRUCTURE"]:route,c["DECORATION_TYPE"]:icon,
                c["SKIP_LOADED_CHUNKS"]:skip,"minecraft:item_name":{"translate":title}}},
            "given_item_modifier":[{"type":self.stamp}],"max_uses":int(uses),"xp":int(xp),"reputation_discount":float(self.discount)})
        self.offers += 1
        return f"{ns}:{name}"

    def finish(self):
        descriptor = self.out / f"data/{self.namespace}/horizon/item/{self.item.split(':')[1]}.json"
        item = read_json(descriptor) if descriptor.is_file() else {"max_stack_size":1}
        item["template"] = "minecraft:map"
        write_json(descriptor, item)
        lines = []
        for table,(tag,icon,skip,center) in sorted(self.rules.items()):
            fn = {"type":"minecraft:exploration_map","destination":"#"+tag,"decoration":icon,
                  "zoom":self.zoom,"search_radius":self.radius,"skip_existing_chunks":skip}
            data = {"pools":[{"rolls":1,"entries":[{"type":"minecraft:item","name":"minecraft:filled_map",
                                                     "modifier":[fn]}]}]}
            write_json(self.out/f"data/{self.namespace}/loot_table/{table.split(':')[1]}.json",data)
            lines.append("("+",".join(map(json.dumps,(tag,icon,skip,center,table)))+")")
        constants = {"DEFAULT_DECORATION":self.decoration, **self.components,"ITEM":self.item,"STAMP":self.stamp,"SOUND":self.sound}
        text = "".join(f"pub const {k}: &str = {json.dumps(v)};\n" for k,v in constants.items())
        for name, (key, color) in self.messages.items():
            text += f"pub const {name}: (&str,&str) = ({json.dumps(key)},{json.dumps(color)});\n"
        text += self.use_rules
        keys = self.titles.union(key for key, _ in self.messages.values())
        stage_translations(self.assets,self.out/"assets"/self.namespace,keys,all_languages=True)
        text += f"pub const CENTER: [i32;2] = {self.center};\npub const COOLDOWN:i32={self.cooldown};\n"
        text += "pub const ROUTES:&[(&str,&str,bool,bool,&str)]=&["+ ",\n".join(lines)+"];\n"
        (self.out/"src/treasure_maps_generated.rs").write_text(text,encoding="utf-8")

