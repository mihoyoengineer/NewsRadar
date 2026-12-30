# Windows 打包与 GitHub 发布指南

本文说明如何把「热点雷达 NewsRadar」构建成普通用户可直接安装/运行的 Windows 分发包，以及如何通过 GitHub 自动构建并发布 Release。

## 一、分发包形式

| 产物 | 路径 | 适用用户 |
| --- | --- | --- |
| Windows 安装包 | `dist/release/NewsRadar-Setup-<版本>-win64.exe` | 大多数用户：双击安装、开始菜单快捷方式、自动创建卸载项 |
| 便携版 zip | `dist/release/NewsRadar-<版本>-win64-portable.zip` | 不想安装 / 想放 U 盘或移动硬盘的用户：解压后运行 `NewsRadar.exe` |
| 校验和 | `dist/release/SHA256SUMS.txt` | 核对下载文件完整性 |
| 目录版（中间产物） | `dist/NewsRadar/`（`NewsRadar.exe` + `_internal/`） | 调试或二次打包 |

两个分发包都包含：

- PySide6 界面运行时、`sherpa-onnx` 本地语音推理库、`edge-tts`；
- 内置 31 个新闻源的配置、热词表与 13 个板块分类关键词模板；
- 静态构建的 `ffmpeg.exe`（约 100 MB），视频工坊无需另装 FFmpeg；
- `LICENSE`、`THIRD_PARTY_NOTICES.md` 与 `licenses/` 第三方许可证文本。

**不包含**：本地神经语音模型（Piper 小雅 / Kokoro，由用户在程序内按需下载）、大模型 API Key、个人数据库与样例视频。

## 二、运行路径与数据目录

相关逻辑在 `news_radar/paths.py`，打包后按下列规则工作：

| 模式 | 判定 | 配置/数据库/日志/视频/报告位置 |
| --- | --- | --- |
| 源码运行 | 直接 `python run.py` | 项目目录下的 `config/`、`data/`、`reports/`（保持原行为） |
| 安装版 | PyInstaller 打包且无 `portable.flag` | `%LOCALAPPDATA%\NewsRadar\`（首次运行自动复制内置配置模板，不复制个人 `settings.json`） |
| 便携版 | 打包后 `NewsRadar.exe` 同目录存在 `portable.flag` | 程序所在目录下的 `config/`、`data/`、`reports/` |

其它约定：

- 已存在的用户配置永远不会被内置模板覆盖；
- `NEWS_RADAR_HOME` 可整体覆盖打包后的可写根目录（自动化测试用）；
- `NEWS_RADAR_PORTABLE=1` 等价于存在 `portable.flag`；
- `NEWS_RADAR_DATA_DIR`、`NEWS_RADAR_VIDEO_DIR`、`NEWS_RADAR_TTS_MODELS_DIR`、`NEWS_RADAR_ARTICLES_DIR`、`NEWS_RADAR_REPORTS_DIR`、`NEWS_RADAR_FFMPEG` 等细粒度覆盖仍然有效；
- FFmpeg 查找顺序：配置路径 → `NEWS_RADAR_FFMPEG` → 内置 `_internal/ffmpeg/ffmpeg.exe` → PATH。

## 三、本地构建

### 1. 准备工具

- Windows 10/11 64 位
- Python 3.13 x64（其它 3.10+ 版本也可，但需先 `pip install -r requirements-build.txt`）
- Inno Setup 6（本机脚本会自动查找 `C:\Program Files (x86)\Inno Setup 6\ISCC.exe`、`C:\Program Files\Inno Setup 6\ISCC.exe`、`build\tools\InnoSetup6\ISCC.exe` 或 PATH 中的 `iscc`）
- FFmpeg 可执行文件（脚本按 `-FfmpegPath` → `NEWS_RADAR_BUILD_FFMPEG` → `third_party\ffmpeg.exe` → `C:\Users\bingji\.local\bin\ffmpeg.exe` → PATH 顺序查找）

```powershell
# 在项目根目录
python -m pip install -r requirements-build.txt
```

Inno Setup 6.7.4 下载地址（GitHub 官方发布页）：
`https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe`，静默安装参数：
`/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-`。

### 2. 一键构建

```powershell
# 测试（68 项）→ PyInstaller → 自检 → GUI 冒烟 → 便携 zip → 安装包 → SHA256SUMS
powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1

