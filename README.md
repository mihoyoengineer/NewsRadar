# 热点雷达 NewsRadar

实时抓取全网新闻与热榜的 Windows 桌面程序（Python + PySide6），提供开箱即用的 **Windows 安装包与便携版**。  
它把来自 **31 个真实公开源** 的新闻汇聚到一起：自动分类（**13 个内容板块**）、跨来源去重并**合并为同一事件**、按「热点程度 + 点击/热度值」综合评分并分级突出显示，提供**头版综合榜**、**今日日报 / 三日报**、**用户自定义订阅（网址 / RSS / 平台账号 Cookie）**，以及 **v0.5.1 视频工坊**——根据单条新闻或今日日报生成可编辑的分镜文稿、完整充实的口播、离线本地神经语音配音（带音色试听）、准确来源配图画面与 9:16 竖屏 / 16:9 横屏短视频（MP4）。

![头版](docs/screenshot_main.png)

> 上图是实际运行截图（2026-12-29）：同一事件「古巴宣布与美国断交」被 8 个平台同时报道，头版头条卡逐一列出 8 个平台，综合热度 87.5 显示为「爆点」。

---

## 一、已实现的功能（v0.5.1）

| 模块 | 说明 |
| --- | --- |
| 实时采集 | 6 个热榜接口（百度、今日头条、抖音、B站、腾讯、网易）+ 2 个财经快讯接口 + 23 个 RSS 订阅（含中新网 15 个频道、界面新闻、量子位、Solidot 等），共 **31 个真实公开源**；多线程并发抓取，单源失败不影响其它源 |
| 事件合并（第 1 项） | 同一事件跨平台报道合并为 **1 个事件（1 张卡片）**：卡片标题栏显示「**N 平台火爆**」，下方逐一列出全部报道平台；详情弹窗按平台列出各平台原文、榜位、热度值与得分 |
| 内容优先分类（第 2 项） | 类别由**标题/摘要内容关键词**决定，来源/榜单类别只作为兜底提示（例如东方财富的时政新闻会归入「时事政策」）；**13 个板块**：经济金融、社会民生、时事政策、科技、体育、娱乐、文化教育、健康医疗、汽车出行、房产家居、国际、军事、其他 |
| 头版 · 综合榜（第 3 项） | 仿报纸头版：金色报头与日期、「号外 · 爆点」印章、头版头条大卡、**综合榜 TOP 10（全平台 · 全内容）**、要闻精选、板块热度与平台贡献榜；综合榜条目可点击直接看详情 |
| 日报 / 三日报（第 4 项） | 「日报」页一键生成：**今日日报**（当天 00:00 至当前）与**三日报**（最近 72 小时滚动，带分日走势）；在线预览，并可导出 Markdown / HTML 到 `reports/` |
| 自定义订阅（第 5 项） | 「＋ 添加订阅」支持两种入口：① 任意公开**网址 / RSS**（自动识别 RSS 或网页链接列表）；② **平台账号登录 + Cookie**（微博热搜、知乎热榜，含登录页按钮与分步获取 Cookie 指引，可先测试抓取再保存） |
| 定时调度 | 默认每 5 分钟自动抓一轮（可在设置里改 1~180 分钟），启动即抓；支持 F5 /「立即刷新」手动触发 |
| 跨源去重 | 标题归一化 + 二元组 Jaccard/包含关系 + **重叠系数改写规则**；簇内不同来源数 =「跨源共振」信号 |
| 热度评分 | 时效性、点击/热度值、来源权重、热词命中、跨源共振 5 个信号加权成 0~100 分，映射 4 个突出等级 |
| 分级突出显示 | 普通 / 关注 / 热点 / 爆点：色条粗细、底色冷暖、边框、标题字号字重、徽章、摘要长度逐级增强 |
| 浏览与筛选 | 资讯流页：分类标签（带数量）、突出程度筛选、3 种排序、关键词搜索、分页加载 |
| 详情弹窗 | 完整摘要、**全平台报道列表**（主导来源标记、榜位/热度/分数、打开原文）、热度构成拆解、命中热词 |
| 订阅源管理 | 「订阅源」页列出全部内置与自定义源：启用勾选、名称、类别、类型、权重、最近抓取状态；自定义源可删除（同时清理其已抓数据分析） |
| 视频工坊（v0.5.1） | 事件详情页「🎬 生成视频」、日报页「生成今日视频」两个入口：单条事件或今日日报 → **三步式弹窗**（① 编辑文稿 ② 预览分镜 ③ 合成导出）→ 导出 9:16 竖屏（1080×1920）或 16:9 横屏（1920×1080）MP4。v0.5 已有：抓取来源文章正文、本地神经语音模型（Piper 小雅 / Kokoro，共 9 个中文音色，由用户决定是否下载）、原文配图/短视频素材、简洁新闻卡片分镜、可选大模型改写。**v0.5.1 继续改进 5 点**：① 单条视频去掉「各平台跟进报道」分镜，固定 4 屏；② 口播用原文完整句子成段展开，日报/单条都更充实连贯；③ 画面要点保留完整句子，绝不以省略号截断；④ 设置页本地模型旁新增「试听」按钮，当前模型/音色试听音频缓存后秒播；⑤ 封面必须配准确相关图片：原文无图时先网页搜索真实报道文章取头图/正文图（标注「网络配图 · 域名」），再退必应图片搜索，宁缺毋滥 |
| 设置 | 刷新间隔、数据保留天数、半衰期、热度基准值、5 项权重滑块、3 个分级阈值、31 个内置源的启停/类别/权重/状态；「视频工坊」页配置大模型、配音引擎、**本地神经语音模型（下载/取消/删除/试听，显示占用空间）**、默认画幅、日报精选条数、BGM、FFmpeg 路径 |
| 存储 | SQLite（`data/news.db`，WAL 模式），记录首次/最近抓取时间、热度值、排名、评分拆解、聚类、分类、源运行状态与视频生成任务；视频产物在 `data/videos/日期/`，原文页面与素材缓存位于 `data/articles_cache/`，本地语音模型位于 `data/tts_models/` |
| 其他 | 日志 `data/news_radar.log`；深色主题；窗口大小记忆；命令行抓取 / 日报 / 视频生成工具；**68 个单元测试**（37 个核心 + 26 个视频 + 5 个打包路径/配置释放测试） |
| Windows 分发（v0.5.1） | PyInstaller 目录版 + Inno Setup 安装包 + 便携版 zip；内置 FFmpeg 与 31 源配置模板；安装版数据写 `%LOCALAPPDATA%\NewsRadar`，便携版写程序目录；提供 GitHub Actions 自动构建与 Release 工作流，详见 [docs/PACKAGING.md](docs/PACKAGING.md) |

---

## 二、界面导览

**① 头版（启动默认页）**：金色报头 + 日期 + 期数统计；右上「号外 · 爆点」印章；左侧头版头条大卡（等级色条、N 平台火爆、摘要、全部报道平台、综合热度、热度条、查看详情/打开原文）；右侧综合榜 TOP 10；下方要闻精选双列卡片；右侧底部「板块热度」（13 个板块两列网格）与平台贡献榜。

![头版](docs/screenshot_main.png)
![头版底部：13 个板块两列热度网格与平台贡献榜](docs/screenshot_front_boards.png)

**② 资讯流**：同一事件合并为一张事件卡片，显示「N 平台火爆」并逐颗列出报道平台。

![资讯流](docs/screenshot_feed.png)

**③ 事件详情**：按平台列出全部报道（主导来源、榜位、热度值、综合分、另 N 条、打开）、热度五信号拆解与热词。

![事件详情](docs/screenshot_detail.png)

**④ 日报中心**：今日日报 / 三日报切换、重新生成、导出 Markdown、导出 HTML。

![今日日报](docs/screenshot_report_daily.png)
![三日报](docs/screenshot_report_3day.png)

**⑤ 订阅源管理**：内置源 + 自定义源列表，顶部「＋ 添加网址 / RSS」「＋ 平台账号登录 / Cookie」。

![订阅源](docs/screenshot_sources.png)

**⑥ 添加订阅**：左侧 Tab1 网址 / RSS（自动识别类型、链接包含过滤、测试抓取预览）；右侧 Tab2 平台账号登录 / Cookie（选平台、打开登录页、按步骤复制 Cookie、测试抓取）。

![添加网址或 RSS](docs/screenshot_add_url.png)
![平台账号登录与 Cookie](docs/screenshot_add_platform.png)

