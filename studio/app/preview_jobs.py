"""Independent, single-worker reference preparation; UI polling only reads JSON."""
import json,subprocess,time
from pathlib import Path


def worker_lock(workspace):
    from ap_modding.workspace_lock import locked
    return locked(Path(workspace)/'launcher/preview-worker.lock', wait=False)


def snapshot(editor,alive):
    """No game/resource verification, catalog scan, or rendering in this path."""
    path=Path(editor)/'workspace/launcher/preview-job.json'
    from ap_modding.workspace_lock import shared_text
    try:value=json.loads(shared_text(path))
    except(OSError,ValueError):return {'phase':'idle'}
    if value.get('phase')in('starting','indexing','rendering','waiting-recovery')and not alive(value.get('pid',0)):
        value.update(phase='interrupted',message='Reference preparation can resume from About.')
    try:  # 0.1.0-alpha.3: icons ready so far (cache files only; no client access)
        from ap_modding import studio_artwork
        value['artwork']=studio_artwork.files(Path(editor)/'workspace')
    except Exception:
        pass
    if value.get('catalogReady'):
        entries = [row for row in value.get('entries', [])
                   if all(Path(row[view]).is_file() for view in ('front','back'))]
        value.update(entries=entries,completed=len(entries))
    return value


def start(root,editor,alive):
    from ap_modding.studio_previews import atomic
    from ap_modding.workspace_lock import locked
    root,editor=Path(root),Path(editor)
    launcher=editor/'workspace/launcher'
    with locked(launcher/'preview-start.lock'):
        current=snapshot(editor,alive)
        if current.get('phase') in ('starting','indexing','rendering','waiting-recovery'):
            return current
        log=root/'data/reference-preparation.log'
        log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('a',encoding='utf-8') as output:
            child=subprocess.Popen([str(editor/'python/python.exe'),'-X','utf8',str(root/'app/service.py'),'preview-worker'],
                                   stdout=output,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,cwd=root,
                                   creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        starting={'pid':child.pid,'phase':'starting','updated':time.time(),
                  'message':'Preparing outfit references in the background'}
        atomic(launcher/'preview-job.json',starting)
        return starting
