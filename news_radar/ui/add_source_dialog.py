"""添加订阅源弹窗：① 手动填写网址 / RSS；② 平台账号登录（Cookie 助手）。"""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..custom_sources import (
    COOKIE_HELP_STEPS,
    PRESET_PLATFORMS,
    add_custom_source,
    build_candidate,
    detect_url_kind,
    header_options,
    test_source,
)
from ..models import AUTO_CATEGORY, Category
from .theme import COLORS
from .widgets import StyledComboBox

KIND_CHOICES = [("自动识别（推荐）", "auto"), ("RSS / Atom 订阅", "rss"), ("通用网页抓取", "web_list")]


class AddSourceDialog(QDialog):
    def __init__(self, ctx, parent=None, initial_tab: int = 0):
        super().__init__(parent)
        self.ctx = ctx
        self.added_source_id: str = ""
        self.added_source_name: str = ""
        self.added_created: bool = False
        self._current_preset: dict | None = None

        self.setWindowTitle("添加订阅源 · 热点雷达")
        self.resize(840, 680)
        self.setModal(True)
        self._build()
        self.tabs.setCurrentIndex(max(0, min(1, initial_tab)))
        if initial_tab == 1 and self.platform_list.count():
            self.platform_list.setCurrentRow(0)

    # ================================================================== 界面
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("SettingsTabs")
        self.tabs.addTab(self._build_url_tab(), "① 网址 / RSS")
        self.tabs.addTab(self._build_platform_tab(), "② 平台账号登录 / Cookie")
        root.addWidget(self.tabs, 1)

        bottom = QHBoxLayout()
        note = QLabel("自定义源保存在 config/sources.json；填写 Cookie 时为本机明文保存，仅用于访问你已登录的公开页面。")
        note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
        note.setWordWrap(True)
        bottom.addWidget(note, 1)
        bottom.addSpacing(10)
        cancel = QPushButton("取消")
        cancel.setObjectName("GhostButton")
        cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel.clicked.connect(self.reject)
        bottom.addWidget(cancel)
        self.save_btn = QPushButton("保存并启用")
        self.save_btn.setObjectName("PrimaryButton")
        self.save_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.save_btn.clicked.connect(self._save)
        bottom.addWidget(self.save_btn)
        root.addLayout(bottom)

    # ------------------------------ Tab 1：网址 / RSS
    def _build_url_tab(self) -> QWidget:
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)

        intro = QLabel("填写任意公开的 RSS / Atom 订阅地址，或普通网页地址（自动提取页面中的链接标题作为榜单）。")
        intro.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        intro.setWordWrap(True)
        v.addWidget(intro)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        self.url_name = QLineEdit()
        self.url_name.setPlaceholderText("例如：某站要闻 / 我的 RSS")
        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText("https://example.com/feed.xml")

        self.url_kind = StyledComboBox()
        for label, value in KIND_CHOICES:
            self.url_kind.addItem(label, value)
        self.url_kind.setFixedWidth(200)

        self.url_cat = StyledComboBox()
        self.url_cat.addItem("自动判断（按内容）", AUTO_CATEGORY)
        for cat in Category.values():
            self.url_cat.addItem(cat, cat)
        self.url_cat.setFixedWidth(200)

        self.url_weight = QDoubleSpinBox()
        self.url_weight.setRange(0.0, 1.0)
        self.url_weight.setSingleStep(0.05)
        self.url_weight.setDecimals(2)
        self.url_weight.setValue(0.7)
        self.url_weight.setFixedWidth(110)

        self.url_include = QLineEdit()
        self.url_include.setPlaceholderText("可选：仅保留链接或标题中包含该词的条目，例如 /news/ 或 科技")

        rows = [
            ("名称", self.url_name, "列表与卡片中显示的名称"),
            ("网址", self.url_input, "RSS / Atom 订阅地址，或包含新闻列表的网页地址"),
            ("类型", self.url_kind, "自动识别：抓到 XML 订阅源按 RSS 解析，抓到网页则提取页面链接标题"),
            ("默认类别", self.url_cat, "“自动判断”会按内容关键词分类；这里选择的类别只作为兜底提示"),
            ("来源权重", self.url_weight, "0~1，影响该来源条目的“来源权重”评分信号"),
            ("链接包含", self.url_include, "仅“通用网页抓取”生效，用于过滤导航链接、聚焦你关心的栏目"),
        ]
        for i, (label, widget, tip) in enumerate(rows):
            lab = QLabel(label)
            lab.setStyleSheet(f"color: {COLORS['text_dim']};")
            lab.setFixedWidth(72)
            widget.setToolTip(tip)
            grid.addWidget(lab, i, 0)
            if i == 4:
                wrap = QHBoxLayout()
                wrap.addWidget(widget)
                note = QLabel("0~1，参与“来源权重”评分")
                note.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 11px;")
                wrap.addWidget(note)
                wrap.addStretch(1)
                grid.addLayout(wrap, i, 1)
            else:
                grid.addWidget(widget, i, 1)
        grid.setColumnStretch(1, 1)
        v.addLayout(grid)

        test_row = QHBoxLayout()
        test_row.setSpacing(10)
        self.url_test_btn = QPushButton("测试抓取")
        self.url_test_btn.setObjectName("GhostButton")
        self.url_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.url_test_btn.clicked.connect(self._test_url)
        test_row.addWidget(self.url_test_btn)
        self.url_status = QLabel("建议先测试抓取，确认能拿到条目后再保存。")
        self.url_status.setWordWrap(True)
        self.url_status.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        test_row.addWidget(self.url_status, 1)
        v.addLayout(test_row)

        prev_title = QLabel("抓取预览（前 8 条）")
        prev_title.setObjectName("SectionTitle")
        v.addWidget(prev_title)
        self.url_preview = QPlainTextEdit()
        self.url_preview.setReadOnly(True)
        self.url_preview.setPlaceholderText("点击“测试抓取”后在这里查看抓到的标题和链接")
        self.url_preview.setMinimumHeight(140)
        v.addWidget(self.url_preview, 1)
        return page

    # ------------------------------ Tab 2：平台登录 / Cookie
    def _build_platform_tab(self) -> QWidget:
        page = QWidget()
        h = QHBoxLayout(page)
        h.setContentsMargins(16, 14, 16, 14)
        h.setSpacing(14)

        self.platform_list = QListWidget()
        self.platform_list.setFixedWidth(178)
        for p in PRESET_PLATFORMS:
            item = QListWidgetItem(p["name"])
            item.setData(Qt.ItemDataRole.UserRole, p["key"])
            self.platform_list.addItem(item)
        self.platform_list.currentRowChanged.connect(self._on_platform_changed)
        h.addWidget(self.platform_list)

        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.pf_title = QLabel("选择一个平台")
        self.pf_title.setStyleSheet(f"color: {COLORS['text']}; font-size: 18px; font-weight: 700;")
        title_row.addWidget(self.pf_title)
        self.pf_cookie_chip = QLabel("需要登录 Cookie")
        self.pf_cookie_chip.setStyleSheet(
            "color: #FFB25C; border: 1px solid #8A5220; padding: 2px 9px; border-radius: 8px; "
            "font-size: 11px; font-weight: 700; background: #2A1B0E;"
        )
        title_row.addWidget(self.pf_cookie_chip)
        title_row.addStretch(1)
        self.pf_login_btn = QPushButton("打开登录页 ↗")
        self.pf_login_btn.setObjectName("GhostButton")
        self.pf_login_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pf_login_btn.clicked.connect(self._open_login_page)
        title_row.addWidget(self.pf_login_btn)
        rv.addLayout(title_row)

        self.pf_desc = QLabel("")
        self.pf_desc.setWordWrap(True)
        self.pf_desc.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        rv.addWidget(self.pf_desc)

        help_frame = QFrame()
        help_frame.setObjectName("Panel")
        hv = QVBoxLayout(help_frame)
        hv.setContentsMargins(12, 9, 12, 10)
        hv.setSpacing(4)
        help_title = QLabel("如何获取 Cookie（浏览器登录后复制）")
        help_title.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px; font-weight: 600;")
        hv.addWidget(help_title)
        steps = QLabel("\n".join(COOKIE_HELP_STEPS))
        steps.setWordWrap(True)
        steps.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        hv.addWidget(steps)
        rv.addWidget(help_frame)

        cookie_row = QHBoxLayout()
        cookie_label = QLabel("Cookie")
        cookie_label.setStyleSheet(f"color: {COLORS['text_dim']};")
        cookie_label.setFixedWidth(64)
        cookie_row.addWidget(cookie_label)
        self.cookie_edit = QPlainTextEdit()
        self.cookie_edit.setPlaceholderText("在这里粘贴 Cookie 整行内容，例如：SUB=...; SUBP=...; ZYBID=...")
        self.cookie_edit.setMinimumHeight(84)
        cookie_row.addWidget(self.cookie_edit, 1)
        rv.addLayout(cookie_row)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(8)
        w_label = QLabel("来源权重")
        w_label.setStyleSheet(f"color: {COLORS['text_dim']};")
        opt_row.addWidget(w_label)
        self.pf_weight = QDoubleSpinBox()
        self.pf_weight.setRange(0.0, 1.0)
        self.pf_weight.setSingleStep(0.05)
        self.pf_weight.setDecimals(2)
        self.pf_weight.setValue(0.8)
        self.pf_weight.setFixedWidth(100)
        opt_row.addWidget(self.pf_weight)
        opt_row.addSpacing(8)
        self.pf_test_btn = QPushButton("测试抓取")
        self.pf_test_btn.setObjectName("GhostButton")
        self.pf_test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pf_test_btn.clicked.connect(self._test_platform)
        opt_row.addWidget(self.pf_test_btn)
        self.pf_status = QLabel("")
        self.pf_status.setWordWrap(True)
        self.pf_status.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        opt_row.addWidget(self.pf_status, 1)
        rv.addLayout(opt_row)

        self.pf_preview = QPlainTextEdit()
        self.pf_preview.setReadOnly(True)
        self.pf_preview.setPlaceholderText("测试成功后会在这里显示抓到的前几条榜单")
        self.pf_preview.setMinimumHeight(86)
        rv.addWidget(self.pf_preview, 1)

        h.addWidget(right, 1)
        return page

    # ================================================================== 平台页逻辑
    def _on_platform_changed(self, row: int) -> None:
        if row < 0 or row >= len(PRESET_PLATFORMS):
            self._current_preset = None
            return
        p = PRESET_PLATFORMS[row]
        self._current_preset = p
        existing = next(
            (s for s in self.ctx.sources.sources if s.custom and s.kind == p["kind"]), None
        )
        suffix = "（已添加 · 保存将更新）" if existing else ""
        self.pf_title.setText(f"{p['name']}{suffix}")
        self.pf_desc.setText(p["desc"])
        self.pf_cookie_chip.setVisible(bool(p.get("needs_cookie")))
        self.cookie_edit.setPlainText(str((existing.options or {}).get("cookie", "")) if existing else "")
        self.pf_weight.setValue(existing.weight if existing else float(p.get("weight", 0.8)))
        self.pf_status.setStyleSheet(f"color: {COLORS['text_faint']}; font-size: 12px;")
        self.pf_status.setText("请先登录并粘贴 Cookie，然后点击“测试抓取”。" if p.get("needs_cookie") else "")
        self.pf_preview.clear()

    def _open_login_page(self) -> None:
        if self._current_preset:
            QDesktopServices.openUrl(QUrl(self._current_preset["login_url"]))

    def _preset_candidate(self, max_items: int = 8):
        p = self._current_preset
        if p is None:
            return None, p, False
        opts = header_options(cookie=self.cookie_edit.toPlainText())
        cand = build_candidate(
            name=p["name"], kind=p["kind"], url=p["url"], category=p.get("category", AUTO_CATEGORY),
            weight=float(self.pf_weight.value()), options=opts,
        )
        return cand, p, True

    def _test_platform(self) -> None:
        cand, p, ok = self._preset_candidate()
        if not ok:
            return
        self.pf_status.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        self.pf_status.setText("正在测试抓取，请稍候…")
        self.pf_status.repaint()
        success, message, items = test_source(cand, self.ctx.http, max_items=8)
        color = "#6FCF9E" if success else COLORS["orange"]
        self.pf_status.setStyleSheet(f"color: {color}; font-size: 12px;")
        self.pf_status.setText(message)
        self.pf_preview.setPlainText(_preview_text(items))

    def _save_platform(self) -> bool:
        cand, p, ok = self._preset_candidate()
        if not ok:
            return False
        cookie = self.cookie_edit.toPlainText().strip()
        if p.get("needs_cookie") and p["key"] == "zhihu_hot" and not cookie:
            QMessageBox.warning(self, "需要 Cookie", "知乎热榜接口必须登录后才能访问，请先登录知乎并粘贴 Cookie。")
            return False
        try:
            src, created = add_custom_source(
                self.ctx.sources,
                name=p["name"],
                kind=p["kind"],
                url=p["url"],
                category=p.get("category", AUTO_CATEGORY),
                weight=float(self.pf_weight.value()),
                options=header_options(cookie=cookie),
                enabled=True,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return False
        self.added_source_id = src.id
        self.added_source_name = src.name
        self.added_created = created
        self.accept()
        return True

    # ================================================================== 网址页逻辑
    def _url_fields_ok(self) -> bool:
        if not self.url_input.text().strip():
            QMessageBox.warning(self, "缺少网址", "请填写要订阅的网址（以 http:// 或 https:// 开头）。")
            return False
        if not self.url_name.text().strip():
            # 未填名称时用域名兜底
            host = self.url_input.text().strip().split("//", 1)[-1].split("/", 1)[0]
            self.url_name.setText(host or "自定义订阅")
        return True

    def _resolve_url_candidate(self, for_save: bool = False):
        from ..custom_sources import _URL_RE

        url = self.url_input.text().strip()
        if not _URL_RE.match(url):
            if for_save:
                QMessageBox.warning(self, "网址无效", "网址需要以 http:// 或 https:// 开头。")
            return None, ""
        kind = str(self.url_kind.currentData() or "auto")
        note = ""
        opts = header_options(include=self.url_include.text())
        if kind == "auto":
            try:
                kind, note = detect_url_kind(url, self.ctx.http, options=opts)
            except Exception as exc:  # noqa: BLE001
                if for_save:
                    QMessageBox.warning(self, "无法访问该网址", f"识别网址类型失败：{exc}")
                return None, f"识别失败：{exc}"
        if kind != "web_list":
            opts.pop("include", None)
        cand = build_candidate(
            name=self.url_name.text().strip() or "自定义订阅",
            kind=kind,
            url=url,
            category=str(self.url_cat.currentData() or AUTO_CATEGORY),
            weight=float(self.url_weight.value()),
            options=opts,
        )
        return cand, note

    def _test_url(self) -> None:
        self.url_status.setStyleSheet(f"color: {COLORS['text_dim']}; font-size: 12px;")
        self.url_status.setText("正在识别并测试抓取，请稍候…")
        self.url_status.repaint()
        cand, note = self._resolve_url_candidate(for_save=False)
        if cand is None:
            self.url_status.setStyleSheet(f"color: {COLORS['orange']}; font-size: 12px;")
            self.url_status.setText(note or "请先填写合法的网址")
            return
        success, message, items = test_source(cand, self.ctx.http, max_items=8)
        color = "#6FCF9E" if success else COLORS["orange"]
        self.url_status.setStyleSheet(f"color: {color}; font-size: 12px;")
        kind_label = "RSS 订阅" if cand.kind == "rss" else "通用网页"
        prefix = f"{note}（{kind_label}） · " if note else f"当前类型：{kind_label} · "
        self.url_status.setText(prefix + message)
        self.url_preview.setPlainText(_preview_text(items))

    def _save_url(self) -> bool:
        if not self._url_fields_ok():
            return False
        cand, note = self._resolve_url_candidate(for_save=True)
        if cand is None:
            return False
        try:
            src, created = add_custom_source(
                self.ctx.sources,
                name=cand.name,
                kind=cand.kind,
                url=cand.url,
                category=cand.category,
                weight=cand.weight,
                options=cand.options,
                enabled=True,
            )
        except Exception as exc:  # noqa: BLE001
            QMessageBox.warning(self, "保存失败", str(exc))
            return False
        self.added_source_id = src.id
        self.added_source_name = src.name
        self.added_created = created
        self.accept()
        return True

    # ================================================================== 保存总入口
    def _save(self) -> None:
        if self.tabs.currentIndex() == 0:
            self._save_url()
        else:
            self._save_platform()


def _preview_text(items) -> str:
    if not items:
        return ""
    lines = []
    for i, it in enumerate(items[:8], 1):
        lines.append(f"{i}. {it.title[:72]}")
        if it.url:
            lines.append(f"    {it.url}")
    return "\n".join(lines)