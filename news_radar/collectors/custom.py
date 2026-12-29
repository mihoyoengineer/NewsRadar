"""用户自定义采集器：通用网页列表、微博热搜、知乎热榜（支持 Cookie）。

- web_list：抓取任意网页，抽取页面里的 <a> 链接标题（适合榜单页/新闻列表页）；
- weibo_hot：微博热搜（优先网页版接口，失败时回退移动端公开接口；登录后可填 Cookie）；
- zhihu_hot：知乎热榜（需要登录 Cookie）。
"""
from __future__ import annotations

import re
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

from ..util import strip_html, to_int
from .base import BaseCollector, CollectorError, HttpError, RawArticle, register

_NAV_WORDS = {
    "首页", "登录", "注册", "更多", "下载", "关于我们", "联系我们", "隐私政策", "用户协议",
    "服务条款", "意见反馈", "客户端", "网站地图", "帮助中心", "English", "中文", "APP下载",
    "立即登录", "免费注册", "查看更多", "加载更多", "上一页", "下一页", "返回顶部",
}


class _LinkParser(HTMLParser):
    """从 HTML 中提取 <a href> 链接及其文本。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "a":
            attrs_map = dict(attrs)
            href = (attrs_map.get("href") or "").strip()
            self._href = href or None
            self._text = []

    def handle_data(self, data):
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag):
        if tag.lower() == "a" and self._href is not None:
            text = strip_html("".join(self._text))
            self.links.append((self._href, text))
            self._href = None
            self._text = []


@register("web_list")
class WebListCollector(BaseCollector):
    """通用网页列表采集：把页面上的链接标题当作榜单条目。"""

    def fetch(self) -> list[RawArticle]:
        if not self.source.url:
            raise CollectorError("未配置网页地址")
        headers = self.request_headers()
        html_text = self.http.get_text(self.source.url, headers=headers or None)
        parser = _LinkParser()
        try:
            parser.feed(html_text)
        except Exception as exc:  # noqa: BLE001
            raise CollectorError(f"网页解析失败: {exc}") from exc

        base_host = urlsplit(self.source.url).netloc
        include = str(self.options.get("include") or "").strip().lower()
        exclude = str(self.options.get("exclude") or "").strip().lower()
        out: list[RawArticle] = []
        seen_titles: set[str] = set()
        seen_urls: set[str] = set()
        for href, text in parser.links:
            if not text or len(text) < 6 or text in _NAV_WORDS:
                continue
            low_href = href.lower()
            if low_href.startswith(("javascript:", "mailto:", "#", "tel:")) or not href:
                continue
            url = urljoin(self.source.url, href)
            if not url.startswith(("http://", "https://")):
                continue
            if include and include not in url.lower() and include not in text.lower():
                continue
            if exclude and (exclude in url.lower() or exclude in text.lower()):
                continue
            # 过滤站内导航/栏目链接：标题过短或明显是站点名
            if len(text) > 120:
                text = text[:120].rstrip()
            key_title = text.strip().lower()
            if key_title in seen_titles or url in seen_urls:
                continue
            seen_titles.add(key_title)
            seen_urls.add(url)
            out.append(self._make(
                item_id=url,
                title=text[:200],
                url=url,
                rank=len(out) + 1,
            ))
            if self.max_items and len(out) >= self.max_items:
                break
        if not out:
            hint = "；可尝试填写“链接包含”关键词缩小范围" if not include else "；请检查“链接包含”关键词"
            raise CollectorError(f"网页中没有找到可用的链接标题（{base_host}）{hint}")
        return out


@register("weibo_hot")
class WeiboHotCollector(BaseCollector):
    """微博热搜榜：网页版接口（可带 Cookie）→ 移动端公开接口兜底。"""

    is_hot_board = True
    default_url = "https://weibo.com/ajax/side/hotSearch"
    mobile_url = (
        "https://m.weibo.cn/api/container/getIndex"
        "?containerid=106003type%3D25%26t%3D3%26disable_hot%3D1%26filter_type%3Drealtimehot"
    )

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.default_url
        headers = self.request_headers()
        payload = None
        errors: list[str] = []
        try:
            payload = self.http.get_json(url, headers=headers or None)
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
        rows = []
        if isinstance(payload, dict):
            rows = ((payload.get("data") or {}).get("realtime")) or []

        if rows:
            out: list[RawArticle] = []
            for idx, row in enumerate(rows, start=1):
                word = strip_html(row.get("word") or row.get("note") or row.get("word_scheme"))
                if not word:
                    continue
                rank = to_int(row.get("realpos")) or idx
                out.append(self._make(
                    item_id=f"weibo_{word}",
                    title=word[:200],
                    url=f"https://s.weibo.com/weibo?q={quote('#' + word + '#')}",
                    views=to_int(row.get("num")),
                    rank=rank,
                ))
            if out:
                return self._cap(out)

        # 网页接口失败（常见：未登录 / Cookie 失效）→ 尝试移动端公开接口
        try:
            mob = self.http.get_json(self.mobile_url, headers=headers or None)
            cards = (((mob.get("data") or {}).get("cards") or []) if isinstance(mob, dict) else [])
            group = []
            for card in cards:
                group.extend(card.get("card_group") or [])
            out = []
            for idx, row in enumerate(group, start=1):
                word = strip_html(row.get("desc") or row.get("desc1"))
                if not word:
                    continue
                out.append(self._make(
                    item_id=f"weibo_{word}",
                    title=word[:200],
                    url=f"https://s.weibo.com/weibo?q={quote('#' + word + '#')}",
                    views=to_int(row.get("desc_extr")),
                    rank=idx,
                ))
            if out:
                return self._cap(out)
        except (HttpError, CollectorError) as exc:
            errors.append(str(exc))

        detail = "；".join(errors[-1:]) if errors else "接口返回为空"
        raise CollectorError(
            "微博热搜抓取失败，可能需要登录 Cookie（订阅源 → 平台账号登录 → 微博热搜）。"
            f"底层信息：{detail[:120]}"
        )


@register("zhihu_hot")
class ZhihuHotCollector(BaseCollector):
    """知乎热榜：需要登录 Cookie（options.cookie）。"""

    is_hot_board = True
    default_url = "https://www.zhihu.com/api/v3/feed/topstory/hot-lists/total?limit=50&desktop=true"

    def fetch(self) -> list[RawArticle]:
        cookie = str(self.options.get("cookie") or "").strip()
        if not cookie:
            raise CollectorError("知乎热榜需要登录 Cookie：请在「订阅源 → 平台账号登录 → 知乎热榜」填写 Cookie")
        url = self.options.get("url") or self.source.url or self.default_url
        try:
            payload = self.http.get_json(url, headers=self.request_headers() or None)
        except HttpError as exc:
            raise CollectorError(
                f"知乎热榜请求失败（Cookie 可能已过期）：{str(exc)[:100]}"
            ) from exc
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not rows:
            raise CollectorError("知乎热榜返回为空（Cookie 可能无效或已过期，请重新登录获取）")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            target = row.get("target") or {}
            title = strip_html(target.get("title"))
            if not title:
                continue
            qid = str(target.get("id") or "").strip()
            link = f"https://www.zhihu.com/question/{qid}" if qid else (target.get("url") or "")
            detail = str(row.get("detail_text") or "")
            m = re.search(r"([\d.]+)\s*万", detail)
            views = None
            if m:
                views = int(float(m.group(1)) * 10_000)
            else:
                views = to_int(re.sub(r"[^\d]", "", detail)) if detail else None
            out.append(self._make(
                item_id=f"zhihu_{qid or title}",
                title=title[:200],
                url=link,
                summary=strip_html(row.get("description") or target.get("excerpt") or "")[:200],
                views=views,
                rank=idx,
            ))
        if not out:
            raise CollectorError("知乎热榜解析结果为空")
        return self._cap(out)