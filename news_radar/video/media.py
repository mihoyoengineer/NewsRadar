"""原文配图 / 视频素材抓取：只使用来源文章页公开的图片与视频地址。

- 图片：下载后校验像素尺寸、比例与体积，过滤图标/二维码/广告位；
- 视频：仅处理可直接下载的 mp4 源（不解析加密流），用 FFmpeg 抽首帧作为画面素材；
- 所有文件按 URL 哈希缓存到 data/articles_cache/media/，版权归原媒体所有，画面会标注“图源”。
"""
from __future__ import annotations

import base64
import hashlib
import html as _html
import json
import re
import struct
import subprocess
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import paths
from .article import UA

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_VIDEO_BYTES = 14 * 1024 * 1024
MIN_IMAGE_W = 480
MIN_IMAGE_H = 240
MIN_IMAGE_BYTES = 10 * 1024

_BAD_URL_WORDS = (
    "logo", "icon", "avatar", "sprite", "qrcode", "erweima", "ewm", "blank.", "spacer",
    "pixel.", "tracking", "advert", "/ads/", "loading.", "placeholder", "default_",
)


# ------------------------------------------------------------------ 图片尺寸（纯标准库解析头信息）
def image_size(data: bytes) -> tuple[int, int]:
    """返回 (width, height)，解析失败返回 (0, 0)。支持 PNG / JPEG / GIF / WEBP。"""
    if len(data) < 24:
        return 0, 0
    try:
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            w, h = struct.unpack(">II", data[16:24])
            return int(w), int(h)
        if data[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", data[6:10])
            return int(w), int(h)
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            chunk = data[12:16]
            if chunk == b"VP8X" and len(data) >= 30:
                w = 1 + int.from_bytes(data[24:27], "little")
                h = 1 + int.from_bytes(data[27:30], "little")
                return w, h
            if chunk == b"VP8 " and len(data) >= 30:
                # frame tag(3) + start code(3) + 2 bytes w/h
                pos = data.find(b"\x9d\x01\x2a", 20, 40)
                if pos > 0 and len(data) >= pos + 5:
                    w = struct.unpack("<H", data[pos + 3:pos + 5])[0] & 0x3FFF
                    h = struct.unpack("<H", data[pos + 5:pos + 7])[0] & 0x3FFF
                    return int(w), int(h)
            if chunk == b"VP8L" and len(data) >= 25:
                b = data[21:25]
                val = b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24)
                w = (val & 0x3FFF) + 1
                h = ((val >> 14) & 0x3FFF) + 1
                return int(w), int(h)
        if data[:2] == b"\xff\xd8":
            i = 2
            n = len(data)
            while i < n - 9:
                if data[i] != 0xFF:
                    i += 1
                    continue
                while i < n and data[i] == 0xFF:
                    i += 1
                if i >= n:
                    break
                marker = data[i]
                i += 1
                if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
                    continue
                if i + 2 > n:
                    break
                seg_len = struct.unpack(">H", data[i:i + 2])[0]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    if i + 7 <= n:
                        h, w = struct.unpack(">HH", data[i + 3:i + 7])
                        return int(w), int(h)
                i += max(2, seg_len)
    except Exception:  # noqa: BLE001
        pass
    return 0, 0


def _ext_from_mime(ctype: str, url: str = "") -> str:
    c = (ctype or "").lower()
    if "png" in c:
        return ".png"
    if "webp" in c:
        return ".webp"
    if "gif" in c:
        return ".gif"
    if "jpeg" in c or "jpg" in c:
        return ".jpg"
    path = urllib.parse.urlparse(url).path.lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".gif"):
        if path.endswith(ext):
            return ".jpg" if ext == ".jpeg" else ext
    return ".jpg"


def _cache_file(cache_root: Path, sub: str, url: str, ext: str) -> Path:
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return cache_root / sub / f"{key}{ext}"


def _is_bad_url(url: str) -> bool:
    low = (url or "").lower()
    return any(w in low for w in _BAD_URL_WORDS) or low.endswith(".svg") or low.endswith(".ico")


