"""cli.py 目标清单测试：changed / everything 模式（everything 含仅历史条目）。"""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path

from hoyo_usm import cli
from hoyo_usm import games as gmod
from hoyo_usm.keys import KeyStore


def _setup(tmp: Path):
    prof = gmod.GAMES["zzz"]
    base = "ZenlessZoneZero_Data/StreamingAssets/Video/HD/"
    (tmp / "nap_keys.json").write_text(json.dumps({
        "a": "000000000B3E3FD5", "b": "000000000B3E3FD6",
    }), encoding="utf-8")
    (tmp / "nap_history.json").write_text(json.dumps({
        base + "a.usm": {"versions": [{"version": "1.0.0", "size": 11},
                                      {"version": "2.0.0", "size": 22}]},
        base + "b.usm": {"versions": [{"version": "2.0.0", "size": 33}]},
        base + "gone.usm": {"versions": [{"version": "1.0.0", "size": 44}]},
    }), encoding="utf-8")
    store = KeyStore(tmp, key_file=prof.key_file, history_file=prof.history_file,
                     by_path_file=prof.by_path_file, by_path_prefixes=prof.by_path_prefixes)
    root = tmp / "game"
    vid = root / base
    vid.mkdir(parents=True)
    (vid / "a.usm").write_bytes(b"0" * 16)
    (vid / "b.usm").write_bytes(b"0" * 16)
    return prof, root, store


def _args(mode: str, version: str | None = None) -> argparse.Namespace:
    return argparse.Namespace(mode=mode, target_version=version)


class TestIterTargets(unittest.TestCase):
    def test_changed_lists_both(self):
        with tempfile.TemporaryDirectory() as td:
            prof, root, store = _setup(Path(td))
            rows = cli._iter_targets(_args("changed", "2.0.0"), prof, root, store)
            self.assertEqual(sorted(f.rel_video for f, _ in rows), ["a.usm", "b.usm"])

    def test_new_and_modified(self):
        with tempfile.TemporaryDirectory() as td:
            prof, root, store = _setup(Path(td))
            self.assertEqual([f.rel_video for f, _ in
                              cli._iter_targets(_args("new", "2.0.0"), prof, root, store)],
                             ["b.usm"])
            self.assertEqual([f.rel_video for f, _ in
                              cli._iter_targets(_args("modified", "2.0.0"), prof, root, store)],
                             ["a.usm"])

    def test_everything_includes_history_only(self):
        with tempfile.TemporaryDirectory() as td:
            prof, root, store = _setup(Path(td))
            rows = cli._iter_targets(_args("everything"), prof, root, store)
            self.assertEqual(sorted(f.rel_video for f, _ in rows),
                             sorted(["a.usm", "b.usm",
                                     "ZenlessZoneZero_Data/StreamingAssets/Video/HD/gone.usm"]))
            history_only = [f for f, _ in rows if isinstance(f, cli._HistoryOnly)]
            self.assertEqual(len(history_only), 1)
            self.assertEqual(history_only[0].source, "仅历史")
            self.assertEqual(history_only[0].size, 44)


if __name__ == "__main__":
    unittest.main()
