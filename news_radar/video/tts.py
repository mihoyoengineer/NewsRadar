"""配音合成：Edge TTS（在线）→ Windows SAPI 本地语音 → 无配音降级，以及字幕 SRT。"""
from __future__ import annotations

import asyncio
import os
import platform
import re
import wave
from dataclasses import dataclass
from pathlib import Path

from .ffmpeg import decode_to_wav, run

LEAD_SECONDS = 0.35
TAIL_SECONDS = 0.55
MIN_SCENE_SECONDS = 2.8
SR = 44100

EDGE_VOICES = [
    ("zh-CN-XiaoxiaoNeural", "晓晓 · 女声（自然）"),
    ("zh-CN-YunxiNeural", "云希 · 男声（资讯）"),
    ("zh-CN-XiaoyiNeural", "晓伊 · 女声（活泼）"),
    ("zh-CN-YunjianNeural", "云健 · 男声（沉稳）"),
    ("zh-CN-YunyangNeural", "云扬 · 男声（播报）"),
]


@dataclass
class TTSResult:
    ok: bool = False
    audio_path: str = ""
    duration: float = 0.0
    engine: str = "none"
    error: str = ""
    warning: str = ""


def estimate_speech_seconds(text: str) -> float:
    """无配音时的时长估算：按中文约 4.2 字/秒。"""
    chars = len(re.sub(r"\s+", "", text or ""))
    return max(1.4, chars / 4.2 + 0.35)


def scene_duration_for(text: str, speech_seconds: float | None = None) -> float:
    if speech_seconds is None:
        speech_seconds = estimate_speech_seconds(text)
    return round(max(MIN_SCENE_SECONDS, LEAD_SECONDS + float(speech_seconds) + TAIL_SECONDS), 2)


def wav_duration(path: str | Path) -> float:
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate() or SR
        return float(w.getnframes()) / float(rate)


def _edge_rate(rate: str) -> str:
    s = str(rate or "+0%").strip()
    if not s:
        return "+0%"
    if not s.startswith(("+", "-")):
        s = "+" + s
    if not s.endswith("%"):
        s += "%"
    return s


def _sapi_rate(rate: str) -> int:
    m = re.search(r"([+-]?\d+)", str(rate or "0"))
    pct = int(m.group(1)) if m else 0
    return max(-4, min(4, round(pct / 10.0)))


def _synth_edge(text: str, raw_mp3: str, voice: str, rate: str) -> None:
    import edge_tts  # 延迟导入：未安装 edge-tts 时仍可使用本地语音

    async def _go() -> None:
        comm = edge_tts.Communicate(text, voice or "zh-CN-XiaoxiaoNeural", rate=_edge_rate(rate))
        await comm.save(raw_mp3)

    asyncio.run(_go())
    if not Path(raw_mp3).exists() or Path(raw_mp3).stat().st_size < 256:
        raise RuntimeError("Edge TTS 没有生成有效音频")


_SAPI_PS1 = r"""
Add-Type -AssemblyName System.Speech
$ErrorActionPreference = 'Stop'
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'zh-CN*' } | Select-Object -First 1
    if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }
    $s.Rate = __RATE__
    $s.SetOutputToWaveFile('__OUT__')
    $text = [System.IO.File]::ReadAllText('__IN__', [System.Text.Encoding]::UTF8)
    $s.Speak($text)
} finally {
    $s.Dispose()
}
"""


def _synth_sapi(text: str, out_wav: str, work_dir: Path, stem: str, rate: str) -> None:
    if platform.system() != "Windows":
        raise RuntimeError("Windows 本地语音仅在 Windows 上可用")
    txt = work_dir / f"{stem}_sapi.txt"
    ps1 = work_dir / f"{stem}_sapi.ps1"
    txt.write_text(text, encoding="utf-8")
    def _q(p: str | Path) -> str:
        return str(p).replace("'", "''")
    script = (
        _SAPI_PS1.replace("__RATE__", str(_sapi_rate(rate)))
        .replace("__OUT__", _q(out_wav))
        .replace("__IN__", _q(txt))
    )
    ps1.write_text(script, encoding="utf-8-sig")
    proc = run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(ps1)],
        timeout=60,
    )
    if proc.returncode != 0 or not Path(out_wav).exists() or Path(out_wav).stat().st_size < 128:
        tail = (proc.stderr or proc.stdout or "").strip()[:120]
        raise RuntimeError(f"Windows 本地语音合成失败：{tail or '无输出'}")


