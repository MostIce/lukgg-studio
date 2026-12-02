"""Bounded, read-only access to client config rows and their localized display text."""
from __future__ import annotations
import csv,os,re,struct
from pathlib import Path
from ap_modding.english import StringPool
from ap_modding.mmap_container import decode_mmap_bytes
from ap_modding.yoo_manifest import Manifest

MAX_FILE=256*1024*1024
BODY=0x1018


def current_file(install,package,kind):
    manifests=install.manifests(package)
    if not manifests:raise FileNotFoundError('Client config manifest is missing: '+package)
    live=Manifest.load(manifests[-1]).pack_names()
    hits=[]
    for name in live:
        path=install.bundle_dir(package)/(name+'.r')
        if not path.is_file():continue
        with path.open('rb')as f:head=f.read(BODY+64)
        if head[:8]!=bytes.fromhex('0100000010100000') or len(head)<BODY+64:continue
        plain=decode_mmap_bytes(head).data
        if kind=='pool':
            start,index,body=struct.unpack_from('<III',plain,BODY+4)
            buckets=struct.unpack_from('<I',plain,BODY+16)[0]
            match=start==BODY and index==BODY+24 and body==index+4*buckets
        else:
            count,n=struct.unpack_from('<II',plain,BODY)
            match=0<count<100000 and 0<n<50 and re.fullmatch(rb'[A-Za-z0-9_]+',plain[BODY+8:BODY+8+n])
        if match:hits.append(path)
    if len(hits)!=1:raise ValueError(f'Expected one current {kind} file, found {len(hits)}')
    return hits[0]


def source_files(install):
    return current_file(install,'raw-streaming','tables'),current_file(install,'raw-base','pool')


def translations_file():
    override=os.environ.get('LUKGG_TRANSLATIONS')
    from ap_modding.studio_source import core_path
    return Path(override) if override else core_path()/'mods/localization/translations/en.csv'


def read_translation(path):
    if not path.is_file():
        return {}
    with path.open('r', encoding='utf-8-sig', newline='') as source:
        return {row['jp']: row['translation'] for row in csv.DictReader(source)
                if row.get('jp') and row.get('translation')}


def _headers(data,count):
    out=[];at=0
    while at<len(data):
        tag=data[at];at+=1
        if tag==0x16:n=data[at];at+=1
        elif tag==0x26:n=struct.unpack_from('>H',data,at)[0];at+=2
        else:raise ValueError('Unsupported table header string')
        if at+n>len(data):raise ValueError('Truncated table header')
        out.append(bytes(data[at:at+n]).decode('utf-8'));at+=n
    if len(out)!=count:raise ValueError('Table header column mismatch')
    return out


class Tables:
    def __init__(self,tables,pool,translation=None):
        for p in (tables,pool):
            if Path(p).stat().st_size>MAX_FILE:raise ValueError('Client config file exceeds limits')
        self.data=decode_mmap_bytes(Path(tables).read_bytes()).data
        decoded=decode_mmap_bytes(Path(pool).read_bytes())
        self.pool=StringPool(bytes(decoded.content),decoded.content_start)
        self.index=self._index();self._text={};self.translations={}
        if translation is not False:
            self.translations = read_translation(translation or translations_file())

    def _index(self):
        data=self.data;at=BODY;out={}
        def u32():
            nonlocal at
            value=struct.unpack_from('<I',data,at)[0];at+=4;return value
        def name():
            nonlocal at
            n=u32()
            if not 0<n<=1024 or at+n>len(data):raise ValueError('Invalid table index name')
            value=data[at:at+n].decode('utf-8');at+=n;return value
        def section(lang):
            n=u32()
            if n>100000:raise ValueError('Invalid table index count')
            entries={}
            for _ in range(n):
                key=name();offset=u32()
                if key in entries or not BODY<=offset<len(data)-40:raise ValueError('Invalid table index entry')
                entries[key]=offset
            out[lang]=entries
        section('');n=u32()
        if n>32:raise ValueError('Invalid language count')
        for _ in range(n):section(name())
        return out

    def _layout(self,table,lang=''):
        off=self.index[lang][table];data=self.data
        if data[off+4:off+12]!=b'LRGB1001':raise ValueError('Unsupported client table magic')
        cols,rows,fp,a,b,c=struct.unpack_from('>6I',data,off+12);rows-=3
        if not 1<=cols<=512 or not 0<=rows<=1000000 or fp+a+b+c>4*1024*1024:raise ValueError('Client table exceeds limits')
        p=off+40+fp;headers=[]
        for size in (a,b,c):headers.append(_headers(data[p:p+size],cols));p+=size
        width,idbytes=struct.unpack_from('<II',data,p);p+=8
        expected=(8 if lang else 4)*rows
        if idbytes!=expected or width!=(12 if lang else 4*cols) or p+idbytes+rows*width>len(data):raise ValueError('Invalid table row layout')
        return headers,rows,width,p+idbytes

    def string(self,sid):
        if not 0<=sid<self.pool.n:raise ValueError('String ID leaves the client pool')
        return self.pool.raw(sid).decode('utf-8')

    def rows(self,table):
        headers,count,width,at=self._layout(table);types,names=headers[1:]
        out=[]
        for row in range(count):
            values={}
            for col,(name,kind) in enumerate(zip(names,types)):
                p=at+row*width+col*4
                if kind=='string':value=self.string(struct.unpack_from('<I',self.data,p)[0])
                elif kind=='int':value=struct.unpack_from('<i',self.data,p)[0]
                elif kind=='float':value=struct.unpack_from('<f',self.data,p)[0]
                elif kind=='bool':value=bool(struct.unpack_from('<I',self.data,p)[0])
                else:raise ValueError('Unsupported client column type: '+kind)
                values[name]=value
            out.append(values)
        return out

    def text(self,table,key):
        key=str(key or '')
        if not key:return ''
        if table not in self._text:
            entries={}
            if table in self.index.get('jp',{}):
                _,count,width,at=self._layout(table,'jp')
                for row in range(count):
                    identity,sid=struct.unpack_from('<qI',self.data,at+row*width)
                    value=self.string(sid)
                    entries[str(identity)]=self.translations.get(value,value)
            self._text[table]=entries
        return self._text[table].get(key,'' if key.isdecimal() else key)
