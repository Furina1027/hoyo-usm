"""测试共用：合成 USM 块 / IVF 头 / 明文 USM（不依赖真实游戏文件）。"""

from __future__ import annotations

import struct


def chunk(magic: bytes, payload: bytes, *, chno: int = 0, dtype: int = 0,
          frame_time: int = 0, frame_rate: int = 0, ext: int = 24,
          padding: int = 0, corrupt_high_bit: bool = False) -> bytes:
    """按块头规格合成一个 USM 块（csize 不含前 8 字节头）。

    注意：csize 必须 ≥ usm.MIN_CSIZE(0x20)，所以 payload 至少 8 字节（ext=24 时）。
    """
    head = bytearray(8 + ext)
    head[0:4] = magic
    if corrupt_high_bit:
        head[0:4] = bytes(b | 0x80 for b in magic)
    struct.pack_into(">I", head, 4, ext + len(payload) + padding)
    head[9] = ext
    struct.pack_into(">H", head, 10, padding)
    head[12] = chno
    head[15] = dtype & 0x3
    struct.pack_into(">I", head, 16, frame_time)
    struct.pack_into(">I", head, 20, frame_rate)
    return bytes(head) + payload + b"\x00" * padding


def ivf_header(frame_count: int) -> bytes:
    """32 字节 IVF 文件头（VP9）。"""
    return (b"DKIF" + struct.pack("<HH", 0, 32) + b"VP90"
            + struct.pack("<HH", 1920, 1080)
            + struct.pack("<III", 30, 1, frame_count) + b"\x00" * 4)


def plain_usm(frame_count: int = 2, declared: int | None = None) -> bytes:
    """明文 VP9/IVF USM：declared 省略时与实际视频块数一致。"""
    declared = frame_count if declared is None else declared
    blocks = [chunk(b"CRID", b"\x00" * 16, dtype=1)]
    blocks.append(chunk(b"@SFV", ivf_header(declared) + b"frame0-data", frame_time=100))
    for i in range(1, frame_count):
        blocks.append(chunk(b"@SFV", b"frame%d-data" % i, frame_time=100 + i))
    return b"".join(blocks)