def _download_bytes(url: str, timeout: float, max_bytes: int, referer: str = "") -> tuple[bytes, str]:
    headers = {"User-Agent": UA, "Accept": "image/avif,image/webp,image/*,video/*,*/*;q=0.6"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=max(2.0, float(timeout))) as resp:
        ctype = resp.headers.get("Content-Type", "") or ""
        if ctype and ctype.lower().startswith(("text/html", "application/json")):
            raise ValueError(f"非媒体内容（{ctype[:30]}）")
        raw = resp.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise ValueError("文件过大")
        return raw, ctype


# ------------------------------------------------------------------ 图片下载
def download_image(url: str, cache_root: Path, timeout: float = 6.0, referer: str = "") -> dict | None:
    if _is_bad_url(url):
        return None
    # 先尝试命中缓存（不同扩展名都检查一下）
    sub = "media"
    for ext in (".jpg", ".png", ".webp", ".gif"):
        p = _cache_file(cache_root, sub, url, ext)
        if p.exists() and p.stat().st_size >= MIN_IMAGE_BYTES:
            data = p.read_bytes()
            w, h = image_size(data)
            if _valid_image_dims(w, h):
                return {"kind": "image", "path": str(p), "poster": str(p), "url": url, "width": w, "height": h}
    try:
        raw, ctype = _download_bytes(url, timeout, MAX_IMAGE_BYTES, referer)
    except Exception:  # noqa: BLE001
        return None
    if len(raw) < MIN_IMAGE_BYTES or "svg" in ctype.lower():
        return None
    w, h = image_size(raw)
    if not _valid_image_dims(w, h):
        return None
    ext = _ext_from_mime(ctype, url)
    p = _cache_file(cache_root, sub, url, ext)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
    except OSError:
        return None
    return {"kind": "image", "path": str(p), "poster": str(p), "url": url, "width": w, "height": h}


def _valid_image_dims(w: int, h: int) -> bool:
    if w < MIN_IMAGE_W or h < MIN_IMAGE_H:
        return False
    ratio = w / max(1, h)
    return 0.48 <= ratio <= 2.8


# ------------------------------------------------------------------ 视频下载（mp4 源）
def _url_looks_video(url: str) -> bool:
    low = (url or "").lower()
    if any(x in low for x in (".m3u8", ".mpd", ".flv", ".ts?")):
        return False
    path = urllib.parse.urlparse(low).path
    return path.endswith((".mp4", ".m4v", ".webm")) or "video" in low


def download_video(url: str, cache_root: Path, timeout: float = 8.0, referer: str = "", ffmpeg: str = "") -> dict | None:
    if not _url_looks_video(url):
        return None
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()
    vid_path = cache_root / "media" / f"{key}.mp4"
    poster_path = cache_root / "media" / f"{key}_poster.jpg"
    if poster_path.exists() and poster_path.stat().st_size >= MIN_IMAGE_BYTES:
        data = poster_path.read_bytes()
        w, h = image_size(data)
        if w >= 320 and h >= 180:
            return {"kind": "video", "path": str(vid_path) if vid_path.exists() else "",
                    "poster": str(poster_path), "url": url, "width": w, "height": h}
    if not vid_path.exists():
        try:
            raw, ctype = _download_bytes(url, timeout, MAX_VIDEO_BYTES, referer)
        except Exception:  # noqa: BLE001
            return None
        if len(raw) < 60 * 1024 or ("html" in ctype.lower()):
            return None
        # 简单校验容器魔数（ISO BMFF 的 ftyp 在偏移 4）
        if raw[4:8] not in (b"ftyp", b"moov", b"mdat", b"webm", b"free"):
            return None
        try:
            vid_path.parent.mkdir(parents=True, exist_ok=True)
            vid_path.write_bytes(raw)
        except OSError:
            return None
    if not ffmpeg:
        return None
    try:
        vid_path.parent.mkdir(parents=True, exist_ok=True)
        for ss in ("0.8", "0"):
            cmd = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-ss", ss, "-i", str(vid_path),
                   "-frames:v", "1", "-vf", "scale=1280:-2", str(poster_path)]
            subprocess.run(cmd, capture_output=True, timeout=25)
            if poster_path.exists() and poster_path.stat().st_size >= MIN_IMAGE_BYTES:
                w, h = image_size(poster_path.read_bytes())
                if w >= 320 and h >= 180:
                    return {"kind": "video", "path": str(vid_path), "poster": str(poster_path),
                            "url": url, "width": w, "height": h}
                poster_path.unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass
    return None


