"""Open a character outfit in Studio's Blender editor (1.1 persistent edits).

Kept apart from launcher_api, which is part of the builder's cache identity: opening the
editor never changes what a build produces.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ap_modding import studio_edits


def open_outfit(install, cid: str, skin: str, log=print, variant: str = "", replace_imported: bool = False) -> dict:
    """Open the outfit's one saved edit, or start it from the prepared original.

    Blender always works on a working copy in edits/.unsaved; the saved project and export
    change only when the editor saves (studio_edits.commit)."""
    from ap_modding import launcher_api, library
    from ap_modding.selection import DEFAULT_MODS

    edits = launcher_api.EDITS
    rows = launcher_api.characters(install)["characters"]
    listed = next((c for c in rows if (c["id"], c["skin"]) == (cid, skin) and (not variant or c.get("variant") == variant)), None)
    if listed is None:
        raise RuntimeError(f"No editable character {cid} with outfit {skin}.")
    base = Path(listed["file"])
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
    slug = base.name[: -len(f"_{skin}.blend")]
    number = skin.split("_")[-1]
    title = listed["name"] + " · " + listed.get("outfit_name", "Outfit " + number)
    work_dir = edits / ".unsaved"
    work_dir.mkdir(parents=True, exist_ok=True)
    identity = None
    if not listed.get("editable"):  # a model preview: nothing is saved
        name, state = f"{slug}_{number}_preview", "preview"
        work = work_dir / f"{name}.blend"
        shutil.copyfile(base, work)
        script = "ap_model_preview.py"
        revision = ""
    else:
        with studio_edits.publishing(edits, timeout=60):
            studio_edits.finish_pending(edits, DEFAULT_MODS)
            opened = studio_edits.plan(edits, DEFAULT_MODS, cid, skin, f"{slug}_{number}", studio_edits.skin_map(rows))
            name, state, identity = opened["name"], opened["state"], opened["identity"]
            if state == "imported" and not replace_imported:
                raise studio_edits.ConfirmRequired("This outfit's saved edit was imported without a Blender project. "
                                                   "Editing starts from the original outfit, and saving replaces the imported edit "
                                                   "(the imported files are kept in Studio's internal archive).")
            # Reserve the outfit before anything is copied or launched; Blender takes it over below.
            studio_edits.acquire(edits, name, os.getpid(), identity)
            revision = studio_edits.revision(edits, DEFAULT_MODS, name)
        work = work_dir / f"{name}.blend"
        source_file = Path(opened["blend"]) if state == "saved" else base
        try:
            if work.is_file() and studio_edits._sha(work) != studio_edits._sha(source_file):
                kept = studio_edits.keep_working_copy(edits, name, work, "Working copy from an earlier session that was not saved.")
                log(f"Kept an unsaved working copy from an earlier session: {kept}")
            shutil.copyfile(source_file, work)
        except Exception:
            studio_edits.release(edits, name, os.getpid())
            raise
        if state == "saved":
            title += " (saved edit)"
        script = "ap_editor.py"
    command = [
        str(library.find_blender()),
        # OpenGL: Blender's Vulkan start-up crashes some graphics drivers
        "--gpu-backend", os.environ.get("AP_BLENDER_GPU", "opengl"),
        "--factory-startup", "--disable-autoexec",
        str(work.resolve()),
        "--python", str(launcher_api.REPO / "blender" / script),
        "--",
        "--name", name,
        "--title", title,
        "--mods", str(DEFAULT_MODS.resolve()),
        "--presets", str(Path("workspace/presets").resolve()),
        "--edits", str(edits.resolve()),
        "--character-id", listed.get("model_id", cid), "--skin", skin,
        "--motions", str((base.parent / "motions").resolve()),
        "--base-revision", revision,
    ]  # fmt: skip
    log(f"Opening {title} in the editor ...")
    try:
        process = subprocess.Popen(command, cwd=str(work.parent),
                                   creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    except Exception:
        if state != "preview":
            studio_edits.release(edits, name, os.getpid())
        raise
    if state != "preview":
        try:
            studio_edits.acquire(edits, name, process.pid, identity)  # hand the reservation to Blender
        except Exception:
            process.terminate()  # never leave an editor that cannot save open
            studio_edits.release(edits, name, os.getpid())
            raise
    return {"file": str(work.resolve()), "name": name, "state": state}
