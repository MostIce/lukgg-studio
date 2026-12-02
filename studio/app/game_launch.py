"""Start the game the standard Windows way (since 1.3).

1.0–1.2 launched through a native loader host; Batch D removed it and the native loader entirely
(external native mods are left to XXMI). The game is opened through the Windows shell (ShellExecuteEx, verb "open") exactly like a double-click:
the game's own manifest decides whether Windows asks for elevation. The arguments are the official
launcher's own parameters from game-launcher-config.json, as before. Nothing is injected and no
NativeHost or loader file is read or executed.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path

GAME_EXE = "AzurPromiliaJP.exe"


class LaunchError(RuntimeError):
    pass


class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG), ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR), ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int), ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", ctypes.c_void_p), ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD), ("hIconOrMonitor", wintypes.HANDLE), ("hProcess", wintypes.HANDLE)]


def launch(exe: Path, args: list[str], cwd: Path) -> int | None:
    """Open `exe` with `args` in `cwd`. Returns the new process ID, or None when Windows accepted the
    launch without one; raises LaunchError when Windows refused it (nothing was started)."""
    import subprocess
    exe, cwd = Path(exe), Path(cwd)
    if not exe.is_file():
        raise LaunchError(f"The game executable was not found: {exe}")
    info = SHELLEXECUTEINFOW()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000400  # SEE_MASK_NOCLOSEPROCESS | SEE_MASK_FLAG_NO_UI (errors are reported here)
    info.lpVerb = "open"
    info.lpFile = str(exe)
    info.lpParameters = subprocess.list2cmdline([str(a) for a in args])
    info.lpDirectory = str(cwd)
    info.nShow = 1  # SW_SHOWNORMAL
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = (ctypes.POINTER(SHELLEXECUTEINFOW),)
    shell.ShellExecuteExW.restype = wintypes.BOOL
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == 1223:
            raise LaunchError("The game launch was cancelled at the Windows permission prompt.")
        raise LaunchError(f"Windows could not start the game ({ctypes.FormatError(code).strip()}, error {code}).")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessId.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    if not info.hProcess:
        return None  # accepted (for example handed to an existing process): the caller confirms by process name
    try:
        pid = kernel.GetProcessId(info.hProcess)
    finally:
        kernel.CloseHandle(info.hProcess)
    return int(pid) or None


def launch_arguments(params: list[str]) -> list[str]:
    """The official launcher's parameters, plus its start marker; never native-loader options."""
    args = [str(a) for a in params]
    if not any(a.startswith("-start=") for a in args):
        args.append("-start=azurpromilia_launcher")
    return args
