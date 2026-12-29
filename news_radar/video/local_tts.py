"""本地神经语音小模型：模型清单、可选下载/删除与 sherpa-onnx 离线合成。

模型由用户自行决定是否下载（默认不下载）：
- piper-xiaoya：Piper VITS 中文女声 int8，下载约 13 MB，速度快，推荐日常使用；
- kokoro-v1.1：Kokoro 82M 多语言 int8，下载约 140 MB，中文 8 个音色，更自然但 CPU 合成较慢。

推理依赖 sherpa-onnx（pip install sherpa-onnx）；未安装或未下载模型时，配音会自动回退到
Edge 在线语音 / Windows 系统语音（或按用户设置禁用）。
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tarfile
import threading
import time
import urllib.request
import wave
from pathlib import Path

from .. import paths

GITHUB_ASSET = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/{archive}"
MIRROR_PREFIXES = (
    "https://gh-proxy.com/",
    "https://ghfast.top/",
)

LOCAL_TTS_MODELS: dict[str, dict] = {
    "piper-xiaoya": {
        "id": "piper-xiaoya",
        "name": "小雅 · Piper 中文（轻量推荐）",
        "short": "Piper 小雅",
        "desc": "Piper VITS 中文女声（int8 量化），下载约 13 MB，CPU 合成快、离线可用。",
        "archive": "vits-piper-zh_CN-xiao_ya-medium-int8.tar.bz2",
        "dir_name": "vits-piper-zh_CN-xiao_ya-medium-int8",
        "download_mb": 13.4,
        "kind": "vits",
        "voices": [("0", "小雅 · 女声（轻量推荐）")],
        "ready_files": ["zh_CN-xiao_ya-medium.onnx", "lexicon.txt", "tokens.txt"],
    },
    "kokoro-v1.1": {
        "id": "kokoro-v1.1",
        "name": "Kokoro 82M 多音色（更自然，体积大）",
        "short": "Kokoro 82M",
        "desc": "Kokoro v1.1 多语言 int8，中文 8 个音色；下载约 140 MB，本机 CPU 约 20 秒/句。",
        "archive": "kokoro-int8-multi-lang-v1_1.tar.bz2",
        "dir_name": "kokoro-int8-multi-lang-v1_1",
        "download_mb": 140.3,
        "kind": "kokoro",
        "voices": [
            ("zf_xiaoxiao", "晓晓 · 女声（自然，推荐）"),
            ("zf_xiaobei", "小北 · 女声"),
            ("zf_xiaoni", "小妮 · 女声"),
            ("zf_xiaoyi", "小艺 · 女声"),
            ("zm_yunjian", "云健 · 男声（沉稳）"),
            ("zm_yunxi", "云希 · 男声（资讯）"),
            ("zm_yunxia", "云夏 · 男声"),
            ("zm_yunyang", "云扬 · 男声（播报）"),
        ],
        "ready_files": ["model.int8.onnx", "voices.bin", "tokens.txt", "lexicon-zh.txt"],
    },
}
DEFAULT_LOCAL_MODEL = "piper-xiaoya"
KOKORO_SID = {
    "zf_xiaobei": 45, "zf_xiaoni": 46, "zf_xiaoxiao": 47, "zf_xiaoyi": 48,
    "zm_yunjian": 49, "zm_yunxi": 50, "zm_yunxia": 51, "zm_yunyang": 52,
}

_ENGINE_LOCK = threading.Lock()
_ENGINE_CACHE: dict[tuple, object] = {}


class LocalTTSError(RuntimeError):
    """本地神经语音不可用或合成失败。"""


class DownloadCancelled(Exception):
    """用户取消了模型下载。"""


def sherpa_available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def get_model(model_id: str) -> dict:
    mid = str(model_id or DEFAULT_LOCAL_MODEL)
    return LOCAL_TTS_MODELS.get(mid) or LOCAL_TTS_MODELS[DEFAULT_LOCAL_MODEL]


def model_dir(model_id: str) -> Path:
    return paths.tts_models_dir() / get_model(model_id)["dir_name"]


def is_installed(model_id: str) -> bool:
    spec = get_model(model_id)
    d = model_dir(spec["id"])
    return all((d / f).exists() and (d / f).stat().st_size > 0 for f in spec["ready_files"])


def model_size_mb(model_id: str) -> float:
    d = model_dir(model_id)
    if not d.exists():
        return 0.0
    total = 0
    for p in d.rglob("*"):
        if p.is_file():
            total += p.stat().st_size
    return round(total / (1024 * 1024), 1)


def status(model_id: str) -> dict:
    spec = get_model(model_id)
    return {
        "id": spec["id"],
        "name": spec["name"],
        "short": spec["short"],
        "desc": spec["desc"],
        "download_mb": spec["download_mb"],
        "installed": is_installed(spec["id"]),
        "installed_mb": model_size_mb(spec["id"]),
        "voices": list(spec["voices"]),
        "runtime": sherpa_available(),
    }


def all_status() -> list[dict]:
    return [status(mid) for mid in LOCAL_TTS_MODELS]


def _model_urls(archive: str) -> list[str]:
    official = GITHUB_ASSET.format(archive=archive)
    return [official] + [p + official for p in MIRROR_PREFIXES]


def download_model(model_id: str, progress=None, cancel=None) -> str:
    """下载并解压模型到 data/tts_models/<dir_name>/；已安装则直接返回路径。"""
    spec = get_model(model_id)
    mid = spec["id"]
    target = model_dir(mid)
    if is_installed(mid):
        return str(target)
    if not sherpa_available():
        raise LocalTTSError("尚未安装推理库 sherpa-onnx，请先执行：pip install sherpa-onnx")
    root = paths.tts_models_dir()
    cache = root / "_cache"
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / spec["archive"]
    part = archive.with_suffix(archive.suffix + ".part")

    def emit(pct: int, msg: str) -> None:
        if progress:
            try:
                progress(max(0, min(100, int(pct))), msg)
            except Exception:  # noqa: BLE001
                pass

    def check_cancel() -> None:
        if cancel and cancel():
            raise DownloadCancelled()

    errors: list[str] = []
    downloaded = False
    if archive.exists() and archive.stat().st_size > 512 * 1024:
        downloaded = True
    if not downloaded:
        for idx, url in enumerate(_model_urls(spec["archive"])):
            check_cancel()
            label = "GitHub 官方源" if idx == 0 else f"国内镜像 {idx}"
            try:
                emit(1, f"连接 {label}…")
                req = urllib.request.Request(url, headers={"User-Agent": "NewsRadar/0.5"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    total = int(resp.headers.get("Content-Length") or 0)
                    done = 0
                    last_emit = 0.0
                    with open(part, "wb") as fh:
                        while True:
                            check_cancel()
                            chunk = resp.read(256 * 1024)
                            if not chunk:
                                break
                            fh.write(chunk)
                            done += len(chunk)
                            now = time.time()
                            if now - last_emit > 0.25:
                                last_emit = now
                                if total > 0:
                                    emit(2 + int(done / total * 78), f"下载模型 {done // (1024 * 1024)} / {total // (1024 * 1024)} MB")
                                else:
                                    emit(min(80, 2 + done // (1024 * 512)), f"下载模型 {done // (1024 * 1024)} MB…")
                if part.stat().st_size < 512 * 1024:
                    raise IOError("下载文件过小")
                part.replace(archive)
                downloaded = True
                break
            except DownloadCancelled:
                part.unlink(missing_ok=True)
                raise
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{label}: {type(exc).__name__}")
                part.unlink(missing_ok=True)
                continue
    if not downloaded:
        raise LocalTTSError("模型下载失败（已尝试官方源与国内镜像）：" + "；".join(errors))

    # 解压（防目录穿越）
    emit(82, "解压模型（约需 10~40 秒）…")
    check_cancel()
    try:
        with tarfile.open(archive, "r:bz2") as tf:
            members = []
            for m in tf.getmembers():
                name = m.name.replace("\\", "/")
                if name.startswith("/") or ".." in Path(name).parts:
                    continue
                members.append(m)
            try:
                tf.extractall(root, members=members, filter="data")  # Python 3.12+
            except TypeError:
                tf.extractall(root, members=members)
    except DownloadCancelled:
        raise
    except Exception as exc:  # noqa: BLE001
        raise LocalTTSError(f"解压模型失败：{type(exc).__name__}: {exc}") from exc
    if not is_installed(mid):
        raise LocalTTSError("模型解压后缺少必要文件，请重试或更换模型")
    archive.unlink(missing_ok=True)
    emit(100, f"已下载：{spec['short']}（{model_size_mb(mid)} MB）")
    return str(target)


def remove_model(model_id: str) -> bool:
    spec = get_model(model_id)
    d = model_dir(spec["id"])
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    cache = paths.tts_models_dir() / "_cache" / spec["archive"]
    cache.unlink(missing_ok=True)
    with _ENGINE_LOCK:
        for key in [k for k in _ENGINE_CACHE if k[0] == spec["id"]]:
            _ENGINE_CACHE.pop(key, None)
    return not d.exists()


def resolve_voice(model_id: str, voice: str = "") -> str:
    spec = get_model(model_id)
    v = str(voice or "").strip()
    if v:
        return v
    return str(spec["voices"][0][0])


def _parse_speed(rate: str) -> float:
    s = str(rate or "+0%").strip().replace("%", "").replace("＋", "+")
    try:
        v = 1.0 + float(s) / 100.0
    except ValueError:
        v = 1.0
    return max(0.6, min(1.6, v))


def _load_engine(model_id: str):
    spec = get_model(model_id)
    mid = spec["id"]
    d = model_dir(mid)
    if not is_installed(mid):
        raise LocalTTSError(f"本地模型「{spec['short']}」尚未下载，请到 设置 → 视频工坊 下载")
    key = (mid, str(d))
    with _ENGINE_LOCK:
        if key in _ENGINE_CACHE:
            return _ENGINE_CACHE[key]
        try:
            import sherpa_onnx as s
        except Exception as exc:  # noqa: BLE001
            raise LocalTTSError("未安装 sherpa-onnx（pip install sherpa-onnx）") from exc
        threads = max(2, min(6, os.cpu_count() or 4))
        try:
            if spec["kind"] == "vits":
                model = os.path.join(d, "zh_CN-xiao_ya-medium.onnx")
                cfg = s.OfflineTtsConfig(
                    model=s.OfflineTtsModelConfig(
                        vits=s.OfflineTtsVitsModelConfig(
                            model=model,
                            lexicon=os.path.join(d, "lexicon.txt"),
                            tokens=os.path.join(d, "tokens.txt"),
                        ),
                        num_threads=threads,
                        provider="cpu",
                    ),
                    rule_fsts=",".join(os.path.join(d, f) for f in ("phone.fst", "date.fst", "number.fst")
                                       if os.path.exists(os.path.join(d, f))),
                    max_num_sentences=1,
                )
            else:
                model = os.path.join(d, "model.int8.onnx")
                kokoro = s.OfflineTtsKokoroModelConfig(
                    model=model,
                    voices=os.path.join(d, "voices.bin"),
                    tokens=os.path.join(d, "tokens.txt"),
                    data_dir=os.path.join(d, "espeak-ng-data"),
                    dict_dir=os.path.join(d, "dict"),
                    lexicon=",".join(os.path.join(d, f) for f in ("lexicon-us-en.txt", "lexicon-zh.txt")
                                     if os.path.exists(os.path.join(d, f))),
                    lang="zh",
                )
                cfg = s.OfflineTtsConfig(
                    model=s.OfflineTtsModelConfig(kokoro=kokoro, num_threads=threads, provider="cpu"),
                    rule_fsts=",".join(os.path.join(d, f) for f in ("phone-zh.fst", "date-zh.fst", "number-zh.fst")
                                       if os.path.exists(os.path.join(d, f))),
                    max_num_sentences=1,
                )
            tts = s.OfflineTts(cfg)
        except Exception as exc:  # noqa: BLE001
            raise LocalTTSError(f"加载本地模型失败：{type(exc).__name__}: {exc}") from exc
        _ENGINE_CACHE[key] = tts
        return tts


def synthesize_local(
    text: str,
    wav_path: str | Path,
    model_id: str = DEFAULT_LOCAL_MODEL,
    voice: str = "",
    rate: str = "+0%",
) -> float:
    """用本地神经模型合成中文语音到 wav_path，返回时长（秒）。"""
    text = str(text or "").strip()
    if not text:
        raise LocalTTSError("口播文案为空")
    spec = get_model(model_id)
    tts = _load_engine(model_id)
    v = resolve_voice(spec["id"], voice)
    if spec["kind"] == "kokoro":
        if v.isdigit():
            sid = int(v)
        else:
            sid = KOKORO_SID.get(v)
            if sid is None:
                # 容错：按音色列表顺序猜 sid
                ids = [k for k, _ in spec["voices"]]
                sid = KOKORO_SID.get(ids[0], 47)
    else:
        sid = 0
    speed = _parse_speed(rate)
    try:
        audio = tts.generate(text, sid=int(sid), speed=float(speed))
    except Exception as exc:  # noqa: BLE001
        raise LocalTTSError(f"本地语音合成失败：{type(exc).__name__}: {exc}") from exc
    samples = getattr(audio, "samples", None)
    sr = int(getattr(audio, "sample_rate", 0) or 0)
    if samples is None or not len(samples) or sr <= 0:
        raise LocalTTSError("本地模型没有返回音频数据")
    p = Path(wav_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    import array
    pcm = array.array("h")
    pcm.extend(max(-32767, min(32767, int(float(x) * 32767.0))) for x in samples)
    with wave.open(str(p), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return round(len(samples) / float(sr), 3)


PREVIEW_TEXT = "你好，这里是热点雷达，欢迎收听今天的新闻速览。"


def preview_voice(
    model_id: str = DEFAULT_LOCAL_MODEL,
    voice: str = "",
    rate: str = "+0%",
    text: str = "",
    cache_dir: str | Path | None = None,
) -> dict:
    """用指定本地模型的指定音色合成一小段试听音频（缓存到 _preview 目录，重复试听秒开）。

    返回 {path, duration, model_id, voice, voice_label, text}。
    模型未下载、未安装 sherpa-onnx 时抛出 LocalTTSError，由界面提示用户先下载模型。
    """
    spec = get_model(model_id)
    v = resolve_voice(spec["id"], voice)
    if not is_installed(spec["id"]):
        raise LocalTTSError(f"本地模型「{spec['short']}」尚未下载，请先点击「下载」")
    txt = str(text or PREVIEW_TEXT).strip()
    key = hashlib.sha1(f"{spec['id']}|{v}|{rate}|{txt}|v2".encode("utf-8")).hexdigest()[:16]
    root = Path(cache_dir) if cache_dir else (paths.tts_models_dir() / "_preview")
    wav = root / f"{spec['id']}_{re.sub(r'[^A-Za-z0-9_.-]', '_', v)}_{key}.wav"
    duration = 0.0
    if wav.exists() and wav.stat().st_size > 1024:
        try:
            with wave.open(str(wav), "rb") as wf:
                fr = wf.getframerate()
                duration = wf.getnframes() / float(fr) if fr else 0.0
        except Exception:  # noqa: BLE001
            duration = 0.0
    if duration <= 0.05:
        duration = synthesize_local(txt, wav, model_id=spec["id"], voice=v, rate=rate)
    labels = dict(spec.get("voices") or [])
    return {
        "path": str(wav),
        "duration": round(float(duration), 2),
        "model_id": spec["id"],
        "voice": v,
        "voice_label": labels.get(v, v),
        "text": txt,
    }