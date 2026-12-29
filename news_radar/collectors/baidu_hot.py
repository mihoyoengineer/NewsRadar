"""百度热搜采集器：解析 https://top.baidu.com/board?tab=realtime 页面内嵌的 s-data JSON。"""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from ..util import strip_html, to_int
from .base import BaseCollector, CollectorError, RawArticle, register

_SDATA_RE = re.compile(r"<!--s-data:(.*?)-->", re.S)


@register("baidu_hot")
class BaiduHotCollector(BaseCollector):
    is_hot_board = True
    endpoint = "https://top.baidu.com/board?tab=realtime"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        page = self.http.get_text(url)
        match = _SDATA_RE.search(page)
        if not match:
            raise CollectorError("百度热搜页面结构变化：未找到 s-data 数据块")
        try:
            payload = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise CollectorError(f"百度热搜内嵌数据解析失败: {exc}") from exc

        cards = ((payload.get("data") or {}).get("cards")) or []
        out: list[RawArticle] = []
        rank = 0
        for card in cards:
            for item in card.get("content") or []:
                word = strip_html(item.get("word"))
                if not word:
                    continue
                rank += 1
                out.append(self._make(
                    item_id=word,
                    title=word,
                    url=item.get("rawUrl") or item.get("url") or f"https://www.baidu.com/s?wd={quote(word)}",
                    summary=strip_html(item.get("desc"))[:240],
                    views=to_int(item.get("hotScore")),
                    rank=rank,
                    extra={"hot_tag": item.get("hotTag") or ""},
                ))
        if not out:
            raise CollectorError("百度热搜返回的数据为空")
        return self._cap(out)