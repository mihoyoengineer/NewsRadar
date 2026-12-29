"""通用小工具：数值解析、文本清洗、时间格式化。"""
from __future__ import annotations

import email.utils
import html
import re
from datetime import datetime

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def to_int(value) -> int | None:
    """把 '40259779' / '4026万' / 123 这类值转成 int，失败返回 None。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    s = str(value).strip().replace(",", "").replace("+", "")
    if not s:
        return None
    mult = 1
    if s.endswith("万"):
        mult, s = 10_000, s[:-1]
    elif s.endswith("亿"):
        mult, s = 100_000_000, s[:-1]
    try:
        return int(float(s) * mult)
    except ValueError:
        return None


def strip_html(text: str | None) -> str:
    """去掉 HTML 标签 / 实体并压缩空白。"""
    if not text:
        return ""
    text = html.unescape(str(text))
    text = _TAG_RE.sub(" ", text)
    text = text.replace("\u3000", " ").replace("\xa0", " ")
    return _WS_RE.sub(" ", text).strip()


def _to_ts(dt: datetime) -> float:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt.timestamp()


def parse_datetime(value: str | None) -> float | None:
    """解析 RSS/ISO/常见中文站时间字符串，返回 Unix 时间戳；失败返回 None。"""
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            return _to_ts(dt)
    except (TypeError, ValueError, IndexError, OverflowError):
        pass
    iso = s.replace("Z", "+00:00")
    try:
        return _to_ts(datetime.fromisoformat(iso))
    except ValueError:
        pass
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y年%m月%d日 %H:%M",
        "%Y年%m月%d日",
    ):
        try:
            return _to_ts(datetime.strptime(s, fmt))
        except ValueError:
            continue
    return None


def format_relative(ts: float | None, now: float) -> str:
    """把时间戳格式化为 '3 分钟前' / '2 小时前' / '12-28 21:05'。"""
    if not ts:
        return ""
    delta = max(0.0, now - ts)
    if delta < 60:
        return "刚刚"
    if delta < 3600:
        return f"{int(delta // 60)} 分钟前"
    if delta < 86400:
        return f"{int(delta // 3600)} 小时前"
    if delta < 86400 * 7:
        return f"{int(delta // 86400)} 天前"
    return datetime.fromtimestamp(ts).strftime("%m-%d %H:%M")


def format_clock(ts: float | None) -> str:
    if not ts:
        return "--:--"
    return datetime.fromtimestamp(ts).strftime("%H:%M:%S")


def format_mmss(seconds: int | float) -> str:
    seconds = max(0, int(seconds))
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"