"""通用界面小组件：胶囊标签、胶囊按钮、热力条、可点击卡片容器。"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QWidget,
)


class FlowLayout(QLayout):
    """自动换行的流式布局（用于平台标签、热词标签等数量不定的元素）。"""

    def __init__(self, parent=None, margin: int = 0, h_spacing: int = 6, v_spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._h = h_spacing
        self._v = v_spacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        right = rect.right() - m.right()
        line_h = 0
        for item in self._items:
            hint = item.sizeHint()
            w, h = hint.width(), hint.height()
            if x + w > right + 1 and line_h > 0:
                x = rect.x() + m.left()
                y += line_h + self._v
                line_h = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += w + self._h
            line_h = max(line_h, h)
        return y + line_h + m.bottom() - rect.y()


def clear_layout(layout, keep_last: int = 0) -> None:
    """移除布局里的全部子项（保留末尾 keep_last 个，例如 stretch）。"""
    while layout.count() > keep_last:
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout(), 0)


def apply_chip_style(label: QLabel, fg: str, bg: str, border: str | None = None,
                     size: int = 11, weight: int = 600, padding: str = "2px 8px",
                     radius: int = 8) -> None:
    border_css = f"border: 1px solid {border};" if border else "border: 1px solid transparent;"
    label.setStyleSheet(
        f"QLabel {{ color: {fg}; background-color: {bg}; {border_css} "
        f"border-radius: {radius}px; padding: {padding}; font-size: {size}px; "
        f"font-weight: {weight}; }}"
    )


def make_chip(text: str, fg: str, bg: str, border: str | None = None,
              size: int = 11, weight: int = 600, padding: str = "2px 8px",
              radius: int = 8) -> QLabel:
    label = QLabel(text)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
    apply_chip_style(label, fg, bg, border, size, weight, padding, radius)
    return label


class PillButton(QPushButton):
    """可选中胶囊按钮，用于分类标签 / 等级筛选。"""

    def __init__(self, text: str = "", level_pill: bool = False, parent=None):
        super().__init__(text, parent)
        self.setObjectName("LevelPill" if level_pill else "Pill")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class StyledComboBox(QComboBox):
    """去掉系统默认箭头、自绘一个浅色 V 形箭头，保证深色主题下显示正常。"""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#98A3B9"), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        x = self.width() - 19.0
        y = self.height() / 2.0 - 2.0
        painter.drawPolyline([QPointF(x, y), QPointF(x + 4.5, y + 4.5), QPointF(x + 9.0, y)])
        painter.end()


class ScoreBar(QWidget):
    """卡片底部的迷你热度条（固定尺寸）。"""

    def __init__(self, value: float = 0.0, color: str = "#4D8DFF",
                 width: int = 58, height: int = 6, parent=None):
        super().__init__(parent)
        self._value = self._clamp(value)
        self._color = QColor(color)
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    @staticmethod
    def _clamp(v: float) -> float:
        return max(0.0, min(100.0, float(v)))

    def setValue(self, value: float, color: str | None = None) -> None:
        self._value = self._clamp(value)
        if color:
            self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        radius = rect.height() / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 24))
        painter.drawRoundedRect(rect, radius, radius)
        w = int(rect.width() * self._value / 100.0)
        if w > 0:
            painter.setBrush(self._color)
            fill_w = max(w, rect.height())
            painter.drawRoundedRect(0, 0, fill_w, rect.height(), radius, radius)
        painter.end()


class Sparkline(QWidget):
    """事件热度迷你趋势线（只画折线与浅色面积，不画坐标轴）。"""

    def __init__(self, points: list[float] | None = None, color: str = "#4D8DFF",
                 width: int = 128, height: int = 38, parent=None):
        super().__init__(parent)
        self._points = [float(p) for p in (points or [])]
        self._color = QColor(color)
        self.setFixedSize(width, height)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_points(self, points: list[float] | None, color: str | None = None) -> None:
        self._points = [float(p) for p in (points or [])]
        if color:
            self._color = QColor(color)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(3, 4, -3, -4)
        w, h = max(1, rect.width()), max(1, rect.height())
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1))
        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        n = len(self._points)
        if n == 0:
            painter.end()
            return
        if n == 1:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self._color)
            painter.drawEllipse(QPointF(rect.center().x(), rect.center().y()), 3.0, 3.0)
            painter.end()
            return

        mn, mx = min(self._points), max(self._points)
        span = mx - mn
        if span < 0.05:
            span = 1.0
            mn = mn - 0.5
        coords = []
        for i, val in enumerate(self._points):
            x = rect.left() + rect.width() * i / (n - 1)
            y = rect.bottom() - rect.height() * (val - mn) / span
            coords.append(QPointF(x, y))

        fill_color = QColor(self._color)
        fill_color.setAlpha(42)
        poly = QPolygonF(coords + [QPointF(rect.right(), rect.bottom()), QPointF(rect.left(), rect.bottom())])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill_color)
        painter.drawPolygon(poly)

        pen = QPen(self._color, 2.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        for a, b in zip(coords, coords[1:]):
            painter.drawLine(a, b)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self._color)
        painter.drawEllipse(coords[-1], 2.8, 2.8)
        painter.end()


class MeterBar(QWidget):
    """详情弹窗里使用的横向指标条（宽度自适应）。"""

    def __init__(self, value: float | None, color: str = "#4D8DFF", parent=None):
        super().__init__(parent)
        self._value = None if value is None else max(0.0, min(1.0, float(value)))
        self._color = QColor(color)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(8)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        r = rect.height() / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 20))
        painter.drawRoundedRect(rect, r, r)
        if self._value:
            w = max(int(rect.width() * self._value), rect.height())
            painter.setBrush(self._color)
            painter.drawRoundedRect(0, 0, w, rect.height(), r, r)
        painter.end()


class ClickableFrame(QFrame):
    """整块可点击的卡片容器。"""

    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)