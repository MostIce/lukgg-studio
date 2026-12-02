"""Build-aware Studio recovery after an official client update during a session.

Same client build (or a journal whose build is unknown): the normal restore runs unchanged, and
anything it cannot restore stays blocked.

Changed client build: nothing is written until every journaled resource has been classified
against the current client manifests, read once and verified against their .hash files:
- the live file is the journaled original, and the new build still uses identical content or no
  longer lists it;
- Studio content is still present and the backup is valid for the new build (or the new build
  no longer lists the file): it is restored, guarded against concurrent replacement;
- the live bundle matches the current manifest;
- an old-build manifest, or a bundle the current manifest dropped, is absent;
- the official core built the file, its verified original backup is current for the new build.
Anything else (stale old-build content, Studio content where the new build needs newer data,
unknown content, a still-required missing file, an ambiguous or unreadable client) blocks with
no writes. The decision is re-verified immediately before any write. The journal is then
archived, never deleted; the directory rename is the commit, so retirement is resumable.
"""
from __future__ import annotations

import datetime
import errno
import hashlib
import json
import os
import re
import time
import uuid
import zlib
from pathlib import Path

from ap_modding import studio_installer as installer

MANIFEST_NAME = re.compile(r"0release_([a-z_]+)_(\d+)\.(bytes|hash)")
TRANSITION = ("current-build", "retired-manifest", "retired-bundle", "restore")
LAUNCHER_HINT = ("Open the official launcher, let it finish updating or verifying the game, close it, "
                 "then use Restore again.")


class RecoveryBlocked(RuntimeError):
    """The journal cannot be restored or retired safely; it stays in place unchanged."""


def describe(rel: str) -> tuple[str, str, str]:
    """(package, 'manifest' | 'bundle', file name) for a journaled resource path."""
    parts = rel.split("/")
    if parts[1] == ".res":
        return parts[2], "manifest" if parts[3] == "ManifestFiles" else "bundle", parts[-1]
    return parts[3], "bundle", parts[-1]  # StreamingAssets/.res/<package>/...


def _client(install):
    """Per-package client identity, problems, and pack fingerprints from the same verified bytes."""
    from ap_modding.yoo_manifest import Manifest

    identity, problems, fingerprints = {}, [], {}
    root = Path(install.root) / "AzurPromiliaJP_Data" / ".res"
    folders = sorted(p for p in root.iterdir() if (p / "ManifestFiles").is_dir()) if root.is_dir() else []
    for folder in folders:
        package = folder.name
        found = sorted((folder / "ManifestFiles").glob("0release_*.bytes"))
        if len(found) != 1:
            problems.append(f"{package}: expected one client manifest, found {len(found)}")
            continue
        manifest = found[0]
        match = MANIFEST_NAME.fullmatch(manifest.name)
        if not match or match.group(1) != package:
            problems.append(f"{package}: unexpected manifest name {manifest.name}")
            continue
        try:
            data = manifest.read_bytes()
            recorded = manifest.with_suffix(".hash").read_text("ascii").strip().lower()
            parsed = Manifest.parse(data)
        except Exception as error:  # unreadable, truncated or foreign data
            problems.append(f"{package}: manifest is unreadable ({type(error).__name__})")
            continue
        if hashlib.md5(data).hexdigest() != recorded:
            problems.append(f"{package}: manifest does not match its .hash file")
            continue
        if parsed.package_name != package or parsed.package_version != match.group(2):
            problems.append(f"{package}: manifest contents do not match its name")
            continue
        identity[package] = {"version": match.group(2), "manifest": manifest.name, "md5": recorded}
        fingerprints[package] = parsed.pack_fingerprints()
    if "default_package" not in identity and not any(p.startswith("default_package") for p in problems):
        problems.append("default_package: no client manifest")
    return identity, problems, fingerprints


def client_identity(install) -> tuple[dict, list[str]]:
    identity, problems, _ = _client(install)
    return identity, problems


def journal_build(index: dict) -> tuple[dict, list[str]]:
    """{package: version} for every package the journal touches, or problems explaining why not."""
    packages = sorted({describe(f["path"])[0] for f in index["files"]})
    inferred, problems = {}, []
    for f in index["files"]:
        package, kind, name = describe(f["path"])
        match = MANIFEST_NAME.fullmatch(name) if kind == "manifest" else None
        if match:
            if inferred.get(package, match.group(2)) != match.group(2):
                problems.append(f"{package}: the journal lists manifests from more than one build")
            inferred[package] = match.group(2)
    if "client" in index:  # journals from 0.9: the install-time snapshot is authoritative
        recorded = {p: v.get("version") for p, v in (index.get("client") or {}).items() if isinstance(v, dict)}
        ambiguous = {str(p).split(":", 1)[0] for p in index.get("client_problems") or []}
        for package in packages:
            if package in ambiguous or package not in recorded:
                problems.append(f"{package}: the client was ambiguous when this session started")
            elif package in inferred and inferred[package] != recorded[package]:
                problems.append(f"{package}: the journal's recorded build disagrees with its manifests")
        old = {p: recorded[p] for p in packages if p in recorded}
    else:  # older journals: only journaled manifest names identify the build
        old = {p: inferred[p] for p in packages if p in inferred}
        problems += [f"{p}: the journal does not record this package's client build"
                     for p in packages if p not in inferred]
    return old, problems