_STOCK_WORDS = (
    "699pic", "nipic", "58pic", "ooopic", "51miz", "tukuppt", "zcool", "vcg", "veer",
    "shutterstock", "dreamstime", "gettyimages", "quanjing", "stock.", "千图", "千库", "包图",
    "摄图", "站酷", "视觉中国", "素材",
)
_STOP_TERMS = {"宣布", "发布", "官方", "回应", "最新", "视频", "消息", "发生", "记者", "新闻",
               "中国", "进行", "表示", "什么", "怎么", "为何", "情况", "刚刚", "今天", "今日", "热点"}


def _domain(url: str) -> str:
    try:
        host = urllib.parse.urlparse(url).hostname or ""
        return host[4:] if host.startswith("www.") else host
    except Exception:  # noqa: BLE001
        return ""


def _query_terms(title: str) -> list[str]:
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", " ", str(title or ""))
    terms: list[str] = []
    for chunk in s.split():
        if len(chunk) >= 2 and chunk not in _STOP_TERMS and len(chunk) <= 8:
            terms.append(chunk)
        for i in range(max(0, len(chunk) - 1)):
            bg = chunk[i:i + 2]
            if len(bg) == 2 and bg not in _STOP_TERMS and not bg.isascii():
                terms.append(bg)
    # 去重、长词优先
    out: list[str] = []
    for t in sorted(set(terms), key=lambda x: (-len(x), x)):
        if t not in out:
            out.append(t)
    return out[:12]


def _primary_entity(title: str) -> str:
    s = re.sub(r"^[^\w\u4e00-\u9fff]+", "", str(title or "").strip())
    m = re.match(r"[A-Za-z0-9]+[\u4e00-\u9fff]?", s)
    if m:
        return m.group(0)
    return s[:2]


def _key_action(title: str) -> str:
    """提取标题末尾最有辨识度的双字动作词（如 断交 / 辟谣 / 战争 / 落户），用于严格校验图片相关性。"""
    generic = {"发布", "宣布", "回应", "视频", "最新", "曝光", "官方", "通报", "消息", "热点",
               "新闻", "开始", "结束", "举行", "启动", "来了", "什么", "怎么", "为何", "情况",
               "发生", "呼吁", "新规", "政策", "通知", "公告", "方案", "办法", "细则", "标准"}
    primary = _primary_entity(title)
    s = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]+", "|", str(title or ""))
    for w in generic:
        s = s.replace(w, "|")
    for part in reversed([p for p in s.split("|") if p]):
        if primary and part.startswith(primary):
            part = part[len(primary):]
        part = re.sub(r"[A-Za-z0-9]+", "", part)
        if len(part) >= 2:
            return part[-2:] if part[-2:] != primary else ""
    return ""


def search_web_images(query: str, limit: int = 8, timeout: float = 8.0) -> list[dict]:
    """必应图片搜索（公开结果页）→ 与查询严格相关的候选图片（url / title / 来源页）。

    为避免张冠李戴，结果标题必须同时包含事件主体（前 2 字/词）与末尾核心动作词。
    """
    q = str(query or "").strip()
    if not q:
        return []
    primary = _primary_entity(q)
    action = _key_action(q)
    try:
        url = "https://cn.bing.com/images/search?q=" + urllib.parse.quote(q) + "&form=HDRSC2&first=1&mkt=zh-CN"
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
        raw = urllib.request.urlopen(req, timeout=max(3.0, float(timeout))).read().decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return []
    blocks = re.findall(r'class="iusc"[^>]+m="([^"]+)"', raw)
    found: list[tuple[int, int, dict]] = []
    for idx, block in enumerate(blocks):
        try:
            d = json.loads(_html.unescape(block))
        except Exception:  # noqa: BLE001
            continue
        murl = str(d.get("murl") or "").strip()
        purl = str(d.get("purl") or "").strip()
        t = str(d.get("t") or "").strip()
        if not murl.startswith(("http://", "https://")):
            continue
        low = (murl + " " + purl).lower()
        if any(w in low for w in _STOCK_WORDS) or _is_bad_url(murl):
            continue
        if primary and primary not in t:
            continue
        if action and action not in t:
            continue
        news_bonus = 2 if any(k in purl.lower() for k in (
            "sina", "qq.com", "163.com", "ifeng", "chinanews", "people", "xinhua", "cctv",
            "thepaper", "jiemian", "yicai", "huanqiu", "guancha", "gov.cn", "nbd.com")) else 0
        found.append((news_bonus, -idx, {"url": murl, "title": t, "purl": purl}))
    found.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out: list[dict] = []
    seen: set[str] = set()
    for _, _, item in found:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        out.append(item)
        if len(out) >= limit:
            break
    return out


