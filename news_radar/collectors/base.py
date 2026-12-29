"""采集器基础设施：HTTP 客户端、原始文章结构、采集器基类与注册表。"""
from __future__ import annotations

import gzip
import json
import logging
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..models import SourceConfig

log = logging.getLogger(__name__)

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class HttpError(Exception):
    """网络请求失败。"""


class CollectorError(Exception):
    """采集/解析失败（例如接口改版、数据为空）。"""


@dataclass
class HttpResponse:
    status: int
    url: str
    headers: dict
    body: bytes


def decode_bytes(raw: bytes, content_type: str = "", forced: str | None = None) -> str:
    """按 Content-Type / meta 声明 / 常见编码顺序解码字节串。"""
    candidates: list[str] = []
    if forced:
        candidates.append(forced)
    m = re.search(r"charset\s*=\s*[\"']?([\w-]+)", content_type or "", re.I)
    if m:
        candidates.append(m.group(1))
    head = raw[:4096].decode("ascii", "ignore")
    m2 = re.search(r"charset\s*=\s*[\"']?([\w-]+)", head, re.I)
    if m2:
        candidates.append(m2.group(1))
    candidates += ["utf-8", "gb18030"]
    for enc in candidates:
        enc_l = enc.lower()
        if enc_l in ("gb2312", "gbk", "gb-2312"):
            enc_l = "gb18030"
        try:
            return raw.decode(enc_l)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", "replace")


class HttpClient:
    """基于标准库 urllib 的 HTTP 客户端：带 UA、超时、重试、gzip 解压、编码探测。"""

    def __init__(self, timeout: float = 15.0, retries: int = 2, user_agent: str = DEFAULT_UA,
                 max_bytes: int = 8 * 1024 * 1024):
        self.timeout = timeout
        self.retries = retries
        self.user_agent = user_agent
        self.max_bytes = max_bytes

    # ------------------------------------------------------------------
    def get(self, url: str, params: dict | None = None, headers: dict | None = None,
            timeout: float | None = None) -> HttpResponse:
        full = url
        if params:
            sep = "&" if "?" in url else "?"
            full = f"{url}{sep}{urllib.parse.urlencode(params)}"
        hdrs = {
            "User-Agent": self.user_agent,
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "close",
        }
        if headers:
            hdrs.update(headers)

        last_exc: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                req = urllib.request.Request(full, headers=hdrs)
                with urllib.request.urlopen(req, timeout=timeout or self.timeout) as resp:
                    raw = resp.read(self.max_bytes)
                    raw = self._decompress(raw, resp.headers.get("Content-Encoding", ""))
                    return HttpResponse(
                        status=getattr(resp, "status", 200),
                        url=resp.geturl(),
                        headers=dict(resp.headers.items()),
                        body=raw,
                    )
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code < 500 and exc.code != 429:
                    break  # 4xx 重试没意义
            except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
                last_exc = exc
            if attempt < self.retries:
                time.sleep(0.6 * (attempt + 1))

        host = urllib.parse.urlsplit(full).netloc
        raise HttpError(f"请求 {host} 失败: {last_exc}")

    @staticmethod
    def _decompress(raw: bytes, encoding: str) -> bytes:
        enc = (encoding or "").lower()
        if "gzip" in enc:
            try:
                return gzip.decompress(raw)
            except OSError:
                return raw
        if "deflate" in enc:
            try:
                return zlib.decompress(raw)
            except zlib.error:
                try:
                    return zlib.decompress(raw, -zlib.MAX_WBITS)
                except zlib.error:
                    return raw
        return raw

    def get_text(self, url: str, params: dict | None = None, encoding: str | None = None,
                 headers: dict | None = None, timeout: float | None = None) -> str:
        resp = self.get(url, params=params, headers=headers, timeout=timeout)
        return decode_bytes(resp.body, resp.headers.get("Content-Type", ""), encoding)

    def get_json(self, url: str, params: dict | None = None, headers: dict | None = None,
                 timeout: float | None = None):
        text = self.get_text(url, params=params, headers=headers, timeout=timeout)
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise CollectorError(f"返回内容不是合法 JSON: {exc}") from exc


# ----------------------------------------------------------------------
# 采集器基类与注册表
# ----------------------------------------------------------------------
COLLECTOR_REGISTRY: dict[str, type["BaseCollector"]] = {}


def register(kind: str):
    """装饰器：把采集器类注册到 COLLECTOR_REGISTRY。"""

    def deco(cls: type["BaseCollector"]) -> type["BaseCollector"]:
        cls.kind = kind
        COLLECTOR_REGISTRY[kind] = cls
        return cls

    return deco


@dataclass
class RawArticle:
    """采集器输出的原始条目（尚未分类、去重、评分）。"""

    title: str
    url: str
    source_id: str
    source_name: str
    item_id: str | None = None
    summary: str = ""
    published_at: float | None = None
    views: int | None = None
    comments: int | None = None
    rank: int | None = None
    category_hint: str | None = None
    extra: dict = field(default_factory=dict)


class BaseCollector(ABC):
    """所有采集器的基类。新增数据源时继承它并用 @register("kind") 注册即可。"""

    kind = "base"
    is_hot_board = False  # 热榜类采集器置 True：条目没有发布时间，用“最后上榜时间”算新鲜度

    def __init__(self, source: SourceConfig, http: HttpClient, max_items: int = 60):
        self.source = source
        self.http = http
        self.max_items = max_items
        self.options = source.options or {}

    @abstractmethod
    def fetch(self) -> list[RawArticle]:
        """抓取并解析，返回原始条目列表；失败时抛出异常。"""

    def request_headers(self) -> dict:
        """自定义源的附加请求头：支持 options.cookie / user_agent / referer / headers。"""
        headers: dict[str, str] = {}
        opts = self.options or {}
        raw = opts.get("headers")
        if isinstance(raw, dict):
            headers.update({str(k): str(v) for k, v in raw.items() if str(k).strip()})
        if opts.get("cookie"):
            headers["Cookie"] = str(opts["cookie"]).strip()
        if opts.get("user_agent"):
            headers["User-Agent"] = str(opts["user_agent"]).strip()
        if opts.get("referer"):
            headers["Referer"] = str(opts["referer"]).strip()
        return headers

    def _make(self, **kwargs) -> RawArticle:
        kwargs.setdefault("source_id", self.source.id)
        kwargs.setdefault("source_name", self.source.name)
        return RawArticle(**kwargs)

    def _cap(self, items: list[RawArticle]) -> list[RawArticle]:
        return items[: self.max_items] if self.max_items else items