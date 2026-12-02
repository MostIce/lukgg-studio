"""Character lookup: which parts make up a character, and which body types may be edited.

Until the game's data tables are decoded, character -> part links come from the
animation folders, which the client names per character and part
(e.g. Animation/3C/111001/Cloth/05_cloth_012/...). Links found this way are
partial: some characters list no hair or head.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from ap_modding.catalog import Catalog

PART_ROOT = "Assets/ResourcesAssets/Character/Part"

# Body types the tools support for export and editing.
SUPPORTED_BODY_TYPES = frozenset({"04", "05", "06", "07"})

_ANIM = re.compile(
    r"Assets/Arts/Character/Animation/[^/]+/(\d+)(?:_[a-z]\d+)?/(Cloth|Hair|Head|Animear|Tail)/"
    r"(\d+)_([a-z]+)_(\d+)/"
)


@dataclass
class Character:
    id: str
    parts: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    @property
    def body_types(self) -> set[str]:
        return {p.split("_")[0] for names in self.parts.values() for p in names}

    @property
    def editable(self) -> bool:
        types = self.body_types
        return bool(types) and types <= SUPPORTED_BODY_TYPES

    def part_assets(self, catalog: Catalog, lod: str = "lod0") -> list[str]:
        """One asset per part kind (first id), skipping fur variants."""
        assets = []
        for kind in ("Cloth", "Head", "Hair", "Animear", "Tail"):
            names = sorted(n for n in self.parts.get(kind, ()) if "_furry_" not in n)
            for name in names[:1]:
                path = f"{PART_ROOT}/ast_1_{name}_{lod}.asset"
                try:
                    catalog.by_path(path)
                except KeyError:
                    continue
                assets.append(path)
        return assets


# Crowd-NPC bakes name every material after the part it came from, e.g.
# World/VATNPC/1_04_108001/AvatarPart_mat_04_hair_006_lod1_gpuskin.mat
_VAT = re.compile(
    r"Assets/ResourcesAssets/World/VATNPC/1_(\d+)_(\d+)/AvatarPart_mat_(\d+)_([a-z]+)_(\d+)_"
)
_VAT_KIND = {"cloth": "Cloth", "hair": "Hair", "head": "Head", "animear": "Animear", "tail": "Tail"}


def find_characters(catalog: Catalog) -> dict[str, Character]:
    chars: dict[str, Character] = {}
    rows = catalog.db.execute(
        "SELECT path FROM path WHERE path LIKE 'Assets/Arts/Character/Animation/%'"
    )
    for (path,) in rows:
        match = _ANIM.match(path)
        if match:
            cid, kind, body, part, num = match.groups()
            chars.setdefault(cid, Character(cid)).parts[kind].add(f"{body}_{part}_{num}")
    # VAT bakes are authoritative where they exist: replace guessed sets per kind.
    vat: dict[str, dict[str, set[str]]] = {}
    rows = catalog.db.execute(
        "SELECT path FROM path WHERE path LIKE 'Assets/ResourcesAssets/World/VATNPC/1_%'"
    )
    for (path,) in rows:
        match = _VAT.match(path)
        if not match:
            continue
        _, cid, body, part, num = match.groups()
        base = next((k for k in _VAT_KIND if part.startswith(k)), None)
        if base is None:
            continue
        vat.setdefault(cid, defaultdict(set))[_VAT_KIND[base]].add(f"{body}_{base}_{num}")
    for cid, kinds in vat.items():
        char = chars.setdefault(cid, Character(cid))
        for kind, names in kinds.items():
            char.parts[kind] = names
    return chars


def supports_body_type(body_type: str) -> bool:
    return body_type in SUPPORTED_BODY_TYPES
