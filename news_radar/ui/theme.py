"""界面主题：颜色、按等级/类别区分的样式常量、全局 QSS 与应用图标。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPen, QPixmap

COLORS = {
    "bg": "#0D1016",
    "header": "#0F131B",
    "footer": "#0B0E14",
    "panel": "#111622",
    "card": "#161C28",
    "border": "#222A3A",
    "border_soft": "#1A212E",
    "text": "#E9EDF5",
    "text_dim": "#96A0B5",
    "text_faint": "#606B83",
    "accent": "#4D8DFF",
    "accent_soft": "#1C2E4F",
    "green": "#3DDC97",
    "orange": "#FF9A3C",
    "red": "#FF5F5F",
    "gold": "#E8C27A",
    "crimson": "#D24A43",
}

# 各“突出等级”对应的卡片视觉参数：等级越高，色条越醒目、标题越大越粗、底色越暖
LEVEL_STYLES: dict[int, dict] = {
    0: {
        "name": "普通",
        "bg": "#161C28", "hover": "#1A2232", "border": "#1F2839", "border_hover": "#2D3A52",
        "bar": "#3A465E", "bar_width": 4, "radius": 11,
        "pad_h": 16, "pad_v": 12, "gap": 7,
        "title_px": 15, "title_weight": 500,
        "summary_chars": 52, "summary_fg": "#8E9BB3",
        "badge_fg": "#A7B2C6", "badge_bg": "#242D3F", "badge_border": "#242D3F",
        "score_fg": "#9AA7BE", "score_bar": "#5D6B87", "score_px": 12,
    },
    1: {
        "name": "关注",
        "bg": "#151E2E", "hover": "#19253A", "border": "#27395B", "border_hover": "#3D5F98",
        "bar": "#4D8DFF", "bar_width": 5, "radius": 11,
        "pad_h": 17, "pad_v": 13, "gap": 7,
        "title_px": 16, "title_weight": 600,
        "summary_chars": 78, "summary_fg": "#96A6C0",
        "badge_fg": "#9CC8FF", "badge_bg": "#1B3A68", "badge_border": "#2B5594",
        "score_fg": "#79ADFF", "score_bar": "#4D8DFF", "score_px": 12,
    },
    2: {
        "name": "热点",
        "bg": "#211B13", "hover": "#292116", "border": "#5E3F1A", "border_hover": "#A06A2A",
        "bar": "#F5811F", "bar_width": 5, "radius": 12,
        "pad_h": 19, "pad_v": 14, "gap": 8,
        "title_px": 18, "title_weight": 700,
        "summary_chars": 104, "summary_fg": "#C0AE95",
        "badge_fg": "#FFBC6E", "badge_bg": "#4B2C0F", "badge_border": "#80501F",
        "score_fg": "#FFA348", "score_bar": "#F5811F", "score_px": 13,
    },
    3: {
        "name": "爆点",
        "bg": "#2A1619", "hover": "#35191D", "border": "#8A2D2E", "border_hover": "#D24D4D",
        "bar": "qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #FF4D4D, stop:0.5 #FF6B3D, stop:1 #FFB03A)",
        "bar_width": 6, "radius": 13,
        "pad_h": 21, "pad_v": 16, "gap": 9,
        "title_px": 20, "title_weight": 800,
        "summary_chars": 136, "summary_fg": "#D9B8B3",
        "badge_fg": "#FFB0B0", "badge_bg": "#611C22", "badge_border": "#A5383C",
        "score_fg": "#FF7373", "score_bar": "#FF5A5A", "score_px": 14,
    },
}

CATEGORY_STYLES: dict[str, dict] = {
    "经济金融": {"fg": "#F0C36B", "bg": "#33290F"},
    "社会民生": {"fg": "#5FD9BD", "bg": "#0F2E29"},
    "时事政策": {"fg": "#84B4FF", "bg": "#17294A"},
    "科技": {"fg": "#B79CFF", "bg": "#251E47"},
    "体育": {"fg": "#8CE27A", "bg": "#172E16"},
    "娱乐": {"fg": "#FF8FC7", "bg": "#3A1A2B"},
    "文化教育": {"fg": "#F5A65B", "bg": "#38230F"},
    "健康医疗": {"fg": "#6ED6E8", "bg": "#112D35"},
    "汽车出行": {"fg": "#C2D45E", "bg": "#2B3013"},
    "房产家居": {"fg": "#D9A88C", "bg": "#33211A"},
    "国际": {"fg": "#7FD1FF", "bg": "#12293A"},
    "军事": {"fg": "#E08E8E", "bg": "#331A1A"},
    "其他": {"fg": "#A7B0C2", "bg": "#222A39"},
}


def level_style(level: int) -> dict:
    return LEVEL_STYLES.get(int(level), LEVEL_STYLES[0])


def category_style(category: str) -> dict:
    return CATEGORY_STYLES.get(category, CATEGORY_STYLES["其他"])


def app_stylesheet() -> str:
    c = COLORS
    return f"""
