"""Compile original Patchouli resource books into the native Horizon reader."""
import json
from collections import Counter
from pathlib import Path
import re
import shutil
from PIL import Image


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def quote(text):
    return json.dumps(text,ensure_ascii=False)


def identifier(value):
    if not re.fullmatch(r"[a-z0-9_.-]+:(?:[a-z0-9_.-]+/)*[a-z0-9_.-]+",value) or ".." in value.split(":")[1].split("/"):
        raise ValueError(f"Invalid guide resource identifier {value!r}")
    return value.split(":",1)


def translated_files(base,language,folder):
    result={}
    for locale in dict.fromkeys(("en_us",language)):
        root=base/locale/folder
        for file in sorted(root.rglob("*.json")):
            result[file.relative_to(root).with_suffix("").as_posix()]=read(file)
    return result


def scene(multiblock):
    if set(multiblock)!={"mapping","pattern"}:raise ValueError("unsupported multiblock properties")
    layers=multiblock["pattern"]
    if not layers or not layers[0] or not layers[0][0]:raise ValueError("empty multiblock")
    blocks=[];origin=None
    # Patchouli indexes [layer from top][x from west][z from north].
    for top,rows in enumerate(layers):
        for x,row in enumerate(rows):
            for z,key in enumerate(row):
                pos=(x,len(layers)-1-top,z)
                if key=="0":
                    if origin is not None:raise ValueError("multiple origins")
                    origin=pos
                if key in " _":continue
                state=multiblock["mapping"].get(key,"minecraft:air" if key=="0" else None)
                if not isinstance(state,str) or state.startswith("#"):raise ValueError("unsupported multiblock matcher")
                if state!="minecraft:air":blocks.append((pos,state))
    if origin is None:raise ValueError("missing multiblock origin")
    return "Kind::Structure(&["+",".join(f"({[n-o for n,o in zip(pos,origin)]},{quote(state)})" for pos,state in blocks)+"])"


def recipe(resources,stage,ident):
    ns,rid=identifier(ident)
    relative=Path("data")/ns/"recipe"/(rid+".json")
    path=stage/relative
    if not path.is_file():path=resources/relative
    if not path.is_file():raise ValueError("recipe unavailable: "+ident)
    value=read(path)
    if value["type"]!="minecraft:crafting_shaped":raise ValueError("unsupported guide recipe type")
    keys=value["key"]
    def cell(char):
        if char==" ":return '""'
        val=keys[char]
        if isinstance(val,dict):
            if set(val)=={"tag"}:val="#"+val["tag"]
            elif set(val)=={"item"}:val=val["item"]
            else:raise ValueError("unsupported recipe ingredient predicate")
        if not isinstance(val,str):raise ValueError("unsupported ingredient list")
        identifier(val.lstrip("#"))
        return quote(val)
    pattern=value["pattern"]
    if any(len(row)>3 for row in pattern) or len(pattern)>3:raise ValueError("unrepresentable crafting size")
    cells=[cell(c) for row in (pattern+[""]*3)[:3] for c in row.ljust(3)]
    result=value["result"]
    if set(result)-{"id","count"}:raise ValueError("unsupported recipe output components")
    return "Kind::Craft(["+",".join(cells)+"],"+quote(result["id"])+","+str(result.get("count",1))+")"


def page_data(resources,stage,page):
    typ=page["type"]
    if any("$(" in str(page.get(key,"")) for key in ("text","title")):
        raise ValueError("formatted Patchouli text requires a supported formatter")
    common={"type","title","text"}
    fields={"patchouli:text":set(),"patchouli:image":{"images"},"patchouli:crafting":{"recipe"},"patchouli:multiblock":{"multiblock"}}
    if typ not in fields or set(page)-common-fields[typ]:raise ValueError("unsupported page type or attributes: "+typ)
    if typ=="patchouli:text":return "Kind::Text"
    if typ=="patchouli:crafting":return recipe(resources,stage,page["recipe"])
    if typ=="patchouli:multiblock":return scene(page["multiblock"])
    images=[]
    for image in page["images"]:
        ns,path=identifier(image)
        if not path.startswith("textures/") or not path.endswith(".png"):raise ValueError("unsupported image path")
        rel=Path("assets")/ns/path
        dest=stage/rel
        dest.parent.mkdir(parents=True,exist_ok=True)
        with Image.open(resources/rel) as original:w,h=original.size
        shutil.copyfile(resources/rel,dest)
        images.append(f"({quote(ns+':'+path[9:-4])},{w},{h})")
    if not images:raise ValueError("empty image list")
    return "Kind::Images(&["+",".join(images)+"])"


