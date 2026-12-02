"""Complete visual replacements with verified ownership, rigs and dependencies."""
from __future__ import annotations
import copy
import json
import re
import struct
from pathlib import Path
import numpy as np
from ap_modding import library
from ap_modding.assets import AssetLoader
from ap_modding.catalog import current_manifest
from ap_modding.installer import original_path
from ap_modding.studio_cache import baseline
from ap_modding.yoo_manifest import Manifest


def _prefab(loader, path):
    root_name = Path(path).stem
    for obj in loader.objects_at(path, "MonoBehaviour"):
        t = obj.tree()
        data = t.get("data", {})
        parts = data.get("part", {}).get("avatarPartMap", {}).get("m_entries", [])
        owner = loader.resolve(obj, t.get("m_GameObject", {"m_FileID": 0, "m_PathID": 0}))
        if not parts or owner is None or owner.tree().get("m_Name") != root_name:
            continue
        cloth = [p["partName"][2:] for p in parts if re.fullmatch(r"1_\d{2}_cloth_\d{3}", p.get("partName", ""))]
        if len(cloth) == 1:
            return {"path": path, "skin": cloth[0], "ref": loader.owner_of(path)}
    return None


def bundle_index(manifest, ref):
    pack = manifest.pack_index(Path(ref.pack).stem)
    rows = [(rec - manifest.bundles.offset) // manifest.bundles.record
            for off, size, rec in manifest.bundles_in_pack(pack) if off == ref.offset and size == ref.size]
    if len(rows) != 1:
        raise ValueError("Prefab bundle does not match the current manifest")
    return rows[0]


def asset_record(manifest, bundle_id, path_ids=None):
    # Each offered prefab must have an unambiguous main-asset record.
    pos = 4
    for _ in range(1):
        n = struct.unpack_from("<H", manifest.data, pos)[0]; pos += 2 + n
    pos += 11
    for _ in range(4):
        n = struct.unpack_from("<H", manifest.data, pos)[0]; pos += 2 + n
    count = struct.unpack_from("<i", manifest.data, pos)[0]
    start = pos + 4
    bundles=np.ndarray((count,),dtype='<u4',buffer=manifest.data,offset=start,strides=(24,))
    indices=np.flatnonzero(bundles==bundle_id)
    if path_ids is not None:
        ids=np.ndarray((count,),dtype='<u4',buffer=manifest.data,offset=start+4,strides=(24,))
        indices=indices[np.isin(ids[indices],list(path_ids))]
    records=[start+int(i)*24 for i in indices]
    if len(records) != 1:
        raise ValueError("Prefab does not have one unambiguous main-asset record")
    return records[0]


def asset_path_ids(loader,path):
    pool=getattr(loader,'_studio_path_pool',None)
    if pool is None:
        from ap_modding.studio_tables import current_file
        from ap_modding.mmap_container import open_mmap
        from ap_modding.english import StringPool
        decoded=open_mmap(current_file(loader.install,'raw-base','pool'))
        pool=StringPool(bytes(decoded.content),decoded.content_start);loader._studio_path_pool=pool
    want=path.encode('utf-8').lower()
    lengths=getattr(loader,'_studio_path_lengths',{})
    if len(want)not in lengths:
        values={}
        for i in np.flatnonzero(pool.lens==len(want)):
            values.setdefault(pool.raw(int(i)).lower(),set()).add(int(i))
        lengths[len(want)]=values;loader._studio_path_lengths=lengths
    ids=lengths[len(want)].get(want,set())
    if not ids:raise ValueError('Client path ID not found: '+path)
    return ids


def discover(install, log=print):
    from ap_modding.studio_roster import catalog as roster
    registry=roster(install,log=log)
    stamp = {'wardrobe_schema':6,'roster':registry['identity']}
    cache = library.REPO / "workspace/launcher/outfits.json"
    available = None
    try:
        stored = json.loads(cache.read_text("utf-8"))
        if stored["baseline"] == stamp:
            available = set(stored["variants"])
            invalid = stored["invalid"]
    except (OSError, ValueError, KeyError):
        available = None
    if available is None:
        available, invalid = set(), {}
        loader = AssetLoader(install, Path("workspace/catalog.sqlite"))
        try:
            manifest = Manifest.load(original_path(install, current_manifest(install)))
            for row in registry['models']:
                try:
                    ref = loader.owner_of(row['prefab'])
                    asset_record(manifest,bundle_index(manifest,ref),asset_path_ids(loader,row['prefab']))
                    available.add(row['variant'])
                except ValueError as error:
                    invalid[row['variant']] = str(error)
        finally:
            loader.catalog.db.close()
        from ap_modding.studio_roster import _atomic
        _atomic(cache, {"baseline":stamp,"variants":sorted(available),"invalid":invalid})
    return wardrobe_entries(registry, available, invalid)


