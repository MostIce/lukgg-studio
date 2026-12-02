"""Shape engine 3 (Studio 1.4): slider-value migration and revision rules.

Shared by the Blender editor (blender/ap_mod_tools.py) and the tests; it has no Blender
dependency and is not part of the builder (no build module imports it), so it never changes
the builder identity.

Revisions
- 2: Studio 1.0-1.3 (upstream 0.9.16 chest and belly, Studio's region sliders and butt).
- 3: Studio 1.4: upstream 0.9.17's layered chest, new chest controls, belly redesign, soft
  tissue (resting, layers moving as one, accessories riding on the body) and the bust jiggle
  zone, on top of Studio's revision 2 regions and butt.

Saved edits made before revision 3 keep their shape. Opening one records the changed parts
("chest", "belly" and "layers") as legacy: they keep computing their revision 2 shape until
the user moves one of that part's sliders, resets it, or chooses the new shapes. Saved
geometry is therefore never reshaped by opening, saving or moving an unrelated slider.

Batch D correction (0.1.0-alpha.2): the belly is RESTORED to Studio's original (revision 2)
shape and controls, at the user's request (the 0.9.17 belly controls were hard to use). A
"restored" part is kept at revision 2 for good: new edits, resets and presets use it, and
moving one of its controls switches an edit that still has the 0.9.17 belly to it (the
transition happens only on such an intentional change, so opening an edit or moving another
slider never reshapes its belly; Ctrl+Z in Blender undoes the switch). The 0.9.17 belly values
stay stored in the edit and in presets; they are no longer shown or used.
"""
from __future__ import annotations

import math

REVISION = 3
# Blender stores slider values as float32 (0.4 reads back as 0.4000000059604645)
DEFAULT_TOLERANCE = 1e-6
LEGACY_PARTS = ("chest", "belly", "layers")
# Parts that always keep (or switch to) their revision 2 shape (Batch D correction).
RESTORED_PARTS = ("belly",)
# 0.9.17 belly controls: kept in data for compatibility, hidden and unused with the restored belly.
RETIRED_KEYS = ("belly_soft", "belly_apron", "belly_crease", "belly_navel", "belly_hipline")

# upstream 0.9.17: old key -> new key, new = 1 - old. Neither old key appeared in a released
# upstream or Studio version (checked against upstream history: both first appear in
# 97481dc as rename sources); presets and edits that carry one still migrate.
RENAMED = {"chest_tight": "chest_soft", "belly_tight": "belly_soft"}

# Controls new in revision 3 (their defaults reproduce the revision 3 shape of a revision 2
# value set; see ENGINE3 in the editor). Exported only when they differ from the default.
ENGINE3_KEYS = (
    "chest_soft", "chest_round", "chest_fullness", "chest_spread", "butt_upper",
    "belly_soft", "belly_apron", "belly_crease", "belly_navel", "belly_hipline",
)
# Controls added after 1.5 (Batch D: neck and overall fullness). Like the revision 3
# controls they are exported only when they differ from their default, so an edit saved
# unchanged keeps its exact build inputs; they are not revision evidence.
LATER_KEYS = ("neck_thickness", "neck_width", "body_fullness")
# Keys whose presence shows that values were written by a revision 3 editor (Studio 1.4 or
# upstream 0.9.17): such values are meant for the new shapes.
ENGINE3_EVIDENCE = ENGINE3_KEYS + tuple(RENAMED)


def normalized_legacy(parts) -> set:
    """Legacy parts as a set; "layers" stays legacy only while both chest and belly do
    (layering is part of the new chest and belly shaping)."""
    out = {p for p in parts if p in LEGACY_PARTS}
    if not {"chest", "belly"} <= out:
        out.discard("layers")
    return out


def parse_legacy(text) -> set | None:
    """The scene's stored legacy parts; None if nothing was stored (never migrated)."""
    if text is None:
        return None
    return normalized_legacy(p.strip() for p in str(text).split(",") if p.strip())


def format_legacy(parts) -> str:
    return ",".join(p for p in LEGACY_PARTS if p in normalized_legacy(parts))


