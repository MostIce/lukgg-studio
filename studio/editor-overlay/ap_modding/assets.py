"""Load objects from the client's bundles and follow references across bundles."""

from __future__ import annotations

import hashlib
import warnings
from dataclasses import dataclass
from pathlib import Path

from ap_modding.catalog import BundleRef, Catalog
from ap_modding.installation import GameInstall
from ap_modding.unity_access import configure_unitypy

warnings.filterwarnings("ignore", module="UnityPy")


@dataclass
class Obj:
    """An object reader together with the serialized file it lives in."""

    reader: object
    sfile: object

    @property
    def type(self) -> str:
        return self.reader.type.name

    def tree(self) -> dict:
        return self.reader.read_typetree()

    def read(self):
        return self.reader.read()


class AssetLoader:
    def __init__(self, install: GameInstall, catalog_path: Path):
        self.install = install
        self.unitypy, _ = configure_unitypy(install.metadata_path)
        self.catalog = Catalog(catalog_path)
        self._bundles: dict[BundleRef, object] = {}
        self._sfile_ref: dict[int, BundleRef] = {}
        # SHA-256 of the original bytes each bundle was first built from (cache publication checks it).
        self.read_digests: dict[BundleRef, str] = {}

    def bundle(self, ref: BundleRef):
        env = self._bundles.get(ref)
        if env is None:
            data = ref.read(self.install)
            self.read_digests.setdefault(ref, hashlib.sha256(data).hexdigest())
            env = self.unitypy.load(data)
            self._bundles[ref] = env
            for _, sfile in self._serialized_files(env):
                self._sfile_ref[id(sfile)] = ref
        return env

    def loaded_packs(self):
        """Packs read for this export, including cross-bundle materials/textures."""
        return sorted({Path(ref.pack).stem for ref in self._bundles})

    def ref_of(self, sfile) -> BundleRef:
        """The bundle a loaded serialized file came from."""
        return self._sfile_ref[id(sfile)]

    def _serialized_files(self, env):
        for bundle in env.files.values():
            for name, sfile in getattr(bundle, "files", {}).items():
                if hasattr(sfile, "objects"):
                    yield name, sfile

    def owner_of(self, asset_path: str) -> BundleRef:
        """The bundle that actually contains the asset (its AssetBundle container lists it)."""
        refs = self.catalog.all_by_path(asset_path)
        if not refs:
            raise KeyError(asset_path)
        if len(refs) == 1:
            return refs[0]
        for ref in refs:
            env = self.bundle(ref)
            if asset_path in env.container or asset_path.lower() in env.container:
                return ref
        return refs[0]

    def objects_at(self, asset_path: str, type_name: str | None = None) -> list[Obj]:
        env = self.bundle(self.owner_of(asset_path))
        found = []
        for _, sfile in self._serialized_files(env):
            for reader in sfile.objects.values():
                if type_name is None or reader.type.name == type_name:
                    found.append(Obj(reader, sfile))
        return found

    def resolve(self, owner: Obj, pptr: dict) -> Obj | None:
        file_id, path_id = pptr["m_FileID"], pptr["m_PathID"]
        if path_id == 0:
            return None
        sfile = owner.sfile
        if file_id:
            cab = sfile.externals[file_id - 1].path.split("/")[-1].lower()
            env = self.bundle(self.catalog.by_cab(cab))
            sfile = next(sf for name, sf in self._serialized_files(env) if name.lower() == cab)
        return Obj(sfile.objects[path_id], sfile)
