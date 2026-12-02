"""In-game character portraits and outfit/pajama icons for Studio's UI (0.1.0-alpha.3).

Not a builder module (no build module imports it): it never changes builds or the builder identity.
Images are extracted read-only from the client into the local runtime cache
``workspace/launcher/artwork`` and are never part of the source or a distribution.

Mappings (only verified client references; nothing is guessed from file names alone):

* **Character portrait:** the ``HeroS`` entry of the default outfit's ``hero_clothing.avatarTexture``.
* **Gameplay outfit icon:** the ``HeroM`` entry of that outfit's ``hero_clothing.avatarTexture``
  (default and wardrobe outfits); a player ``clothing_item`` outfit has no avatar list.
* **Named pajamas:** the pajama item's own ``common_item.icon``.
* **Player outfits (Starborn, alpha.4):** a ``clothing_item`` row names each outfit's own prefab per
  gender (``clothingAvatarF``/``clothingAvatarM``); that row's ``previewF``/``previewM`` avatar
  picture (clothes only) is the outfit icon. Matched on the exact prefab, never on file names.
  Their portrait is the ``playercard_dress.profilepic`` face picture a row references under the
  exact character ID (``tex_icon_hero_l_grade_<id>``), the same exact-ID rule as ``HeroS``.
* **Characters / variants without client rows** (Minamoto Chiyo has no ``hero``/``hero_clothing`` rows;
  the gameplay alternates Chiyo 012 and Shalle 090 have none either): the same roles under the exact
  character ID and the prefab's own ``_pN`` suffix (``tex_icon_hero_s_104001``,
  ``tex_icon_hero_m_104001_p1``), the identity rule the accepted replacement artwork pairing uses
  (``studio_outfits.ui_art_pairs``), and only when that exact path exists in the client catalog.
* **Default pajamas and extra (donor-only) appearances:** the client has no character-specific icon
  (``home_dorm_scene.icon`` is a shared style picture), so none is shown: the UI uses its own glyph.

Each extracted icon records the packs its bytes came from with their fingerprints; after a client
update only icons whose packs changed are extracted again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKSPACE = REPO / "workspace"
SCHEMA = 1
ICON_SIZE = 128  # stored square-ish, small: the UI shows 24–48 px icons (sharp up to 2.5× DPI)


def _prefab_suffix(prefab: str) -> str:
    m = re.search(r"_p\d+$", Path(str(prefab)).stem)
    return m[0] if m else ""


def _ui(path: str) -> str:
    """Client table paths are relative to the UI root ('UI/Icon/...'); catalog paths are full."""
    path = str(path or "").strip()
    if not path:
        return ""
    for root in ("Assets/Arts/", "Assets/ResourcesAssets/"):
        if path.startswith(root):
            return path
    return path


def mapping(models: list[dict], tables, exists) -> dict:
    """{'characters': {id: {'portrait': path, 'source': ...}}, 'appearances': {variant: {...}}}.

    ``models``: roster rows (id, variant, prefab, kind, clothing_id, pajama_item); ``tables``: client
    tables (``rows``); ``exists(path) -> full catalog path or None`` resolves a UI path in the catalog."""
    clothing = {}
    for row in tables.rows("hero_clothing"):
        clothing[row.get("clothingid")] = row
    items = {row.get("id"): row for row in tables.rows("common_item")}
    player = {row.get("id"): row for row in tables.rows("clothing_item")}
    profile = {str(row.get("profilepic") or "").strip() for row in tables.rows("playercard_dress")}

    def player_preview(model):
        """The clothing_item preview whose row names exactly this model's prefab."""
        row = player.get(model.get("clothing_item_id"))
        stem = Path(str(model.get("prefab", ""))).stem
        if not row or not stem:
            return None
        for gender in ("F", "M"):
            if str(row.get("clothingAvatar" + gender) or "") == stem:
                return exists(str(row.get("preview" + gender) or "").strip())
        return None

    def avatar(row, role):
        for part in str(row.get("avatarTexture") or "").split(","):
            if f"/{role}/" in part:
                return exists(part.strip())
        return None

    characters, appearances = {}, {}
    defaults = {m["id"]: m for m in models if m.get("kind") == "default"}
    for cid, model in sorted(defaults.items()):
        row = clothing.get(model.get("clothing_id"))
        path = avatar(row, "HeroS") if row else None
        source = "hero_clothing.avatarTexture" if path else None
        if not path:
            path = exists(f"UI/Icon/HeroS/tex_icon_hero_s_{cid}.png")
            source = "exact character id" if path else None
        if not path:
            pic = f"UI/Texture/HeroL/tex_icon_hero_l_grade_{cid}.png"
            path = exists(pic) if pic in profile else None
            source = "playercard_dress.profilepic (exact character id)" if path else None
        if path:
            characters[cid] = {"portrait": path, "source": source}
    for model in models:
        variant, kind = model["variant"], model.get("kind")
        found = None
        if kind in ("default", "alternate"):
            row = clothing.get(model.get("clothing_id"))
            if row:
                found = (avatar(row, "HeroM"), "hero_clothing.avatarTexture")
            if not (found and found[0]):
                suffix = _prefab_suffix(model.get("prefab", variant))
                path = exists(f"UI/Icon/HeroM/tex_icon_hero_m_{model['id']}{suffix}.png") if kind == "default" or suffix else None
                found = (path, "exact character id and prefab suffix") if path else None
            if not (found and found[0]):
                path = player_preview(model)
                found = (path, "clothing_item.preview") if path else None
        elif kind == "dorm-special" and model.get("pajama_item") in items:
            path = exists(items[model["pajama_item"]].get("icon", ""))
            found = (path, "common_item.icon") if path else None
        if found and found[0]:
            appearances[variant] = {"icon": found[0], "source": found[1]}
    return {"characters": characters, "appearances": appearances}


