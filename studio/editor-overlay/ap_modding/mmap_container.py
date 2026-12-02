"""Read the client's MMap container format without touching the source file."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from Crypto.Cipher import AES

AES_KEY = bytes.fromhex("c622794f63860f3c6e18132e2f08892aff235ae89110595c1f1e3092c81cf297")
AES_IV = bytes.fromhex("9774562a1898c9f71b4a3a0af29edfeb")


@dataclass(frozen=True)
class MMapContents:
    source: Path | None
    content_start: int
    data: bytes

    @property
    def content(self) -> memoryview:
        return memoryview(self.data)[self.content_start :]


def _read_key_blob(data: bytes) -> tuple[int, bytes]:
    if len(data) < 8:
        raise ValueError("MMap header is truncated")
    version, wrapped_length = struct.unpack_from("<II", data)
    wrapped_end = 8 + wrapped_length
    if wrapped_length <= 0 or wrapped_end > len(data) or wrapped_length % 16:
        raise ValueError("MMap key block is invalid")
    plain = AES.new(AES_KEY, AES.MODE_CBC, AES_IV).decrypt(data[8:wrapped_end])
    padding = plain[-1]
    if not 1 <= padding <= 16 or plain[-padding:] != bytes([padding]) * padding:
        raise ValueError("MMap key padding is invalid")
    key = plain[:-padding]
    if version != 1 or len(key) != 4096:
        raise ValueError(f"unsupported MMap header: version={version}, key={len(key)}")
    return wrapped_end, key


def xor_mmap_in_place(data: bytearray, start: int, key: bytes) -> None:
    """Apply the position-dependent operation used by the client container."""

    if len(key) != 4096:
        raise ValueError("MMap key must contain exactly 4096 bytes")
    view = np.frombuffer(data, dtype=np.uint8)
    key_view = np.frombuffer(key, dtype=np.uint8)
    position = start
    while position < len(data):
        block = position >> 12
        end = min(len(data), (block + 1) << 12)
        rotation = int(key_view[block & 0xFF])
        indexes = (np.arange(position, end, dtype=np.int64) + rotation) & 0xFFF
        view[position:end] ^= key_view[indexes]
        position = end


def decode_mmap_bytes(raw: bytes, source: Path | None = None) -> MMapContents:
    data = bytearray(raw)
    content_start, key = _read_key_blob(data)
    xor_mmap_in_place(data, content_start, key)
    return MMapContents(source=source, content_start=content_start, data=bytes(data))


def open_mmap(path: str | Path) -> MMapContents:
    source = Path(path).expanduser().resolve()
    return decode_mmap_bytes(source.read_bytes(), source)