# 指定 FFmpeg / ISCC 路径
powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1 `
  -FfmpegPath "D:\tools\ffmpeg.exe" `
  -IsccPath "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"

# 只重新生成便携版/安装包（跳过测试与 PyInstaller，使用已有 dist\NewsRadar）
powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1 -SkipTests -SkipPyInstaller
```

常用开关：`-SkipTests`、`-SkipPyInstaller`、`-SkipInstaller`（只出便携版）、`-SkipGuiSmoke`（仅跑无界面的 `--self-test`，适合 CI）。

构建脚本在打包后会做两层验证：

1. `NewsRadar.exe --self-test <json>`：核对内置配置（新闻源/热词/板块）、内置 FFmpeg 可执行、`sherpa_onnx` 与 `edge_tts` 可导入；
2. `NewsRadar.exe --no-fetch --screenshot <png>`：用隔离的 `NEWS_RADAR_HOME` 真实启动窗口并截图（`-SkipGuiSmoke` 可跳过）。

### 3. 构建产物

```text
dist/
├── NewsRadar/                                  # PyInstaller 目录版（约 230 MB）
│   ├── NewsRadar.exe
│   └── _internal/                              # Python 运行时、PySide6、sherpa_onnx、ffmpeg、config 模板
└── release/
    ├── NewsRadar-Setup-0.7.0-win64.exe         # Inno Setup 安装包
    ├── NewsRadar-0.7.0-win64-portable.zip      # 便携版
    └── SHA256SUMS.txt
```

便携版解压后的目录结构：

```text
NewsRadar-0.7.0-portable/
├── NewsRadar.exe
├── portable.flag              # 启用便携模式：数据写在本目录
├── 使用说明.txt
├── _internal/
└── docs/                      # LICENSE、第三方声明与许可证
```

### 4. 打包相关文件

| 文件 | 说明 |
| --- | --- |
| `packaging/NewsRadar.spec` | PyInstaller onedir 配置：入口、配置模板、sherpa-onnx、内置 FFmpeg、图标与版本资源 |
| `packaging/version_info.txt` | Windows PE 版本资源（修改版本时需同步更新） |
| `packaging/windows/NewsRadar.iss` | Inno Setup 安装脚本（按用户安装、可选桌面快捷方式、中文/英文界面） |
| `packaging/windows/ChineseSimplified.isl` | Inno Setup 官方简体中文语言文件 |
| `packaging/windows/使用说明.txt` | 便携版说明，构建时复制到 zip 顶层 |
| `packaging/windows/INSTALL_NOTES.txt` | 安装前说明页 |
| `tools/build_windows.ps1` | 一键构建、自检与校验和 |
| `tools/make_zip.py` | 生成带顶层目录的便携版 zip |
| `tools/make_icon.py` | 由界面主题重新生成 `assets/newsradar.ico` 与 PNG |
| `tools/publish_github.ps1` | 本地仓库一键推送 `main` 与 `v*` 标签到指定 GitHub 仓库 |
| `requirements-build.txt` | 构建依赖（PyInstaller、Pillow + 运行时依赖） |

## 四、发布到 GitHub

### 方式 A：Tag 触发自动构建并创建 Release（推荐）

仓库已包含 `.github/workflows/release.yml`。流程为：推送 `v*` 标签 → GitHub Actions 安装 Python 3.13 / 下载 FFmpeg / 安装 Inno Setup 6.7.4 → 运行全部测试 → 构建安装包与便携版 → 上传 Artifacts → 调用 `gh release create` 自动创建 Release 并附上 `dist/release/` 全部文件。

首次发布步骤：

```powershell
# 1. 在 GitHub 网页新建一个空仓库（不要勾选 README / .gitignore / License）

# 2. 在项目根目录初始化并推送源码（当前工作区已完成 init / commit / tag，直接执行第 3 步即可）
git init -b main
git add .
git commit -m "Release NewsRadar v0.7.0"
git remote add origin https://github.com/<你的用户名>/<仓库名>.git
git push -u origin main

