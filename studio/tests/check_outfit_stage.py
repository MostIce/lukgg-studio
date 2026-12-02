"""Read-only validation of a complete-prefab replacement against the installed client."""
import json
import os
import struct
import sys
from pathlib import Path
from ap_modding import studio_outfits
from ap_modding.assets import AssetLoader
from ap_modding.catalog import current_manifest
from ap_modding.installation import GameInstall
from ap_modding.modbuild import StagedLoader
from ap_modding.studio_packages import digest
from ap_modding.yoo_manifest import Manifest

editor,stage,output=map(Path,sys.argv[1:])
os.chdir(editor);game=GameInstall.discover();catalog=editor/"workspace/catalog.sqlite"
choice=next(o for o in studio_outfits.discover(game)["options"] if o["id"]=="109002")
old=AssetLoader(game,catalog);new=StagedLoader(game,catalog,stage)
before=Manifest.load(current_manifest(game));after=Manifest.load(stage/current_manifest(game).relative_to(game.root))
sr=studio_outfits.asset_record(before,studio_outfits.bundle_index(before,old.owner_of(choice["source_prefab"])))
dr=studio_outfits.asset_record(before,studio_outfits.bundle_index(before,old.owner_of(choice["target_prefab"])))
assert after.data[sr+4:sr+8]==before.data[sr+4:sr+8],"Source asset path ID changed"
assert after.data[sr:sr+4]+after.data[sr+8:sr+24]==before.data[dr:dr+4]+before.data[dr+8:dr+24],"Donor bundle/dependency metadata was not preserved"
matches=[]
for obj in new.objects_at(choice["target_prefab"],"AssetBundle"):
    table={k.casefold():v for k,v in obj.tree()["m_Container"]}
    a=table.get(choice["source_prefab"].lower());b=table.get(choice["target_prefab"].lower())
    if a and b:
        assert a==b,"Alias preload range or root pointer differs from donor"
        root=new.resolve(obj,a["asset"])
        assert root and root.tree()["m_Name"].endswith("_p1")
        matches.append(root.tree()["m_Name"])
assert matches,"No loadable complete-prefab alias"
plan=json.loads((stage/"plan.json").read_text("utf-8"))
for f in plan["files"]:
    assert digest(game.root/f["path"])==f["sha256_original"],"Live game changed"
    assert digest(stage/f["path"])==f["sha256_new"]
result={"character":"Shal","source_outfit":"018","target_outfit":"090","prefab_roots":matches,
        "source_path_id":struct.unpack_from("<I",before.data,sr+4)[0],"donor_path_id":struct.unpack_from("<I",before.data,dr+4)[0],
        "container_preload_and_root":"passed","manifest_dependency_remap":"passed","live_game_unchanged":True,"live_appearance":"pending"}
output.write_text(json.dumps(result,indent=2),"utf-8");print(json.dumps(result))
