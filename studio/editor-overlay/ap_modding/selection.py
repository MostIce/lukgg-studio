"""Build one installable set from any combination of model mods plus the English layer."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil
from pathlib import Path

from ap_modding.assets import AssetLoader
from ap_modding.catalog import BundleRef, current_manifest
from ap_modding.character_height import share_height
from ap_modding.english import PROGRAM_DATA, apply_english, resolve
from ap_modding.installation import GameInstall
from ap_modding.modbuild import ModBuilder
from ap_modding.patchset import PatchSet, rebuild_bundles

WORKSPACE = Path("workspace")
DEFAULT_CATALOG = WORKSPACE / "catalog.sqlite"
DEFAULT_MODS = WORKSPACE / "mods"
# The translation ships with the program (not in the workspace, which people copy from
# an older version when they update).
DEFAULT_ENGLISH = PROGRAM_DATA
DEFAULT_STAGING = WORKSPACE / "staging" / "current"
DEFAULT_MODEL_CACHE = WORKSPACE / "cache" / "model-builds"
# Stored with every build: a build made by an older version of these tools is never reused
# (raise it whenever the files the builder writes change).
BUILDER = 12


def list_mods(mods_dir: Path = DEFAULT_MODS) -> list[Path]:
    """Every edit (mod folder); not the editor's half-swapped <name>.saving / <name>.old."""
    return sorted(
        p
        for p in Path(mods_dir).glob("*")
        if (p / "mod.json").exists() and p.suffix not in (".saving", ".old")
    )


def edited_parts(mod: dict) -> set[str]:
    """Parts a mod changes (not merely shows): edits, jiggle bones and skirt go to the outfit."""
    parts = {e["part"] for e in mod.get("edits", [])}
    parts |= {e["part"] for e in mod.get("body_repairs", [])}
    if mod.get("jiggle") or mod.get("skirt_length"):
        parts |= {p for p in mod.get("parts", []) if "_cloth_" in p}
    return parts


def share_parts(builder, owners: dict, log=print) -> None:
    """Two mods may not change the same outfit. Face and hair parts are shared by a
    character's skins: the first mod that changes one keeps it, later ones leave it."""
    mod = builder.mod
    for part in sorted(edited_parts(mod) & set(owners)):
        if "_cloth_" in part:
            raise ValueError(f"{builder.dir.name} and {owners[part]} both change {part}")
        mod["edits"] = [e for e in mod["edits"] if e["part"] != part]
        mod.get("present_meshes", {}).pop(part, None)
        name = part.rsplit("/", 1)[-1].replace("_lod0.asset", "")
        log(f"  {name} is shared with {owners[part]}: using that mod's version")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Modules reachable from the builder that only manage recovery journals, ownership markers and
# workspace locks. They decide *which* original file is read, never what a build writes, and every
# cached bundle separately records the SHA-256 of its original game bytes (checked on reuse).
# Hashing them made every Studio update, even a recovery-only one, discard all edit caches.
NOT_BUILD_INPUTS = frozenset({"installer", "studio_installer", "studio_recovery", "workspace_lock",
                              "process_qos"})  # scheduling hints and diagnostics only
# The roots of every per-edit build: this orchestrator, the builder and bundle serialization.
BUILD_ROOTS = ("selection", "modbuild", "patchset")


def builder_modules(code: Path | None = None) -> list[str]:
    """ap_modding modules a per-edit build can execute: the import closure of BUILD_ROOTS,
    following module- and function-level imports, minus NOT_BUILD_INPUTS. Closure membership
    is guarded by test_build_performance.BuilderIdentity."""
    import ast

    code = Path(code or Path(__file__).parent)
    available = {p.stem: p for p in code.glob("*.py")}
    seen, todo = set(), [name for name in BUILD_ROOTS if name in available]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        for node in ast.walk(ast.parse(available[name].read_bytes())):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("ap_modding"):
                targets = [node.module.split(".", 1)[1]] if "." in node.module else [a.name for a in node.names]
            elif isinstance(node, ast.Import):
                targets = [a.name.split(".", 1)[1] for a in node.names if a.name.startswith("ap_modding.")]
            else:
                continue
            todo += [t.split(".")[0] for t in targets if t.split(".")[0] in available]
    return sorted(seen - NOT_BUILD_INPUTS)


