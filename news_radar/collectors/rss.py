"""通用 RSS 2.0 / Atom / RSS 1.0 采集器（只用标准库解析）。"""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

from ..util import parse_datetime, strip_html
from .base import BaseCollector, CollectorError, RawArticle, register

log = logging.getLogger(__name__)


@dataclass
class FeedEntry:
    title: str
    link: str
    summary: str = ""
    published_at: float | None = None
    guid: str = ""
    categories: list[str] = field(default_factory=list)


def _local(tag: str) -> str:
    """去掉 XML 命名空间，只留小写本地名。"""
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _first_text(elem: ET.Element, names: tuple[str, ...]) -> str:
    for child in elem:
        if _local(child.tag) in names:
            text = "".join(child.itertext()).strip()
            if text:
                return text
    return ""


def _atom_link(entry: ET.Element) -> str:
    fallback = ""
    for child in entry:
        if _local(child.tag) != "link":
            continue
        href = (child.get("href") or "").strip()
        if not href:
            continue
        rel = (child.get("rel") or "alternate").lower()
        if rel == "alternate":
            return href
        if not fallback:
            fallback = href
    return fallback


def _parse_rss_item(item: ET.Element) -> FeedEntry:
    title = strip_html(_first_text(item, ("title",)))
    link = _first_text(item, ("link",)).strip() or _atom_link(item)
    summary = strip_html(_first_text(item, ("description", "summary", "encoded", "content")))
    published = parse_datetime(_first_text(item, ("pubdate", "published", "updated", "date")))
    guid = _first_text(item, ("guid", "id")).strip()
    categories = [strip_html("".join(c.itertext())) for c in item if _local(c.tag) == "category"]
    return FeedEntry(title, link, summary[:300], published, guid, [c for c in categories if c])


def _parse_atom_entry(entry: ET.Element) -> FeedEntry:
    title = strip_html(_first_text(entry, ("title",)))
    link = _atom_link(entry)
    summary = strip_html(_first_text(entry, ("summary", "content")))
    published = parse_datetime(_first_text(entry, ("published", "updated", "date")))
    guid = _first_text(entry, ("id",)).strip()
    categories = [c.get("term", "") for c in entry if _local(c.tag) == "category"]
    return FeedEntry(title, link, summary[:300], published, guid, [c for c in categories if c])


def parse_feed(xml_bytes: bytes, max_items: int | None = None) -> list[FeedEntry]:
    """解析 RSS/Atom 字节串。解析失败抛 ValueError。"""
    data = xml_bytes.lstrip(b"\xef\xbb\xbf \t\r\n")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"XML 解析失败: {exc}") from exc

    root_local = _local(root.tag)
    entries: list[FeedEntry] = []

    if root_local == "rss":
        channel = next((c for c in root if _local(c.tag) == "channel"), None)
        if channel is None:
            return []
        entries = [_parse_rss_item(it) for it in channel if _local(it.tag) == "item"]
    elif root_local == "feed":
        entries = [_parse_atom_entry(it) for it in root if _local(it.tag) == "entry"]
    elif root_local == "rdf":
        entries = [_parse_rss_item(it) for it in root if _local(it.tag) == "item"]
    else:
        for node in root.iter():
            ln = _local(node.tag)
            if ln == "item":
                entries.append(_parse_rss_item(node))
            elif ln == "entry":
                entries.append(_parse_atom_entry(node))

    entries = [e for e in entries if e.title]
    if max_items:
        entries = entries[:max_items]
    return entries


@register("rss")
class RssCollector(BaseCollector):
    """读取任意 RSS / Atom 地址，配置里只需给出 url。"""

    def fetch(self) -> list[RawArticle]:
        if not self.source.url:
            raise CollectorError("未配置 RSS 地址")
        resp = self.http.get(self.source.url, headers=self.request_headers() or None)
        try:
            entries = parse_feed(resp.body, max_items=self.max_items)
        except ValueError as exc:
            raise CollectorError(str(exc)) from exc
        if not entries:
            raise CollectorError("RSS 中未解析到任何条目（可能该源已停止更新）")

        out: list[RawArticle] = []
        for e in entries:
            out.append(self._make(
                title=e.title[:200],
                url=e.link,
                item_id=e.guid or e.link or e.title,
                summary=e.summary[:240],
                published_at=e.published_at,
            ))
        return self._cap(out)