def wardrobe_entries(registry, available, invalid):
    appearances = [row for row in registry['models'] if row['variant'] in available]
    unavailable = registry['unavailable'] + [
        {'id':row['id'],'name':row['name'],'prefab':row['prefab'],'reason':invalid[row['variant']]}
        for row in registry['models'] if row['variant'] in invalid
    ]
    options = []
    for source in appearances:
        source['replacement_targets']=[target['variant']for target in appearances if compatible(source,target)]
        for target in appearances:
            if source['id']!=target['id'] or source['body']!=target['body'] or source['prefab']==target['prefab']:continue
            options.append(choice_for(source,target))
    return {"options": options, "appearances": appearances, "unavailable": unavailable}


def compatible(source,target):
    if source['prefab']==target['prefab']:return False
    if source['id']==target['id']:return source['body']==target['body']
    from ap_modding.studio_roster import RIG_ANCHORS
    return (source.get('animated')and target.get('animated')
            and source.get('animation_kind')==target.get('animation_kind')
            and source.get('entity_template')==target.get('entity_template')
            and all(source.get('rig_paths',{}).get(name)and
                    source['rig_paths'][name]==target.get('rig_paths',{}).get(name)for name in RIG_ANCHORS))


def choice_for(source,target):
    return {'id':source['id'],'name':source['name'],'target_id':target['id'],'target_character':target['name'],
            'mode':'outfit'if source['id']==target['id']else'character',
            'source_prefab':source['prefab'],'target_prefab':target['prefab'],
            'source_skin':source['skin'],'target_skin':target['skin'],'source_variant':source['variant'],'target_variant':target['variant'],
            'source_name':source['outfit_name'],'target_name':target['outfit_name'],'category':target['category'],'kind':target['kind'],
            'source_part_asset':source['part_assets'][source['skin']],'target_part_asset':target['part_assets'][target['skin']]}


def resolve_choice(found,choice):
    fields=('id','source_prefab','target_prefab','source_skin','target_skin')
    if choice.get('mode')!='character':
        return next((o for o in found['options']if all(o.get(k)==choice.get(k)for k in fields)),None)
    source=next((r for r in found['appearances']if(r['id'],r['prefab'],r['skin'])==
                 (choice.get('id'),choice.get('source_prefab'),choice.get('source_skin'))),None)
    target=next((r for r in found['appearances']if(r['id'],r['prefab'],r['skin'])==
                 (choice.get('target_id'),choice.get('target_prefab'),choice.get('target_skin'))),None)
    if not source or not target or source['id']==target['id']or not compatible(source,target):return None
    return choice_for(source,target)


def _working_tree(obj,trees):
    """The object's tree including this pass's earlier changes. UnityPy's read_typetree()
    re-reads the original bytes, so a second alias into the same bundle (two slots sharing a
    donor) would otherwise drop the first."""
    if trees is None:return obj.tree()
    key=(id(obj.sfile),obj.reader.path_id)
    if key not in trees:trees[key]=obj.tree()
    return trees[key]


def _timeline_parts(loader,obj,values):
    """For a Unity Timeline asset address: (the TimelineAsset entry, its recorded AnimationClip
    sub-asset entries), or None if the entries are anything else. A .playable holds exactly one
    UnityEngine.Timeline.TimelineAsset (a MonoBehaviour) and the clips its own tracks recorded."""
    timeline,clips=[],[]
    for value in values:
        res=loader.resolve(obj,value['asset'])
        if res.type=='AnimationClip':clips.append(value);continue
        if res.type!='MonoBehaviour':return None
        script=loader.resolve(res,res.tree().get('m_Script',{}))
        info=script.tree() if script is not None and script.type=='MonoScript' else {}
        if (info.get('m_Namespace'),info.get('m_ClassName'))!=('UnityEngine.Timeline','TimelineAsset'):return None
        timeline.append(value)
    return (timeline[0],clips) if len(timeline)==1 else None


