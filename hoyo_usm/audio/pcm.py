"""PCM / WAV 工具：WAV 解析、priming 裁剪、ffmpeg 编码（FLAC/AAC）与 ADX 解码。"""

from __future__ import annotations

import io
import os
import subprocess
import wave
from pathlib import Path

import numpy as np


class FfmpegError(RuntimeError):
    pass


def _run_ffmpeg(ffmpeg: str, args: list[str], *, hint: str = "") -> bytes:
    # 窗口应用（console=False）下子进程会弹出黑色控制台，必须 CREATE_NO_WINDOW
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    cmd = [ffmpeg, "-y", "-v", "error"] + args
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=flags)
    except FileNotFoundError as exc:
        raise FfmpegError(f"找不到 ffmpeg（{ffmpeg}）：{exc}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise FfmpegError(f"ffmpeg 失败{('（' + hint + '）') if hint else ''}: {err[:400]}")
    return proc.stderr


def wav_frames(wav: bytes) -> tuple[int, int, int]:
    """RIFF WAV → (总帧数, 声道数, 采样率)。"""
    with wave.open(io.BytesIO(wav), "rb") as w:
        return w.getnframes(), w.getnchannels(), w.getframerate()


def wav_pcm(wav: bytes) -> bytes:
    """RIFF WAV → 裸 s16le PCM。"""
    with wave.open(io.BytesIO(wav), "rb") as w:
        return w.readframes(w.getnframes())


def wav_pcm_head(wav: bytes, max_frames: int, *, channel: int | None = None) -> bytes:
    """RIFF WAV → 前 max_frames 帧的裸 s16le PCM（健全性检查用，不整份读入）。

    channel=None 时返回原始多声道交错 PCM；channel=N 时只返回第 N 声道。
    """
    with wave.open(io.BytesIO(wav), "rb") as w:
        channels = w.getnchannels()
        sample_width = w.getsampwidth()
        pcm = w.readframes(min(max_frames, w.getnframes()))

    if channel is None:
        return pcm
    if sample_width != 2:
        raise ValueError("only 16-bit PCM is supported")
    if not 0 <= channel < channels:
        raise ValueError(f"channel {channel} out of range (channels={channels})")

    frames = np.frombuffer(pcm, dtype="<i2").reshape(-1, channels)
    return frames[:, channel].tobytes()


def pcm_verdict(wav: bytes, *, max_frames: int = 1 << 18) -> str:
    """解码结果健全性启发式：返回 "ok" / "silent" / "noise"。

    HCA 的 keycode 错误时解码器**不报错**，只产出等长的另一份 PCM（噪声）。
    白噪声的一阶差分能量 ≈ 信号能量 ×2，而语音/音乐的能量集中在低频，
    差分能量占比远低于 1 —— 用它把"错钥噪声"和正常音频分开。
    噪声检测只检查第 0 声道；错误 keycode 会影响整条 HCA 流的所有声道。
    真正的静音轨返回 "silent"（保留导出，只加提示），不做丢弃。
    """
    pcm = wav_pcm_head(wav, max_frames, channel=0)
    if len(pcm) < 2:
        return "silent"
    x = np.frombuffer(pcm[: len(pcm) // 2 * 2], dtype="<i2").astype(np.float64) / 32768.0
    energy = float(np.dot(x, x))
    if energy <= 0.0:
        return "silent"
    rms = float(np.sqrt(energy / x.size))
    if rms < 1e-4:
        return "silent"
    d = np.diff(x)
    if float(np.dot(d, d)) / energy > 1.0:
        return "noise"
    return "ok"


def write_wav(path: Path, wav: bytes) -> None:
    path.write_bytes(wav)


def trim_pcm_frames(pcm: bytes, channels: int, delay: int, padding: int) -> bytes:
    """按帧裁剪 priming：去头部 encoder_delay 帧、尾部 encoder_padding 帧。

    输入为交错 s16le PCM；帧 = 1 采样 × 声道数。
    """
    frame_bytes = channels * 2
    total = len(pcm) // frame_bytes
    start = min(delay, total)
    end = max(start, total - min(padding, total - start))
    return pcm[start * frame_bytes: end * frame_bytes]


def make_wav_bytes(pcm: bytes, channels: int, sample_rate: int) -> bytes:
    """裸 s16le PCM → RIFF WAV。"""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm)
    return buf.getvalue()


def decode_adx(ffmpeg: str, src_adx: Path, dst_wav: Path) -> None:
    """ADX → WAV（ffmpeg 原生 ADX 解码器；文件需已补 (c)CRI）。"""
    _run_ffmpeg(ffmpeg, ["-f", "adx", "-i", str(src_adx), "-c:a", "pcm_s16le", str(dst_wav)],
                hint="ADX 解码")
