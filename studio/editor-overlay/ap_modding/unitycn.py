"""Read and write the client's encrypted UnityFS bundles byte-compatibly.

The block cipher is a nibble substitution applied to LZ4 control bytes only
(tokens, length-extension bytes, match offsets). Decryption mirrors UnityPy's
ArchiveStorageDecryptor; encryption walks the *plaintext* LZ4 stream with the
same control flow and applies the inverse substitution.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

import lz4.block
from Crypto.Cipher import AES

ENCRYPTED_BLOCK = 0x100
COMPRESSION_MASK = 0x3F
CHUNK = 0x20000


def _ecb_xor(key16: bytes, data16: bytes, keybytes: bytes) -> bytes:
    mask = AES.new(keybytes, AES.MODE_ECB).encrypt(key16)
    return bytes(a ^ b for a, b in zip(data16, mask, strict=True))


class BlockCipher:
    def __init__(self, cn_blob: bytes, bundle_key: bytes, signature: bytes):
        # cn_blob: u32 unknown, (16 data, 16 key, 1 pad), (16 data_sig, 16 key_sig, 1 pad)
        data, key = cn_blob[4:20], cn_blob[20:36]
        data_sig, key_sig = cn_blob[37:53], cn_blob[53:69]
        if _ecb_xor(key_sig, data_sig, bundle_key) != signature:
            raise ValueError("bundle key does not match this bundle's signature")
        plain = _ecb_xor(key, data, bundle_key)
        nibbles = bytes(n for b in plain for n in (b >> 4, b & 0xF))
        self.index = nibbles[:16]
        self.sub = bytes(nibbles[16 + i * 4 + j] for j in range(4) for i in range(4))
        if sorted(self.index) != list(range(16)):
            raise ValueError("substitution table is not a permutation")
        self.inverse = bytes(self.index.index(v) for v in range(16))

    def _shift(self, i: int) -> int:
        s = self.sub
        return s[((i >> 2) & 3) + 4] + s[i & 3] + s[((i >> 4) & 3) + 8] + s[((i & 0xFF) >> 6) + 12]

    def _dec(self, c: int, i: int) -> int:
        b = self._shift(i)
        return ((self.index[c & 0xF] - b) & 0xF) | (((self.index[c >> 4] - b) & 0xF) << 4)

    def _enc(self, p: int, i: int) -> int:
        b = self._shift(i)
        return self.inverse[((p & 0xF) + b) & 0xF] | (self.inverse[((p >> 4) + b) & 0xF] << 4)

    def _walk(self, data: bytearray, index: int, encrypt: bool) -> bytearray:
        """Apply the cipher to every LZ4 control byte; control flow uses plaintext values."""
        n = len(data)
        offset = 0
        while offset < n:
            i = index
            pos = offset

            def step(pos: int, i: int) -> tuple[int, int, int]:
                if encrypt:
                    plain = data[pos]
                    data[pos] = self._enc(plain, i)
                else:
                    data[pos] = self._dec(data[pos], i)
                    plain = data[pos]
                return plain, pos + 1, i + 1

            token, pos, i = step(pos, i)
            literal = token >> 4
            if literal == 0xF:
                b = 0xFF
                while b == 0xFF:
                    b, pos, i = step(pos, i)
                    literal += b
            pos += literal
            if pos < n:
                _, pos, i = step(pos, i)
                _, pos, i = step(pos, i)
                if token & 0xF == 0xF:
                    b = 0xFF
                    while b == 0xFF:
                        b, pos, i = step(pos, i)
            offset = pos
            index += 1
        return data

    def decrypt(self, block: bytes, index: int) -> bytes:
        return bytes(self._walk(bytearray(block), index, encrypt=False))

    def encrypt(self, block: bytes, index: int) -> bytes:
        return bytes(self._walk(bytearray(block), index, encrypt=True))


@dataclass
class Block:
    usize: int
    csize: int
    flags: int


@dataclass
class Node:
    offset: int
    size: int
    flags: int
    path: str


@dataclass
class Bundle:
    signature: bytes
    version: int
    player: bytes
    engine: bytes
    flags: int
    cn_blob: bytes
    blocks: list[Block]
    nodes: list[Node]
    raw_blocks: list[bytes]  # stored (still-encrypted) block bytes
    # Some client builds append an opaque payload after the UnityFS blocks. Unity and
    # UnityPy leave it alone; it must survive a rebuilt bundle byte-for-byte as well.
    trailing: bytes = b""

    def payload(self, cipher: BlockCipher) -> bytes:
        out = bytearray()
        for i, (b, raw) in enumerate(zip(self.blocks, self.raw_blocks, strict=True)):
            comp = b.flags & COMPRESSION_MASK
            data = cipher.decrypt(raw, i) if (b.flags & ENCRYPTED_BLOCK and comp) else raw
            out += lz4.block.decompress(data, b.usize) if comp in (2, 3) else data
        return bytes(out)


def _cstr(buf: bytes, pos: int) -> tuple[bytes, int]:
    end = buf.index(b"\0", pos)
    return buf[pos:end], end + 1


def _align(pos: int, n: int = 16) -> int:
    return (pos + n - 1) // n * n


def parse(buf: bytes) -> Bundle:
    sig, p = _cstr(buf, 0)
    if sig != b"UnityFS":
        raise ValueError("not a UnityFS bundle")
    (version,) = struct.unpack_from(">I", buf, p)
    p += 4
    player, p = _cstr(buf, p)
    engine, p = _cstr(buf, p)
    total, csize, usize, flags = struct.unpack_from(">qIII", buf, p)
    p += 20
    if total != len(buf):
        raise ValueError(f"bundle size field {total} != buffer {len(buf)}")
    if flags & 0x80:
        raise ValueError("block info at end is not supported")
    if not flags & 0x400:
        raise ValueError("bundle is not encrypted; unexpected for this client")
    cn_blob = buf[p : p + 70]
    p += 70
    p = _align(p)
    info = buf[p : p + csize]
    p += csize
    info = lz4.block.decompress(info, usize) if flags & COMPRESSION_MASK in (2, 3) else info
    q = 16
    (count,) = struct.unpack_from(">i", info, q)
    q += 4
    blocks = []
    for _ in range(count):
        blocks.append(Block(*struct.unpack_from(">IIH", info, q)))
        q += 10
    (ncount,) = struct.unpack_from(">i", info, q)
    q += 4
    nodes = []
    for _ in range(ncount):
        off, size, nflags = struct.unpack_from(">qqI", info, q)
        q += 20
        path, q = _cstr(info, q)
        nodes.append(Node(off, size, nflags, path.decode()))
    if flags & 0x200:
        p = _align(p)
    raw_blocks = []
    for b in blocks:
        raw_blocks.append(buf[p : p + b.csize])
        p += b.csize
    return Bundle(
        sig,
        version,
        player,
        engine,
        flags,
        cn_blob,
        blocks,
        nodes,
        raw_blocks,
        buf[p:],
    )


def build(template: Bundle, cipher: BlockCipher, files: list[tuple[str, int, bytes]]) -> bytes:
    """Write a new encrypted bundle with the template's header/key blob and new node files."""
    payload = bytearray()
    nodes = []
    for path, nflags, data in files:
        nodes.append(Node(len(payload), len(data), nflags, path))
        payload += data
    block_flags = template.blocks[0].flags if template.blocks else (ENCRYPTED_BLOCK | 3)
    comp = block_flags & COMPRESSION_MASK
    blocks, raw = [], []
    for i, start in enumerate(range(0, len(payload), CHUNK)):
        chunk = bytes(payload[start : start + CHUNK])
        packed = lz4.block.compress(chunk, mode="high_compression", compression=9, store_size=False)
        if comp in (2, 3) and len(packed) < len(chunk):
            blocks.append(Block(len(chunk), len(packed), block_flags))
            raw.append(cipher.encrypt(packed, i) if block_flags & ENCRYPTED_BLOCK else packed)
        else:
            plain_flags = block_flags & ~(COMPRESSION_MASK | ENCRYPTED_BLOCK)
            blocks.append(Block(len(chunk), len(chunk), plain_flags))
            raw.append(chunk)
    info = bytearray(16)
    info += struct.pack(">i", len(blocks))
    for b in blocks:
        info += struct.pack(">IIH", b.usize, b.csize, b.flags)
    info += struct.pack(">i", len(nodes))
    for n in nodes:
        info += struct.pack(">qqI", n.offset, n.size, n.flags) + n.path.encode() + b"\0"
    info_flags = template.flags & COMPRESSION_MASK
    packed_info = (
        lz4.block.compress(bytes(info), mode="high_compression", compression=9, store_size=False)
        if info_flags in (2, 3)
        else bytes(info)
    )
    head = bytearray(template.signature + b"\0")
    head += struct.pack(">I", template.version) + template.player + b"\0" + template.engine + b"\0"
    size_pos = len(head)
    head += struct.pack(">qIII", 0, len(packed_info), len(info), template.flags)
    head += template.cn_blob
    head += bytes(_align(len(head)) - len(head))
    head += packed_info
    if template.flags & 0x200:
        head += bytes(_align(len(head)) - len(head))
    out = head + b"".join(raw) + template.trailing
    struct.pack_into(">q", out, size_pos, len(out))
    return bytes(out)
