"""Content-addressed selection builds; only file copies are needed on a cache hit."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
from pathlib import Path
from ap_modding import installer, selection
from ap_modding.catalog import current_manifest
from ap_modding.studio_packages import digest, validate_mod
from ap_modding.studio_baseline import baseline

WORKSPACE = Path(__file__).resolve().parents[2] / "workspace"


def normalize(want: dict) -> dict:
    if want.get("english") or want.get("remove"):
        raise ValueError("Studio preserves your existing translation and camera settings. Manage those in your existing launcher.")
    return {"mods": sorted(set(want.get("mods", []))), "english": False, "remove": [], "builder": selection.BUILDER}


def description(install, want: dict) -> tuple[dict, list[Path]]:
    want = normalize(want)
    by_name = {p.name: p for p in selection.list_mods()}
    missing = set(want["mods"]) - set(by_name)
    if missing:
        raise ValueError("Missing edits: " + ", ".join(sorted(missing)))
    folders, mods = [], {}
    for name in want["mods"]:
        folder = by_name[name]
        _, files = validate_mod(folder)
        mods[name] = {f: digest(folder / f) for f in files}
        folders.append(folder)
    code = Path(__file__).parent
    # The same reviewed module set as the per-edit caches (selection.builder_modules): staging
    # runs build_selection and its closure; journal, recovery and lock code cannot change it.
    engine = {f"{name}.py": digest(code / f"{name}.py") for name in selection.builder_modules(code)}
    engine["builder-identity"] = selection._builder_code_digest(code).hex()  # includes original-file selection
    engine.update({p.relative_to(code).as_posix(): digest(p) for p in sorted((code / "data").rglob("*"))
                   if p.is_file() and p.suffix in (".json", ".npz")})
    result = {"schema": 1, "selection": want, "game": baseline(install), "mods": mods, "engine": engine}
    kinds = {json.loads((folder / "mod.json").read_text("utf-8-sig")).get("kind") for folder in folders}
    if kinds & {"outfit-swap", "character-swap"}:
        # Swaps read the client unit table and path pool, not just the manifest.
        result["appearance"] = selection.appearance_inputs(install)
    return result, folders


def ensure_build(install, want: dict, log=print, force=False, cached_only=False) -> tuple[Path | None, dict]:
    desc, folders = description(install, want)
    if not folders:
        return None, {"cached": True, "files": 0, "note": "No character edits selected."}
    key = hashlib.sha256(json.dumps(desc, sort_keys=True).encode()).hexdigest()
    cache = WORKSPACE / "build-cache" / key
    plan_file = cache / "plan.json"
    if plan_file.exists() and not force:
        try:
            saved = json.loads((cache / "studio-cache.json").read_text("utf-8"))
            plan = installer.checked_plan(install, json.loads(plan_file.read_text("utf-8")))
            if saved == desc and plan.get("selection") == desc["selection"]:
                if all(digest(cache / f["path"]) == f["sha256_new"]
                       and digest(installer.original_path(install, installer.target_path(install, f["path"]))) == f["sha256_original"]
                       for f in plan["files"]):
                    log("Using the verified cached build; character meshes do not need rebuilding.")
                    return cache, {"cached": True, "files": len(plan["files"]), "key": key}
        except (OSError, ValueError, KeyError):
            pass
        log("The cached build is stale or damaged; rebuilding it.")
    if cached_only:
        raise RuntimeError("This selection needs a build. Click Build selected edits first. Start never rebuilds character meshes.")
    installer.require_closed()
    pending = cache.with_name(key + ".building")
    if pending.exists():
        shutil.rmtree(pending)
    log("Building selected edits once. This can take several minutes for new edits.")
    try:
        plan = selection.build_selection(install, folders, False, staging=pending, log=log)
        if description(install, want)[0] != desc:
            raise RuntimeError("An edit or game resource changed during the build. Wait for Save to finish, close other launchers, then prepare again.")
        for f in plan["files"]:
            if digest(pending / f["path"]) != f["sha256_new"]:
                raise RuntimeError("Build output did not pass checksum verification")
        (pending / "studio-cache.json").write_text(json.dumps(desc, indent=2), "utf-8")
        if cache.exists():
            shutil.rmtree(cache)
        cache.parent.mkdir(parents=True, exist_ok=True)
        os.replace(pending, cache)
    except BaseException:
        # alpha.3: a failed build or publication leaves no half-built folder; the last completed
        # build and the live game files are untouched (Prepare writes prepared.json only after success)
        shutil.rmtree(pending, ignore_errors=True)
        raise
    log(f"Build saved on X: ({len(plan['files'])} resource files).")
    return cache, {"cached": False, "files": len(plan["files"]), "key": key}


def apply(install, want: dict, launch_after=False, log=print) -> dict:
    from ap_modding import launcher_api
    installer.require_closed()
    if want.get("mods") and not launcher_api.catalog_ready(install):
        raise RuntimeError("Game resources changed. Restart Studio to refresh its catalog, then Build selected edits before Start.")
    stage, result = ensure_build(install, want, log, cached_only=True)
    if stage:
        log("Applying the verified build and keeping recovery originals on X: ...")
        installer.install_mod(install, stage, replace=True)
    elif installer.read_index(install):
        restored, skipped = installer.restore_mod(install)
        if skipped:
            raise RuntimeError("Some resources changed outside Studio. Recovery copies were preserved on X:.")
        log(f"Restored {len(restored)} baseline files.")
    if launch_after:
        try:
            installer.launch(install)
        except Exception:
            if installer.read_index(install):
                installer.restore_mod(install)
            raise
    state = launcher_api.state(install)
    state["build"] = result
    return state