def _fingerprint(path: Path) -> tuple[int, int]:
    crc, size = 0, 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            crc = zlib.crc32(block, crc)
            size += len(block)
    return size, crc


def _core_backup(install, target, sha):
    """The official core's verified original if it built `sha` at `target`, else (None, reason)."""
    from ap_modding.studio_source import core_path, core_record
    try:
        record = core_record(install, target)
    except (OSError, ValueError) as error:
        return None, f"official core state is unreadable ({type(error).__name__})"
    if not record:
        return None, None
    if sha != record.get("builtSha"):
        return None, "official core ownership conflict: content matches neither Studio, the core nor the current client"
    root = (core_path() / "data/backups").resolve()
    backup = (root.parent / str(record.get("backup", ""))).resolve()
    if not backup.is_relative_to(root) or not backup.is_file():
        return None, "official core backup is missing"
    if installer.sha256_file(backup) != record.get("originalSha"):
        return None, "official core backup is damaged"
    return backup, None


def assess(install, index: dict) -> dict:
    """Read-only classification. mode: 'same', 'unknown' or 'transition'."""
    old, problems = journal_build(index)
    current, client_problems, fingerprints = _client(install)
    changed, uncertain = set(), set()
    for package, version in old.items():
        now = current.get(package)
        if now is None:
            uncertain.add(package)
            if not any(p.startswith(package + ":") for p in client_problems):
                problems.append(f"{package}: no current client manifest")
        elif not (str(version).isdigit() and now["version"].isdigit()):
            uncertain.add(package)
            problems.append(f"{package}: unreadable build number")
        elif int(now["version"]) < int(version):
            uncertain.add(package)
            problems.append(f"{package}: client build went backwards ({version} -> {now['version']})")
        elif now["version"] != version:
            changed.add(package)
    if not old and not problems:
        problems.append("The journal does not record its client build.")
    mode = "transition" if changed or uncertain else ("same" if old and not problems else "unknown")
    if mode != "transition":
        return {"mode": mode, "retirable": False, "from": old, "problems": problems,
                "to": {p: v["version"] for p, v in current.items()}, "changed": [], "files": [],
                "client": current}
    problems += ["Client update incomplete or unreadable: " + p for p in client_problems]
    backup_dir = installer.backup_dir(install)
    rows = []
    for i, f in enumerate(index["files"]):
        rel = f["path"]
        target = installer.target_path(install, rel)
        package, kind, name = describe(rel)
        changed_package = package in changed
        listed = fingerprints.get(package, {}).get(name[:-2]) if kind == "bundle" else None
        sha = installer.sha256_file(target) if target.exists() else None
        state, reason = None, None
        if kind == "manifest":
            match = MANIFEST_NAME.fullmatch(name)
            if sha is None:
                if changed_package and match and match.group(2) == old.get(package):
                    state = "retired-manifest"
                else:
                    reason = "missing manifest does not belong to the superseded build"
            elif changed_package:
                reason = "an old-build manifest is still present beside the updated client"
            elif sha == f["sha256_original"]:
                state = "original"
            elif sha == f["sha256_new"]:
                state = "restore"
            else:
                core, reason = _core_backup(install, target, sha)
                state = "official-core" if core else None
                reason = reason or (None if core else "unknown manifest content")
        elif sha == f["sha256_original"]:
            if not changed_package or listed is None or _fingerprint(target) == listed:
                state = "original"
            else:
                reason = "still holds old-build content, but the updated client needs a newer file"
        elif sha == f["sha256_new"]:
            saved = backup_dir / "files" / str(i)
            if not saved.is_file() or installer.sha256_file(saved) != f["sha256_original"]:
                reason = "Studio content is present and its recovery backup is missing or damaged"
            elif not changed_package or listed is None or _fingerprint(saved) == listed:
                state = "restore"
            else:
                reason = "Studio content is present where the updated client needs a newer file"
        elif sha is None:
            if not changed_package:
                reason = "missing, but its package did not change build"
            elif listed is not None:
                reason = "missing, but the current client manifest still requires it"
            else:
                state = "retired-bundle"
        elif changed_package and listed is not None and _fingerprint(target) == listed:
            state = "current-build"
        else:
            core, reason = _core_backup(install, target, sha)
            if core and (listed is None or _fingerprint(core) == listed):
                state = "official-core"
            elif core:
                reason = "official core backup does not match the current client"
            else:
                reason = reason or "unknown content matches neither Studio's records nor the current client"
        if reason:
            problems.append(f"{rel}: {reason}")
        rows.append({"path": rel, "index": i, "state": state or "blocked", "sha": sha,
                     **({"reason": reason} if reason else {})})
    retirable = not problems and any(r["state"] in TRANSITION for r in rows)
    return {"mode": mode, "retirable": retirable, "from": old, "to": {p: v["version"] for p, v in current.items()},
            "changed": sorted(changed), "files": rows, "problems": problems, "client": current}


