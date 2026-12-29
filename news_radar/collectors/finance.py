"""财经快讯类采集器：东方财富 7×24 快讯、第一财经最新资讯。"""
from __future__ import annotations

from urllib.parse import urljoin

from ..util import parse_datetime, strip_html, to_int
from .base import BaseCollector, CollectorError, RawArticle, register


@register("eastmoney_fast")
class EastmoneyFastCollector(BaseCollector):
    """东方财富 7×24 全球财经快讯（提供评论数，不提供点击量）。"""

    endpoint = (
        "https://np-listapi.eastmoney.com/comm/web/getFastNewsList"
        "?client=web&biz=web_724&fastColumn=102&sortEnd=&pageSize=30&req_trace=1"
    )

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url)
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = (data or {}).get("fastNewsList") or []
        if not rows:
            raise CollectorError("东方财富快讯返回的数据为空")

        out: list[RawArticle] = []
        for row in rows:
            title = strip_html(row.get("title"))
            code = str(row.get("code") or "").strip()
            if not title:
                continue
            summary = strip_html(row.get("summary"))
            if summary == title:
                summary = ""
            out.append(self._make(
                item_id=code or title,
                title=title[:200],
                url=f"https://finance.eastmoney.com/a/{code}.html" if code else "https://kuaixun.eastmoney.com/",
                summary=summary[:240],
                published_at=parse_datetime(row.get("showTime")),
                comments=to_int(row.get("pinglun_Num")),
            ))
        if not out:
            raise CollectorError("东方财富快讯解析结果为空")
        return self._cap(out)


@register("yicai")
class YicaiCollector(BaseCollector):
    """第一财经最新资讯列表（公开 JSON 接口）。"""

    endpoint = "https://www.yicai.com/api/ajax/getlatest?page=1&pagesize=30"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        rows = self.http.get_json(url)
        if not isinstance(rows, list) or not rows:
            raise CollectorError("第一财经返回的数据为空")

        out: list[RawArticle] = []
        for row in rows:
            title = strip_html(row.get("NewsTitle"))
            if not title:
                continue
            link = row.get("url") or row.get("NewsUrl") or ""
            summary = strip_html(row.get("NewsNotes"))
            if summary == title:
                summary = ""
            out.append(self._make(
                item_id=str(row.get("NewsID") or link or title),
                title=title[:200],
                url=urljoin("https://www.yicai.com/", link) if link else "https://www.yicai.com/",
                summary=summary[:240],
                published_at=parse_datetime(row.get("CreateDate")),
                comments=to_int(row.get("CommentCount")),
                extra={"channel": row.get("ChannelName") or ""},
            ))
        if not out:
            raise CollectorError("第一财经解析结果为空")
        return self._cap(out)