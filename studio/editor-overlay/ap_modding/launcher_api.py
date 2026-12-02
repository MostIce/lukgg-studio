"""Back end of the AP Mod Launcher window (launcher/App.cs) and of the simple Tk launcher.

Each command prints `LOG <text>` lines while it works and ends with one `RESULT <json>`
line (or `FAIL <message>` and exit code 1), so any front end can drive it:

  python -m ap_modding.launcher_api state
  python -m ap_modding.launcher_api apply [--mods A B] [--english] [--remove skirt tail] [--launch]
  python -m ap_modding.launcher_api restore
  python -m ap_modding.launcher_api launch
  python -m ap_modding.launcher_api art        # backgrounds from the game's character art
  python -m ap_modding.launcher_api characters # characters that can be edited
  python -m ap_modding.launcher_api edit --id 108001 --skin 04_cloth_014 [--file X.blend]

Everything happens before the game starts: files are patched (with backup) and the game is
started normally. Nothing is loaded into the game.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ART_DIR = Path("workspace/launcher/backgrounds")
ART_PATH = "Assets/ResourcesAssets/UI/Texture/HeroGrade/tex_hero_grade_{id}_bg_unlock.png"
ART_ALIASES = {"198004": "104001"}  # Minamoto Chiyo (alt) uses regular Chiyo's art.


def art_id(cid: str) -> str:
    """Background art id for a character; alts may intentionally share base art."""
    return ART_ALIASES.get(str(cid), str(cid))


def sort_character_entries(entries: list[dict]) -> list[dict]:
    """Stable, human-facing order shared by every launcher front end."""
    return sorted(
        entries,
        key=lambda c: (c.get("name", "").casefold(), c.get("skin", "").casefold(), c["id"]),
    )


def mod_info(mod_dir: Path, characters: dict[str, tuple[str, str]]) -> dict:
    """What the launcher shows for one exported mod."""
    info = {
        "name": mod_dir.name,
        "outfit": [],
        "summary": "",
        "character": "",
        "id": "",
        "source": "",
    }
    try:
        mod = json.loads((mod_dir / "mod.json").read_text(encoding="utf-8"))
        info["mtime"] = (mod_dir / "mod.json").stat().st_mtime
    except (OSError, ValueError) as exc:
        info["summary"] = f"unreadable mod.json: {exc}"
        info["mtime"] = 0
        return info
    edits = mod.get("edits", [])
    bits = []
    if any(e.get("action") == "shape" for e in edits):
        bits.append("body shape")
    if mod.get("jiggle"):
        bits.append("jiggle")
    if abs(mod.get("skirt_length", 1.0) - 1.0) > 1e-3:
        bits.append(f"skirt {mod['skirt_length']:.2f}")
    removed = [e["mesh"].replace("mesh_", "") for e in edits if e.get("action") == "remove"]
    removed += [k for k in ("skirt", "tail") if mod.get(f"remove_{k}")]
    if removed:
        bits.append("no " + ", ".join(sorted(set(removed))))
    info["summary"] = ", ".join(bits) or "no changes"
    missing = [e["file"] for e in edits if e.get("file") and not (mod_dir / e["file"]).exists()]
    if missing:
        info["summary"] = "incomplete: open it with the pencil and press Save"
        info["broken"] = True
    info["outfit"] = sorted(p for p in mod.get("parts", []) if "_cloth_" in p)
    source = mod.get("source_blend", "")
    info["source"] = source if source and Path(source).exists() else ""
    for part in info["outfit"]:
        cloth = re.search(r"\d{2}_cloth_\d{3}", part)
        if cloth and cloth.group(0) in characters:
            info["character"], info["id"] = characters[cloth.group(0)]
            break
    info["art_id"] = art_id(info["id"]) if info["id"] else ""
    return info


def library_outfits(root: Path = Path("workspace/characters")) -> dict[str, tuple[str, str]]:
    """Outfit part (04_cloth_014) -> (character name, id), from the prepared library."""
    out = {}
    for blend in root.glob("*/*.blend"):
        cloth = re.search(r"\d{2}_cloth_\d{3}", blend.name)
        folder = re.fullmatch(r"(.*) \((\d+)\)", blend.parent.name)
        if cloth and folder:
            out[cloth.group(0)] = (folder.group(1), folder.group(2))
    return out


def state(install) -> dict:
    from ap_modding import english, installer, selection
    from ap_modding.version import VERSION

    outfits = library_outfits()
    mods = [mod_info(d, outfits) for d in selection.list_mods()]
    info = installer.status(install)
    installed = None
    if info is not None:
        installed = {
            "label": info["mod"],
            "selection": info.get("selection", {}),
            "changed": [p for p, s in info["state"] if s != "patched"],
        }
    from types import SimpleNamespace
    translation = SimpleNamespace(enabled=False, path=None, source="Existing game setup", reason="Existing English and camera mods are preserved.")
    return {
        "version": VERSION,
        "game": str(install.root),
        "mods": mods,
        "installed": installed,
        "english": translation.enabled,
        "english_path": str(translation.path) if translation.path else "",
        "english_source": translation.source,
        "english_note": translation.reason,
        "credits": english.credits(translation.path) if translation.path else "",
        "running": installer.game_running(),
        "backgrounds": str((REPO / ART_DIR).resolve()),
        "setup_needed": not catalog_ready(install),
    }


def _unbuilt_characters() -> bool:
    """A stale character cache or an outfit whose .blend is not built yet."""
    cache = ART_DIR.parent / "characters.json"
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError):
        return False
    if cached.get("stamp") != _character_cache_stamp():
        return True
    listed = cached.get("characters", [])
    return any(not Path(c["file"]).exists() for c in listed)


def _character_cache_stamp() -> list:
    """Inputs that change which characters the editor supports."""
    from ap_modding import library
    from ap_modding.characters import SUPPORTED_BODY_TYPES
    from ap_modding.selection import DEFAULT_CATALOG

    names = library.LIBRARY / "names.json"
    return [
        DEFAULT_CATALOG.stat().st_mtime,
        names.stat().st_mtime if names.exists() else 0,
        sorted(SUPPORTED_BODY_TYPES),
        'client-roster-v4',
    ]


def index_path() -> Path:
    """Keep one incremental index across game versions; migrate the previous index once."""
    import shutil
    index=Path("workspace/index.jsonl")
    if not index.exists():
        previous=list(Path("workspace/index").glob("*.jsonl"))+list(Path("workspace").glob("catalog-*.jsonl"))
        if previous:
            shutil.copyfile(max(previous,key=lambda p:p.stat().st_mtime_ns),index)
    return index


def catalog_ready(install) -> bool:
    from ap_modding.indexer import catalog_current
    from ap_modding.selection import DEFAULT_CATALOG

    from ap_modding.studio_baseline import baseline
    from ap_modding.workspace_lock import shared_text
    try:
        stamp = json.loads(shared_text(DEFAULT_CATALOG.with_name("catalog-baseline.json")))
    except (OSError, ValueError):
        return False
    return stamp == baseline(install) and catalog_current(install, DEFAULT_CATALOG)


def ensure_catalog(install, log=print, *, checkpoint=lambda: None) -> None:
    """Serialize the incremental index and catalog publication across processes."""
    from ap_modding import catalog
    from ap_modding.indexer import index_game
    from ap_modding.selection import DEFAULT_CATALOG

    from ap_modding.studio_baseline import baseline
    from ap_modding.workspace_lock import locked
    with locked(DEFAULT_CATALOG.parent / "catalog-writer.lock"):
        if catalog_ready(install):
            return
        source = baseline(install)
        log("Reading the game files for the catalog ...")
        index = index_path()
        index_game(install, index, log=log, checkpoint=checkpoint)
        checkpoint()
        def verify_source():
            if baseline(install) != source:
                raise RuntimeError("Game resources changed while indexing. Refresh after the update finishes.")
        verify_source()
        log("Publishing the catalog ...")
        catalog.build(index, install, DEFAULT_CATALOG, log=log, verify_source=verify_source)
        stamp = DEFAULT_CATALOG.with_name("catalog-baseline.json")
        writing = stamp.with_suffix(".writing")
        writing.write_text(json.dumps(source), "utf-8")
        writing.replace(stamp)


def setup(install, log=print) -> dict:
    """Read the asset catalog, then prepare the launcher artwork and character list."""
    if not any(ART_DIR.glob("*.jpg")):
        quick_art(install, log=log)
    ensure_catalog(install, log)
    export_art(install, log=log)
    characters(install, log)
    log("Characters are prepared individually when you choose Edit.")
    log("Ready.")
    return state(install)


def _prepare_entry(entry) -> tuple[str, list[str]]:
    """Worker process: build one character (all its missing outfits) from the game."""
    import warnings

    warnings.filterwarnings("ignore")
    from ap_modding import library
    from ap_modding.assets import AssetLoader
    from ap_modding.installation import GameInstall
    from ap_modding.selection import DEFAULT_CATALOG

    lines: list[str] = []
    loader = AssetLoader(GameInstall.discover(), DEFAULT_CATALOG)
    try:
        library.prepare(loader, entry, log=lines.append)
    except Exception as exc:  # one character failing must not stop the others
        lines.append(f"FAILED: {exc}")
    return entry.name, lines


def prepare_all(install, log=print, workers: int = 0) -> int:
    """Build every editable character that is not built yet (several at a time), so Edit
    opens at once. Runs at the end of the first start and after game updates."""
    import multiprocessing
    import os
    from concurrent.futures import ProcessPoolExecutor, as_completed

    from ap_modding import library
    from ap_modding.assets import AssetLoader
    from ap_modding.selection import DEFAULT_CATALOG

    loader = AssetLoader(install, DEFAULT_CATALOG)
    todo = []
    for entry in library.playable(loader.catalog, loader=loader):
        if not entry.editable:
            continue
        missing, changed = [], []
        for skin in entry.skins:
            blend = library.LIBRARY / entry.folder / f"{entry.slug()}_{skin}.blend"
            if not blend.exists():
                if library.has_mesh(loader, skin):
                    missing.append(skin)
            elif library.outdated(loader, entry, skin, blend):
                changed.append(skin)  # the game update changed this model: build it again
        for skin in changed:
            for old in (library.LIBRARY / entry.folder).glob(f"{entry.slug()}_{skin}*"):
                old.unlink()
        if changed:
            log(f"  {entry.name}: updated by the game, building again")
            motions = library.LIBRARY / entry.folder / "motions"
            for clip in motions.glob("*.npz"):  # animations may have changed too
                clip.unlink()
        if missing or changed:
            entry.skins = missing + changed
            todo.append(entry)
    if not todo:
        return 0
    workers = workers or max(1, min(4, (os.cpu_count() or 4) // 4))  # each runs Blender
    windowless = Path(sys.executable).with_name("pythonw.exe")
    if windowless.exists() and sys.prefix == sys.base_prefix:  # not inside a venv
        multiprocessing.set_executable(str(windowless))
    log(f"Step 2 of 2: building the characters: 0 of {len(todo)}")
    failed = []
    with ProcessPoolExecutor(workers) as pool:
        jobs = [pool.submit(_prepare_entry, entry) for entry in todo]
        for done, job in enumerate(as_completed(jobs), 1):
            name, lines = job.result()
            for line in lines:
                log("  " + line)
            if any(line.startswith("FAILED") for line in lines):
                failed.append(name)
            log(f"Step 2 of 2: building the characters: {done} of {len(todo)}")
    if failed:
        log("Could not build: " + ", ".join(failed) + " (Edit tries again)")
    return len(todo)


def check_game(folder: str) -> dict:
    """Is this the game folder (the one with AzurPromiliaJP.exe)?"""
    from ap_modding.installation import GameInstall

    try:
        install = GameInstall.discover(folder)
    except Exception as exc:  # the launcher shows the reason
        raise RuntimeError(f"This is not the Azur Promilia game folder ({exc}).") from exc
    return {"game": str(install.root)}


def _staged_selection(staging: Path, sources: list[Path]) -> dict | None:
    """The selection a still usable earlier build in `staging` was made for. `sources`:
    the folders it was built from (edits, the translation); a file there that is newer
    than the build means build anew (dot files are caches and do not count)."""
    plan_file = staging / "plan.json"
    if not plan_file.exists():
        return None
    built = plan_file.stat().st_mtime
    for folder in sources:
        if any(
            f.stat().st_mtime > built
            for f in folder.iterdir()
            if f.is_file() and not f.name.startswith(".")
        ):
            return None
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    selection = plan.get("selection", {})
    return {**selection, "remove": selection.get("remove", [])}


def apply(install, want: dict, launch_after: bool, log=print) -> dict:
    """Install exactly the wanted selection (mods, English, removals), built from the
    original files; nothing selected restores the originals."""
    from ap_modding import installer, selection

    if installer.game_running():
        raise RuntimeError("Close the game first.")
    if not catalog_ready(install):  # the game was updated since the last start
        log("The game was updated: catching up first ...")
        setup(install, log)
    from ap_modding import english

    from types import SimpleNamespace
    translation = SimpleNamespace(enabled=False, path=None, source="Existing game setup", reason="Existing English and camera mods are preserved.")
    if want.get("english") and not translation.enabled:
        log("English skipped: " + translation.reason)
        want = {**want, "english": False}
    want = {
        "mods": list(want.get("mods", [])),
        "english": bool(want.get("english")),
        "remove": [k for k in ("skirt", "tail", "fade") if k in want.get("remove", [])],
        "builder": selection.BUILDER,  # builds of older tool versions are made again
    }
    info = installer.status(install)
    current = info.get("selection") if info is not None else None
    if current is not None:
        current = {**current, "remove": current.get("remove", [])}
    if info is not None and current == want and all(s == "patched" for _, s in info["state"]):
        log(f"Already applied: {info['mod']}")
    elif want["mods"] or want["english"] or "fade" in want["remove"]:  # fade: on its own too
        by_name = {d.name: d for d in selection.list_mods()}
        missing = [m for m in want["mods"] if m not in by_name]
        if missing:
            raise RuntimeError("Edit not found in workspace\\mods: " + ", ".join(missing))
        mod_dirs = [by_name[m] for m in want["mods"]]
        for mod_dir in mod_dirs:
            mod = json.loads((mod_dir / "mod.json").read_text(encoding="utf-8"))
            if any(
                e.get("file") and not (mod_dir / e["file"]).exists() for e in mod.get("edits", [])
            ):
                raise RuntimeError(
                    f"The edit {mod_dir.name} is incomplete (its last save was interrupted). "
                    "Open it with the pencil next to it and press Save, or switch it off."
                )
        plan = None
        sources = mod_dirs + ([translation.path] if want["english"] else [])
        if _staged_selection(selection.DEFAULT_STAGING, sources) == want:
            try:  # built before for exactly this choice and these game files
                plan = installer.install_mod(install, selection.DEFAULT_STAGING, replace=True)
            except (RuntimeError, OSError) as exc:  # game updated since: build anew
                log(f"Building again: {exc}")
        if plan is None:
            selection.build_selection(
                install,
                mod_dirs,
                want["english"],
                english_dir=translation.path,
                log=log,
                remove=tuple(want["remove"]),
            )
            log("Patching the game files (the originals are kept) ...")
            plan = installer.install_mod(install, selection.DEFAULT_STAGING, replace=True)
        log(f"Applied: {plan['mod']}")
    elif info is not None:
        restore(install, log)
    else:
        log("Nothing selected: the game files are original.")
    if launch_after:
        launch(install, log)
    return state(install)


def restore(install, log=print) -> dict:
    from ap_modding import installer

    if installer.game_running():
        raise RuntimeError("Close the game first.")
    if installer.status(install) is None:
        log("Nothing to restore: the game files are original.")
    else:
        restored, skipped = installer.restore_mod(install)
        log(f"Restored {len(restored)} original file(s).")
        for path in skipped:
            log(f"  left alone (changed by the game since): {path}")
    return state(install)


def launch(install, log=print) -> dict:
    from ap_modding import installer

    if installer.game_running():
        log("The game is already running.")
    else:
        log("Starting the game ...")
        installer.launch(install)
    return {"started": True}


def export_art(install, out_dir: Path = ART_DIR, log=print) -> dict:
    """Save each character's art from the game (the background of its character page) as
    <id>_<Name>.jpg, for the launcher's backgrounds. Existing pictures are kept."""
    from ap_modding.assets import AssetLoader
    from ap_modding.library import load_names
    from ap_modding.selection import DEFAULT_CATALOG

    loader = AssetLoader(install, DEFAULT_CATALOG)
    names = load_names()
    out_dir.mkdir(parents=True, exist_ok=True)
    pattern = ART_PATH.format(id="%")
    saved = kept = 0
    try:
        for path in loader.catalog.search(pattern, 1000):
            cid = re.search(r"_(\d{6})_bg_unlock", path)
            if cid is None:
                continue
            target = _art_target(out_dir, cid.group(1), names)
            if target.exists():
                kept += 1
                continue
            objs = loader.objects_at(path, "Texture2D")
            if not objs:
                continue
            objs[0].read().image.convert("RGB").save(target, quality=88)
            saved += 1
            log(f"  {target.name}")
    finally:
        loader.catalog.db.close()
    log(f"Backgrounds: {saved} new, {kept} kept ({out_dir})")
    return {"saved": saved, "kept": kept, "folder": str(out_dir.resolve())}


