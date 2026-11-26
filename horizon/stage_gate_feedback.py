"""Compile the original transient gate feedback fields and their PDA text rendering."""
import json
import re
from stage_dhd_memory import feedback_ordinals
from stage_mesh import source

def generate(common):
    info = source(common/"sgjourney/StargateInfo.java")
    gate = source(common/"block_entities/stargate/AbstractStargateEntity.java")
    dial = source(common/"sgjourney/Dialing.java")
    enum = feedback_ordinals(info)
    def one(pattern, code):
        result = re.search(pattern,code,re.S)
        if not result:raise ValueError("Review original PDA feedback: "+pattern)
        return result[1]
    default=one(r"recentFeedback\s*=\s*StargateInfo.Feedback\.(\w+)\.withInfo\(\)",gate)
    ignored=one(r"if\(feedback.feedback\(\) != StargateInfo.Feedback\.(\w+)\)\s*this.recentFeedback = feedback;",gate)
    body=one(r"enum Feedback\s*\{(.+?);",info)
    if "return this != INFO;" not in info or "return createError(feedback().message, feedback().type == StargateInfo.FeedbackType.MAJOR_ERROR, additionalInfo());" not in info or "return createInfo(feedback().message, additionalInfo());" not in info:
        raise ValueError("Review Java FeedbackType severity and formatting")
    info_prefix=one(r'private static Component createInfo\([^)]*\)\s*\{\s*return Component.translatable\("([^"]+)" \+ feedback, additionalInfo\);',info)
    err_prefix=one(r'private static Component createError\([^)]*\)\s*\{\s*return Component.translatable\("([^"]+)" \+ feedback, additionalInfo\)',info)
    major,minor=re.search(r"withStyle\(majorError \? ChatFormatting\.(\w+) : ChatFormatting\.(\w+)\)",info).groups()
    values=[]
    texts=set()
    for name,kind,suffix in re.findall(r'\b(\w+)\(-?\d+,\s*FeedbackType\.(\w+),\s*"([^"]+)"\)',body):
        key=(info_prefix if kind=="INFO" else err_prefix)+suffix
        color="" if kind=="INFO" else (major if kind=="MAJOR_ERROR" else minor).lower()
        if enum[name]!=len(values):raise ValueError("Changed feedback ordinal")
        values.append(f'({json.dumps(key)},{json.dumps(color)})')
        texts.add(key)
    if len(values)!=len(enum):raise ValueError("Unrecognized feedback error category")
    rows=["const FEEDBACK_MESSAGES:&[(&str,&str)]=&["+','.join(values)+"];",
          f"const FEEDBACK_DEFAULT:i32={enum[default]};",f"const FEEDBACK_IGNORED:i32={enum[ignored]};"]
    for name in ('SYMBOL_ENCODED','SYMBOL_IN_ADDRESS','SYMBOL_OUT_OF_BOUNDS','ENCODE_WHEN_CONNECTED','CONNECTION_ENDED_BY_DISCONNECT','CONNECTION_ENDED_BY_POINT_OF_ORIGIN','CONNECTION_ENDED_BY_AUTOCLOSE','INCOMPLETE_ADDRESS','INVALID_ADDRESS'):
        rows.append(f'pub(crate) const {name}:i32={enum[name]};')
    invalid=one(r"FeedbackMessage invalidAddressFeedback\([^)]*\)\s*\{(.+?)\n\s*\}",dial)
    if not re.search(r"if\(!address.hasMinValidLength\(\)\)",invalid):
        raise ValueError("Review invalidAddressFeedback length branch")
    keys=re.findall(r'Feedback.INCOMPLETE_ADDRESS.withInfo\(Component.translatable\("([^"]+)"\)\)',invalid)
    if len(keys)!=2: raise ValueError("Changed incomplete dialing feedback")
    lookup=r'Feedback.INVALID_ADDRESS.withInfo\(Component.translatable\("([^"]+)"\)\)'
    from_method=lambda name:one(lookup,dial.split("StargateInfo.FeedbackMessage "+name+"(",1)[1].split("public static ",1)[0])
    for name,key in [('TOO_SHORT',keys[0]),('NO_ORIGIN',keys[1]),('NO_REGION',from_method("get7ChevronStargate")),('NO_GATE',from_method("getStargateFromAddress"))]:
        rows.append(f'pub(crate) const {name}:&str={json.dumps(key)};')
        texts.add(key)
    if from_method("get8ChevronStargate")!=from_method("get7ChevronStargate"):
        raise ValueError("Separate seven- and eight-chevron failure messages are needed")
    from stage_machine_harvest import method
    conn=source(common/"sgjourney/StargateConnection.java")
    terminate=method(conn,"terminate")
    if "this.dialingStargate.resetStargate(feedback);" not in terminate or "dialedStargate.resetStargate(feedback);" not in terminate:
        raise ValueError("Review Java StargateConnection.terminate feedback recipients")
    for why in ("CONNECTION_ENDED_BY_AUTOCLOSE",):
        if f"terminate(server, StargateInfo.Feedback.{why}.withInfo());" not in conn:
            raise ValueError("Review Java connection shutdown reasons")
    overflow=one(r"if\(!growAddress\(symbol\)\)(\s*\{.+?\})",gate)
    if "if(getAddress().hasPointOfOrigin())" not in overflow:raise ValueError("Review symbol overflow reasons")
    full=re.findall(lookup,overflow)
    universe=source(common/"block_entities/stargate/UniverseStargateEntity.java")
    aborted=set(re.findall(r"resetStargate\(StargateInfo.Feedback.INCOMPLETE_ADDRESS.withInfo\(Component.translatable\(\"([^\"]+)\"\)",universe))
    if len(aborted)!=1 or len(full)!=2:raise ValueError("Review original abort or overflow reason")
    for name,key in (("AFTER_ORIGIN",full[0]),("TOO_LONG",full[1]),("ABORTED",aborted.pop())):
        rows.append(f'pub(crate) const {name}:&str={json.dumps(key)};')
        texts.add(key)
    return rows,texts