**⑦ 视频工坊（v0.5.1）**：打开弹窗后自动在后台抓取事件来源文章与配图/视频素材（顶部显示「原文要点 x/y 条已抓取 · 配图/视频素材 n 个事件已就绪 · 封面已配图」）——① 编辑文稿（左侧分镜列表 + 右侧文案编辑；口播按原文完整句子成段展开，来源域名自动转成媒体名口播，如 finance.eastmoney.com →「据东方财富报道」；单条固定 4 屏，无「各平台跟进报道」）→ ② 预览分镜（简洁新闻卡片预览，有配图时封面全幅/要点页顶部图带融合并标「图源：…」）→ ③ 合成导出。设置页「本地神经语音模型（可选下载）」面板选好模型和音色后可点「试听」，无需先生成整条视频。

![视频工坊：编辑文稿（原文抓取完成）](docs/screenshot_video_editor.png)
![视频工坊：预览分镜（原文配图封面）](docs/screenshot_video_preview.png)
![视频工坊：今日日报编辑文稿](docs/screenshot_video_daily_editor.png)
![视频工坊：合成导出](docs/screenshot_video_render.png)
![设置：视频工坊与本地神经语音模型](docs/screenshot_settings_local_tts.png)

---

## 三、快速开始

### 普通用户：直接安装（推荐）

在 GitHub 仓库的 **Releases** 页面（或本地构建的 `dist/release/`）选择下载：

| 文件 | 适用场景 |
| --- | --- |
| `NewsRadar-Setup-0.5.1-win64.exe` | **推荐**：Windows 10/11 64 位安装包，双击安装，自动创建开始菜单快捷方式与卸载项 |
| `NewsRadar-0.5.1-win64-portable.zip` | 便携版：解压到有写入权限的目录，双击 `NewsRadar.exe` 即可使用 |
| `SHA256SUMS.txt` | 下载后核对文件 SHA-256，防止下载损坏或被替换 |

- 分发包已内置 PySide6 界面、`sherpa-onnx`、`edge-tts` 与 **FFmpeg**，无需自己装 Python 或 FFmpeg；
- **本地神经语音模型**（Piper 小雅 / Kokoro）不随包附带，首次需要离线音色时在「设置 → 视频工坊 → 本地语音模型」中按需下载；
- 数据目录：安装版在 `%LOCALAPPDATA%\NewsRadar\`（`config/`、`data/`、`reports/`），卸载不删除个人数据；便携版在程序同目录（靠 `portable.flag` 开启便携模式）；
- 安装包未做商业代码签名，SmartScreen 提示“未知发布者”时请先核对 `SHA256SUMS.txt`，再选择「更多信息 → 仍要运行」；
- 构建方法、目录约定与 GitHub Actions 自动发布步骤见 [docs/PACKAGING.md](docs/PACKAGING.md)。

![打包版实际运行：31/31 个源抓取成功，856 条新闻合并为 726 个事件](docs/screenshot_packaged_v051.png)

### 开发者：源码运行

**环境要求**：Windows 10/11，Python 3.10+（本机为 3.13）。必需依赖只有 `PySide6-Essentials`。视频工坊的可选组件：`sherpa-onnx`（本地神经语音推理库，本机已装 2.0.4；不装也可用 Edge / Windows 系统语音）、`edge-tts`（在线神经语音，断网/失败会自动回退本地模型或 Windows 系统语音）；另需 **FFmpeg**（`ffmpeg.exe` 在 PATH 或 `C:\Users\bingji\.local\bin\` 下，也可在「设置 → 视频工坊」指定路径；没有 FFmpeg 也能导出文稿、分镜和画面，只是不合成 MP4）。本地语音模型**不随程序打包**，由用户在「设置 → 视频工坊 → 本地神经语音模型」里按需下载：Piper 小雅约 13 MB（解压约 20 MB，轻量推荐）、Kokoro 约 140 MB（解压约 205 MB，8 个中文音色）。

```powershell
# 在项目根目录执行（本机已安装，可跳过）
pip install -r requirements.txt

# 启动方式 1：双击 start.bat（无控制台窗口）
# 启动方式 2：命令行
python run.py

