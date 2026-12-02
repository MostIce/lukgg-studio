"""Access the current client's IL2CPP metadata and Unity bundle key."""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

import numpy as np

BUNDLE_KEY_SHA256 = "15f4257def58793b4114e90b4043348850b591dcd630163386394d85ef1cdcc4"

# Current release transform profile. Keep profiles versioned when the client changes.
OPS = (
    ("s", 0xF233C4FA, 0xD5, -0x44),
    ("x", 0x4FB30CF2, 0xED, 0xFC),
    ("r", 0x7588462A, 0x45, -4),
    ("w", 0x889C58A2, 0xDD, -0x5EDF83D4),
    ("x", 0x4B309B5A, 0xB5, 0xA4),
    ("p", 0x07240752, 0xCD, 0x581D205C),
    ("r", 0x77EFC48A, 0x25, -4),
    ("r", 0x4EA54A02, 0xBD, -4),
    ("r", 0x31C8C1BA, 0x95, -4),
    ("w", 0xC58E51B2, 0xAD, -0x316F4244),
    ("x", 0xDF5201EA, 0x05, 0xB4),
    ("r", 0x12937C62, 0x9D, -4),
    ("x", 0xDB35E71A, 0x75, 0x64),
    ("x", 0x5B433B12, 0x8D, 0x1C),
    ("r", 0xCBACA04A, 0xE5, -4),
    ("s", 0x21FEFEC2, 0x7D, -0x4C),
    ("w", 0xAFB92D7A, 0x55, -0x2BC4483C),
    ("s", 0x3B04A572, 0x6D, -0x7C),
    ("p", 0xA79E8EAA, 0xC5, 0x1607A274),
    ("w", 0x15A5E022, 0x5D, 0x57823FAC),
    ("x", 0x60CE72DA, 0x35, 0x24),
    ("s", 0xA7C75FD2, 0x4D, 0x24),
    ("x", 0xEFACBC0A, 0xA5, 0xD4),
    ("p", 0xB0108282, 0x3D, 0x4DB8F50C),
    ("w", 0x4C9CD93A, 0x15, -0x58FD3E7C),
    ("w", 0x63263932, 0x2D, 0x70F3E13C),
    ("s", 0x20E1CA6A, 0x85, -0x34),
    ("s", 0xF39383E2, 0x1D, -0x6C),
    ("r", 0x26FE8F9A, 0xF5, -4),
    ("w", 0x46901392, 0x0D, -0x391C7164),
    ("x", 0x5AB628CA, 0x65, 0x94),
    ("s", 0x7E5D4642, 0xFD, 0x34),
)


def _transform(rows: np.ndarray, width: int, operands: bytes) -> None:
    for _ in range(2):
        for kind, constant, operand_index, value in OPS:
            index = constant % width
            if kind == "x":
                rows[:, index] ^= operands[operand_index] ^ value
            elif kind == "s":
                column = rows[:, index].astype(np.int32)
                rows[:, index] = ((column - operands[operand_index] + value) & 0xFF).astype(
                    np.uint8
                )
            elif kind == "r":
                rotation = (operands[operand_index] + value) & 7
                column = rows[:, index].astype(np.uint16)
                rows[:, index] = ((column >> rotation) | (column << (8 - rotation))).astype(
                    np.uint8
                )
            elif kind == "w":
                other = ((operands[operand_index] + value) & 0xFFFFFFFF) % width
                temporary = rows[:, index].copy()
                rows[:, index] = rows[:, other]
                rows[:, other] = temporary
            else:
                other = ((operands[operand_index] + value) & 0xFFFFFFFF) % width
                changed = ((rows[:, other].astype(np.int32) - 1) & 0xFF).astype(np.uint8)
                rows[:, index] = (
                    (rows[:, index].astype(np.int32) - changed.astype(np.int32)) & 0xFF
                ).astype(np.uint8)
                rows[:, other] = changed


def decode_global_metadata(path: str | Path) -> bytes:
    raw = Path(path).expanduser().resolve().read_bytes()
    if len(raw) < 0x148:
        raise ValueError("global metadata header is truncated")
    payload_size = struct.unpack_from("<I", raw, 4)[0]
    operands = raw[8:0x108]
    payload = bytearray(raw[0x148 : 0x148 + payload_size])
    if len(payload) != payload_size:
        raise ValueError("global metadata payload is truncated")
    array = np.frombuffer(payload, dtype=np.uint8)
    full_blocks = payload_size // 64
    if full_blocks:
        _transform(array[: full_blocks * 64].reshape(full_blocks, 64), 64, operands)
    remainder = payload_size % 64
    if remainder:
        _transform(array[full_blocks * 64 :].reshape(1, remainder), remainder, operands)
    if payload[:8] != b"CODEPHIL" or payload[8:12] != b"\xaf\x1b\xb1\xfa":
        raise ValueError("global metadata profile does not match this client build")
    return bytes(payload[8:])


def recover_bundle_key(metadata: bytes, expected_sha256: str = BUNDLE_KEY_SHA256) -> bytes:
    if len(metadata) < 32:
        raise ValueError("decoded metadata is truncated")
    header = struct.unpack_from("<8I", metadata, 0)
    table_offset, table_size, data_offset, data_size = header[2:6]
    literal_data = memoryview(metadata)[data_offset : data_offset + data_size]
    for position in range(table_offset, table_offset + table_size, 8):
        length, index = struct.unpack_from("<II", metadata, position)
        if length != 16 or index + length > len(literal_data):
            continue
        candidate = bytes(literal_data[index : index + length])
        if hashlib.sha256(candidate).hexdigest() == expected_sha256:
            return candidate
    raise ValueError("Unity bundle key was not found in this metadata build")