QMainWindow, QDialog {{ background-color: {c['bg']}; }}
QWidget {{ color: {c['text']}; font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif; font-size: 13px; }}

#Header {{ background-color: {c['header']}; border-bottom: 1px solid #1B2230; }}
#SubHeader {{ background-color: {c['bg']}; border-bottom: 1px solid #171D29; }}
#Footer {{ background-color: {c['footer']}; border-top: 1px solid #1A212E; }}
#ScrollArea {{ background: transparent; border: none; }}
#ScrollBody {{ background: transparent; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #2A3347; border-radius: 4px; min-height: 42px; }}
QScrollBar::handle:vertical:hover {{ background: #3B4761; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ height: 0; }}

QLineEdit {{
    background: #161C29; border: 1px solid #242D3F; border-radius: 9px;
    padding: 7px 12px; color: {c['text']}; selection-background-color: #2F5DA8;
}}
QLineEdit:focus {{ border: 1px solid {c['accent']}; background: #141B29; }}
QLineEdit::placeholder {{ color: {c['text_faint']}; }}

QPushButton {{ border: none; border-radius: 8px; padding: 7px 14px; color: #DCE3F0; background: transparent; }}
QPushButton#PrimaryButton {{ background: #356FE0; color: #FFFFFF; font-weight: 600; padding: 7px 17px; }}
QPushButton#PrimaryButton:hover {{ background: #4A82F0; }}
QPushButton#PrimaryButton:pressed {{ background: #2B5EC2; }}
QPushButton#PrimaryButton:disabled {{ background: #22304C; color: #7C89A3; }}
QPushButton#GhostButton {{ background: #161C28; border: 1px solid #242D3F; color: #C9D2E3; }}
QPushButton#GhostButton:hover {{ background: #1C2434; border-color: #36435D; }}
QPushButton#GhostButton:pressed {{ background: #141A26; }}
QPushButton#LinkButton {{ background: transparent; color: #6FA6FF; padding: 2px 4px; font-weight: 600; }}
QPushButton#LinkButton:hover {{ color: #9BC0FF; }}
QPushButton#LoadMoreButton {{
    background: #151B27; border: 1px solid #242D3F; border-radius: 10px;
    padding: 11px 22px; color: #A9B5CC; font-size: 13px;
}}
QPushButton#LoadMoreButton:hover {{ background: #1B2333; color: {c['text']}; border-color: #36435D; }}
QPushButton#Pill {{
    border-radius: 15px; padding: 5px 13px; background: transparent;
    color: #8E99AF; border: 1px solid transparent;
}}
QPushButton#Pill:hover {{ color: #D6DDEB; background: #161D2A; }}
QPushButton#Pill:checked {{ background: #1E2C48; color: #A8C8FF; border: 1px solid #33538A; font-weight: 600; }}
QPushButton#LevelPill {{
    border-radius: 11px; padding: 3px 11px; background: transparent;
    color: #7E899F; border: 1px solid #1E2636; font-size: 12px;
}}
QPushButton#LevelPill:hover {{ color: #C8D1E3; border-color: #2E3A52; }}
QPushButton#LevelPill:checked {{ background: #1C2B46; color: #A8C8FF; border-color: #34548C; font-weight: 600; }}