def _alias_asset(loader,manifest,source,target,refs,remaps,trees=None,notes=None):
    src,dst=loader.owner_of(source),loader.owner_of(target)
    sr=asset_record(manifest,bundle_index(manifest,src),asset_path_ids(loader,source))
    dr=asset_record(manifest,bundle_index(manifest,dst),asset_path_ids(loader,target))
    sources=[(obj,key,value) for obj in loader.objects_at(source,"AssetBundle")
             for key,value in obj.tree()["m_Container"] if key.casefold()==source.casefold()]
    keys={key for _,key,_ in sources}
    if len(keys)!=1:raise ValueError("Asset has no unambiguous lookup name: "+source)
    source_types=sorted(loader.resolve(obj,value["asset"]).type for obj,_,value in sources)

    def source_timeline():
        """alpha.3: a UI timeline is loaded by its address as one TimelineAsset whose tracks reference
        the clips recorded into that same timeline; two characters rarely record the same number
        (Luruka 108002's timeline_UIDToE has 2, Lan Xiangzi 101014's has 1). Only consulted when the
        strict type check fails, so every pair that matched before is aliased exactly as before."""
        if not source.casefold().endswith('.playable'):return None
        groups={}
        for obj,_,value in sources:groups.setdefault(id(obj),(obj,[]))[1].append(value)
        if len(groups)!=1:return None
        obj0,values=next(iter(groups.values()))
        try:return _timeline_parts(loader,obj0,values)
        except Exception:return None  # an unreadable script is not a verified timeline
    found=False
    for obj in loader.objects_at(target,"AssetBundle"):
        tree=_working_tree(obj,trees);container=tree["m_Container"]
        # the donor group as it is before this alias rewrites anything in the same container
        group=[copy.deepcopy(value) for key,value in container if key.casefold()==target.casefold()]
        if not group:continue
        whole=False
        donors=[value for value in group if loader.resolve(obj,value['asset']).type in source_types]
        if sorted(loader.resolve(obj,value["asset"]).type for value in donors)!=source_types:
            original=source_timeline()
            try:donor_timeline=_timeline_parts(loader,obj,group) if original else None
            except Exception:donor_timeline=None
            if not (original and donor_timeline):
                got=sorted(loader.resolve(obj,value["asset"]).type for value in group)
                raise ValueError(f"Outfit asset types do not match: {source} has {source_types}, the donor {target} has {got}")
            # the donor timeline whole: its TimelineAsset and its own clips, in container order
            donors,whole=group,True
            if notes is not None:
                notes.append(f"{Path(source).name}: the donor timeline is used whole "
                             f"({len(donor_timeline[1])} recorded clips; the original has {len(original[1])})")
        # PNG bundles contain both a Sprite and Texture2D under the same path.
        # Both aliases are needed for the game's typed LoadAsset calls.
        existing=[i for i,(key,_)in enumerate(container)if key.casefold()==source.casefold()]
        if existing and whole:
            if src!=dst:raise ValueError("An outfit alias already exists in the baseline")
            # same container: the source's group becomes the donor's complete group, in its place
            key=container[existing[0]][0];at=existing[0]
            for i in reversed(existing):del container[i]
            for offset,donor in enumerate(donors):container.insert(at+offset,(key,copy.deepcopy(donor)))
        elif existing:
            if src!=dst or len(existing)!=len(donors):raise ValueError("An outfit alias already exists in the baseline")
            by_type={loader.resolve(obj,value['asset']).type:value for value in donors}
            if len(by_type)!=len(donors):raise ValueError('Ambiguous typed assets share one replacement path')
            for i in existing:
                key,value=container[i];kind=loader.resolve(obj,value['asset']).type
                container[i]=(key,copy.deepcopy(by_type[kind]))
        else:
            for donor in donors:container.append((next(iter(keys)),copy.deepcopy(donor)))
        obj.reader.save_typetree(tree);refs.add(loader.ref_of(obj.sfile));found=True
    if not found:raise ValueError("Alternate asset has no loadable container entry: "+target)
    remaps.append((sr,dr))


