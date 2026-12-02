"""Versioned raw-binding index: never reopen known irrelevant animation clips.

Version 2 keys every row to the exact bytes it was computed from: the clip's bundle location(s)
and their pack's size and CRC as recorded in the asset catalog. A client update, a catalog
republish or an official-core rebuild then rescans only the clips whose bundles changed, instead
of discarding the whole index (version 1 used one global identity: catalog file time and the
effective manifest hash).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

VERSION = 3  # 3: rows also record the bundle the clip resolved from
# 1.2 rows also record how the clip object was reached. Through an internal PPtr it lives in the route
# bundle itself (fingerprinted by key()); through an external PPtr it resolves via the catalog's CAB
# table, so such a row is trusted only while that CAB still maps to the recorded bundle. Rows without
# this proof (written by 1.0/1.1) are rescanned once.


class AnimationIndex:
    def __init__(self, loader, cid, anchors, root=None):
        self.path=None
        self.rows={}
        self.anchors={int(x)for x in anchors}
        self.dirty=False
        self.hits=0
        self.missing_hits=0
        self.scanned=0
        self._keys={}
        self._seen=set()
        self._db=None
        self._packs={}
        try:
            self._db=loader.catalog.db
            self._packs={str(name):[size,crc] for name,size,crc in self._db.execute('SELECT name,size,crc FROM pack')}
            self.identity={'version':VERSION,'character':str(cid),'anchors':sorted(self.anchors)}
            root=Path(root) if root else Path(__file__).resolve().parents[2]/'workspace/launcher/animation-index'
            self.path=root/(str(cid)+'.json')
            try:
                data=json.loads(self.path.read_text('utf-8'))
                if data.get('identity')==self.identity and isinstance(data.get('clips'),dict):
                    self.rows=data['clips']
            except (OSError,ValueError,AttributeError):
                pass
        except Exception:
            # Without a readable catalog there is no trustworthy clip identity: scan everything.
            self.path=None
            self._db=None

    def _bundle(self,src,pack,offset,size):
        fingerprint=self._packs.get(Path(str(pack)).stem)
        return [str(src),str(pack),int(offset),int(size),fingerprint] if fingerprint else None

    def key(self,path):
        """Exact-bytes identity of the lookup route: every bundle listing this clip path, in the
        catalog order the loader searches them (Catalog.all_by_path). None if any is unknown."""
        if path not in self._keys:
            if self._db is None:
                self._keys[path]=None
            else:
                rows=self._db.execute(
                    'SELECT bundle.src,bundle.pack,bundle.offset,bundle.size FROM path '
                    'JOIN bundle ON bundle.id = path.bundle WHERE path.path = ?',(path,)).fetchall()
                route=[self._bundle(*row) for row in rows]
                self._keys[path]=route if route and None not in route else None
        return self._keys[path]

    def _cab_bundle(self,cab):
        row=self._db.execute('SELECT bundle.src,bundle.pack,bundle.offset,bundle.size FROM cab '
                             'JOIN bundle ON bundle.id = cab.bundle WHERE cab.cab = ?',(str(cab).lower(),)).fetchone()
        return self._bundle(*row) if row else None

    def lookup(self,path):
        """Cached bindings, only if the lookup route and the bundle the clip resolved from are
        byte-identical to when they were recorded (a PPtr can resolve into another bundle)."""
        self._seen.add(path)
        row=self.rows.get(path)
        key=self.key(path)
        if key is None or not (isinstance(row,dict) and row.get('key')==key):
            return None
        if row.get('missing') is True and row.get('clip') is None:
            # 1.2: no AssetBundle container in the route's bundles (same size and CRC) lists it.
            self.hits+=1
            self.missing_hits+=1
            return set()
        clip=row.get('clip')
        if not (isinstance(clip,list) and len(clip)==5 and clip[4] and self._bundle(*clip[:4])==clip):
            return None
        if row.get('internal') is not True:
            cab=row.get('cab')
            if not isinstance(cab,str) or self._cab_bundle(cab)!=clip:
                return None
        bindings=row.get('bindings')
        if isinstance(bindings,list) and all(isinstance(x,int)and x in self.anchors for x in bindings):
            self.hits+=1
            return set(bindings)
        return None

    def resolved(self,path):
        """The BundleRef a clip resolved from, for a path whose lookup() was just accepted."""
        from ap_modding.catalog import BundleRef
        clip=(self.rows.get(path) or {}).get('clip')
        return BundleRef(str(clip[0]),str(clip[1]),int(clip[2]),int(clip[3]))

    def same_resolution(self,path,cab,external):
        """Whether a cached clip result was reached the way this row (just validated) proves."""
        row=self.rows.get(path) or {}
        if row.get('internal') is True:
            return external is False
        return external is True and isinstance(cab,str) and cab.lower()==row.get('cab')

    def remember_missing(self,path):
        """The clip path is in the catalog, but no AssetBundle container of its lookup route lists it
        (this depends only on the route's bundles, which key() fingerprints)."""
        self.scanned+=1
        self._seen.add(path)
        key=self.key(path)
        if self.path is not None and key is not None:
            self.rows[path]={'bindings':[],'key':key,'clip':None,'missing':True}
            self.dirty=True

    def remember(self,path,bindings,resolved,cab=None,external=None):
        """resolved: the BundleRef the clip was actually read from; cab: its serialized file;
        external: whether it was reached through an external PPtr (None: unknown, never trusted)."""
        self.scanned+=1
        self._seen.add(path)
        key=self.key(path)
        clip=self._bundle(resolved.src,resolved.pack,resolved.offset,resolved.size) if resolved is not None else None
        if self.path is not None and key is not None and clip is not None:
            row={'bindings':sorted(bindings),'key':key,'clip':clip}
            if external is False:
                row['internal']=True
            elif external is True and isinstance(cab,str) and self._cab_bundle(cab)==clip:
                row['cab']=cab.lower()  # otherwise the row is kept for 1.1 but never trusted by 1.2
            self.rows[path]=row
            self.dirty=True

    def packs(self):
        """Every pack this pass relied on: lookup routes and resolved clips of all checked paths,
        including clips skipped thanks to the index (they are build inputs too)."""
        out=set()
        for path in self._seen:
            for entry in (self._keys.get(path) or []):
                out.add(Path(entry[1]).stem)
            clip=(self.rows.get(path) or {}).get('clip') if isinstance(self.rows.get(path),dict) else None
            if isinstance(clip,list) and len(clip)==5:
                out.add(Path(str(clip[1])).stem)
        return out

    def save(self):
        if self.path is None:return
        current={path:row for path,row in self.rows.items() if path in self._seen}
        if not self.dirty and len(current)==len(self.rows):return
        temporary=self.path.with_name(self.path.name+'.tmp-'+str(os.getpid()))
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            temporary.write_text(json.dumps({'identity':self.identity,'clips':current},separators=(',',':')),'utf-8')
            os.replace(temporary,self.path)
        except (OSError,TypeError,ValueError):
            try:temporary.unlink(missing_ok=True)
            except OSError:pass