def legacy_on_open(revision: int, set_keys, shaped: bool = True) -> tuple[set, bool]:
    """For a project last computed by `revision` (0 if unknown) whose stored slider values
    include `set_keys`: (legacy parts, whether its shape must be recomputed now). `shaped`
    is False when every slider is at its default: there is no shape to keep (both
    revisions give the original body), so the new shapes apply (a fresh character export).

    - revision 2 (Studio 1.0-1.3): every changed part stays legacy and the saved shape is
      kept as it is (no recompute: geometry stays byte-identical).
    - older Studio/upstream projects were already recomputed on open by Studio 1.3, with
      revision 2 shapes; that still happens, with every changed part legacy, so the result
      is the one 1.3 gave.
    - a project with values only a revision 3 editor writes (upstream 0.9.17) uses the new
      shapes; it is recomputed like any pre-Studio project.
    Batch D correction: the belly is restored, so it is legacy in every case.
    """
    if revision >= REVISION:
        raise ValueError("already shape engine 3")
    if not shaped:
        return set(RESTORED_PARTS), revision < 2
    if revision < 2 and any(k in ENGINE3_EVIDENCE for k in set_keys):
        return set(RESTORED_PARTS), True
    return set(LEGACY_PARTS), revision < 2


def legacy_after_change(legacy, changed_keys, parts: dict) -> set:
    """Legacy parts left after the user changed `changed_keys`: a part whose own slider
    changed takes the new shapes (and with it the layering); a restored part (the belly)
    takes Studio's original shape instead, also when it still had the 0.9.17 shape."""
    out = set(legacy)
    for part, keys in parts.items():
        if any(k in keys for k in changed_keys):
            if part in RESTORED_PARTS:
                out.add(part)
            else:
                out.discard(part)
    return normalized_legacy(out)


def with_restored(parts) -> set:
    """``parts`` plus the restored parts: for new edits, resets, presets and the chest upgrade."""
    return normalized_legacy(set(parts) | set(RESTORED_PARTS))


def preset_legacy(data: dict) -> set:
    """Parts a preset's values were made for at revision 2. A 1.4 preset records them; an
    older Studio preset is all revision 2, unless it carries values only a revision 3
    editor writes (an upstream 0.9.17 preset). The restored belly is always included: a
    preset's belly values apply to Studio's original belly (Batch D correction)."""
    if "shape_engine" in data:
        parts = data.get("legacy", [])
        if not isinstance(parts, list) or not all(isinstance(p, str) for p in parts):
            raise ValueError("This preset's shape engine record is damaged (legacy)")
        return with_restored(parts)
    sliders = data.get("sliders", {})
    if isinstance(sliders, dict) and any(k in ENGINE3_EVIDENCE for k in sliders):
        return with_restored(())
    return set(LEGACY_PARTS)


def migrate_sliders(values: dict, specs: dict, limits: dict | None = None) -> tuple[dict, list[str]]:
    """Slider values from a preset, edit or older editor, in this editor's keys and limits.

    specs: key -> (label, default, min, max, ...); limits: key -> (min, max) where typed
    values may go beyond the slider's own range. Returns (values, notes). Renamed keys
    become their new key (1 - value) unless the new key is present too. Values that cannot
    be used are left out of `values` and every adjustment is described in `notes`: nothing
    is dropped or changed silently. The caller keeps its original data unchanged.
    Idempotent: migrating the result again returns it unchanged with no notes."""
    limits = limits or {}
    src = dict(values or {})
    notes = []
    for old, new in RENAMED.items():
        if old not in src:
            continue
        value = src.pop(old)
        if new in src:
            notes.append(f"{old} ignored: {new} is set as well")
        elif _number(value) is None:
            notes.append(f"{old} ignored: {value!r} is not a number")
        else:
            src[new] = 1.0 - float(value)
            notes.append(f"{old} {float(value):g} became {new} {src[new]:g}")
    out = {}
    for key, value in src.items():
        if key not in specs:
            notes.append(f"{key} ignored: not a control of this editor")
            continue
        number = _number(value)
        if number is None:
            notes.append(f"{key} ignored: {value!r} is not a number")
            continue
        lo, hi = limits.get(key, (specs[key][2], specs[key][3]))
        if number < lo - DEFAULT_TOLERANCE or number > hi + DEFAULT_TOLERANCE:
            clamped = min(hi, max(lo, number))
            notes.append(f"{key} {number:g} limited to {clamped:g}")
            number = clamped
        else:  # float32 storage can sit a hair outside a limit: the same value
            number = min(hi, max(lo, number))
        out[key] = number
    return out, notes


def export_sliders(values: dict, specs: dict) -> dict:
    """The "sliders" record of an exported edit: every revision 2 control, and a revision 3
    control only when it differs from its default, so an edit saved unchanged keeps the
    build inputs it had before 1.4."""
    return {
        k: v for k, v in values.items()
        if (k not in ENGINE3_KEYS and k not in LATER_KEYS)
        or abs(float(v) - float(specs[k][1])) > DEFAULT_TOLERANCE
    }


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None