# 直接打开指定页面：front 头版 / feed 资讯流 / report 日报 / sources 订阅源
python run.py --page report
```

`start.bat` 仅用于源码模式：优先读取环境变量 `NEWS_RADAR_PYTHON`（指向 `python.exe`），否则使用 PATH 中的 `pythonw` / `python`。普通用户无需运行它，直接使用上方的安装包或便携版即可。

首次启动会立刻抓取一轮（31 个源并发，约 6~15 秒），随后每 5 分钟自动更新。界面右上角会显示「更新完成 · 新增 N 条 · 时间」和「下一轮 mm:ss」倒计时。

---

## 四、目录结构

```
new-chat-6/
├── run.py                      # 启动入口
├── start.bat                   # Windows 双击启动脚本（源码模式）
├── requirements.txt            # 运行时依赖
├── requirements-build.txt      # 打包依赖（PyInstaller / Pillow）
├── LICENSE                     # MIT 许可证
├── THIRD_PARTY_NOTICES.md      # 第三方组件声明（FFmpeg/PySide6/sherpa-onnx 等）
├── licenses/                   # GPL-3.0 / LGPL-3.0 / Apache-2.0 许可证全文
├── assets/                     # newsradar.ico（多尺寸）与 newsradar_256.png
├── packaging/                  # 打包配置：NewsRadar.spec、version_info.txt、windows/NewsRadar.iss 等
├── .github/workflows/release.yml # GitHub Actions：推 v* 标签自动构建并创建 Release
├── config/                     # 全部配置（可直接编辑，也可在界面里改）
│   ├── sources.json            # 新闻源列表（31 个内置源 + 自定义源，带 custom 标记；options.max_items 可单源限量）
│   ├── settings.json           # 刷新间隔、权重、阈值等（首次运行自动生成）
│   ├── hot_words.json          # 热词表（76 个，带权重）
│   └── category_keywords.json  # 分类关键词表（13 个类别，约 1480 个关键词，带权重）
├── data/                       # 运行数据（自动创建）
│   ├── news.db                 # SQLite 数据库
│   ├── news_radar.log          # 运行日志
│   ├── videos/YYYY-MM-DD/      # 视频工坊产物：daily_日期 / single_标题 子目录（MP4、文稿、分镜、字幕、帧图、配音）
│   ├── articles_cache/         # 原文正文页面缓存（pages/*.json）与配图/短视频素材（media/*）
│   └── tts_models/             # 用户按需下载的本地神经语音模型（Piper / Kokoro）
├── reports/                    # 导出的日报 / 三日报（Markdown + HTML 示例已生成）
├── docs/                       # 界面截图、docs/examples/ 样例视频与脚本文稿、PACKAGING.md 打包发布指南、releases/ 发布说明
├── news_radar/
│   ├── app.py                  # QApplication 初始化（主题/调色板）、入口 main()、--page
│   ├── paths.py                # 路径约定：源码目录 / 安装版 %LOCALAPPDATA%\NewsRadar / 便携模式
│   ├── models.py               # NewsItem / NewsEvent / SourceConfig / Category / HighlightLevel
│   ├── config.py               # Settings、SourceStore、热词/分类词表加载与校验
│   ├── custom_sources.py       # 自定义订阅：预设平台、Cookie 指引、添加/更新/删除、类型探测、试抓
│   ├── reporting.py            # 日报 / 三日报：统计汇总、Markdown / HTML 渲染与导出
│   ├── util.py                 # 时间解析、数值解析、文本清洗、格式化
│   ├── collectors/             # 【采集层】每个数据源一个采集器，注册表按 kind 分发
│   │   ├── base.py             #    HttpClient、BaseCollector、request_headers（Cookie/UA/Referer）
│   │   ├── rss.py              #    通用 RSS 2.0 / Atom / RDF 解析器（支持自定义请求头）
│   │   ├── custom.py           #    自定义源：通用网页列表 web_list、微博热搜、知乎热榜
│   │   ├── baidu_hot.py        #    百度热搜
│   │   ├── toutiao_hot.py      #    今日头条热榜
│   │   ├── hot_boards.py       #    抖音热榜、B站热搜、腾讯热榜、网易热榜
│   │   └── finance.py          #    东方财富 7×24 快讯、第一财经最新
│   ├── processing/             # 【处理层】纯逻辑，可单独测试
│   │   ├── classifier.py       #    内容优先的关键词权重分类器（来源类别仅兜底）
│   │   ├── dedupe.py           #    标题归一化 + bigram 相似度 + 重叠系数聚类
│   │   ├── events.py           #    按 cluster_key 合并多平台报道为 NewsEvent
│   │   └── scorer.py           #    五信号热度评分 + 等级映射
│   ├── storage/
│   │   └── repository.py       # SQLite 仓储（线程安全，含分类回写、按源删除）
│   ├── core/
│   │   ├── context.py          #    组装配置/分类器/评分器/仓储/HTTP/管线
│   │   ├── pipeline.py         #    抓取管线：并发采集→入库→重新分类→聚类→评分→清理
│   │   └── scheduler.py        #    Qt 调度器（QTimer 倒计时 + QThread 后台抓取）
│   ├── video/                  # 【视频工坊】v0.5.1（原文/素材/本地语音 + 完整句口播/试听/封面配图）
│   │   ├── models.py           #    VideoScene（含 source/media 字段）/ VideoScript / VideoOptions（含 local_*）/ VideoResult
│   │   ├── facts.py            #    从事件/日报取真实事实（分数、平台、要点、原文链接），不编造数据
│   │   ├── article.py          #    ★ 原文抓取与缓存、正文提取、完整句切分（引号内不断句）、口播句与无省略号要点、配图/视频地址
│   │   ├── media.py            #    ★ 配图/短视频下载校验、网页搜索真实报道取新闻图兜底、严格必应图搜、assign_scene_media
│   │   ├── local_tts.py        #    ★ Piper/Kokoro 注册表、下载/删除、离线合成、音色试听 preview_voice（缓存）
│   │   ├── scriptwriter.py     #    ★ 模板文稿（单条 4 屏、全文口播、无省略号要点）、LLM 改写校验、Markdown 导出
│   │   ├── tts.py              #    本地模型 / Edge / Windows SAPI / 静音配音、时长估算、混用引擎统一、音轨拼接、SRT 字幕
│   │   ├── frames.py           #    ★ 简洁新闻卡片画面（9:16 / 16:9，配图融合 + 图源，要点自动缩字号，标题避免孤字）
│   │   ├── ffmpeg.py           #    查找 FFmpeg、逐屏 zoompan 动效、B-roll 短视频片段合成、拼接、混 BGM、封装
│   │   ├── renderer.py         #    合成总流程：优先插入原视频 B-roll → 卡片动效，失败回退；支持取消与进度
│   │   └── pipeline.py         #    generate_video() 全流程编排（原文素材分配、本地 TTS 传参、产物落盘、失败保留半成品）
│   └── ui/
│       ├── theme.py            #    颜色、等级/类别样式、全局 QSS、QPainter 应用图标
│       ├── widgets.py          #    胶囊标签、热度条、下拉框、可点击容器、流式布局 FlowLayout
│       ├── news_card.py        #    EventCard：事件卡片（N 平台火爆 + 平台逐颗列出）
│       ├── detail_dialog.py    #    事件详情弹窗（全平台报道列表 + 热度构成 + 「生成视频」）
│       ├── video_studio_dialog.py # 视频工坊三步式弹窗 + 后台文稿/合成线程
│       ├── front_page.py       #    头版：报头、头条大卡、综合榜 TOP 10、要闻精选、板块/平台榜
│       ├── report_view.py      #    日报页：今日日报 / 三日报、预览、导出、生成今日视频
│       ├── sources_page.py     #    订阅源页：内置/自定义源表格、添加与删除
│       ├── add_source_dialog.py#    添加订阅弹窗：网址/RSS、平台登录/Cookie
│       ├── settings_dialog.py  #    设置弹窗（常规与评分 + 新闻源 + 视频工坊）
│       └── main_window.py      #    主窗口（四页导航：头版/资讯流/日报/订阅源）
├── tools/
│   ├── cli_fetch.py            # 命令行抓一轮并打印各源状态、分布、事件热度榜
│   ├── cli_report.py           # 命令行生成/导出日报与三日报（Markdown/HTML）
│   ├── cli_video.py            # 命令行生成单条/日报视频（离屏渲染 + 配音 + FFmpeg 合成）
│   ├── ui_snapshots.py         # 不联网，渲染各页面/弹窗并截图（UI 自测）
│   ├── build_windows.ps1       # 一键构建：测试 → PyInstaller → 自检 → 便携 zip → 安装包 → SHA256（见 docs/PACKAGING.md）
│   ├── make_zip.py             # 生成带顶层目录的便携版 zip
│   ├── make_icon.py            # 重新生成 assets/ 下的多尺寸图标
│   └── publish_github.ps1      # 一键推送 main 与 v* 标签到 GitHub 仓库并触发自动 Release
└── tests/
    ├── test_core.py            # 17 个基础单元测试（分类/去重/评分/RSS/存储/配置）
    ├── test_features.py        # 20 个新功能测试（事件合并/改写去重/内容分类/自定义源/日报/多板块/新热榜/源配置）
    ├── test_video.py           # 26 个视频工坊测试（含 v0.5.1 完整句/无省略号要点、网页新闻配图兜底、音色试听缓存）
    └── test_packaging.py       # 5 个打包测试（安装版/便携模式路径、默认配置释放不覆盖、内置 FFmpeg 优先）
```

---

## 五、工作流程

```
┌─────────────┐  并发抓取   ┌──────────────┐   入库   ┌──────────────────────────────────────┐
│ 31 个内置源  │ ─────────▶ │ collectors  │ ───────▶ │ pipeline.recluster_and_score          │
│ + 自定义源   │            │ RawArticle[] │          │  1) 72h 窗口内条目按标题相似度聚类     │
└─────────────┘            └──────────────┘          │  2) 按内容关键词重新分类（来源仅兜底）  │
                                                     │  3) 逐条计算热度分与等级 → 回写 SQLite  │
                                                     └──────────────┬───────────────────────┘
                                                                    │ cycle_finished
┌─────────────┐  QTimer 每秒 │  FetchWorker │  主线程  ┌─────────────▼───────────────────────┐
│ 下一次到期?  │ ──────────▶ │  (QThread)   │ ───────▶ │ MainWindow.reload()                 │
└─────────────┘             └──────────────┘          │ 读库 → group_events 合并为事件 →      │
                                                      │ 头版 / 资讯流 / 日报 / 订阅源         │
                                                      └─────────────────────────────────────┘
```

- 抓取管线：`core/pipeline.py → NewsPipeline.run_cycle()`；重算：`recluster_and_score()`
- 事件合并：`processing/events.py → group_events(items)`
- 调度入口：`core/scheduler.py → FetchScheduler`
- 界面入口：`ui/main_window.py → MainWindow`（`QStackedWidget` 四页）

---

## 六、突出等级与视觉规则

综合热度分（0~100）按阈值划分为 4 个等级，等级越高，卡片越“抢眼”：

| 等级 | 默认阈值 | 事件卡片表现 |
| --- | --- | --- |
| 普通 | < 54 | 灰色细色条、15px 常规标题、无徽章、一行摘要 |
| 关注 | ≥ 54 | 蓝色色条与描边、蓝调底色、「关注」徽章、16px 半粗标题、摘要两行内 |
| 热点 | ≥ 66 | 橙色色条与描边、暖橙底色、「热点」徽章、18px 粗体标题、更长摘要 |
| 爆点 | ≥ 80 | 红橙渐变色条、暗红底色与亮红描边、「● 爆点」徽章、20px 特粗标题、最长摘要 |

事件卡片元素：等级徽章、类别标签、**「N 平台火爆」**（≥2 个平台时）、全平台热度（各平台热度求和）、相对时间、标题、摘要、**报道平台（逐颗列出，主导平台金色 / 其余蓝色）**、命中热词 `#词`、综合热度分 + 迷你热度条、`原文 ↗`。  
悬停卡片可看到五信号得分拆解；点击卡片打开事件详情。

---

## 七、热度评分模型

每个条目由五个 0~1 的信号加权求和，再 ×100：

| 信号 | 默认权重 | 计算方式 |
| --- | --- | --- |
| 时效性 `recency` | 22% | `0.5 ^ (距今天数 / 半衰期)`，半衰期默认 10 小时；热榜条目的“活跃时间”= 最后一次仍在榜上的时间，RSS 条目 = 发布时间 |
| 点击/热度值 `views` | 30% | `log10(1+热度值) / log10(1+基准值)`，基准默认 3000 万；热榜的热度值换算而来 |
| 来源权重 `source` | 13% | `sources.json` 中每个源配置的 0~1 权重 |
| 热词命中 `hot_terms` | 15% | 标题命中热词按权重 1.0、摘要命中 0.3 累加，累计到 3.0 记满分；热词表在 `config/hot_words.json` |
| 跨源共振 `cross_source` | 20% | `(同簇来源数 - 1) / 3`，即 4 个及以上不同来源同时报道记满分 |

