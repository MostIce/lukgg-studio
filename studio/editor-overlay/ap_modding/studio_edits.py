"""One persistent saved character edit per character outfit (Studio 1.1).

Identity is the game's character ID plus the outfit skin code (``104001:06_cloth_012``),
never a display name or file name. A saved edit is the pair

    workspace/edits/<name>.blend    the user's Blender project
    workspace/mods/<name>/          the exported edit the builder reads

Blender always works on a copy in ``edits/.unsaved``. Each save stages a new project copy
and export under fresh names, then publishes both under a cross-process lock through a
journal: an interrupted save is completed, or both previous files are put back, before
anything else reads or saves the library. An export whose build inputs equal the current
ones is discarded, which keeps the existing edit's build caches valid.

Standard library only: Blender's editor imports this module as well.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import zipfile
from pathlib import Path

SWAP_KINDS = {"outfit-swap", "character-swap"}
CLOTH = re.compile(r"\d{2}_cloth_\d{3}")


class EditError(RuntimeError):
    """A refusal the user can act on; nothing was changed."""


class ConfirmRequired(EditError):
    """The action would replace saved data; repeat it with the user's confirmation."""


class EditConflict(EditError):
    """The saved edit changed after this editor opened it."""


class EditLocked(EditError):
    """Another editor session has this edit open."""


def key(cid: str, skin: str) -> str:
    return f"{cid}:{skin}"


def skin_map(characters) -> dict:
    """skin code -> character ID; skins that are not unique map to None (never guessed)."""
    out: dict = {}
    for row in characters:
        skin, cid = row.get("skin"), str(row.get("id", ""))
        if skin:
            out[skin] = cid if out.get(skin, cid) == cid else None
    return out


def _read(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text("utf-8-sig"))
    except (OSError, ValueError):
        return default


def _write(path: Path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.writing")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False), "utf-8")
    os.replace(temp, path)


def mod_identity(mod: dict, skins: dict) -> str | None:
    """The character outfit a saved edit belongs to; None for outfit swaps or unknown parts."""
    if not isinstance(mod, dict) or mod.get("kind") in SWAP_KINDS:
        return None
    found = {m.group(0) for p in mod.get("parts", []) if isinstance(p, str) for m in [CLOTH.search(p)] if m}
    found = {s for s in found if skins.get(s)}
    if len(found) != 1:
        return None
    skin = found.pop()
    return key(skins[skin], skin)


def list_mod_dirs(mods: Path) -> list[Path]:
    return sorted(p for p in Path(mods).glob("*")
                  if (p / "mod.json").is_file() and p.suffix not in (".saving", ".old") and not p.name.startswith("."))


def blend_for(edits: Path, name: str, mod: dict | None = None) -> Path | None:
    """The saved Blender project of an edit, if it still exists."""
    own = Path(edits) / f"{name}.blend"
    if own.is_file():
        return own
    source = (mod or {}).get("source_blend")
    if source and Path(source).is_file() and Path(source).suffix == ".blend":
        return Path(source)
    return None


def inventory(edits: Path, mods: Path, skins: dict) -> dict:
    """identity -> [edit names] for every character edit in the library."""
    groups: dict[str, list[str]] = {}
    for folder in list_mod_dirs(mods):
        identity = mod_identity(_read(folder / "mod.json", {}), skins)
        if identity:
            groups.setdefault(identity, []).append(folder.name)
    return groups


def _taken(edits: Path, mods: Path, name: str) -> bool:
    return (Path(mods) / name).exists() or (Path(edits) / f"{name}.blend").exists()


def plan(edits: Path, mods: Path, cid: str, skin: str, base_name: str, skins: dict) -> dict:
    """What opening this outfit means: continue its saved edit, or start a new one.
    Call after finish_pending() under publishing()."""
    identity = key(cid, skin)
    names = inventory(edits, mods, skins).get(identity, [])
    if len(names) > 1:
        raise EditError("This outfit has more than one saved edit from an earlier version. "
                        "Choose which one to keep when Studio asks, then open it again.")
    if names:
        name = names[0]
        mod = _read(Path(mods) / name / "mod.json", {})
        blend = blend_for(edits, name, mod)
        return {"state": "saved" if blend else "imported", "identity": identity, "name": name,
                "blend": str(blend) if blend else ""}
    name, number = base_name, 2
    while _taken(edits, mods, name):  # a file of another identity or an unlisted project
        name, number = f"{base_name}_{number}", number + 1
    return {"state": "new", "identity": identity, "name": name, "blend": ""}


# --------------------------------------------------------------------------- revisions
def revision(edits: Path, mods: Path, name: str) -> str:
    """Changes whenever the saved project or its export is replaced."""
    blend = Path(edits) / f"{name}.blend"
    manifest = Path(mods) / name / "mod.json"
    parts = []
    for path in (blend, manifest):
        try:
            st = path.stat()
            parts.append([st.st_size, st.st_mtime_ns])
        except OSError:
            parts.append(None)
    if parts[1] is not None:
        parts.append(hashlib.sha256(manifest.read_bytes()).hexdigest())
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:32]


