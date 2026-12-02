"""Original game skin weights for the Blender proportion preview, generated from the user's game.

The library's glTF export leaves some meshes without a skin (rigid accessories and similar). The
proportion preview needs their original game weights to move them with the rig. Earlier versions
shipped these weights as ``data/proportion_preview_bindings.npz``, extracted from the developer's
client. They are derived from game meshes, so Studio now extracts the same records from the
user's own game whenever it exports an outfit, into a user-local file of the same format:

    <component>/workspace/launcher/preview-bindings.npz
      manifest   JSON {"part|mesh": {"prefix": "mesh_N", "parents": {bone: parent}}}
      game       JSON of the client baseline the records were read from
      mesh_N_names / mesh_N_slots (uint16) / mesh_N_weights (float32)

The file is rebuilt from scratch when the client baseline changes. No bpy here: the Blender
editor reads the file through ``load``; a missing record leaves that mesh as exported.
"""
from __future__ import annotations

import json
import os
import struct
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

COMPONENT = Path(__file__).resolve().parents[2]
LOCAL = COMPONENT / "workspace" / "launcher" / "preview-bindings.npz"
SHIPPED = Path(__file__).resolve().parent / "data" / "proportion_preview_bindings.npz"  # older sources only
MESHES = Path(__file__).resolve().parent / "data" / "preview_binding_meshes.json"


def allowed() -> frozenset[str]:
    """The meshes the preview restores ("part|mesh"): the set the shipped file covered, so the
    preview and saved edits behave exactly as before. Widen it only with in-game checks."""
    return frozenset(json.loads(MESHES.read_text("utf-8"))["meshes"])


def wanted_meshes(glb: Path) -> set[tuple[str, str]]:
    """The outfit's unskinned meshes that the preview restores."""
    names = allowed()
    return {w for w in unskinned_meshes(glb) if "|".join(w) in names}


def unskinned_meshes(glb: Path) -> set[tuple[str, str]]:
    """(part, mesh) of every exported mesh node that has no skin, read from the .glb's JSON chunk."""
    with Path(glb).open("rb") as handle:
        header = handle.read(20)
        if len(header) < 20 or header[:4] != b"glTF":
            raise ValueError(f"{glb} is not a binary glTF file")
        size = struct.unpack_from("<I", header, 12)[0]
        doc = json.loads(handle.read(size))
    wanted = set()
    for node in doc.get("nodes", []):
        if "mesh" not in node or "skin" in node:
            continue
        extra = doc["meshes"][node["mesh"]].get("extras", {}) or node.get("extras", {})
        if "ap_part" in extra and "ap_mesh_name" in extra:
            wanted.add((extra["ap_part"], extra["ap_mesh_name"]))
    return wanted


def records(loader, parts, wanted) -> dict[str, dict]:
    """The original weights of the wanted meshes of one outfit, read from the game.
    ``parts`` are the outfit's part asset paths (bone names resolve across all of them)."""
    from ap_modding.proportions import original_model
    found: list[dict] = []
    model = original_model(loader, parts, binding_records=found)
    out = {}
    for record in found:
        identity = record["part"] + "|" + record["mesh"]
        if (record["part"], record["mesh"]) in wanted and identity not in out:
            out[identity] = {"names": np.asarray(record["names"]),
                             "slots": record["slots"].astype(np.uint16),
                             "weights": record["weights"].astype(np.float32),
                             "parents": model[1]}
    return out


def _valid(record) -> bool:
    names, slots, weights = record["names"], record["slots"], record["weights"]
    return (names.ndim == 1 and slots.ndim == 2 and slots.shape == weights.shape
            and (slots.size == 0 or int(slots.max()) < len(names)) and isinstance(record["parents"], dict))


def _read(path: Path) -> tuple[dict, dict | None]:
    """({identity: {names, slots, weights, parents}}, game stamp) of a bindings file. A missing,
    truncated or otherwise unreadable file reads as empty; records with missing or inconsistent
    arrays are dropped (they are then simply read from the game again)."""
    try:
        with np.load(path, allow_pickle=False) as archive:
            arrays = {k: archive[k] for k in archive.files}
        manifest = json.loads(str(arrays.pop("manifest")))
        game = json.loads(str(arrays.pop("game"))) if "game" in arrays else None
    except Exception:  # OSError, BadZipFile, EOFError, ValueError, KeyError ...
        return {}, None
    out = {}
    for identity, entry in manifest.items() if isinstance(manifest, dict) else ():
        try:
            prefix = entry["prefix"]
            record = {"names": arrays[prefix + "_names"], "slots": arrays[prefix + "_slots"],
                      "weights": arrays[prefix + "_weights"], "parents": entry["parents"]}
        except (KeyError, TypeError):
            continue
        if _valid(record):
            out[identity] = record
    return out, game