**没有点击数据的源（RSS、快讯）**：`views` 一项不参与，其 30% 权重按比例分摊到其余 4 个信号，保证不同来源之间公平可比。

**事件总热度** = 代表条目（事件簇内综合分最高的一条）的综合分；卡片展示的「全平台热度」= 簇内各平台热度值之和（去重后相加）。

**最近一轮实测**（2026-12-29，31/31 源成功、72h 窗口内 1245 条）：合并后 1038 个事件（多平台事件 152 个、覆盖 31 个平台），等级分布 **普通 739 / 关注 246 / 热点 51 / 爆点 2**；13 个板块均有内容，当日事件分布例如：科技 101、国际 75、经济金融 56、时事政策 34、社会民生 32、娱乐 26、汽车出行 20、军事 19、文化教育 11、体育 10、健康医疗 10、房产家居 5、其他 99。全部参数可在「设置 → 常规与评分」里实时调整，保存后立即重算并刷新界面。

---

## 八、分类、去重与事件合并

### 1. 事件合并（同一信息只出一张卡）

`processing/events.py → group_events(items)`：

- 按 `cluster_key`（未聚类时退回单条 `id`）分组，同组条目合并为一个 `NewsEvent`；
- 成员按分数降序，代表条目 = 最高分那条（标题、摘要、链接、热词采用代表条目，摘要/热词缺失时取簇内首个非空）；
- **平台列表**按成员顺序去重保序，`platform_count` = 不同来源（平台）数，卡片据此显示「N 平台火爆」；
- **事件类别**：簇内各条目按热度加权投票（平票取代表条目）；
- `views_total` = 各成员热度值之和，`views_max` = 最大单平台热度；
- 默认按 `(score, activity_at)` 降序，即头版/资讯流/日报中看到的事件排序。

### 2. 去重 / 聚类（`processing/dedupe.py`）

标题去除标点空格并转小写 → 提取二元组（bigram）→ 倒排索引找候选 → 满足以下任一条件即归为一簇：

- Jaccard 相似度 ≥ 0.52；
- 一个是另一个的包含关系且长度比/字数比 ≥ 0.6；
- **重叠系数改写规则**：较短标题 ≥ 10 字、共有 bigram ≥ 7 且 `交集 / 较短标题 bigram 数 ≥ 0.65`（用于合并「中方强烈谴责美国对古巴发动打击」与「中方强烈谴责美对古巴动武」这类换词/简称改写）；
- URL 完全相同。

同簇条目共享 `cluster_key`，`cluster_size` = 簇内不同 `source_id` 的数量。

### 3. 内容优先分类（`processing/classifier.py`）

- 始终先对**标题 + 摘要**做关键词打分：标题命中 ×3、摘要命中 ×1，权重在 `config/category_keywords.json`（13 个类别、约 1480 个关键词，同一关键词只归一个类别，避免平票误判）；
- 新闻源固定类别 / 榜单分类（如东方财富=经济金融）**只加 1.0 分基础分**（低于判定阈值 2.0，仅用于势均力敌时兜底）；`auto` 来源不提供任何提示分；
- 内容最高分 ≥ 2.0 → 判为该类别；否则若来源有提示类别 → 回退到提示类别；都没有 → 「其他」；
- 实测东方财富的快讯重新分类后不再一律算作经济金融：时政/外交类归「时事政策」或「国际」，产业与科技类归「科技」；界面头版/资讯流/日报同步展示 13 个板块的配色与计数。

---

## 九、头版综合榜与日报

### 头版（`ui/front_page.py`）

- **报头**：金色衬线大字「热点雷达 · 头版」、星期与日期、事件/平台/更新时间统计；有爆点时右上角出现红色「号外 · 爆点」印章；
- **头版头条**：当前窗口综合分最高的事件，大号金色「头版头条」标签 + 等级/类别/「N 平台火爆」徽章 + 全部报道平台 + 大号热度分 + 查看详情/打开原文；
- **综合榜 TOP 10**：全平台、全内容统一排序（含平台数、类别、得分），点击任意条目打开事件详情；
- **要闻精选**：TOP 2~7 的双列小卡；
- **板块热度**：13 个板块的事件数与占比（两列网格展示）；**平台贡献榜**：各平台进入榜单的事件数（前 6）。

### 日报 / 三日报（`reporting.py` + `ui/report_view.py`）

- **今日日报**：统计当天 00:00 至当前时刻的全部事件（按 `activity_at` 落库时间）；
- **三日报**：统计最近 72 小时（滚动三天）的全部事件，并带「分日走势」表（每天事件数/条目数）；
- 内容结构：总览（事件数、收录条目、多平台火爆事件数、覆盖平台、等级/类别分布）→ 头条事件（含 N 平台火爆与平台列表）→ 爆点与热点 → 分日走势（三日报）→ 分类观察 → 平台贡献榜 / 高频热词；
- 界面「日报」页可预览、切换、重新生成，并导出 `reports/热点雷达_今日日报_YYYY-MM-DD.md/.html` 与 `reports/热点雷达_三日报_YYYY-MM-DD.md/.html`；
- 命令行：

```powershell
python tools/cli_report.py --kind both --format both   # 生成今日日报 + 三日报，各导出 md 与 html
python tools/cli_report.py --kind daily --format html  # 只生成今日日报 HTML
python tools/cli_report.py --kind three_day --print    # 只在终端打印三日报 Markdown
```

---

## 十、自定义订阅（网址 / RSS / 平台账号 Cookie）

入口：顶部「＋ 添加订阅」或「订阅源」页的「＋ 添加网址 / RSS」「＋ 平台账号登录 / Cookie」。

### 方式一：添加任意网址 / RSS

| 字段 | 说明 |
| --- | --- |
| 名称 | 任意名称（必填） |
| 网址 | `http://` 或 `https://` 开头的公开地址（必填） |
| 类型 | 自动识别（推荐）/ RSS 订阅 / 网页抓取（`web_list`） |
| 默认类别 | 自动判断（按内容）/ 指定兜底类别 |
| 来源权重 | 0~1，参与「来源权重」评分 |
| 链接包含 | 可选，只保留网址或标题中包含该词的条目（如 `/news/`、`科技`） |

- 自动识别：抓取页面头部，含 `<rss`/`<feed`/`<rdf` 判为 RSS，否则按网页链接列表处理；
- 网页抓取会抽取页面内全部 `<a>` 链接与文本，自动跳过站内导航词与过短链接，并可用「链接包含」缩小范围；
- **「测试抓取」** 先试抓最多 8 条并显示前 5 条标题预览，确认能抓到再「保存并启用」。

### 方式二：平台账号登录 / Cookie

| 预设平台 | 类型 | 说明 |
| --- | --- | --- |
| 微博热搜 | `weibo_hot` | 先尝试网页版热搜接口（可带 Cookie），失败时自动回退移动端公开接口 |
| 知乎热榜 | `zhihu_hot` | **必须**先登录并填写 Cookie，否则「测试抓取」会给出明确提示并阻止保存 |

- 界面上点「打开登录页 ↗」用默认浏览器打开对应登录页；登录后按弹窗内的 5 步说明从浏览器开发者工具复制 Cookie 到输入框；
- 填好后点「测试抓取」预览前几条榜单，成功再「保存并启用」；
- 保存后程序会立即自动抓取该自定义源，完成后切到「订阅源」页显示抓取状态与条数。

### 自定义源的管理与存储

- 自定义源以 `custom: true` 写入 `config/sources.json`；内置源不可删除，自定义源可在「订阅源」页或「设置 → 新闻源」里删除（同时清空该源已抓取的数据）；
- 同一网址或同一预设平台再次保存时**更新已有自定义源**而不是重复添加；
- **Cookie 说明**：Cookie 仅保存在本机 `config/sources.json` 中（当前为明文，请勿把该文件提交到公开仓库或分享给他人；Cookie 过期后重新获取并覆盖保存即可）；
- 自定义源的启停、权重、类别同样可以在「订阅源」页或「设置 → 新闻源」里调整。

---

## 十一、视频工坊（v0.5.1）

