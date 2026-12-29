"""视频生成管线：画面渲染 → 配音合成 → 字幕/文稿/分镜导出 → FFmpeg 合成 → 归档记录。

任一环节失败不会丢弃已产出的文件：没有 FFmpeg 或合成失败时仍然返回“半成品”（partial=True），
其中包含可预览的画面、字幕、文稿和分镜 JSON，方便排查或手工二次剪辑。
"""
from __future__ import annotations

import copy
import json
import logging
import re
import shutil
import time
from datetime import datetime
from pathlib import Path

from .. import APP_NAME, __version__, paths
from .facts import date_label
from .ffmpeg import FFmpegError, find_ffmpeg
from .frames import FrameRenderer
from .models import (
    ORIENTATION_SIZES,
    VideoOptions,
    VideoResult,
    VideoScript,
)
from .renderer import VideoCancelled, assemble_video
from .scriptwriter import script_to_markdown
from .tts import (
    build_narration_wav,
    scene_duration_for,
    synthesize,
    write_srt,
)

log = logging.getLogger(__name__)


def options_from_settings(settings) -> VideoOptions:
    """从 settings.json 的 video 段构建默认生成参数。"""
    cfg = {}
    if settings is not None:
        cfg = dict(settings.get("video", {}) or {})
    orientation = str(cfg.get("orientation") or "vertical")
    if orientation not in ORIENTATION_SIZES:
        orientation = "vertical"
    try:
        fps = max(15, min(60, int(cfg.get("fps") or 30)))
    except (TypeError, ValueError):
        fps = 30
    try:
        max_events = max(1, min(8, int(cfg.get("max_events") or 3)))
    except (TypeError, ValueError):
        max_events = 3
    try:
        bgm_volume = max(0.0, min(0.5, float(cfg.get("bgm_volume", 0.12))))
    except (TypeError, ValueError):
        bgm_volume = 0.12
    engine = str(cfg.get("tts_engine") or "auto").lower()
    if engine not in ("auto", "local", "edge", "sapi", "none"):
        engine = "auto"
    llm = dict(cfg.get("llm") or {})
    return VideoOptions(
        orientation=orientation,
        fps=fps,
        tts_engine=engine,
        voice=str(cfg.get("voice") or "zh-CN-XiaoxiaoNeural"),
        local_model=str(cfg.get("local_model") or "piper-xiaoya"),
        local_voice=str(cfg.get("local_voice") or ""),
        rate=str(cfg.get("rate") or "+0%"),
        bgm_path=str(cfg.get("bgm_path") or ""),
        bgm_volume=bgm_volume,
        max_events=max_events,
        ffmpeg_path=str(cfg.get("ffmpeg_path") or ""),
        keep_temp=bool(cfg.get("keep_temp", False)),
        llm=llm,
    )


def sanitize_filename(text: str, limit: int = 24) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n\t]+', "", str(text or ""))
    s = re.sub(r"\s+", "_", s).strip("._ ")
    return (s[:limit] or "video")


def _unique_dir(parent: Path, stem: str) -> Path:
    parent.mkdir(parents=True, exist_ok=True)
    candidate = parent / stem
    n = 2
    while candidate.exists() and any(candidate.iterdir()):
        candidate = parent / f"{stem}_{n}"
        n += 1
    candidate.mkdir(parents=True, exist_ok=True)
    return candidate


