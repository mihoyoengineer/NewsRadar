"""用户自定义订阅源：手动添加网址/RSS、平台账号登录（Cookie）热榜。

- 预设平台：微博热搜、知乎热榜（需要登录 Cookie，可帮助用户填写）；
- 任意网址：自动识别 RSS / 通用网页列表；
- 所有自定义源写入 config/sources.json（带 custom: true 标记），可在“订阅源”页启停或删除。
"""
from __future__ import annotations

import hashlib
import re
import time

from .collectors import create_collector
from .collectors.base import HttpClient, RawArticle, decode_bytes
from .config import SourceStore
from .models import AUTO_CATEGORY, SourceConfig

# 平台账号登录 / Cookie 预设
PRESET_PLATFORMS: list[dict] = [
    {
        "key": "weibo_hot",
        "name": "微博热搜",
        "kind": "weibo_hot",
        "url": "https://weibo.com/ajax/side/hotSearch",
        "login_url": "https://weibo.com/login.php",
        "category": AUTO_CATEGORY,
        "weight": 0.85,
        "needs_cookie": True,
        "desc": "微博实时热搜榜。网页版接口通常需要登录 Cookie；不填 Cookie 时会自动尝试移动端公开接口，若失败请登录后粘贴 Cookie。",
    },
    {
        "key": "zhihu_hot",
        "name": "知乎热榜",
        "kind": "zhihu_hot",
        "url": "https://www.zhihu.com/api/v3/feed/topstory/hot-lists/total?limit=50&desktop=true",
        "login_url": "https://www.zhihu.com/signin",
        "category": AUTO_CATEGORY,
        "weight": 0.8,
        "needs_cookie": True,
        "desc": "知乎全站热榜（带“万热度”指标）。接口需要登录态，必须先登录知乎并粘贴 Cookie 才能抓取。",
    },
]

KIND_LABELS = {
    "rss": "RSS 订阅",
    "baidu_hot": "百度热榜",
    "toutiao_hot": "头条热榜",
    "douyin_hot": "抖音热榜",
    "bilibili_hot": "B站热搜",
    "tencent_hot": "腾讯热榜",
    "netease_hot": "网易热榜",
    "eastmoney_fast": "东财快讯",
    "yicai": "第一财经",
    "weibo_hot": "微博热搜",
    "zhihu_hot": "知乎热榜",
    "web_list": "网页抓取",
}

COOKIE_HELP_STEPS = (
    "1. 点击下方「打开登录页」，在浏览器里完成登录（微博 / 知乎 官网）。",
    "2. 登录成功后按 F12 打开开发者工具，切到「网络 / Network」面板并刷新页面。",
    "3. 点击列表里任意一个对目标域名的请求（例如 hotSearch、hot-lists）。",
    "4. 在「请求标头 / Request Headers」中找到 Cookie 一行，复制冒号后面的整段内容。",
    "5. 粘贴到下面的输入框，点击「测试抓取」，成功后再「保存并启用」。",
)

_URL_RE = re.compile(r"^https?://[^\s]+$", re.I)


def preset_by_key(key: str) -> dict | None:
    for p in PRESET_PLATFORMS:
        if p["key"] == key:
            return p
    return None


def _new_custom_id(store: SourceStore, kind: str, name: str, url: str) -> str:
    base = hashlib.sha1(f"{kind}|{name}|{url}|{time.time()}".encode("utf-8")).hexdigest()[:8]
    sid = f"custom_{base}"
    existing = {s.id for s in store.sources}
    while sid in existing:
        base = hashlib.sha1(f"{sid}|{time.time()}".encode("utf-8")).hexdigest()[:8]
        sid = f"custom_{base}"
    return sid