def contribute(loader, choices, log=None, trees=None):
    """Add default-path aliases to donor bundles and collect their asset-record remaps.

    1.5: one replacement per outfit *slot* (character and replaced prefab), so several slots of
    one character can be replaced at once (studio_slots). Slots are processed in precedence
    order; character-wide artwork and UI timelines shared by several replaced slots follow the
    first slot that claims them, and the others keep only their own outfit.
    trees: objects already changed in this loader (a combined build's edits), keyed by
    (id(sfile), path_id); aliases start from those trees, not from the original bytes."""
    from ap_modding import studio_slots
    manifest = Manifest.load(original_path(loader.install, current_manifest(loader.install)))
    available = discover(loader.install)
    problems=studio_slots.choice_conflicts(choices)
    if problems:raise ValueError(' '.join(problems))
    refs, remaps, seen = set(), [], set()
    matches=[]
    for choice in choices:
        match=resolve_choice(available,choice)
        slot=studio_slots.slot_key(choice.get('id'),choice.get('source_prefab',''))
        if match is None or slot in seen:raise ValueError('Outfit replacement is unavailable, stale, or duplicated')
        seen.add(slot);matches.append(match)
    matches=studio_slots.precedence(available['appearances'],matches)
    key=lambda m:studio_slots.slot_key(m['id'],m['source_prefab'])
    from ap_modding import studio_appearance_runtime as runtime
    _,tables,runtime_plans=runtime.bindings(loader,matches)
    direct={(p['id'],p['source'])for p in runtime_plans if p['direct']}
    art_plans={key(m):ui_art_pairs(loader,m)for m in matches}
    sprite_originals={}
    for pairs in art_plans.values():
        for source,target in pairs:
            for path in(source,target):
                for obj in art_sprites(loader,path):sprite_originals[(id(obj.sfile),obj.reader.path_id)]=copy.deepcopy(obj.tree())
    trees=trees if trees is not None else {}
    claimed={}
    def claim(source,target,owner):
        """True for the first slot to use a shared source (a path, or an object written in
        place); a later slot with the same donor skips it, and one with a different donor keeps
        the first claim (reported)."""
        name=source if isinstance(source,str) else f'object {source[1]}'
        token=source.casefold() if isinstance(source,str) else source
        previous=claimed.get(token)
        if previous is None:claimed[token]=(owner,target);return True
        if previous[1].casefold()!=target.casefold()and log:
            log(f'  {owner}: shared character artwork {Path(name).name} follows {previous[0]}')
        return False
    def obj_key(obj):return (id(obj.sfile),obj.reader.path_id)
    by_slot={key(m):m for m in matches}
    def described(match,role,source,target,error):
        """alpha.3: say which replacement, outfit and asset role failed (the bare path did not)."""
        who=(f"{match.get('name',match['id'])} {match.get('source_name','')} ({Path(match['source_prefab']).stem}) → "
             f"{match.get('target_character',match.get('name',''))} {match.get('target_name','')} ({Path(match['target_prefab']).stem})")
        return ValueError(f"{who}: the {role} cannot be replaced: {error}. Source {source}; donor {target}.")
    for match in matches:
        if (match['id'],runtime.relative(match['source_prefab']))not in direct:
            _alias_asset(loader,manifest,match['source_prefab'],match['target_prefab'],refs,remaps,trees)
        for source,target in art_plans[key(match)]:
            if not claim(source,target,key(match)):continue
            a=art_texture(loader,source);b=art_texture(loader,target)
            if a is None and b is None:
                # in-place Sprite rebinding (replace_packed_art's own condition): two source paths
                # can resolve to one packed Sprite, which only the first slot may rewrite
                sprites,donors=art_sprites(loader,source),art_sprites(loader,target)
                if len(sprites)==1 and len(donors)==1 and sprites[0].sfile is donors[0].sfile:
                    if claim(obj_key(sprites[0]),target,key(match)):
                        replace_packed_art(loader,source,target,refs,sprite_originals)
                    continue
            if a is not None and b is not None and dimensions(a)!=dimensions(b):
                if claim(obj_key(a),target,key(match)):replace_art_frame(loader,a,b,source,target,refs)
            else:
                try:_alias_asset(loader,manifest,source,target,refs,remaps,trees)
                except ValueError as error:raise described(match,'character artwork',source,target,error) from error
    for owner,source,target in runtime.ui_pairs(loader,matches,tables,runtime_plans,owners=True):
        if claim(source,target,owner):
            notes=[]
            try:
                _alias_asset(loader,manifest,source,target,refs,remaps,trees,notes)
                for note in notes:
                    if log:log(f"  {owner}: {note}")
            except ValueError as error:raise described(by_slot.get(owner,matches[0]),'character UI timeline',source,target,error) from error
    return refs, remaps