# --------------------------------------------------------------------------- locks
UNKNOWN = "unknown"  # the process exists but cannot be queried: treat it as alive


def _process_started(pid: int):
    """Creation time of a live process, None when it is not running, UNKNOWN if undeterminable."""
    if os.name != "nt":
        try:
            os.kill(pid, 0)
            return 0
        except ProcessLookupError:
            return None
        except OSError:
            return UNKNOWN
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return None if ctypes.get_last_error() == 87 else UNKNOWN  # 87: no such process
    try:
        code = wintypes.DWORD()
        if not k.GetExitCodeProcess(handle, ctypes.byref(code)):
            return UNKNOWN
        if code.value != 259:
            return None
        times = [wintypes.FILETIME() for _ in range(4)]
        if not k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            return UNKNOWN
        return (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
    finally:
        k.CloseHandle(handle)


def _lock_file(edits: Path, name: str) -> Path:
    return Path(edits) / ".locks" / f"{name}.json"


def _live(data) -> bool:
    if not isinstance(data, dict) or not isinstance(data.get("pid"), int):
        return False
    started = _process_started(data["pid"])
    if started is None:
        return False
    if started == UNKNOWN or not data.get("started") or data["started"] == UNKNOWN:
        return True  # never release a reservation on an indeterminate answer
    return started == data["started"]


def lock_holder(edits: Path, name: str) -> int | None:
    """PID of the live process that reserved this edit, if any (stale reservations are ignored)."""
    data = _read(_lock_file(edits, name), None)
    return data["pid"] if _live(data) else None


def identity_holder(edits: Path, identity: str) -> str | None:
    """Name of the edit a live process reserved for this character outfit, if any."""
    for path in sorted((Path(edits) / ".locks").glob("*.json")):
        data = _read(path, None)
        if isinstance(data, dict) and data.get("identity") == identity and _live(data):
            return data.get("name") or path.stem
    return None


def acquire(edits: Path, name: str, pid: int, identity: str | None = None) -> None:
    """Reserve (or hand over the reservation of) an edit and its outfit for process `pid`."""
    holder = lock_holder(edits, name)
    if holder is not None and holder not in (pid, os.getpid()):
        raise EditLocked("This character edit is already open in Blender. Save and close that window first.")
    if identity:
        other = identity_holder(edits, identity)
        if other not in (None, name):
            raise EditLocked("This outfit is already open in Blender. Save and close that window first.")
    started = _process_started(int(pid))
    if started is None:
        raise EditLocked("The editor process is not running.")
    _write(_lock_file(edits, name), {"pid": int(pid), "started": started, "name": name, "identity": identity})


def release(edits: Path, name: str, pid: int) -> None:
    data = _read(_lock_file(edits, name), None)
    if isinstance(data, dict) and data.get("pid") == pid:
        try:
            _lock_file(edits, name).unlink()
        except OSError:
            pass


def require_unlocked(edits: Path, name: str) -> None:
    if lock_holder(edits, name) is not None:
        raise EditLocked("This character edit is open in Blender. Close that window first.")


def publishing(edits: Path, timeout: float = 900):
    """Cross-process lock for publishing saved edits and for reading them as build inputs:
    Blender's save, Prepare, recovery, reset, removal and import all take it."""
    from ap_modding.workspace_lock import locked
    return locked(Path(edits) / ".saving" / "publish.lock", timeout=timeout)


# --------------------------------------------------------------------------- equivalence
def _manifest(folder: Path) -> dict | None:
    mod = _read(Path(folder) / "mod.json", None)
    if not isinstance(mod, dict):
        return None
    mod = dict(mod)
    for volatile in ("created", "source_blend"):  # save time and project path never reach a build
        mod.pop(volatile, None)
    return mod


def _npz_members(path: Path) -> dict | None:
    try:
        with zipfile.ZipFile(path) as z:
            return {i.filename: z.read(i) for i in z.infolist()}
    except (OSError, zipfile.BadZipFile):
        return None


def same_build_inputs(a: Path, b: Path) -> bool:
    """True if two exported edits give the same build: identical manifests apart from the save
    time and project path, and identical files; NPZ archives compare their member bytes exactly
    (numpy stamps the save time into the ZIP headers, which no build reads)."""
    a, b = Path(a), Path(b)
    if _manifest(a) is None or _manifest(a) != _manifest(b):
        return False
    files = lambda folder: sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.name != "mod.json")
    names = files(a)
    if names != files(b):
        return False
    for name in names:
        x, y = a / name, b / name
        if x.suffix.lower() == ".npz":
            members = _npz_members(x)
            if members is None or members != _npz_members(y):
                if x.read_bytes() != y.read_bytes():
                    return False
        elif x.read_bytes() != y.read_bytes():
            return False
    return True