def _unwrap_bing_url(href: str) -> str:
    """解析必应跳转链接（/ck/a?...&u=a1<base64>），普通链接原样返回。"""
    h = _html.unescape(str(href or "").strip())
    if "bing.com/ck/a" not in h:
        return h
    try:
        q = urllib.parse.parse_qs(urllib.parse.urlparse(h).query)
        u = (q.get("u") or [""])[0]
        if u.startswith("a1"):
            b64 = u[2:]
            b64 += "=" * (-len(b64) % 4)
            real = base64.urlsafe_b64decode(b64.encode("ascii")).decode("utf-8", "ignore")
            if real.startswith(("http://", "https://")):
                return real
    except Exception:  # noqa: BLE001
        pass
    return h


# 网页搜索图片兜底时优先取的新闻媒体域名
_NEWS_DOMAINS = (
    "news.cn", "xinhuanet.com", "people.com.cn", "peopleapp.com", "sina.com.cn", "sina.cn",
    "qq.com", "163.com", "ifeng.com", "chinanews.com", "cctv.com", "gmw.cn", "thepaper.cn",
    "jiemian.com", "yicai.com", "nbd.com.cn", "eastmoney.com", "huanqiu.com", "guancha.cn",
    "cnr.cn", "chinadaily.com.cn", "cnnb.com.cn", "piyao.org.cn", "toutiao.com", "gov.cn",
)
# 网页搜索图片兜底时跳过的非文章站点（视频/百科/问答/社交）
_SKIP_WEB_DOMAINS = (
    "baike.", "zhihu.com", "tieba.baidu", "weibo.", "douyin.com", "bilibili.com",
    "youtube.com", "ixigua.com", "kuaishou.com", "xiaohongshu.com", "bing.com",
    "microsoft.com", "msn.cn", "so.com", "sogou.com", "baidu.com",
)


