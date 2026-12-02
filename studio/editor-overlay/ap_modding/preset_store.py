"""Saved body-shape presets on disk: listing, protection and recoverable deletion.

No bpy, outside the builder's import closure. The editor (``blender/ap_mod_tools.py``)
keeps saving and applying presets exactly as before; this module only decides which
preset files may be deleted and moves a deleted one into ``<presets>/.deleted`` instead
of erasing it. ``*.json`` listing does not look into that folder, so a deleted preset
disappears from the list but can be restored by moving the file back.

Deleting never reads or writes a character, slider value, project or edit: it touches
only the one preset file.
"""

from __future__ import annotations

import json
import os
import time

TRASH = ".deleted"
PROTECTED_KEYS = ("builtin", "protected")  # a preset that carries either as true is never deleted


def list_presets(folder: str) -> list[str]:
    """Preset files in ``folder`` (not its subfolders), sorted, as absolute paths."""
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    return sorted(
        os.path.join(folder, name)
        for name in names
        if name.lower().endswith(".json") and os.path.isfile(os.path.join(folder, name))
    )


def preset_name(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0]


def _inside(folder: str, path: str) -> bool:
    try:
        return os.path.normcase(os.path.dirname(os.path.realpath(path))) == os.path.normcase(
            os.path.realpath(folder)
        )
    except (OSError, ValueError):
        return False


def protection(folder: str, path: str) -> str:
    """Why ``path`` cannot be deleted, or "" when it is a deletable user preset.

    A malformed preset (unreadable JSON) is still a user file and may be deleted; that is
    often the reason to delete it.
    """
    if not path:
        return "No preset is selected"
    if not path.lower().endswith(".json") or not os.path.isfile(path):
        return "The selected preset no longer exists"
    if not _inside(folder, path):
        return "Only presets in the presets folder can be deleted"
    if not os.access(path, os.W_OK):
        return "This preset is read-only (protected)"
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return ""
    if isinstance(data, dict) and any(data.get(key) is True for key in PROTECTED_KEYS):
        return "This is a built-in preset (protected)"
    return ""


def identity(path: str) -> str:
    """The file as it is now (size, modification time, file ID), or "" when it is missing."""
    try:
        st = os.stat(path)
    except OSError:
        return ""
    return f"{st.st_size}:{st.st_mtime_ns}:{st.st_ino}"


def delete_preset(folder: str, path: str, now: float | None = None, expect: str | None = None) -> str:
    """Move one user preset into ``<folder>/.deleted``; returns where it went.

    Raises ``PermissionError`` for a protected preset and ``OSError`` when the move fails or,
    with ``expect``, when the file is no longer the one the user confirmed (another editor
    deleted, replaced or rewrote it). The move is one rename on the same volume: an
    interruption leaves the preset either in place or completely in ``.deleted``, never
    half-written. Nothing else is touched.
    """
    reason = protection(folder, path)
    if reason:
        raise PermissionError(reason)
    if expect is not None and identity(path) != expect:
        raise OSError("The preset changed or was removed after you confirmed; nothing was deleted")
    trash = os.path.join(folder, TRASH)
    os.makedirs(trash, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(time.time() if now is None else now))
    base = os.path.basename(path)
    target = os.path.join(trash, f"{stamp}-{base}")
    n = 1
    while os.path.exists(target):
        n += 1
        target = os.path.join(trash, f"{stamp}-{n}-{base}")
    os.rename(path, target)  # never replaces: the target name is new
    return target


def selection_after(before: list[str], deleted: str, after: list[str]) -> str:
    """The preset to select once ``deleted`` is gone: the one that took its place in the
    list, else the previous one, else "" when no preset remains."""
    if not after:
        return ""
    norm = os.path.normcase
    keys = [norm(p) for p in before]
    index = keys.index(norm(deleted)) if norm(deleted) in keys else 0
    for candidate in before[index + 1:] + before[:index][::-1]:
        if norm(candidate) in {norm(p) for p in after}:
            return candidate
    return after[0]