# --------------------------------------------------------------------------- commit
def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return None


def transaction(edits: Path, mods: Path, name: str) -> dict:
    """Fresh staging paths for one save: a retry never reuses an earlier save's files."""
    import uuid
    tx = uuid.uuid4().hex[:12]
    folder = Path(edits) / ".saving" / f"{name}.{tx}"
    return {"name": name, "tx": tx, "folder": str(folder), "blend": str(folder / "project.blend"),
            "mod": str(Path(mods) / f"{name}.{tx}.saving")}  # .saving: never listed as an edit


def discard(txn: dict) -> None:
    """Remove an uncommitted save's staging (never after its journal was written)."""
    folder = Path(txn["folder"])
    if (folder / "commit.json").exists():
        return
    if Path(txn["mod"]).is_dir():
        shutil.rmtree(txn["mod"])
    if folder.is_dir():
        shutil.rmtree(folder)


def _complete(edits: Path, mods: Path, journal: dict) -> str:
    """Publish a journaled save, or put both previous files back if that is impossible.
    Every step is repeatable after an interruption; project and export always change together."""
    name, tx = journal["name"], journal["tx"]
    folder = Path(journal["folder"])
    final_mod, final_blend = Path(mods) / name, Path(edits) / f"{name}.blend"
    staged_mod = Path(journal["mod"]) if journal.get("mod") else None
    staged_blend, previous_blend = folder / "project.blend", folder / "previous.blend"
    old_mod = Path(mods) / f"{name}.{tx}.old"
    mod_done = lambda: staged_mod is None or _sha(final_mod / "mod.json") == journal["mod_sha"]
    blend_done = lambda: _sha(final_blend) == journal["blend_sha"]
    forward = ((mod_done() or (staged_mod.is_dir() and _sha(staged_mod / "mod.json") == journal["mod_sha"]))
               and (blend_done() or _sha(staged_blend) == journal["blend_sha"]))
    if forward:
        if not mod_done():
            if final_mod.is_dir():
                if old_mod.exists():
                    raise EditError(f"Unexpected saved-edit state for {name}; nothing more was changed.")
                os.replace(final_mod, old_mod)
            os.replace(staged_mod, final_mod)
        if not blend_done():
            if final_blend.is_file():
                if previous_blend.exists():
                    raise EditError(f"Unexpected saved-project state for {name}; nothing more was changed.")
                os.replace(final_blend, previous_blend)
            os.replace(staged_blend, final_blend)
        if not (mod_done() and blend_done()):
            raise EditError(f"The save of {name} could not be verified; its recovery files were kept.")
        if old_mod.is_dir():
            if journal.get("keep_previous_export"):  # an imported edit has no project: keep its export
                keep = Path(edits) / ".replaced" / f"{name}.{tx}"
                keep.parent.mkdir(parents=True, exist_ok=True)
                os.replace(old_mod, keep)
            else:
                shutil.rmtree(old_mod)
        result = "published"
    else:  # a staged file is missing or damaged: keep the previous edit as a whole
        if old_mod.is_dir():
            if final_mod.exists():
                shutil.rmtree(final_mod)
            os.replace(old_mod, final_mod)
        if previous_blend.is_file():
            if final_blend.exists():
                final_blend.unlink()
            os.replace(previous_blend, final_blend)
        result = "rolled-back"
    (folder / "commit.json").unlink()
    if staged_mod is not None and staged_mod.is_dir():
        shutil.rmtree(staged_mod)
    shutil.rmtree(folder, ignore_errors=True)
    return result


def finish_pending(edits: Path, mods: Path, keep: str | None = None) -> list[str]:
    """Complete (or undo as a whole) saves interrupted after their journal was written, and
    drop staging that no live editor owns. Call with publishing() held."""
    done = []
    saving = Path(edits) / ".saving"
    for path in sorted(saving.glob("*/commit.json")):
        journal = _read(path, None)
        if not isinstance(journal, dict) or not {"name", "tx", "folder", "blend_sha"} <= set(journal):
            raise EditError(f"Unreadable save journal {path}; it was kept for inspection.")
        done.append(f"{journal['name']}: {_complete(edits, mods, journal)}")
    for folder in sorted(p for p in saving.glob("*.*") if p.is_dir() and not (p / "commit.json").exists()):
        name, _, tx = folder.name.rpartition(".")
        if name and str(folder) != keep and lock_holder(edits, name) is None:
            discard({"folder": str(folder), "mod": str(Path(mods) / f"{name}.{tx}.saving")})
    return done