# 3. 打标签并推送，触发自动构建与 Release
git tag v0.7.0
git push origin v0.7.0
```

当前工作区已准备好本地 `main` 分支与 `v0.7.0` 标签（发布前打标），也可以用脚本一键推送（自动推送 `main` 与全部 `v*` 标签）：

```powershell
powershell -ExecutionPolicy Bypass -File tools\publish_github.ps1 `
  -RepoUrl https://github.com/<你的用户名>/<仓库名>.git
```

脚本按“`GIT_EXE` 环境变量 → PATH 中的 `git` → `build\tools\MinGit\cmd\git.exe`”顺序查找 Git。若本机尚未配置 GitHub 凭据，推荐先安装 [GitHub Desktop](https://desktop.github.com/) 或 [Git for Windows](https://gitforwindows.org/) 并登录，再执行推送；HTTPS 推送也可使用 GitHub Fine-grained PAT（勾选仓库 Contents: Read and write 与 Workflows: Read and write）。

注意事项：

- 标签必须与 `news_radar/__init__.py` 的 `__version__` 一致（工作流会检查）；发布说明文件名约定为 `docs/releases/v<版本>.md`；
- 仓库 Settings → Actions → General 的 Workflow permissions 需要允许 `Read and write permissions`（工作流已声明 `contents: write`，若组织策略限制需手动放开）；
- 在 Actions 页面可手动运行 `Build Windows Release`（`workflow_dispatch`），此方式只构建并上传 Artifacts，不创建 Release；
- 如果 Release 已存在，重复推送同标签会失败；需要先在 Releases 页面删除旧 Release 和标签再重推，或提升版本号。

### 方式 B：手动上传本地构建产物

如果不想用 Actions 构建，也可以直接使用本地产物：

1. 本地运行 `tools\build_windows.ps1`；
2. 打开 GitHub 仓库 → Releases → Draft a new release；
3. 选择/新建标签 `v0.7.0`，标题填 `热点雷达 NewsRadar v0.7.0`，正文复制 `docs/releases/v0.7.0.md`；
4. 上传 `dist/release/` 下的安装包、便携版 zip 与 `SHA256SUMS.txt`，发布。

### 版本升级清单

1. 修改 `news_radar/__init__.py` 的 `__version__`；
2. 同步 `packaging/version_info.txt` 的 `filevers` / `FileVersion` / `ProductVersion`；
3. 新增 `docs/releases/v<新版本>.md` 发布说明；
4. 更新 `README.md` 与 `THIRD_PARTY_NOTICES.md`（如依赖版本变化）；
5. 提交后打新标签（如 `v0.7.1`）并推送。

## 五、签名、安全与体积说明

- **代码签名**：当前安装包与 exe 未做商业代码签名，Windows SmartScreen 会提示“未知发布者”，需点击“更多信息 → 仍要运行”。发布页应提供 `SHA256SUMS.txt` 供用户校验。若后续购买代码签名证书，可在 Inno Setup 的 `[Setup]` 增加 `SignTool` 配置，并在 Actions 中安全注入证书。
- **体积**：目录版约 230 MB，其中内置 FFmpeg 约 100 MB、PySide6 约 74 MB、sherpa-onnx 约 31 MB。实测压缩后：Inno Setup 安装包约 **62.3 MB**，便携版 zip 约 **88.6 MB**。若只需轻量版，可把 `packaging/NewsRadar.spec` 中 `binaries.append((ffmpeg_path, "ffmpeg"))` 移除，并在 README 说明用户需自行安装 FFmpeg（不推荐，影响开箱即用）。
- **本地语音模型**：不随包分发，首次使用本地音色需在设置页下载（Piper 小雅约 13 MB / Kokoro 约 140 MB）。模型下载缓存在用户数据目录，不影响安装包体积。
- **数据合规**：本程序抓取公开网页/热榜，遵守 `robots.txt` 与目标站点条款的责任由使用者承担；发布仓库时建议保留 README 中的免责声明。
- **Git 仓库体积**：`.gitignore` 已排除 `data/`（含 355 MB 运行数据与语音模型）、`reports/`、`build/`、`dist/`、`config/settings.json`。`docs/examples/` 的两个样例视频共约 23 MB，如需精简仓库可移出或改用 Git LFS。