def _write_docs(script: VideoScript, result: VideoResult, options: VideoOptions,
                storyboard: dict) -> None:
    out = Path(result.output_dir)
    (out / "script.json").write_text(json.dumps(script.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "script.md").write_text(script_to_markdown(script), encoding="utf-8")
    (out / "storyboard.json").write_text(json.dumps(storyboard, ensure_ascii=False, indent=2), encoding="utf-8")
    result.script_json_path = str(out / "script.json")
    result.script_md_path = str(out / "script.md")
    result.storyboard_path = str(out / "storyboard.json")


def generate_video(
    ctx,
    script: VideoScript,
    options: VideoOptions | None = None,
    output_root: str | Path | None = None,
    render: bool = True,
    progress=None,
    cancel=None,
    facts: list[dict] | None = None,
) -> VideoResult:
    """执行完整视频生成流程，返回 VideoResult；用户取消时抛出 VideoCancelled。

    facts 可选：提供时会把事实卡里已抓取的原文配图/视频封面分配到分镜（缺素材时自动下载），
    这样命令行与界面预览、最终合成使用同一套素材。
    """
    options = options or options_from_settings(getattr(ctx, "settings", None))
    script = copy.deepcopy(script)
    if not script.scenes:
        raise ValueError("文稿没有任何分镜场景，无法生成视频")

    def emit(pct: int, msg: str) -> None:
        if progress:
            try:
                progress(max(0, min(100, int(pct))), msg)
            except Exception:  # noqa: BLE001
                log.debug("progress callback failed", exc_info=True)

    def check_cancel() -> None:
        if cancel and cancel():
            raise VideoCancelled()

    started = time.time()
    now = datetime.fromtimestamp(started)
    result = VideoResult()
    warnings: list[str] = []
    total = len(script.scenes)

    # 1) 输出目录
    root = Path(output_root) if output_root else paths.videos_dir()
    if script.kind == "single":
        stem = f"single_{sanitize_filename(script.title, 22)}"
    else:
        stem = f"daily_{now:%Y-%m-%d}"
    out_dir = _unique_dir(root / f"{now:%Y-%m-%d}", stem)
    result.output_dir = str(out_dir)
    frames_dir = out_dir / "frames"
    audio_dir = out_dir / "audio"
    frames_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)
    result.scene_count = total

    # 1.5) 检测 FFmpeg（提前：下载视频素材与后续配音/合成都要用到它）
    video_cfg = {}
    if ctx is not None and getattr(ctx, "settings", None) is not None:
        video_cfg = dict(ctx.settings.get("video", {}) or {})
    ffmpeg = find_ffmpeg(options.ffmpeg_path or str(video_cfg.get("ffmpeg_path") or ""))

    # 1.6) 原文配图 / 视频素材分配（图片来自 fact['article']；没有则按需下载）
    media_info = {"assigned": 0, "images": False, "videos": False}
    if facts:
        try:
            from .media import assign_scene_media
            emit(4, "下载并分配原文配图…")
            check_cancel()
            media_info = assign_scene_media(script, facts, download=True, ffmpeg=ffmpeg or "")
        except VideoCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("分配原文配图失败（不影响生成）: %s", exc)
    if not media_info.get("assigned"):
        for s in script.scenes:
            if s.media_path and Path(s.media_path).exists():
                media_info["assigned"] = media_info.get("assigned", 0) + 1
    cover_scene = next((s for s in script.scenes if s.kind == "cover"), None)
    if cover_scene is not None and not (cover_scene.media_path and Path(cover_scene.media_path).exists()):
        warnings.append("封面未匹配到准确相关的配图，已改用简化版式；可检查网络后重新生成。")

    # 2) 渲染画面帧
    emit(5, f"渲染分镜画面（{total} 屏）…")
    check_cancel()
    renderer = FrameRenderer(options.orientation)
    frame_paths: list[str] = []
    for i, scene in enumerate(script.scenes):
        scene.duration = scene_duration_for(scene.narration)
        scene.speech_duration = 0.0
        scene.audio_engine = ""
        fname = f"{i + 1:02d}_{scene.kind}.png"
        fp = frames_dir / fname
        renderer.render_scene(scene, i, total, fp)
        scene.image_path = f"frames/{fname}"
        frame_paths.append(str(fp))
        emit(8 + int((i + 1) / total * 14), f"已绘制分镜 {i + 1}/{total}")
        check_cancel()
    result.frame_paths = [str(Path(p)) for p in frame_paths]

    # 3) FFmpeg 状态
    engine_used = "none"
    audio_path: str | None = None
    can_render = bool(render and ffmpeg)

    # 4) 配音 + 时长
    if can_render:
        scene_audio: list[tuple[str | None, float]] = []
        ok_any = False
        fail_errors: list[str] = []
        for i, scene in enumerate(script.scenes):
            check_cancel()
            emit(24 + int(i / total * 30), f"合成配音 {i + 1}/{total}…")
            stem_a = f"scene_{i + 1:02d}"
            res = synthesize(scene.narration, audio_dir, stem_a, engine=options.tts_engine,
                             voice=options.voice, rate=options.rate, ffmpeg_path=ffmpeg,
                             local_model=options.local_model, local_voice=options.local_voice)
            if res.ok:
                ok_any = True
                scene.speech_duration = round(float(res.duration), 3)
                scene.audio_engine = res.engine
                scene.audio_path = f"audio/{stem_a}.wav"
                scene.duration = scene_duration_for(scene.narration, res.duration)
                scene_audio.append((res.audio_path, scene.duration))
                if res.warning and res.warning not in warnings:
                    warnings.append(res.warning)
            else:
                scene.speech_duration = 0.0
                scene.audio_engine = "none"
                scene.audio_path = ""
                scene.duration = scene_duration_for(scene.narration)
                scene_audio.append((None, scene.duration))
                if res.error and res.error != "跳过配音":
                    fail_errors.append(res.error)
        engines = {s.audio_engine for s in script.scenes if s.audio_engine and s.audio_engine != "none"}
        # 自动模式下若各分镜落到不同引擎（如本地模型偶发失败后回退 Edge/SAPI），整片统一为同一种引擎，
        # 避免同一支视频里音色切换。
        if options.tts_engine == "auto" and len(engines) > 1:
            target = "sapi" if "sapi" in engines else ("local" if "local" in engines else "edge")
            labels = {"local": "本地神经语音", "edge": "Edge 在线语音", "sapi": "Windows 本地语音"}
            emit(53, f"统一配音音色（{labels.get(target, target)}）…")
            for i, scene in enumerate(script.scenes):
                if not scene.audio_engine or scene.audio_engine == "none" or scene.audio_engine == target:
                    continue
                check_cancel()
                stem_a = f"scene_{i + 1:02d}"
                res2 = synthesize(scene.narration, audio_dir, stem_a, engine=target,
                                  voice=options.voice, rate=options.rate, ffmpeg_path=ffmpeg,
                                  local_model=options.local_model, local_voice=options.local_voice)
                if res2.ok:
                    scene.speech_duration = round(float(res2.duration), 3)
                    scene.audio_engine = target
                    scene.duration = scene_duration_for(scene.narration, res2.duration)
                    scene_audio[i] = (res2.audio_path, scene.duration)
                else:
                    fail_errors.append(res2.error or "统一音色时配音失败")
            engines = {s.audio_engine for s in script.scenes if s.audio_engine and s.audio_engine != "none"}
            warnings = [w for w in warnings if "不可用，已回退" not in w]
            if len(engines) == 1:
                warnings.append(f"自动模式下部分配音引擎不可用，已统一为{labels.get(target, target)}（全片音色一致）。")
        emit(55, "拼接口播音轨…")
        if engines == {"sapi"} and options.tts_engine == "auto" and not any("已统一为 Windows 本地语音" in w for w in warnings):
            warnings = [w for w in warnings if not w.startswith("Edge TTS 不可用")]
            warnings.append("Edge 在线语音不可用，已统一回退 Windows 本地语音（全片音色一致）。")
        if ok_any:
            audio_path = build_narration_wav(scene_audio, audio_dir / "narration.wav")
            engine_used = "mixed" if len(engines) > 1 else (next(iter(engines)) if engines else "none")
            if engine_used == "mixed":
                warnings.append("配音音色不完全一致：不同分镜使用了不同的配音引擎；"
                                "可在 设置 → 视频工坊 固定一种配音引擎后重新生成。")
            result.audio_path = audio_path or ""
        if fail_errors:
            uniq = list(dict.fromkeys(fail_errors))
            warnings.append("部分分镜配音失败，已用静音替代（对应字幕仍保留在 subtitles.srt 中）：" + "；".join(x[:160] for x in uniq[:2]))
            if not ok_any and options.tts_engine != "none":
                warnings.append("所有配音均不可用：已生成无配音视频（字幕保留在 subtitles.srt 中）。")
    elif render and not ffmpeg:
        warnings.append(
            "未检测到 FFmpeg：已导出文稿、分镜、画面与字幕，但未合成 MP4。"
            "安装 FFmpeg（加入 PATH）或在 设置 → 视频工坊 指定 ffmpeg.exe 路径后可重新生成。"
        )
        emit(56, "未检测到 FFmpeg，跳过配音与合成")
    else:
        emit(56, "已跳过配音与视频合成（仅导出文稿 / 分镜 / 字幕）")

    # 5) 字幕
    emit(60, "生成 SRT 字幕…")
    srt_path = write_srt(script.scenes, out_dir / "subtitles.srt")
    result.srt_path = srt_path
    total_duration = script.total_duration
    result.duration = total_duration
    result.engine_used = engine_used

    # 6) 合成视频
    mp4_path = ""
    if can_render:
        dest = out_dir / "video.mp4"
        emit(68, "合成视频（分镜运动 + 配音 + 封装）…")
        try:
            w2 = assemble_video(
                ffmpeg=ffmpeg,
                frame_paths=[str(p) for p in frame_paths],
                durations=[float(s.duration) for s in script.scenes],
                fps=options.fps,
                width=options.width,
                height=options.height,
                audio_path=audio_path,
                bgm_path=options.bgm_path,
                bgm_volume=options.bgm_volume,
                output_dir=out_dir,
                final_path=dest,
                progress=lambda frac, msg: emit(68 + int(frac * 28), msg),
                cancel=cancel,
                keep_temp=options.keep_temp,
                media_videos=[s.media_video for s in script.scenes],
            )
            warnings.extend(w2)
            mp4_path = str(dest)
        except VideoCancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            log.exception("视频合成失败")
            warnings.append(f"视频合成失败（已保留画面/字幕/文稿等半成品）：{type(exc).__name__}: {exc}")
    if not render and not any("跳过视频渲染" in w for w in warnings):
        warnings.append("已跳过视频渲染（--no-render），仅导出文稿 / 分镜 / 字幕。")

    result.warnings = warnings
    result.mp4_path = mp4_path
    result.ok = bool(mp4_path and Path(mp4_path).exists() and Path(mp4_path).stat().st_size > 1024)
    result.partial = not result.ok

    # 7) 导出文稿、分镜与字幕
    storyboard = {
        "app": APP_NAME,
        "version": __version__,
        "kind": script.kind,
        "title": script.title,
        "subtitle": script.subtitle,
        "date_label": script.date_label or date_label(),
        "generator": script.generator,
        "orientation": options.orientation,
        "width": options.width,
        "height": options.height,
        "fps": options.fps,
        "scene_count": total,
        "total_duration": total_duration,
        "tts_engine": engine_used,
        "voice": options.voice if engine_used == "edge" else (
            f"local:{options.local_model}" if engine_used == "local" else (
                "Windows SAPI" if engine_used in ("sapi", "mixed") else ("mixed" if engine_used == "mixed" else "none"))),
        "local_model": options.local_model,
        "local_voice": options.local_voice,
        "media_assigned": int(media_info.get("assigned") or 0),
        "bgm": options.bgm_path if options.bgm_path else "",
        "mp4_path": mp4_path,
        "srt_path": srt_path,
        "warnings": list(warnings),
        "scenes": [
            {
                "index": i + 1,
                "kind": s.kind,
                "heading": s.heading,
                "title": s.title,
                "narration": s.narration,
                "bullets": list(s.bullets),
                "metrics": list(s.metrics),
                "platforms": list(s.platforms),
                "platform_total": s.platform_total,
                "category": s.category,
                "level": s.level,
                "score": s.score,
                "footnote": s.footnote,
                "event_key": s.event_key,
                "source_name": s.source_name,
                "source_url": s.source_url,
                "media_path": s.media_path,
                "media_kind": s.media_kind,
                "media_credit": s.media_credit,
                "media_url": s.media_url,
                "media_video": s.media_video,
                "duration": round(float(s.duration), 2),
                "speech_duration": round(float(s.speech_duration), 2),
                "audio_engine": s.audio_engine or "none",
                "audio_path": s.audio_path,
                "image_path": s.image_path,
            }
            for i, s in enumerate(script.scenes)
        ],
    }
    _write_docs(script, result, options, storyboard)

    # 8) 记录到 SQLite（失败不影响结果）
    try:
        repo = getattr(ctx, "repo", None)
        if repo is not None and hasattr(repo, "record_video_job"):
            repo.record_video_job({
                "created_at": time.time(),
                "kind": script.kind,
                "title": script.title,
                "output_dir": result.output_dir,
                "mp4_path": result.mp4_path,
                "duration": result.duration,
                "engine": engine_used,
                "warnings": warnings,
                "meta": {
                    "generator": script.generator,
                    "orientation": options.orientation,
                    "scene_count": total,
                    "event_keys": script.event_keys,
                    "ok": result.ok,
                    "elapsed": round(time.time() - started, 2),
                },
            })
    except Exception:  # noqa: BLE001
        log.warning("记录视频任务失败（不影响导出）", exc_info=True)

    emit(100, "完成" if result.ok else "已导出半成品（未生成 MP4）")
    return result