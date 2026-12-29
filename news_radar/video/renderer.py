"""视频合成：分镜画面 → 带推拉运动的片段 → 拼接 → 混音（口播 + 可选背景乐）→ 封装 MP4。"""
from __future__ import annotations

import shutil
from pathlib import Path

from .ffmpeg import (
    FFmpegError,
    concat_clips,
    copy_video,
    make_scene_clip,
    make_video_broll_clip,
    mix_bgm,
    mux_audio,
)


class VideoCancelled(Exception):
    """用户取消了视频生成。"""


def assemble_video(
    ffmpeg: str,
    frame_paths: list[str],
    durations: list[float],
    fps: int,
    width: int,
    height: int,
    audio_path: str | None,
    bgm_path: str,
    bgm_volume: float,
    output_dir: str | Path,
    final_path: str | Path,
    progress=None,
    cancel=None,
    keep_temp: bool = False,
    media_videos: list[str] | None = None,
) -> list[str]:
    """合成最终 MP4；返回过程中产生的警告列表。中途取消抛出 VideoCancelled。"""
    if len(frame_paths) != len(durations) or not frame_paths:
        raise FFmpegError("分镜画面与时长不匹配")
    out_dir = Path(output_dir)
    work = out_dir / "_work"
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    total_dur = sum(float(d) for d in durations)
    ok = False
    try:
        clips: list[str] = []
        n = len(frame_paths)
        for i, (frame, dur) in enumerate(zip(frame_paths, durations)):
            if cancel and cancel():
                raise VideoCancelled()
            clip = work / f"scene_{i:02d}.mp4"
            vid = ""
            if media_videos and i < len(media_videos):
                cand = str(media_videos[i] or "")
                if cand and Path(cand).exists():
                    vid = cand
            rolled = False
            if vid and float(dur) >= 3.0:
                broll_dur = round(min(3.2, max(1.4, float(dur) * 0.34)), 2)
                card_dur = max(1.0, float(dur) - broll_dur)
                broll_clip = work / f"scene_{i:02d}_broll.mp4"
                try:
                    make_video_broll_clip(ffmpeg, vid, broll_dur, int(fps), int(width), int(height), str(broll_clip))
                    make_scene_clip(ffmpeg, frame, card_dur, int(fps), int(width), int(height),
                                    str(clip), zoom_in=(i % 2 == 0))
                    clips.extend([str(broll_clip), str(clip)])
                    rolled = True
                except FFmpegError as exc:
                    warnings.append(f"第 {i + 1} 屏新闻视频素材无法使用（已用静态画面替代）：{exc}")
            if not rolled:
                make_scene_clip(ffmpeg, frame, float(dur), int(fps), int(width), int(height),
                                str(clip), zoom_in=(i % 2 == 0))
                clips.append(str(clip))
            if progress:
                progress((i + 1) / n, f"渲染分镜 {i + 1}/{n}")
        if cancel and cancel():
            raise VideoCancelled()
        silent = work / "silent.mp4"
        concat_clips(ffmpeg, clips, work, str(silent))

        audio_final: str | None = audio_path if (audio_path and Path(audio_path).exists()) else None
        bgm = (bgm_path or "").strip()
        if bgm and Path(bgm).exists():
            mix_out = work / "mixed_audio.wav"
            try:
                mix_bgm(ffmpeg, audio_final, bgm, bgm_volume, total_dur, str(mix_out))
                audio_final = str(mix_out)
            except FFmpegError as exc:
                warnings.append(f"背景音乐混合失败，已忽略背景乐：{exc}")
        elif bgm:
            warnings.append("背景音乐文件不存在，已忽略背景乐")

        if cancel and cancel():
            raise VideoCancelled()
        dest = Path(final_path)
        if audio_final:
            mux_audio(ffmpeg, str(silent), audio_final, str(dest))
        else:
            copy_video(ffmpeg, str(silent), str(dest))
        if not dest.exists() or dest.stat().st_size < 1024:
            raise FFmpegError("最终视频文件为空")
        ok = True
        return warnings
    finally:
        if ok and not keep_temp:
            shutil.rmtree(work, ignore_errors=True)
        elif not ok and not keep_temp:
            shutil.rmtree(work, ignore_errors=True)