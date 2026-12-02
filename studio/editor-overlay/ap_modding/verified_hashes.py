"""Reusable status hashes invalidated by Windows file identity and change time.

Install/restore still perform full SHA-256 verification. This cache only avoids
rehashing unchanged files when displaying status or reusing an installed build.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path


def full_hash(path):
    digest=hashlib.sha256()
    with path.open('rb')as handle:
        for data in iter(lambda:handle.read(1<<20),b''):
            digest.update(data)
    return digest.hexdigest()


def signature(path):
    """Windows ChangeTime also changes when bytes are rewritten and mtime reset."""
    if os.name!='nt':
        return None
    from ctypes import wintypes

    class BasicInfo(ctypes.Structure):
        _fields_=[('creation',ctypes.c_longlong),('access',ctypes.c_longlong),
                  ('write',ctypes.c_longlong),('change',ctypes.c_longlong),('attributes',wintypes.DWORD)]

    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,
                                wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE
    kernel.GetFileInformationByHandleEx.argtypes=[wintypes.HANDLE,ctypes.c_int,ctypes.c_void_p,wintypes.DWORD]
    kernel.GetFileInformationByHandleEx.restype=wintypes.BOOL
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateFileW(str(path),0x80,7,None,3,0x80,None)
    if handle is None or handle==ctypes.c_void_p(-1).value:
        return None
    try:
        info=BasicInfo()
        if not kernel.GetFileInformationByHandleEx(handle,0,ctypes.byref(info),ctypes.sizeof(info)):
            return None
        try:
            stat=path.stat()
        except OSError:
            return None
        return [stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,int(info.write),int(info.change)]
    finally:
        kernel.CloseHandle(handle)


class VerifiedHashes:
    def __init__(self,path):
        self.path=Path(path)
        try:
            saved=json.loads(self.path.read_text('utf-8'))
            if not isinstance(saved,dict):saved={}
            self.rows=saved['files']if saved.get('version')==1 else{}
            if not isinstance(self.rows,dict):self.rows={}
        except (OSError,ValueError,KeyError):
            self.rows={}
        self.dirty=False
        self.reads=0
        self.hits=0

    @staticmethod
    def key(path):
        return os.path.normcase(str(path.absolute()))

    def digest(self,path):
        path=Path(path)
        before=signature(path)
        key=self.key(path)
        old=self.rows.get(key,{})
        if not isinstance(old,dict):old={}
        value=old.get('sha256')
        if (before is not None and old.get('signature')==before and isinstance(value,str)
                and len(value)==64 and all(c in '0123456789abcdef'for c in value)):
            self.hits+=1
            return value
        value=full_hash(path)
        self.reads+=1
        after=signature(path)
        if before is not None and before==after:
            self.rows[key]={'signature':after,'sha256':value}
            self.dirty=True
        else:
            self.rows.pop(key,None)
        return value

    def note_verified(self,path,sha256):
        fingerprint=signature(path)
        if fingerprint is not None:
            self.rows[self.key(Path(path))]={'signature':fingerprint,'sha256':sha256}
            self.dirty=True

    def save(self):
        if not self.dirty:return
        self.path.parent.mkdir(parents=True,exist_ok=True)
        temp=self.path.with_name(self.path.name+'.tmp-'+str(os.getpid()))
        try:
            temp.write_text(json.dumps({'version':1,'files':self.rows},separators=(',',':')),'utf-8')
            os.replace(temp,self.path)
            self.dirty=False
        except OSError:
            try:temp.unlink(missing_ok=True)
            except OSError:pass


_cache=None


def status_cache():
    global _cache
    if _cache is None:
        path=Path(__file__).resolve().parents[2]/'workspace/launcher/verified-file-hashes.json'
        _cache=VerifiedHashes(path)
    return _cache
