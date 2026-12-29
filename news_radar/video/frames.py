"""分镜画面渲染 v2：更简洁的新闻卡片 + 原文配图融合（Qt QPainter 离屏绘制）。

设计原则：
- 每屏只讲一件事：封面（大标题 + 一张主图/关键数字）、要点页（标题 + 2~3 条短句 + 一张配图）、
  数据页（大分数 + 平台矩阵）、结尾页（品牌收束）。
- 不再把整段口播字幕铺在画面上，不再每屏重复平台列表/热度指标；
- 有原文配图时作为主视觉融入画面并标注“图源：…”，没有配图时保持干净的纯色卡片。
"""
from __future__ import annotations

import html
import os
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QTextDocument,
)

from .models import ORIENTATION_SIZES, VideoScene

TEXT = "#F4F7FF"
DIM = "#B7C3D9"
FAINT = "#73829D"
GOLD = "#E8C27A"
ACCENT = "#4D8DFF"
BG_DARK = "#070B16"
BG_MID = "#0C1425"
BG_END = "#111C33"

CATEGORY_FALLBACK = {
    "经济金融": "#F0C36B",
    "社会民生": "#5FD9BD",
    "时事政策": "#84B4FF",
    "科技": "#B79CFF",
    "体育": "#8CE27A",
    "娱乐": "#FF8FC7",
    "文化教育": "#F5A65B",
    "健康医疗": "#6ED6E8",
    "汽车出行": "#C2D45E",
    "房产家居": "#D9A88C",
    "国际": "#7FD1FF",
    "军事": "#E08E8E",
    "其他": "#A7B0C2",
}
LEVEL_COLORS = {"爆点": "#FF5A5A", "热点": "#FF9A3C", "关注": "#4D8DFF", "普通": "#9AA7BE"}

FONT_CANDIDATES = ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei", "Noto Sans CJK SC", "PingFang SC")
DISCLAIMER = "AI 辅助生成 · 信息以原文为准"


def _hex_rgba(hex_color: str, alpha: int = 255) -> QColor:
    c = QColor(hex_color)
    if not c.isValid():
        c = QColor("#A7B0C2")
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def _weight_enum(weight: int):
    w = int(weight)
    if w >= 900:
        return QFont.Weight.Black
    if w >= 800:
        return QFont.Weight.ExtraBold
    if w >= 700:
        return QFont.Weight.Bold
    if w >= 600:
        return QFont.Weight.DemiBold
    if w >= 500:
        return QFont.Weight.Medium
    return QFont.Weight.Normal


