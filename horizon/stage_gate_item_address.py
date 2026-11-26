"""Convert AbstractStargateBaseBlock's optional ID tooltip and its Common setting."""
import json
import re
from stage_mesh import source


def tokens(java):
    return "".join(re.findall(r'"(?:\\.|[^"\\])*"|[^\s]', java))


def generate(java):
    common = java / "common"
    base = tokens(source(common / "blocks/stargate/AbstractStargateBaseBlock.java"))
    address = tokens(source(common / "sgjourney/Address.java"))
    entity = tokens(source(common / "block_entities/stargate/AbstractStargateEntity.java"))
    config = tokens(source(common / "config/CommonStargateConfig.java"))
    inventory = tokens(source(common / "misc/InventoryUtil.java"))
    if ("CompoundTagblockEntityTag=InventoryUtil.getBlockEntityTag(stack);" not in base or
        "getBlockEntityTag(ItemStackstack){if(stack.has(DataComponents.BLOCK_ENTITY_DATA))returnstack.get(DataComponents.BLOCK_ENTITY_DATA).getUnsafe();returnnull;}" not in inventory):
        raise ValueError("Review the Java gate tooltip component source")
    guard = re.search(
        r'if\(blockEntityTag!=null\)\{if\(\(blockEntityTag\.contains\(AbstractStargateEntity\.(\w+)\)'
        r'&&blockEntityTag\.getBoolean\(AbstractStargateEntity\.\1\)\)(\|\||&&)CommonStargateConfig\.(\w+)\.get\(\)\)\{'
        r'Stringid;if\(blockEntityTag\.contains\(AbstractStargateEntity\.(\w+)\)\)\{'
        r'id=Address\.addressIntArrayToString\(blockEntityTag\.getIntArray\(AbstractStargateEntity\.\4\)\);'
        r'tooltipComponents\.add\(Component\.translatable\(("[^"]+")\)\.append\(Component\.literal\(("[^"]*")\+id\)\)'
        r'\.withStyle\(ChatFormatting\.(\w+)\)\);\}\}', base)
    formatting = re.search(r'addressIntArrayToString\(int\[\]array\)\{StringBuilderaddress=newStringBuilder\((\w+)\);'
                           r'for\(intsymbol:array\)\{address\.append\(symbol\)\.append\(\1\);\}returnaddress\.toString\(\);\}', address)
    if not guard or not formatting:
        raise ValueError("Review the Java Stargate ID tooltip condition or address formatter")
    flag, op, config_field, field, label, separator, color = guard.groups()
    setting = re.search(re.escape(config_field) + r'=server\.comment\(("[^"]+")\)\.define\("server\.(\w+)",(true|false)\);', config)
    if not setting:
        raise ValueError("Review the Common Stargate ID tooltip option")
    def string_constant(text, name):
        found = re.search(r'\bString' + re.escape(name) + r'=("[^"]*");', text)
        if not found:
            # Tokenizing Java removes whitespace between final, String and the field.
            found = re.search(r'String' + re.escape(name) + r'=("[^"]*");', text)
        if not found:
            raise ValueError(f"Missing upstream string constant {name}")
        return found[1]

    hint, key, default = setting.groups()
    code = f'''const DISPLAY_FIELD: &str = {string_constant(entity, flag)};
const ADDRESS_FIELD: &str = {string_constant(entity, field)};
const DIVIDER: &str = {string_constant(address, formatting[1])};
const SEPARATOR: &str = {separator};
const TOOLTIP_KEY: &str = {label};
const TOOLTIP_COLOR: &str = {json.dumps(color.lower())};
const DISPLAY_SETTING: (&str,&str,bool) = ({json.dumps(key)},{hint},{default});
fn show_address(display: bool, always: bool) -> bool {{ display {op} always }}
include!("gate_item_address.rs");'''
    return code, json.loads(label)
