"""Desktop selection model (Batch D correction; not a builder input, so it never changes builds).

Three separate concepts:

1. **Saved appearance projects**: library entries (``workspace/mods``) holding one saved Blender
   edit per character appearance. Saving one never switches anything on.
2. **Direct customizations**: an edit switched on for the original character's own outfit slot
   (``asset``; parked in ``assetOff`` while that character's master switch is off).
3. **Donor dependencies**: an enabled replacement that shows its donor appearance's saved edit
   (``donorUse[replacement] == "edited"``). The donor's edit is built for it although it is not a
   direct customization, and the donor character is not listed in Play for it.

Prepare builds ``build_list`` = the direct customizations and enabled replacements in ``asset``
plus the donor edits those replacements use. A replacement and its donor's own outfit load the
same game files, so a donor edit in the game is also visible on the donor's own outfit (a
separate copy per replacement is a planned builder feature); ``conflicts`` reports the
combinations where that sharing would contradict a choice instead of building silently.
"""

from __future__ import annotations

import re

SWAP_KINDS = ("outfit-swap", "character-swap")
USES = ("edited", "original")
_SKIN = re.compile(r"(?:^|[/_])1_(\d{2}_cloth_\d{3})(?:_lod\d+|_extra|_extramobile)?\.asset$")


def _skins(mod: dict) -> set:
    return {m[1] for p in mod.get("parts", []) if (m := _SKIN.search(str(p)))}


def is_swap(mod: dict) -> bool:
    return mod.get("kind") in SWAP_KINDS


def donor_edit(mods: dict, swap: dict):
    """The saved edit of the replacement's donor appearance (by skin, as ``studio_slots``)."""
    skin = swap.get("target_skin", "~")
    return next((name for name, m in sorted(mods.items()) if not is_swap(m) and skin in _skins(m)), None)


def swap_of(mod: dict) -> dict:
    return (mod.get("outfit_swaps") or [{}])[0]


def default_uses(mods: dict, value: dict) -> dict:
    """``donorUse`` for selections saved before it existed. Earlier versions showed a donor's
    edit exactly when that edit was switched on, so that stays the meaning: "edited" when the
    donor edit is switched on (not parked), otherwise "original". Nothing is removed from ``asset``; a donor
    edit that is both on directly and used as a donor is reported as ``ambiguous`` for the user
    to resolve."""
    # only what alpha.1 actually built: a parked donor edit was not built (Codex review)
    chosen = set(value.get("asset", []))
    uses = {}
    for name, mod in sorted(mods.items()):
        if not is_swap(mod):
            continue
        edit = donor_edit(mods, swap_of(mod))
        if edit:
            uses[name] = "edited" if edit in chosen else "original"
    return uses


def normalize(mods: dict, value: dict) -> dict:
    """``value`` with a complete, valid ``donorUse`` (missing entries take ``default_uses``).
    Entries of replacements that no longer exist are kept (a library refresh can run while a
    Blender save briefly moves an entry), but never used."""
    saved = value.get("donorUse")
    uses = dict(saved) if isinstance(saved, dict) else {}
    for name, use in default_uses(mods, value).items():
        uses.setdefault(name, use)
    return {**value, "donorUse": {k: v for k, v in sorted(uses.items()) if v in USES}}


def dependencies(mods: dict, value: dict) -> dict:
    """Enabled replacement -> donor edit it uses (only "edited" choices with an existing edit)."""
    uses = normalize(mods, value)["donorUse"]
    out = {}
    for name in sorted(set(value.get("asset", []))):
        mod = mods.get(name)
        if mod and is_swap(mod) and uses.get(name) == "edited":
            edit = donor_edit(mods, swap_of(mod))
            if edit:
                out[name] = edit
    return out


def build_list(mods: dict, value: dict) -> list:
    return sorted(set(value.get("asset", [])) | set(dependencies(mods, value).values()))


def donor_edits(mods: dict, value: dict) -> list:
    """Donor edits built only as dependencies (not switched on directly)."""
    direct = set(value.get("asset", []))
    return sorted(set(dependencies(mods, value).values()) - direct)


def conflicts(mods: dict, value: dict) -> list:
    """Choices the shared donor files cannot satisfy together, explained."""
    uses = normalize(mods, value)["donorUse"]
    enabled = set(value.get("asset", []))
    built = set(build_list(mods, value))
    problems = []
    for name in sorted(enabled):
        mod = mods.get(name)
        if not (mod and is_swap(mod)) or uses.get(name) != "original":
            continue
        edit = donor_edit(mods, swap_of(mod))
        if edit and edit in built:
            why = "is switched on for its own character" if edit in enabled else "is used by another replacement"
            problems.append(
                f"{label(mod, name)} is set to the original donor appearance, but that appearance's saved edit ({edit}) {why}. "
                "Both use the same game files, so choose the edited appearance for this replacement or switch that edit off.")
    return problems


def ambiguous(mods: dict, value: dict) -> list:
    """Donor edits switched on directly and also used by an enabled replacement: the user may
    only want the donor use. Reported, never changed automatically."""
    direct = set(value.get("asset", [])) | set(value.get("assetOff", []))
    return sorted(set(dependencies(mods, value).values()) & direct)


def label(mod: dict, name: str) -> str:
    swap = swap_of(mod)
    who = swap.get("name") or name
    return f"{who} outfit {str(swap.get('source_skin', ''))[-3:]} replacement".strip()