class FrameRenderer:
    """把一个 VideoScene 渲染为 PNG 画面（竖屏 1080×1920 / 横屏 1920×1080）。"""

    def __init__(self, orientation: str = "vertical", width: int | None = None, height: int | None = None):
        self.orientation = orientation if orientation in ORIENTATION_SIZES else "vertical"
        w, h = ORIENTATION_SIZES[self.orientation]
        self.width = int(width or w)
        self.height = int(height or h)
        self.horizontal = self.orientation == "horizontal"
        self._family: str | None = None
        self._img_cache: dict[str, QImage | None] = {}

    # ------------------------------------------------------------------ 基础属性
    @property
    def family(self) -> str:
        if self._family is None:
            fams = set(QFontDatabase.families())
            if not any(f in fams for f in FONT_CANDIDATES):
                # 离屏 / 无桌面环境（QT_QPA_PLATFORM=offscreen）下 Qt 不会自动加载系统字体，
                # 需要手动注册字体文件，否则中文全部渲染成方框。
                candidates = [
                    r"C:\Windows\Fonts\msyh.ttc",
                    r"C:\Windows\Fonts\msyhbd.ttc",
                    r"C:\Windows\Fonts\simhei.ttf",
                    r"C:\Windows\Fonts\Deng.ttf",
                    r"C:\Windows\Fonts\simsun.ttc",
                    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
                    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                    "/System/Library/Fonts/PingFang.ttc",
                ]
                for path in candidates:
                    if os.path.exists(path):
                        QFontDatabase.addApplicationFont(path)
                fams = set(QFontDatabase.families())
            self._family = next((f for f in FONT_CANDIDATES if f in fams), FONT_CANDIDATES[0])
        return self._family

    def _font(self, px: float, weight: int = 600, letter_spacing: float = 0.0) -> QFont:
        f = QFont(self.family)
        f.setPixelSize(max(8, int(round(px))))
        f.setWeight(_weight_enum(weight))
        if letter_spacing:
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, float(letter_spacing))
        return f

    def _accent(self, scene: VideoScene) -> str:
        return CATEGORY_FALLBACK.get(scene.category, "#7FD1FF")

    def _level_color(self, scene: VideoScene) -> str:
        return LEVEL_COLORS.get(scene.level, "#9AA7BE")

    # ------------------------------------------------------------------ 文本工具
    def _make_doc(self, text: str, px: int, color: str, weight: int, line_height: float,
                  align: str = "left", width: float = 100.0) -> QTextDocument:
        doc = QTextDocument()
        doc.setDocumentMargin(0)
        doc.setDefaultFont(QFont(self.family))
        body = html.escape(str(text or "")).replace("\n", "<br/>")
        lh = int(round(px * line_height))
        doc.setHtml(
            f'<div align="{align}" style="font-family:\'{self.family}\'; font-size:{px}px; '
            f'font-weight:{int(weight)}; color:{color}; line-height:{lh}px;">{body}</div>'
        )
        doc.setTextWidth(float(width))
        return doc

    def _fitted_doc(self, text: str, width: float, height: float, start_px: int, min_px: int,
                    color: str, weight: int, line_height: float, align: str = "left") -> tuple[QTextDocument, int, float]:
        px = int(start_px)
        min_px = int(min_px)
        doc = self._make_doc(text, px, color, weight, line_height, align, width)
        h = doc.size().height()
        while h > height and px > min_px:
            px = max(min_px, px - 2)
            doc = self._make_doc(text, px, color, weight, line_height, align, width)
            h = doc.size().height()
        return doc, px, h

    def _draw_text(self, p: QPainter, rect: QRectF, text: str, px: int, color: str, weight: int = 600,
                   min_px: int = 18, line_height: float = 1.28, align: str = "left",
                   valign: str = "top") -> float:
        if not text:
            return 0.0
        doc, used_px, h = self._fitted_doc(text, rect.width(), rect.height(), px, min_px, color, weight,
                                           line_height, align)
        y = rect.y()
        if valign == "middle":
            y += max(0.0, (rect.height() - min(h, rect.height())) / 2.0)
        elif valign == "bottom":
            y += max(0.0, rect.height() - min(h, rect.height()))
        p.save()
        p.translate(rect.x(), y)
        shown_h = min(h, rect.height())
        doc.drawContents(p, QRectF(0, 0, rect.width(), shown_h + 2))
        p.restore()
        return min(h, rect.height())

    def _draw_line(self, p: QPainter, rect: QRectF, text: str, px: int, color: str, weight: int = 600,
                   align: str = "left", letter_spacing: float = 0.0) -> None:
        if not text:
            return
        f = self._font(px, weight, letter_spacing)
        fm = QFontMetricsF(f)
        elided = fm.elidedText(str(text), Qt.TextElideMode.ElideRight, rect.width())
        p.setFont(f)
        p.setPen(_hex_rgba(color))
        flags = Qt.AlignmentFlag.AlignVCenter | (
            Qt.AlignmentFlag.AlignRight if align == "right" else
            Qt.AlignmentFlag.AlignHCenter if align == "center" else Qt.AlignmentFlag.AlignLeft
        )
        p.drawText(rect, int(flags), elided)

    # ------------------------------------------------------------------ 背景与装饰
    def _draw_bg(self, p: QPainter, accent: str) -> None:
        w, h = self.width, self.height
        g = QLinearGradient(0, 0, w * 0.3, h)
        g.setColorAt(0.0, QColor(BG_DARK))
        g.setColorAt(0.55, QColor(BG_MID))
        g.setColorAt(1.0, QColor(BG_END))
        p.fillRect(0, 0, w, h, QBrush(g))
        # 克制的顶部单侧光晕（替代原先的网格 + 同心圆 + 多处光斑）
        cx, cy, radius = (w * 0.92, -h * 0.04, w * 0.72) if not self.horizontal else (w * 0.86, -h * 0.15, w * 0.55)
        rg = QRadialGradient(QPointF(cx, cy), radius)
        rg.setColorAt(0.0, _hex_rgba(accent, 66))
        rg.setColorAt(0.5, _hex_rgba(accent, 16))
        rg.setColorAt(1.0, _hex_rgba(accent, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(rg))
        p.drawEllipse(QPointF(cx, cy), radius, radius)
        # 顶部细色条
        top = QLinearGradient(0, 0, w, 0)
        top.setColorAt(0.0, _hex_rgba(accent, 255))
        top.setColorAt(0.65, _hex_rgba("#7C5CFF", 190))
        top.setColorAt(1.0, _hex_rgba(GOLD, 200))
        p.fillRect(0, 0, w, 6, QBrush(top))

    def _draw_icon(self, p: QPainter, x: float, y: float, size: float) -> None:
        g = QLinearGradient(x, y, x + size, y + size)
        g.setColorAt(0.0, QColor("#2F6BFF"))
        g.setColorAt(1.0, QColor("#7C5CFF"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(x, y, size, size), size * 0.28, size * 0.28)
        p.setFont(self._font(size * 0.52, 900))
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(x, y, size, size), int(Qt.AlignmentFlag.AlignCenter), "雷")

    def _header_metrics(self) -> tuple[float, float, float, float, float]:
        if self.horizontal:
            return 80.0, 38.0, 46.0, 110.0, 0.0
        return 64.0, 58.0, 56.0, 140.0, 0.0

    def _draw_header(self, p: QPainter, scene: VideoScene, index: int, total: int, on_image: bool = False) -> None:
        m, iy, size, line_y, _ = self._header_metrics()
        if self.horizontal:
            title_px, sub_px, page_px = 25, 13, 21
            x_text = m + size + 14
            title_rect = QRectF(x_text, iy - 5, 300, title_px * 1.4)
            sub_rect = QRectF(x_text, iy + 29, 380, sub_px * 1.5)
            page_rect = QRectF(self.width - m - 180, iy + 6, 180, page_px * 1.4)
        else:
            title_px, sub_px, page_px = 30, 14, 23
            x_text = m + size + 16
            title_rect = QRectF(x_text, iy - 4, 300, title_px * 1.4)
            sub_rect = QRectF(x_text, iy + 33, 380, sub_px * 1.5)
            page_rect = QRectF(self.width - m - 180, iy + 10, 180, page_px * 1.4)
        self._draw_icon(p, m, iy, size)
        self._draw_line(p, title_rect, "热点雷达", title_px, TEXT, 800, letter_spacing=1)
        self._draw_line(p, sub_rect, "NEWS RADAR", sub_px, FAINT if not on_image else "#A9B5C9", 600, letter_spacing=1.6)
        self._draw_line(p, page_rect, f"{index + 1:02d} / {total:02d}", page_px, DIM, 700, align="right")
        p.setPen(QPen(QColor(255, 255, 255, 34 if on_image else 26), 1))
        p.drawLine(QPointF(m, line_y), QPointF(self.width - m, line_y))

    def _draw_footer(self, p: QPainter) -> None:
        m = 80.0 if self.horizontal else 64.0
        line_y, text_y, px = (1000.0, 1022.0, 20) if self.horizontal else (1794.0, 1816.0, 22)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.drawLine(QPointF(m, line_y), QPointF(self.width - m, line_y))
        self._draw_line(p, QRectF(m, text_y, self.width - 2 * m - 240, px * 1.5),
                        DISCLAIMER, px, FAINT, 500)
        self._draw_line(p, QRectF(self.width - m - 280, text_y, 280, px * 1.5),
                        "NewsRadar · 视频工坊", px, FAINT, 500, align="right")

    # ------------------------------------------------------------------ 小部件
    def _chip_width(self, text: str, px: int, pad_x: float, weight: int = 700) -> float:
        return QFontMetricsF(self._font(px, weight)).horizontalAdvance(str(text)) + pad_x * 2

    def _draw_chip(self, p: QPainter, x: float, y: float, text: str, fg: str, bg: str | None = None,
                   border: str | None = None, px: int = 24, pad_x: float = 16, pad_y: float = 8,
                   weight: int = 700, radius: float = 12, bg_alpha: int = 215) -> float:
        f = self._font(px, weight)
        w = QFontMetricsF(f).horizontalAdvance(str(text)) + pad_x * 2
        h = px + pad_y * 2
        rect = QRectF(x, y, w, h)
        p.setPen(QPen(_hex_rgba(border, 210) if border else _hex_rgba(fg, 100), 1.5))
        p.setBrush(_hex_rgba(bg, bg_alpha) if bg else _hex_rgba(fg, 36))
        p.drawRoundedRect(rect, radius, radius)
        p.setFont(f)
        p.setPen(_hex_rgba(fg, 255))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), str(text))
        return w

    def _draw_chips(self, p: QPainter, x: float, y: float, max_width: float, items: list[str],
                    fg: str, bg: str | None = None, border: str | None = None, px: int = 24,
                    pad_x: float = 15, pad_y: float = 8, max_rows: int = 3, gap: float = 10,
                    row_gap: float = 10, bg_alpha: int = 215) -> float:
        cx, cy = x, y
        rows = 1
        row_h = px + pad_y * 2
        f = self._font(px, 700)
        for raw in (items or []):
            text = str(raw or "").strip()
            if not text:
                continue
            if len(text) > 16:
                text = text[:15] + "…"
            w = self._chip_width(text, px, pad_x, 700)
            if w > max_width:
                text = QFontMetricsF(f).elidedText(text, Qt.TextElideMode.ElideRight, max_width - pad_x * 2)
                w = self._chip_width(text, px, pad_x, 700)
            if cx > x and cx + w > x + max_width:
                rows += 1
                if rows > max_rows:
                    break
                cx = x
                cy += row_h + row_gap
            self._draw_chip(p, cx, cy, text, fg, bg, border, px, pad_x, pad_y, 700, 11, bg_alpha)
            cx += w + gap
        return cy + row_h

    def _draw_heading(self, p: QPainter, x: float, y: float, text: str, accent: str, px: int = 28,
                      max_width: float = 880.0) -> None:
        """小标题：前置一条短色条，替代以前的独立标题栏与说明文字。"""
        if not text:
            return
        bar_h = px * 1.02
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_hex_rgba(accent, 255))
        p.drawRoundedRect(QRectF(x, y + 4, 6, bar_h), 3, 3)
        self._draw_line(p, QRectF(x + 20, y, max_width - 20, px * 1.45), text, px, accent, 700, letter_spacing=0.6)

    # ------------------------------------------------------------------ 图片工具
    def _load_image(self, path: str) -> QImage | None:
        if not path:
            return None
        key = str(path)
        if key in self._img_cache:
            return self._img_cache[key]
        img = QImage(key)
        if img.isNull():
            img = None
        self._img_cache[key] = img
        return img

    def _draw_image_fill(self, p: QPainter, img: QImage, rect: QRectF, radius: float = 0.0) -> bool:
        if img is None or img.isNull() or rect.width() <= 2 or rect.height() <= 2:
            return False
        iw, ih = img.width(), img.height()
        src_ratio = iw / max(1, ih)
        dst_ratio = rect.width() / max(1.0, rect.height())
        if src_ratio > dst_ratio:
            cw = int(ih * dst_ratio)
            ch = ih
            cx = (iw - cw) // 2
            cy = 0
        else:
            cw = iw
            ch = int(iw / dst_ratio)
            cx = 0
            cy = max(0, (ih - ch) // 2)
        src = QRectF(cx, cy, max(1, cw), max(1, ch))
        p.save()
        if radius > 0:
            path = QPainterPath()
            path.addRoundedRect(rect, radius, radius)
            p.setClipPath(path)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        p.drawImage(rect, img, src)
        p.restore()
        return True

    def _gradient_rect(self, p: QPainter, rect: QRectF, vertical: bool,
                       stops: list[tuple[float, QColor]]) -> None:
        g = QLinearGradient(rect.topLeft(), rect.bottomLeft()) if vertical else QLinearGradient(rect.topLeft(), rect.topRight())
        for pos, color in stops:
            g.setColorAt(float(pos), color)
        p.fillRect(rect, QBrush(g))

    def _draw_credit(self, p: QPainter, scene: VideoScene, x: float, y_right: float, y: float,
                     max_width: float = 420.0) -> None:
        credit = str(scene.media_credit or "").strip()
        if not credit:
            return
        label = f"图源：{credit}"
        px = 18
        f = self._font(px, 500)
        max_w = max_width - 24
        label = QFontMetricsF(f).elidedText(label, Qt.TextElideMode.ElideRight, max_w)
        w = QFontMetricsF(f).horizontalAdvance(label) + 24
        rect = QRectF(x - w, y, w, px + 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(4, 8, 16, 168))
        p.drawRoundedRect(rect, 8, 8)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 205))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)

    # ------------------------------------------------------------------ 要点列表（无卡片、无编号圆圈）
    def _layout_bullets(self, bullets: list[str], width: float, start_px: int = 40, min_px: int = 27,
                        gap: float = 26.0, max_height: float = 10000.0) -> tuple[list[str], int, list[float]]:
        items = [str(b).strip() for b in (bullets or []) if str(b).strip()][:3]
        if not items:
            return [], int(start_px), []
        text_w = width - 30
        px = int(start_px)
        heights: list[float] = []
        while True:
            heights = []
            for b in items:
                doc = self._make_doc(b, px, "#E8EEF9", 500, 1.32, "left", text_w)
                heights.append(doc.size().height())
            if sum(heights) + gap * (len(items) - 1) <= max_height or px <= min_px:
                break
            px -= 2
        return items, px, heights

    def _draw_clean_bullets(self, p: QPainter, rect: QRectF, bullets: list[str], accent: str,
                            start_px: int = 40, min_px: int = 27, gap: float = 26.0) -> float:
        """在给定区域内就近排版：先按区域高度自动缩字号（不截断），再把文字放进矩形。"""
        items = [str(b).strip() for b in (bullets or []) if str(b).strip()][:3]
        if not items:
            return 0.0
        text_w = rect.width() - 30
        px = int(start_px)
        heights: list[float] = []
        while True:
            heights = []
            for b in items:
                doc = self._make_doc(b, px, "#E8EEF9", 500, 1.32, "left", text_w)
                heights.append(doc.size().height())
            if sum(heights) + gap * (len(items) - 1) <= rect.height() or px <= min_px:
                break
            px -= 2
        y = rect.y()
        p.setPen(Qt.PenStyle.NoPen)
        for i, (b, h) in enumerate(zip(items, heights)):
            bar_h = max(24.0, min(h - 8, px * 1.15))
            p.setBrush(_hex_rgba(accent, 235 if i == 0 else 150))
            p.drawRoundedRect(QRectF(rect.x(), y + 7, 5, bar_h - 10), 2.5, 2.5)
            self._draw_text(p, QRectF(rect.x() + 30, y, text_w, h + 2), b, px, "#E8EEF9", 500,
                            min_px=min_px, line_height=1.32)
            y += h + gap
        return y

    # ------------------------------------------------------------------ 底部关键指标条
    def _draw_stat_strip(self, p: QPainter, scene: VideoScene, x: float, y: float, width: float,
                         px: int = 28) -> None:
        accent = self._accent(scene)
        score_s = f"{float(scene.score or 0):.1f}"
        pc = int(scene.platform_total or len(scene.platforms) or 0)
        parts: list[tuple[str, str]] = []
        if scene.score:
            parts.append((score_s, "综合热度"))
        if pc >= 1:
            parts.append((str(pc), "个平台关注"))
        if not parts:
            return
        gap = 26
        widths = []
        for value, label in parts:
            wv = QFontMetricsF(self._font(px * 1.9, 800)).horizontalAdvance(value)
            wl = QFontMetricsF(self._font(px * 0.72, 500)).horizontalAdvance(label)
            widths.append(max(wv, wl))
        total_w = sum(widths) + gap * (len(parts) - 1)
        cx = x + max(0.0, (width - total_w) / 2.0) if self.horizontal else x
        for i, ((value, label), w) in enumerate(zip(parts, widths)):
            self._draw_line(p, QRectF(cx, y, w + 8, px * 2.2), value, int(px * 1.9),
                            accent if i == 0 else TEXT, 800)
            self._draw_line(p, QRectF(cx, y + px * 2.1, w + 8, px), label, int(px * 0.72), FAINT, 500)
            cx += w + gap
            if i < len(parts) - 1:
                p.setPen(QPen(QColor(255, 255, 255, 30), 1))
                p.drawLine(QPointF(cx - gap / 2, y + 6), QPointF(cx - gap / 2, y + px * 2.8))

    # ================================================================== 场景类型（竖屏）
    def _v_cover(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 64.0
        cw = w - 2 * m
        img = self._load_image(scene.media_path)
        if img is not None:
            self._draw_image_fill(p, img, QRectF(0, 0, w, h))
            # 顶/底暗角，保证文字与图片都清晰
            self._gradient_rect(p, QRectF(0, 0, w, h), True, [
                (0.0, QColor(4, 9, 20, 214)), (0.22, QColor(4, 9, 20, 96)),
                (0.48, QColor(4, 9, 20, 52)), (0.66, QColor(4, 9, 20, 168)),
                (0.86, QColor(4, 9, 20, 246)), (1.0, QColor(4, 9, 20, 252)),
            ])
            self._draw_header(p, scene, index, total, on_image=True)
        else:
            self._draw_bg(p, accent)
            self._draw_header(p, scene, index, total)

        # 分类 / 等级标签
        y = 228.0
        cx = m
        if scene.category:
            cx += self._draw_chip(p, cx, y, scene.category, accent, "#0B1526", accent, px=25, pad_x=17, pad_y=9, bg_alpha=200) + 12
        if scene.level:
            lc = self._level_color(scene)
            cx += self._draw_chip(p, cx, y, scene.level, lc, "#0B1526", lc, px=25, pad_x=17, pad_y=9, bg_alpha=200) + 12

        daily = not scene.category  # 日报封面的 category 为空
        if daily:
            self._draw_heading(p, m, 318, "热点雷达 · 今日视频", accent, 28, cw)
            th = self._draw_text(p, QRectF(m, 372, cw, 250), scene.title, 92, TEXT, 900, min_px=58,
                                 line_height=1.15, valign="middle")
            panel_top = max(640.0, 372 + th + 58)
            panel_h = min(650.0, 1650.0 - panel_top)
            panel = QRectF(m, panel_top, cw, panel_h)
            p.setPen(QPen(QColor(255, 255, 255, 28), 1.5))
            p.setBrush(QColor(8, 14, 26, 178))
            p.drawRoundedRect(panel, 26, 26)
            self._draw_line(p, QRectF(panel.x() + 32, panel.y() + 24, 300, 42), "本期看点", 27, accent, 700, letter_spacing=1.2)
            items = [str(b).strip() for b in (scene.bullets or []) if str(b).strip()][:4]
            if items:
                row_top = panel.y() + 84
                row_h = (panel.height() - 108) / len(items)
                for i, item in enumerate(items):
                    ry = row_top + i * row_h
                    if i > 0:
                        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
                        p.drawLine(QPointF(panel.x() + 32, ry), QPointF(panel.right() - 32, ry))
                    self._draw_line(p, QRectF(panel.x() + 32, ry + 16, 64, row_h - 28), f"{i + 1:02d}", 34, accent, 800)
                    self._draw_text(p, QRectF(panel.x() + 106, ry + 14, panel.width() - 140, row_h - 24),
                                    item, 38, TEXT, 600, min_px=27, line_height=1.25, valign="middle")
            foot_y = panel.bottom() + 34
            self._draw_line(p, QRectF(m, foot_y, cw, 40), scene.footnote, 25, DIM, 500)
        else:
            self._draw_heading(p, m, 318, scene.heading or "热点雷达 · 单条速览", accent, 28, cw)
            th = self._draw_text(p, QRectF(m, 374, cw, 350), scene.title, 98, TEXT, 900, min_px=60,
                                 line_height=1.16, valign="top")
            y2 = 374 + th + 36
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_hex_rgba(accent, 255))
            p.drawRoundedRect(QRectF(m, y2, 76, 6), 3, 3)
            y2 += 34
            takeaway = next((str(b).strip() for b in (scene.bullets or []) if str(b).strip()), "")
            if takeaway:
                self._draw_text(p, QRectF(m, y2, cw, 140), takeaway, 39, "#E7EEFB", 500, min_px=28,
                                line_height=1.34, valign="top")
            # 底部关键指标
            self._draw_stat_strip(p, scene, m, 1548, cw, px=30)
            self._draw_line(p, QRectF(m, 1714, cw, 38), scene.footnote, 23, FAINT, 500)

        # 图源标注（在底部渐变上）
        if img is not None:
            self._draw_credit(p, scene, w - m, w - m, 1468.0, max_width=460.0)

    def _v_point(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 64.0
        cw = w - 2 * m
        img = self._load_image(scene.media_path)
        self._draw_bg(p, accent)
        has_img = False
        if img is not None:
            band = QRectF(0, 140, w, 640)
            if self._draw_image_fill(p, img, band, radius=0):
                # 底部向背景色渐隐，避免生硬切边
                self._gradient_rect(p, QRectF(0, 560, w, 220), True, [
                    (0.0, QColor(12, 20, 37, 0)), (0.65, QColor(11, 19, 36, 196)), (1.0, QColor(11, 20, 37, 255)),
                ])
                has_img = True
        self._draw_header(p, scene, index, total, on_image=has_img)
        # 标题字号：如果略缩小就能单行放下，就优先单行，避免最后一行只剩一两个字的“孤字”
        title_px = 66
        title_text = str(scene.title or "")
        if title_text:
            for cand in range(62, 45, -2):
                if QFontMetricsF(self._font(cand, 800)).horizontalAdvance(title_text) <= cw * 0.98:
                    title_px = cand
                    break
        if has_img:
            self._draw_credit(p, scene, w - m, w - m, 716.0, max_width=440.0)
            y = 808.0
        else:
            # 无配图时整块内容在版心内垂直居中，避免下半屏大片留白
            _, _, t_h = self._fitted_doc(scene.title, cw, 270, title_px, 44, TEXT, 800, 1.22)
            _, _, b_hs = self._layout_bullets(scene.bullets, cw, start_px=41, min_px=28, gap=26.0)
            bullets_h = (sum(b_hs) + 26.0 * (len(b_hs) - 1)) if b_hs else 0.0
            total_h = 58.0 + t_h + ((38.0 + bullets_h) if bullets_h else 0.0)
            y = 214.0 + max(0.0, (1570.0 - 214.0 - total_h) * 0.42)
        head = scene.heading or scene.category
        self._draw_heading(p, m, y, head, accent, 28, cw)
        y += 58
        th = self._draw_text(p, QRectF(m, y, cw, 270), scene.title, title_px, TEXT, 800, min_px=44,
                             line_height=1.22, valign="top")
        y += th + 38
        bottom = 1570.0
        if scene.bullets:
            self._draw_clean_bullets(p, QRectF(m, y, cw, max(140.0, bottom - y)), scene.bullets, accent,
                                     start_px=41, min_px=28)
        # 底部信息条：只出现一次（分数 + 平台数）
        p.setPen(QPen(QColor(255, 255, 255, 24), 1))
        p.drawLine(QPointF(m, 1636), QPointF(w - m, 1636))
        score_s = f"{float(scene.score or 0):.1f}"
        pc = int(scene.platform_total or len(scene.platforms) or 0)
        bits = []
        if scene.score:
            bits.append(f"综合热度 {score_s}")
        if pc:
            bits.append(f"{pc} 个平台关注")
        if scene.category:
            bits.append(scene.category)
        if bits:
            self._draw_line(p, QRectF(m, 1654, cw, 44), "  ·  ".join(bits), 27, DIM, 600)

    def _v_data(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 64.0
        cw = w - 2 * m
        self._draw_bg(p, accent)
        self._draw_header(p, scene, index, total)
        self._draw_heading(p, m, 206, scene.heading or "热度数据", accent, 28, cw)
        self._draw_text(p, QRectF(m, 262, cw, 120), scene.title or "全网热度一览", 64, TEXT, 800,
                        min_px=44, line_height=1.2)
        # 大分数
        score = max(0.0, min(100.0, float(scene.score or 0.0)))
        lc = self._level_color(scene)
        score_s = f"{score:.1f}"
        self._draw_text(p, QRectF(m, 430, cw * 0.72, 250), score_s, 190, lc, 900, min_px=130, line_height=1.0)
        sf = self._font(190, 900)
        sw = QFontMetricsF(sf).horizontalAdvance(score_s)
        x_after = m + min(cw * 0.72, sw + 24)
        self._draw_line(p, QRectF(x_after, 590, 160, 44), "/ 100", 34, FAINT, 600)
        if scene.level:
            self._draw_chip(p, x_after, 470, scene.level, lc, "#0B1526", lc, px=26, pad_x=16, pad_y=8)
        # 进度条
        bar = QRectF(m, 760, cw, 14)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(bar, 7, 7)
        fill_w = max(14.0, cw * score / 100.0)
        p.setBrush(_hex_rgba(lc, 255))
        p.drawRoundedRect(QRectF(m, 760, fill_w, 14), 7, 7)
        # 指标三列
        metrics = [mm for mm in (scene.metrics or []) if isinstance(mm, dict)]
        preferred = ["报道平台", "全平台热度", "所属板块"]
        if metrics and scene.score:
            extra = [mm for mm in metrics if str(mm.get("label")) in preferred]
            if not extra:
                extra = metrics[:3]
            extra = extra[:3]
            col_w = cw / len(extra)
            for i, mm in enumerate(extra):
                cx = m + i * col_w
                if i > 0:
                    p.setPen(QPen(QColor(255, 255, 255, 26), 1))
                    p.drawLine(QPointF(cx - 12, 846), QPointF(cx - 12, 1008))
                val = str(mm.get("value") or "—")
                self._draw_line(p, QRectF(cx + (0 if i == 0 else 16), 842, col_w - 28, 96), val,
                                58 if len(val) <= 7 else 40, TEXT, 800)
                self._draw_line(p, QRectF(cx + (0 if i == 0 else 16), 944, col_w - 28, 40),
                                str(mm.get("label") or ""), 25, FAINT, 500)
        # 平台矩阵（全片只在这里出现一次）
        platforms = [x for x in (scene.platforms or []) if x]
        if platforms:
            p.setPen(QPen(QColor(255, 255, 255, 24), 1))
            p.drawLine(QPointF(m, 1068), QPointF(w - m, 1068))
            total_p = int(scene.platform_total or len(platforms))
            self._draw_line(p, QRectF(m, 1100, cw, 42), f"报道平台 · {total_p} 个", 27, FAINT, 600, letter_spacing=0.5)
            self._draw_chips(p, m, 1162, cw, platforms, "#C7DCFF", "#14233D", "#2F4C7A",
                             px=27, pad_x=17, pad_y=9, max_rows=4, gap=12, row_gap=12)

    def _v_outro(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 64.0
        cw = w - 2 * m
        self._draw_bg(p, accent)
        self._draw_header(p, scene, index, total)
        size = 108.0
        self._draw_icon(p, (w - size) / 2, 436, size)
        self._draw_line(p, QRectF(m, 600, cw, 60), scene.heading or "热点雷达 NewsRadar", 32, accent, 700, align="center", letter_spacing=1)
        self._draw_text(p, QRectF(m, 690, cw, 170), scene.title or "看懂全网热点", 94, TEXT, 900,
                        min_px=64, line_height=1.15, align="center", valign="middle")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_hex_rgba(accent, 255))
        line_w = 96.0
        p.drawRoundedRect(QRectF((w - line_w) / 2, 902, line_w, 5), 2.5, 2.5)
        bullets = [str(b).strip() for b in (scene.bullets or []) if str(b).strip()][:2]
        y = 970.0
        for b in bullets:
            y += self._draw_text(p, QRectF(m + 60, y, cw - 120, 110), b, 33, DIM, 500,
                                 min_px=25, line_height=1.35, align="center") + 18
        if scene.footnote and "以原文为准" not in scene.footnote:
            self._draw_line(p, QRectF(m, 1590, cw, 48), scene.footnote, 28, FAINT, 500, align="center")

    # ================================================================== 场景类型（横屏）
    def _h_cover(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 80.0
        img = self._load_image(scene.media_path)
        self._draw_bg(p, accent)
        if img is not None:
            img_rect = QRectF(w - 900, 0, 900, h)
            if self._draw_image_fill(p, img, img_rect):
                self._gradient_rect(p, QRectF(w - 900, 0, 900, h), False, [
                    (0.0, QColor(7, 11, 22, 255)), (0.18, QColor(7, 11, 22, 185)),
                    (0.55, QColor(7, 11, 22, 24)), (1.0, QColor(7, 11, 22, 38)),
                ])
                self._gradient_rect(p, QRectF(w - 900, 0, 900, h), True, [
                    (0.0, QColor(7, 11, 22, 60)), (0.75, QColor(7, 11, 22, 0)), (1.0, QColor(7, 11, 22, 190)),
                ])
        self._draw_header(p, scene, index, total, on_image=False)
        cw = 870.0 if img is not None else 1400.0
        y = 160.0
        cx = m
        if scene.category:
            cx += self._draw_chip(p, cx, y, scene.category, accent, "#0B1526", accent, px=23, pad_x=15, pad_y=8, bg_alpha=200) + 10
        if scene.level:
            lc = self._level_color(scene)
            cx += self._draw_chip(p, cx, y, scene.level, lc, "#0B1526", lc, px=23, pad_x=15, pad_y=8, bg_alpha=200) + 10
        daily = not scene.category
        if daily:
            self._draw_heading(p, m, 224, "热点雷达 · 今日视频", accent, 25, cw)
            th = self._draw_text(p, QRectF(m, 270, cw, 210), scene.title, 78, TEXT, 900, min_px=52, line_height=1.15)
            panel = QRectF(m, 270 + th + 30, cw, 360)
            p.setPen(QPen(QColor(255, 255, 255, 28), 1.5))
            p.setBrush(QColor(8, 14, 26, 170))
            p.drawRoundedRect(panel, 22, 22)
            self._draw_line(p, QRectF(panel.x() + 26, panel.y() + 18, 260, 36), "本期看点", 23, accent, 700, letter_spacing=1)
            items = [str(b).strip() for b in (scene.bullets or []) if str(b).strip()][:3]
            if items:
                rh = (panel.height() - 68) / len(items)
                for i, item in enumerate(items):
                    ry = panel.y() + 58 + i * rh
                    self._draw_line(p, QRectF(panel.x() + 26, ry + 6, 54, rh - 8), f"{i + 1:02d}", 26, accent, 800)
                    self._draw_text(p, QRectF(panel.x() + 88, ry + 4, panel.width() - 114, rh - 10),
                                    item, 30, TEXT, 600, min_px=23, valign="middle")
            self._draw_line(p, QRectF(m, 920, cw, 38), scene.footnote, 22, DIM, 500)
        else:
            self._draw_heading(p, m, 224, scene.heading or "热点雷达 · 单条速览", accent, 25, cw)
            th = self._draw_text(p, QRectF(m, 270, cw, 300), scene.title, 84, TEXT, 900, min_px=54, line_height=1.17)
            y2 = 270 + th + 24
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(_hex_rgba(accent, 255))
            p.drawRoundedRect(QRectF(m, y2, 66, 5), 2.5, 2.5)
            y2 += 28
            takeaway = next((str(b).strip() for b in (scene.bullets or []) if str(b).strip()), "")
            if takeaway:
                self._draw_text(p, QRectF(m, y2, cw, 110), takeaway, 31, "#E7EEFB", 500, min_px=23, line_height=1.32)
            self._draw_stat_strip(p, scene, m, 824, cw, px=25)
            self._draw_line(p, QRectF(m, 946, cw, 34), scene.footnote, 20, FAINT, 500)
        if img is not None:
            self._draw_credit(p, scene, w - m, w - m, 936.0, max_width=380.0)

    def _h_point(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 80.0
        img = self._load_image(scene.media_path)
        self._draw_bg(p, accent)
        has_img = False
        img_rect = QRectF(1150, 138, 690, 800)
        if img is not None and self._draw_image_fill(p, img, img_rect, radius=24):
            has_img = True
            p.setPen(QPen(QColor(255, 255, 255, 30), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(img_rect, 24, 24)
            self._draw_credit(p, scene, img_rect.right() - 14, img_rect.right() - 14, img_rect.bottom() - 46, max_width=360.0)
        self._draw_header(p, scene, index, total)
        cw = 990.0 if has_img else 1380.0
        if has_img:
            y = 168.0
        else:
            _, _, t_h = self._fitted_doc(scene.title, cw, 290, 62, 40, TEXT, 800, 1.22)
            _, _, b_hs = self._layout_bullets(scene.bullets, cw, start_px=35, min_px=24, gap=26.0)
            bullets_h = (sum(b_hs) + 26.0 * (len(b_hs) - 1)) if b_hs else 0.0
            total_h = 50.0 + t_h + ((30.0 + bullets_h) if bullets_h else 0.0)
            y = 168.0 + max(0.0, (868.0 - 168.0 - total_h) / 2.0)
        self._draw_heading(p, m, y, scene.heading or scene.category, accent, 25, cw)
        y += 50
        th = self._draw_text(p, QRectF(m, y, cw, 290), scene.title, 62, TEXT, 800, min_px=40, line_height=1.22)
        y += th + 30
        bottom = 868.0
        if scene.bullets:
            self._draw_clean_bullets(p, QRectF(m, y, cw, max(120.0, bottom - y)), scene.bullets, accent,
                                     start_px=35, min_px=24)
        p.setPen(QPen(QColor(255, 255, 255, 24), 1))
        p.drawLine(QPointF(m, 898), QPointF(m + cw, 898))
        score_s = f"{float(scene.score or 0):.1f}"
        pc = int(scene.platform_total or len(scene.platforms) or 0)
        bits = []
        if scene.score:
            bits.append(f"综合热度 {score_s}")
        if pc:
            bits.append(f"{pc} 个平台关注")
        if scene.category:
            bits.append(scene.category)
        if bits:
            self._draw_line(p, QRectF(m, 912, cw, 40), "  ·  ".join(bits), 24, DIM, 600)

    def _h_data(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 80.0
        self._draw_bg(p, accent)
        self._draw_header(p, scene, index, total)
        self._draw_heading(p, m, 164, scene.heading or "热度数据", accent, 25, 880)
        self._draw_text(p, QRectF(m, 214, 880, 90), scene.title or "全网热度一览", 56, TEXT, 800, min_px=38, line_height=1.18)
        score = max(0.0, min(100.0, float(scene.score or 0.0)))
        lc = self._level_color(scene)
        score_s = f"{score:.1f}"
        self._draw_text(p, QRectF(m, 330, 620, 220), score_s, 172, lc, 900, min_px=120, line_height=1.0)
        sw = QFontMetricsF(self._font(172, 900)).horizontalAdvance(score_s)
        x_after = m + min(620.0, sw + 22)
        self._draw_line(p, QRectF(x_after, 478, 130, 36), "/ 100", 28, FAINT, 600)
        if scene.level:
            self._draw_chip(p, x_after, 368, scene.level, lc, "#0B1526", lc, px=23, pad_x=14, pad_y=7)
        bar = QRectF(m, 610, 760, 12)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 26))
        p.drawRoundedRect(bar, 6, 6)
        p.setBrush(_hex_rgba(lc, 255))
        p.drawRoundedRect(QRectF(m, 610, max(12.0, 760 * score / 100.0), 12), 6, 6)
        metrics = [mm for mm in (scene.metrics or []) if isinstance(mm, dict)]
        preferred = ["报道平台", "全平台热度", "所属板块"]
        extra = [mm for mm in metrics if str(mm.get("label")) in preferred][:3] or metrics[:3]
        if extra:
            col_w = 760.0 / len(extra)
            for i, mm in enumerate(extra):
                cx = m + i * col_w
                if i > 0:
                    p.setPen(QPen(QColor(255, 255, 255, 26), 1))
                    p.drawLine(QPointF(cx - 10, 680), QPointF(cx - 10, 840))
                val = str(mm.get("value") or "—")
                self._draw_line(p, QRectF(cx + (0 if i == 0 else 14), 678, col_w - 24, 82), val,
                                50 if len(val) <= 7 else 34, TEXT, 800)
                self._draw_line(p, QRectF(cx + (0 if i == 0 else 14), 770, col_w - 24, 34), str(mm.get("label") or ""), 22, FAINT, 500)
        # 右侧平台矩阵
        panel = QRectF(940, 138, 900, 810)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1.5))
        p.setBrush(QColor(15, 24, 42, 170))
        p.drawRoundedRect(panel, 24, 24)
        platforms = [x for x in (scene.platforms or []) if x]
        total_p = int(scene.platform_total or len(platforms))
        self._draw_line(p, QRectF(panel.x() + 34, panel.y() + 30, panel.width() - 68, 42),
                        f"报道平台 · {total_p} 个", 26, FAINT, 600, letter_spacing=0.5)
        if platforms:
            self._draw_chips(p, panel.x() + 34, panel.y() + 96, panel.width() - 68, platforms,
                             "#C7DCFF", "#14233D", "#2F4C7A", px=26, pad_x=16, pad_y=9, max_rows=5, gap=12, row_gap=12)
        else:
            self._draw_line(p, QRectF(panel.x() + 34, panel.y() + 110, panel.width() - 68, 44), "暂无平台数据", 25, FAINT, 500)

    def _h_outro(self, p: QPainter, scene: VideoScene, accent: str, index: int, total: int) -> None:
        w, h, m = self.width, self.height, 80.0
        self._draw_bg(p, accent)
        self._draw_header(p, scene, index, total)
        size = 84.0
        self._draw_icon(p, (w - size) / 2, 248, size)
        self._draw_line(p, QRectF(m, 358, w - 2 * m, 46), scene.heading or "热点雷达 NewsRadar", 27, accent, 700, align="center", letter_spacing=1)
        self._draw_text(p, QRectF(m, 424, w - 2 * m, 130), scene.title or "看懂全网热点", 78, TEXT, 900,
                        min_px=54, line_height=1.15, align="center", valign="middle")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(_hex_rgba(accent, 255))
        p.drawRoundedRect(QRectF((w - 84) / 2, 588, 84, 5), 2.5, 2.5)
        y = 632.0
        for b in [str(x).strip() for x in (scene.bullets or []) if str(x).strip()][:2]:
            y += self._draw_text(p, QRectF(m + 240, y, w - 2 * m - 480, 64), b, 28, DIM, 500, min_px=22,
                                 align="center") + 8
        if scene.footnote and "以原文为准" not in scene.footnote:
            self._draw_line(p, QRectF(m, 930, w - 2 * m, 40), scene.footnote, 24, FAINT, 500, align="center")

    # ------------------------------------------------------------------ 入口
    def render_scene(self, scene: VideoScene, index: int, total: int, out_path: str | Path) -> str:
        """渲染一个分镜到 PNG 文件，返回输出路径。"""
        from PySide6.QtGui import QGuiApplication

        if QGuiApplication.instance() is None:
            raise RuntimeError("渲染分镜前需要先创建 QGuiApplication（离屏模式请设 QT_QPA_PLATFORM=offscreen）")
        img = QImage(self.width, self.height, QImage.Format.Format_RGB32)
        img.fill(QColor(BG_DARK))
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            accent = self._accent(scene)
            kind = scene.kind if scene.kind in ("cover", "point", "data", "outro") else "point"
            if self.horizontal:
                fn = {"cover": self._h_cover, "point": self._h_point, "data": self._h_data, "outro": self._h_outro}[kind]
            else:
                fn = {"cover": self._v_cover, "point": self._v_point, "data": self._v_data, "outro": self._v_outro}[kind]
            fn(p, scene, accent, int(index), max(1, int(total)))
            self._draw_footer(p)
        finally:
            p.end()
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        if not img.save(str(out), "PNG"):
            raise OSError(f"保存分镜画面失败: {out}")
        scene.image_path = str(out)
        return str(out)