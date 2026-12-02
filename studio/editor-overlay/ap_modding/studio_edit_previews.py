"""Static front/back previews of saved edits (0.1.0-alpha.3). Not a builder module.

* **Separate cache:** ``workspace/launcher/edit-previews/`` and ``edit-previews.json``; the original
  reference gallery (``preview-gallery.json``) is never written.
* **Identity:** the edit's name and its *revision*: a digest of the published ``.blend``, its
  ``mod.json``, the outfit's original reference entry (parts, packs, framing) and the render recipe
  (``render_edit.py``, the material exporter and RENDER_VERSION). A new Blender save, a changed
  reference or a new renderer is a new revision; Prepare, selections and builds are not involved.
* **Queue and worker:** ``edit-preview-queue.json`` lists the edits to render in priority order (a
  shared donor once). One worker at a time, identified by holding ``edit-preview-worker.lock`` (not
  by a process ID). A job stays in the queue until it is finished, so a crashed worker's job is
  taken by the next one. After releasing its lock the worker checks the queue again, so work queued
  during its shutdown is never stranded. Blender runs with a time limit.
* **Consistency (Codex review):** the project is copied and, at the end, the result is checked and
  published under the publication lock and then the queue lock (always in that order); a result for
  an older save is discarded and the edit queued again. Failures are recorded against the revision
  that was attempted. A preview whose original reference is not ready yet waits ("deferred") and is
  queued again as soon as the reference exists. Other failures are retried after RETRY_AFTER.
* **Reset / removal:** an edit that left the library (checked while no save is being published) loses
  its entry and images, so its outfit shows the original reference again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WORKSPACE = REPO / "workspace"
RENDER_VERSION = 1
RETRY_AFTER = 600  # seconds before a failed revision is tried again on request (a transient cause)
RENDER_TIMEOUT = 600  # seconds one Blender render may take
DEFERRED = "The outfit's original reference is not ready yet; the edit preview follows it"
SAFE = re.compile(r"[A-Za-z0-9_.-]{1,120}")


def _paths(workspace):
    launcher = Path(workspace) / "launcher"
    return {"index": launcher / "edit-previews.json", "queue": launcher / "edit-preview-queue.json",
            "folder": launcher / "edit-previews", "queue_lock": launcher / "edit-preview-queue.lock",
            "worker_lock": launcher / "edit-preview-worker.lock", "mods": Path(workspace) / "mods",
            "edits": Path(workspace) / "edits", "work": Path(workspace) / "cache/edit-preview-work",
            "gallery": launcher / "preview-gallery.json"}


def _read(path, default):
    """JSON that other processes replace atomically (shared read: never blocks their os.replace)."""
    try:
        from ap_modding.workspace_lock import shared_text
        return json.loads(shared_text(Path(path)))
    except (OSError, ValueError):
        return default


def _atomic(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:6]}.writing")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def recipe() -> str:
    """The renderer and the material exporter it uses for the game's look."""
    digest = hashlib.sha256(str(RENDER_VERSION).encode())
    for path in (REPO / "blender/render_edit.py", Path(__file__).with_name("preview_materials.py"),
                 Path(__file__).with_name("export_gltf.py")):
        digest.update(path.read_bytes() if path.is_file() else path.name.encode())
    return digest.hexdigest()[:16]


def _sources(paths, name):
    from ap_modding import studio_edits
    if not SAFE.fullmatch(name):
        raise ValueError("Invalid edit name")
    mod_file = paths["mods"] / name / "mod.json"
    mod = _read(mod_file, None)
    if not isinstance(mod, dict) or mod.get("kind") in ("outfit-swap", "character-swap"):
        return None
    blend = studio_edits.blend_for(paths["edits"], name, mod)
    if blend is None or Path(blend).resolve().parent != paths["edits"].resolve():
        return None
    return mod_file, Path(blend), mod


def _reference(paths, mod):
    """The outfit's original reference entry (None until it exists)."""
    from ap_modding.studio_slots import skin_of
    skins = {s for p in mod.get("parts", []) if (s := skin_of(p))}
    for entry in _read(paths["gallery"], {}).get("entries", {}).values():
        if entry.get("skin") in skins and entry.get("parts"):
            return entry
    return None


