"""Named, ownership-linked character appearances from the current client tables."""
from __future__ import annotations
import json,os,re
from functools import lru_cache
from collections import Counter,defaultdict
from pathlib import Path
from ap_modding.assets import AssetLoader
from ap_modding.characters import PART_ROOT,supports_body_type
from ap_modding.studio_tables import Tables,source_files,translations_file,read_translation

SCHEMA=9  # 9 (Batch D): variants with gameplay battle data are alternate outfits
REPO=Path(__file__).resolve().parents[2]
PREFAB=re.compile(r'pre_1_(\d{2})_(1\d{5})(?:_[a-zA-Z0-9]+)*\.prefab$')
KINDS={'default':'Default','alternate':'Alternate outfit','dorm':'Pajamas','dorm-special':'Named pajamas','special':'Special variant'}
RIG_ANCHORS=('Hips','Neck','LeftArm','RightArm','LeftHand','RightHand','LeftUpLeg','RightUpLeg')


def _stamp(path):
    path=Path(path)
    if not path.is_file():return None
    st=path.stat()
    return [str(path.resolve()),st.st_size,st.st_mtime_ns]


def _atomic(path,value):
    path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.'+str(os.getpid())+'.writing')
    tmp.write_text(json.dumps(value,indent=2,ensure_ascii=False),'utf-8');os.replace(tmp,path)


def appearance(loader,path):
    """Resolve the exact prefab's avatar parts, without animation-folder guesses."""
    root=Path(path).stem
    for obj in loader.objects_at(path,'MonoBehaviour'):
        tree=obj.tree();data=tree.get('data',{})
        entries=data.get('part',{}).get('avatarPartMap',{}).get('m_entries',[])
        go=loader.resolve(obj,tree.get('m_GameObject',{'m_FileID':0,'m_PathID':0}))
        if not entries or go is None or go.tree().get('m_Name')!=root:continue
        parts=sorted({p['partName'][2:] for p in entries if re.fullmatch(r'1_\d{2}_[a-z]+_\d{3}',p.get('partName','')) and '_shadowproxy_' not in p['partName']})
        cloth=[p for p in parts if '_cloth_'in p]
        if len(cloth)!=1:raise ValueError('Prefab has no unique outfit part')
        from ap_modding.library import _part_paths
        missing=[];counts={};assets={};rig_paths={}
        for part in parts:
            try:
                found=_part_paths(loader.catalog,[part])
                if not found:raise KeyError(part)
                asset=found[0];assets[part]=asset
                objects=loader.objects_at(asset,'MonoBehaviour')
                meshes=[md for o in objects for md in o.tree().get('meshDatas',[])]
                count=sum(md.get('mesh',{}).get('m_PathID',0)!=0 for md in meshes)
                if part==cloth[0]:
                    from ap_modding.modbuild import ModBuilder
                    for md in meshes:
                        bones=md.get('bones',[])
                        found={b['boneName']:ModBuilder.bone_path(bones,b['boneHash'])for b in bones if b['boneName']in RIG_ANCHORS}
                        if len(found)>len(rig_paths):rig_paths=found
            except KeyError:count=0
            counts[part]=count
            if not count and part.rsplit('_',1)[-1]!='000':missing.append(part)
        if not counts.get(cloth[0]):raise ValueError('The client has no outfit mesh for this prefab')
        if missing:raise ValueError('Incomplete avatar parts: '+', '.join(missing))
        match=PREFAB.fullmatch(Path(path).name)
        if match is None:raise ValueError('Unsupported character prefab name')
        animator=loader.resolve(obj,data.get('animator',{'m_FileID':0,'m_PathID':0}))
        animation_kind='';animated=False
        if animator:
            settings=animator.tree()
            if animator.type=='Animator':animation_kind='Unity Animator';animated=True
            elif animator.type=='MonoBehaviour'and {'m_RootMotionController','m_DefaultAnimatorController','m_Speed'}<=settings.keys():
                animation_kind='Client Animator '+str(settings.get('m_Script',{}).get('m_PathID'));animated=True
        return {'prefab':path,'skin':cloth[0],'parts':parts,'part_assets':assets,'model_id':match[2],'body':match[1],
                'editable':supports_body_type(match[1]),'entityFields':sorted(data),'rig_paths':rig_paths,
                'animated':animated,'animation_kind':animation_kind,
                'entity_template':{key:data.get(key)for key in ('entityType','raceType','layerIndex','isSync')}}
    raise ValueError('Prefab has no matching avatar root')


