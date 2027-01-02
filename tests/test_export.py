"""export.py 管线测试：目标选择、封装决策、单文件导出（假 ffmpeg）、批量报告。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _util import plain_usm

from hoyo_usm import export, usm, verify
from hoyo_usm import games as gmod
from hoyo_usm.audio import pcm
from hoyo_usm.keys import KeyStore


def make_target(path: Path, *, method: str | None = "plain") -> export.Target:
    return export.Target(game_id="zzz", rel_video="Sub/a.usm", path=path,
                         source="baseline", entry_method=method,
                         entry_key_hex="0" * 16 if method else None,
                         entry_audio_hex=None)


class _FakeFfmpeg:
    """把 _run_ffmpeg 换成"在输出路径写个空文件"，不真调 ffmpeg。"""

    def __call__(self, ffmpeg: str, args: list[str], *, hint: str = "") -> bytes:
        Path(args[-1]).write_bytes(b"muxed")
        return b""


class TestExportOne(unittest.TestCase):
    def setUp(self):
        self._run = mock.patch.object(pcm, "_run_ffmpeg", _FakeFfmpeg()).start()
        self.addCleanup(mock.patch.stopall)

    def _export(self, data: bytes, opts: export.Options, method: str | None = "plain"):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src = tmp / "a.usm"
            src.write_bytes(data)
            out = tmp / "out"
            res = export.export_one(make_target(src, method=method), opts, out, "ffmpeg")
            files = sorted(p.name for p in out.iterdir()) if out.is_dir() else []
            return res, out, files

    def test_plain_ok(self):
        res, _, files = self._export(plain_usm(), export.Options(audio="none", verify=False))
        self.assertEqual(res.status, "ok")
        self.assertEqual(files, ["a.webm"])

    def test_frame_count_mismatch_fails(self):
        res, _, _ = self._export(plain_usm(2, declared=3),
                                 export.Options(audio="none", verify=False))
        self.assertEqual(res.status, "fail")
        self.assertIn("帧数对账失败", res.msg)

    def test_truncated_fails(self):
        data = plain_usm()[:-5]
        res, _, _ = self._export(data, export.Options(audio="none", verify=False))
        self.assertEqual(res.status, "fail")
        self.assertIn("截断", res.msg)

    def test_skip_existing(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src = tmp / "a.usm"
            src.write_bytes(plain_usm())
            out = tmp / "out"
            out.mkdir()
            (out / "a.webm").write_bytes(b"old")
            res = export.export_one(make_target(src),
                                    export.Options(audio="none", verify=False, skip_existing=True),
                                    out, "ffmpeg")
            self.assertEqual(res.status, "skip")
            self.assertEqual((out / "a.webm").read_bytes(), b"old")

    def test_missing_key_quick_probe_pass(self):
        with mock.patch.object(verify, "ffmpeg_quick_decode_ok", return_value=(True, "")):
            res, _, files = self._export(plain_usm(),
                                         export.Options(audio="none", verify=False),
                                         method=None)
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.method, "plain(探测)")
        self.assertEqual(files, ["a.webm"])

    def test_missing_key_quick_probe_reject(self):
        with mock.patch.object(verify, "ffmpeg_quick_decode_ok", return_value=(False, "bad")):
            res, _, _ = self._export(plain_usm(),
                                     export.Options(audio="none", verify=False),
                                     method=None)
        self.assertEqual(res.status, "skip")
        self.assertEqual(res.msg, "缺密钥")

    def test_unknown_method_fails(self):
        res, _, _ = self._export(plain_usm(), export.Options(audio="none", verify=False),
                                 method="rot13")
        self.assertEqual(res.status, "fail")
        self.assertIn("未知加密形态", res.msg)

    def test_verify_failure_keeps_bad_artifact(self):
        with mock.patch.object(verify, "ffmpeg_full_decode_ok", return_value=(False, "boom")):
            res, _, files = self._export(plain_usm(), export.Options(audio="none", verify=True))
        self.assertEqual(res.status, "fail")
        self.assertEqual(files, ["a.webm.bad"])


class TestWriteVideoStream(unittest.TestCase):
    def test_head_captured(self):
        data = plain_usm()
        blocks = usm.video_blocks(usm.parse_blocks(data).blocks)
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "video.bin"
            head = export._write_video_stream(blocks, "plain", make_target(Path("x")), None, dst)
            expected = b"".join(bytes(b.payload) for b in blocks)
            self.assertEqual(head, expected[:export.HEAD_LEN])
            self.assertEqual(dst.read_bytes(), expected)


class TestSelectTargets(unittest.TestCase):
    def _store(self, tmp: Path) -> KeyStore:
        prof = gmod.GAMES["zzz"]
        (tmp / "nap_keys.json").write_text(json.dumps({
            "a": "000000000B3E3FD5", "b": "000000000B3E3FD6",
        }), encoding="utf-8")
        base = "ZenlessZoneZero_Data/StreamingAssets/Video/HD/"
        (tmp / "nap_history.json").write_text(json.dumps({
            base + "a.usm": {"versions": [{"version": "1.0.0"}, {"version": "2.0.0"}]},
            base + "b.usm": {"versions": [{"version": "2.0.0"}]},
            base + "gone.usm": {"versions": [{"version": "1.0.0"}]},
        }), encoding="utf-8")
        return KeyStore(tmp, key_file=prof.key_file, history_file=prof.history_file,
                        by_path_file=prof.by_path_file,
                        by_path_prefixes=prof.by_path_prefixes)

    def _root(self, tmp: Path) -> Path:
        root = tmp / "game"
        vid = root / "ZenlessZoneZero_Data/StreamingAssets/Video/HD"
        vid.mkdir(parents=True)
        (vid / "a.usm").write_bytes(b"0" * 16)
        (vid / "b.usm").write_bytes(b"0" * 16)
        return root

    def test_modes(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            store = self._store(tmp)
            root = self._root(tmp)
            prof = gmod.GAMES["zzz"]

            def names(mode, **kw):
                return sorted(t.rel_video for t in
                              export.select_targets(prof, root, store, mode=mode, **kw))

            self.assertEqual(names("new", version="2.0.0"), ["b.usm"])
            self.assertEqual(names("modified", version="2.0.0"), ["a.usm"])
            self.assertEqual(names("changed", version="2.0.0"), ["a.usm", "b.usm"])
            self.assertEqual(names("all"), ["a.usm", "b.usm"])
            # 导出侧 everything == all：历史里已删除的文件无从导出
            self.assertEqual(names("everything"), ["a.usm", "b.usm"])
            self.assertEqual(names("all", pattern="a*"), ["a.usm"])
            self.assertEqual(names("all", limit=1), ["a.usm"])


class TestRunBatch(unittest.TestCase):
    def test_report_name_and_dedup(self):
        with mock.patch.object(pcm, "_run_ffmpeg", _FakeFfmpeg()), \
             tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            src = tmp / "a.usm"
            src.write_bytes(plain_usm())
            targets = [make_target(src), make_target(src)]
            targets[1].rel_video = "Other/a.usm"
            out = tmp / "out"
            report = export.run_batch(targets, export.Options(audio="none", verify=False),
                                      out, "ffmpeg")
            self.assertEqual(report["summary"]["ok"], 2)
            name = Path(report["report_path"]).name
            self.assertRegex(name, r"^_export_log_zzz_\d{8}-\d{6}\.json$")
            # 同名不同目录 → 平铺文件名加序号消歧
            self.assertTrue((out / "a.webm").is_file())
            self.assertTrue((out / "a_2.webm").is_file())


class TestPcmVerdict(unittest.TestCase):
    def _wav(self, samples, channels: int = 1) -> bytes:
        import array

        arr = array.array("h", samples)
        return pcm.make_wav_bytes(arr.tobytes(), channels, 48000)

    def test_silence(self):
        self.assertEqual(pcm.pcm_verdict(self._wav([0] * 4096)), "silent")

    def test_noise(self):
        import random

        rnd = random.Random(7)
        self.assertEqual(pcm.pcm_verdict(self._wav([rnd.randint(-30000, 30000) for _ in range(4096)])),
                         "noise")

    def test_tone_is_ok(self):
        import math

        tone = [int(12000 * math.sin(2 * math.pi * 440 * n / 48000)) for n in range(4096)]
        self.assertEqual(pcm.pcm_verdict(self._wav(tone)), "ok")

    def test_stereo_noise(self):
        import random

        rnd = random.Random(7)
        samples = [rnd.randint(-30000, 30000) for _ in range(4096 * 2)]
        self.assertEqual(pcm.pcm_verdict(self._wav(samples, channels=2)), "noise")

    def test_stereo_different_channels_are_ok(self):
        import math

        left = [int(12000 * math.sin(2 * math.pi * 440 * n / 48000)) for n in range(4096)]
        right = [int(12000 * math.sin(2 * math.pi * 880 * n / 48000 + 1.0)) for n in range(4096)]
        samples = [value for pair in zip(left, right, strict=True) for value in pair]
        self.assertEqual(pcm.pcm_verdict(self._wav(samples, channels=2)), "ok")


class TestWavPcmHead(unittest.TestCase):
    def test_channel_selection_without_changing_default(self):
        import array

        samples = array.array("h", [100, -100, 200, -200])
        wav = pcm.make_wav_bytes(samples.tobytes(), 2, 48000)
        self.assertEqual(pcm.wav_pcm_head(wav, 2), samples.tobytes())
        self.assertEqual(pcm.wav_pcm_head(wav, 2, channel=0),
                         array.array("h", [100, 200]).tobytes())
        self.assertEqual(pcm.wav_pcm_head(wav, 2, channel=1),
                         array.array("h", [-100, -200]).tobytes())

    def test_channel_out_of_range(self):
        import array

        wav = pcm.make_wav_bytes(array.array("h", [1, 2]).tobytes(), 2, 48000)
        with self.assertRaises(ValueError):
            pcm.wav_pcm_head(wav, 1, channel=2)
        with self.assertRaises(ValueError):
            pcm.wav_pcm_head(wav, 1, channel=-1)


if __name__ == "__main__":
    unittest.main()