def remap_manifest(data, pairs):
    original, result = bytes(data), bytearray(data)
    for source, donor in pairs:
        path_id = original[source + 4:source + 8]
        result[source:source+24] = original[donor:donor+24]
        result[source+4:source+8] = path_id
    return bytes(result)


def make_mod(install, cid, target_skin, destination,source_variant='',target_variant='',target_id=''):
    found=discover(install)
    defaults={r['id']:r['variant']for r in found['appearances']if r['kind']=='default'}
    source_variant=source_variant or defaults.get(cid,'')
    if target_id and target_id!=cid:
        source=next((r for r in found['appearances']if r['id']==cid and r['variant']==source_variant),None)
        matches=[r for r in found['appearances']if r['id']==target_id and r['skin']==target_skin and(not target_variant or r['variant']==target_variant)]
        target=matches[0]if len(matches)==1 else None
        item=choice_for(source,target)if source and target and compatible(source,target)else None
    else:
        item = next((o for o in found["options"] if o["id"] == cid and o["target_skin"] == target_skin
                     and o['source_variant']==source_variant and(not target_variant or o['target_variant']==target_variant)), None)
    if item is None:
        raise ValueError("No complete compatible alternate outfit was found")
    identity=('id','source_prefab','target_prefab','source_skin','target_skin')
    for existing in Path(destination).glob('*/mod.json'):
        try:previous=json.loads(existing.read_text('utf-8-sig'))
        except(OSError,ValueError):continue
        if any(all(swap.get(k)==item.get(k)for k in identity)for swap in previous.get('outfit_swaps',[])):
            return {'name':existing.parent.name,'folder':str(existing.parent.resolve()),'already_exists':True}
    name = re.sub(r"[^A-Za-z0-9_-]", "_", item["name"]) + "_outfit_" + item["source_skin"][-3:] + "_to_" + item["target_skin"][-3:]
    cross=item.get('mode')=='character'
    if cross:name=re.sub(r'[^A-Za-z0-9_-]','_',item['name']+'_as_'+item['target_character'])+'_'+item['source_skin'][-3:]+'_to_'+item['target_skin'][-3:]
    folder = Path(destination) / name
    if folder.exists():
        raise FileExistsError("This outfit replacement is already in your mod library")
    folder.mkdir(parents=True)
    mod = {"format": 4, "kind": "character-swap"if cross else"outfit-swap", "name": name, "parts": [item['source_part_asset']],
           "edits": [], "outfit_swaps": [item]}
    (folder / "mod.json").write_text(json.dumps(mod, indent=2), "utf-8")
    return {"name": name, "folder": str(folder.resolve())}


def ui_art_pairs(loader, choice):
    """Pair exact icon/portrait roles, including reverse swaps and other characters."""
    cid=choice['id'];target_id=choice.get('target_id',cid)
    def suffix(key):
        match=re.search(r'_p\d+$',Path(choice[key]).stem)
        return match[0]if match else''
    source_suffix,target_suffix=suffix('source_prefab'),suffix('target_prefab')
    paths={p.casefold():p for identity in {cid,target_id}for p in loader.catalog.search(f'%{identity}%',20000)
           if p.startswith(('Assets/Arts/UI/','Assets/ResourcesAssets/UI/'))}
    pairs=[]
    for source in sorted(paths.values()):
        # Preserve the complete role suffix: grade backgrounds/illustrations,
        # numbered favor portraits, pixel frames, gacha artwork and outfit icons.
        pattern=r'^(.*_)'+re.escape(cid+source_suffix)+r'((?:_[^/]*|\d{2})?\.png)$'
        match=re.fullmatch(pattern,source,re.IGNORECASE)
        if not match:continue
        if not source_suffix and match[2].lower().startswith('_p')and re.match(r'_p\d',match[2]):continue
        target=paths.get((match[1]+target_id+target_suffix+match[2]).casefold())
        if target is None and target_id!=cid:target=paths.get((match[1]+target_id+match[2]).casefold())
        if not target or target==source:continue
        art_texture(loader,source);art_texture(loader,target)
        pairs.append((source,target))
    return pairs