def commit(edits: Path, mods: Path, txn: dict, base_revision: str, pid: int | None = None, timeout: float = 5) -> dict:
    """Publish a staged save (transaction()) as the edit's saved project and export.

    Refuses, keeping the previous edit, if this process does not hold the edit's reservation,
    if the saved edit changed after this editor opened it, or if Studio is preparing."""
    edits, mods = Path(edits), Path(mods)
    name = txn["name"]
    try:
        with publishing(edits, timeout=timeout):
            finish_pending(edits, mods, keep=txn["folder"])
            staged_blend, staged_mod = Path(txn["blend"]), Path(txn["mod"])
            if not staged_blend.is_file() or staged_blend.stat().st_size == 0 or not isinstance(_read(staged_mod / "mod.json"), dict):
                raise EditError("The save did not finish writing; the previous edit was kept.")
            if pid is not None:
                data = _read(_lock_file(edits, name), None)
                if not isinstance(data, dict) or data.get("pid") != pid:
                    raise EditLocked("This window no longer holds this character edit (it was reset, replaced or opened "
                                     "elsewhere); the save was not applied.")
            if not base_revision or revision(edits, mods, name) != base_revision:
                raise EditConflict("This character edit was changed elsewhere after you opened it (another window, an "
                                   "import or a reset), or this window was not opened by Studio. The save was not applied.")
            current = mods / name
            unchanged = current.is_dir() and same_build_inputs(current, staged_mod)
            if unchanged:
                shutil.rmtree(staged_mod)
            journal = {**txn, "mod": None if unchanged else str(staged_mod), "blend_sha": _sha(staged_blend),
                       "mod_sha": None if unchanged else _sha(staged_mod / "mod.json"),
                       "keep_previous_export": current.is_dir() and not unchanged and not (edits / f"{name}.blend").is_file()}
            _write(Path(txn["folder"]) / "commit.json", journal)
            outcome = _complete(edits, mods, journal)
    except TimeoutError:
        discard(txn)
        raise EditError("Studio is preparing or changing the library. Your changes are still in this window; save again in a moment.")
    except Exception:
        discard(txn)
        raise
    if outcome != "published":
        raise EditError("The save could not be completed; the previous edit was kept.")
    return {"revision": revision(edits, mods, name), "build_changed": not unchanged}


def pending_saves(edits: Path) -> list[str]:
    """Edits whose save is being written or published by a live editor."""
    out = set()
    for folder in (Path(edits) / ".saving").glob("*.*"):
        if folder.is_dir():
            name = folder.name.rpartition(".")[0]
            # Only a live editor's save is in flight; a journal whose editor died is an interrupted
            # publication that finish_pending() completes, so it never makes Studio wait.
            if name and lock_holder(edits, name) is not None:
                out.add(name)
    return sorted(out)


def wait_for_saves(edits: Path, timeout: float, poll: float = 0.25, clock=None, sleep=None) -> list[str]:
    """Wait (without holding any lock) until no save is in flight; returns those still pending."""
    import time as _time
    clock, sleep = clock or _time.monotonic, sleep or _time.sleep
    deadline = clock() + timeout
    while True:
        pending = pending_saves(edits)
        if not pending or clock() >= deadline:
            return pending
        sleep(poll)


def kept_since(edits: Path, since: float) -> list[dict]:
    """Working copies kept after a failed save (keep_working_copy) since `since` (epoch seconds)."""
    out = []
    for note in sorted((Path(edits) / ".unsaved-kept").glob("*.txt")):
        try:
            stamp = note.stat().st_mtime
            if stamp > since:
                out.append({"file": str(note.with_suffix(".blend")), "reason": note.read_text("utf-8", errors="replace"), "time": stamp})
        except OSError:
            pass
    return out


def keep_working_copy(edits: Path, name: str, source: Path, reason: str) -> Path | None:
    """Keep a working copy that holds work not in the saved edit (a failed save, or a session
    that ended without saving) before it would be replaced."""
    import datetime
    source = Path(source)
    if not source.is_file():
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    target = Path(edits) / ".unsaved-kept" / f"{name}-{stamp}.blend"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    target.with_suffix(".txt").write_text(reason, "utf-8")
    return target
