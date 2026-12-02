"""Read the client's YooAsset PackageManifest (FileVersion 2.3.1).

Layout verified against client 1.0.2: a header of length-prefixed strings, then
fixed-size tables. Only the tables the toolkit needs are decoded here.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

MANIFEST_SIGN = 0x0059_4F4F
ASSET_SIZE = 24
BUNDLE_SIZE = 56
PACK_SIZE = 48
_ALPHABET = b"\x000123456789abcdefghijklmnopqrstuvwxyz."


def _key_half(value: int) -> str:
    chars = []
    while value:
        value, rem = divmod(value, 38)
        chars.append(chr(_ALPHABET[rem]) if rem else "?")
    return "".join(reversed(chars))


def decode_key(data: bytes, offset: int) -> str:
    """Decode a Hash128 key (two u64 halves in base 38) to its file-name form."""
    low, high = struct.unpack_from("<QQ", data, offset)
    return _key_half(low) + _key_half(high)


@dataclass(frozen=True)
class Table:
    count: int
    offset: int
    record: int

    def at(self, index: int) -> int:
        return self.offset + index * self.record


@dataclass
class Manifest:
    data: bytes
    file_version: str
    package_name: str
    package_version: str
    bundles: Table
    packs: Table

    @classmethod
    def load(cls, path: str | Path) -> Manifest:
        return cls.parse(Path(path).read_bytes())

    @classmethod
    def parse(cls, data: bytes) -> Manifest:
        if len(data) < 4 or struct.unpack_from("<I", data, 0)[0] != MANIFEST_SIGN:
            raise ValueError("not a YooAsset manifest")
        pos = 4

        def text() -> str:
            nonlocal pos
            (length,) = struct.unpack_from("<H", data, pos)
            value = data[pos + 2 : pos + 2 + length].decode()
            pos += 2 + length
            return value

        def table(record: int) -> Table:
            nonlocal pos
            (count,) = struct.unpack_from("<i", data, pos)
            result = Table(count, pos + 4, record)
            pos += 4 + count * record
            return result

        file_version = text()
        pos += 3 + 8  # three flag bytes, two int32 settings
        text()  # build pipeline
        package_name = text()
        package_version = text()
        text()  # package note
        table(ASSET_SIZE)
        table(4)  # dependency ids
        bundles = table(BUNDLE_SIZE)
        table(4)  # references
        table(16)  # bundle name keys
        packs = table(PACK_SIZE)
        if pos != len(data):
            raise ValueError(f"manifest layout mismatch: parsed {pos} of {len(data)} bytes")
        return cls(data, file_version, package_name, package_version, bundles, packs)

    def pack_names(self) -> list[str]:
        return [decode_key(self.data, self.packs.at(i) + 16) for i in range(self.packs.count)]

    def pack_fingerprints(self) -> dict[str, tuple[int, int]]:
        """Pack name -> (byte size, CRC32) recorded by the current game manifest."""
        out = {}
        for i in range(self.packs.count):
            rec = self.packs.at(i)
            out[decode_key(self.data, rec + 16)] = (
                struct.unpack_from("<q", self.data, rec + 32)[0],
                struct.unpack_from("<I", self.data, rec + 44)[0],
            )
        return out

    def pack_layouts(self) -> dict[str, frozenset[tuple[int, int]]]:
        """Pack name -> its bundle (offset, size) layout, built in one manifest pass."""
        names = self.pack_names()
        layouts: dict[str, set[tuple[int, int]]] = {name: set() for name in names}
        for i in range(self.bundles.count):
            rec = self.bundles.at(i)
            pack = struct.unpack_from("<I", self.data, rec + 32)[0]
            if pack < len(names):
                layouts[names[pack]].add(
                    (
                        struct.unpack_from("<q", self.data, rec + 36)[0],
                        struct.unpack_from("<q", self.data, rec)[0],
                    )
                )
        return {name: frozenset(layout) for name, layout in layouts.items()}

    def pack_index(self, pack_stem: str) -> int:
        for i in range(self.packs.count):
            if decode_key(self.data, self.packs.at(i) + 16) == pack_stem:
                return i
        raise KeyError(f"pack {pack_stem} not in manifest")

    def bundles_in_pack(self, pack: int) -> list[tuple[int, int, int]]:
        """(offset, size, record position) of every bundle stored in the pack, by offset."""
        rows = []
        for i in range(self.bundles.count):
            rec = self.bundles.at(i)
            if struct.unpack_from("<I", self.data, rec + 32)[0] == pack:
                size = struct.unpack_from("<q", self.data, rec)[0]
                offset = struct.unpack_from("<q", self.data, rec + 36)[0]
                rows.append((offset, size, rec))
        return sorted(rows)


def splice_pack(
    manifest: bytes, pack_stem: str, pack: bytes, replacements: dict[int, bytes]
) -> tuple[bytes, bytes]:
    """Rebuild a pack with some bundles replaced (keyed by their original offset) and
    return (new pack, new manifest). Bundle offsets/sizes/CRCs and the pack's size/CRC
    are rewritten; nothing else in the manifest changes."""
    import zlib

    parsed = Manifest.parse(manifest)
    index = parsed.pack_index(pack_stem)
    rows = parsed.bundles_in_pack(index)
    covered = sum(size for _, size, _ in rows)
    if rows[0][0] != 0 or covered != len(pack):
        raise ValueError(f"pack {pack_stem}: manifest layout does not match the file")
    unknown = set(replacements) - {offset for offset, _, _ in rows}
    if unknown:
        raise ValueError(f"pack {pack_stem}: no bundle at offsets {sorted(unknown)}")
    out_manifest = bytearray(manifest)
    out_pack = bytearray()
    for offset, size, rec in rows:
        data = replacements.get(offset, pack[offset : offset + size])
        struct.pack_into("<q", out_manifest, rec, len(data))
        struct.pack_into("<I", out_manifest, rec + 8, zlib.crc32(data))
        struct.pack_into("<q", out_manifest, rec + 36, len(out_pack))
        out_pack += data
    rec = parsed.packs.at(index)
    struct.pack_into("<q", out_manifest, rec + 32, len(out_pack))
    struct.pack_into("<I", out_manifest, rec + 44, zlib.crc32(out_pack))
    return bytes(out_pack), bytes(out_manifest)
