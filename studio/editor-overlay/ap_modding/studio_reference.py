"""Lazy per-outfit preparation, refreshed when the game's baseline changes."""
import json
from pathlib import Path
from ap_modding import launcher_api, library
from ap_modding.assets import AssetLoader
from ap_modding.selection import DEFAULT_CATALOG
from ap_modding.studio_cache import baseline


def prepare(install, cid, skin, log=print, variant=''):
    from ap_modding.studio_roster import find,library_entry
    model=find(install,cid,skin,variant)
    listed = next((c for c in launcher_api.characters(install)["characters"]
                   if (c["id"], c["skin"],c.get('variant')) == (cid,skin,model['variant'])), None)
    if listed is None:
        raise ValueError("This character/outfit is not supported by the morph editor")
    blend = Path(listed["file"])
    stamp_file = blend.with_suffix(".studio-source.json")
    expected = {'game':baseline(install),'parts':model['parts'],'prefab':model['prefab'],'editable':model['editable']}
    try:
        previous = json.loads(stamp_file.read_text("utf-8"))
    except (OSError, ValueError):
        previous = None
    if not blend.exists() or previous != expected:
        loader = AssetLoader(install, DEFAULT_CATALOG)
        entry=library_entry(model)
        log(f"Preparing {entry.name}, outfit {skin.rsplit('_', 1)[-1]}, from your game ...")
        library.prepare(loader, entry, force=blend.exists(), log=log)
        if not blend.exists():
            raise ValueError("This outfit does not contain an editable model")
        if baseline(install) != expected['game']:
            raise RuntimeError("Game resources changed while preparing the outfit. Try again after the update finishes.")
        stamp_file.write_text(json.dumps(expected, indent=2), "utf-8")
    else:
        log("Using the already prepared outfit.")
        if model['editable']:  # outfits prepared before Studio generated the preview weights locally
            from ap_modding import preview_bindings
            try:
                if preview_bindings.needs(blend, expected['game']):
                    added = preview_bindings.ensure_for_outfit(AssetLoader(install, DEFAULT_CATALOG), blend, expected['game'])
                    log(f"Read the proportion preview's original weights from your game ({added} meshes).")
            except Exception as error:  # the preview then leaves those meshes unskinned; editing still works
                log(f"The proportion preview's original weights could not be read: {error}")
    if model['editable']:
        from ap_modding.studio_roster import prepare_height_model
        prepare_height_model(install,model)
    return {"file": str(blend.resolve()), "id": cid, "skin": skin,'variant':model['variant'],'editable':model['editable']}