def _write(target: Path, found: dict, game: dict) -> None:
    """Write all records with fresh prefixes to a unique temporary file, then replace the target.
    Windows refuses the replace while a reader has the file open; that is retried briefly."""
    manifest, arrays = {}, {}
    for number, (identity, record) in enumerate(sorted(found.items())):
        prefix = f"mesh_{number}"
        manifest[identity] = {"prefix": prefix, "parents": record["parents"]}
        for key in ("names", "slots", "weights"):
            arrays[f"{prefix}_{key}"] = record[key]
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f"{target.name}.{os.getpid()}.{time.monotonic_ns()}.writing.npz")
    try:
        np.savez_compressed(temp, manifest=np.asarray(json.dumps(manifest)), game=np.asarray(json.dumps(game)), **arrays)
        for attempt in range(40):
            try:
                os.replace(temp, target)
                return
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)
    finally:
        if temp.exists():
            temp.unlink()


@contextmanager
def _locked(path: Path, timeout: float = 600):
    """A process-wide exclusive lock on ``path`` (Windows byte-range lock; the OS releases it if the
    process ends). Kept here rather than importing workspace_lock, which stays out of the builder's
    module closure."""
    import msvcrt
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with path.open("a+b") as handle:
        while True:
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{path.name} stayed locked by another Studio process")
                time.sleep(0.1)
        try:
            yield
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def update(loader, glb: Path, parts, game: dict, target: Path = LOCAL) -> int:
    """Add the records of one exported outfit; returns how many were added. Records from another
    client baseline are discarded first. Several preparing processes serialize the
    read-merge-replace on a lock file beside the target, so none loses another's records."""
    wanted = wanted_meshes(glb)
    if not wanted:
        return 0
    with _locked(target.with_name(target.name + ".lock")):
        found, stamp = _read(target)
        if stamp != game:
            found = {}
        missing = {w for w in wanted if "|".join(w) not in found}
        if not missing:
            return 0
        added = records(loader, parts, missing)
        if not added:
            return 0
        _write(target, {**found, **added}, game)
        return len(added)


def needs(blend: Path, game: dict, target: Path = LOCAL) -> bool:
    """True when an already prepared outfit has unskinned meshes without a record for this client."""
    glb = Path(blend).with_suffix(".glb")
    if not glb.is_file():
        return False
    found, stamp = _read(target)
    wanted = wanted_meshes(glb)
    return bool(wanted) and (stamp != game or any("|".join(w) not in found for w in wanted))


def ensure_for_outfit(loader, blend: Path, game: dict, target: Path = LOCAL) -> int:
    """Backfill for an outfit prepared by an earlier version: uses its kept .glb and source record."""
    glb, source = Path(blend).with_suffix(".glb"), Path(blend).with_suffix(".source.json")
    if not glb.is_file() or not source.is_file():
        return 0
    parts = [p.split("|")[0] for p in json.loads(source.read_text("utf-8"))]
    return update(loader, glb, parts, game, target)


def load(paths=(SHIPPED, LOCAL), game: dict | None = None) -> dict:
    """Merged records for the editor: {"index": {identity: {"prefix", "parents"}}, prefix arrays}.
    Earlier files win for an identity (a shipped file of an older source, then the local file).
    With ``game``, a file stamped for another client baseline is ignored (a file without a stamp,
    i.e. a shipped one, is kept)."""
    merged = {"index": {}}
    for number, path in enumerate(paths):
        found, stamp = _read(Path(path))
        if game is not None and stamp is not None and stamp != game:
            continue
        for index, (identity, record) in enumerate(sorted(found.items())):
            if identity in merged["index"]:
                continue
            prefix = f"f{number}_mesh_{index}"
            for key in ("names", "slots", "weights"):
                merged[f"{prefix}_{key}"] = record[key]
            merged["index"][identity] = {"prefix": prefix, "parents": record["parents"]}
    return merged


def current_game():
    """The client baseline of the game Studio works on (as the stamp records it), or None."""
    try:
        from ap_modding.installation import GameInstall
        from ap_modding.studio_baseline import baseline
        return baseline(GameInstall.discover())
    except Exception:
        return None
