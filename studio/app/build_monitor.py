"""Field diagnostics for Prepare: what the build's worker processes and the rest of the PC did.

1.0 field builds spent ~6x more CPU in the clip worker processes than isolated runs on the same
work, while the backend process itself matched. This samples, once a second while a build
runs: every process's CPU time, the backend's descendants' thread counts and I/O operation
counts, and system CPU use; then logs one summary line. Read-only, app-side (not part of the
builder's cache identity), and failure-tolerant: diagnostics never affect a build.
"""
import ctypes
import os
import threading
import time
from ctypes import wintypes

TH32CS_SNAPPROCESS = 0x2
QUERY = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG), ("dwFlags", wintypes.DWORD),
                ("szExeFile", wintypes.WCHAR * 260)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.GetProcessTimes.argtypes = (wintypes.HANDLE,) + (ctypes.POINTER(wintypes.FILETIME),) * 4
    k.GetProcessIoCounters.argtypes = (wintypes.HANDLE, ctypes.POINTER(IO_COUNTERS))
    k.GetSystemTimes.argtypes = (ctypes.POINTER(wintypes.FILETIME),) * 3
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    return k


def _ft(t):
    return ((t.dwHighDateTime << 32) | t.dwLowDateTime) / 1e7


def snapshot(k):
    """pid -> (exe, parent, threads, cpu seconds or None, io ops or None, created)"""
    out = {}
    snap = k.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            pid = entry.th32ProcessID
            cpu = io = created = None
            handle = k.OpenProcess(QUERY, False, pid) if pid else None
            if handle:
                try:
                    times = [wintypes.FILETIME() for _ in range(4)]
                    if k.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
                        created, cpu = _ft(times[0]), _ft(times[2]) + _ft(times[3])
                    counters = IO_COUNTERS()
                    if k.GetProcessIoCounters(handle, ctypes.byref(counters)):
                        io = (counters.ReadOperationCount, counters.ReadTransferCount)
                finally:
                    k.CloseHandle(handle)
            out[pid] = (entry.szExeFile, entry.th32ParentProcessID, entry.cntThreads, cpu, io, created)
            ok = k.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k.CloseHandle(snap)
    return out


class BuildMonitor:
    def __init__(self, interval=1.0):
        self.interval, self.samples, self.error = interval, [], None
        self._stop = threading.Event()
        self._thread = None

    def __enter__(self):
        if os.name == "nt":
            self._thread = threading.Thread(target=self._run, name="build-monitor", daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join(5)
        return False

    def _system(self, k):
        idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        return _ft(idle), _ft(kernel) + _ft(user)  # kernel time includes idle time

    def _run(self):
        try:
            k = _k32()
            while True:
                self.samples.append((time.perf_counter(), self._system(k), snapshot(k)))
                if self._stop.wait(self.interval):
                    self.samples.append((time.perf_counter(), self._system(k), snapshot(k)))
                    return
        except Exception as exc:  # diagnostics only
            self.error = repr(exc)

    def summary(self):
        if self.error or len(self.samples) < 2:
            return f"Build monitor: no data ({self.error or 'build too short'})."
        me = os.getpid()
        (t0, (idle0, total0), first), (t1, (idle1, total1), last) = self.samples[0], self.samples[-1]
        busy = 1 - (idle1 - idle0) / max(total1 - total0, 1e-9)
        # Descendants of this backend seen in any sample, keyed by (pid, created) against PID reuse.
        seen, family = {}, {me}
        for _, _, procs in self.samples:
            for pid, (exe, parent, threads, cpu, io, created) in procs.items():
                if parent in family and pid not in family and pid != me:
                    family.add(pid)
            for pid in family - {me}:
                if pid in procs:
                    exe, parent, threads, cpu, io, created = procs[pid]
                    key = (pid, created)
                    old = seen.get(key, (exe, 0, None, None))
                    seen[key] = (exe, max(old[1], threads), cpu if cpu is not None else old[2], io if io is not None else old[3])
        workers = [v for v in seen.values() if v[0].lower().startswith("python")]
        worker_cpu = sum(v[2] or 0 for v in workers)
        ops = sum((v[3] or (0, 0))[0] for v in workers)
        mb = sum((v[3] or (0, 0))[1] for v in workers) / 2 ** 20
        threads = max((v[1] for v in workers), default=0)
        # Other processes' CPU during the build (Defender, Blender, the game, browsers ...).
        others = {}
        for pid, (exe, _, _, cpu, _, created) in last.items():
            if pid in family or cpu is None:
                continue
            before = first.get(pid)
            start = before[3] if before and before[5] == created and before[3] is not None else 0.0  # 0: started during the build
            if cpu - start > 1.0:
                others[exe] = others.get(exe, 0.0) + cpu - start
        top = ", ".join(f"{exe} {cpu:.0f}s" for exe, cpu in sorted(others.items(), key=lambda x: -x[1])[:4]) or "none above 1 s"
        return (f"Build monitor: {t1 - t0:.0f}s, system CPU busy {busy:.0%} of {os.cpu_count()} logical processors; "
                f"{len(workers)} worker processes, CPU {worker_cpu:.0f}s, up to {threads} threads each, "
                f"{ops} file reads ({mb:.0f} MB); other processes' CPU: {top}.")
