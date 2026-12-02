"""Outfit slots of each original character, and the configuration enabled for each (1.5).

The client tables (classified by ``studio_roster``) define which appearances are real slots:
- **gameplay:** the default outfit (``default``) and wardrobe outfits (``alternate``, from
  ``hero_clothing`` or the player's ``clothing_item``);
- **dorm:** the default pajamas (``dorm``, ``home_dorm_scene.heroDefaultPajamaSpawnerId``) and
  further pajamas (``dorm-special``, ``heroPajamaSpawnerId`` with their own pajama item);
- **donor:** model variants owned by the character's model ID without a wardrobe or dorm row
  (``special``). They are not selectable in the game, but can be edited and used as donors.

Nothing new is stored. A slot's configuration is derived from the existing library entries:
- the one saved edit per character/appearance (``studio_edits``, keyed by character and skin);
- replacement entries (``outfit_swaps``: ``id`` and ``source_*`` name the slot, ``target_*``
  the donor appearance);
- the enabled selection (``settings.json`` ``asset``).

Rules (deterministic):
- every slot is independent: any number of slots of one character may be edited or replaced
  at once;
- one replacement per slot; an enabled replacement and an enabled edit of the slot's own
  original appearance cannot be combined (the replacement would hide the edit), so both are
  reported as a conflict instead of choosing silently;
- a replacement shows its donor appearance, including the donor's own saved edit when that edit
  is enabled; several slots may share one donor (and its edit);
- a slot that is replaced cannot at the same time be the donor of another replacement
  (chained or swapped replacements are not supported);
- character-wide artwork (portraits and UI timelines shared by all of a character's slots)
  follows the highest-precedence replaced slot: default outfit, wardrobe outfits, default
  pajamas, further pajamas, donor variants, then prefab path.

No bpy. Imported by ``studio_outfits.contribute`` (a builder input) and by the desktop service.
"""

from __future__ import annotations

import re
from pathlib import Path

SCHEMA = 1
ROLE = {"default": "gameplay", "alternate": "gameplay", "dorm": "dorm", "dorm-special": "dorm", "special": "donor"}
RANK = {"default": 0, "alternate": 1, "dorm": 2, "dorm-special": 3, "special": 4}
SWAP_KINDS = ("outfit-swap", "character-swap")


def role(kind: str) -> str:
    return ROLE.get(kind, "donor")


def slot_key(cid, prefab: str) -> str:
    return f"{cid}/{Path(str(prefab)).stem}"


def _appearance(appearances, cid, prefab):
    return next((a for a in appearances if a["id"] == str(cid) and a["prefab"] == prefab), None)


def order_key(appearances, choice) -> tuple:
    """Precedence of a replacement's slot: lower comes first."""
    source = _appearance(appearances, choice.get("id"), choice.get("source_prefab"))
    return (RANK.get(source["kind"], 9) if source else 9, str(choice.get("source_prefab", "")), str(choice.get("id", "")))


def precedence(appearances, choices) -> list:
    return sorted(choices, key=lambda c: order_key(appearances, c))


def choice_conflicts(choices) -> list[str]:
    """Explicit problems in a set of enabled replacements (empty when they can be combined)."""
    problems, slots = [], {}
    for choice in choices:
        key = slot_key(choice.get("id"), choice.get("source_prefab", ""))
        slots.setdefault(key, []).append(choice)
    for key, items in sorted(slots.items()):
        if len(items) > 1:
            donors = ", ".join(sorted(slot_key(c.get("target_id", c.get("id")), c.get("target_prefab", "")) for c in items))
            problems.append(f"Outfit slot {key} has {len(items)} enabled replacements ({donors}); enable one per slot.")
    replaced = {c.get("source_prefab") for c in choices}
    for choice in choices:
        donor = choice.get("target_prefab")
        if donor in replaced:
            problems.append(
                f"Replacement {slot_key(choice.get('id'), choice.get('source_prefab', ''))} uses "
                f"{slot_key(choice.get('target_id', choice.get('id')), donor)} as its donor, but that outfit is itself "
                "replaced. Chained or swapped replacements are not supported; disable one of them.")
    return problems


def slots(appearances) -> dict:
    """Every original character's slots in precedence order, grouped by role."""
    out: dict = {}
    for a in sorted(appearances, key=lambda a: (a["id"], RANK.get(a["kind"], 9), a["prefab"])):
        entry = out.setdefault(a["id"], {"id": a["id"], "name": a.get("name", a["id"]), "gameplay": [], "dorm": [], "donor": []})
        entry[role(a["kind"])].append({
            "slot": slot_key(a["id"], a["prefab"]), "id": a["id"], "variant": a.get("variant", Path(a["prefab"]).stem),
            "skin": a["skin"], "prefab": a["prefab"], "kind": a["kind"], "role": role(a["kind"]),
            "default": a["kind"] in ("default", "dorm"), "outfit_name": a.get("outfit_name", ""),
            "selectable": role(a["kind"]) != "donor",
        })
    return out


