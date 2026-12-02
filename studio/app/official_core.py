"""The official LUK.GG launcher integration as Studio sees it (alpha.4).

Studio is a companion: it never installs, patches or moves the official launcher integration. It
only reads where the official launcher is and whether its LUK.GG entry point uses the same core,
and it can ask that launcher program to run the upstream in-game Wiki window
(``<launcher> --luk-mod-window wiki [--reload|--quit] --luk-launcher-pid 0``, the exact command the
official launcher uses; core\\launcher\\mod-window.js keeps one window per mod and closes it once
neither the launcher nor the game runs).

Discovery follows windows-install-azuprojp-mods.bat: LUKMODS_LAUNCHER, the launcher's uninstall
entry (DisplayIcon), the folder beside the game folder, then <drive>:\\YostarGames."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

LAUNCHER_EXE = "AZUPRO_JP_Gamelauncher.exe"
UNINSTALL_KEY = r"Microsoft\Windows\CurrentVersion\Uninstall\bbbc3006-6fe5-52d1-8f2c-e554c31fefef"
WIKI_HOTKEYS = ("none", "Alt+W", "CommandOrControl+Shift+F", "F10")  # mods/wiki/wiki.js HOTKEYS
WIKI_FILES = ("mod.json", "wiki.js", "wiki.html", "build-index.js")  # the window needs its body, not only the shell
PUBLISHER = 'O="Yostar, Inc."'  # Authenticode subject of the official launcher (verified 2026-12-01)
_SIGNATURES: dict = {}


def signed_by_publisher(path: Path) -> bool:
    """A valid Authenticode signature from the official launcher's publisher. The path is passed
    through the environment, never into the command text. Cached per file identity."""
    try:
        info = path.stat()
    except OSError:
        return False
    key = (os.path.normcase(str(path)), info.st_size, info.st_mtime_ns)
    if key in _SIGNATURES:
        return _SIGNATURES[key]
    script = ("$s=Get-AuthenticodeSignature -LiteralPath $env:LUKGG_VERIFY_PATH;"
              "[Console]::Out.Write(([string]$s.Status)+'|'+[string]$s.SignerCertificate.Subject)")
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                             timeout=60, env={**os.environ, "LUKGG_VERIFY_PATH": str(path)},
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return False
    status, _, subject = out.partition("|")
    ok = status == "Valid" and (PUBLISHER in subject or 'O=Yostar, Inc.' in subject)
    _SIGNATURES[key] = ok
    return ok


def wiki_installed(core_home: Path) -> bool:
    wiki = Path(core_home) / "mods" / "wiki"
    return all((wiki / name).is_file() for name in WIKI_FILES) and (Path(core_home) / "core/launcher/mod-window.js").is_file()


def _registry_launchers() -> list[Path]:
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + UNINSTALL_KEY),
                      (winreg.HKEY_CURRENT_USER, "Software\\" + UNINSTALL_KEY),
                      (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + UNINSTALL_KEY)):
        try:
            with winreg.OpenKey(hive, key) as handle:
                value, _ = winreg.QueryValueEx(handle, "DisplayIcon")
        except OSError:
            continue
        text = str(value).split(",")[0].strip().strip('"')
        if text:
            found.append(Path(text))
    return found


def candidates(game_root: Path | None) -> list[Path]:
    out = []
    if os.environ.get("LUKMODS_LAUNCHER"):
        out.append(Path(os.environ["LUKMODS_LAUNCHER"]))
    out += _registry_launchers()
    if game_root:
        out.append(Path(game_root).parent / "AZUPRO_JP_Gamelauncher" / LAUNCHER_EXE)
    out += [Path(f"{d}:\\YostarGames\\AZUPRO_JP_Gamelauncher") / LAUNCHER_EXE for d in "CDEFGHIJKLMNOPQRSTUVWXYZ"]
    seen, unique = set(), []
    for p in out:
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def find_launcher(game_root: Path | None) -> Path | None:
    """The first candidate that is a file named like the launcher (not yet trusted: see integration)."""
    for path in launchers(game_root):
        return path
    return None


def launchers(game_root: Path | None):
    for path in candidates(game_root):
        try:
            if path.name.casefold() == LAUNCHER_EXE.casefold() and path.is_file() and not path.is_symlink():
                yield path.resolve()
        except OSError:
            continue


def integration(game_root: Path | None, core_home: Path, verify=signed_by_publisher) -> dict:
    """{'launcher', 'integrated', 'sameCore', 'launcherVersion', 'problem'} (read-only). The first
    candidate that is signed by the publisher and carries a live LUK.GG entry point wins; a
    candidate failing either check is skipped (Codex review)."""
    first = None
    for launcher in launchers(game_root):
        result = _integration(launcher, core_home, verify)
        if result["integrated"] and result["sameCore"]:
            return result
        first = first or result
    return first or {"launcher": "", "integrated": False, "sameCore": False, "launcherVersion": "",
                     "problem": "The official Azur Promilia launcher was not found."}


def _integration(launcher: Path, core_home: Path, verify) -> dict:
    result = {"launcher": str(launcher), "integrated": False, "sameCore": False, "launcherVersion": "", "problem": ""}
    if not verify(launcher):
        result["problem"] = "The official launcher program could not be verified (it is not signed by its publisher)."
        return result
    resources = launcher.parent / "resources"
    app = resources / "app"
    try:
        config = json.loads((app / "luk-mods.json").read_text("utf-8"))
    except (OSError, ValueError):
        config = None
    # Electron runs resources\app.asar when it exists: a launcher update that restores it makes a
    # leftover resources\app\ inactive.
    if (resources / "app.asar").exists() or not (app / "main.js").is_file() or not (resources / "launcher.asar").is_file() or not isinstance(config, dict):
        result["problem"] = ("The official launcher does not have the LUK.GG integration (it may have been updated or "
                             "repaired). Run the official LUK.GG installer to add it again.")
        return result
    result["integrated"] = True
    result["launcherVersion"] = str(config.get("launcherVersion") or "")
    mod_dir = str(config.get("modDir") or "")
    try:
        same = bool(mod_dir) and os.path.normcase(str(Path(mod_dir).resolve())) == os.path.normcase(str(Path(core_home).resolve()))
    except OSError:
        same = False
    result["sameCore"] = same
    if not same:
        result["problem"] = "The official launcher uses a different LUK.GG core folder than Studio."
    return result


def wiki_window(game_root: Path | None, core_home: Path, mode: str, verify=signed_by_publisher) -> str:
    """Start or reload ('reload': upstream starts the window or passes the new settings to the
    running one) or close ('quit') the upstream Wiki window. Runs only the verified launcher
    program with fixed arguments, as the normal user, detached; one request per change."""
    if mode not in ("reload", "quit"):
        raise ValueError("Invalid Wiki window request")
    info = integration(game_root, core_home, verify)
    if not (info["integrated"] and info["sameCore"]):
        raise RuntimeError(info["problem"] or "The official LUK.GG launcher integration is not available.")
    if not wiki_installed(core_home):
        raise RuntimeError("The LUK.GG Wiki is not downloaded yet. Turn it on once in the official launcher's Mods window.")
    args = [info["launcher"], "--luk-mod-window", "wiki", "--" + mode, "--luk-launcher-pid", "0"]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(args, cwd=str(Path(info["launcher"]).parent), close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return info["launcher"]


def wiki_log(core_home: Path, limit: int = 4) -> list[str]:
    """The Wiki window's latest log lines from the core's log.txt (hotkey taken, index errors)."""
    try:
        with open(Path(core_home) / "log.txt", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    return [line for line in lines if "[window:wiki]" in line][-limit:]


def open_launcher(game_root: Path | None, core_home: Path, verify=signed_by_publisher) -> str:
    """Open the verified official launcher through Explorer (normal user rights, no arguments)."""
    info = integration(game_root, core_home, verify)
    launcher = info.get("launcher")
    if not launcher or not verify(Path(launcher)):
        raise RuntimeError(info.get("problem") or "The official Azur Promilia launcher was not found.")
    explorer = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
    subprocess.Popen([str(explorer), launcher], close_fds=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return launcher