def revision(workspace, name, memo=None) -> str | None:
    """The edit's current revision, or None when it has no published project. ``memo`` caches the
    digest by file identity (resolved path, size, mtime, file index) so a status refresh does not
    re-read unchanged projects."""
    paths = _paths(workspace)
    found = _sources(paths, name)
    if not found:
        return None
    mod_file, blend, mod = found
    reference = _reference(paths, mod) or {}
    inputs = json.dumps([reference.get("parts"), reference.get("packs"), (reference.get("framing") or {}).get("views"),
                         recipe()], sort_keys=True)
    stats = [(str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns, p.stat().st_ino) for p in (mod_file, blend)]
    key = json.dumps([name, stats, hashlib.sha256(inputs.encode()).hexdigest()])
    if memo is not None and memo.get(name, {}).get("key") == key:
        return memo[name]["revision"]
    digest = hashlib.sha256()
    for p in (blend, mod_file):
        with p.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
    digest.update(inputs.encode())
    value = digest.hexdigest()[:24]
    if memo is not None:
        memo[name] = {"key": key, "revision": value}
    return value


def library_edits(workspace) -> list[str]:
    paths = _paths(workspace)
    out = []
    for folder in sorted(paths["mods"].glob("*")) if paths["mods"].is_dir() else []:
        if (folder / "mod.json").is_file() and folder.suffix not in (".saving", ".old") and _sources(paths, folder.name):
            out.append(folder.name)
    return out


def _owned_image(paths, name):
    folder = paths["folder"].resolve()
    target = (folder / str(name)).resolve() if name else None
    return target if target is not None and target.parent == folder else None


def _valid(paths, entry, current):
    """An entry is current only for the edit's current revision and with both images present."""
    files = [_owned_image(paths, entry.get(v)) for v in ("front", "back")]
    return bool(current and entry.get("revision") == current and all(f and f.is_file() for f in files))


def worker_running(workspace) -> bool:
    """A worker holds the worker lock for as long as it runs (a crashed one releases it)."""
    from ap_modding.workspace_lock import locked
    with locked(_paths(workspace)["worker_lock"], wait=False) as free:
        return not free


def snapshot(workspace=WORKSPACE, alive=None) -> dict:
    """For the UI: ready images per edit (current revisions only), the queue and failures, read
    together under the queue lock (the worker publishes index and queue under it)."""
    from ap_modding.workspace_lock import locked
    paths = _paths(workspace)
    with locked(paths["queue_lock"], timeout=30):
        index = _read(paths["index"], {})
        queue = _read(paths["queue"], {})
    memo = index.get("memo", {})
    entries = {}
    for name, entry in index.get("entries", {}).items():
        current = revision(workspace, name, memo)
        if _valid(paths, entry, current):
            entries[name] = {"front": str(_owned_image(paths, entry["front"])), "back": str(_owned_image(paths, entry["back"])),
                             "revision": current, "seconds": entry.get("seconds")}
    failed = {n: f for n, f in index.get("failed", {}).items() if f.get("revision") == revision(workspace, n, memo)}
    running = worker_running(workspace)
    return {"entries": entries, "pending": [n for n in queue.get("order", []) if n not in entries],
            "failed": {n: f.get("error", "") for n, f in failed.items() if not f.get("deferred")},
            "deferred": sorted(n for n, f in failed.items() if f.get("deferred")),
            "working": queue.get("current") if running else None, "workerAlive": running,
            "waiting": queue.get("waiting", "") if running else ""}


def note_waiting(workspace, text):
    """The worker waits for the game files (game running, recovery): say why, for the UI."""
    from ap_modding.workspace_lock import locked
    paths = _paths(workspace)
    with locked(paths["queue_lock"], timeout=30):
        queue = _read(paths["queue"], {})
        queue["waiting"] = text
        _atomic(paths["queue"], queue)


