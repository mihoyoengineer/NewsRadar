"""热榜类采集器：抖音热榜、B站热搜、腾讯热榜、网易热榜。"""
from __future__ import annotations

from urllib.parse import quote

from ..util import parse_datetime, strip_html, to_int
from .base import BaseCollector, CollectorError, RawArticle, register


@register("douyin_hot")
class DouyinHotCollector(BaseCollector):
    is_hot_board = True
    endpoint = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url)
        rows = payload.get("word_list") if isinstance(payload, dict) else None
        if not rows:
            raise CollectorError("抖音热榜返回的数据为空")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            word = strip_html(row.get("word"))
            if not word:
                continue
            out.append(self._make(
                item_id=str(row.get("sentence_id") or word),
                title=word,
                url=f"https://www.douyin.com/search/{quote(word)}",
                views=to_int(row.get("hot_value")),
                rank=idx,
                extra={"label": row.get("label")},
            ))
        if not out:
            raise CollectorError("抖音热榜解析结果为空")
        return self._cap(out)


@register("bilibili_hot")
class BilibiliHotCollector(BaseCollector):
    is_hot_board = True
    endpoint = "https://api.bilibili.com/x/web-interface/search/square?limit=50"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url)
        data = payload.get("data") if isinstance(payload, dict) else None
        rows = ((data or {}).get("trending") or {}).get("list") or []
        if not rows:
            raise CollectorError("B站热搜返回的数据为空")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            keyword = strip_html(row.get("keyword") or row.get("show_name"))
            if not keyword:
                continue
            out.append(self._make(
                item_id=keyword,
                title=keyword,
                url=f"https://search.bilibili.com/all?keyword={quote(keyword)}",
                views=to_int(row.get("heat_score")),
                rank=idx,
            ))
        if not out:
            raise CollectorError("B站热搜解析结果为空")
        return self._cap(out)


@register("tencent_hot")
class TencentHotCollector(BaseCollector):
    """腾讯热榜：全站热点事件榜单，自带热度和摘要。"""

    is_hot_board = True
    endpoint = "https://r.inews.qq.com/gw/event/hot_ranking_list?page_size=50"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url, headers={"Referer": "https://news.qq.com/"})
        if not isinstance(payload, dict) or payload.get("ret") not in (0, "0", None):
            raise CollectorError("腾讯热榜返回异常")
        idlist = payload.get("idlist") or []
        rows = (idlist[0].get("newslist") if idlist and isinstance(idlist[0], dict) else None) or []
        if not rows:
            raise CollectorError("腾讯热榜返回的数据为空")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                continue
            raw_id = str(row.get("id") or "").strip()
            if raw_id.upper().startswith("TIP"):
                continue  # 榜单头部占位提示
            title = strip_html(row.get("title") or row.get("abstract"))
            if not title:
                continue
            link = str(row.get("url") or row.get("surl") or "").strip()
            if not link:
                continue
            ts = parse_datetime(row.get("time") or row.get("publishTime"))
            if ts is None:
                raw_ts = to_int(row.get("timestamp"))
                if raw_ts:
                    ts = raw_ts / 1000.0 if raw_ts > 10_000_000_000 else float(raw_ts)
            hot = row.get("hotEvent") if isinstance(row.get("hotEvent"), dict) else {}
            views = to_int(hot.get("hotScore")) or to_int(row.get("hotScore"))
            rank = to_int(hot.get("ranking")) or to_int(row.get("ranking")) or idx
            out.append(self._make(
                item_id=raw_id or link,
                title=title,
                url=link,
                summary=strip_html(row.get("abstract")),
                published_at=ts,
                views=views,
                rank=rank,
                extra={"source": row.get("source") or row.get("NewsSource") or ""},
            ))
        if not out:
            raise CollectorError("腾讯热榜解析结果为空")
        return self._cap(out)


@register("netease_hot")
class NetEaseHotCollector(BaseCollector):
    """网易热榜：新闻/资讯流量榜，条目带发布时间和摘要。"""

    is_hot_board = True
    endpoint = "https://m.163.com/fe/api/hot/news/flow"

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url, headers={"Referer": "https://m.163.com/"})
        rows = (((payload or {}).get("data") or {}).get("list")) if isinstance(payload, dict) else None
        if not rows:
            raise CollectorError("网易热榜返回的数据为空")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            if not isinstance(row, dict):
                continue
            title = strip_html(row.get("title"))
            if not title:
                continue
            docid = str(row.get("docid") or "").strip()
            link = str(row.get("url") or "").strip()
            if not link and docid:
                link = f"https://m.163.com/news/article/{docid}.html"
            if not link:
                continue
            out.append(self._make(
                item_id=docid or link,
                title=title,
                url=link,
                published_at=parse_datetime(row.get("publishTime")),
                rank=idx,
                extra={"source": row.get("source") or ""},
            ))
        if not out:
            raise CollectorError("网易热榜解析结果为空")
        return self._cap(out)