def diagnostic(result: dict, backup: Path) -> str:
    shown = result["problems"][:4]
    more = len(result["problems"]) - len(shown)
    return ("Studio recovery is blocked; the recovery originals were kept in " + str(backup) + ". "
            + " ".join(shown) + (f" (+{more} more)" if more > 0 else "") + " " + LAUNCHER_HINT)


def _write_json(path: Path, value) -> None:
    temporary = path.with_name(path.name + f".{uuid.uuid4().hex}.writing")
    try:
        temporary.write_text(json.dumps(value, indent=2), "utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _before_swap(target: Path) -> None:
    """Test seam: the last point before a guarded restore replaces `target`."""


def _guarded_restore(source: Path, target: Path, live_sha: str, original_sha: str) -> None:
    temporary = target.with_name(target.name + ".studio-tmp")
    try:
        import shutil
        shutil.copy2(source, temporary)
        if installer.sha256_file(temporary) != original_sha:
            raise RecoveryBlocked(f"Recovery backup verification failed for {target.name}; the journal was kept.")
        _before_swap(target)
        if not target.exists() or installer.sha256_file(target) != live_sha:
            raise RecoveryBlocked(f"{target.name} changed during recovery; the newer file and the journal were kept.")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def _decision(result):
    return ([(r["path"], r["state"], r["sha"]) for r in result["files"]],
            {p: v["md5"] for p, v in result["client"].items()})


def _archive(backup: Path, record: dict) -> Path:
    _write_json(backup / "retirement.json", record)
    root = backup.parent.with_name("game-backups-retired")
    root.mkdir(parents=True, exist_ok=True)
    for attempt in range(6):
        destination = root / f"{backup.name}-{datetime.datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
        try:
            os.rename(backup, destination)  # atomic on one volume; never replaces an existing archive
            return destination
        except FileExistsError:
            continue
        except PermissionError:  # a handle without delete sharing; usually transient
            if attempt == 5:
                break
            time.sleep(0.5)
        except OSError as error:
            if error.errno == errno.EXDEV or getattr(error, "winerror", None) == 17:
                raise RecoveryBlocked(f"The recovery archive is on another volume; the journal was kept in {backup}.") from error
            raise RecoveryBlocked(f"The recovery journal could not be archived ({error}); it was kept in {backup}.") from error
    raise RecoveryBlocked(f"The recovery journal is in use and could not be archived; it was kept in {backup}. "
                          "Close programs that may have it open, then use Restore again.")


def restore_or_retire(install, log=print) -> dict:
    """Restore normally for an unchanged client; retire only what a verified client update superseded."""
    installer.require_closed()
    backup = installer.backup_dir(install)
    try:
        index = installer.read_index(install)
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RecoveryBlocked(f"The Studio recovery journal is unreadable or invalid ({type(error).__name__}); "
                              f"it was kept in {backup}.") from error
    result = assess(install, index) if index is not None else {"mode": "unknown", "problems": []}
    if result["mode"] != "transition":
        restored, skipped = installer.restore_mod(install)
        if not skipped:
            return {"restored": restored, "retired": None}
        reasons = result["problems"] or ["The client build did not change, so missing or changed resources are unexpected."]
        reasons += [f"{path}: changed or missing outside Studio" for path in skipped]
        raise RecoveryBlocked(diagnostic({**result, "problems": reasons}, backup))
    if not result["retirable"]:
        raise RecoveryBlocked(diagnostic(result, backup))
    # Commit: re-verify process closure and every piece of evidence, then write.
    installer.require_closed()
    if _decision(assess(install, index)) != _decision(result):
        raise RecoveryBlocked(f"Game resources changed while Studio was checking them; the journal was kept in {backup}. "
                              + LAUNCHER_HINT)
    restored = []
    for row in result["files"]:
        if row["state"] == "restore":
            f = index["files"][row["index"]]
            _guarded_restore(backup / "files" / str(row["index"]), installer.target_path(install, f["path"]),
                             f["sha256_new"], f["sha256_original"])
            restored.append(f["path"])
    installer.require_closed()
    record = {"schema": 1, "reason": "official client update during a Studio session",
              "retiredAt": datetime.datetime.now().isoformat(timespec="seconds"), "from": result["from"],
              "to": result["to"], "changed": result["changed"],
              "files": [{k: v for k, v in r.items() if k != "index"} for r in result["files"]]}
    destination = _archive(backup, record)
    retired = {**record, "archive": str(destination)}
    try:  # committed: a logging failure must not report the moved journal as outstanding
        builds = ", ".join(f"{p} {result['from'].get(p)} -> {result['to'].get(p)}" for p in result["changed"])
        log(f"Client updated during the session ({builds}). Studio changes are no longer present; "
            f"the superseded recovery journal was archived to {destination}.")
    except Exception:
        pass
    return {"restored": restored, "retired": retired}
