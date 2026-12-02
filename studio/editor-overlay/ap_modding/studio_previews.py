"""Resumable original-outfit reference gallery, independent of editable projects."""
from __future__ import annotations
import gc,hashlib,json,os,re,shutil,subprocess,tempfile,time,uuid
from pathlib import Path
from PIL import Image
from contextlib import nullcontext
from ap_modding.studio_baseline import baseline
from ap_modding.studio_source import core_record, digest, library_original
from ap_modding.catalog import current_manifest
from ap_modding.yoo_manifest import Manifest
from ap_modding.workspace_lock import shared_text

REPO=Path(__file__).resolve().parents[2]
WORKSPACE=REPO/'workspace'


def atomic(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_name(path.name+'.'+str(os.getpid())+'.writing')
    try:
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf-8')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path,default=None):
    try:return json.loads(shared_text(path))
    except(OSError,ValueError):return default


def recipe():
    return {p.name:hashlib.sha256(p.read_bytes()).hexdigest()for p in
            [Path(__file__).with_name('preview_materials.py'),Path(__file__).with_name('export_gltf.py'),REPO/'blender/render_reference.py']}


def identity(install):
    game = baseline(install)
    game['manifest_sha256'] = digest(library_original(install, current_manifest(install)))
    return {'schema':1, 'game':game, 'recipe':recipe()}


def manifest(workspace=WORKSPACE):
    return read(Path(workspace)/'launcher/preview-gallery.json', {})


def preview_path(workspace, name):
    path = (workspace / name).resolve()
    if not path.is_relative_to(workspace):
        raise ValueError('Reference image leaves its workspace')
    return path


def image_entries(entries, workspace=WORKSPACE, *, verify=False, skip_unsafe=False):
    workspace = Path(workspace).resolve()
    valid = []
    for entry in entries.values():
        try:
            paths = {view:preview_path(workspace, entry[view]) for view in ('front', 'back')}
            if any(not path.is_file() or not path.stat().st_size for path in paths.values()):
                continue
            if verify and any(digest(path) != entry[view+'_sha256'] for view,path in paths.items()):
                continue
        except ValueError:
            if not skip_unsafe:
                raise
            continue
        except (OSError, KeyError, TypeError):
            continue
        valid.append({**entry, **{view:str(path) for view,path in paths.items()}})
    return valid


def pack_fingerprints(install):
    original = library_original(install, current_manifest(install))
    return Manifest.load(original).pack_fingerprints()


def cached_entries(install, source, rows, workspace):
    index = manifest(workspace)
    old = index.get('identity') or {}
    game = source['game']
    old_game = old.get('game') or {}
    if old.get('recipe') != source['recipe'] or any(
        old_game.get(key) != game[key] for key in ('root', 'metadata_sha256')
    ):
        return {}
    # 0.7 stored the effective manifest. The official core's recorded
    # localization/camera build carries the same reference geometry.
    same_manifest = old_game == game
    if not same_manifest and old_game.get('manifest') == game['manifest']:
        record = core_record(install, current_manifest(install)) or {}
        same_manifest = (record.get('role') == 'manifest' and record.get('originalSha') == game['manifest_sha256']
                         and record.get('builtSha') == old_game.get('manifest_sha256'))
    fingerprints = None
    by_variant = {row['variant']: row for row in rows}
    entries = {}
    for variant, item in index.get('entries', {}).items():
        row = by_variant.get(variant)
        if row is None or (item.get('id'), item.get('skin')) != (row['id'], row['skin']):
            continue
        if 'parts' in item and item['parts'] != list(row['part_assets'].values()):
            continue
        deps = item.get('packs')
        if not same_manifest:
            if not deps:
                continue
            if fingerprints is None:
                fingerprints = pack_fingerprints(install)
            if any(tuple(sig) != fingerprints.get(name) for name, sig in deps.items()):
                continue
        try:
            if image_entries({variant:item}, workspace, verify=True):
                entries[variant] = item
        except ValueError:
            # A stale or edited cache manifest must not hide other valid outfits.
            continue
    return entries


def checked_image(path):
    with Image.open(path)as im:
        if im.size!=(720,960)or im.mode!='RGBA':raise ValueError('Unexpected reference image format')
        bounds=im.getchannel('A').getbbox()
        if not bounds or bounds[0]<5 or bounds[1]<5 or bounds[2]>715 or bounds[3]>955:
            raise ValueError('Reference framing is empty or clipped')
        return {'bounds':bounds,'sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest()}


class ReferenceDeferred(Exception):
    """A foreground request is waiting for the current index scan."""


def prepare_all(install, log=print, workspace=WORKSPACE, state_file=None, only=None,
                resource_access=nullcontext, checkpoint=lambda: None):
    from ap_modding import launcher_api
    from ap_modding.assets import AssetLoader
    from ap_modding.library import find_blender
    from ap_modding.studio_roster import catalog
    from ap_modding.preview_materials import PreviewExporter
    from ap_modding.selection import DEFAULT_CATALOG

    workspace = Path(workspace)
    state_file = Path(state_file or workspace/'launcher/preview-job.json')
    gallery = workspace/'launcher/preview-gallery.json'
    while True:
        try:
            with resource_access():
                launcher_api.ensure_catalog(install, log, checkpoint=checkpoint)
                checkpoint()
                source = identity(install)
                rows = catalog(install, log=log)['models']
                entries = cached_entries(install, source, rows, workspace)
                atomic(gallery, {'identity':source, 'entries':entries})
                if not any(launcher_api.ART_DIR.glob('*.jpg')):
                    checkpoint()
                    launcher_api.export_art(install, log=log)
                # 0.1.0-alpha.3: in-game portraits and outfit/pajama icons (small; before the renders)
                try:
                    from ap_modding import studio_artwork
                    studio_artwork.prepare(install, rows, log=log, workspace=workspace, checkpoint=checkpoint)
                except ReferenceDeferred:
                    raise
                except Exception as error:  # icons are optional: the references still render
                    log('Artwork needs attention: '+str(error)[-300:])
            break
        except ReferenceDeferred:
            continue

    def state(phase, message):
        images = image_entries(entries, workspace)
        atomic(state_file, {'pid':os.getpid(), 'updated':time.time(), 'identity':source,
                            'phase':phase, 'completed':len(images), 'total':len(rows),
                            'entries':images, 'errors':errors, 'message':message, 'catalogReady':True})

    key = hashlib.sha256(json.dumps(source,sort_keys=True).encode()).hexdigest()[:16]
    dest = workspace/'launcher/previews'/key
    dest.mkdir(parents=True, exist_ok=True)
    work = (workspace/'cache/preview-work').resolve()
    work.mkdir(parents=True, exist_ok=True)
    errors = []
    state('rendering', 'Checking outfit references')
    fingerprints = None
    for row in rows:
        variant = row['variant']
        if variant in entries or (only and variant not in only):
            continue
        state('rendering', row['name']+' · '+row['outfit_name'])
        temp = Path(tempfile.mkdtemp(prefix='reference-', dir=work))
        try:
            parts = list(row['part_assets'].values())
            with resource_access():
                if identity(install) != source:
                    raise RuntimeError('Original game resources changed. Resume after the update.')
                if fingerprints is None:
                    fingerprints = pack_fingerprints(install)
                loader = AssetLoader(install, DEFAULT_CATALOG)
                try:
                    PreviewExporter(loader).export(parts, temp/'model.glb')
                    names = loader.loaded_packs()
                    dependencies = {name:fingerprints[name] for name in names}
                finally:
                    loader.catalog.db.close()
                    del loader
            # Blender reads the exported GLB only. Prepare/Start can run here.
            job = {'model':str(temp/'model.glb'), 'front':str(temp/'front.png'), 'back':str(temp/'back.png'),
                   'proof':str(temp/'proof.json'), 'variant':variant}
            atomic(temp/'job.json', job)
            run = subprocess.run(
                [str(find_blender()),'--background','--factory-startup','--python-exit-code','1',
                 '--python',str(REPO/'blender/render_reference.py'),'--',str(temp/'job.json')],
                capture_output=True,text=True,encoding='utf-8',errors='replace',
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0) |
                              getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
            if run.returncode:
                raise RuntimeError(run.stdout[-2500:]+'\n'+run.stderr[-1000:])
            proof = read(temp/'proof.json')
            if proof['morphToolsLoaded']:
                raise RuntimeError('Reference renderer loaded editing tools')
            entry = {'id':row['id'], 'variant':variant, 'skin':row['skin'], 'framing':proof,
                     'parts':parts, 'packs':dependencies}
            render_id = uuid.uuid4().hex
            for view in ('front','back'):
                details = checked_image(temp/(view+'.png'))
                target = dest/f'{variant}_{render_id}_{view}.png'
                os.replace(temp/(view+'.png'), target)
                entry[view] = target.relative_to(workspace).as_posix()
                entry[view+'_sha256'] = details['sha256']
                entry[view+'_bounds'] = details['bounds']
            atomic(gallery, {'identity':source,'entries':{**entries,variant:entry}})
            entries[variant] = entry
            log(f"Reference {len(entries)}/{len(rows)}: {row['name']} · {row['outfit_name']}")
        except Exception as error:
            errors.append({'variant':variant,'error':str(error)})
            log('Reference needs attention: '+variant+': '+str(error)[-300:])
        finally:
            gc.collect()
            resolved = temp.resolve()
            if resolved.is_relative_to(work):
                shutil.rmtree(resolved)
    state('failed' if errors else 'complete', 'Some references need attention' if errors else 'Outfit references ready')
    return {'completed':len(entries), 'total':len(rows), 'errors':errors, 'identity':source}