def synthesize(text: str, out_dir: str | Path, stem: str, engine: str = "auto",
               voice: str = "zh-CN-XiaoxiaoNeural", rate: str = "+0%",
               ffmpeg_path: str | None = None, local_model: str = "piper-xiaoya",
               local_voice: str = "") -> TTSResult:
    """合成单段口播；engine: auto | local | edge | sapi | none。

    auto 顺序：已下载本地神经模型 → 本地神经语音；否则 Edge 在线语音；失败再回退 Windows 系统语音。
    """
    text = (text or "").strip()
    engine = (engine or "auto").lower()
    if not text or engine == "none":
        return TTSResult(ok=False, engine="none", error="跳过配音")
    if not ffmpeg_path:
        return TTSResult(ok=False, engine="none", error="未检测到 ffmpeg，无法解码配音")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wav_path = out / f"{stem}.wav"
    errors: list[str] = []
    warning = ""
    if engine == "auto":
        try:
            from .local_tts import DEFAULT_LOCAL_MODEL, is_installed
            local_ready = is_installed(local_model or DEFAULT_LOCAL_MODEL)
        except Exception:  # noqa: BLE001
            local_ready = False
        order = (["local"] if local_ready else []) + ["edge", "sapi"]
    elif engine == "local":
        order = ["local"]
    elif engine in ("edge", "sapi"):
        order = [engine]
    else:
        order = []
    labels = {"local": "本地神经语音", "edge": "Edge TTS", "sapi": "Windows 本地语音"}

    def _cleanup() -> None:
        for name in (f"{stem}_edge.mp3", f"{stem}_sapi.wav", f"{stem}_sapi.ps1", f"{stem}_sapi.txt",
                     f"{stem}_local.wav"):
            try:
                (out / name).unlink(missing_ok=True)
            except OSError:
                pass

    for eng in order:
        try:
            if eng == "edge":
                raw = out / f"{stem}_edge.mp3"
                _synth_edge(text, str(raw), voice, rate)
                decode_to_wav(ffmpeg_path, str(raw), str(wav_path))
            elif eng == "local":
                from .local_tts import synthesize_local
                raw = out / f"{stem}_local.wav"
                synthesize_local(text, raw, model_id=local_model, voice=local_voice, rate=rate)
                decode_to_wav(ffmpeg_path, str(raw), str(wav_path))
            else:
                raw = out / f"{stem}_sapi.wav"
                _synth_sapi(text, str(raw), out, stem, rate)
                decode_to_wav(ffmpeg_path, str(raw), str(wav_path))
            if not wav_path.exists() or wav_path.stat().st_size < 128:
                raise RuntimeError("解码后的音频为空")
            dur = wav_duration(wav_path)
            if dur < 0.2:
                raise RuntimeError("音频时长过短")
            if engine == "auto" and errors:
                warning = f"{labels.get(order[0], order[0])} 不可用，已回退 {labels.get(eng, eng)}（{errors[0][:80]}）"
            _cleanup()
            return TTSResult(ok=True, audio_path=str(wav_path), duration=round(dur, 3),
                             engine=eng, warning=warning)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{eng}: {type(exc).__name__}: {exc}")
    _cleanup()
    return TTSResult(ok=False, engine="none", error="；".join(errors) or "配音失败")


def build_narration_wav(scene_audio: list[tuple[str | None, float]], out_path: str | Path) -> str | None:
    """按每个场景的精确时长拼接口播音轨（无人声的场景填静音），返回输出路径。"""
    if not any(p for p, _ in scene_audio):
        return None
    import array

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out), "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(SR)
        for wav_path, duration in scene_audio:
            target = max(1, int(round(float(duration) * SR)))
            data = b""
            if wav_path and Path(wav_path).exists():
                try:
                    with wave.open(str(wav_path), "rb") as r:
                        if r.getsampwidth() == 2 and r.getnchannels() == 1:
                            raw = r.readframes(r.getnframes())
                            if r.getframerate() != SR:
                                # 正常流程已统一为 44.1kHz，这里做保护性跳过
                                raw = b""
                            data = raw
                except Exception:  # noqa: BLE001
                    data = b""
            lead = int(LEAD_SECONDS * SR) * 2  # 16bit = 2 bytes/sample
            audio_bytes = data[: max(0, target * 2 - lead)]
            # 保证 2 字节对齐
            if len(audio_bytes) % 2:
                audio_bytes = audio_bytes[:-1]
            chunk = b"\x00" * lead + audio_bytes
            if len(chunk) < target * 2:
                chunk += b"\x00" * (target * 2 - len(chunk))
            writer.writeframes(chunk[: target * 2])
    return str(out)


# ---------------------------------------------------------------------- 字幕
_SENT_RE = re.compile(r"(?<=[。！？!?；;])")
_SOFT_RE = re.compile(r"(?<=[，,、：:])")


def split_subtitle_chunks(text: str, max_chars: int = 24) -> list[str]:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    chunks: list[str] = []
    for sent in [s.strip() for s in _SENT_RE.split(text) if s and s.strip()]:
        if len(sent) <= max_chars:
            chunks.append(sent)
            continue
        buf = ""
        for piece in [p.strip() for p in _SOFT_RE.split(sent) if p and p.strip()]:
            if buf and len(buf) + len(piece) > max_chars:
                chunks.append(buf.strip())
                buf = piece
            else:
                buf += piece
        if buf.strip():
            rest = buf.strip()
            while len(rest) > max_chars:
                chunks.append(rest[:max_chars])
                rest = rest[max_chars:]
            if rest:
                chunks.append(rest)
    return chunks


def _fmt_srt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(scenes) -> str:
    """按分镜时长与口播时长生成 SRT 字幕（句子级时间按字数比例切分）。"""
    entries: list[tuple[float, float, str]] = []
    cursor = 0.0
    for scene in scenes:
        duration = max(0.0, float(scene.duration or 0.0))
        if duration <= 0:
            duration = scene_duration_for(scene.narration)
        chunks = split_subtitle_chunks(scene.narration)
        if chunks:
            if scene.speech_duration and scene.speech_duration > 0.3:
                start = cursor + LEAD_SECONDS
                speech = min(float(scene.speech_duration), max(0.3, duration - LEAD_SECONDS))
            else:
                start = cursor + 0.25
                speech = max(0.5, duration - 0.5)
            total_chars = sum(max(1, len(c)) for c in chunks)
            t = start
            for idx, chunk in enumerate(chunks):
                if idx == len(chunks) - 1:
                    end = start + speech
                else:
                    end = t + speech * (max(1, len(chunk)) / total_chars)
                entries.append((t, max(t + 0.15, end), chunk))
                t = end
        cursor += duration
    lines: list[str] = []
    for i, (start, end, text) in enumerate(entries, start=1):
        lines.append(str(i))
        lines.append(f"{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines).strip() + ("\n" if lines else "")


def write_srt(scenes, path: str | Path) -> str:
    p = Path(path)
    p.write_text(build_srt(scenes), encoding="utf-8")
    return str(p)