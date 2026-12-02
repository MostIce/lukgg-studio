"""Library removal into Studio's internal archive (data/removed).

The archive is recovery evidence, not a second library: Studio 1.1 no longer lists or
restores entries from it. Removing a character edit also archives its Blender project, so
the outfit starts fresh the next time it is edited. Records keep the 1.0 layout (item/ is
the library folder), so a rollback to 1.0 can still list and restore them."""
import datetime,hashlib,json,os,re,shutil,uuid
from pathlib import Path


def read(path,default=None):
    try:return json.loads(Path(path).read_text('utf-8-sig'))
    except(OSError,ValueError):return default


def write(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);temp=path.with_name(path.name+'.writing')
    temp.write_text(json.dumps(data,indent=2,ensure_ascii=False),'utf-8');os.replace(temp,path)


def safe_name(name):
    if not isinstance(name,str)or not name or name in('.','..')or any(c in name for c in '\\/:\0')or Path(name).name!=name:
        raise ValueError('Invalid library entry name')
    return name


def hashes(folder):
    folder=Path(folder).resolve();out={}
    for path in folder.rglob('*'):
        if path.is_symlink()or path.is_junction()or not path.resolve().is_relative_to(folder):raise ValueError('A library entry links outside its folder')
        if path.is_file():out[path.relative_to(folder).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    return out


class Library:
    def __init__(self,root,editor):
        self.root=Path(root).resolve();self.editor=Path(editor).resolve();self.removed=self.root/'data/removed'
    def folder(self,kind):
        if kind=='asset':return(self.editor/'workspace/mods').resolve()
        # native: only to complete a removal an earlier version journaled (native mods are no
        # longer listed, loaded or removed by Studio; their folder is kept as it is)
        if kind=='native':return(self.root/'data/native-mods').resolve()
        raise ValueError('Unknown library type')
    def item(self,kind,name):
        base=self.folder(kind);raw=base/safe_name(name)
        if raw.is_symlink()or raw.is_junction()or not raw.resolve().is_relative_to(base):raise ValueError('Library entry leaves its folder')
        return raw
    def _owned(self,path):
        return any(Path(path).resolve().is_relative_to(p.resolve())for p in(self.editor/'workspace',self.root/'data/native-mods',self.removed))
    def _move(self,source,target):
        """Verified move; repeatable after an interruption (a finished cross-volume copy whose
        source is still present is recognized by its content and completed)."""
        if target.exists():
            if not source.exists():return
            if hashes(source)==hashes(target)and self._owned(source):shutil.rmtree(source);return
            raise FileExistsError('The destination already exists')
        before=hashes(source);target.parent.mkdir(parents=True,exist_ok=True)
        try:os.replace(source,target)
        except OSError as exc:
            if getattr(exc,'winerror',None)!=17 and getattr(exc,'errno',None)!=18:raise
            shutil.copytree(source,target)
            if hashes(source)!=before or hashes(target)!=before:raise RuntimeError('Library backup verification failed; originals were preserved')
            if not self._owned(source):raise ValueError('Cleanup leaves owned library paths')
            shutil.rmtree(source)
        if hashes(target)!=before:raise RuntimeError('Moved library entry failed verification')
    def _move_file(self,source,target):
        if target.exists():
            if not source.exists():return
            if hashlib.sha256(source.read_bytes()).digest()==hashlib.sha256(target.read_bytes()).digest()and self._owned(source):source.unlink();return
            raise FileExistsError('The archive destination already exists')
        before=hashlib.sha256(source.read_bytes()).hexdigest();target.parent.mkdir(parents=True,exist_ok=True)
        try:os.replace(source,target)
        except OSError as exc:
            if getattr(exc,'winerror',None)!=17 and getattr(exc,'errno',None)!=18:raise
            shutil.copy2(source,target)
            if hashlib.sha256(target.read_bytes()).hexdigest()!=before:raise RuntimeError('Archive copy verification failed; the original was kept')
            source.unlink()
        if hashlib.sha256(target.read_bytes()).hexdigest()!=before:raise RuntimeError('Archived file failed verification')
    def projects(self,name):
        """The saved Blender project and working copy of a character edit, if present."""
        edits=(self.editor/'workspace/edits').resolve();out=[]
        for path in(edits/(name+'.blend'),edits/'.unsaved'/(name+'.blend')):
            if path.is_file()and not path.is_symlink()and path.resolve().is_relative_to(edits):out.append(path)
        return out
    def remove(self,kind,name,replacement=None,enable=False,key=None,reason='removed',keep_selection=False,install_from=None):
        """Archive a library entry (and a character edit's Blender project) as one journaled
        operation: the record is written first with state "pending", every step is repeatable,
        and recover() completes an interrupted removal before the library is used again.
        `install_from` (an import outside the library) then takes the entry's name."""
        source=self.item(kind,name)
        if not source.is_dir():raise FileNotFoundError('Library entry was not found')
        projects=[]
        if kind=='asset':
            from ap_modding import studio_edits
            studio_edits.require_unlocked(self.editor/'workspace/edits',name)
            if read(source/'mod.json',{}).get('kind')not in studio_edits.SWAP_KINDS:projects=self.projects(name)
        if replacement and not self.item(kind,replacement).is_dir():raise ValueError('Replacement library entry was not found')
        key=key or datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:10]
        if not re.fullmatch(r'\d{8}T\d{6}Z-[a-f0-9]{10}',key):raise ValueError('Invalid archive key')
        record=self.removed/key
        if not record.resolve().is_relative_to(self.removed.resolve()):raise ValueError('Invalid Removed location')
        if record.exists():raise FileExistsError('The archive record already exists')
        settings=read(self.root/'data/settings.json',{});group='asset'if kind=='asset'else'native';profiles={}
        for p in(self.root/'data/profiles').glob('*.json'):
            data=read(p,{})
            if name in data.get(group,[]):profiles[p.name]=data
        record.mkdir(parents=True)
        # resolved like projects(): the workspace is reached through a release junction (Codex review)
        edits=(self.editor/'workspace/edits').resolve()
        # Batch D: where the entry was when the removal was journaled (on, or parked under a switched-off
        # character), so replaying an interrupted removal makes exactly the same selection change.
        place='parked' if group=='asset' and name in settings.get('assetOff',[]) else 'on' if name in settings.get(group,[]) else 'off'
        write(record/'record.json',{'id':key,'name':name,'kind':kind,'settings':settings,'profiles':profiles,'replacement':replacement,'place':place,
                                    'enable':enable,'reason':reason,'projects':[p.relative_to(edits).as_posix()for p in projects],
                                    'keepSelection':keep_selection,'installFrom':str(install_from)if install_from else None,'state':'pending'})
        self._finish(record)
        return {'name':name,'removed':key,'folder':str(record),'message':'Removed from Studio. A recovery copy is kept in the internal archive.'}
    def _finish(self,record):
        data=read(record/'record.json');name,kind=data['name'],data['kind'];group='asset'if kind=='asset'else'native'
        source=self.item(kind,name);edits=self.editor/'workspace/edits'
        incoming=Path(data['installFrom'])if data.get('installFrom')else None
        if not(record/'item').exists()or(source.exists()and(incoming is None or incoming.exists())):self._move(source,record/'item')
        for relative in data.get('projects',[]):
            if(edits/relative).exists()or not(record/'projects'/relative).exists():self._move_file(edits/relative,record/'projects'/relative)
        if incoming is not None and incoming.exists():
            if not self._owned(incoming):raise ValueError('Import staging leaves the workspace')
            if source.exists():raise FileExistsError('The library entry reappeared; the import was kept for inspection')
            os.replace(incoming,source)
        if not data.get('keepSelection'):
            replacement,enable=data.get('replacement'),data.get('enable')
            def selected(value,current=False):
                # Batch D: an entry parked under a switched-off character (assetOff) goes too, and its
                # replacement takes the place the old entry had (parked stays parked). The journaled place
                # decides for the current selection, so a replay cannot move a parked entry to "on".
                value=dict(value);was=name in value.get(group,[]);parked=group=='asset'and name in value.get('assetOff',[])
                if current and data.get('place'):was,parked=data['place']=='on',data['place']=='parked'
                value[group]=[x for x in value.get(group,[])if x!=name]
                if 'assetOff' in value:value['assetOff']=[x for x in value['assetOff']if x!=name]
                if replacement and parked:
                    value[group]=[x for x in value[group]if x!=replacement]
                    value['assetOff']=value.get('assetOff',[])
                    if replacement not in value['assetOff']:value['assetOff'].append(replacement)
                elif replacement and(was or enable)and replacement not in value[group]:
                    value[group].append(replacement)
                    if 'assetOff' in value:value['assetOff']=[x for x in value['assetOff']if x!=replacement]
                return value
            current=read(self.root/'data/settings.json',None)
            write(self.root/'data/settings.json',selected(current if isinstance(current,dict)else data['settings'],current=True))
            for filename in data['profiles']:
                current=read(self.root/'data/profiles'/filename,None)
                if isinstance(current,dict):write(self.root/'data/profiles'/filename,selected(current))
        write(record/'record.json',{**data,'state':'done'})
    def recover(self):
        """Complete removals that were interrupted; returns their names."""
        done=[]
        for path in sorted(self.removed.glob('*/record.json')):
            data=read(path,{})
            if isinstance(data,dict)and data.get('state')=='pending'and data.get('kind')in('asset','native'):
                self._finish(path.parent);done.append(data['name'])
        return done
