"""Protect the official LUK.GG core's verified originals while Studio's session files are live.

Why (alpha.4 incident, 2026-12-01): the core judges the default_package manifest "untouched" when
its sibling .hash matches. Studio writes both, so an official launcher started during a Studio
session saved Studio's manifest over the core's verified backup, and the core and Studio then
refused to work ("saved original ... is missing or damaged").

Mechanism, all local and reversible:
- protect(): before Studio applies files, every backup the core records is verified against its
  recorded originalSha, copied into Studio's guard folder (verified again) and made read-only. The
  core's atomic write (temp file + rename) then fails with EPERM instead of replacing it. A backup
  that does not verify refuses the session: Studio never starts on top of an unverified original.
- Manifest coverage (Codex review): every manifest Studio stages is covered even when the core keeps
  no state row for it. An existing backup at the core's backup path is snapshotted and locked; a
  missing one gets a temporary placeholder folder there, so the core's rename fails instead of
  creating a backup from Studio's manifest.
- release(): after Studio's files are restored, the read-only flags Studio set are cleared and
  each backup is re-verified. If one changed while the core's record still names the original
  Studio saved, the verified copy is put back (the changed copy is kept in the guard archive).
  An "original" equal to a file Studio staged is never accepted. Anything else is persisted as
  unresolved, reported, and blocks the next session until it is resolved; the guard is never reused.
- Every path in the guard record is re-validated against the current core backup folder before use.

Never imported by builder modules (not a build input)."""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import stat
from pathlib import Path

from ap_modding import installer

SCHEMA = 2  # 2: bound to the core folder, manifest coverage, persisted unresolved state


class CoreGuardError(RuntimeError):
    pass


REPAIR = ("Close the game and the official launcher. If the official launcher also reports the file, "
          "use the game's resource check (Settings > Other > Resource Integrity) or the launcher's "
          "Full Repair, then open Studio again.")


def guard_dir(install) -> Path:
    backup = installer.backup_dir(install)
    return backup.with_name(backup.name + ".core-guard")


def _core():
    from ap_modding.studio_source import core_path
    return core_path()