def stage(resources,package):
    rows=[]; books={};counts=Counter();deferred={}
    for manifest in sorted((resources/"data").glob("*/patchouli_books/*/book.json")):
        ns=manifest.parents[2].name;name=manifest.parent.name;book=read(manifest);key=ns+":"+name
        if not book.get("use_resource_pack"):raise ValueError("Expected resource pack guide at "+str(manifest))
        base=resources/"assets"/ns/"patchouli_books"/name
        out=package/"assets"/ns/"patchouli_books"/name
        shutil.copytree(base,out,dirs_exist_ok=True);shutil.copyfile(manifest,out/"book.json")
        locales=sorted(p.name for p in base.iterdir() if p.is_dir() and (p/"entries").is_dir())
        if "en_us" not in locales:raise ValueError("Missing default guide language for "+key)
        for lang in locales:
            categories=translated_files(base,lang,"categories")
            entries=translated_files(base,lang,"entries")
            grouped={k:[] for k in categories}
            source_order=lambda pair:(pair[1].get("sortnum",0),pair[1]["name"].casefold(),pair[0])
            for ident,entry in sorted(entries.items(),key=source_order):
                label=f"{key}/{lang}/{ident}"
                if set(entry)-{"name","icon","sortnum","category","pages"}:
                    deferred[label]="unmapped entry metadata";continue
                cat_ns,category=identifier(entry["category"])
                if cat_ns!=ns or category not in grouped:raise ValueError("Unresolved guide category "+label)
                pages=[]
                for i,page in enumerate(entry["pages"]):
                    try:
                        kind=page_data(resources,package,page)
                        counts[page["type"]]+=1
                    except (ValueError,KeyError,FileNotFoundError) as exc:
                        deferred[f"{label}/{i+1}"]=str(exc)
                        kind="Kind::Unsupported("+quote(page.get("type",""))+")"
                    pages.append("Page{title:"+quote(page.get("title",""))+",text:"+quote(page.get("text",""))+",kind:"+kind+"}")
                grouped[category].append("Entry{name:"+quote(entry["name"])+",icon:"+quote(entry["icon"])+",pages:&["+",".join(pages)+"]}")
            cats=[]
            for ident,category in sorted(categories.items(),key=source_order):
                if set(category)-{"name","icon","sortnum","description"}:
                    deferred[f"{key}/{lang}/category/{ident}"]="unmapped category metadata";continue
                cats.append("Category{name:"+quote(category["name"])+",description:"+quote(category["description"])+",icon:"+
                            quote(category["icon"])+",entries:&["+",".join(grouped[ident])+"]}")
            rows.append("Book{id:"+quote(key)+",language:"+quote(lang)+",tab:"+quote(book["creative_tab"])+",title:"+quote(book["name"])+",intro:"+
                        quote(book["landing_text"])+",categories:&["+",\n".join(cats)+"]}")
            books[key+"/"+lang]={"categories":len(cats),"entries":sum(len(v) for v in grouped.values())}
    path=package/"src/guidebooks_generated.rs";path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text("// Compiled from original Patchouli books, recipes and textures.\nstatic BOOKS:&[Book]=&[\n"+",\n".join(rows)+"\n];\n",encoding="utf-8")
    return {"books":books,"pages":dict(sorted(counts.items())),"deferred":deferred}