把「一条热点」或「今天的热点日报」做成**竖屏 / 横屏新闻短视频**。v0.5 已做四件事：**口播抓来源文章正文来充实**、**可自行下载的本地神经语音模型**、**重做的简洁新闻卡片分镜**、**从来源文章/互联网抓取配图与短视频素材**（带图源标注）。**v0.5.1 针对实际成片继续修 5 点**：① 单条视频去掉「各平台跟进报道」分镜，固定 4 屏；② 口播改用原文完整句子成段展开，不再三言两语；③ 画面要点整句保留、不再以省略号结尾；④ 本地模型音色增加一键试听；⑤ 封面必须有准确相关图片（原文无图时用网页搜索真实报道文章头图/正文图兜底）。**只导出本地文件，不自动发布**；画面固定标注 **“AI 辅助生成 · 信息以原文为准”**。

### 1. 两个入口

| 入口 | 位置 | 生成内容 |
| --- | --- | --- |
| 单条新闻视频 | 事件详情弹窗底部「🎬 生成视频」 | **4 屏**：封面（准确配图 + 主标题 + 首条完整原文要点 + 热度/平台数）→ 原文要点（完整句子要点，2~3 条）→ 热度数据（大分数 + 三指标 + 平台矩阵）→ 结尾。**已去掉「各平台跟进报道」分镜** |
| 今日日报视频 | 日报页头部「生成今日视频」（仅今日日报） | **N+2 屏**（默认精选 3 条，可调 2~8 条）：封面（配图 + “本期看点”完整标题）→ 每条热点 1 屏（完整原文口播 + 完整要点 + 平台 + 评分）→ 结尾 |

![视频工坊：单条编辑文稿（原文抓取完成）](docs/screenshot_video_editor.png)
![视频工坊：日报编辑文稿](docs/screenshot_video_daily_editor.png)

### 2. 三步式工作流

1. **自动准备（打开弹窗即开始）**：后台线程抓取所选事件来源文章正文、提炼完整句要点、下载配图/短视频素材；顶栏右侧显示「原文要点 x/y 条已抓取 · 配图/视频素材 n 个事件已就绪 · 封面已配图 / 封面暂无相关配图」。切换“今日精选”条数或重开弹窗会重新抓取；你已手动改过的分镜文案不会被覆盖。
2. **① 编辑文稿**：左侧分镜列表、右侧改「小标题 / 画面主标题 / 口播解说 / 画面要点 / 注脚」；下方只读事实字段列出分数、平台、板块、原文来源域名、画面素材来源。口播默认由原文完整句子按顺序成段写成（如“今天关注：…。据东方财富报道，天津市人民政府近日印发《天津市积分落户管理办法》，明确积分落户申请条件、办理流程等事项。办法自 2027 年 1 月 1 日起施行，有效期 5 年。”）；没有抓到原文时自动退回完整摘要句，绝不截成半句。可「恢复模板文稿」，或启用大模型后点「✨ AI 优化文稿」。
3. **② 预览分镜**：按竖屏 9:16 / 横屏 16:9 实时渲染每屏；右侧只保留分镜缩略图列表。分镜画面只放完整要点；标题会略缩字号避免单行只剩一两个字的“孤字”。
4. **③ 合成导出**：显示 FFmpeg、本地语音模型、LLM 状态与文稿概要；后台依次渲染帧 → 合成配音 → 拼音轨 → 生成 SRT → 逐屏动效/插入 B-roll → 封装 MP4；可取消、打开输出文件夹、播放视频。

**画幅**：默认竖屏 9:16（1080×1920），可切横屏 16:9（1920×1080）。

### 3. v0.5 / v0.5.1 增强

#### ① 口播抓来源正文、完整句子成段（`video/article.py`、`scriptwriter.py`）

- 对事件代表条目链接（以及簇内其它报道链接）抓取文章页，跳过热榜/搜索页链接；解析 `og:description`、正文 `<p>` 段落。v0.5.1 重写句子处理：`split_sentences` 在中文引号内部不断句、保留成对引号并过滤记者署名括注；`complete_sentence` 整句保留或按逗号等停顿取完整分句，**绝不加省略号**；口播优先用原文导语 + 信息量高的完整句，按原文顺序返回（最多约 300 字），要点最多 4 条、每条不超过约 72 字且语义去重。
- 单条模板固定 **4 屏**（封面 / 原文要点 / 热度数据 / 结尾），去掉「各平台跟进报道」分镜；封面口播先交代标题 + 来源 + 前 1~3 句完整原文，要点页用剩余完整句以“具体来看，…”接续；日报每条用原文完整句 + 关键数字成段讲清，未抓到原文时用完整摘要句。画面要点与口播句子都以句号/问号/叹号（或成对引号）收尾，**不再出现 38/76 字截断与“…”**。
- 大模型改写提示词同步更新：要求口播 70~240 字、句子完整连贯，要点 15~45 字完整短句；解析时若大模型返回的口播或要点以省略号截断，直接回退到完整的模板句子，保证成片没有半句。原文来源为域名时，口播自动转成媒体名（`finance.eastmoney.com` →「据东方财富报道」），脚注里仍保留真实域名；平台列举不再出现“等等”叠词。
- 实测：单条「天津积分落户新规发布」4 屏口播完整保留“办法自 2027 年 1 月 1 日起施行，有效期 5 年”“男性未满 55 周岁、女性未满 50 周岁…”等条款整句；古巴事件保留 71 字外长引语整句；当前样例「官方通报“疑似学生欺负教师”事件」4 屏口播长度 138 / 180 / 63 / 71 字，封面即完整交代通报结果，要点页完整讲清起因、经过与调查进展；日报 3 条口播 94 / 137 / 203 / 148 字，条条成段。

#### ② 本地神经语音模型（`video/local_tts.py`）

推理使用开源 `sherpa-onnx`（可选依赖），模型**由用户在「设置 → 视频工坊 → 本地神经语音模型（可选下载）」里自行决定是否下载**，下载前显示体积、解压后占用与适用场景；支持取消下载、删除已下载模型，下载走官方 GitHub Release 并自动回退 `gh-proxy` / `ghfast` 镜像，完成后校验必需文件。

| 模型 | 类型 | 下载 / 解压占用 | 中文音色 | CPU 实测 |
| --- | --- | --- | --- | --- |
| `piper-xiaoya`（默认） | Piper VITS 中文女声 int8 | 约 13 MB / 约 20 MB | 1 个：小雅 | 6.3 秒音频约 6.9 秒合成，轻量推荐 |
| `kokoro-v1.1` | Kokoro 82M 多语言 int8 | 约 140 MB / 约 205 MB | 8 个：晓晓 / 小北 / 小妮 / 小艺 / 云健 / 云希 / 云夏 / 云扬 | 6.3 秒音频约 19.7 秒合成，音色更丰富但较慢 |

- 设置页可选「默认模型 / 默认音色」，旁边新增「**试听**」按钮：用当前选择的模型与音色合成一段约 4.6 秒的示例口播“你好，这里是热点雷达，欢迎收听今天的新闻速览。”（后台 QThread 合成，不阻塞界面；首次加载 Piper 约 8 秒，之后命中 `data/tts_models/_preview/` 缓存可秒播；播放中按钮变「停止」，切换模型/音色、删除模型或关闭设置时自动停止）；视频工坊顶栏「配音」下拉新增「本地神经语音」，也可在设置里固定；
- **自动**顺序：本地模型已安装 → 本地；否则 Edge 在线；再失败 → Windows 系统语音（SAPI）；若自动过程中出现多种引擎混用（如部分 Edge 失败），整片统一到已可用的同一种引擎，避免半段男声半段女声；
- 模型只在本机合成，下载完成后可完全离线；语音模型文件在 `data/tts_models/`，不随程序打包。

#### ③ 分镜画面与工坊界面重做（`video/frames.py`、`video_studio_dialog.py`）

- 每屏只留必要信息：**封面**= 准确配图全幅压暗 + 主标题 + 首条完整要点 + 热度/平台数；**要点页**= 最多 3 条完整要点（有图时顶部图带融合）；**数据页**= 大号热度分 + 3 个指标 + 平台矩阵（平台名只出现一次）；**结尾页**= 简洁收束，去掉与页脚重复的免责声明；无图时内容在版心垂直居中，不再留大块空框或重复的网格/同心圆/底部大字幕框。要点自动缩字号（41→28px）保证整句放下；要点页标题若略缩小即可单行放下会自动选字号，避免最后一行只剩一两个字的“孤字”。
- 配图和原文来源在画面右下角/注脚标注「**图源：…**」「原文来源：…」；单条视频固定 4 屏（无「各方跟进」）。
- 编辑器删去右侧提示列、底部操作提示条；预览页删去独立描述框；弹窗底部只留一句导出说明。