def dimensions(obj):
    tree=obj.tree();return tree['m_Width'],tree['m_Height']


def art_texture(loader,path):
    """A bundle may contain several UI images; follow this exact container entry."""
    direct=[];sprites=[]
    for bundle in loader.objects_at(path,'AssetBundle'):
        for key,value in bundle.tree().get('m_Container',[]):
            if key.casefold()!=path.casefold():continue
            obj=loader.resolve(bundle,value['asset'])
            if obj.type=='Texture2D':direct.append(obj)
            elif obj.type=='Sprite':sprites.append(obj)
    if not direct:
        for obj in sprites:
            ptr=obj.tree().get('m_RD',{}).get('texture',{})
            if ptr.get('m_PathID'):
                texture=loader.resolve(obj,ptr)
                if texture and texture.type=='Texture2D':direct.append(texture)
    unique={(id(o.sfile),o.reader.path_id):o for o in direct}
    if len(unique)==1:return next(iter(unique.values()))
    if len(sprites)==1 and not direct:
        ptr=sprites[0].tree().get('m_SpriteAtlas',{})
        if ptr.get('m_PathID')and loader.resolve(sprites[0],ptr).type=='SpriteAtlas':
            # Packed illustrations must swap their native Sprite/atlas binding,
            # rather than modifying a shared atlas texture used by other heroes.
            return None
    # Older single-image bundle layouts and lightweight test fixtures.
    fallback=loader.objects_at(path,'Texture2D')
    if not direct and len(fallback)==1:return fallback[0]
    raise ValueError('Outfit artwork has ambiguous texture data: '+path)


def art_sprites(loader,path):
    return [loader.resolve(bundle,value['asset'])for bundle in loader.objects_at(path,'AssetBundle')
            for key,value in bundle.tree().get('m_Container',[])if key.casefold()==path.casefold()
            and loader.resolve(bundle,value['asset']).type=='Sprite']


def replace_packed_art(loader,source,target,refs,originals):
    a,b=art_sprites(loader,source),art_sprites(loader,target)
    if len(a)!=1 or len(b)!=1 or a[0].sfile is not b[0].sfile:return False
    # Atlas.GetSprite(originalName) can bypass the asset container. Keep the
    # source Sprite identity/name, and give it the donor's native atlas data key,
    # geometry and binding. The shared atlas texture itself remains untouched.
    key=lambda obj:(id(obj.sfile),obj.reader.path_id)
    tree=copy.deepcopy(originals[key(b[0])]);tree['m_Name']=originals[key(a[0])]['m_Name']
    a[0].reader.save_typetree(tree);refs.add(loader.ref_of(a[0].sfile))
    return True


def fit_art(image,size):
    """Contain the full replacement image in the original UI frame without stretching."""
    from PIL import Image,ImageOps
    image=ImageOps.contain(image.convert('RGBA'),size,Image.Resampling.LANCZOS)
    canvas=Image.new('RGBA',size);offset=((size[0]-image.width)//2,(size[1]-image.height)//2)
    canvas.paste(image,offset);return canvas


def replace_art_frame(loader,source_obj,target_obj,source,target,refs):
    # Retain the source Sprite rectangle/anchors and asset address. Only its
    # backing texture changes when the two characters use different canvas sizes.
    from UnityPy.enums import TextureFormat
    size=dimensions(source_obj);texture=source_obj.read()
    texture.set_image(fit_art(target_obj.read().image,size),target_format=TextureFormat.RGBA32)
    texture.save();refs.add(loader.ref_of(source_obj.sfile))
    if dimensions(source_obj)!=size:raise ValueError('Artwork replacement changed its original UI frame')
    report=getattr(loader,'_studio_art_adjustments',[])
    report.append({'source':source,'target':target,'originalSize':list(size),'mode':'contain in original frame'})
    loader._studio_art_adjustments=report
