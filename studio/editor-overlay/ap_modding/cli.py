"""Command-line entry point for AP-Modding's read-only access layer."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from ap_modding.installation import GameInstall
from ap_modding.metadata import decode_global_metadata, recover_bundle_key
from ap_modding.unity_access import summarize_bundle


def _install_from_args(args: argparse.Namespace) -> GameInstall:
    return GameInstall.discover(args.game_root)


def inspect_command(args: argparse.Namespace) -> int:
    install = _install_from_args(args)
    metadata = decode_global_metadata(install.metadata_path)
    bundle_key = recover_bundle_key(metadata)
    report = {
        **install.summary(),
        "decoded_metadata_bytes": len(metadata),
        "bundle_key_sha256": hashlib.sha256(bundle_key).hexdigest(),
        "access": "ok",
        "mode": "read-only",
    }
    print(json.dumps(report, indent=2))
    return 0


def probe_bundle_command(args: argparse.Namespace) -> int:
    install = _install_from_args(args)
    report = summarize_bundle(args.bundle, install.metadata_path)
    print(json.dumps(report, indent=2))
    return 0


DEFAULT_CATALOG = Path("workspace/catalog.sqlite")


def build_catalog_command(args: argparse.Namespace) -> int:
    from ap_modding import catalog

    install = _install_from_args(args)
    print(json.dumps(catalog.build(args.index, install, args.catalog), indent=2))
    return 0


def characters_command(args: argparse.Namespace) -> int:
    from ap_modding.catalog import Catalog
    from ap_modding.characters import find_characters

    chars = find_characters(Catalog(args.catalog))
    for cid in sorted(chars):
        char = chars[cid]
        if not char.editable and not args.all:
            continue
        parts = ", ".join(sorted(n for names in char.parts.values() for n in names))
        flag = "" if char.editable else "  [not supported]"
        print(f"{cid}  {parts}{flag}")
    return 0


def export_command(args: argparse.Namespace) -> int:
    from ap_modding.assets import AssetLoader
    from ap_modding.characters import find_characters
    from ap_modding.export_gltf import CharacterExporter

    loader = AssetLoader(_install_from_args(args), args.catalog)
    char = find_characters(loader.catalog).get(args.character)
    if char is None:
        print(f"unknown character {args.character}; see `apmod characters`")
        return 1
    if not char.editable:
        print(f"character {args.character} is not supported; export is disabled")
        return 1
    parts = char.part_assets(loader.catalog, args.lod)
    out = args.out or Path("workspace/exports") / f"char_{args.character}.glb"
    out.parent.mkdir(parents=True, exist_ok=True)
    for line in CharacterExporter(loader).export(parts, out):
        print(line)
    print(json.dumps({"character": args.character, "parts": parts, "file": str(out)}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="apmod",
        description="Azur Promilia cosmetic model modding tools.",
    )
    parser.add_argument(
        "--game-root",
        type=Path,
        help="Installed client root; defaults to AP_GAME_ROOT or the Yostar path.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    inspect_parser = commands.add_parser("inspect", help="Validate client access.")
    inspect_parser.set_defaults(handler=inspect_command)

    probe_parser = commands.add_parser(
        "probe-bundle",
        help="Load one Unity bundle and print its object-type summary.",
    )
    probe_parser.add_argument("bundle", type=Path)
    probe_parser.set_defaults(handler=probe_bundle_command)

    catalog_parser = commands.add_parser(
        "build-catalog", help="Build the asset catalog from an index."
    )
    catalog_parser.add_argument("index", type=Path, help="bundle index JSONL")
    catalog_parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    catalog_parser.set_defaults(handler=build_catalog_command)

    chars_parser = commands.add_parser("characters", help="List characters and their parts.")
    chars_parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    chars_parser.add_argument("--all", action="store_true", help="also list locked characters")
    chars_parser.set_defaults(handler=characters_command)

    export_parser = commands.add_parser("export", help="Export a character to .glb for Blender.")
    export_parser.add_argument("character", help="character id, e.g. 111001")
    export_parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    export_parser.add_argument("--lod", default="lod0")
    export_parser.add_argument("--out", type=Path)
    export_parser.set_defaults(handler=export_command)

    motions_parser = commands.add_parser(
        "motions", help="Export game animations of a character for the Blender preview."
    )
    motions_parser.add_argument("character", help="character id, e.g. 108001")
    motions_parser.add_argument(
        "--clips",
        default="Idle,Walk,Run,FastRun,RunStart,SlowWalk_Loop,Jump,DoubleJump,FallHigh,"
        "Personal1,Personal2,Personal3,FormationAdmission,Evade_Front,Skill1",
        help="comma-separated clip names (the character's own clips win over shared ones)",
    )
    motions_parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    motions_parser.add_argument("--out", type=Path)
    motions_parser.set_defaults(handler=motions_command)

    prep = commands.add_parser(
        "prepare",
        help="Ready-to-edit Blender files for playable characters (every skin).",
    )
    prep.add_argument("target", nargs="?", default="list", help="all, list, an id or a name")
    prep.add_argument("--force", action="store_true", help="redo characters already prepared")
    prep.add_argument("--rename", action="store_true", help="apply names.json to folders")
    prep.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    prep.set_defaults(handler=prepare_command)

    pre = commands.add_parser(
        "preset", help="Apply a Blender preset to prepared characters (and export their mods)."
    )
    pre.add_argument("preset", help="preset name (workspace/presets/<name>.json) or a path")
    pre.add_argument("targets", nargs="*", default=["all"], help="all, ids or names")
    pre.add_argument("--export", action="store_true", help="also export each character's mod")
    pre.set_defaults(handler=preset_command)

    mod_parser = commands.add_parser("mod", help="Build, install and restore mods.")
    mod_commands = mod_parser.add_subparsers(dest="mod_command", required=True)
    build_p = mod_commands.add_parser("build", help="Apply mods to copies of the game files.")
    install_p = mod_commands.add_parser(
        "install", help="Build mods (and English) and install them (with backup)."
    )
    for p in (build_p, install_p):
        p.add_argument("mod_dirs", type=Path, nargs="*", help="folders exported by the add-on")
        p.add_argument("--english", action="store_true", help="include the English patch")
        p.add_argument("--remove-skirts", action="store_true", help="no skirts on any mod")
        p.add_argument("--remove-tails", action="store_true", help="no tails on any mod")
        p.add_argument(
            "--no-camera-fade",
            action="store_true",
            help="all characters stay visible when the camera looks up from below",
        )
        p.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
        p.add_argument("--staging", type=Path, help="default: workspace/staging/current")
    build_p.set_defaults(handler=mod_build_command)
    install_p.set_defaults(handler=mod_install_command)
    restore_p = mod_commands.add_parser("restore", help="Put the original game files back.")
    restore_p.set_defaults(handler=mod_restore_command)
    status_p = mod_commands.add_parser("status", help="Show the installed mod, if any.")
    status_p.set_defaults(handler=mod_status_command)

    launch_parser = commands.add_parser(
        "launch", help="Start the game with the official launcher's arguments."
    )
    launch_parser.set_defaults(handler=launch_command)

    gui_parser = commands.add_parser("gui", help="Open the AP Mod Launcher window.")
    gui_parser.set_defaults(handler=gui_command)
    return parser


def motions_command(args: argparse.Namespace) -> int:
    from ap_modding.anim import export_motions
    from ap_modding.assets import AssetLoader
    from ap_modding.characters import find_characters

    loader = AssetLoader(_install_from_args(args), args.catalog)
    char = find_characters(loader.catalog).get(args.character)
    if char is None or not char.editable:
        print(f"character {args.character} is unknown or not supported")
        return 1
    parts = char.part_assets(loader.catalog)
    body = sorted(char.body_types)[0]
    clips = []
    for name in args.clips.split(","):
        for folder in (f"3C/{args.character}/Base", f"3C/1{body}0/Base"):
            hits = loader.catalog.search(
                f"Assets/Arts/Character/Animation/{folder}/%@{name}.anim", 2
            )
            if hits:
                clips.append(hits[0])
                break
        else:
            print(f"no clip named {name} for {args.character}")
    out = args.out or Path("workspace/exports/motions") / args.character
    for name, frames, channels in export_motions(loader, parts, clips, out):
        print(f"{name}: {frames} frames, {channels} animated channels -> {out / (name + '.npz')}")
    return 0


def _build(args: argparse.Namespace):
    from ap_modding.selection import DEFAULT_STAGING, build_selection

    if not args.mod_dirs and not args.english:
        raise SystemExit("nothing to build: give mod folders and/or --english")
    staging = args.staging or DEFAULT_STAGING
    flags = (
        ("skirt", args.remove_skirts),
        ("tail", args.remove_tails),
        ("fade", args.no_camera_fade),
    )
    remove = tuple(k for k, on in flags if on)
    build_selection(
        _install_from_args(args),
        args.mod_dirs,
        args.english,
        staging,
        catalog=args.catalog,
        remove=remove,
    )
    return staging


def mod_build_command(args: argparse.Namespace) -> int:
    staging = _build(args)
    print(f"staged in {staging}; install with `apmod mod install` (same arguments)")
    return 0


def mod_install_command(args: argparse.Namespace) -> int:
    from ap_modding.installer import install_mod

    staging = _build(args)
    plan = install_mod(_install_from_args(args), staging, replace=True)
    print(f"installed {plan['mod']} ({len(plan['files'])} files, originals backed up)")
    print("undo with: apmod mod restore")
    return 0


def mod_restore_command(args: argparse.Namespace) -> int:
    from ap_modding.installer import restore_mod

    restored, skipped = restore_mod(_install_from_args(args))
    for path in restored:
        print(f"restored {path}")
    for path in skipped:
        print(f"left alone (changed since install, e.g. game update): {path}")
    return 0


def mod_status_command(args: argparse.Namespace) -> int:
    from ap_modding.installer import status

    info = status(_install_from_args(args))
    if info is None:
        print("no mod installed")
        return 0
    print(f"installed: {info['mod']} at {info['installed']}")
    for path, state in info["state"]:
        print(f"  {state:9} {path}")
    return 0


def launch_command(args: argparse.Namespace) -> int:
    from ap_modding.installer import game_running, launch

    if game_running():
        print("the game is already running")
        return 1
    launch(_install_from_args(args))
    return 0


def prepare_command(args: argparse.Namespace) -> int:
    from ap_modding import library
    from ap_modding.assets import AssetLoader

    loader = AssetLoader(_install_from_args(args), args.catalog)
    entries = library.playable(loader.catalog, loader=loader)
    if args.rename:
        library.rename(entries)
    if args.target == "list":
        for e in entries:
            state = "ok" if e.editable else "not supported"
            print(f"{e.id}  {e.name:20} body {e.body:5} skins {', '.join(e.skins):40} {state}")
        return 0
    wanted = [
        e
        for e in entries
        if args.target == "all" or args.target in (e.id, e.name) or args.target.lower() == e.slug()
    ]
    if not wanted:
        print(f"no playable character matches {args.target!r}; see `apmod prepare list`")
        return 1
    failures = 0
    for e in wanted:
        if not e.editable:
            print(f"{e.id} {e.name}: skipped (not supported)")
            continue
        print(f"{e.folder}:")
        try:
            library.prepare(loader, e, force=args.force)
        except Exception as exc:  # keep going with the other characters
            failures += 1
            print(f"  FAILED: {exc}")
    return 1 if failures else 0


def preset_command(args: argparse.Namespace) -> int:
    from ap_modding import library

    preset = Path(args.preset)
    if not preset.exists():
        preset = Path("workspace/presets") / f"{args.preset}.json"
    if not preset.exists():
        names = sorted(p.stem for p in Path("workspace/presets").glob("*.json"))
        print(f"no preset {args.preset!r}; saved presets: {', '.join(names) or 'none'}")
        return 1
    files = library.character_files(targets=args.targets)
    if not files:
        print("no prepared character files match; run `apmod prepare all` first")
        return 1
    print(f"applying {preset.stem} to {len(files)} character file(s)")
    return 1 if library.apply_preset(preset, files, export=args.export) else 0


def gui_command(args: argparse.Namespace) -> int:
    from ap_modding.launcher import main as launcher_main

    launcher_main()
    return 0


def main() -> int:
    args = build_parser().parse_args()
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
