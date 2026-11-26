"""Publish Java client origin JSONs and link their source textures to baked glyph consumers."""
import json
import re
import shutil
from stage_mesh import source


def stage(java, assets, target):
    client=source(java/"client/resourcepack/symbols/ClientPointOfOrigin.java")
    server=source(java/"common/sgjourney/PointOfOrigin.java")
    loader=source(java/"client/resourcepack/ResourcepackReloadListener.java")
    root=re.search(r'String MODID = "([^"]+)"',source(java/"StargateJourney.java"))[1]
    directory=re.search(r'String POINT_OF_ORIGIN = "([^"]+)";',loader)[1]
    if ("super(new GsonBuilder().create(), PATH)" not in loader or
        "addPointOfOrigin(shortenPath(location, POINT_OF_ORIGIN), element)" not in loader or
        "ClientPointOfOrigin.CODEC.parse(" not in loader):
        raise ValueError("Review the original client origin reload listener")
    key=re.search(r'ClientPointOfOrigin.RESOURCE_KEY_CODEC.fieldOf\("([^"]+)"\)',server)[1]
    label=re.search(r'Codec.STRING.fieldOf\("([^"]+)"\)',client)[1]
    texture=re.search(r'ResourceLocation.CODEC.fieldOf\("([^"]+)"\)',client)[1]
    relative=root+"/"+directory
    rows=[]
    source_data=assets.parent/"data"/root/relative
    for file in sorted(source_data.rglob("*.json")):
        entry=json.loads(file.read_bytes())
        data_id=root+":"+file.relative_to(source_data).with_suffix("").as_posix()
        asset_id=entry[key]
        ns,path=asset_id.split(":",1)
        record=json.loads((assets/ns/relative/(path+".json")).read_bytes())
        rows.append("("+",".join(map(json.dumps,(data_id,asset_id,record[texture],record[label])))+")")
    for ns in sorted(assets.iterdir()):
        for path in sorted((ns/relative).rglob("*.json")):
            dest=target/"assets"/path.relative_to(assets)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,dest)
    (target/"src").mkdir(parents=True,exist_ok=True)
    (target/"src/origin_pack_generated.rs").write_text(
        f'const ROOT:&str={json.dumps(relative)};\nconst NAME:&str={json.dumps(label)};\nconst TEXTURE:&str={json.dumps(texture)};\n'
        +'const ROWS:&[(&str,&str,&str,&str)]=&['+",\n".join(rows)+'];\n',encoding="utf-8")
