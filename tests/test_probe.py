"""probe.py 测试：mmap 读取路径（不得泄漏 memoryview）、nonce 歧义告警。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from _util import chunk, plain_usm

from hoyo_usm import probe
from hoyo_usm.config import bundled_keys_dir

NONCE_MARKER = b"<NULL>\x00VIDEO_HDRINFO"


class TestProbe(unittest.TestCase):
    def _probe(self, data: bytes) -> dict:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.usm"
            p.write_bytes(data)
            return probe.probe_file(p, game="zzz", keys_dir=bundled_keys_dir())

    def test_plain_usm(self):
        out = self._probe(plain_usm())
        self.assertEqual(out["game"], "zzz")
        self.assertEqual(out["video"]["kind"], "vp9")
        self.assertEqual(out["video"]["blocks"], 2)
        self.assertFalse(out["truncated"])
        self.assertEqual(out["size"], len(plain_usm()))

    def test_frame_count_warning(self):
        out = self._probe(plain_usm(2, declared=5))
        self.assertTrue(any("帧数对账失败" in w for w in out["warnings"]))

    def test_truncated_warning(self):
        out = self._probe(plain_usm()[:-5])
        self.assertTrue(out["truncated"])
        self.assertTrue(any("截断" in w for w in out["warnings"]))

    def test_ambiguous_nonce_warning(self):
        # aes 条目 + 两个不同 nonce → 必须告警且 nonce 报 None
        data = plain_usm() + b"\x00" * 8 + b"A" * 8 + NONCE_MARKER + b"\x00" * 8 + b"B" * 8 + NONCE_MARKER
        out = self._probe(data)
        self.assertIsNone(out["nonce"])
        self.assertTrue(any("nonce" in w for w in out["warnings"]))

    def test_audio_stream_reported(self):
        data = plain_usm() + chunk(b"@SFA", b"audio-data", chno=0)
        out = self._probe(data)
        self.assertEqual([a["chno"] for a in out["audio"]], [0])
        self.assertTrue(any("无音轨" in w or "请反馈" in w for w in out["warnings"]))


if __name__ == "__main__":
    unittest.main()
