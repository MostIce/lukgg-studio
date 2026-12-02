"""Process-scoped Windows workspace locks. The OS releases them on exit."""
from contextlib import contextmanager
import errno
import msvcrt
import time
from pathlib import Path


@contextmanager
def locked(path: Path, *, wait=True, timeout=900):
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    with path.open("a+b") as handle:
        while True:
            handle.seek(0)
            try:
                # Windows supports byte-range locks beyond EOF. Writing here
                # would fail if a different process already held the lock.
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError as error:
                if error.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                if not wait:
                    yield False
                    return
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Workspace is still busy ({path.name}).") from error
                time.sleep(0.1)
        try:
            yield True
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def shared_text(path, encoding="utf-8"):
    """Read an atomic JSON snapshot without blocking Windows file replacement."""
    import ctypes
    from ctypes import wintypes
    import os

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    open_file = kernel.CreateFileW
    open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                          wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_file.restype = wintypes.HANDLE
    handle = open_file(str(path), 0x80000000, 7, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "r", encoding=encoding) as reader:
        return reader.read()
