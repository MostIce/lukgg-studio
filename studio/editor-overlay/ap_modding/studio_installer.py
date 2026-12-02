"""Journaled asset installation. Backups live on Studio's drive."""
from __future__ import annotations
import datetime
import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path, PurePosixPath
from ap_modding.installation import GameInstall

BACKUP_DIR = ".ap-modding-backup"
GAME_EXE = "AzurPromiliaJP.exe"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def process_running(name: str) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {name}", "/FO", "CSV", "/NH"], capture_output=True,
                         check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return name.lower().encode() in (out or b"").lower()


def game_running() -> bool:
    return process_running(GAME_EXE)


LAUNCHER_EXE = "AZUPRO_JP_Gamelauncher.exe"


def _command_lines(name: str) -> list[str] | None:
    """Command lines of the processes named ``name`` (None when Windows does not say)."""
    script = ("Get-CimInstance Win32_Process -Filter \"Name='" + name + "'\" | "
              "ForEach-Object { [Console]::Out.WriteLine('>' + [string]$_.CommandLine) }")
    out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                         timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if out.returncode != 0:
        return None
    return [line[1:] for line in out.stdout.splitlines() if line.startswith(">")]


def launcher_running() -> bool:
    """The official launcher itself is open (alpha.6). The LUK.GG Wiki window (--luk-mod-window) and
    Electron's helper processes (--type=) run the same program and are not the launcher. A process
    whose command line cannot be read (e.g. an elevated launcher) counts as the launcher."""
    if not process_running(LAUNCHER_EXE):
        return False
    try:
        lines = _command_lines(LAUNCHER_EXE)
    except (OSError, subprocess.SubprocessError):
        return True
    if lines is None:
        return True
    for line in lines:
        text = line.strip()
        if not text:
            return True
        if "--luk-mod-window" in text or re.search(r"(^|\s)--type=", text):
            continue
        return True
    return False


def require_closed() -> None:
    if game_running():
        raise RuntimeError("Close Azur Promilia before changing its files.")
    if launcher_running():
        raise RuntimeError("Close the official launcher before applying or restoring edits; it can update the same resources.")


@functools.lru_cache(maxsize=1)
def _default_workspace() -> str:
    return str(Path(__file__).resolve().parents[2] / "workspace")


@functools.lru_cache(maxsize=16)
def _root_key(root: str) -> str:
    # Path resolution is costly on Windows and original_path() asks for every asset lookup.
    return hashlib.sha256(os.path.normcase(str(Path(root).resolve())).encode()).hexdigest()[:20]


def backup_dir(install: GameInstall) -> Path:
    workspace = Path(os.environ.get("AP_STUDIO_WORKSPACE") or _default_workspace())
    return workspace / "game-backups" / _root_key(str(install.root))


def target_path(install: GameInstall, rel: str) -> Path:
    if not isinstance(rel, str) or "\\" in rel or ":" in rel:
        raise ValueError("Invalid game resource path")
    p = PurePosixPath(rel)
    prefixes = ("AzurPromiliaJP_Data/.res/default_package/", "AzurPromiliaJP_Data/StreamingAssets/.res/default_package/")
    runtime_table = re.fullmatch(
        r"AzurPromiliaJP_Data/\.res/raw_streaming_package/"
        r"(?:BundleFiles/[a-z0-9]+\.r|ManifestFiles/0release_raw_streaming_package_\d+\.(?:bytes|hash))",
        rel,
    )
    if (p.is_absolute() or any(x in ("", ".", "..") for x in rel.split("/"))
            or not (rel.startswith(prefixes) or runtime_table) or p.suffix not in (".r", ".bytes", ".hash")):
        raise ValueError("Plan targets an unsupported game resource")
    path = install.root / rel
    if not path.resolve().is_relative_to(install.root.resolve()):
        raise ValueError("Game resource leaves the installation")
    return path