_BUILDER_CODE: dict = {}


# studio_installer functions that decide *which* original bytes a build reads. Their source is part
# of the builder identity; the module's journal and recovery code is not.
ORIGINAL_SELECTION = ("target_path", "checked_plan", "read_index", "original_path", "backup_dir",
                      "_root_key", "_default_workspace", "_original_map")


def _function_sources(file: Path, names) -> bytes:
    import ast
    text = file.read_text("utf-8")
    found = {node.name: ast.get_source_segment(text, node) for node in ast.parse(text).body
             if isinstance(node, ast.FunctionDef) and node.name in names}
    missing = set(names) - set(found)
    if missing:
        raise RuntimeError(f"builder identity: {file.name} lacks {sorted(missing)}")
    return "\n".join(found[name] for name in names).encode()


def _runtime_identity() -> str:
    """The Python and native serialization runtime a build runs on (UnityPy, LZ4, NumPy)."""
    import sys
    parts = [sys.version]
    for name in ("UnityPy", "lz4", "numpy"):
        try:
            module = __import__(name)
            parts.append(f"{name}={getattr(module, '__version__', '?')}:{Path(getattr(module, '__file__', '') or '').parent.name}")
        except ImportError:
            parts.append(f"{name}=absent")
    return "|".join(parts)


def _builder_code_digest(code: Path) -> bytes:
    """Digest of the builder modules' sources and of studio_installer's original-file selection,
    cached per process (sources don't change mid-run)."""
    key = str(code)
    if key not in _BUILDER_CODE:
        digest = hashlib.sha256()
        for name in builder_modules(code):
            digest.update(name.encode() + b".py" + (code / f"{name}.py").read_bytes())
        digest.update(b"original-selection\0" + _function_sources(code / "studio_installer.py", ORIGINAL_SELECTION))
        digest.update(b"runtime\0" + _runtime_identity().encode())  # 1.2: runtime upgrades rebuild caches
        _BUILDER_CODE[key] = digest.digest()
    return _BUILDER_CODE[key]


def _model_source_key(builder: ModBuilder) -> str:
    """Content key for one effective edit after shared parts/global switches are resolved."""
    digest = hashlib.sha256(f"model-builder-{BUILDER}\0".encode())
    code=Path(__file__).parent
    digest.update(b"builder-code\0" + _builder_code_digest(code))
    for source in sorted((code/'data').rglob('*')):
        if source.is_file() and source.suffix in ('.json','.npz'):digest.update(source.relative_to(code).as_posix().encode()+source.read_bytes())
    metadata=getattr(getattr(getattr(builder,'loader',None),'install',None),'metadata_path',None)
    if metadata is not None:
        digest.update(b'\0game-metadata\0'+hashlib.sha256(Path(metadata).read_bytes()).digest())
    digest.update(str(bool(getattr(builder,'skip_shared_character_height',False))).encode())
    digest.update(json.dumps(sorted(getattr(builder,'skip_height_prefabs',()))).encode())  # 1.5
    digest.update(json.dumps(sorted(getattr(builder,'skip_animation_ids',()))).encode())
    digest.update(
        json.dumps(builder.mod, sort_keys=True, separators=(",", ":")).encode("utf-8")
    )
    files = sorted({e.get("file") for e in builder.mod.get("edits", [])+builder.mod.get("body_repairs",[]) if e.get("file")})
    for relative in files:
        if not (builder.dir/relative).resolve().is_relative_to(builder.dir.resolve()):raise ValueError('Model input leaves its edit folder')
        digest.update(b"\0" + relative.encode("utf-8") + b"\0")
        with (builder.dir / relative).open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
    return digest.hexdigest()