def _art_target(out_dir: Path, cid: str, names: dict) -> Path:
    """<id>_<Name>.jpg; an older picture of a renamed character is renamed with it."""
    name = names.get(cid, cid)
    target = out_dir / f"{cid}_{re.sub(r'[^A-Za-z0-9]+', '_', name).strip('_')}.jpg"
    for old in out_dir.glob(f"{cid}_*.jpg"):
        if old != target:
            old.rename(target)
    return target


def quick_art(install, out_dir: Path = ART_DIR, log=print) -> int:
    """First start, before the catalog exists: read the character art straight from the
    packs known to hold it (data/art_packs.json, pack names only), so the launcher has its
    backgrounds within seconds instead of after the whole game is read. Art the list
    misses (a game update) is picked up by export_art once the catalog is built."""
    from ap_modding import indexer
    from ap_modding.library import load_names

    listed = json.loads((Path(__file__).parent / "data" / "art_packs.json").read_text("utf-8"))
    wanted = set(listed["packs"])
    names = load_names()
    out_dir.mkdir(parents=True, exist_ok=True)
    indexer._init(str(install.data_dir / "il2cpp_data" / "Metadata" / "global-metadata.dat"))
    saved = 0
    for _, path, read_from, *_ in indexer.pack_jobs(install):
        if Path(path).name not in wanted:
            continue
        try:
            raw = Path(read_from).read_bytes()
            for off, size, ok in indexer.bundle_spans(raw):
                if not ok:
                    continue
                for obj in indexer._unitypy.load(raw[off : off + size]).objects:
                    if obj.type.name != "Texture2D":
                        continue
                    texture = obj.read()
                    name = getattr(texture, "m_Name", "") or getattr(texture, "name", "")
                    cid = re.fullmatch(r"tex_hero_grade_(\d{6})_bg_unlock", name)
                    if cid is None:
                        continue
                    target = _art_target(out_dir, cid.group(1), names)
                    if not target.exists():
                        texture.image.convert("RGB").save(target, quality=88)
                        saved += 1
        except Exception as exc:  # backgrounds are a nicety: never stop the first start
            log(f"  art in {Path(path).name}: {exc}")
    log(f"Backgrounds ready: {saved} new")
    return saved