def _model_path(unit,catalog):
    for relative in str(unit.get('model','')).split(','):
        if not relative or relative.endswith('_instance.prefab'):continue
        path='Assets/ResourcesAssets/'+relative
        if not PREFAB.fullmatch(Path(path).name):continue
        try:catalog.by_path(path);return path
        except KeyError:continue
    return None


def build(install,loader,tables,log=print):
    heroes=tables.rows('hero');clothes=tables.rows('hero_clothing');dorm=tables.rows('home_dorm_scene')
    unit={r['id']:r for r in tables.rows('unit')};interim=tables.rows('hero_interim')
    names={};owners={};base={};proposals=[]
    for row in heroes:
        if row['isUsable'] and 100000<=row['id']<199999:
            cid=str(row['id']);label=tables.text('hero',row['name']).strip()
            if not label or label.isdecimal():label=row.get('englishName','').replace('\n',' ').title()
            if cid in ('199001','199002'):label='Starborn ('+('Female'if cid=='199001'else'Male')+')'
            names[cid]=label or cid
            base[cid]=_model_path(unit.get(row['unitId'],{}),loader.catalog)
    # Some client collaboration characters are in trial/dorm configs but not hero.
    trial_names=defaultdict(Counter)
    for row in interim:
        label=tables.text('hero_interim',row.get('name')).strip()
        if label and not label.isdecimal():trial_names[str(row['heroId'])][label]+=1
    for row in dorm:
        cid=str(row['heroId'])
        if cid not in names and trial_names[cid]:names[cid]=trial_names[cid].most_common(1)[0][0]
        if cid in names and not base.get(cid):base[cid]=_model_path(unit.get(row['heroSpawnerId'],{}),loader.catalog)
    def offer(cid,path,kind,title='',**meta):
        if cid in names and path:proposals.append({'id':cid,'name':names[cid],'prefab':path,'kind':kind,'outfit_name':title,**meta})
    for cid,path in base.items():offer(cid,path,'default')
    for row in clothes:
        cid=str(row['hero']);path=_model_path(unit.get(row['unitId'],{}),loader.catalog)
        if cid not in names:continue
        offer(cid,path,'default'if path==base.get(cid)else'alternate',tables.text('hero_clothing',row.get('name')),
            clothing_id=row['clothingid'],description=tables.text('hero_clothing',row.get('funcDesc')),
            icon=row.get('icon',''),illustration=row.get('illustration',''))
    pajamas,pajama_label=pajama_titles(tables)
    for row in dorm:
        cid=str(row['heroId'])
        offer(cid,_model_path(unit.get(row['heroDefaultPajamaSpawnerId'],{}),loader.catalog),'dorm',pajama_label,
              title_source='client category')
        room=tables.text('home_dorm_scene',row.get('exclusivename'))
        for text in row['heroPajamaSpawnerId'].split('|'):
            if text.isdecimal() and int(text)!=row['heroSpawnerId']:
                item=pajamas.get(cid,{})
                offer(cid,_model_path(unit.get(int(text),{}),loader.catalog),'dorm-special',item.get('name',''),
                      dorm_room=room,pajama_item=item.get('id'),title_source='common_item'if item else'descriptive label')
    # Player clothing items have their own client table instead of hero_clothing.
    for row in tables.rows('clothing_item'):
        for suffix,cid in (('F','199001'),('M','199002')):
            avatar=row.get('clothingAvatar'+suffix,'')
            if not avatar:continue
            path='Assets/ResourcesAssets/Character/Prefab/'+avatar+'.prefab'
            try:loader.catalog.by_path(path)
            except KeyError:continue
            offer(cid,path,'default'if path==base.get(cid)else'alternate',tables.text('clothing_item',row.get('name'+suffix)),clothing_item_id=row['id'])
    # Client variants that have no wardrobe row still belong to their exact model ID.
    for proposal in proposals:
        match=PREFAB.fullmatch(Path(proposal['prefab']).name)
        if match:owners[match[2]]=proposal['id']
    # The old library's Chiyo model alias is verified by matching all avatar parts below.
    chiyo=base.get('104001')
    if chiyo:
        try:
            default_parts=appearance(loader,chiyo)['parts']
            for path in loader.catalog.search('Assets/ResourcesAssets/Character/Prefab/pre_1_%_198004.prefab',20):
                if appearance(loader,path)['parts']==default_parts:owners['198004']='104001'
        except (KeyError,ValueError):pass
    for model,cid in list(owners.items()):
        for path in loader.catalog.search(f'Assets/ResourcesAssets/Character/Prefab/pre_1_%_{model}%.prefab',100):
            match=PREFAB.fullmatch(Path(path).name)
            if match and match[2]==model:offer(cid,path,'special')
    # A model variant with no wardrobe row is still a gameplay outfit when the client gives it
    # the data every wardrobe outfit has and no pajama has: a battle formation row and a
    # playable world configuration, and no dorm/world spawner (the wardrobe alternates have
    # none either). Chiyo 012 and Shalle 090 (Batch D): the client ships no hero or wardrobe
    # row for Chiyo at all, and both have an unused second battle-info row of their own.
    formation={r.get('unitID')for r in tables.rows('formation')}
    spawned={r.get('resourceId')for r in tables.rows('world_spawner')}
    used_battle={r.get('battleInfo')for r in clothes}
    spare_battle={str(r['id'])[:6]for r in tables.rows('hero_battle_info')
                  if r['id']not in used_battle and len(str(r['id']))==8 and str(r['id']).endswith('01')}
    by_model=defaultdict(list)
    for uid,row in unit.items():
        for relative in str(row.get('model','')).split(','):
            if relative and not relative.endswith('_instance.prefab'):by_model['Assets/ResourcesAssets/'+relative].append(uid)
    for proposal in proposals:
        if proposal['kind']!='special' or proposal['id']not in spare_battle:continue
        hits=by_model.get(proposal['prefab'],[])
        if hits and all(uid in formation and uid not in spawned
                        and 'PlayableConfig/World' in str(unit[uid].get('animatorConfig',''))for uid in hits):
            proposal.update(kind='alternate',title_source='client battle data (no wardrobe row)',
                            classification_units=hits)
    merged={}
    for row in proposals:
        key=(row['id'],row['prefab'])
        if key not in merged:merged[key]=row
        else:
            current=merged[key]
            if row['outfit_name']:current.update({k:v for k,v in row.items()if v not in ('',None)})
    models=[];unavailable=[];seen={}
    for index,row in enumerate(merged.values()):
        try:
            parsed=appearance(loader,row['prefab'])
            if row['kind']=='special' and row['prefab']==base.get(row['id']):continue
            identity=(row['id'],tuple(parsed['parts']))
            if identity in seen:
                existing=seen[identity]
                existing.setdefault('equivalent_prefabs',[]).append(row['prefab']);continue
            row={**row,**parsed,'category':KINDS[row['kind']]}
            row['variant']=Path(row['prefab']).stem
            actual=bool(row['outfit_name'])
            row['name_source']=row.get('title_source','client text'if actual else'descriptive label')
            row['outfit_name']=row['outfit_name']or{'default':'Default outfit','dorm':'Standard pajamas','dorm-special':'Special pajamas','alternate':'Alternate outfit','special':'Additional model variant'}[row['kind']]
            row['display_name']=row['name']+' · '+row['outfit_name']+' · '+row['skin'][-3:]
            seen[identity]=row;models.append(row)
        except (KeyError,ValueError)as e:unavailable.append({'id':row['id'],'name':row['name'],'prefab':row['prefab'],'reason':str(e)})
    defaults={r['id']:r for r in models if r['kind']=='default'}
    # Chiyo can be absent from hero; its base comes from the verified root prefab.
    for cid in names:
        if cid in defaults:continue
        hits=[r for r in models if r['id']==cid]
        candidate=next((r for r in hits if re.fullmatch(r'pre_1_\d{2}_'+cid,r['variant'])),None)
        if candidate:candidate.update(kind='default',category=KINDS['default']);defaults[cid]=candidate
    for row in models:row['default_prefab']=defaults.get(row['id'],{}).get('prefab')
    log(f"Character catalog: {len({r['id']for r in models})} characters, {len(models)} verified appearances.")
    return {'schema':SCHEMA,'names':names,'models':models,'unavailable':unavailable}