def checked_plan(install: GameInstall, data: dict) -> dict:
    seen = set()
    if not isinstance(data.get("files"), list) or len(data["files"]) > 4096:
        raise ValueError("Invalid build plan")
    for f in data["files"]:
        target_path(install, f["path"])
        if f["path"].casefold() in seen:
            raise ValueError("Duplicate resource in plan")
        seen.add(f["path"].casefold())
        for k in ("sha256_original", "sha256_new"):
            if not re.fullmatch(r"[0-9a-f]{64}", f[k]):
                raise ValueError("Invalid resource checksum")
    return data


def read_index(install: GameInstall) -> dict | None:
    path = backup_dir(install) / "index.json"
    if not path.exists():
        return None
    data = checked_plan(install, json.loads(path.read_text("utf-8")))
    if data.get("game_root") != os.path.normcase(str(install.root.resolve())):
        raise RuntimeError("Backup belongs to a different game installation")
    return data


def recovery_pending(install: GameInstall) -> bool:
    """Check ownership markers without consuming or modifying a possibly damaged journal."""
    backup = backup_dir(install)
    for path in (backup, backup.with_name(backup.name + ".preparing"), install.root / BACKUP_DIR):
        try:
            path.stat()
        except FileNotFoundError:
            continue
        return True
    return False


_ORIGINAL_MAPS: dict = {}


def _original_map(install: GameInstall) -> dict | None:
    """normcased game path -> (journal path, backup file), for the current recovery journal (None
    without one).

    The journal's bytes are read on every call; the mapping is parsed and validated (as read_index
    does) from exactly those bytes, with one captured backup folder, and reused only while a later
    read returns identical bytes. Only the parse, validation and ~370 path resolutions are reused."""
    backup = backup_dir(install)
    index = backup / "index.json"
    try:
        raw = index.read_bytes()
    except FileNotFoundError:
        return None
    key = (os.path.normcase(str(index)), os.path.normcase(str(install.root)))
    cached = _ORIGINAL_MAPS.get(key)
    if cached is not None and cached[0] == raw:
        return cached[1]
    data = checked_plan(install, json.loads(raw.decode("utf-8")))
    if data.get("game_root") != os.path.normcase(str(install.root.resolve())):
        raise RuntimeError("Backup belongs to a different game installation")
    mapping = {}
    for i, f in enumerate(data["files"]):
        mapping.setdefault(os.path.normcase(str(target_path(install, f["path"]))), (f["path"], backup / "files" / str(i)))
    _ORIGINAL_MAPS[key] = (raw, mapping)
    return mapping


def original_path(install: GameInstall, path: Path) -> Path:
    mapping = _original_map(install)
    if mapping:
        entry = mapping.get(os.path.normcase(str(path)))
        if entry is not None:
            target_path(install, entry[0])  # containment is re-checked for every redirected read
            return entry[1]
    return path


def _swap_in(source: Path, target: Path, expected_sha: str) -> None:
    tmp = target.with_name(target.name + ".studio-tmp")
    try:
        # copy2 keeps the mtime: a restored file must match the LUK.GG core's build record
        # (size + mtime) or the core rebuilds after every Studio session.
        shutil.copy2(source, tmp)
        if sha256_file(tmp) != expected_sha:
            raise RuntimeError(f"Copy verification failed for {target.name}")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def status(install: GameInstall) -> dict | None:
    data = read_index(install)
    if data is None:
        return None
    data["state"] = []
    for f in data["files"]:
        target = target_path(install, f["path"])
        sha = sha256_file(target) if target.exists() else None
        data["state"].append((f["path"], {f["sha256_new"]: "patched", f["sha256_original"]: "original"}.get(sha, "changed")))
    return data