def _state(install) -> dict | None:
    from ap_modding.workspace_lock import shared_text
    try:
        state = json.loads(shared_text(_core() / "data" / "state.json"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise CoreGuardError(f"The official LUK.GG state could not be read ({type(error).__name__}). {REPAIR}") from error
    root = state.get("gameDir")
    if not root or os.path.normcase(str(Path(root).resolve())) != os.path.normcase(str(install.root.resolve())):
        return None
    return state


def _backup_path(record: dict) -> Path:
    root = (_core() / "data" / "backups").resolve()
    backup = (root.parent / str(record.get("backup", ""))).resolve()
    if not backup.is_relative_to(root):
        raise CoreGuardError("The official LUK.GG state names a backup outside its backup folder.")
    return backup


def records(install) -> list[dict]:
    """[{file, backup, originalSha, builtSha}] for the core's files in this game installation."""
    state = _state(install)
    if not state:
        return []
    out = []
    for name, record in sorted((state.get("files") or {}).items()):
        if not isinstance(record, dict) or not record.get("backup") or not record.get("originalSha"):
            continue
        out.append({"file": name, "backup": _backup_path(record), "originalSha": record["originalSha"],
                    "builtSha": record.get("builtSha")})
    return out


def _sha(path: Path) -> str | None:
    try:
        return installer.sha256_file(path)
    except FileNotFoundError:
        return None


def problems(install) -> list[str]:
    """Read-only: a core backup the core would need (its game file holds the core's build) but
    that is missing or no longer its recorded original. Empty when the core is not in use."""
    from ap_modding.studio_source import digest
    out = []
    for r in records(install):
        target = Path(r["file"])
        try:
            current = installer.original_path(install, target)
            if digest(current) != r["builtSha"]:
                continue
        except FileNotFoundError:
            continue
        backup = r["backup"]
        try:
            ok = backup.is_file() and digest(backup) == r["originalSha"]
        except FileNotFoundError:
            ok = False
        if not ok:
            out.append(Path(r["file"]).name)
    return out


def _readonly(path: Path) -> bool:
    return not (path.stat().st_mode & stat.S_IWRITE)


def _set_readonly(path: Path, value: bool) -> None:
    mode = path.stat().st_mode
    os.chmod(path, (mode & ~stat.S_IWRITE) if value else (mode | stat.S_IWRITE))


def _write_json(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value, indent=1), "utf-8")
    os.replace(tmp, path)


def _backups_root() -> Path:
    return (_core() / "data" / "backups").resolve()


def _norm(path) -> str:
    return os.path.normcase(str(path))


def read_guard(install) -> dict | None:
    path = guard_dir(install) / "guard.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise CoreGuardError(f"Studio's core-backup guard record is unreadable; it was kept in {path.parent}.") from error
    if data.get("schema") != SCHEMA or not isinstance(data.get("files"), list) or not isinstance(data.get("placeholders", []), list):
        raise CoreGuardError(f"Studio's core-backup guard record is invalid; it was kept in {path.parent}. {REPAIR}")
    return data


def unresolved(install) -> list[str]:
    """Problems a previous release could not resolve (persisted; block the next session)."""
    try:
        guard = read_guard(install)
    except CoreGuardError as error:
        return [str(error)]
    if guard and guard.get("state") == "unresolved":
        return list(guard.get("issues") or ["an earlier session's core-backup check did not finish"])
    return []


def _remove_tree(path: Path) -> None:
    """Remove a folder of Studio's own (read-only copies included)."""
    if not path.exists():
        return
    for folder, _, names in os.walk(path):
        for n in names:
            try:
                os.chmod(os.path.join(folder, n), stat.S_IREAD | stat.S_IWRITE)
            except OSError:
                pass
    shutil.rmtree(path)


def _staged_manifests(plan: dict | None) -> list[tuple[str, str]]:
    """(package, manifest file name) for every manifest a Studio stage writes."""
    out = []
    for f in (plan or {}).get("files", []) if isinstance(plan, dict) else []:
        parts = str(f.get("path", "")).split("/")
        if len(parts) >= 3 and parts[-2] == "ManifestFiles" and parts[-1].endswith(".bytes") and parts[-1].startswith("0release_"):
            pkg = parts[-3]
            if re.fullmatch(r"[a-z_]{1,64}", pkg) and re.fullmatch(r"0release_[a-z_]+_\d+\.bytes", parts[-1]):
                out.append((pkg, parts[-1]))
    return sorted(set(out))


def protect(install, log=print, plan: dict | None = None) -> dict | None:
    """Snapshot and lock the core's backups (and cover the manifests ``plan`` stages) for a session.
    A guard left by an earlier session is released first; an unresolved one refuses the session."""
    if read_guard(install) is not None:
        if installer.recovery_pending(install):
            raise CoreGuardError("Studio's earlier session still has game files to restore. Use Restore game files first.")
        outcome = release(install, log)
        if not outcome["released"]:
            raise CoreGuardError("An earlier session's official LUK.GG backup check is unresolved: " + "; ".join(outcome["problems"]) + ". " + REPAIR)
    folder = guard_dir(install)
    _remove_tree(folder.with_name(folder.name + ".preparing"))  # an interrupted protect()
    state = _state(install)
    if not state:
        return None
    root = _backups_root()
    rows = records(install)
    for r in rows:
        if _sha(r["backup"]) != r["originalSha"]:
            raise CoreGuardError(f"The official LUK.GG saved original of {Path(r['file']).name} is missing or damaged, "
                                 f"so Studio will not change game files. {REPAIR}")
    staged = sorted({f["sha256_new"] for f in (plan or {}).get("files", []) if isinstance(f, dict) and f.get("sha256_new")})
    recorded = {_norm(r["backup"]) for r in rows}
    targets = [{"file": r["file"], "backup": r["backup"], "sha256": r["originalSha"], "kind": "recorded"} for r in rows]
    placeholders = []
    for pkg, name in _staged_manifests(plan):
        backup = (root / pkg / name).resolve()
        if not backup.is_relative_to(root) or _norm(backup) in recorded:
            continue
        if backup.is_file():
            sha = _sha(backup)
            if sha in staged:
                raise CoreGuardError(f"The official LUK.GG backup of {name} holds a file Studio built, not the game's original. {REPAIR}")
            targets.append({"file": name, "backup": backup, "sha256": sha, "kind": "unrecorded"})
        elif not backup.exists():
            placeholders.append(backup)
    if not targets and not placeholders:
        return None
    tmp = folder.with_name(folder.name + ".preparing")
    (tmp / "files").mkdir(parents=True)
    entries = []
    try:
        for i, t in enumerate(targets):
            copy = tmp / "files" / str(i)
            shutil.copy2(t["backup"], copy)
            if _sha(copy) != t["sha256"]:
                raise CoreGuardError(f"Copy verification failed for {Path(t['file']).name}.")
            os.chmod(copy, stat.S_IREAD)
            entries.append({"file": t["file"], "backup": str(Path(t["backup"]).relative_to(root)), "sha256": t["sha256"],
                            "kind": t["kind"], "wasReadOnly": _readonly(t["backup"]), "copy": str(i)})
        _write_json(tmp / "guard.json", {"schema": SCHEMA, "state": "active", "gameRoot": _norm(install.root.resolve()),
                                         "coreBackups": _norm(root), "created": datetime.datetime.now().isoformat(timespec="seconds"),
                                         "files": entries, "staged": staged,
                                         "placeholders": [str(b.relative_to(root)) for b in placeholders]})
        if folder.exists():
            raise CoreGuardError(f"An unfinished core-backup guard exists in {folder}; it was kept.")
        os.replace(tmp, folder)
    except Exception:
        try:
            _remove_tree(tmp)
        except OSError:
            pass
        raise
    locked = 0
    for e in entries:
        if not e["wasReadOnly"]:
            _set_readonly(root / e["backup"], True)
            locked += 1
    for b in placeholders:
        b.mkdir(parents=True)
    log(f"Protected {len(entries)} official LUK.GG backup(s) for this session ({locked} set read-only, "
        f"{len(placeholders)} manifest placeholder(s)).")
    return read_guard(install)


def _safe_backup(root: Path, rel) -> Path | None:
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or ":" in rel:
        return None
    path = (root / rel).resolve()
    return path if path.is_relative_to(root) and path != root else None


def release(install, log=print) -> dict:
    """Unlock, re-verify and (only when provably safe) repair the core's backups; then drop the guard.
    Unresolved problems are written into the guard (state "unresolved") and reported."""
    guard = read_guard(install)
    if guard is None:
        return {"released": False, "repaired": [], "problems": []}
    folder = guard_dir(install)
    root = _backups_root()
    if guard.get("coreBackups") != _norm(root) or guard.get("gameRoot") != _norm(install.root.resolve()):
        issues = ["the guard belongs to another LUK.GG core or game folder; nothing was changed"]
        _write_json(folder / "guard.json", {**guard, "state": "unresolved", "issues": issues})
        log("Official LUK.GG backups need attention: " + issues[0] + f". Studio's guard was kept in {folder}.")
        return {"released": False, "repaired": [], "problems": issues}
    staged = set(guard.get("staged") or [])
    current = {_norm(r["backup"]): r for r in records(install)}
    repaired, issues = [], []
    for e in guard["files"]:
        name = Path(str(e.get("file", ""))).name or "backup"
        backup = _safe_backup(root, e.get("backup"))
        copy_id = str(e.get("copy", ""))
        if backup is None or not copy_id.isdigit():
            issues.append(f"{name}: invalid guard entry; nothing was changed")
            continue
        try:
            if backup.is_file() and not e.get("wasReadOnly"):
                _set_readonly(backup, False)
        except OSError as error:
            issues.append(f"{name}: read-only flag could not be cleared ({error.strerror or error})")
            continue
        now = _sha(backup)
        record = current.get(_norm(backup))
        if record and record["originalSha"] in staged:
            issues.append(f"{name}: the official core recorded a file Studio built as the original; left unchanged")
            continue
        if now == e["sha256"]:
            continue
        if e.get("kind") == "recorded":
            if not record or record["originalSha"] != e["sha256"]:
                issues.append(f"{name}: the official core recorded a different original during the session; left unchanged")
                continue
        elif now not in staged:  # unrecorded backup changed to something other than Studio's file
            issues.append(f"{name}: the official core replaced this backup during the session; left unchanged")
            continue
        copy = folder / "files" / copy_id
        if _sha(copy) != e["sha256"]:
            issues.append(f"{name}: Studio's protected copy is damaged; left unchanged")
            continue
        if backup.exists():
            damaged = folder / "replaced" / copy_id
            damaged.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup, damaged)
        tmp = backup.with_name(backup.name + ".studio-tmp")
        try:
            shutil.copyfile(copy, tmp)
            os.chmod(tmp, stat.S_IREAD | stat.S_IWRITE)
            if _sha(tmp) != e["sha256"]:
                raise CoreGuardError(f"Copy verification failed for {name}.")
            os.replace(tmp, backup)
        finally:
            tmp.unlink(missing_ok=True)
        repaired.append(name)
        log(f"Repaired the official LUK.GG backup of {name} from Studio's verified copy "
            f"(it was replaced during the session; the replaced copy is kept in {folder / 'replaced'}).")
    for rel in guard.get("placeholders", []):
        holder = _safe_backup(root, rel)
        if holder is None:
            issues.append("invalid placeholder entry; nothing was changed")
            continue
        try:
            if holder.is_dir():
                holder.rmdir()  # only an empty folder Studio made; anything else is left alone
        except OSError as error:
            issues.append(f"{holder.name}: Studio's placeholder could not be removed ({error.strerror or error})")
    if issues:
        _write_json(folder / "guard.json", {**guard, "state": "unresolved", "issues": issues})
        log("Official LUK.GG backups need attention: " + "; ".join(issues) + f". Studio's guard was kept in {folder}.")
        return {"released": False, "repaired": repaired, "problems": issues}
    if (folder / "replaced").exists():
        # Evidence of a repair is kept beside Studio's retired recovery journals, outside
        # game-backups (an entry there means "recovery outstanding" to Restore and to release switches).
        retired = folder.parent.with_name("game-backups-retired")
        retired.mkdir(parents=True, exist_ok=True)
        archive = retired / (folder.name + "-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.replace(folder, archive)
    else:
        _remove_tree(folder)
    return {"released": True, "repaired": repaired, "problems": []}


def settle(install, log=print) -> dict | None:
    """Release a guard left by an ended session (e.g. Studio closed or crashed) once Studio's own
    files are restored and neither the game nor the official launcher runs. An interrupted
    protect() leaves only a .preparing folder of Studio's copies: it is removed."""
    folder = guard_dir(install)
    if read_guard(install) is None:
        try:
            _remove_tree(folder.with_name(folder.name + ".preparing"))
        except OSError:
            pass
        return None
    if installer.recovery_pending(install) or installer.game_running() or installer.launcher_running():
        return None
    return release(install, log)
