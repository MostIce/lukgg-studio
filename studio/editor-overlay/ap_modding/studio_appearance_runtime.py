"""Keep an appearance's prefab and native animation/bake configuration together."""
from __future__ import annotations
import re
from pathlib import Path
from ap_modding.installer import original_path
from ap_modding.studio_tables import Tables,source_files

# Model/pose/view fields only. Unit IDs, combat skills, movement speed, weapons,
# behavior/FSM and statistics remain the original actor's configuration.
UNIT_FIELDS=('model','animatorConfig','animatorTimelinePreload','animBakeConfig','modelScale',
             'photoPose','photoExpr','colliderId','colliderParm','bloodBarNode','bloodBarPos',
             'fallowCamShift','swimmingFollowCamShift','focusCamShift','focusMountCamShift','CatchfollowCamShift')


def relative(prefab):
    prefix='Assets/ResourcesAssets/'
    if not prefab.startswith(prefix):raise ValueError('Appearance prefab is outside the character resources')
    return prefab[len(prefix):]


def plan_units(tables,choices):
    units=tables.rows('unit');headers,count,width,at=tables._layout('unit');names=headers[2]
    if count!=len(units)or 'id'not in names:raise ValueError('Unexpected unit table layout')
    plans=[]
    for choice in choices:
        source,target=relative(choice['source_prefab']),relative(choice['target_prefab'])
        sources=[i for i,r in enumerate(units)if source in r['model'].split(',')]
        donors=[i for i,r in enumerate(units)if target in r['model'].split(',')]
        row={'id':choice['id'],'source':source,'target':target,'direct':bool(sources and donors),'source_units':[units[i]['id']for i in sources]}
        if row['direct']:
            fields=[f for f in UNIT_FIELDS if f in names]
            snapshots={tuple(units[i][f]for f in fields)for i in donors}
            if len(snapshots)!=1:raise ValueError('Several incompatible runtime configurations use the target prefab')
            donor=min(donors,key=lambda i:units[i]['id']);row.update(donor_unit=units[donor]['id'],donor_index=donor,source_indices=sources,fields=fields)
        else:row['note']='No exact unit row; this appearance retains the prefab alias route'
        plans.append(row)
    return plans


def limitations(plans):
    """User-facing lines for replacements without exact unit rows (the older prefab-alias route)."""
    return [f"Limited replacement {p['id']}: the game has no exact unit row for {p['source']} or {p['target']}, "
            "so only the prefab is aliased. Height, face animation and hair/clothing physics may not match "
            "the donor; treat it as unsupported until checked in game."
            for p in plans if not p['direct']]


def load_plan(install,choices):
    table,pool=source_files(install)
    tables=Tables(original_path(install,table),original_path(install,pool))
    return table,tables,plan_units(tables,choices)


def bindings(loader,choices):
    key=tuple((c['id'],c['source_prefab'],c['target_prefab'])for c in choices)
    cached=getattr(loader,'_studio_runtime_plan',None)
    if cached is None or cached[0]!=key:
        value=load_plan(loader.install,choices);loader._studio_runtime_plan=(key,value)
    return loader._studio_runtime_plan[1]


def patch_units(tables,plans):
    """Copy fixed-width cells from the original snapshot; swaps cannot cascade."""
    headers,count,width,at=tables._layout('unit');names=headers[2];original=bytes(tables.data);data=bytearray(original);touched={}
    for plan in plans:
        if not plan['direct']:continue
        for source in plan['source_indices']:
            for field in plan['fields']:
                if field not in UNIT_FIELDS:raise ValueError('A runtime patch requested a gameplay field')
                column=names.index(field);pos=at+source*width+column*4;donor=at+plan['donor_index']*width+column*4
                value=original[donor:donor+4]
                if pos in touched and touched[pos]!=value:raise ValueError('Two replacements change the same unit slot')
                data[pos:pos+4]=value;touched[pos]=value
    return bytes(data)


def stage(patch,choices):
    from ap_modding.mmap_container import _read_key_blob,xor_mmap_in_place,decode_mmap_bytes
    table,tables,plans=load_plan(patch.install,choices);plain=patch_units(tables,plans)
    if plain==tables.data:return plans
    raw=original_path(patch.install,table).read_bytes();start,key=_read_key_blob(raw);encrypted=bytearray(plain)
    xor_mmap_in_place(encrypted,start,key)
    if decode_mmap_bytes(bytes(encrypted)).data!=plain:raise ValueError('Runtime table encryption did not round-trip')
    manifests=patch.install.manifests('raw-streaming')
    if not manifests:raise ValueError('The runtime table manifest is missing')
    patch.splice(manifests[-1],table,{0:bytes(encrypted)},owner='appearance runtime')
    patch.notes.append('Replacement prefab, animation/bake, model scale and view/collision fields use the same native appearance.')
    return plans


def ui_pairs(loader,choices,tables,plans,owners=False):
    """The original hero's UI timelines also contain face/pose animation tracks.
    owners=True: (slot, source, target) triples in choice order, so a caller can decide which
    replaced slot keeps a timeline folder shared by several slots."""
    clothes=tables.rows('hero_clothing');units=tables.rows('unit');pairs=[];triples=[]
    for choice,plan in zip(choices,plans):
        if not plan['direct']:continue
        source_folders={r['uiperform']for r in clothes if r.get('unitId')in plan['source_units']and r.get('uiperform')}
        if not source_folders:continue
        target_clothes=[r for r in clothes if r.get('unitId')==plan['donor_unit']and r.get('uiperform')]
        candidates=[r['uiperform']for r in target_clothes]
        cid=choice.get('target_id',choice['id']);match=re.search(r'_p\d+$',Path(choice['target_prefab']).stem);suffix=match[0]if match else''
        candidates.extend(['Timeline/UI/Hero/'+cid+suffix,'Timeline/UI/Hero/'+cid])
        target_paths=[];target_folder=None
        for folder in dict.fromkeys(candidates):
            prefix='Assets/ResourcesAssets/'+folder+'/'
            paths=loader.catalog.search(prefix+'%',300)
            if paths:target_paths=paths;target_folder=prefix;break
        if not target_folder:continue
        targets={p[len(target_folder):].casefold():p for p in target_paths}
        for folder in source_folders:
            prefix='Assets/ResourcesAssets/'+folder+'/'
            if prefix==target_folder:continue
            for source in loader.catalog.search(prefix+'%',300):
                target=targets.get(source[len(prefix):].casefold())
                if target:
                    pairs.append((source,target))
                    triples.append((choice['id']+'/'+Path(choice['source_prefab']).stem,source,target))
    if owners:  # slots in choice (precedence) order; each slot's pairs sorted as before 1.5
        rank={}
        for owner,_,_ in triples:rank.setdefault(owner,len(rank))
        return sorted(set(triples),key=lambda t:(rank[t[0]],t[1],t[2]))
    return sorted(set(pairs))