def install_mod(install: GameInstall, stage_dir: Path, replace: bool = False) -> dict:
    require_closed()
    if (install.root / BACKUP_DIR).exists():
        raise RuntimeError("An older AP tool has an active backup. Restore through that tool before using Studio.")
    plan = checked_plan(install, json.loads((stage_dir / "plan.json").read_text("utf-8")))
    for f in plan["files"]:
        staged = stage_dir / f["path"]
        if not staged.resolve().is_relative_to(stage_dir.resolve()) or sha256_file(staged) != f["sha256_new"]:
            raise RuntimeError(f"Cached build is damaged: {f['path']}. Rebuild it.")
    backup = backup_dir(install)
    if (backup / "index.json").exists():
        if not replace:
            raise RuntimeError("A character selection is already active.")
        _, skipped = restore_mod(install)
        if skipped:
            raise RuntimeError("Resources changed outside Studio; the recovery backup was preserved.")
    for f in plan["files"]:
        target = target_path(install, f["path"])
        if not target.exists() or sha256_file(target) != f["sha256_original"]:
            raise RuntimeError(f"{f['path']} changed after this build. Refresh the catalog and rebuild.")
    tmp = backup.with_name(backup.name + ".preparing")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "files").mkdir(parents=True)
    try:
        for i, f in enumerate(plan["files"]):
            shutil.copy2(target_path(install, f["path"]), tmp / "files" / str(i))
            if sha256_file(tmp / "files" / str(i)) != f["sha256_original"]:
                raise RuntimeError("Original backup verification failed")
        from ap_modding.studio_recovery import client_identity
        client, client_problems = client_identity(install)
        index = {"mod": plan["mod"], "selection": plan.get("selection", {}), "files": plan["files"],
                 "game_root": os.path.normcase(str(install.root.resolve())),
                 "installed": datetime.datetime.now().isoformat(timespec="seconds"),
                 # The client build this session started on; recovery uses it to prove an update.
                 "client": client, "client_problems": client_problems}
        (tmp / "index.json").write_text(json.dumps(index, indent=2), "utf-8")
        if backup.exists():
            raise RuntimeError("An unfinished recovery backup already exists; it was preserved.")
        os.replace(tmp, backup)
    except Exception:
        if tmp.exists():
            shutil.rmtree(tmp)
        raise
    done = []
    try:
        for i, f in enumerate(plan["files"]):
            _swap_in(stage_dir / f["path"], target_path(install, f["path"]), f["sha256_new"])
            done.append((i, f))
    except Exception as error:
        # Like restore_mod: only put back files that still hold Studio's content.
        kept = []
        for i, f in reversed(done):
            target = target_path(install, f["path"])
            if target.exists() and sha256_file(target) == f["sha256_new"]:
                _swap_in(backup / "files" / str(i), target, f["sha256_original"])
            else:
                kept.append(f["path"])
        if kept:
            raise RuntimeError("Installing failed and " + ", ".join(kept) +
                               " changed meanwhile; the recovery backup was preserved.") from error
        shutil.rmtree(backup)
        raise
    return plan


def restore_mod(install: GameInstall) -> tuple[list[str], list[str]]:
    require_closed()
    index = read_index(install)
    if index is None:
        raise RuntimeError("No Studio selection to restore.")
    backup = backup_dir(install)
    restored, skipped = [], []
    for i, f in enumerate(index["files"]):
        target = target_path(install, f["path"])
        sha = sha256_file(target) if target.exists() else None
        if sha == f["sha256_original"]:
            restored.append(f["path"])
        elif sha == f["sha256_new"]:
            _swap_in(backup / "files" / str(i), target, f["sha256_original"])
            restored.append(f["path"])
        else:
            skipped.append(f["path"])
    if not skipped:
        shutil.rmtree(backup)
    return restored, skipped


def launch(install: GameInstall) -> None:
    config = install.root / "game-launcher-config.json"
    params = json.loads(config.read_text("utf-8")).get("params", []) if config.exists() else []
    if not isinstance(params, list) or not all(isinstance(p, str) for p in params):
        raise ValueError("Invalid game launch arguments")
    if not any(p.startswith("-start=") for p in params):
        params.append("-start=azurpromilia_launcher")
    os.startfile(str(install.root / GAME_EXE), "open", subprocess.list2cmdline(params), str(install.root))
