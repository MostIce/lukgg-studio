"""Resolve the official core's recorded originals for Studio's read-only library."""
from functools import lru_cache
import json
import os
from pathlib import Path

from ap_modding.installer import original_path, sha256_file
from ap_modding.workspace_lock import shared_text


def core_path():
    default = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
    return Path(os.environ.get("LUKGG_CORE_HOME", default / "luk-mods/azur-promilia-jp"))


@lru_cache(maxsize=32)
def _digest(path, size, mtime, ctime):
    return sha256_file(path)


def digest(path):
    info = path.stat()
    return _digest(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def core_record(install, path):
    data = core_path() / "data"
    try:
        state = json.loads(shared_text(data / "state.json"))
    except FileNotFoundError:
        return None
    root = state.get("gameDir")
    if not root or Path(root).resolve() != install.root.resolve():
        return None
    normalized = os.path.normcase(str(path.resolve()))
    for name, record in state.get("files", {}).items():
        if os.path.normcase(name) == normalized:
            return record
    return None


def library_original(install, path):
    """First undo the Studio overlay, then resolve a verified official core edit."""
    current = original_path(install, path)
    record = core_record(install, path)
    if not record or digest(current) != record.get("builtSha"):
        return current
    root = (core_path() / "data/backups").resolve()
    backup = (root.parent / record["backup"]).resolve()
    if not backup.is_relative_to(root) or not backup.is_file() or digest(backup) != record.get("originalSha"):
        raise RuntimeError("An official LUK.GG original is missing or damaged. Repair the core before refreshing the catalog.")
    return backup
