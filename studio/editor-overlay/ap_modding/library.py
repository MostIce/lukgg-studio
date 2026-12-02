"""Character library: ready-to-edit Blender files for every playable character and skin.

Playable characters are the ones with combat animations (Animation/3C/<id>/Base/*Skill1),
which NPCs never have. Every outfit a character has is a skin and gets its own .blend.
All discovered non-shared numbered body types are eligible for preparation.

workspace/characters/<folder>/
    <name>_<cloth>.glb / .blend   the character in that outfit, "Start shaping" done
    <name>_<cloth>.png            front preview
    motions/*.npz                 the character's game animations for the preview
Names come from workspace/characters/names.json (id -> name); edit it and run
`apmod prepare all --rename` to rename folders and files.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from ap_modding.assets import AssetLoader
from ap_modding.characters import PART_ROOT, find_characters, supports_body_type

LIBRARY = Path("workspace/characters")
REPO = Path(__file__).resolve().parents[2]
NAMES = {  # confirmed links between character ids and their in-game names
    "108001": "Terara",
    "104001": "Minamoto Chiyo",
    "107002": "Metsa",
    "199001": "Player (female)",
    "199002": "Player (male)",
}
MOTION_CLIPS = (
    "Idle,Walk,Run,FastRun,RunStart,SlowWalk_Loop,Jump,DoubleJump,FallHigh,"
    "Personal1,Personal2,Personal3,FormationAdmission,Evade_Front,Skill1"
)


@dataclass
class Entry:
    id: str
    name: str
    body: str
    skins: list[str]  # cloth part names, e.g. "04_cloth_014"
    extras: list[str] = field(default_factory=list)  # head, hair, ears, tail parts
    editable: bool = True
    folder_name: str = ''
    slug_name: str = ''
    models: dict = field(default_factory=dict)

    @property
    def folder(self) -> str:
        if self.folder_name:return self.folder_name
        return f"{self.name} ({self.id})" if self.name != self.id else self.id

    def slug(self) -> str:
        if self.slug_name:return self.slug_name
        return re.sub(r"[^a-z0-9]+", "_", self.name.lower()).strip("_") or self.id


def load_names(root: Path = LIBRARY) -> dict[str, str]:
    names = dict(NAMES)
    path = root / "names.json"
    if path.exists():
        names.update({k: v for k, v in json.loads(path.read_text("utf-8")).items() if v})
    return names


def player_parts(loader, cid: str) -> list[str]:
    """Default parts of a player character (its prefab .json lists face, ears, hair...)."""
    hits = loader.catalog.search(
        f"Assets/ResourcesAssets/Character/Prefab/Player/pre_1_%_{cid}.json", 1
    )
    if not hits:
        return []
    for obj in loader.objects_at(hits[0], "TextAsset"):
        text = obj.tree().get("m_Script", "")
        text = text if isinstance(text, str) else bytes(text).decode("utf-8", "replace")
        return sorted(
            n for n in set(re.findall(r"\d{2}_[a-z]+_\d{3}", text)) if "shadowproxy" not in n
        )
    return []


def playable(catalog, root: Path = LIBRARY, loader=None) -> list[Entry]:
    if loader is not None:
        from ap_modding.studio_roster import catalog as roster,library_entry
        groups={}
        for row in roster(loader.install,loader)['models']:
            if row['id'] not in groups:groups[row['id']]=library_entry(row,root)
            entry=groups[row['id']]
            if row['skin'] not in entry.skins:entry.skins.append(row['skin'])
            entry.models.setdefault(row['skin'],row)
        return sorted(groups.values(),key=lambda e:(e.name.casefold(),e.id))
    ids = set()
    for (path,) in catalog.db.execute(
        "SELECT path FROM path WHERE path LIKE ?",
        ("Assets/Arts/Character/Animation/3C/%/Base/%Skill1.anim",),
    ):
        match = re.search(r"/3C/(1\d{5})/Base/", path)
        if match:
            ids.add(match.group(1))
    chars = find_characters(catalog)
    names = load_names(root)
    out = []
    for cid in sorted(ids):
        char = chars.get(cid)
        if char is None or not char.parts.get("Cloth"):
            continue
        skins = sorted(n for n in char.parts["Cloth"] if "_furry_" not in n)
        extras = []
        for kind in ("Head", "Hair", "Animear", "Tail"):
            extras += sorted(n for n in char.parts.get(kind, ()) if "_furry_" not in n)[:1]
        defaults = player_parts(loader, cid) if loader is not None else []
        if defaults:  # players: the prefab lists the whole default look
            extras = [n for n in defaults if "_cloth_" not in n]
        bodies = {n.split("_")[0] for n in skins + extras} - {"00"}
        out.append(
            Entry(
                id=cid,
                name=names.get(cid, cid),
                body="/".join(sorted(bodies)),
                skins=skins,
                extras=extras,
                editable=bool(bodies) and all(supports_body_type(body) for body in bodies),
            )
        )
    return out


def transparency_parts(loader) -> list[str]:
    """lod0 part paths that "Character Transparency off" keeps visible: every part of the
    non-shared numbered body types (outfits, heads, hair, ears, headdresses ...). Taken by body type
    rather than per character because the catalog cannot link every character to its hair."""
    pattern = re.compile(re.escape(PART_ROOT) + r"/ast_1_(\d+)_[a-z]+_\d+_lod0\.asset$")
    parts = set()
    for (path,) in loader.catalog.db.execute(
        "SELECT path FROM path WHERE path LIKE ?", (f"{PART_ROOT}/ast_1_%_lod0.asset",)
    ):
        match = pattern.match(path)
        if match and supports_body_type(match.group(1)):
            parts.add(path)
    return sorted(parts)


def find_blender() -> Path:
    """The editor's own Blender (blender/app inside the app folder) first, then AP_BLENDER,
    then an installed Blender."""
    own = sorted((REPO / "blender" / "app").glob("*/blender.exe"))
    if own:
        return own[-1]
    if os.environ.get("AP_BLENDER") and Path(os.environ["AP_BLENDER"]).is_file():
        return Path(os.environ["AP_BLENDER"])
    candidates = sorted(Path("C:/Program Files/Blender Foundation").glob("Blender */blender.exe"))
    if not candidates:
        raise FileNotFoundError("Blender not found in C:/Program Files/Blender Foundation")
    return candidates[-1]


def _part_paths(catalog, names: list[str]) -> list[str]:
    paths = []
    for name in names:
        for suffix in ('lod0','extra','extramobile','lod1','lod2','lod3','lod4','lod5'):
            path=f'{PART_ROOT}/ast_1_{name}_{suffix}.asset'
            try:catalog.by_path(path)
            except KeyError:continue
            paths.append(path);break
    return paths


def prepare(loader: AssetLoader, entry: Entry, root: Path = LIBRARY, force=False, log=print):
    """Export every skin of a character to a ready .blend plus its motions."""
    from ap_modding.anim import export_motions
    from ap_modding.export_gltf import CharacterExporter

    folder = (root / entry.folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    blender = find_blender()
    results = []
    game = None  # client baseline, read once when the first editable outfit is exported
    for cloth in entry.skins:
        stem = f"{entry.slug()}_{cloth}"
        blend = folder / f"{stem}.blend"
        if not has_mesh(loader, cloth):
            log(f"  {stem}: skipped (the game has no model for this outfit yet)")
            results.append((stem, "no model"))
            continue
        if blend.exists() and not force:
            log(f"  {stem}: already prepared")
            results.append((stem, "kept"))
            continue
        model=entry.models.get(cloth,{})
        parts = _part_paths(loader.catalog, model.get('parts',[cloth,*entry.extras]))
        glb = folder / f"{stem}.glb"
        CharacterExporter(loader).export(parts, glb)
        if entry.editable:  # the proportion preview's original weights, from this game (no shipped copy)
            from ap_modding import preview_bindings
            from ap_modding.studio_baseline import baseline
            try:
                game = game or baseline(loader.install)
                preview_bindings.update(loader, glb, parts, game)
            except Exception as error:  # the preview then leaves those meshes unskinned
                log(f"  {stem}: the proportion preview's original weights could not be read: {error}")
        _run(blender, None, "open_character.py", [glb, blend, folder / f"{stem}.png"])
        if entry.editable:
            report = _run(blender,blend,'prepare_character.py',
                [REPO/'blender'/'ap_mod_tools.py',f'{entry.slug()}_{cloth.split("_")[-1]}'])
        else:report='Preview model prepared'
        log(f"  {stem}: {report}")
        write_source(loader, entry, cloth, folder / f"{stem}.source.json")
        results.append((stem, report))
    if not any(r != "no model" for _, r in results):
        if not any(folder.iterdir()):
            folder.rmdir()  # nothing to edit in this client yet
        return results
    if not entry.editable:return results
    motions = folder / "motions"
    if force or not any(motions.glob("*.npz")):
        first=entry.models.get(entry.skins[0],{})
        parts = _part_paths(loader.catalog, first.get('parts',[entry.skins[0],*entry.extras]))
        body = entry.skins[0].split("_")[0]
        clips = []
        for clip in MOTION_CLIPS.split(","):
            for base in (f"3C/{first.get('model_id',entry.id)}/Base",f"3C/{entry.id}/Base", f"3C/1{body}0/Base"):
                hits = loader.catalog.search(
                    f"Assets/Arts/Character/Animation/{base}/%@{clip}.anim", 2
                )
                if hits:
                    clips.append(hits[0])
                    break
        exported = list(export_motions(loader, parts, clips, motions))
        log(f"  motions: {len(exported)} game animations")
    addon = REPO / "blender" / "ap_mod_tools.py"
    for stem, report in results:
        if report not in ("kept", "no model"):  # validate motion; always save a clean rest pose
            _run(blender, folder / f"{stem}.blend", "bake_walk.py", [addon])
    return results


def source_of(loader, entry: Entry, cloth: str) -> list[str]:
    """Where the game keeps the parts of this outfit (pack:offset:size each). A game update
    that changes the model changes this."""
    refs = []
    for path in _part_paths(loader.catalog, entry.models.get(cloth,{}).get('parts',[cloth,*entry.extras])):
        ref = loader.catalog.by_path(path)
        refs.append(f"{path}|{ref.pack}:{ref.offset}:{ref.size}")
    return refs


def write_source(loader, entry: Entry, cloth: str, target: Path) -> None:
    target.write_text(json.dumps(source_of(loader, entry, cloth)), encoding="utf-8")


def outdated(loader, entry: Entry, cloth: str, blend: Path) -> bool:
    """True when the game changed this outfit since its .blend was built. A build from
    before this check existed gets its record now and counts as current."""
    record = blend.with_suffix(".source.json")
    if not record.exists():
        write_source(loader, entry, cloth, record)
        return False
    return json.loads(record.read_text(encoding="utf-8")) != source_of(loader, entry, cloth)


def has_mesh(loader, part_name: str) -> bool:
    """False for placeholder parts (listed by the game, but without any mesh)."""
    paths = _part_paths(loader.catalog, [part_name])
    if not paths:
        return False
    for obj in loader.objects_at(paths[0], "MonoBehaviour"):
        tree = obj.tree()
        if "meshDatas" in tree:
            return any(md["mesh"]["m_PathID"] != 0 for md in tree["meshDatas"])
    return False


def _run(blender: Path, blend: Path | None, script: str, args: list) -> str:
    cmd = [str(blender), "--background", "--factory-startup", "--python-exit-code", "1"]
    if blend is not None:
        cmd.append(str(blend))
    cmd += ["--python", str(REPO / "blender" / script), "--", *map(str, args)]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines = [ln[3:] for ln in proc.stdout.splitlines() if ln.startswith("AP ")]
    if proc.returncode != 0 or any(ln.startswith("FAILED") for ln in lines):
        tail = "\n".join(proc.stdout.splitlines()[-15:] + proc.stderr.splitlines()[-15:])
        raise RuntimeError(f"Blender {script} failed:\n{tail}")
    return "; ".join(lines)


def rename(entries: list[Entry], root: Path = LIBRARY, log=print) -> None:
    """Move folders/files to the names in names.json (ids stay in the folder name)."""
    for entry in entries:
        target = root / entry.folder
        for old in root.glob(f"*{entry.id}*"):
            if old.is_dir() and old != target and not target.exists():
                old.rename(target)
                log(f"  {old.name} -> {target.name}")
        if target.exists():
            for f in target.iterdir():
                if f.is_file() and not f.name.startswith(entry.slug()):
                    cloth = re.search(r"\d+_cloth_\d+.*$", f.name)
                    if cloth:
                        f.rename(target / f"{entry.slug()}_{cloth.group(0)}")


def character_files(root: Path = LIBRARY, targets=("all",)) -> list[Path]:
    """Prepared character .blend files matching names, ids or "all"."""
    files = sorted(root.glob("*/*.blend"))
    if "all" in targets:
        return files
    wanted = {t.lower() for t in targets}
    return [
        f for f in files if any(w in f.parent.name.lower() or w in f.stem.lower() for w in wanted)
    ]


def apply_preset(
    preset: Path, files: list[Path], export=False, mods=Path("workspace/mods"), log=print
):
    """Apply a preset to character files (and export each one's mod, named like the file)."""
    blender = find_blender()
    failures = 0
    for blend in files:
        try:
            report = _run(
                blender,
                blend.resolve(),
                "apply_preset.py",
                [
                    REPO / "blender" / "ap_mod_tools.py",
                    Path(preset).resolve(),
                    blend.stem,
                    Path(mods).resolve(),
                    *(["--export"] if export else []),
                ],
            )
            log(f"{blend.stem}: {report}")
        except Exception as exc:  # keep going with the other characters
            failures += 1
            log(f"{blend.stem}: FAILED {exc}")
    return failures