def pajama_titles(tables):
    """Costume item titles, distinct from the similarly linked room names."""
    result={};labels=[]
    for row in tables.rows('common_item'):
        match=re.fullmatch(r'UI/Icon/Item/tex_icon_item_pajamas_(\d{6})\.png',row.get('icon',''))
        if not match:continue
        title=tables.text('common_item',row.get('name')).strip()
        if not title or title.isdecimal():continue
        if match[1]in result:raise ValueError('Several pajama items belong to the same character; inspect the client link')
        result[match[1]]={'id':row['id'],'name':title}
        label=tables.text('common_item',row.get('tag')).strip()
        if label and not label.isdecimal():labels.append(label)
    return result,Counter(labels).most_common(1)[0][0]if labels else'Pajamas'


@lru_cache(maxsize=2)
def _translation(path, stamp):
    return read_translation(path)


def localized(roster):
    path = translations_file()
    labels = _translation(path, tuple(_stamp(path) or ()))
    def translate(row):
        result = dict(row)
        for field in ('name', 'outfit_name', 'description', 'dorm_room'):
            if field in result:
                result[field] = labels.get(result[field], result[field])
        if 'display_name' in result:
            result['display_name'] = result['name']+' · '+result['outfit_name']+' · '+result['skin'][-3:]
        return result
    return {**roster, 'names': {cid: labels.get(name, name) for cid, name in roster['names'].items()},
            'models': [translate(row) for row in roster['models']],
            'unavailable': [translate(row) for row in roster['unavailable']]}