def _catalog_exists(catalog_db):
    import sqlite3
    db = sqlite3.connect(f"file:{Path(catalog_db).as_posix()}?mode=ro", uri=True)
    cache = {}

    def exists(path):
        path = str(path or "").strip()
        if not path:
            return None
        if path in cache:
            return cache[path]
        hit = None
        for root in ("Assets/Arts/", "Assets/ResourcesAssets/"):
            row = db.execute("SELECT path FROM path WHERE path = ? COLLATE NOCASE LIMIT 1", (root + path,)).fetchone()
            if row:
                hit = row[0]
                break
        cache[path] = hit
        return hit
    return exists, db


def index_path(workspace=WORKSPACE) -> Path:
    return Path(workspace) / "launcher/artwork.json"


def read_index(workspace=WORKSPACE) -> dict:
    try:
        return json.loads(index_path(workspace).read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def _atomic_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.writing")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _image(loader, path):
    """The PIL image of a UI texture or (atlas) sprite at an exact container path."""
    for bundle in loader.objects_at(path, "AssetBundle"):
        for key, value in bundle.tree().get("m_Container", []):
            if key.casefold() != path.casefold():
                continue
            obj = loader.resolve(bundle, value["asset"])
            if obj.type in ("Texture2D", "Sprite"):
                return obj.read().image
    raise ValueError("No image at " + path)


def prepare(install, models, log=print, workspace=WORKSPACE, tables=None, checkpoint=lambda: None) -> dict:
    """Resolve the mapping and extract missing or changed icons (read-only on the client)."""
    from ap_modding.assets import AssetLoader
    from ap_modding.selection import DEFAULT_CATALOG
    from ap_modding.studio_previews import pack_fingerprints
    from ap_modding.studio_source import library_original
    from ap_modding.studio_tables import Tables, source_files

    workspace = Path(workspace)
    catalog_db = workspace / "catalog.sqlite"
    if tables is None:
        t, p = source_files(install)
        tables = Tables(library_original(install, t), library_original(install, p), translation=False)
    exists, db = _catalog_exists(catalog_db)
    try:
        mapped = mapping(models, tables, exists)
        wanted = sorted({e["portrait"] for e in mapped["characters"].values()} | {e["icon"] for e in mapped["appearances"].values()})
        # where each address lives now: an icon is reused only from the same bundle pack (Codex review)
        owners = {}
        for path in wanted:
            row = db.execute("SELECT b.pack FROM path p JOIN bundle b ON p.bundle = b.id WHERE p.path = ? LIMIT 1", (path,)).fetchone()
            owners[path] = Path(str(row[0])).stem if row else None
    finally:
        db.close()
    folder = workspace / "launcher/artwork"
    folder.mkdir(parents=True, exist_ok=True)
    old = read_index(workspace)
    images = dict(old.get("images", {})) if old.get("schema") == SCHEMA else {}
    fingerprints = pack_fingerprints(install)
    extracted = kept = 0
    errors = {}
    for path in wanted:
        entry = images.get(path)
        if entry and (folder / entry["file"]).is_file() and entry.get("packs") and entry.get("owner") == owners.get(path)                 and all(tuple(fp) == fingerprints.get(name) for name, fp in entry["packs"].items()):
            kept += 1
            continue
        images.pop(path, None)  # out of date: never published again unless re-extracted
        checkpoint()
        # a loader per icon: loaded_packs() then names exactly the packs this image was read from
        loader = AssetLoader(install, DEFAULT_CATALOG)
        name = hashlib.sha256(path.casefold().encode()).hexdigest()[:20] + ".png"
        tmp = folder / f"{name}.{os.getpid()}.writing"
        try:
            image = _image(loader, path).convert("RGBA")
            packs = loader.loaded_packs()
            image.thumbnail((ICON_SIZE, ICON_SIZE))
            image.save(tmp, "PNG")
            os.replace(tmp, folder / name)
            images[path] = {"file": name, "size": list(image.size), "owner": owners.get(path),
                            "packs": {n: list(fingerprints[n]) for n in packs if n in fingerprints}}
            extracted += 1
        except Exception as error:  # one missing image must not hide the others
            errors[path] = str(error)[-300:] or type(error).__name__
        finally:
            tmp.unlink(missing_ok=True)
            loader.catalog.db.close()
    index = {"schema": SCHEMA, "characters": mapped["characters"], "appearances": mapped["appearances"],
             "images": {p: e for p, e in images.items() if p in set(wanted)}, "errors": errors}
    _atomic_json(index_path(workspace), index)
    for stale in folder.glob("*.png"):  # only our own files, named by their path digest
        if stale.name not in {e["file"] for e in index["images"].values()} and re.fullmatch(r"[0-9a-f]{20}\.png", stale.name):
            stale.unlink(missing_ok=True)
    log(f"Artwork: {extracted} extracted, {kept} reused, {len(errors)} unavailable")
    return {"extracted": extracted, "kept": kept, "errors": errors}


def files(workspace=WORKSPACE) -> dict:
    """For the UI (no client access): {'characters': {id: file}, 'appearances': {variant: file}}."""
    index = read_index(workspace)
    folder = (Path(workspace) / "launcher/artwork").resolve()
    images = index.get("images", {})

    def file(path):
        entry = images.get(path)
        if not entry:
            return ""
        target = (folder / entry["file"]).resolve()
        return str(target) if target.is_relative_to(folder) and target.is_file() else ""

    return {"characters": {cid: f for cid, e in index.get("characters", {}).items() if (f := file(e["portrait"]))},
            "appearances": {v: f for v, e in index.get("appearances", {}).items() if (f := file(e["icon"]))}}