#### ④ 来源配图与短视频素材（`video/media.py`、`renderer.py`、`ffmpeg.py`）

- 先读原文页的 `og:image`、`twitter:image` 与正文大图/视频地址，逐张下载校验：宽度 ≥ 480、高度 ≥ 240、宽高比 0.48~2.8、体积 ≥ 10 KB，过滤 logo / 二维码 / 图标 / 广告词；合格图片落盘到 `data/articles_cache/media/`，同一事件多屏去重使用；
- 原文无图时，**v0.5.1 先走“网页搜索 → 真实报道文章配图”兜底**：必应网页搜索标题主干（如「宁波地铁发生爆炸？假的！」取主干「宁波地铁发生爆炸」），结果标题必须含事件主体词并覆盖核心动作/关键词（支持“断交”匹配“断绝外交关系”），跳过视频/百科/问答/微博等站点，优先新闻媒体域名；再抓取该新闻文章页的 `og:image`/正文图并做同样的尺寸校验，标注「网络配图 · 来源域名」并记录文章 URL。实测古巴事件取到新华网 875×492 头图、C 罗取到腾讯新闻 960×540 演讲图、宁波谣言事件取到腾讯新闻 639×726 辟谣截图；样例「官方通报“疑似学生欺负教师”事件」原文无图，自动取到腾讯新闻 494×403 的相关画面作封面；
- 网页新闻文章也没有可用图时，才退回必应图片搜索**严格匹配**（标题必须同时含主体词与末尾动作双字词），过滤图库/水印站，最多取 1 张并标注「网络配图 · 来源域名」；仍没有就保持简洁卡片并在生成时给出“封面未匹配到准确相关配图”警告，**宁缺毋滥**，不拿无关图片凑数；
- 原文含可用短视频（时长 ≥ 3 秒）时，`renderer.assemble_video` 会先插一段 1.4~3.2 秒的满屏无声 B-roll，再接卡片动画；B-roll 失败自动回退静态卡片并记警告；
- 实测边界：网页搜索图片兜底依赖必应网页搜索与目标新闻页可访问（结果缓存 6 小时到 `data/articles_cache/web_search/`）；来源文章的视频直链实测很少，B-roll 分支已实现但尚未用真实短视频实测（失败会自动回退静态卡片）。**公开网页图片/视频版权归原作者，导出内容仅建议个人学习研究，发布前请自行确认授权。**

### 4. 配音与字幕

- 弹窗顶栏与「设置 → 视频工坊」可选配音引擎：**自动（默认）** / 本地神经语音 / Edge 在线 / Windows 系统语音 / 无配音（仅字幕）；语速 `+0%` 等对本地模型与 Edge 均生效；
- 每屏时长 = 实际配音时长 + 约 0.9 秒首尾留白（最低 2.8 秒；无配音时按字数估算）；字幕写入 `subtitles.srt`，不再在卡片底部重复大字幕框；
- 本地模型推理若遇到文本里的 `·`、`×` 等符号，只有相应字符被忽略，不影响该句合成。

### 5. 大模型改写（可选）

在「设置 → 视频工坊」勾选启用，填 OpenAI 兼容 Base URL（默认 `https://api.deepseek.com/v1`）、API Key、模型名与超时；不启用也能正常生成。API Key 只保存在本机 `config/settings.json`，界面与分镜 JSON 中脱敏。大模型只改写文案，事实字段（分数、平台、板块、来源、场景类型与顺序）由程序回填。

### 6. 产物目录（全部可追溯）

```
data/videos/2026-12-29/
├── daily_2026-12-29/                    # 今日日报视频（重名自动 _2/_3）
│   ├── video.mp4                        # 1080×1920 / 1920×1080，H.264 + AAC
│   ├── script.md / script.json          # 分镜文稿（含原文来源、画面素材、口播）
│   ├── storyboard.json                  # 分镜 + 时长 + tts_engine/voice/local_model + media_assigned + warnings
│   ├── subtitles.srt                    # 字幕
│   ├── frames/01_cover.png, 02_point.png, ...
│   └── audio/scene_01.wav ... narration.wav
└── single_官方通报“疑似学生欺负教师”事件/ # 单条事件视频（按标题简称命名）
```

每屏 `storyboard.json` 还记录 `source_name/source_url`、`media_path/media_kind/media_credit`，可核对原文与配图来源。

### 7. 降级策略

- **没有 FFmpeg**：仍导出 `script.md / script.json / storyboard.json / subtitles.srt / frames/*.png`，并提示安装 FFmpeg 或到设置里指定 `ffmpeg.exe` 路径；
- **原文抓取失败**：回退事件摘要与标题要点，不阻塞视频生成（日志/状态中可见命中数）；
- **没有本地模型**：自动模式自动改用 Edge 或 Windows 系统语音；未装 `sherpa-onnx` 时设置页提示「推理库未安装」，不影响其它功能；
- **素材下载/校验失败**：退回简洁纯卡片画面并记录警告，不配无关图片；
- **合成失败 / 中途取消**：已生成的文稿、帧图、字幕、配音保留在输出目录；每次生成写入数据库 `video_jobs` 表。

### 8. 命令行生成（适合定时任务 / 批量）

```powershell
# 今日日报视频：默认竖屏 9:16、自动配音（已装本地模型时优先本地）、精选 3 条
python tools\cli_video.py --kind daily

# 指定本地 Piper 小雅模型离线合成
python tools\cli_video.py --kind daily --engine local --local-model piper-xiaoya

# 单条事件：默认取今日热度第 1；也可按关键词或事件 key 指定
python tools\cli_video.py --kind single --top 1 --engine local
python tools\cli_video.py --kind single --match "古巴"

# 不抓原文 / 不抓配图（快速出片或离线环境）
python tools\cli_video.py --kind daily --no-article --no-media

# 只导出文稿 / 分镜 / 帧图 / 字幕，不配音也不合成 MP4；列出今日候选事件
python tools\cli_video.py --kind daily --no-render
python tools\cli_video.py --list
```

常用参数：`--kind daily|single`、`--top N`、`--match 关键词`、`--events key1,key2`、`--orientation vertical|horizontal`、`--engine auto|local|edge|sapi|none`、`--local-model piper-xiaoya|kokoro-v1.1`、`--local-voice 音色ID`、`--voice zh-CN-XiaoxiaoNeural`、`--rate +0%`、`--no-article`、`--no-media`、`--out 目录`、`--bgm 音频`、`--no-render`、`--llm`、`--list`。命令行强制离屏渲染（`QT_QPA_PLATFORM=offscreen`）。

### 9. 实测样例（2026-12-29，v0.5.1 管线 + 本地 Piper 女声）

| 样例 | 分镜 | 时长 | 大小 | 配音 | 原文/素材 | 副本 |
| --- | --- | --- | --- | --- | --- | --- |
| 今日日报竖屏（精选 3 条） | 5 屏 | 129.4 秒 | 14.55 MB | 本地 `piper-xiaoya` | 原文命中 3/3；2 个事件有配图（封面为网络配图 · news.qq.com，第 3 条为东方财富原文配图） | `docs/examples/video_daily_2026-12-29_vertical.mp4` |
| 单条「官方通报“疑似学生欺负教师”事件」竖屏 | **4 屏**（无平台跟进页） | 100.5 秒 | 8.55 MB | 本地 `piper-xiaoya` | 原文命中 1/1；封面为「网络配图 · news.qq.com」（494×403，事件相关画面） | `docs/examples/video_single_xuesheng_vertical.mp4`；文稿 `docs/examples/script_single_xuesheng.md` |

> 说明：原始产物保留在 `data/videos/2026-12-29/daily_2026-12-29/` 与 `data/videos/2026-12-29/single_官方通报“疑似学生欺负教师”事件/`（含 frames/ 与 storyboard.json）。两份样例的 `storyboard.json` 均为 `tts_engine=local`、`voice=local:piper-xiaoya`、`warnings=[]`；所有画面要点均不以省略号结尾，所有口播句子均以完整标点收尾，封面均有准确相关配图。

---

## 十二、内置新闻源（31 个，均已实测可用）