def characters(install, log=print) -> dict:
    """Every playable character the editor supports, one entry per outfit that has a
    model. Cached in workspace/launcher until the catalog or names change."""
    from ap_modding.studio_roster import catalog as roster
    return character_entries(roster(install,log=log)['models'])


def character_entries(rows):
    from ap_modding import library
    from ap_modding.studio_roster import library_entry
    out=[]
    for row in rows:
        entry=library_entry(row)
        blend=library.LIBRARY/entry.folder/f'{entry.slug()}_{row["skin"]}.blend'
        out.append({**row,'file':str(blend),'prepared':blend.exists(),'art_id':art_id(row['id'])})
    return {'characters':sort_character_entries(out)}


def _legacy_characters(install, log=print) -> dict:
    """Compatibility implementation retained for standalone upstream helpers."""
    from ap_modding import library
    from ap_modding.assets import AssetLoader
    from ap_modding.selection import DEFAULT_CATALOG
    stamp = _character_cache_stamp()
    cache = ART_DIR.parent / "characters.json"
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cached = {}
    if cached.get("stamp") == stamp:
        out = cached["characters"]
    else:
        loader = AssetLoader(install, DEFAULT_CATALOG)
        out = []
        for entry in library.playable(loader.catalog, loader=loader):
            if not entry.editable:
                continue
            for skin in entry.skins:
                if library.has_mesh(loader, skin):
                    blend = library.LIBRARY / entry.folder / f"{entry.slug()}_{skin}.blend"
                    out.append(
                        {"id": entry.id, "name": entry.name, "skin": skin, "file": str(blend)}
                    )
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"stamp": stamp, "characters": out}), encoding="utf-8")
    for c in out:
        c["prepared"] = Path(c["file"]).exists()
        c["art_id"] = art_id(c["id"])
    return {"characters": sort_character_entries(out)}