def _title_relevant(title: str, query: str) -> bool:
    """网页搜索结果标题是否与事件高度相关：必须含事件主体，并尽量覆盖核心动作/关键词。

    例：查询“古巴宣布与美国断交” → 标题“古巴宣布与美国断绝外交关系”
    主体“古巴”在标题中，动作“断交”两字在“断绝外交关系”里按顺序出现，判定相关；
    而只提到“古巴”却讲其他事情的标题，关键词重合不足会被淘汰。
    """
    t = re.sub(r"\s+", "", str(title or ""))
    q = str(query or "")
    primary = _primary_entity(q)
    if not primary or primary not in t:
        return False
    action = _key_action(q)
    if action:
        if action in t:
            return True
        it = iter(t)
        if all(ch in it for ch in action):  # 动作词两字按顺序出现（如 断…交）
            return True
    bigrams = {x for x in _query_terms(q) if len(x) == 2 and not x.isascii()}
    hits = sum(1 for bg in bigrams if bg in t)
    if action:
        return hits >= min(3, max(2, len(bigrams) // 2))
    return hits >= 2


def search_news_articles(query: str, limit: int = 6, timeout: float = 8.0,
                         cache_dir: str | Path | None = None) -> list[dict]:
    """必应网页搜索 → 经过标题相关性校验的新闻文章候选（url / title / domain）。

    结果按“新闻媒体域名、动作词命中、关键词覆盖”排序，并缓存 6 小时避免重复请求。
    """
    q = re.sub(r"\s+", " ", str(query or "")).strip()
    if not q:
        return []
    root = Path(cache_dir) if cache_dir else paths.articles_cache_dir()
    cpath = root / "web_search" / (hashlib.sha1(q.encode("utf-8")).hexdigest() + ".json")
    cached: list[dict] = []
    if cpath.exists():
        try:
            raw = json.loads(cpath.read_text(encoding="utf-8"))
            if time.time() - float(raw.get("fetched_at") or 0) <= 6 * 3600:
                cached = list(raw.get("items") or [])
        except Exception:  # noqa: BLE001
            cached = []
    if cached:
        return cached[:limit]
    try:
        url = ("https://cn.bing.com/search?q=" + urllib.parse.quote(q)
               + "&setlang=zh-cn&cc=CN&count=20")
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9"})
        raw_html = urllib.request.urlopen(req, timeout=max(3.0, float(timeout))).read().decode("utf-8", "ignore")
    except Exception:  # noqa: BLE001
        return []
    blocks = re.findall(r'<li class="b_algo".*?</li>', raw_html, re.S)
    primary = _primary_entity(q)
    action = _key_action(q)
    scored: list[tuple[int, int, dict]] = []
    for idx, block in enumerate(blocks):
        m = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not m:
            continue
        link = _unwrap_bing_url(m.group(1))
        title = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _html.unescape(m.group(2)))).strip()
        if not link.startswith(("http://", "https://")) or not title:
            continue
        domain = _domain(link)
        low = (link + " " + domain).lower()
        if any(w in low for w in _SKIP_WEB_DOMAINS):
            continue
        if any(x in link.lower() for x in ("/video/", "v.qq.com", "/shipin/", "/live/")):
            continue
        if not _title_relevant(title, q):
            continue
        score = 0
        if any(d in domain for d in _NEWS_DOMAINS):
            score += 4
        if primary and primary in title:
            score += 2
        if action and action in title:
            score += 3
        score += min(4, sum(1 for bg in set(_query_terms(q)) if len(bg) == 2 and bg in title))
        scored.append((score, -idx, {"url": link, "title": title, "domain": domain}))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    out: list[dict] = []
    seen: set[str] = set()
    for _, _, item in scored:
        if item["url"] in seen:
            continue
        seen.add(item["url"])
        out.append(item)
    try:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps({"fetched_at": time.time(), "query": q, "items": out[:limit]},
                                    ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return out[:limit]


def download_web_news_image(query: str, cache_dir: str | Path | None = None,
                            timeout: float = 6.0, max_articles: int = 4) -> dict | None:
    """用网页搜索找到真实报道该事件的新闻文章页，再取文章页 og:image / 正文配图。

    相比图片搜索（图片标题往往不含完整事件词，严格匹配命中率极低），新闻文章页里的
    头图与事件强相关；下载后仍会校验像素尺寸、比例和体积，并标注“网络配图 · 域名”。
    """
    from .article import fetch_article_cached  # 延迟导入，避免循环依赖

    q = str(query or "").strip()
    if not q:
        return None
    root = Path(cache_dir) if cache_dir else paths.articles_cache_dir()
    candidates = search_news_articles(q, limit=max_articles, timeout=max(4.0, float(timeout) + 1.0), cache_dir=root)
    if not candidates:
        return None
    candidates = candidates[:max(1, max_articles)]
    pool = ThreadPoolExecutor(max_workers=min(3, len(candidates)))
    futs = [pool.submit(fetch_article_cached, c["url"], cache_dir=root, timeout=max(4.0, float(timeout) + 1.0))
            for c in candidates]
    try:
        for cand, fut in zip(candidates, futs):
            try:
                art = fut.result()
            except Exception:  # noqa: BLE001
                continue
            if not art or not art.ok or not art.images:
                continue
            page = art.final_url or art.url or cand["url"]
            for iu in art.images[:6]:
                try:
                    a = download_image(iu, root, timeout=timeout, referer=page)
                except Exception:  # noqa: BLE001
                    a = None
                if not a:
                    continue
                a["credit"] = f"网络配图 · {_domain(page)}"
                a["page_url"] = page
                a["web_search"] = True
                a["news_article"] = True
                a["article_title"] = art.title or cand["title"]
                return a
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return None


def _media_query_variants(title: str, query: str = "") -> list[str]:
    """生成网页搜索用的事件查询词：先试标题主干（问号/冒号前的第一分句），再试完整标题等。

    实测带“？假的！”这类情绪/辟谣后缀会显著干扰必应网页搜索，取主干“宁波地铁发生爆炸”最稳。
    """
    title = re.sub(r"\s+", " ", str(title or "")).strip()
    out: list[str] = []

    def add(s: str) -> None:
        s = re.sub(r"\s+", " ", str(s or "")).strip().strip("“”\"' ")
        if len(s) >= 2 and s not in out:
            out.append(s)

    for raw in (title, str(query or "").strip()):
        if not raw:
            continue
        head = re.split(r"[？?！!：:，,。；;|｜]", raw.strip("“”\"' "))[0].strip()
        if len(head) >= 6:
            add(head)
        add(re.sub(r"[？?！!：:，,。；;｜|]+", " ", raw))
        add(raw)
    if title:
        primary = _primary_entity(title)
        action = _key_action(title)
        if primary and action:
            add(f"{primary} {action}")
    return out[:5]


def download_article_media(
    info: dict,
    cache_dir: str | Path | None = None,
    max_images: int = 3,
    max_videos: int = 1,
    timeout: float = 6.0,
    ffmpeg: str = "",
    query: str = "",
    web_fallback: bool = True,
) -> list[dict]:
    """根据 article 字段下载配图/视频封面；原文没有可用大图时用必应图片搜索补足。

    返回素材 dict 列表（含本地路径与来源标注）。
    """
    root = Path(cache_dir) if cache_dir else paths.articles_cache_dir()
    assets: list[dict] = []
    if not isinstance(info, dict):
        info = {}
    is_ok = bool(info.get("ok"))
    img_urls = [str(u) for u in (info.get("image_urls") or []) if str(u).startswith(("http://", "https://"))]
    vid_urls = [str(u) for u in (info.get("video_urls") or []) if str(u).startswith(("http://", "https://"))]
    page_url = str(info.get("url") or "")
    source = str(info.get("source") or "")

    # 先视频（封面图更有现场感），再图片
    for vu in vid_urls[: max(0, max_videos)]:
        try:
            a = download_video(vu, root, timeout=timeout + 2, referer=page_url, ffmpeg=ffmpeg)
        except Exception:  # noqa: BLE001
            a = None
        if a:
            a["credit"] = source
            a["page_url"] = page_url
            assets.append(a)
            break

    remaining = max(0, max_images - len(assets))
    if remaining > 0 and img_urls:
        with ThreadPoolExecutor(max_workers=min(3, remaining)) as pool:
            futs = [pool.submit(download_image, u, root, timeout, page_url) for u in img_urls[: max(remaining + 3, 6)]]
            for fut in futs:
                if len(assets) >= max_images:
                    break
                try:
                    a = fut.result()
                except Exception:  # noqa: BLE001
                    a = None
                if not a or any(x.get("url") == a.get("url") for x in assets):
                    continue
                a["credit"] = source
                a["page_url"] = page_url
                assets.append(a)

    # 原文配图不足：先用网页搜索找真实报道该事件的新闻文章页，取其头图/正文图（最准确），
    # 仍拿不到时再退回必应图片搜索（严格校验主体+动作词），统一标注“网络配图”。
    if web_fallback and len(assets) == 0 and (is_ok or query):
        title = str(info.get("title") or query or "").strip()
        queries = _media_query_variants(title, query)
        for q in queries:
            if len(assets) >= 1:
                break
            try:
                a = download_web_news_image(q, cache_dir=root, timeout=timeout + 1)
            except Exception:  # noqa: BLE001
                a = None
            if not a or any(x.get("url") == a.get("url") for x in assets):
                continue
            assets.append(a)
        if len(assets) == 0:
            for cand in search_web_images(query or title, limit=8, timeout=timeout + 2):
                if len(assets) >= 1:
                    break
                try:
                    a = download_image(cand["url"], root, timeout=timeout, referer=cand.get("purl") or page_url)
                except Exception:  # noqa: BLE001
                    a = None
                if not a:
                    continue
                if any(x.get("url") == a.get("url") for x in assets):
                    continue
                a["credit"] = f"网络配图 · {_domain(cand.get('purl') or cand['url'])}"
                a["page_url"] = cand.get("purl") or ""
                a["web_search"] = True
                assets.append(a)
    return assets


def media_for_facts(
    facts: list[dict],
    cache_dir: str | Path | None = None,
    ffmpeg: str = "",
    timeout: float = 6.0,
    max_images: int = 2,
    progress=None,
) -> dict:
    """为每个事件下载配图（写入 fact['media']），返回统计。"""
    if not facts:
        return {"events": 0, "with_media": 0, "images": 0, "videos": 0}

    def work(fact: dict) -> list[dict]:
        if isinstance(fact.get("media"), list):
            return fact["media"]
        art = fact.get("article") if isinstance(fact.get("article"), dict) else {}
        # 即使原文抓取失败，也允许用事件标题做图片搜索兜底（结果会标注“网络配图”）
        assets = download_article_media(art, cache_dir=cache_dir, max_images=max_images, max_videos=1,
                                        timeout=timeout, ffmpeg=ffmpeg, query=str(fact.get("title") or ""),
                                        web_fallback=True)
        fact["media"] = assets
        return assets

    total = len(facts)
    done = 0
    with ThreadPoolExecutor(max_workers=min(3, max(1, total))) as pool:
        futs = {pool.submit(work, f): f for f in facts}
        for fut in futs:
            try:
                fut.result()
            except Exception:  # noqa: BLE001
                fut_map_fact = futs[fut]
                fut_map_fact["media"] = []
            done += 1
            if progress:
                try:
                    progress(done, total)
                except Exception:  # noqa: BLE001
                    pass
    images = sum(1 for f in facts for a in (f.get("media") or []) if a.get("kind") == "image")
    videos = sum(1 for f in facts for a in (f.get("media") or []) if a.get("kind") == "video")
    with_media = sum(1 for f in facts if f.get("media"))
    return {"events": total, "with_media": with_media, "images": images, "videos": videos}


def media_stats(facts: list[dict]) -> dict:
    images = sum(1 for f in facts or [] for a in (f.get("media") or []) if a.get("kind") == "image")
    videos = sum(1 for f in facts or [] for a in (f.get("media") or []) if a.get("kind") == "video")
    with_media = sum(1 for f in facts or [] if f.get("media"))
    article_ok = sum(1 for f in facts or [] if (f.get("article") or {}).get("ok"))
    return {"events": len(facts or []), "articles": article_ok, "with_media": with_media,
            "images": images, "videos": videos}


def assign_scene_media(script, facts: list[dict], download: bool = False, cache_dir=None, ffmpeg: str = "") -> dict:
    """把事件配图分配到分镜：封面用第一条事件的图/视频，要点页各用对应事件的不同素材。

    download=True 时会先下载 fact['article'] 里的配图（结果写回 fact['media']）。
    """
    if download:
        media_for_facts(facts, cache_dir=cache_dir, ffmpeg=ffmpeg)
    by_key: dict[str, list[dict]] = {}
    for f in facts or []:
        assets = [a for a in (f.get("media") or []) if a and (a.get("poster") or a.get("path"))]
        by_key[str(f.get("key") or "")] = assets
    used: set[str] = set()
    first_assets: list[dict] = []
    for f in facts or []:
        first_assets = [a for a in (f.get("media") or []) if a and (a.get("poster") or a.get("path"))]
        if first_assets:
            break

    def apply(scene, asset: dict | None) -> None:
        if not asset:
            scene.media_path = ""
            scene.media_kind = ""
            scene.media_credit = ""
            scene.media_url = ""
            scene.media_video = ""
            return
        path = str(asset.get("poster") or asset.get("path") or "")
        if not path or not Path(path).exists():
            return
        used.add(str(asset.get("url") or path))
        scene.media_path = path
        scene.media_kind = str(asset.get("kind") or "image")
        scene.media_credit = str(asset.get("credit") or "")
        scene.media_url = str(asset.get("url") or "")
        scene.media_video = (str(asset.get("path") or "")
                             if scene.media_kind == "video" and asset.get("path") else "")

    cover = next((s for s in script.scenes if s.kind == "cover"), None)
    if cover is not None:
        apply(cover, first_assets[0] if first_assets else None)

    for scene in script.scenes:
        if scene.kind != "point":
            continue
        assets = by_key.get(str(scene.event_key or ""), [])
        pick = next((a for a in assets if str(a.get("url") or a.get("poster")) not in used), None)
        apply(scene, pick)

    assigned = sum(1 for s in script.scenes if s.media_path)
    kinds = {s.media_kind for s in script.scenes if s.media_path}
    return {"assigned": assigned, "images": ("image" in kinds), "videos": ("video" in kinds)}