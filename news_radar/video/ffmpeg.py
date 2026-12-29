"""FFmpeg 封装：检测、封面帧转视频、片段拼接、音频混合与封装。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class FFmpegError(Exception):
    """FFmpeg 执行失败。"""


def _bundled_ffmpeg_candidates() -> list[Path]:
    """打包内置的 ffmpeg.exe（PyInstaller onedir/onefile 与安装目录）。"""
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    dirs: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        dirs += [Path(meipass) / "ffmpeg", Path(meipass)]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs += [exe_dir / "ffmpeg", exe_dir]
    return [d / exe for d in dirs]


def find_ffmpeg(configured: str = "") -> str | None:
    """按 配置路径 → 环境变量 → 内置 ffmpeg → PATH 顺序查找可用的 ffmpeg。"""
    candidates: list[str] = []
    if configured:
        candidates.append(str(configured).strip().strip('"'))
    env = os.environ.get("NEWS_RADAR_FFMPEG", "").strip()
    if env:
        candidates.append(env)
    candidates.extend(str(p) for p in _bundled_ffmpeg_candidates())
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(which)
    for c in candidates:
        if not c:
            continue
        p = Path(c)
        if p.is_dir():
            p = p / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if p.exists() and p.is_file():
            return str(p)
    return None


def run(cmd: list[str], cwd: str | Path | None = None, timeout: float = 300.0) -> subprocess.CompletedProcess:
    """静默执行外部命令（GUI 下不弹控制台窗口）。"""
    try:
        return subprocess.run(
            [str(x) for x in cmd],
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=_CREATE_NO_WINDOW,
        )
    except FileNotFoundError as exc:
        raise FFmpegError(f"找不到可执行文件：{cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError(f"命令执行超时（{timeout:.0f} 秒）：{Path(str(cmd[0])).name}") from exc


def ensure_ok(proc: subprocess.CompletedProcess, what: str) -> None:
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-6:]
        raise FFmpegError(f"{what}失败：{' | '.join(tail) or '未知错误'}")


def make_scene_clip(ffmpeg: str, image_path: str, duration: float, fps: int, width: int, height: int,
                    out_path: str, zoom_in: bool = True) -> None:
    """把一张静态画面渲染成带轻微推拉镜头运动的无声视频片段。"""
    frames = max(1, int(round(float(duration) * int(fps))))
    if zoom_in:
        z = f"1+0.045*on/{frames}"
    else:
        z = f"max(1.045-0.045*on/{frames},1.0)"
    vf = (
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={width}x{height}:fps={fps},format=yuv420p"
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(image_path),
        "-vf", vf,
        "-frames:v", str(frames),
        "-an",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_path),
    ]
    ensure_ok(run(cmd, timeout=180), "渲染分镜片段")


def make_video_broll_clip(ffmpeg: str, video_path: str, duration: float, fps: int, width: int, height: int,
                          out_path: str) -> None:
    """把来源文章/网页里找到的短视频裁成满屏 B-roll，只取画面（不混入原声）。"""
    dur = max(0.4, float(duration))
    vf = (
        f"scale={int(width)}:{int(height)}:force_original_aspect_ratio=increase,"
        f"crop={int(width)}:{int(height)},fps={int(fps)},format=yuv420p"
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-stream_loop", "-1", "-i", str(video_path),
        "-t", f"{dur:.3f}", "-an", "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(out_path),
    ]
    ensure_ok(run(cmd, timeout=180), "裁剪新闻视频素材")


def concat_clips(ffmpeg: str, clip_paths: list[str], work_dir: str | Path, out_path: str) -> None:
    """拼接编码参数一致的分镜片段。"""
    work = Path(work_dir)
    lines = [f"file '{Path(p).name}'" for p in clip_paths]
    concat_file = work / "concat.txt"
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", concat_file.name,
        "-c", "copy", "-movflags", "+faststart", str(out_path),
    ]
    ensure_ok(run(cmd, cwd=work, timeout=120), "拼接分镜片段")


def decode_to_wav(ffmpeg: str, src: str, dst: str, ar: int = 44100, ac: int = 1) -> None:
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-ar", str(ar), "-ac", str(ac), "-c:a", "pcm_s16le", str(dst),
    ]
    ensure_ok(run(cmd, timeout=120), "转换音频格式")


def mux_audio(ffmpeg: str, silent_video: str, audio_path: str, out_path: str) -> None:
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(silent_video), "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
        "-shortest", "-movflags", "+faststart", str(out_path),
    ]
    ensure_ok(run(cmd, timeout=180), "合成配音与画面")


def mix_bgm(ffmpeg: str, narration_wav: str | None, bgm_path: str, volume: float,
            duration: float, out_path: str) -> None:
    """把口播与背景音乐混合为一条音轨；无口播时循环背景乐并裁剪到视频时长。"""
    vol = max(0.0, min(0.5, float(volume)))
    if narration_wav:
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(narration_wav),
            "-stream_loop", "-1", "-i", str(bgm_path),
            "-filter_complex",
            f"[1:a]volume={vol:.3f}[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=0[a]",
            "-map", "[a]", "-t", f"{float(duration):.3f}",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_path),
        ]
    else:
        cmd = [
            ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
            "-stream_loop", "-1", "-i", str(bgm_path),
            "-t", f"{float(duration):.3f}", "-af", f"volume={vol:.3f}",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_path),
        ]
    ensure_ok(run(cmd, timeout=120), "混合背景音乐")


def copy_video(ffmpeg: str, silent_video: str, out_path: str) -> None:
    cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(silent_video),
           "-c", "copy", "-movflags", "+faststart", str(out_path)]
    ensure_ok(run(cmd, timeout=60), "导出无声视频")
