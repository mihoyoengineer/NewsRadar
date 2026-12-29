"""今日头条热榜采集器：https://www.toutiao.com/hot-event/hot-board/ 公开 JSON。"""
from __future__ import annotations

from urllib.parse import quote

from ..models import Category
from ..util import strip_html, to_int
from .base import BaseCollector, CollectorError, RawArticle, register


@register("toutiao_hot")
class ToutiaoHotCollector(BaseCollector):
    is_hot_board = True
    endpoint = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"

    # 头条 ItInterestCategory 字段（字符串形式的列表）到本程序类别的映射
    CATEGORY_MAP: tuple[tuple[str, str], ...] = (
        ("finance", Category.FINANCE.value),
        ("technology", Category.TECH.value),
        ("international", Category.POLICY.value),
        ("military", Category.POLICY.value),
        ("taiwan", Category.POLICY.value),
        ("education", Category.SOCIETY.value),
        ("health", Category.SOCIETY.value),
        ("car", Category.TECH.value),
        ("sports", Category.OTHER.value),
        ("entertainment", Category.OTHER.value),
    )

    def _category_from(self, raw) -> str | None:
        text = str(raw or "").lower()
        for key, cat in self.CATEGORY_MAP:
            if key in text:
                return cat
        return None

    def fetch(self) -> list[RawArticle]:
        url = self.options.get("url") or self.source.url or self.endpoint
        payload = self.http.get_json(url)
        rows = payload.get("data") if isinstance(payload, dict) else None
        if not rows:
            raise CollectorError("今日头条热榜返回的数据为空")

        out: list[RawArticle] = []
        for idx, row in enumerate(rows, start=1):
            title = strip_html(row.get("Title"))
            if not title:
                continue
            out.append(self._make(
                item_id=str(row.get("ClusterIdStr") or row.get("ClusterId") or title),
                title=title,
                url=row.get("Url") or f"https://www.toutiao.com/search/?keyword={quote(title)}",
                views=to_int(row.get("HotValue")),
                rank=idx,
                category_hint=self._category_from(row.get("InterestCategory")),
                extra={"label": row.get("Label") or ""},
            ))
        if not out:
            raise CollectorError("今日头条热榜解析结果为空")
        return self._cap(out)