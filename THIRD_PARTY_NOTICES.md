# 第三方组件与许可声明

热点雷达 NewsRadar 本身以 **MIT License** 发布（见根目录 `LICENSE`）。Windows 分发包中附带或依赖以下第三方组件，它们分别遵循各自的许可证；本项目未修改这些组件的源代码。

| 组件 | 版本（构建时） | 许可证 | 在分发包中的位置 / 用途 |
| --- | --- | --- | --- |
| FFmpeg（gyan.dev essentials build） | 9.0.2 | GPL-3.0-or-later | `_internal/ffmpeg/ffmpeg.exe`，视频合成与音频处理 |
| PySide6 / Qt 6 | 6.12.1（Essentials） | LGPL-3.0 | `_internal/PySide6/`，图形界面 |
| shiboken6 | 6.12.1 | LGPL-3.0 | `_internal/shiboken6/`，PySide6 绑定运行时 |
| sherpa-onnx | 2.0.4 | Apache-2.0 | `_internal/sherpa_onnx/`，本地神经语音推理 |
| ONNX Runtime | 随 sherpa-onnx 分发 | MIT | `_internal/sherpa_onnx/lib/onnxruntime.dll` |
| edge-tts | 7.3.1 | LGPL-3.0 | Edge 在线语音（可选） |
| aiohttp 及其依赖（attrs / frozenlist / multidict / propcache / yarl） | 随构建环境 | Apache-2.0 / MIT / PSF 等 | Edge 在线语音网络请求 |
| certifi | 2026.10.23 | MPL-2.0 | HTTPS 根证书 |
| Python | 3.13 | PSF License | 打包运行时 |

## FFmpeg（GPL-3.0-or-later）

本分发包内置的是未经修改的 FFmpeg 官方命令行可执行文件（gyan.dev essentials build，动态/静态启用项见 `ffmpeg -version`）。程序仅通过命令行独立调用 `ffmpeg.exe` 处理视频与音频，并未将 FFmpeg 链接进本程序代码。FFmpeg 的许可证全文见 `licenses/GPL-3.0.txt`。

- 项目主页与源码：https://ffmpeg.org/ 、https://github.com/FFmpeg/FFmpeg
- Windows 构建来源：https://www.gyan.dev/ffmpeg/builds/
- 如需自行替换 FFmpeg，可直接替换 `_internal/ffmpeg/ffmpeg.exe`，或在「设置 → 视频工坊 → FFmpeg 路径」中指定其它版本。

## PySide6 / Qt 6 / shiboken6（LGPL-3.0）

PySide6、Qt 6 与 shiboken6 以 LGPL-3.0 授权，相关动态库以独立文件形式放在 `_internal/PySide6/` 与 `_internal/shiboken6/`，用户可自行替换这些库。许可证全文见 `licenses/LGPL-3.0.txt`（并参照 `licenses/GPL-3.0.txt`）。

- Qt 源码与许可说明：https://www.qt.io/licensing/open-source-lgpl-obligations
- 源码下载：https://download.qt.io/official_releases/qt/
- PySide6 项目：https://code.qt.io/cgit/pyside/pyside-setup.git/

## sherpa-onnx 与 ONNX Runtime

sherpa-onnx 以 Apache-2.0 授权，许可证全文见 `licenses/Apache-2.0.txt`；项目源码：https://github.com/k2-fsa/sherpa-onnx 。其附带的 ONNX Runtime 以 MIT 授权：https://github.com/microsoft/onnxruntime 。

本地神经语音模型（Piper 小雅 / Kokoro）**不随安装包附带**，由用户在程序内按需下载，模型各自遵循其发布页的许可与条款。

## 其它

- edge-tts（LGPL-3.0）：https://github.com/rany2/edge-tts
- aiohttp（Apache-2.0）：https://github.com/aio-libs/aiohttp
- certifi（MPL-2.0）：https://github.com/certifi/python-certifi
- Python（PSF License）：https://docs.python.org/3/license.html

如对以上声明有疑问，请通过项目仓库的 Issues 联系维护者。