| # | 名称 | 类型 `kind` | 类别提示 | 提供的关键指标 / 说明 |
| --- | --- | --- | --- | --- |
| 1 | 百度热搜 | `baidu_hot` | 自动 | 热度值 hotScore、榜单名次、摘要 |
| 2 | 今日头条热榜 | `toutiao_hot` | 自动（含头条分类映射） | 热度值 HotValue、名次 |
| 3 | 抖音热榜 | `douyin_hot` | 自动 | 热度值 hot_value、名次 |
| 4 | B站热搜 | `bilibili_hot` | 自动 | 热度值 heat_score、名次 |
| 5 | 腾讯热榜 | `tencent_hot` | 自动 | hotEvent.hotScore 热度值、名次、摘要、来源（限 40 条） |
| 6 | 网易热榜 | `netease_hot` | 自动 | 发布时间、摘要、来源（无热度值；限 40 条） |
| 7 | 东方财富·7×24快讯 | `eastmoney_fast` | 经济金融 | 发布时间、评论数 |
| 8 | 第一财经·最新 | `yicai` | 自动 | 发布时间、评论数 |
| 9 | 界面新闻 | `rss` | 自动 | 发布时间、摘要（限 30 条） |
| 10 | 中新网·财经 | `rss` | 经济金融 | 发布时间、摘要 |
| 11 | 中新网·时政 | `rss` | 时事政策 | 发布时间、摘要 |
| 12 | 中新网·即时新闻 | `rss` | 自动 | 发布时间、摘要 |
| 13 | 中新网·社会 | `rss` | 社会民生 | 发布时间、摘要 |
| 14 | 中新网·国际 | `rss` | 国际 | 发布时间、摘要（限 25 条） |
| 15 | 中新网·体育 | `rss` | 体育 | 发布时间、摘要（限 25 条） |
| 16 | 中新网·文娱 | `rss` | 娱乐 | 发布时间、摘要（限 25 条） |
| 17 | 中新网·教育 | `rss` | 文化教育 | 发布时间、摘要（限 20 条） |
| 18 | 中新网·健康 | `rss` | 健康医疗 | 发布时间、摘要（限 25 条） |
| 19 | 中新网·生活 | `rss` | 社会民生 | 发布时间、摘要（限 20 条） |
| 20 | 中新网·法治 | `rss` | 社会民生 | 发布时间、摘要（限 25 条） |
| 21 | 中新网·理论 | `rss` | 时事政策 | 发布时间、摘要（限 25 条） |
| 22 | 中新网·华人 | `rss` | 国际 | 发布时间、摘要（限 25 条） |
| 23 | 中新网·大湾区 | `rss` | 时事政策 | 发布时间、摘要（限 25 条） |
| 24 | 中新网·东西问 | `rss` | 文化教育 | 发布时间、摘要（限 25 条） |
| 25 | IT之家 | `rss` | 科技 | 发布时间、摘要 |
| 26 | 钛媒体 | `rss` | 科技 | 发布时间、摘要 |
| 27 | 爱范儿 | `rss` | 科技 | 发布时间、摘要 |
| 28 | 雷锋网 | `rss` | 科技 | 发布时间、摘要 |
| 29 | 少数派 | `rss` | 科技 | 发布时间、摘要 |
| 30 | 量子位 | `rss` | 科技 | 发布时间、摘要（限 20 条） |
| 31 | Solidot | `rss` | 科技 | 发布时间、摘要（限 30 条） |

> 说明：① 以上「类别提示」仅作为内容关键词分类的兜底提示，不再强制决定类别。② 每个源可在 `sources.json` 的 `options.max_items` 单独限量（大源 RSS 限 20~30 条、腾讯/网易热榜限 40 条），控制每轮抓取总量与界面事件数。③ 微博热搜（403）、知乎热榜（401）需要登录 Cookie，已改为「＋ 添加订阅 → 平台账号登录 / Cookie」按需添加；人民网/新浪等老 RSS 源已长期停更，36氪/虎嗅/澎湃/观察者网等未提供可解析的有效订阅，均未纳入默认列表（采集器会自动跳过 14 天以前的旧文章）。④ 2026-12-29 实测 31/31 源全部成功，整轮耗时约 6.3 秒。第三方接口随时可能改版，失败时界面底部会显示「源 x/y 正常」，鼠标悬停可看具体原因。

---

## 十三、配置说明

| 文件 | 作用 | 关键字段 |
| --- | --- | --- |
| `config/sources.json` | 新闻源清单（31 个内置源 + 自定义源） | `id`、`name`、`kind`、`url`、`category`（`auto` 或具体类别，现仅作兜底提示）、`weight`（0~1）、`enabled`、`interval`（可选）、`options`（`max_items` 单源限量 / `cookie` / `user_agent` / `referer` / `include` / `exclude`）、`custom`（是否用户自定义） |
| `config/settings.json` | 全局参数 | `refresh_interval`（秒）、`retention_days`、`display_window_hours`（默认 72）、`recency_half_life_hours`、`views_ref`、`weights`、`thresholds`、`window`；`video`：画幅 `orientation`、`fps`、`tts_engine`（auto/local/edge/sapi/none）、`voice`、`rate`、`local_model`（默认 `piper-xiaoya`，可选 `kokoro-v1.1`）、`local_voice`（空=模型首个音色，或指定音色 ID）、`max_events`（默认 3）、`bgm_path`、`bgm_volume`、`ffmpeg_path`、`keep_temp`、`llm{enabled, base_url, api_key, model, timeout}` |
| `config/hot_words.json` | 热词及权重 | `{"words": {"突发": 1.6, ...}}` |
| `config/category_keywords.json` | 分类关键词及权重 | `{"keywords": {"经济金融": {"央行": 1.5, ...}, ...}}` |

### 新增一种采集器（写一个类）

在 `news_radar/collectors/` 下新建文件（或在已有文件里）继承 `BaseCollector` 并用 `@register("kind")` 注册，然后在 `collectors/__init__.py` 顶部导入该模块即可：

```python
from ..util import strip_html, to_int
from .base import BaseCollector, CollectorError, RawArticle, register


@register("my_source")
class MySourceCollector(BaseCollector):
    is_hot_board = True            # 热榜类置 True：用“最后上榜时间”计算新鲜度

    def fetch(self) -> list[RawArticle]:
        data = self.http.get_json(self.source.url, headers=self.request_headers() or None)
        rows = data.get("items") or []
        if not rows:
            raise CollectorError("返回数据为空")
        out = []
        for i, row in enumerate(rows, 1):
            out.append(self._make(
                item_id=str(row["id"]),                  # 稳定 ID，用于跨轮去重
                title=strip_html(row["title"]),
                url=row["url"],
                views=to_int(row.get("heat")),           # 有热度/点击就传，评分会用到
                rank=i,
            ))
        return self._cap(out)                            # 按 max_items 截断
```

然后在 `sources.json` 里把某个源的 `"kind"` 改成 `"my_source"` 即可。

---

## 十四、调试工具与测试

```powershell
# 抓一轮并打印各源状态、等级/类别分布、事件热度榜（同一事件多平台合并）
python tools/cli_fetch.py
python tools/cli_fetch.py --sources baidu_hot,ithome --top 40
python tools/cli_fetch.py --rescore-only      # 不抓取，按当前设置重分类 + 重新聚类评分

# 命令行生成日报 / 三日报
python tools/cli_report.py --kind both --format both --out reports

# 命令行生成视频（仅今日日报/单条事件；默认自动配音 + FFmpeg 合成，--no-render 只导出文稿与画面）
python tools\cli_video.py --kind daily --engine local --local-model piper-xiaoya   # 本地神经语音
python tools\cli_video.py --kind single --top 1 --orientation vertical

# 不联网渲染 头版/资讯流/详情/视频工坊/日报/订阅源/添加弹窗/设置 并截图到 docs/
python tools/ui_snapshots.py

# 单元测试（共 68 个：37 个核心 + 26 个视频工坊 + 5 个打包路径/配置释放；含 13 板块、腾讯/网易热榜解析、31 源配置校验、文稿事实、完整句切分、无省略号要点、网页新闻配图兜底、音色试听缓存、本地模型注册、配音字幕、带图源帧渲染、真实 FFmpeg 合成与降级、安装版/便携模式数据目录）
python -m unittest discover -s tests -v

# 打包（需先 pip install -r requirements-build.txt，并准备 FFmpeg 与 Inno Setup 6）
powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1

# 打包后自检：核对内置配置、FFmpeg、sherpa-onnx、edge-tts（写入 JSON 后退出）
dist\NewsRadar\NewsRadar.exe --self-test build\selftest.json

# 源码 / 打包后通用自测启动：跑真实抓取，等首轮结束后截图退出 / 运行 20 秒后退出
python run.py --screenshot docs/shot.png
python run.py --autoclose 20
python run.py --page sources --no-fetch
```

