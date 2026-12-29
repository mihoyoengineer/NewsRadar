# UTF-8
# 热点雷达 NewsRadar 的 PyInstaller 打包配置（Windows onedir）。
# 构建：powershell -ExecutionPolicy Bypass -File tools/build_windows.ps1
# 说明：配置模板与 ffmpeg 会打进产物；本地语音模型体积较大，不随包分发，
#       用户可在「设置 → 视频工坊 → 本地语音模型」按需下载。

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = Path(SPECPATH).parent  # noqa: F821 - PyInstaller 注入 SPECPATH

# 可选语音依赖：全部收集二进制与数据，保证打包后离线 TTS 可用
sherpa_datas, sherpa_binaries, sherpa_hidden = collect_all("sherpa_onnx")
edge_hidden = collect_submodules("edge_tts")

datas = [
    (str(ROOT / "config" / "sources.json"), "config"),
    (str(ROOT / "config" / "hot_words.json"), "config"),
    (str(ROOT / "config" / "category_keywords.json"), "config"),
] + list(sherpa_datas)

binaries = list(sherpa_binaries)

# 随包附带 FFmpeg（本地默认路径或构建脚本传入 NEWS_RADAR_BUILD_FFMPEG）
ffmpeg_candidates = [
    os.environ.get("NEWS_RADAR_BUILD_FFMPEG", ""),
    str(ROOT / "third_party" / "ffmpeg.exe"),
    r"C:\Users\bingji\.local\bin\ffmpeg.exe",
]
ffmpeg_path = ""
for candidate in ffmpeg_candidates:
    if candidate and Path(candidate).is_file():
        ffmpeg_path = str(Path(candidate).resolve())
        break
if not ffmpeg_path:
    raise SystemExit(
        "未找到 ffmpeg.exe：请通过 -FfmpegPath 传入路径，或设置环境变量 NEWS_RADAR_BUILD_FFMPEG。"
    )
binaries.append((ffmpeg_path, "ffmpeg"))

hiddenimports = list(sherpa_hidden) + list(edge_hidden)
datas = [(d, dest) for d, dest in datas]
binaries = [(b, dest) for b, dest in binaries]

a = Analysis(
    [str(ROOT / "run.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "PySide6.QtQml",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtXml",
        "PySide6.QtMultimedia",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NewsRadar",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "assets" / "newsradar.ico"),
    version=str(ROOT / "packaging" / "version_info.txt"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NewsRadar",
)