def add_custom_source(
    store: SourceStore,
    *,
    name: str,
    kind: str,
    url: str,
    category: str = AUTO_CATEGORY,
    weight: float = 0.7,
    options: dict | None = None,
    enabled: bool = True,
) -> tuple[SourceConfig, bool]:
    """添加自定义源；如果已存在同类型/同网址的自定义源则更新它。返回 (source, created)。"""
    name = (name or "").strip()
    url = (url or "").strip()
    if not name:
        raise ValueError("请填写订阅源名称")
    if not _URL_RE.match(url):
        raise ValueError("网址需要以 http:// 或 https:// 开头")
    weight = min(1.0, max(0.0, float(weight)))

    existing: SourceConfig | None = None
    for s in store.sources:
        if not s.custom:
            continue
        if (kind in ("weibo_hot", "zhihu_hot") and s.kind == kind) or (s.url and s.url == url):
            existing = s
            break

    if existing is not None:
        existing.name = name
        existing.url = url
        existing.category = category or AUTO_CATEGORY
        existing.weight = weight
        existing.enabled = enabled
        if options is not None:
            existing.options = dict(options)
        store.save()
        return existing, False

    src = SourceConfig(
        id=_new_custom_id(store, kind, name, url),
        name=name,
        kind=kind,
        url=url,
        category=category or AUTO_CATEGORY,
        weight=weight,
        enabled=enabled,
        interval=None,
        options=dict(options or {}),
        custom=True,
    )
    store.sources.append(src)
    store.save()
    return src, True


def remove_custom_source(store: SourceStore, source_id: str) -> bool:
    """删除一个自定义源（内置源不允许删除）。"""
    for i, s in enumerate(store.sources):
        if s.id == source_id and s.custom:
            del store.sources[i]
            store.save()
            return True
    return False


def header_options(cookie: str = "", user_agent: str = "", referer: str = "", include: str = "",
                   exclude: str = "") -> dict:
    """把用户在界面填写的 Cookie/筛选条件整理成 SourceConfig.options。"""
    opts: dict = {}
    if cookie.strip():
        opts["cookie"] = cookie.strip()
    if user_agent.strip():
        opts["user_agent"] = user_agent.strip()
    if referer.strip():
        opts["referer"] = referer.strip()
    if include.strip():
        opts["include"] = include.strip()
    if exclude.strip():
        opts["exclude"] = exclude.strip()
    return opts


def detect_url_kind(url: str, http: HttpClient, options: dict | None = None) -> tuple[str, str]:
    """探测一个网址是 RSS 订阅还是普通网页。返回 (kind, 说明)。"""
    headers = {}
    opts = options or {}
    if opts.get("cookie"):
        headers["Cookie"] = str(opts["cookie"]).strip()
    resp = http.get(url, headers=headers or None)
    text = decode_bytes(resp.body, resp.headers.get("Content-Type", ""), None)
    head = text[:4096].lower()
    if "<rss" in head or "<feed" in head or "<rdf" in head:
        return "rss", "识别为 RSS / Atom 订阅源"
    return "web_list", "识别为普通网页，将抓取页面内的链接标题"


def test_source(source: SourceConfig, http: HttpClient, max_items: int = 8) -> tuple[bool, str, list[RawArticle]]:
    """试抓一个自定义源，返回 (是否成功, 说明, 前几条样本)。"""
    try:
        collector = create_collector(source, http, max_items=max_items)
        items = collector.fetch()
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}", []
    if not items:
        return False, "连接成功，但没有解析到任何条目", []
    return True, f"成功抓取 {len(items)} 条（以下为前 {min(len(items), 5)} 条预览）", items


def build_candidate(
    *,
    name: str,
    kind: str,
    url: str,
    category: str = AUTO_CATEGORY,
    weight: float = 0.7,
    options: dict | None = None,
) -> SourceConfig:
    """构造一个尚未保存的临时 SourceConfig，用于“测试抓取”。"""
    return SourceConfig(
        id="preview",
        name=(name or "预览").strip(),
        kind=kind,
        url=(url or "").strip(),
        category=category or AUTO_CATEGORY,
        weight=float(weight),
        enabled=True,
        options=dict(options or {}),
        custom=True,
    )