其他启动参数：`--page front|feed|report|sources`（启动页）、`--no-fetch`（启动不自动抓取）、`--verbose`（调试日志）、`--self-test <json>`（环境自检后退出）。打包分发、数据目录与 GitHub Release 流程详见 [docs/PACKAGING.md](docs/PACKAGING.md)。

![设置弹窗：权重与阈值](docs/screenshot_settings.png)
![设置弹窗：新闻源管理](docs/screenshot_settings_sources.png)
![设置弹窗：视频工坊（大模型 / 配音 / 默认输出）](docs/screenshot_settings_video.png)
![设置弹窗：本地神经语音模型按需下载](docs/screenshot_settings_local_tts.png)

---

## 十五、后续可逐步补全的模块（建议路线）

框架已经把“采集 → 处理 → 存储 → 应用”拆开，下面每一项都可以独立迭代，不需要动其它层：

1. **更多点击/热度数据**：给 `RawArticle` 增加点击数/转发数/评论数字段，或在 `scorer.py` 增加第 6 个信号；自定义源可扩展更多平台（如小红书、bilibili 个人动态等，需登录态时复用 `request_headers` 的 Cookie 机制）。
2. **事件时间线**：在详情弹窗按时间顺序展示同一事件各平台的报道时间线、标题变化与热度爬升曲线。
3. **桌面通知 / 托盘**：在 `MainWindow._on_cycle_finished` 里对新增的 `爆点` 事件弹 `QSystemTrayIcon.showMessage`；可加“关键词订阅”命中即提醒。
4. **个性化**：关注/屏蔽关键词（命中加分或隐藏）、按来源/类别屏蔽、自定义主题与字号。
5. **日报增强**：定时自动生成并归档（如每天 08:00 生成昨日日报）；支持导出 PDF；按用户关注类别生成“我的专属日报”。
6. **Cookie 安全**：接入 Windows 凭据管理器加密保存 Cookie，界面只显示掩码。
7. **分发增强**：v0.5.1 已完成 PyInstaller + Inno Setup 打包与 GitHub Actions 自动 Release；后续可补代码签名（消除 SmartScreen 警告）、应用内检查更新、MSIX / winget 上架与崩溃上报。
8. **视频工坊进阶**：接入数字人口播与更丰富的转场模板；用真实带视频的来源文章实测并打磨 B-roll 插入策略；素材按类别精选与版权筛选（优先可商用/官方图）、BGM 自动时长匹配与淡入淡出、批量生成“每条 TOP N 事件视频”、按类别/地区生成专属早晚报视频、视频号/抖音等平台的人工发布清单（仍由用户手动确认发布）。
9. **界面与打包自动化**：界面侧可补 QTest 级弹窗交互测试；CI 可在打包后增加真实安装/卸载与视频合成冒烟测试，并保留签名构建产物的校验步骤。

10. **稳定性与测试**：采集器可加请求缓存（ETag/Last-Modified）与代理配置；`dedupe.py` 阈值和 `category_keywords.json` 可继续按真实数据打磨；可补采集器解析的离线夹具与界面冒烟测试。

---

## 十六、常见问题

- **某个源显示“异常”**：把鼠标移到右下角「源 x/y 正常」上看原因；常见是网络波动或对方接口改版（可在「设置 → 新闻源」或「订阅源」页先取消勾选该源）。
- **自定义源测试抓取失败**：RSS/网页源检查网址是否可直接访问、是否需要用浏览器能打开；微博热搜不填 Cookie 会尝试移动端公开接口，若仍失败请登录后按弹窗步骤粘贴 Cookie；知乎热榜必须填写有效 Cookie。
- **Cookie 过期了怎么办**：在「订阅源」页删除该自定义源（或重新走一次「＋ 添加订阅 → 平台账号登录 / Cookie」保存同一平台，会更新已有自定义源）。
- **想清空数据重来**：关闭程序后删除 `data/news.db`（以及 `data/news.db-wal` / `-shm`）。
- **改了 `config/*.json` 没生效**：`settings.json` / `sources.json` 在程序启动时读取；在界面里保存则立即生效并重算。
- **日报数据什么时候更新**：进入「日报」页或点「重新生成」时按当前数据库实时统计；也可用 `tools/cli_report.py` 在命令行生成。
- **视频生成提示「未检测到 FFmpeg」**：把 `ffmpeg.exe` 放到 PATH 或 `C:\Users\bingji\.local\bin\`（本机位置），或在「设置 → 视频工坊 → 默认输出设置 → FFmpeg 路径」里点「浏览」指定；不装也能导出文稿、分镜、字幕和 PNG 帧图。
- **视频配音音色不一致 / Edge 失败**：默认「自动」优先用已下载的本地神经语音模型，没有本地模型才用 Edge 在线语音，再失败整片统一回退 Windows 系统语音（全片同一音色）并写入警告；想离线稳定可先在「设置 → 视频工坊 → 本地神经语音模型」下载 Piper 小雅，再把配音固定为「本地神经语音」。
- **本地语音模型怎么下载、占多少空间**：打开「设置 → 视频工坊」，滚到「本地神经语音模型（可选下载）」，点模型行的「下载」即可（Piper 小雅约 13 MB、解压约 20 MB；Kokoro 约 140 MB、解压约 205 MB）。下载由用户自行决定，不下载也不影响其它配音方式；已下载的模型行会显示占用空间与「删除」按钮。选好模型与音色后点面板顶部「试听」即可听一段约 4.6 秒的示例口播（首次加载 Piper 约 8 秒，之后命中缓存秒播；播放中可点「停止」）。下载依赖网络能访问 GitHub Release，程序会自动尝试镜像。
- **为什么有的新闻视频没有配图**：为避免张冠李戴，程序只采用来源文章页里的高质量正文图/分享图，且需通过尺寸、宽高比与广告图过滤；必应图搜回退要求标题高度吻合，宁缺毋滥。找不到合适图片时就用简洁新闻卡片，不会乱配无关图片。配图与短视频版权归原作者，公开发布前请自行确认授权。
- **AI 优化文稿按钮不可用**：需要先在「设置 → 视频工坊」勾选「启用大模型改写」并填好 OpenAI 兼容的 Base URL、API Key、模型名；不启用时内置模板离线可用，也可手动修改所有文案。
- **视频生成中断/失败**：已生成的帧图、文稿、字幕和配音会保留在 `data/videos/日期/` 下对应目录，可在弹窗里点「打开输出文件夹」查看；修正 FFmpeg / 网络后可重新生成。
- **视频工坊会直接发布吗**：不会，只导出本地 MP4 与配套文件，发布由你自己决定；画面固定标注“AI 辅助生成 · 信息以原文为准”。
- **日志在哪**：源码运行在 `data/news_radar.log`（滚动保留约 2MB）；安装版在 `%LOCALAPPDATA%\NewsRadar\data\news_radar.log`；便携版在程序目录 `data\news_radar.log`。
- **安装版和便携版有什么区别、数据存在哪**：安装版按当前用户安装（默认 `%LOCALAPPDATA%\Programs\NewsRadar`），配置/数据库/视频/日志在 `%LOCALAPPDATA%\NewsRadar\`，卸载程序不会删除个人数据；便携版 zip 解压即用，靠同目录的 `portable.flag` 把全部数据写在程序所在目录，删除整个文件夹即可清理。详见 [docs/PACKAGING.md](docs/PACKAGING.md)。
- **安装/启动时 Windows 提示“未知发布者”或 SmartScreen 拦截**：当前安装包未购买商业代码签名证书，请确认文件来自本仓库 Releases，并用 `SHA256SUMS.txt` 核对 SHA-256 后选择「更多信息 → 仍要运行」。
- **打包后缺少本地语音模型**：语音模型体积较大且可选，安装包默认不附带；在「设置 → 视频工坊 → 本地神经语音模型」中按需下载后即可离线合成，未下载时仍可用 Edge 在线语音或 Windows 系统语音。
- **怎么自己打包 / 发布 GitHub Release**：运行 `powershell -ExecutionPolicy Bypass -File tools\build_windows.ps1`，产物在 `dist\release\`；推送 `v*` 标签会触发 `.github/workflows/release.yml` 自动测试、构建并创建 Release，完整步骤见 [docs/PACKAGING.md](docs/PACKAGING.md)。
- **合规提示**：本项目仅用于个人学习与研究，所有数据来自各网站公开接口/RSS；请遵守目标站点的 robots.txt 与服务条款，不要高频请求或用于商业转载；Cookie 仅用于访问你本人已登录的公开页面，请妥善保管。