def catalog(install,loader=None,force=False,log=print):
    from ap_modding.catalog import Catalog,current_manifest
    from ap_modding.studio_source import library_original, digest
    table,pool=source_files(install)
    original_table=library_original(install,table)
    original_pool=library_original(install,pool)
    original_manifest=library_original(install,current_manifest(install))
    db=REPO/'workspace/catalog.sqlite'
    with Catalog(db) as reader:
        available = [row[0] for row in reader.db.execute("SELECT name FROM pack ORDER BY name")]
    key={'schema':SCHEMA,'root':os.path.normcase(str(install.root.resolve())),
         'game':digest(original_manifest),'metadata':digest(install.metadata_path),
         'tables':digest(original_table),'pool':digest(original_pool),'packs':available}
    cache=REPO/'workspace/launcher/roster.json'
    if not force:
        try:
            saved=json.loads(cache.read_text('utf-8'))
            if saved['identity']==key:return localized(saved)
        except (OSError,ValueError,KeyError):pass
    tables=Tables(original_table,original_pool,translation=False)
    if loader is None:
        loader=AssetLoader(install,db)
        try:
            result=build(install,loader,tables,log)
        finally:
            loader.catalog.db.close()
    else:
        result=build(install,loader,tables,log)
    result['identity']=key
    _atomic(cache,result)
    return localized(result)


def library_entry(row,root=None):
    """Keep existing project/reference names while correcting visible labels."""
    from ap_modding.library import Entry,LIBRARY
    root=Path(root or LIBRARY);cid=row['id'];skin=row['skin']
    entry=Entry(cid,row['name'],row['body'],[skin],[p for p in row['parts']if p!=skin],row['editable'])
    folders=[p for p in root.iterdir()if p.is_dir() and (p.name==cid or p.name.endswith('('+cid+')'))]if root.is_dir()else[]
    if not folders and row['model_id']!=cid:
        folders=[p for p in root.iterdir()if p.is_dir()and(p.name==row['model_id']or p.name.endswith('('+row['model_id']+')'))]if root.is_dir()else[]
    if folders:
        folder=sorted(folders)[0];entry.folder_name=folder.name
        references=sorted(folder.glob('*_'+skin+'.blend'))
        if references:entry.slug_name=references[0].name[:-len('_'+skin+'.blend')]
    entry.models={skin:row}
    return entry


def find(install,cid,skin,variant='',loader=None):
    matches=[r for r in catalog(install,loader)['models']if r['id']==str(cid)and r['skin']==skin and(not variant or r['variant']==variant)]
    if len(matches)!=1:raise ValueError('Choose a unique character appearance from Workshop')
    return matches[0]


def prepare_height_model(install,row,loader=None):
    """Measure previously unlisted appearances lazily, without rewriting source data."""
    from ap_modding.character_height import height_catalog
    if any(r['id']==row['model_id']and r['skin']==row['skin']for r in height_catalog()['models']):return
    from ap_modding.proportions import original_model,model_bounds,normalized_proportions
    from ap_modding.studio_cache import baseline
    loader=loader or AssetLoader(install,REPO/'workspace/catalog.sqlite')
    paths=list(row['part_assets'].values())
    lo,hi,_=model_bounds(original_model(loader,paths),normalized_proportions())
    record={'id':row['model_id'],'hero_id':row['id'],'name':row['name'],'body':row['body'],'skin':row['skin'],
            'height':float(hi[1]-lo[1]),'floor':float(lo[1]),'folder':library_entry(row).folder,'prefab':row['prefab'],
            'animation_ids':list(dict.fromkeys([row['id'],row['model_id']]))}
    if not .5<record['height']<4:raise ValueError('The outfit has an unexpected measured height')
    path=REPO/'workspace/launcher/height-models.json';stamp=baseline(install)
    try:saved=json.loads(path.read_text('utf-8'))
    except(OSError,ValueError):saved={}
    if saved.get('game')!=stamp:saved={'game':stamp,'models':[]}
    saved['models']=[r for r in saved['models']if(r['id'],r['skin'])!=(record['id'],record['skin'])]+[record]
    _atomic(path,saved);height_catalog.cache_clear()
