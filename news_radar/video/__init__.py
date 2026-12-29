"""视频工坊：把热点事件 / 今日日报生成为竖屏或横屏短视频。"""
from .models import (
    ORIENTATION_LABELS,
    ORIENTATION_SIZES,
    SCENE_KIND_LABELS,
    SCENE_KINDS,
    VideoOptions,
    VideoResult,
    VideoScene,
    VideoScript,
)
from .facts import (
    build_event_fact,
    collect_daily_facts,
    date_label,
    select_daily_events,
    single_meta,
)
from .scriptwriter import (
    DISCLAIMER,
    ScriptGenerationError,
    build_llm_messages,
    build_template_script,
    generate_script_with_llm,
    llm_is_configured,
    parse_llm_response,
    script_to_markdown,
)
from .ffmpeg import FFmpegError, find_ffmpeg
from .tts import TTSResult, build_srt, estimate_speech_seconds, scene_duration_for, synthesize, write_srt
from .frames import FrameRenderer
from .renderer import VideoCancelled, assemble_video
from .pipeline import generate_video, options_from_settings
from .article import enrich_facts_with_articles, fetch_article_cached
from .media import assign_scene_media, download_article_media, media_for_facts, media_stats, search_web_images
from .local_tts import (
    LOCAL_TTS_MODELS,
    download_model as download_local_model,
    remove_model as remove_local_model,
    status as local_model_status,
    synthesize_local,
)

__all__ = [
    "ORIENTATION_LABELS",
    "ORIENTATION_SIZES",
    "SCENE_KIND_LABELS",
    "SCENE_KINDS",
    "VideoOptions",
    "VideoResult",
    "VideoScene",
    "VideoScript",
    "build_event_fact",
    "collect_daily_facts",
    "date_label",
    "select_daily_events",
    "single_meta",
    "DISCLAIMER",
    "ScriptGenerationError",
    "build_llm_messages",
    "build_template_script",
    "generate_script_with_llm",
    "llm_is_configured",
    "parse_llm_response",
    "script_to_markdown",
    "FFmpegError",
    "find_ffmpeg",
    "TTSResult",
    "build_srt",
    "estimate_speech_seconds",
    "scene_duration_for",
    "synthesize",
    "write_srt",
    "FrameRenderer",
    "VideoCancelled",
    "assemble_video",
    "generate_video",
    "options_from_settings",
    "enrich_facts_with_articles",
    "fetch_article_cached",
    "assign_scene_media",
    "download_article_media",
    "media_for_facts",
    "media_stats",
    "search_web_images",
    "LOCAL_TTS_MODELS",
    "download_local_model",
    "remove_local_model",
    "local_model_status",
    "synthesize_local",
]