def request(workspace=WORKSPACE, names=None, first=None) -> list[str]:
    """Queue the edits whose preview is missing, out of date or unreadable (all library edits by
    default), ``first`` at the front; requeue deferred ones whose reference now exists. Removes
    entries of edits that left the library. Returns the queue."""
    from ap_modding import studio_edits
    from ap_modding.workspace_lock import locked
    paths = _paths(workspace)
    edits = library_edits(workspace)
    wanted = [n for n in (names if names is not None else edits) if n in edits]
    index = _read(paths["index"], {})
    memo = dict(index.get("memo", {}))
    current = {n: revision(workspace, n, memo) for n in wanted}  # hashing outside the queue lock
    # Removal is decided only while no save is being published (a save briefly moves mod.json).
    try:
        with studio_edits.publishing(paths["edits"], timeout=5):
            gone = None
            with locked(paths["queue_lock"], timeout=30):
                index = _read(paths["index"], {})
                present = set(library_edits(workspace))
                gone = [n for n in index.get("entries", {}) if n not in present]
                for name in gone:
                    for view in ("front", "back"):
                        target = _owned_image(paths, index["entries"][name].get(view))
                        if target:
                            target.unlink(missing_ok=True)
                    del index["entries"][name]
                for key in ("failed", "memo"):
                    for name in [n for n in index.get(key, {}) if n not in present]:
                        del index[key][name]
                _atomic(paths["index"], index)
    except TimeoutError:
        pass  # a save is publishing: the cleanup happens at the next request
    with locked(paths["queue_lock"], timeout=30):
        index = _read(paths["index"], {})
        index.setdefault("memo", {}).update({n: memo[n] for n in wanted if n in memo})
        entries, failed = index.setdefault("entries", {}), index.setdefault("failed", {})
        stale = []
        for name in wanted:
            rev = current.get(name)
            if not rev or _valid(paths, entries.get(name, {}), rev):
                continue
            failure = failed.get(name, {})
            if failure.get("revision") == rev:
                if failure.get("deferred"):
                    found = _sources(paths, name)
                    if not (found and _reference(paths, found[2])):
                        continue  # still waiting for the original reference
                elif time.time() - failure.get("time", 0) < RETRY_AFTER:
                    continue  # not in a loop; a later request retries it
            stale.append(name)
        queue = _read(paths["queue"], {})
        order = [n for n in queue.get("order", []) if n in edits]
        for name in stale:
            if name not in order:
                order.append(name)
        if first and first in order:
            order.remove(first)
            order.insert(0, first)
        queue["order"] = order
        _atomic(paths["queue"], queue)
        _atomic(paths["index"], index)
        return order


def _original_scale(reference) -> float | None:
    scale = (((reference or {}).get("framing") or {}).get("views") or {}).get("front", {}).get("scale")
    return float(scale) if scale else None


def _record_failure(paths, name, rev, error, deferred=False):
    from ap_modding.workspace_lock import locked
    with locked(paths["queue_lock"], timeout=30):
        index = _read(paths["index"], {})
        index.setdefault("failed", {})[name] = {"revision": rev, "time": time.time(), "deferred": deferred,
                                               "error": (str(error) or type(error).__name__)[-400:]}
        _atomic(paths["index"], index)


