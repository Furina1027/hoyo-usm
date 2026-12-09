"""probe 逻辑（CLI 与 GUI 共用）：只读解析 + 密钥形态 + 将走的管线。

从 cli 抽取；返回结构化 dict（即 CLI --json 的内容）。
"""

from __future__ import annotations

import logging
import mmap
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

from . import games as gmod
from . import usm
from .config import bundled_keys_dir
from .identify import resolve_game
from .keys import KeyStore

logger = logging.getLogger(__name__)


@contextmanager
def _open_data(path: Path):
    """只读打开整个文件：大文件走 mmap（不占内存），空文件回退 b""。"""
    with open(path, "rb") as fh:
        size = path.stat().st_size
        if size == 0:
            yield b""
            return
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            yield mm
        finally:
            try:
                mm.close()
            except BufferError:
                # 还有 memoryview 引用着这块 mmap：交给 GC 回收，进程退出时系统兜底，
                # 不要因为一个漏掉的引用把只读探测整个炸掉。
                logger.debug("mmap 仍被引用，延迟释放: %s", path)


def probe_file(path: Path, *, game: str | None = None,
               keys_dir: Path | None = None,
               config_roots: dict[str, str] | None = None) -> dict:
    keys_dir = Path(keys_dir) if keys_dir else bundled_keys_dir()
    prof: gmod.GameProfile | None = gmod.resolve_game(game) if game else None
    path = path.expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(str(path))

    if prof is None:
        prof, reason = resolve_game(prof, [path], keys_dir)
        if prof is None:
            return {"file": str(path), "error": f"无法识别所属游戏：{reason}"}

    size = path.stat().st_size
    with _open_data(path) as data:
        res = usm.parse_blocks(data)
        vbs = usm.video_blocks(res.blocks)
        streams = usm.audio_streams(res.blocks)
        head = bytes(vbs[0].payload[:64]) if vbs else b""
        ivf = usm.ivf_info(head)
        nonces = usm.read_nonces(data)
        nonce = usm.read_nonce(data)
        n_blocks = len(res.blocks)
        n_video = len(vbs)
        truncated, error = res.truncated, res.error
        unknown_magics = {k.decode("ascii", "replace"): v for k, v in res.unknown_magics.items()}
        # 用生成器统计，不要留 for 循环变量 —— 循环变量会继续持有 Block（进而持有
        # mmap 的 memoryview），导致 mmap 关闭失败。
        magic_hist = dict(Counter(b.kind.decode("ascii", "replace") for b in res.blocks))
        audio_meta = [{"chno": s.chno, "codec": s.codec, "blocks": s.block_count,
                       "lang": (prof.audio_langs or {}).get(s.chno)} for s in streams]
        del res, vbs, streams

    if ivf:
        video_kind = "vp9"
        desc = f"IVF {ivf.fourcc} {ivf.width}x{ivf.height} rate={ivf.rate}/{ivf.scale} 声明帧数={ivf.frame_count}"
    elif usm.looks_like_mpeg1(head):
        video_kind = "mpeg1"
        desc = "MPEG-1"
    elif usm.looks_like_h264(head):
        video_kind = "h264"
        desc = "H.264 Annex-B"
    else:
        video_kind = "unknown"
        desc = "无法识别（可能缺密钥/损坏）"

    store = KeyStore(keys_dir, key_file=prof.key_file, history_file=prof.history_file,
                     versions_file=prof.versions_file, by_path_file=prof.by_path_file,
                     by_path_prefixes=prof.by_path_prefixes)
    hit = store.lookup(_lookup_key(path, config_roots, prof))
    entry = hit.entry

    warnings: list[str] = []
    if truncated:
        warnings.append(f"文件截断/损坏：{error} —— 禁止导出残缺视频")
    if ivf and ivf.frame_count != n_video:
        warnings.append(f"帧数对账失败：声明 {ivf.frame_count} ≠ 实际块 {n_video}（错钥/截断的典型信号）")
    if entry is None:
        if hit.via == "versions":
            warnings.append("同名文件存在多版本密钥归档，但目标版本未指定/未命中")
        else:
            warnings.append("密钥库整库未命中（mask/aes/plain 均无）")
    if len(set(nonces)) > 1:
        # 文件自身的性质，与密钥条目无关：多处标记且 nonce 不一致
        warnings.append(f"文件内出现 {len(set(nonces))} 个不同的 VIDEO_HDRINFO nonce，无法判定该用哪个")
    elif entry is not None and entry.method == "aes" and nonce is None:
        warnings.append("aes 条目但文件内未找到 VIDEO_HDRINFO nonce，无法解密")
    if entry is not None and entry.method == "aes" and prof.has_audio and audio_meta and not entry.audio_hex:
        warnings.append("aes 条目缺 audio key：解密可行，但音轨将按缺 key 跳过")
    if audio_meta and not prof.has_audio:
        warnings.append("该游戏 profile 认为无音轨，但文件里发现 @SFA 块（请反馈）")

    multi_audio = len(audio_meta) > 1 and prof.has_audio
    if video_kind == "vp9" and multi_audio:
        container = "MKV(-c:v copy)（多音轨）"
    else:
        container = {"vp9": "WebM(-c:v copy)", "h264": "MP4(-c:v copy)",
                     "mpeg1": "MKV(-c copy)", "unknown": "容器待定"}[video_kind]
    if entry is None:
        method_text = "缺密钥"
    elif entry.method == "plain":
        method_text = "明文"
    else:
        method_text = entry.method
    if not audio_meta or not prof.has_audio:
        audio_text = "无音轨"
    else:
        audio_text = f"音轨×{len(audio_meta)}[{'/'.join(a['codec'] for a in audio_meta)}]（四轨/单轨可选）"
    pipeline = f"{method_text} → {container} ｜ {audio_text}"

    return {
        "file": str(path),
        "size": size,
        "game": prof.id,
        "game_title": prof.title,
        "codename": prof.codename,
        "blocks": n_blocks,
        "magic_hist": magic_hist,
        "truncated": truncated,
        "unknown_magics": unknown_magics,
        "video": {"blocks": n_video, "kind": video_kind, "desc": desc,
                  "ivf": ivf.__dict__ | {"declared_vs_actual": [ivf.frame_count, n_video]} if ivf else None},
        "nonce": nonce.hex() if nonce else None,
        "audio": audio_meta,
        "key": None if entry is None else {"method": entry.method, "audio": entry.audio_hex,
                                           "via": hit.via, "matched": hit.matched},
        "pipeline": pipeline,
        "warnings": warnings,
    }


def _lookup_key(path: Path, config_roots: dict[str, str] | None, prof: gmod.GameProfile) -> str:
    """构造密钥查询用的相对路径：游戏目录内 → 相对路径；否则绝对路径
    （by_path 前缀在绝对路径上同样可命中，basename 由 KeyStore 兜底）。"""
    if config_roots:
        root = config_roots.get(prof.id)
        if root and path.is_relative_to(Path(root)):
            return path.relative_to(Path(root)).as_posix()
    return path.as_posix()