EDITS = Path("workspace/edits")


def _edit_motions(blend: Path) -> str:
    """The game animations of a saved edit's character in this copy of the launcher (an
    edit moved from an older copy still points at that copy's folder)."""
    from ap_modding.selection import DEFAULT_MODS

    outfits = library_outfits()
    for manifest in DEFAULT_MODS.glob("*/mod.json"):
        mod = json.loads(manifest.read_text(encoding="utf-8"))
        if Path(mod.get("source_blend", "")).name != blend.name:
            continue
        for part in mod.get("parts", []):
            cloth = re.search(r"\d{2}_cloth_\d{3}", part)
            if cloth and cloth.group(0) in outfits:
                name, cid = outfits[cloth.group(0)]
                folder = Path("workspace/characters") / f"{name} ({cid})" / "motions"
                if folder.is_dir():
                    return str(folder.resolve())
    return ""


def edit(install, cid: str = "", skin: str = "", file: str = "", log=print,variant='') -> dict:
    """Open a character outfit in the editor (blender/ap_editor.py).

    A new edit starts from a working copy of the prepared character (prepared from the game
    first if needed), so the library files stay as the game made them. `file` reopens a
    saved edit."""
    import shutil
    import subprocess

    from ap_modding import library
    from ap_modding.selection import DEFAULT_MODS

    motions = ""
    if file:
        blend = Path(file)
        if not blend.exists():
            raise RuntimeError(f"The edit file is missing: {blend}")
        name, title = blend.stem, blend.stem
        motions = _edit_motions(blend)
    else:
        listed = next(
            (c for c in characters(install)["characters"] if (c["id"], c["skin"]) == (cid, skin) and(not variant or c.get('variant')==variant)),
            None,
        )
        if listed is None:
            raise RuntimeError(f"No editable character {cid} with outfit {skin}.")
        base = Path(listed["file"])
        character = listed["name"]
        slug = base.name[: -len(f"_{skin}.blend")]
        if not base.exists():  # not built yet (setup builds them all): build it now
            from ap_modding.assets import AssetLoader
            from ap_modding.selection import DEFAULT_CATALOG

            loader = AssetLoader(install, DEFAULT_CATALOG)
            entry = next(e for e in library.playable(loader.catalog, loader=loader) if e.id == cid)
            log(f"Building {entry.name} from the game files (about a minute) ...")
            entry.skins = [skin]
            library.prepare(loader, entry, log=log)
        if not base.exists():
            raise RuntimeError(f"The game has no model for outfit {skin} yet.")
        motions = str((base.parent / "motions").resolve())
        name = f"{slug}_{skin.split('_')[-1]}"
        taken = {d.name for d in DEFAULT_MODS.glob("*")} | {f.stem for f in EDITS.glob("*.blend")}
        number = 2
        while name in taken:
            name = f"{slug}_{skin.split('_')[-1]}_{number}"
            number += 1
        work = EDITS / ".unsaved" / f"{name}.blend"
        work.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base, work)
        blend = work
        title = character+' · '+listed.get('outfit_name','Outfit '+skin.split('_')[-1])
    blender = library.find_blender()
    command = [
        str(blender),
        # OpenGL: Blender's Vulkan start-up crashes some graphics drivers (seen on a laptop
        # with Intel + NVIDIA graphics); Blender falls back by itself where OpenGL is missing
        "--gpu-backend",
        os.environ.get("AP_BLENDER_GPU", "opengl"),
        "--factory-startup", "--disable-autoexec",
        str(blend.resolve()),
        "--python",
        str(REPO / "blender" / ('ap_editor.py'if file or listed.get('editable')else'ap_model_preview.py')),
        "--",
        "--name", name,
        "--title", title,
        "--mods", str(DEFAULT_MODS.resolve()),
        "--presets", str(Path("workspace/presets").resolve()),
        "--edits", str(EDITS.resolve()),
    ]  # fmt: skip
    model_id=listed.get('model_id',cid)if not file else cid
    command += ["--character-id", model_id, "--skin", skin]
    if motions:
        command += ["--motions", motions]
    log(f"Opening {title} in the editor ...")
    subprocess.Popen(
        command,
        cwd=str(blend.parent),
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    return {"file": str(blend.resolve()), "name": name}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ap_modding.launcher_api")
    parser.add_argument(
        "command",
        choices=[
            "state",
            "apply",
            "restore",
            "launch",
            "art",
            "characters",
            "edit",
            "setup",
            "check-game",
        ],
    )
    parser.add_argument("--mods", nargs="*", default=[])
    parser.add_argument("--english", action="store_true")
    parser.add_argument("--remove", nargs="*", default=[], choices=["skirt", "tail", "fade"])
    parser.add_argument("--launch", action="store_true")
    parser.add_argument("--id", default="")
    parser.add_argument("--skin", default="")
    parser.add_argument("--file", default="")
    args = parser.parse_args(argv)

    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    os.chdir(REPO)
    import warnings

    warnings.filterwarnings("ignore")

    def log(text: str) -> None:
        for line in str(text).splitlines() or [""]:
            print("LOG " + line, flush=True)

    try:
        from ap_modding.installation import GameInstall

        if args.command == "check-game":
            print("RESULT " + json.dumps(check_game(args.file)), flush=True)
            return 0
        install = GameInstall.discover()
        if args.command == "state":
            result = state(install)
        elif args.command == "apply":
            want = {"mods": args.mods, "english": args.english, "remove": args.remove}
            result = apply(install, want, args.launch, log)
        elif args.command == "restore":
            result = restore(install, log)
        elif args.command == "launch":
            result = launch(install, log)
        elif args.command == "characters":
            result = characters(install, log)
        elif args.command == "setup":
            result = setup(install, log)
        elif args.command == "edit":
            result = edit(install, args.id, args.skin, args.file, log)
        else:
            result = export_art(install, log=log)
    except Exception as exc:  # the window shows the message
        import traceback

        log(traceback.format_exc(limit=-12))
        print("FAIL " + (str(exc) or type(exc).__name__).replace("\n", " "), flush=True)
        return 1
    print("RESULT " + json.dumps(result), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