def render_one(workspace, name, log=print, materials=None) -> dict:
    """Render one edit's current revision and publish it unless a newer save arrived meanwhile."""
    from ap_modding import studio_edits
    from ap_modding.library import find_blender
    from ap_modding.studio_previews import checked_image
    from ap_modding.workspace_lock import locked
    paths = _paths(workspace)
    paths["work"].mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="edit-preview-", dir=paths["work"]))
    started = time.perf_counter()
    rev = None
    try:
        with studio_edits.publishing(paths["edits"], timeout=300):  # a consistent published revision
            found = _sources(paths, name)
            if not found:
                return {"name": name, "skipped": "no published project"}
            mod_file, blend, mod = found
            rev = revision(workspace, name)
            shutil.copy2(blend, temp / "edit.blend")
            reference = _reference(paths, mod)
        if not reference or materials is None:
            _record_failure(paths, name, rev, DEFERRED, deferred=True)
            log(f"Edit preview waits for its reference: {name}")
            return {"name": name, "deferred": True, "error": DEFERRED}
        materials(list(reference["parts"]), temp / "materials.glb")  # read-only, under the recovery guard
        job = {"front": str(temp / "front.png"), "back": str(temp / "back.png"), "proof": str(temp / "proof.json"),
               "variant": name, "scale": _original_scale(reference), "materials": str(temp / "materials.glb")}
        (temp / "job.json").write_text(json.dumps(job), "utf-8")
        run = subprocess.run(
            [str(find_blender()), "--background", "--factory-startup", "--disable-autoexec", str(temp / "edit.blend"),
             "--python-exit-code", "1", "--python", str(REPO / "blender/render_edit.py"), "--", str(temp / "job.json")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=RENDER_TIMEOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        if run.returncode:
            raise RuntimeError((run.stdout[-1500:] + "\n" + run.stderr[-800:]).strip() or f"Blender exited with {run.returncode}")
        proof = _read(temp / "proof.json", {})
        if proof.get("editorLoaded"):
            raise RuntimeError("The preview renderer loaded the editor")
        if not proof.get("materialsReplaced"):
            raise RuntimeError("The outfit's reference materials did not match the saved project")
        details = {view: checked_image(temp / f"{view}.png") for view in ("front", "back")}
        seconds = round(time.perf_counter() - started, 1)
        # publication lock, then queue lock: no save can land between the check and the publication
        with studio_edits.publishing(paths["edits"], timeout=300), locked(paths["queue_lock"], timeout=30):
            if revision(workspace, name) != rev:  # a newer save: this result is stale
                queue = _read(paths["queue"], {})
                if name not in queue.get("order", []) and _sources(paths, name):
                    queue.setdefault("order", []).append(name)
                    _atomic(paths["queue"], queue)
                return {"name": name, "stale": True}
            index = _read(paths["index"], {})
            entries = index.setdefault("entries", {})
            old = entries.get(name, {})
            paths["folder"].mkdir(parents=True, exist_ok=True)
            token = uuid.uuid4().hex[:10]
            entry = {"revision": rev, "seconds": seconds, "rendered": time.time(), "framing": proof}
            for view in ("front", "back"):
                target = paths["folder"] / f"{name}_{rev[:12]}_{token}_{view}.png"
                os.replace(temp / f"{view}.png", target)
                entry[view] = target.name
                entry[view + "_sha256"] = details[view]["sha256"]
            entries[name] = entry
            index.setdefault("failed", {}).pop(name, None)
            _atomic(paths["index"], index)
            for view in ("front", "back"):  # the superseded pair
                previous = _owned_image(paths, old.get(view))
                if previous and previous.name != entry[view]:
                    previous.unlink(missing_ok=True)
        log(f"Edit preview: {name} ({seconds}s)")
        return {"name": name, "seconds": seconds}
    except Exception as error:
        _record_failure(paths, name, rev, error)  # against the revision that was attempted
        log(f"Edit preview needs attention: {name}: {(str(error) or type(error).__name__)[-300:]}")
        return {"name": name, "error": str(error) or type(error).__name__}
    finally:
        if temp.resolve().is_relative_to(paths["work"].resolve()):
            shutil.rmtree(temp, ignore_errors=True)


def worker(workspace=WORKSPACE, log=print, materials=None) -> dict:
    """Render queued edits, highest priority first, until the queue is empty (one worker)."""
    from ap_modding.workspace_lock import locked
    paths = _paths(workspace)
    done = []
    attempts = 0
    while True:
        with locked(paths["worker_lock"], wait=False) as free:
            if not free:
                # another worker runs (or a status probe holds the lock for an instant)
                attempts += 1
                if attempts > 10:
                    return {"rendered": done, "message": "An edit preview worker is already running"}
                time.sleep(0.3)
                continue
            attempts = 0
            while True:
                with locked(paths["queue_lock"], timeout=30):
                    queue = _read(paths["queue"], {})
                    order = queue.get("order", [])
                    if not order:
                        queue.update(current=None, waiting="")
                        _atomic(paths["queue"], queue)
                        break
                    name = order[0]  # stays queued until finished: a crash leaves it for the next worker
                    queue.update(current=name)
                    _atomic(paths["queue"], queue)
                done.append(render_one(workspace, name, log, materials))
                with locked(paths["queue_lock"], timeout=30):
                    queue = _read(paths["queue"], {})
                    order = queue.get("order", [])
                    result = done[-1]
                    if name in order and not result.get("stale"):
                        order.remove(name)
                    elif name in order and result.get("stale"):
                        order.remove(name)
                        order.append(name)  # the newer save renders after the others
                    queue.update(order=order, current=None)
                    _atomic(paths["queue"], queue)
        # the lock is released: work queued during the shutdown above is taken now, not stranded
        with locked(paths["queue_lock"], timeout=30):
            if not _read(paths["queue"], {}).get("order"):
                return {"rendered": done}