def _cache_slot(name: str, cache_root: Path = DEFAULT_MODEL_CACHE) -> Path:
    # Edit names may contain path punctuation; a digest also prevents case collisions.
    return Path(cache_root) / hashlib.sha256(name.encode("utf-8")).hexdigest()[:24]


def _ref_record(ref: BundleRef) -> dict:
    return {
        "src": ref.src,
        "pack": ref.pack,
        "offset": ref.offset,
        "size": ref.size,
    }


def _record_ref(record: dict) -> BundleRef:
    src, pack = record["src"], record["pack"]
    if src not in ("buildin", "cache") or pack != Path(pack).name:
        raise ValueError("unsafe bundle reference in model cache")
    return BundleRef(src, pack, int(record["offset"]), int(record["size"]))


def _load_model_cache(install: GameInstall, slot: Path, source_key: str) -> dict | None:
    """Previously rebuilt bundles, only if inputs and their original game bytes still match."""
    try:
        meta = json.loads((slot / "cache.json").read_text(encoding="utf-8"))
        if meta.get("schema") != 1 or meta.get("source") != source_key:
            return None
        out = {}
        for item in meta["bundles"]:
            ref = _record_ref(item["ref"])
            if _sha256(ref.read(install)) != item["original_sha256"]:
                return None
            name = item["file"]
            if name != Path(name).name or not name.startswith("bundle-"):
                return None
            data = (slot / name).read_bytes()
            if len(data) != item["bytes"] or _sha256(data) != item["sha256"]:
                return None
            out[ref] = data
        return out
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _load_cache_extra(slot: Path, source_key: str) -> dict:
    """Auxiliary results saved with a cache entry (same source key), or {}."""
    try:
        meta = json.loads((slot / "cache.json").read_text(encoding="utf-8"))
        extra = meta.get("extra") if meta.get("source") == source_key else None
        return extra if isinstance(extra, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_model_cache(
    install: GameInstall, slot: Path, source_key: str, bundles: dict[BundleRef, bytes], extra: dict | None = None,
    read_digests: dict | None = None,
) -> None:
    """Replace one edit's disposable cache only after its complete new copy is written."""
    slot.parent.mkdir(parents=True, exist_ok=True)
    temporary = slot.with_name(slot.name + ".saving")
    if temporary.exists():
        shutil.rmtree(temporary)
    temporary.mkdir()
    records = []
    ordered = sorted(bundles.items(), key=lambda item: tuple(_ref_record(item[0]).values()))
    for i, (ref, data) in enumerate(ordered):
        name = f"bundle-{i:04d}.bin"
        (temporary / name).write_bytes(data)
        original = _sha256(ref.read(install))
        consumed = (read_digests or {}).get(ref)
        if consumed is not None and consumed != original:
            shutil.rmtree(temporary)
            # The output was made from bytes that changed during the build: never cache it.
            raise OSError(f"game resource changed during the build ({ref.pack}); the result was not cached")
        records.append(
            {
                "ref": _ref_record(ref),
                "file": name,
                "bytes": len(data),
                "sha256": _sha256(data),
                "original_sha256": original,
            }
        )
    (temporary / "cache.json").write_text(
        json.dumps({"schema": 1, "source": source_key, "bundles": records,
                    **({"extra": extra} if extra else {})}, indent=2),
        encoding="utf-8",
    )
    if slot.exists():
        shutil.rmtree(slot)
    temporary.replace(slot)


def _log_report(builder: ModBuilder, log=print) -> None:
    for note in builder.report.meshes:
        flags = ", ".join(
            k if isinstance(note[k], bool) else f"{k} {note[k]}"
            for k in ("moved", "skinned", "removed")
            if k in note
        )
        log(f"  {note['part']}: {note['mesh']} ({flags})")
    for note in builder.report.notes:
        log(f"  {note}")


def _build_one_cached(
    install: GameInstall,
    catalog: Path,
    planned: ModBuilder,
    cache_name: str,
    log=print,
) -> dict[BundleRef, bytes]:
    """Build one edit against originals, or reuse its validated encrypted bundles."""
    source_key = _model_source_key(planned)
    slot = _cache_slot(cache_name)
    cached = _load_model_cache(install, slot, source_key)
    if cached is not None:
        # The written bundles verify their own originals; every *read* pack must still match too
        # (rig and clip dependencies the edit read but did not change).
        inputs = _load_cache_extra(slot, source_key).get("inputs")
        if (isinstance(inputs, dict) and inputs and all(inputs.values())
                and _pack_fingerprints(catalog, inputs) == inputs):
            log(f"Reusing unchanged {cache_name} ({len(cached)} bundles).")
            return cached
    import time
    from ap_modding import process_qos
    loader = AssetLoader(install, catalog)
    builder = ModBuilder(loader, planned.dir, copy.deepcopy(planned.mod))
    builder.skip_shared_character_height=getattr(planned,'skip_shared_character_height',False)
    builder.skip_height_prefabs=set(getattr(planned,'skip_height_prefabs',()))
    builder.skip_animation_ids=getattr(planned,'skip_animation_ids',set())
    started = time.perf_counter()
    builder.progress_log = lambda text: log(f"  [{time.perf_counter() - started:6.1f}s] {text}")
    # An independent build owns its loader, so its animation clips may be processed in parallel.
    builder.clip_workers = {"root": str(install.root), "catalog": str(Path(catalog).resolve()),
                            "src": str(Path(__file__).resolve().parents[1])}
    log(f"Building {cache_name} ...")
    builder.build()
    _log_report(builder, log)
    builder.progress("Serializing changed game objects")
    refs = builder.save_trees()
    prebuilt = getattr(builder, "prebuilt_bundles", {})
    if refs & prebuilt.keys():
        raise RuntimeError("Internal build conflict: a parallel animation bundle was also changed in-process")
    log(f"Re-encrypting {len(refs) + len(prebuilt)} bundles for {cache_name} ...")
    bundles = rebuild_bundles(loader, refs)
    bundles.update(prebuilt)
    log(f"Built {cache_name} in {time.perf_counter() - started:.0f}s (backend process: {process_qos.summary()}).")
    if _model_source_key(planned)!=source_key:raise RuntimeError('An edit changed during its build; wait for Save to finish and prepare again')
    consumed = {**loader.read_digests, **getattr(builder, "prebuilt_digests", {})}
    for ref in bundles:
        if consumed.get(ref) not in (None, _sha256(ref.read(install))):
            raise RuntimeError(f"Game resources changed during the build ({ref.pack}). Close the game and "
                               "official launcher, then prepare again.")
    read_packs = {Path(ref.pack).stem for ref in loader.read_digests} | set(getattr(builder, "prebuilt_packs", ()))
    try:  # Cache failure must never prevent a correct build/install.
        _save_model_cache(install, slot, source_key, bundles, read_digests=consumed,
                          extra={"inputs": _pack_fingerprints(catalog, read_packs)})
    except OSError as exc:
        log(f"  Could not save build cache: {exc}")
    return bundles


def _pack_fingerprints(catalog: Path, packs) -> dict:
    """Current catalog (size, CRC) of each named pack; a pack missing from the catalog maps to None."""
    from ap_modding.catalog import Catalog
    with Catalog(Path(catalog)) as reader:
        known = {name: [size, crc] for name, size, crc in reader.db.execute("SELECT name, size, crc FROM pack")}
    return {name: known.get(name) for name in sorted(packs)}


def _build_together(
    install: GameInstall, catalog: Path, planned: list[tuple[str, ModBuilder]], log=print, outfit_choices=()
) -> dict[BundleRef, bytes]:
    """Exact old behavior for edits that modify objects in the same Unity bundle."""
    loader = AssetLoader(install, catalog)
    refs = set()
    changed = {}  # objects the edits changed: the alias pass continues from these trees (1.5)
    for name, source in planned:
        log(f"Building {name} ...")
        builder = ModBuilder(loader, source.dir, copy.deepcopy(source.mod))
        builder.skip_shared_character_height=getattr(source,'skip_shared_character_height',False)
        builder.skip_height_prefabs=set(getattr(source,'skip_height_prefabs',()))
        builder.skip_animation_ids=getattr(source,'skip_animation_ids',set())
        builder.build()
        protected=getattr(loader,'_proportion_protected_refs',set())
        protected.update(loader.ref_of(obj.sfile) for obj,_ in builder.trees.values())
        protected.update(loader.ref_of(obj.sfile) for obj,_,_ in builder.new_objects)
        loader._proportion_protected_refs=protected
        _log_report(builder, log)
        # Commit object changes to the shared environment before the next builder or
        # the outfit aliases read it. Delaying this can overwrite a new alias.
        refs |= builder.save_trees()
        changed.update({(id(obj.sfile), obj.reader.path_id): tree for obj, tree in builder.trees.values()})
    if outfit_choices:
        from ap_modding.studio_outfits import contribute
        outfit_refs,_=contribute(loader,outfit_choices,log,trees=changed)
        refs |= outfit_refs
    log(f"Re-encrypting {len(refs)} shared bundles ...")
    return rebuild_bundles(loader, refs)


def appearance_inputs(install) -> dict:
    """Identity of the client tables the outfit alias pass and the appearance runtime read: the
    unit table and the path/string pool, both as found live and as Studio's original."""
    from ap_modding.installer import original_path
    from ap_modding.studio_source import digest
    from ap_modding.studio_tables import source_files
    return {name: [path.name, digest(path), digest(original_path(install, path))]
            for name, path in zip(("tables", "pool"), source_files(install))}


def _valid_remaps(value) -> bool:
    return isinstance(value, list) and all(
        isinstance(pair, list) and len(pair) == 2 and all(type(x) is int for x in pair) for pair in value)


def _build_outfits_cached(install,catalog,choices,log):
    from ap_modding.studio_outfits import contribute
    from ap_modding.studio_cache import baseline
    loader=AssetLoader(install,catalog)
    # The key covers the choices, the client manifest and metadata (baseline), the client tables
    # the alias pass reads (appearance) and the builder code, so it is known before that pass.
    dummy=ModBuilder(loader,None,{'parts':[],'edits':[],'outfits':choices,'baseline':baseline(install),
                                  'appearance':appearance_inputs(install)})
    key=_model_source_key(dummy);slot=_cache_slot('outfits:'+json.dumps(choices,sort_keys=True))
    cached=_load_model_cache(install,slot,key)
    remaps=_load_cache_extra(slot,key).get('remaps') if cached is not None else None
    if cached is not None and _valid_remaps(remaps):
        log('Reusing unchanged outfit models and portraits.')
        return cached,[tuple(pair) for pair in remaps],key
    # Bundles and remaps are produced and stored together: a cache without valid remaps is rebuilt.
    refs,remaps=contribute(loader,choices,log)
    log(f'Preparing {len(refs)} outfit and portrait bundles ...')
    cached=rebuild_bundles(loader,refs)
    _save_model_cache(install,slot,key,cached,extra={'remaps':[list(pair) for pair in remaps]})
    return cached,remaps,key


def _bundle_groups(built):
    """Connected edits share a cache; unrelated characters stay independently reusable."""
    groups=[]
    for index,(_,bundles) in enumerate(built):
        refs=set(bundles)
        connected=[group for group in groups if group[1] & refs]
        members={index}
        for group in connected:
            members |= group[0]
            refs |= group[1]
            groups.remove(group)
        groups.append((members,refs))
    return [sorted(members) for members,_ in groups]


def build_selection(
    install: GameInstall,
    mod_dirs: list[Path],
    english: bool,
    staging: Path = DEFAULT_STAGING,
    catalog: Path = DEFAULT_CATALOG,
    english_dir: Path | None = None,
    log=print,
    remove: tuple = (),
) -> dict:
    """remove: "skirt" and/or "tail" to take them off every mod in this selection, "fade"
    to keep every character visible when the camera looks up from below."""
    loader = AssetLoader(install, catalog)
    patch = PatchSet(install)
    planned: list[tuple[str, ModBuilder]] = []
    parts_owner,height_owner,outfit_choices = {},{},[]
    for mod_dir in mod_dirs:
        mod=json.loads((mod_dir/'mod.json').read_text('utf-8-sig'))
        if mod.get('kind')in('outfit-swap','character-swap'):
            outfit_choices.extend(mod['outfit_swaps']);continue
        builder = ModBuilder(loader, mod_dir)
        # Character Transparency is the launcher's one switch (below), never set per edit
        builder.mod.pop("remove_fade", None)
        for keyword in remove:
            if keyword != "fade":
                builder.mod[f"remove_{keyword}"] = True
        share_parts(builder, parts_owner, log)
        share_height(builder,height_owner,log)
        for part in edited_parts(builder.mod):
            parts_owner.setdefault(part, mod_dir.name)
        planned.append((mod_dir.name, builder))
    if "fade" in remove:  # One global switch, independent of editable body types.
        everyone = ModBuilder(
            loader,
            None,
            {"name": "no transparency", "parts": [], "edits": [], "remove_fade": True},
        )
        planned.append(("global transparency settings", everyone))
    outfit_remaps=[]
    if outfit_choices:
        for choice in outfit_choices:
            if any(choice['source_skin'] in part for part in parts_owner):raise ValueError('Edit the replacement outfit instead of its default outfit')
    if planned or outfit_choices:
        built = [
            (name, _build_one_cached(install, catalog, builder, name, log))
            for name, builder in planned
        ]
        outfit_key=None
        if outfit_choices:
            outfit_bundles,outfit_remaps,outfit_key=_build_outfits_cached(install,catalog,outfit_choices,log)
            built.append(('outfit replacements',outfit_bundles))
        new_bundles={}
        for group in _bundle_groups(built):
            if len(group)==1:
                new_bundles.update(built[group[0]][1]);continue
            names=[built[i][0] for i in group]
            sources=[planned[i] for i in group if i<len(planned)]
            choices=outfit_choices if len(planned) in group else ()
            log("Shared game bundles detected; combining edits safely: " + ", ".join(names))
            # Per-edit keys don't name the client build; the combined cache must (its reads aren't tracked).
            from ap_modding.studio_cache import baseline
            identity=lambda:[[(n,_model_source_key(b)) for n,b in sources],outfit_key if choices else None,
                             baseline(install),appearance_inputs(install) if choices else None]
            before=identity()
            combined=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest()
            slot=_cache_slot('shared:'+','.join(sorted(names)))
            bundles=_load_model_cache(install,slot,combined)
            if bundles is None:
                bundles=_build_together(install,catalog,sources,log,outfit_choices=choices)
                if identity()!=before:raise RuntimeError('An edit changed during its shared build; wait for Save and prepare again')
                _save_model_cache(install,slot,combined,bundles)
            else:log('Reusing the verified combined build for shared bundles.')
            new_bundles.update(bundles)
        packs: dict = {}
        for ref, data in new_bundles.items():
            packs.setdefault(ref.file(install), {})[ref.offset] = data
        for target, replacements in packs.items():
            patch.splice(current_manifest(install), target, replacements, owner="model mods")
    if outfit_remaps:
        from ap_modding.studio_outfits import remap_manifest
        path=current_manifest(install);patch.manifests[path]=remap_manifest(patch.manifest(path),outfit_remaps)
    if outfit_choices:
        from ap_modding import studio_appearance_runtime
        for line in studio_appearance_runtime.limitations(studio_appearance_runtime.stage(patch,outfit_choices)):log(line)
    if english:
        if english_dir is None:
            status = resolve(install)
            if not status.enabled or status.path is None:
                raise RuntimeError(status.reason)
            english_dir = status.path
        log("Applying the English patch ...")
        apply_english(install, english_dir, patch, log=log, loader=loader)
    if staging.exists():
        shutil.rmtree(staging)
    selection = {
        "mods": [d.name for d in mod_dirs],
        "english": english,
        "remove": list(remove),
        "builder": BUILDER,
    }
    plan = patch.stage(staging, selection)
    log(f"Staged {len(plan['files'])} files.")
    return plan