SKIN = re.compile(r"(?:^|[/_])1_(\d{2}_cloth_\d{3})(?:_lod\d+|_extra|_extramobile)?\.asset$")


def skin_of(part) -> str | None:
    """``ast_1_04_cloth_090_lod0.asset`` / ``_extra`` / ``_extramobile`` -> ``04_cloth_090``."""
    m = SKIN.search(str(part))
    return m[1] if m else None


def _edited_skins(mod: dict) -> set:
    """Outfit skins an edit belongs to (its listed outfit parts): the slot it is shown under."""
    return {s for p in mod.get("parts", []) if (s := skin_of(p))}


def changed_skins(mod: dict) -> set:
    """Outfit skins an edit actually changes, with the builder's own rule
    (selection.edited_parts): edits, body repairs, and the outfit parts when it adds jiggle or
    a skirt length. A hair-only edit that merely lists the outfit does not change it."""
    parts = {e.get("part") for e in mod.get("edits", []) + mod.get("body_repairs", [])}
    if mod.get("jiggle") or mod.get("skirt_length"):
        parts |= {p for p in mod.get("parts", []) if "_cloth_" in str(p)}
    return {s for p in parts if (s := skin_of(p))}


def _edit_for(edits: dict, skin: str):
    return next((name for name, skins in sorted(edits.items()) if skin in skins), None)


def configurations(appearances, mods: dict, enabled) -> dict:
    """Derived per-slot configuration: the slot's edit, its replacements, the donor's edit, the
    effective result and explicit conflicts. ``mods`` maps library entry names to mod.json."""
    enabled = set(enabled)
    edits = {name: _edited_skins(m) for name, m in mods.items() if m.get("kind") not in SWAP_KINDS}
    changes = {name: changed_skins(m) for name, m in mods.items() if m.get("kind") not in SWAP_KINDS}
    swaps = [(name, swap) for name, m in sorted(mods.items()) if m.get("kind") in SWAP_KINDS
             for swap in m.get("outfit_swaps", [])]
    by_slot: dict = {}
    for name, swap in swaps:
        by_slot.setdefault(slot_key(swap.get("id"), swap.get("source_prefab", "")), []).append((name, swap))
    active = [swap for name, swap in swaps if name in enabled]
    conflicts = choice_conflicts(active)
    donors: dict = {}
    characters = []
    for cid, entry in slots(appearances).items():
        for group in ("gameplay", "dorm", "donor"):
            for slot in entry[group]:
                own = _edit_for(edits, slot["skin"])
                slot["edit"] = {"name": own, "enabled": own in enabled} if own else None
                slot["replacements"] = []
                for name, swap in by_slot.get(slot["slot"], []):
                    donor_id = swap.get("target_id") or swap.get("id")
                    donor_edit = _edit_for(edits, swap.get("target_skin", "~"))
                    item = {"name": name, "enabled": name in enabled, "mode": swap.get("mode", "outfit"),
                            "donor": {"id": donor_id, "variant": swap.get("target_variant", ""),
                                      "skin": swap.get("target_skin", ""), "slot": slot_key(donor_id, swap.get("target_prefab", ""))},
                            "donorEdit": donor_edit, "donorEditEnabled": bool(donor_edit and donor_edit in enabled)}
                    slot["replacements"].append(item)
                    if item["enabled"]:
                        donors.setdefault(item["donor"]["slot"], []).append(slot["slot"])
                on = [r for r in slot["replacements"] if r["enabled"]]
                edit_on = bool(slot["edit"] and slot["edit"]["enabled"])
                # the same predicate the builder applies (1.4 accepted edits that only list the outfit)
                hiding = sorted(n for n in enabled if slot["skin"] in changes.get(n, ()))
                if on and hiding:
                    conflicts.append(f"Outfit slot {slot['slot']} has an enabled edit ({hiding[0]}) and an enabled "
                                     f"replacement ({on[0]['name']}). The replacement would hide the edit; enable one of them.")
                slot["effective"] = ("conflict" if (on and hiding) or len(on) > 1 else
                                     "replacement" if on else "edit" if edit_on else "original")
        characters.append(entry)
    return {"schema": SCHEMA, "characters": characters,
            "sharedDonors": {k: sorted(v) for k, v in sorted(donors.items()) if len(v) > 1},
            "conflicts": conflicts}