QComboBox {{
    background: #161C28; border: 1px solid #242D3F; border-radius: 8px;
    padding: 5px 28px 5px 11px; color: #CBD4E4; min-width: 96px;
}}
QComboBox:hover {{ border-color: #36435D; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: none; width: 0; height: 0; }}
QComboBox QAbstractItemView {{
    background: #151B27; border: 1px solid #2A3448; outline: 0; padding: 4px;
    color: #D5DDEC; selection-background-color: #22375E; selection-color: #FFFFFF;
}}

QProgressBar#TopProgress {{ background: #141A26; border: none; max-height: 3px; min-height: 3px; }}
QProgressBar#TopProgress::chunk {{ background: #4D8DFF; border-radius: 1px; }}

QToolTip {{ background: #1D2534; color: #E3E9F4; border: 1px solid #34415A; padding: 6px 8px; }}

QTabWidget::pane {{ border: 1px solid #222A3A; border-radius: 10px; top: 6px; background: #10141D; }}
QTabWidget#SettingsTabs::pane {{ padding: 4px; }}
QTabBar::tab {{
    background: transparent; color: #8E99AF; padding: 8px 20px; margin-right: 4px;
    border-bottom: 2px solid transparent; font-size: 13px;
}}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom: 2px solid {c['accent']}; font-weight: 600; }}
QTabBar::tab:hover {{ color: #CBD4E4; }}

QTableWidget {{ background: #10141D; border: none; gridline-color: #1B2332; color: #D5DDEC;
    selection-background-color: #1C2C4A; outline: 0; }}
QHeaderView::section {{ background: #141A26; color: #8E99AF; border: none;
    border-bottom: 1px solid #222A3A; padding: 6px 8px; font-weight: 600; }}
QTableCornerButton::section {{ background: #141A26; border: none; }}

QSpinBox, QDoubleSpinBox {{
    background: #161C28; border: 1px solid #242D3F; border-radius: 7px;
    padding: 4px 8px; color: {c['text']}; selection-background-color: #2F5DA8; min-height: 22px;
}}
QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {c['accent']}; }}
QSlider::groove:horizontal {{ height: 4px; background: #242D3F; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {c['accent']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #E9EDF5; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: #FFFFFF; }}
QCheckBox {{ color: #CBD4E4; spacing: 6px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1px solid #34415A; background: #141A26; }}
QCheckBox::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; }}

QPushButton#NavTab {{
    border-radius: 0; border-bottom: 2px solid transparent; padding: 6px 16px 7px 16px;
    color: #8E99AF; font-size: 15px; font-weight: 500; background: transparent;
}}
QPushButton#NavTab:hover {{ color: #D6DDEB; background: transparent; }}
QPushButton#NavTab:checked {{ color: #FFFFFF; font-weight: 700; border-bottom: 2px solid {c['gold']}; }}

QFrame#Masthead {{ background: transparent; }}
QFrame#LeadCard {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2C1D1B, stop:0.55 #1B1720, stop:1 #141A26);
    border: 1px solid #5C3B2E; border-radius: 14px;
}}
QFrame#LeadCard:hover {{ border: 1px solid #A66A3F; background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #33211E, stop:0.55 #1F1A24, stop:1 #161D2B); }}
QFrame#RankPanel, QFrame#FrontPanel {{
    background-color: #111622; border: 1px solid #232B3C; border-radius: 14px;
}}
QFrame#RankRow {{ background-color: transparent; border-radius: 8px; }}
QFrame#RankRow:hover {{ background-color: #1A2233; }}
QFrame#FrontCard {{ background-color: #121826; border: 1px solid #222B3D; border-radius: 12px; }}
QFrame#FrontCard:hover {{ background-color: #182033; border: 1px solid #3A4C70; }}
QFrame#PlatformRow {{ background-color: #141B28; border: 1px solid #202A3C; border-radius: 9px; }}
QFrame#PlatformRow:hover {{ background-color: #192234; border-color: #33425E; }}

QTextBrowser#ReportBrowser {{
    background-color: #10141D; border: 1px solid #222A3A; border-radius: 12px; padding: 8px;
    color: {c['text']};
}}
QTextBrowser#VideoResultView {{
    background-color: #10141D; border: 1px solid #222A3A; border-radius: 10px; padding: 10px;
    color: {c['text']};
}}
QLabel#VideoPreview {{
    background-color: #070B16; border: 1px solid #222A3A; border-radius: 12px;
    color: #5C6B86; font-size: 13px;
}}
QProgressBar#VideoProgress {{
    background: #141A26; border: none; border-radius: 6px;
}}
QProgressBar#VideoProgress::chunk {{
    border-radius: 6px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #356FE0, stop:0.6 #7C5CFF, stop:1 #E8C27A);
}}
QTabWidget#VideoTabs::pane {{ padding: 0px; }}
QPlainTextEdit {{
    background: #10141D; border: 1px solid #242D3F; border-radius: 8px; padding: 8px;
    color: #D5DDEC; selection-background-color: #2F5DA8;
}}
QPlainTextEdit:focus {{ border-color: {c['accent']}; }}
QListWidget {{
    background: #10141D; border: 1px solid #222A3A; border-radius: 10px; padding: 6px; outline: 0;
}}
QListWidget::item {{ padding: 9px 10px; border-radius: 7px; color: #B9C3D6; }}
QListWidget::item:selected {{ background: #1E2C48; color: #A8C8FF; font-weight: 600; }}
QListWidget::item:hover {{ background: #182133; }}

QLabel#SectionTitle {{ color: #A9B5CC; font-weight: 600; }}
QLabel#DialogTitle {{ font-size: 20px; font-weight: 700; color: {c['text']}; }}
QFrame#Panel {{ background: #121824; border: 1px solid #1F2839; border-radius: 11px; }}
QFrame#AlertBanner {{ background-color: #2A1D10; border-bottom: 1px solid #6E4A1F; }}
QMessageBox {{ background-color: {c['bg']}; }}
QMessageBox QLabel {{ color: {c['text']}; font-size: 13px; }}
QMessageBox QPushButton {{ background: #1C2434; border: 1px solid #2E3A52; min-width: 70px; padding: 6px 14px; }}
QMessageBox QPushButton:hover {{ background: #263149; }}
"""


def make_app_icon(size: int = 64) -> QIcon:
    """用 QPainter 画一个“雷达”应用图标，避免额外图片资源。"""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    grad = QLinearGradient(0, 0, size, size)
    grad.setColorAt(0.0, QColor("#24468F"))
    grad.setColorAt(1.0, QColor("#0E1B38"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(grad))
    p.drawRoundedRect(QRectF(2, 2, size - 4, size - 4), size * 0.24, size * 0.24)

    cx, cy = size * 0.46, size * 0.60
    for i, r in enumerate((size * 0.36, size * 0.25, size * 0.14)):
        pen = QPen(QColor(130, 175, 255, 205 - i * 45))
        pen.setWidthF(size * 0.045)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), 25 * 16, 125 * 16)

    pen = QPen(QColor("#FF8A4C"), size * 0.05)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(cx, cy), QPointF(cx + size * 0.30, cy - size * 0.27))

    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#FF9A3C"))
    p.drawEllipse(QPointF(cx + size * 0.22, cy - size * 0.20), size * 0.075, size * 0.075)
    p.setBrush(QColor("#DCE9FF"))
    p.drawEllipse(QPointF(cx, cy), size * 0.055, size * 0.055)
    p.end()
    return QIcon(pm)