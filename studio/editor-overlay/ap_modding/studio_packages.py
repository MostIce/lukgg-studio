"""Portable data-only character mods. Never imports Python, DLLs, or .blend files."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

import numpy as np

FORMAT = "azur-character-studio/1"
MAX_FILES = 512
MAX_BYTES = 512 * 1024 * 1024
MAX_ARRAY_BYTES = 768 * 1024 * 1024
SUPPORTED = {"04", "05", "06", "07"}


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def relative(name: str) -> str:
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise ValueError("Invalid package file name")
    p = PurePosixPath(name)
    if p.is_absolute() or any(x in ("", ".", "..") for x in name.split("/")):
        raise ValueError("Package paths must stay inside the mod folder")
    if any(x.endswith((" ", ".")) or re.match(r"(?i)^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)", x) for x in p.parts):
        raise ValueError("Unsupported Windows file name")
    return name


def safe_file(root: Path, name: str) -> Path:
    path = root / relative(name)
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("Package file leaves its folder")
    return path


def validate_array_archive(path: Path, limit: int = MAX_ARRAY_BYTES) -> None:
    """Check every NPY allocation before loading an untrusted data-only package."""
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        if len(entries) > 20 or len({i.filename for i in entries}) != len(entries) or sum(i.file_size for i in entries) > limit:
            raise ValueError("Array data exceeds package limits")
        for entry in entries:
            if not re.fullmatch(r"[A-Za-z0-9_]+\.npy", entry.filename):
                raise ValueError("Unexpected data in array archive")
            with z.open(entry) as f:
                version = np.lib.format.read_magic(f)
                if version not in ((1, 0), (2, 0)):
                    raise ValueError("Unsupported array header version")
                reader = np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0
                shape, _, dtype = reader(f, max_header_size=10000)
                size = math.prod(shape) * dtype.itemsize
                if dtype.hasobject or any(d < 0 for d in shape) or size > limit or size != entry.file_size - f.tell():
                    raise ValueError("Invalid array size or object data")


def validate_arrays(path: Path, action: str) -> None:
    validate_array_archive(path)
    with np.load(path, allow_pickle=False) as data:
        required = {"orig", "new"} if action == "shape" else {"orig", "weights", "groups"}
        if set(data.files) != required:
            raise ValueError(f"Unexpected {action} array fields")
        orig = data["orig"]
        if orig.ndim != 2 or orig.shape[1] != 3 or orig.dtype.kind != "f" or not np.isfinite(orig).all():
            raise ValueError("Invalid original vertex positions")
        if action == "shape":
            new = data["new"]
            if new.shape != orig.shape or new.dtype.kind != "f" or not np.isfinite(new).all():
                raise ValueError("Invalid edited vertex positions")
        else:
            weights, groups = data["weights"], data["groups"]
            if (weights.ndim != 2 or weights.shape[0] != len(orig) or groups.ndim != 1
                    or weights.shape[1] != len(groups) or groups.dtype.kind not in "US"
                    or weights.dtype.kind != "f" or not np.isfinite(weights).all()
                    or (weights < 0).any() or (weights > 1.0001).any()):
                raise ValueError("Invalid skin weight data")


def validate_mod(folder: Path) -> tuple[dict, list[str]]:
    manifest = safe_file(folder, "mod.json")
    if manifest.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("Mod manifest is too large")
    mod = json.loads(manifest.read_text("utf-8-sig"))
    if not isinstance(mod, dict) or not isinstance(mod.get("edits"), list) or not isinstance(mod.get("parts"), list):
        raise ValueError("Not an AP character edit")
    if len(mod["edits"]) > 256 or not mod["parts"]:
        raise ValueError("Invalid character part list")
    outfit_only = mod.get("kind") in ("outfit-swap","character-swap")
    if outfit_only:
        if mod["edits"] or set(mod) - {"format", "kind", "name", "parts", "edits", "outfit_swaps"}:
            raise ValueError("Outfit packages cannot contain body or physics edits")
        swaps = mod.get("outfit_swaps", [])
        if len(swaps) != 1:
            raise ValueError("An outfit package must contain one replacement")
        swap = swaps[0]
        if not re.fullmatch(r"\d{6}", str(swap.get("id", ""))):
            raise ValueError("Invalid outfit character")
        cross=mod.get('kind')=='character-swap'
        if cross:
            if swap.get('mode')!='character' or not re.fullmatch(r'\d{6}',str(swap.get('target_id',''))) or swap['target_id']==swap['id']:
                raise ValueError('Invalid character replacement identity')
        elif swap.get('mode','outfit')!='outfit':raise ValueError('An outfit package cannot impersonate a character replacement')
        for k in ("source_skin", "target_skin"):
            if not re.fullmatch(r"\d{2}_cloth_\d{3}", swap.get(k, "")):
                raise ValueError("Invalid outfit part")
        for k in ("source_prefab", "target_prefab"):
            match=re.fullmatch(r'Assets/ResourcesAssets/Character/Prefab/(?:Player/)?pre_1_(\d{2})_1\d{5}(?:_[A-Za-z0-9]+)*\.prefab',swap.get(k,''))
            body=swap['source_skin'if k=='source_prefab'else'target_skin'][:2]
            if match is None or match[1]!=body:
                raise ValueError('Outfit prefab does not match its body profile')
        expected=re.compile(r'Assets/ResourcesAssets/Character/Part/ast_1_'+re.escape(swap['source_skin'])+r'_(?:lod[0-5]|extra|extramobile)\.asset')
        if len(mod['parts'])!=1 or not expected.fullmatch(mod['parts'][0]) or (not cross and swap["source_skin"][:2] != swap["target_skin"][:2]):
            raise ValueError("Outfit body profile mismatch")
    for part in mod["parts"] + [e.get("part", "") for e in mod["edits"] if isinstance(e, dict)]:
        if not isinstance(part, str) or not re.fullmatch(r"Assets/ResourcesAssets/Character/Part/ast_1_(\d{2})_[a-z]+_\d{3}_(?:lod[0-5]|extra|extramobile)\.asset", part):
            raise ValueError("Unsupported character part path")
        if not outfit_only and re.search(r"ast_1_(\d{2})_", part).group(1) not in SUPPORTED:
            raise ValueError("This body profile is not supported by the morph editor")
    files = {"mod.json"}
    for edit in mod["edits"]:
        if not isinstance(edit, dict) or edit.get("action") not in ("shape", "skin", "remove"):
            raise ValueError("Unsupported edit action")
        if edit["action"] in ("shape", "skin"):
            name = relative(edit.get("file", ""))
            if not name.lower().endswith(".npz"):
                raise ValueError("Character edits must use NPZ array data")
            path = safe_file(folder, name)
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                raise ValueError("Missing or oversized character data")
            validate_arrays(path, edit["action"])
            files.add(name)
        if not isinstance(edit.get("mesh"), str):
            raise ValueError("Mesh name missing")
    if mod.get("character_height") is not None:
        from ap_modding.character_height import validate_height
        validate_height(mod)
    repairs = mod.get("body_repairs", [])
    if not isinstance(repairs, list) or len(repairs) > 1:
        raise ValueError("Invalid body repair list")
    for entry in repairs:
        if not isinstance(entry, dict):
            raise ValueError("Invalid body repair description")
        name = relative(entry.get("file", ""))
        path = safe_file(folder, name)
        if not name.lower().endswith(".npz") or not path.is_file() or path.stat().st_size > 32 * 1024 * 1024:
            raise ValueError("Missing or oversized body repair data")
        validate_array_archive(path, 32 * 1024 * 1024)
        from ap_modding.body_repair import load_patch
        load_patch(SimpleNamespace(dir=folder, mod=mod), entry)
        files.add(name)
    if sum(safe_file(folder, f).stat().st_size for f in files) > MAX_BYTES:
        raise ValueError("Mod data exceeds size limit")
    return mod, sorted(files)


def export_package(folder: Path, output: Path) -> dict:
    mod, files = validate_mod(folder)
    mod = dict(mod)
    mod.pop("source_blend", None)  # never distribute private paths or executable Blender data
    payload = {f: safe_file(folder, f).read_bytes() for f in files if f != "mod.json"}
    payload["mod.json"] = json.dumps(mod, ensure_ascii=False, indent=2).encode("utf-8")
    descriptor = {"format": FORMAT, "name": folder.name, "engine": "AP asset edits",
                  "files": {f: hashlib.sha256(b).hexdigest() for f, b in payload.items()}}
    output = output.resolve()
    if output.exists():
        raise FileExistsError(f"A package already exists at {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_name(output.name + ".writing")
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for name, data in payload.items():
                z.writestr(name, data)
            z.writestr("studio-package.json", json.dumps(descriptor, indent=2))
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return {"file": str(output), "sha256": digest(output), "files": len(payload)}


def import_package(archive: Path, destination: Path) -> dict:
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".studio-import-", dir=destination) as scratch:
        folder = Path(scratch)
        with zipfile.ZipFile(archive) as z:
            infos = z.infolist()
            if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise ValueError("Package exceeds size limits")
            if not {"mod.json", "studio-package.json"} <= {i.filename for i in infos}:
                raise ValueError("Package is missing its Studio manifests")
            names = set()
            for i in infos:
                name = relative(i.filename)
                if name.casefold() in names or i.is_dir() or stat.S_ISLNK(i.external_attr >> 16):
                    raise ValueError("Duplicate, directory, or link in package")
                if name != "studio-package.json" and name != "mod.json" and not name.lower().endswith(".npz"):
                    raise ValueError("Only character data is accepted; scripts and binaries are not imported")
                names.add(name.casefold())
                target = safe_file(folder, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
        descriptor = json.loads((folder / "studio-package.json").read_text("utf-8"))
        if descriptor.get("format") != FORMAT or not isinstance(descriptor.get("files"), dict):
            raise ValueError("Not an Azur Character Studio package")
        listed = descriptor["files"]
        if {n.casefold() for n in listed} != names - {"studio-package.json"}:
            raise ValueError("Package inventory mismatch")
        for name, sha in listed.items():
            if digest(safe_file(folder, name)) != sha:
                raise ValueError(f"Checksum mismatch: {name}")
        mod, used = validate_mod(folder)
        if set(used) != set(listed):
            raise ValueError("Unexpected unused package data")
        mod.pop("source_blend", None)
        (folder / "mod.json").write_text(json.dumps(mod, indent=2), "utf-8")
        (folder / "studio-package.json").unlink()
        name = re.sub(r"[^a-zA-Z0-9 _-]", "_", str(descriptor.get("name", "Imported edit")))[:80].strip() or "Imported edit"
        base, n = name, 2
        while (destination / name).exists():
            name, n = f"{base} ({n})", n + 1
        target = destination / name
        os.replace(folder, target)
    return {"name": name, "folder": str(target.resolve()), "note": "Imported as an asset mod for Studio; source Blender file is not included."}
