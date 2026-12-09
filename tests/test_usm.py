"""usm.py 容器解析的合成数据单元测试（不需要真实游戏文件）。"""

from __future__ import annotations

import mmap
import struct
import tempfile
import unittest
from pathlib import Path

from _util import chunk, ivf_header

from hoyo_usm import usm

IVF_HEADER = ivf_header(57)


class TestParse(unittest.TestCase):
    def test_basic_parse(self):
        crid = chunk(b"CRID", b"\x00" * 16, dtype=1)
        v0 = chunk(b"@SFV", IVF_HEADER + b"frame0", frame_time=100, frame_rate=30)
        v1 = chunk(b"@SFV", b"frame1data", frame_time=133)
        meta = chunk(b"@SFV", b"@UTF" + b"\x00" * 64)          # VIDEO_HDRINFO 元数据表
        a0 = chunk(b"@SFA", b"audio000", chno=0)
        data = crid + v0 + meta + v1 + a0

        res = usm.parse_blocks(data)
        self.assertFalse(res.truncated)
        self.assertIsNone(res.error)
        self.assertEqual(len(res.blocks), 5)
        self.assertEqual(res.blocks[0].kind, b"CRID")
        self.assertEqual(res.blocks[1].payload, IVF_HEADER + b"frame0")
        self.assertEqual(res.blocks[1].frame_time, 100)
        self.assertEqual(res.blocks[2].is_meta, True)
        self.assertEqual(res.blocks[3].frame_time, 133)

        self.assertEqual(len(usm.video_blocks(res.blocks)), 2)   # meta 块被排除
        self.assertEqual(usm.read_nonce(data), None)

    def test_high_bit_magic(self):
        """magic 最高位混淆后判别结果不变。"""
        data = chunk(b"@SFV", b"x" * 10, corrupt_high_bit=True)
        res = usm.parse_blocks(data)
        self.assertEqual(res.blocks[0].kind, b"@SFV")
        self.assertEqual(len(usm.video_blocks(res.blocks)), 1)
        self.assertNotIn(b"@SFV", res.unknown_magics)

    def test_truncated_tail(self):
        data = chunk(b"@SFV", b"x" * 10)
        res = usm.parse_blocks(data[: len(data) - 5])
        self.assertTrue(res.truncated)
        self.assertIn("越界", res.error or "")

    def test_bad_csize(self):
        bad = b"@SFV" + struct.pack(">I", 3) + b"\x00" * 3
        res = usm.parse_blocks(bad)
        self.assertTrue(res.truncated)

    def test_trailing_garbage(self):
        data = chunk(b"@SFV", b"a" * 10) + chunk(b"@SFV", b"b" * 10)
        res = usm.parse_blocks(data + b"garbage!!!")
        self.assertTrue(res.truncated)
        self.assertEqual(res.blocks[0].payload, b"a" * 10)


class TestNonce(unittest.TestCase):
    def test_nonce_before_marker(self):
        marker = b"<NULL>\x00VIDEO_HDRINFO"
        nonce = bytes(range(8))
        data = b"\x00" * 64 + nonce + marker + b"\x00" * 32
        self.assertEqual(usm.read_nonce(data), nonce)

    def test_nonce_missing(self):
        self.assertIsNone(usm.read_nonce(b"\x00" * 128))
        self.assertIsNone(usm.read_nonce(b""))

    def test_nonce_ambiguous(self):
        """多处标记且 nonce 不一致 → 判不出该用哪个，必须返回 None 而不是猜一个。"""
        marker = b"<NULL>\x00VIDEO_HDRINFO"
        data = b"\x00" * 8 + b"A" * 8 + marker + b"\x00" * 8 + b"B" * 8 + marker
        self.assertEqual(usm.read_nonces(data), [b"A" * 8, b"B" * 8])
        self.assertIsNone(usm.read_nonce(data))

    def test_nonce_duplicate_same_value(self):
        marker = b"<NULL>\x00VIDEO_HDRINFO"
        data = b"\x00" * 8 + b"A" * 8 + marker + b"\x00" * 8 + b"A" * 8 + marker
        self.assertEqual(usm.read_nonce(data), b"A" * 8)


class TestZeroCopy(unittest.TestCase):
    def test_payload_is_memoryview(self):
        data = chunk(b"@SFV", b"payload-bytes")
        res = usm.parse_blocks(data)
        self.assertIsInstance(res.blocks[0].payload, memoryview)
        self.assertEqual(res.blocks[0].payload, b"payload-bytes")

    def test_parse_from_mmap(self):
        data = chunk(b"@SFV", b"frame0-data") + chunk(b"@SFA", b"audio-data", chno=1)
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.usm"
            p.write_bytes(data)
            with open(p, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                res = usm.parse_blocks(mm)
                summary = (len(usm.video_blocks(res.blocks)),
                           usm.audio_streams(res.blocks)[0].chno,
                           usm.read_nonce(mm))
                del res        # 释放 memoryview，否则关闭 mmap 会抛 BufferError
            self.assertEqual(summary, (1, 1, None))


class TestAudioStreams(unittest.TestCase):
    def test_grouping_by_chno(self):
        # HCA 头块前 3 字节混淆（HCA\0 → C8 C3 C1 00）
        hca_head = bytes([0xC8, 0xC3, 0xC1, 0x00]) + b"\x00" * 92
        adx_head = b"\x80\x00" + b"\x00" * 286
        data = (
            chunk(b"@SFA", hca_head, chno=0)
            + chunk(b"@SFA", hca_head[0:16], chno=0)
            + chunk(b"@SFA", adx_head, chno=1)
        )
        streams = usm.audio_streams(usm.parse_blocks(data).blocks)
        self.assertEqual([s.chno for s in streams], [0, 1])
        self.assertEqual(streams[0].codec, "HCA")
        self.assertEqual(streams[0].block_count, 2)
        self.assertEqual(streams[1].codec, "ADX")

    def test_keep_data_concat(self):
        data = chunk(b"@SFA", b"AAAABBBB", chno=2) + chunk(b"@SFA", b"CCCCDDDD", chno=2)
        s = usm.audio_streams(usm.parse_blocks(data).blocks)[0]
        self.assertEqual(b"".join(s.chunks), b"AAAABBBBCCCCDDDD")
        self.assertEqual(s.chunks, [b"AAAABBBB", b"CCCCDDDD"])


class TestIvf(unittest.TestCase):
    def test_ivf_info(self):
        info = usm.ivf_info(IVF_HEADER)
        self.assertIsNotNone(info)
        assert info is not None
        self.assertEqual(info.fourcc, "VP90")
        self.assertEqual((info.width, info.height), (1920, 1080))
        self.assertEqual((info.rate, info.scale), (30, 1))
        self.assertEqual(info.frame_count, 57)
        self.assertIsNone(usm.ivf_info(b"\x00" * 64))

    def test_looks_like(self):
        self.assertTrue(usm.looks_like_h264(b"\x00\x00\x00\x01\x67"))
        self.assertTrue(usm.looks_like_mpeg1(b"\x00\x00\x01\xb3"))


if __name__ == "__main__":
    unittest.main()
