"""Windows scheduling hints and diagnostics for foreground builds. No effect on build output.

Studio starts its backend without a console window. Windows may treat such a process as
background work (EcoQoS power throttling); Prepare is something the user waits for, so it asks
for normal execution speed explicitly. diagnostics() reports CPU time, peak memory, priority and
the throttling state so slow field builds can be attributed from the activity log.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

_EXECUTION_SPEED = 0x1
_PROCESS_POWER_THROTTLING = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling


class _Throttling(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG), ("StateMask", wintypes.ULONG)]


class _Memory(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def _kernel():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    for name in ("SetProcessInformation", "GetProcessInformation"):
        function = getattr(kernel, name)
        function.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        function.restype = wintypes.BOOL
    kernel.GetPriorityClass.argtypes = (wintypes.HANDLE,)
    kernel.GetPriorityClass.restype = wintypes.DWORD
    return kernel


def prefer_full_speed() -> bool:
    """Opt this process out of EcoQoS execution-speed throttling. Returns False if unsupported."""
    if sys.platform != "win32":
        return False
    try:
        kernel = _kernel()
        state = _Throttling(1, _EXECUTION_SPEED, 0)
        return bool(kernel.SetProcessInformation(kernel.GetCurrentProcess(), _PROCESS_POWER_THROTTLING,
                                                 ctypes.byref(state), ctypes.sizeof(state)))
    except (OSError, AttributeError):
        return False


def diagnostics() -> dict:
    """CPU seconds, peak working set, priority class and throttling state of this process."""
    result = {"cpu_s": round(time.process_time(), 1)}
    if sys.platform != "win32":
        return result
    try:
        kernel = _kernel()
        process = kernel.GetCurrentProcess()
        memory = _Memory()
        memory.cb = ctypes.sizeof(memory)
        psapi = ctypes.WinDLL("psapi")
        psapi.GetProcessMemoryInfo.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD)
        if psapi.GetProcessMemoryInfo(process, ctypes.byref(memory), memory.cb):
            result["peak_mb"] = round(memory.PeakWorkingSetSize / 2**20)
        result["priority"] = {0x20: "normal", 0x4000: "below-normal", 0x40: "idle", 0x8000: "above-normal",
                              0x80: "high"}.get(kernel.GetPriorityClass(process), "other")
        state = _Throttling(1, 0, 0)
        if kernel.GetProcessInformation(process, _PROCESS_POWER_THROTTLING, ctypes.byref(state), ctypes.sizeof(state)):
            if not state.ControlMask & _EXECUTION_SPEED:
                result["throttling"] = "system-managed"
            else:
                result["throttling"] = "on" if state.StateMask & _EXECUTION_SPEED else "off"
    except (OSError, AttributeError):
        pass
    return result


def summary() -> str:
    d = diagnostics()
    parts = [f"CPU {d['cpu_s']:.0f}s"]
    if "peak_mb" in d:
        parts.append(f"peak memory {d['peak_mb']} MB")
    if "priority" in d:
        parts.append(f"priority {d['priority']}")
    if "throttling" in d:
        parts.append(f"power throttling {d['throttling']}")
    return ", ".join(parts)
