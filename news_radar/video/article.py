"""原文抓取与摘编：为视频工坊补充真实、可追溯的正文要点。

只使用来源页公开 HTML（不登录、不绕过限制）；抓取失败时静默回退到已有摘要，
不会编造内容。结果按 URL 缓存到 data/articles_cache/pages/。
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse

from .. import paths

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_TTL = 6 * 3600
MAX_HTML_BYTES = 1_600_000

_BOILERPLATE = (
    "责任编辑", "免责声明", "版权声明", "版权所有", "扫码", "二维码", "关注我们",
    "点击查看", "点击下载", "下载客户端", "登录后", "注册后", "分享到", "查看原图",
    "相关阅读", "相关新闻", "延伸阅读", "上一页", "下一页", "ICP备", "All Rights Reserved",
    "未经授权", "禁止转载", "举报", "广告合作", "联系我们", "版权归", "侵权",
)
_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe", "template"}
_BLOCK_TAGS = {"article", "main"}
_PARA_TAGS = {"p"}
_HEAD_TAGS = {"h2", "h3"}


@dataclass
class ArticleContent:
    url: str = ""
    final_url: str = ""
    source: str = ""
    title: str = ""
    description: str = ""
    paragraphs: list[str] = field(default_factory=list)
    images: list[str] = field(default_factory=list)
    videos: list[str] = field(default_factory=list)
    fetched_at: float = 0.0
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and (bool(self.paragraphs) or bool(self.description))

    @property
    def text(self) -> str:
        return "\n".join(self.paragraphs)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ArticleContent":
        return cls(
            url=str(d.get("url") or ""),
            final_url=str(d.get("final_url") or ""),
            source=str(d.get("source") or ""),
            title=str(d.get("title") or ""),
            description=str(d.get("description") or ""),
            paragraphs=[str(x) for x in (d.get("paragraphs") or [])],
            images=[str(x) for x in (d.get("images") or [])],
            videos=[str(x) for x in (d.get("videos") or [])],
            fetched_at=float(d.get("fetched_at") or 0.0),
            error=str(d.get("error") or ""),
        )


def _clean_text(text: str) -> str:
    s = re.sub(r"[\u200b-\u200f\ufeff]", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _norm_url(base: str, raw: str | None) -> str:
    s = str(raw or "").strip()
    if not s or s.startswith(("data:", "javascript:", "blob:", "mailto:", "#")):
        return ""
    try:
        u = urljoin(base, s)
        parsed = urlparse(u)
        if parsed.scheme not in ("http", "https"):
            return ""
        return u.split("#", 1)[0]
    except Exception:  # noqa: BLE001
        return ""


def _first_srcset(raw: str) -> str:
    for part in str(raw or "").split(","):
        bit = part.strip().split(" ")[0].strip()
        if bit:
            return bit
    return ""


class _Extractor(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.title = ""
        self.og_title = ""
        self.description = ""
        self.site_name = ""
        self._skip_depth = 0
        self._block_depth = 0
        self._in_title = False
        self._title_buf: list[str] = []
        self._para_tag = ""
        self._para_buf: list[str] = []
        self._para_in_content = False
        self.blocks: list[tuple[str, bool]] = []
        self.headings: list[str] = []
        self.images_main: list[str] = []
        self.images_other: list[str] = []
        self.videos: list[str] = []
        self._in_video = 0

    # ------------------------------------------------------------------ images/videos
    def _add_image(self, url: str, in_content: bool) -> None:
        if not url:
            return
        bucket = self.images_main if in_content else self.images_other
        if url not in bucket:
            bucket.append(url)

    def _handle_media(self, tag: str, attrs: dict, in_content: bool) -> None:
        if tag == "img":
            cand = []
            for key in ("src", "data-src", "data-original", "data-actualsrc", "data-lazy-src", "data-url"):
                u = _norm_url(self.base_url, attrs.get(key))
                if u:
                    cand.append(u)
            if not cand and attrs.get("srcset"):
                u = _norm_url(self.base_url, _first_srcset(attrs.get("srcset") or ""))
                if u:
                    cand.append(u)
            for u in cand[:1]:
                low = u.lower()
                if any(k in low for k in ("logo", "icon", "avatar", "sprite", "blank.gif", "qrcode", "erweima")):
                    continue
                self._add_image(u, in_content)
        elif tag == "video":
            poster = _norm_url(self.base_url, attrs.get("poster"))
            if poster:
                self._add_image(poster, True)
            src = _norm_url(self.base_url, attrs.get("src") or attrs.get("data-src"))
            if src and src not in self.videos:
                self.videos.append(src)
        elif tag == "source":
            src = _norm_url(self.base_url, attrs.get("src"))
            if src and self._in_video and src not in self.videos:
                self.videos.append(src)

    # ------------------------------------------------------------------ parser hooks
    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr = {str(k).lower(): (v or "") for k, v in attrs}
        if tag in _SKIP_TAGS:
            self._skip_depth += 1
            return
        if self._skip_depth:
            return
        in_content = self._block_depth > 0
        if tag == "meta":
            prop = (attr.get("property") or attr.get("name") or "").lower()
            content = _clean_text(attr.get("content") or "")
            if not content:
                return
            if prop in ("og:title", "twitter:title") and not self.og_title:
                self.og_title = content
            elif prop in ("og:description", "twitter:description", "description") and not self.description:
                self.description = content
            elif prop == "og:site_name" and not self.site_name:
                self.site_name = content
            elif prop in ("og:image", "og:image:url", "twitter:image"):
                self._add_image(_norm_url(self.base_url, content), True)
            elif prop in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player"):
                u = _norm_url(self.base_url, content)
                if u and u not in self.videos:
                    self.videos.append(u)
            return
        if tag == "title":
            self._in_title = True
            return
        if tag in _BLOCK_TAGS:
            self._block_depth += 1
            return
        if tag in _PARA_TAGS or tag in _HEAD_TAGS:
            if self._para_tag:  # 容错：上一个段落没有闭合
                self._finish_para()
            self._para_tag = tag
            self._para_buf = []
            self._para_in_content = in_content
            return
        if tag == "br":
            if self._para_tag:
                self._para_buf.append(" ")
            return
        if tag == "img":
            self._handle_media(tag, attr, in_content)
            return
        if tag == "video":
            self._in_video += 1
            self._handle_media(tag, attr, True)
            return
        if tag == "source":
            self._handle_media(tag, attr, in_content)
            return

    def handle_startendtag(self, tag, attrs):
        tag = tag.lower()
        attr = {str(k).lower(): (v or "") for k, v in attrs}
        if tag in ("img", "video", "source", "meta"):
            self.handle_starttag(tag, attrs)
            if tag == "video" and self._in_video > 0:
                self._in_video -= 1

    def handle_data(self, data):
        if self._skip_depth:
            return
        if self._in_title:
            self._title_buf.append(data)
            return
        if self._para_tag:
            self._para_buf.append(data)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            if self._skip_depth > 0:
                self._skip_depth -= 1
            return
        if self._skip_depth:
            return
        if tag == "title":
            self._in_title = False
            self.title = _clean_text("".join(self._title_buf))
            return
        if tag in _BLOCK_TAGS:
            if self._block_depth > 0:
                self._block_depth -= 1
            return
        if tag == "video":
            if self._in_video > 0:
                self._in_video -= 1
            return
        if tag == self._para_tag:
            self._finish_para()

    def _finish_para(self):
        text = _clean_text("".join(self._para_buf))
        tag = self._para_tag
        in_content = self._para_in_content
        self._para_tag = ""
        self._para_buf = []
        if not text:
            return
        if tag in _HEAD_TAGS:
            if 4 <= len(text) <= 60:
                self.headings.append(text)
            return
        self.blocks.append((text, in_content))


def _is_boilerplate(p: str) -> bool:
    if len(p) < 14:
        return True
    if any(k in p for k in _BOILERPLATE) and len(p) < 120:
        return True
    if re.fullmatch(r"[\W\d_]+", p):
        return True
    # 发布信息、作者署名、时间戳等页面模板文字
    if re.search(r"^\d{4}[-年/]\d{1,2}[-月/]\d{1,2}.*(发布|讯|报道)", p[:60]):
        return True
    if "官方账号" in p[:80] or re.match(r"^(作者|编辑|来源|校对|审核|监制|责编|记者)\s*[:：]", p):
        return True
    return False


def _clean_para(p: str) -> str:
    s = _clean_text(p)
    s = re.sub(r"^(原标题|导语|编者按|摘要)\s*[:：]\s*", "", s)
    # 去掉媒体在摘要外层的【标题】包装，保留实质内容
    m = re.match(r"^【([^】]{4,60})】\s*(.+)$", s)
    if m and len(m.group(2)) >= 8:
        s = m.group(2)
    return s.strip()


_NON_ARTICLE_RE = re.compile(
    r"(baidu\.com/s\b|toutiao\.com/trending|douyin\.com/|search\.bilibili\.com|weibo\.com/|"
    r"s\.weibo\.com|x\.com/|twitter\.com/|tieba\.baidu\.com|xiaohongshu\.com|kuaishou\.com|"
    r"zhihu\.com/search|so\.com/s\?|sogou\.com|google\.com/search|bing\.com/search|/search\?|"
    r"baike\.baidu\.com|wikipedia\.org/wiki)", re.I)
_NEWS_HINTS = (
    "news", "chinanews", "xinhua", "news.cn", "people.com.cn", "cctv", "thepaper", "jiemian",
    "caixin", "eastmoney", "yicai", "stcn", "cls.cn", "sina.com", "163.com", "qq.com", "ifeng",
    "huanqiu", "guancha", "haiwainet", "gov.cn", "ithome", "36kr", "huxiu", "finance.", "tech.",
)


def _article_priority(url: str) -> int:
    """给候选链接排序：真实新闻正文页优先，搜索/热榜/社交聚合页跳过。"""
    low = (url or "").lower()
    if low.startswith(("javascript:", "mailto:")):
        return -10
    if _NON_ARTICLE_RE.search(low):
        return -10
    if any(h in low for h in _NEWS_HINTS):
        return 5
    if low.endswith(".pdf") or low.endswith(".mp4"):
        return -5
    return 2


def extract_paragraphs(blocks: list[tuple[str, bool]], description: str = "") -> list[str]:
    main = [b for b, in_c in blocks if in_c]
    pool = main if len([p for p in main if not _is_boilerplate(_clean_para(p))]) >= 2 else [b for b, _ in blocks]
    out: list[str] = []
    seen: set[str] = set()
    for raw in pool:
        p = _clean_para(raw)
        if _is_boilerplate(p):
            continue
        key = re.sub(r"[\W_]+", "", p)[:80]
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(p)
        if len(out) >= 24:
            break
    desc = _clean_para(description)
    if len(desc) >= 20:
        dkey = re.sub(r"[\W_]+", "", desc)[:80]
        if dkey and dkey not in seen and not any(dkey[:30] in s for s in seen):
            out.insert(0, desc)
    return out


def parse_html(html_text: str, url: str) -> ArticleContent:
    parser = _Extractor(url)
    try:
        parser.feed(str(html_text or ""))
        parser.close()
    except Exception as exc:  # noqa: BLE001
        return ArticleContent(url=url, final_url=url, error=f"HTML 解析失败：{exc}")
    source = parser.site_name or (urlparse(url).hostname or "").replace("www.", "")
    return ArticleContent(
        url=url,
        final_url=url,
        source=source,
        title=parser.og_title or parser.title,
        description=parser.description,
        paragraphs=extract_paragraphs(parser.blocks, parser.description),
        images=(parser.images_main + parser.images_other)[:24],
        videos=parser.videos[:4],
        fetched_at=time.time(),
    )


def _decode_html(raw: bytes, content_type: str) -> str:
    charset = ""
    m = re.search(r"charset=([\w\-]+)", content_type or "", re.I)
    if m:
        charset = m.group(1)
    if not charset:
        m = re.search(rb"<meta[^>]+charset=[\"']?([\w\-]+)", raw[:4096], re.I)
        if m:
            charset = m.group(1).decode("ascii", "ignore")
    for enc in (charset, "utf-8", "gb18030"):
        if not enc:
            continue
        try:
            return raw.decode(enc, errors="ignore")
        except LookupError:
            continue
    return raw.decode("utf-8", errors="ignore")


def fetch_article(url: str, timeout: float = 6.0, max_bytes: int = MAX_HTML_BYTES) -> ArticleContent:
    url = str(url or "").strip()
    if not url.startswith(("http://", "https://")):
        return ArticleContent(url=url, error="无效链接")
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.6",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.6",
            "Cache-Control": "no-cache",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=max(2.0, float(timeout))) as resp:
            final_url = resp.geturl() or url
            ctype = resp.headers.get("Content-Type", "") or ""
            if ctype and "html" not in ctype.lower() and "text" not in ctype.lower():
                return ArticleContent(url=url, final_url=final_url, error=f"非网页内容（{ctype[:40]}）")
            raw = resp.read(max_bytes + 1)
            if len(raw) > max_bytes:
                raw = raw[:max_bytes]
    except urllib.error.HTTPError as exc:
        return ArticleContent(url=url, error=f"HTTP {exc.code}")
    except Exception as exc:  # noqa: BLE001
        return ArticleContent(url=url, error=f"抓取失败：{type(exc).__name__}")
    html_text = _decode_html(raw, ctype)
    art = parse_html(html_text, final_url)
    art.url = url
    if not art.title:
        art.title = ""
    if not art.paragraphs and not art.description:
        art.error = art.error or "页面正文为空"
    return art


def _page_cache_path(url: str, cache_root: Path) -> Path:
    key = hashlib.sha1(url.encode("utf-8")).hexdigest()
    return cache_root / "pages" / f"{key}.json"


def fetch_article_cached(
    url: str,
    cache_dir: str | Path | None = None,
    ttl: float = DEFAULT_TTL,
    timeout: float = 6.0,
    force: bool = False,
) -> ArticleContent:
    root = Path(cache_dir) if cache_dir else paths.articles_cache_dir()
    path = _page_cache_path(url, root)
    if not force and path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if time.time() - float(raw.get("fetched_at") or 0) <= ttl:
                return ArticleContent.from_dict(raw)
        except Exception:  # noqa: BLE001
            pass
    art = fetch_article(url, timeout=timeout)
    if art.ok:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(art.to_dict(), ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    return art


_SENT_ENDS = "。！？!?"
_CLOSING_QUOTES = "”’」』"
_QUOTE_OPEN_TO_CLOSE = {"“": "”", "「": "」", "『": "』"}


def split_sentences(text: str) -> list[str]:
    """把一段正文切成完整句子，保留成对的引号，不在引语内部断句，也不留下半句话。"""
    s = _clean_text(text)
    if not s:
        return []
    out: list[str] = []
    buf: list[str] = []
    depth = 0
    i, n = 0, len(s)
    while i < n:
        ch = s[i]
        buf.append(ch)
        if ch in _QUOTE_OPEN_TO_CLOSE:
            depth += 1
        elif ch in _CLOSING_QUOTES:
            depth = max(0, depth - 1)
        boundary = (ch in _SENT_ENDS and depth == 0) or (
            ch in _CLOSING_QUOTES and depth == 0 and len(buf) >= 2 and buf[-2] in _SENT_ENDS
        )
        semi = ch in "；;" and depth == 0 and len("".join(buf).strip()) >= 18
        if boundary or semi:
            if semi:
                buf[-1] = "。"
            # 吸收句末的右引号 / 右括号
            while i + 1 < n and s[i + 1] in _CLOSING_QUOTES:
                i += 1
                buf.append(s[i])
            part = _clean_text("".join(buf)).strip()
            if part:
                out.append(part)
            buf = []
        i += 1
    rest = _clean_text("".join(buf)).strip()
    if rest:
        out.append(rest)

    cleaned: list[str] = []
    for part in out:
        p = _clean_text(part).strip().strip("，,；;、 ")
        if not p or len(p) < 6:
            continue
        if re.fullmatch(r"[（(][^）)]{1,24}[）)]", p):  # 记者署名 / 图片来源等括注
            continue
        p = re.sub(r"[；;]\s*$", "。", p)
        p = _ensure_sentence_end(p)
        if len(p) >= 8:
            cleaned.append(p)
    return cleaned


def _ensure_sentence_end(s: str) -> str:
    s = str(s or "").strip()
    if not s:
        return ""
    if s[-1] in _CLOSING_QUOTES:
        if len(s) < 2 or s[-2] not in _SENT_ENDS:
            s += "。"
        return s
    return s if s[-1] in _SENT_ENDS else s + "。"


def complete_sentence(text: str, limit: int = 68, add_period: bool = True) -> str:
    """生成完整、不以省略号结尾的句子/要点。

    - 不超过 limit：整句保留（不加省略号）；
    - 超过 limit：按逗号/顿号/冒号等停顿处截到不超过 limit 的**完整分句**，补上句号并闭合引号；
    - 无论是否截短，结尾都不会出现 “…” 或 “...”。
    """
    s = _clean_text(text)
    s = re.sub(r"(?:…+|\.{3,}|。{3,})+$", "", s).rstrip("，,、；;：: ")
    if not s:
        return ""
    if len(s) <= limit:
        s = s.rstrip("，,、；;：: ")
        return _ensure_sentence_end(s) if add_period else s
    clauses = [c.strip() for c in re.findall(r"[^，,、：:]+[，,、：:]?", s) if c.strip()]
    out = ""
    for c in clauses:
        core = c.rstrip("，,、：:")
        if not core:
            continue
        if out and core in ("我宣布", "他说", "她表示", "其中", "目前", "同时", "此外", "另外", "据悉", "据介绍"):
            break
        nxt = out + c
        if out and len(nxt.rstrip("，,、：: ")) > limit:
            break
        out = nxt
    out = out.rstrip("，,、：:；; ")
    # 若最后一个分句是“我宣布”这类没说完的短尾巴（前面已经出现句号），把尾巴去掉
    last_end = max(out.rfind(ch) for ch in _SENT_ENDS)
    if last_end >= 0 and out[last_end + 1:].strip("，,、：:；; ") and len(out[last_end + 1:].strip("，,、：:；; ")) < 6:
        out = out[:last_end + 1]
    if not out:
        out = s[:limit].rstrip("，,、：:；; “「『")
    elif len(out) > limit:
        out = out[:limit].rstrip("，,、：:；; “「『")
    # 如果截断发生在引语中，补上右引号保持成对
    for op, cl in _QUOTE_OPEN_TO_CLOSE.items():
        if out.count(op) > out.count(cl):
            out += cl
    if out[-1:] in _CLOSING_QUOTES:
        return out if (len(out) >= 2 and out[-2] in _SENT_ENDS) else _ensure_sentence_end(out)
    return _ensure_sentence_end(out)


def clip_sentence(text: str, limit: int = 44) -> str:
    """兼容旧接口：按完整分句截短，不再追加省略号。"""
    return complete_sentence(text, limit)


def _bigrams(text: str) -> set[str]:
    t = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", str(text or ""))
    return {t[i:i + 2] for i in range(max(0, len(t) - 1))}


def _article_sentences(article: ArticleContent) -> list[tuple[int, str]]:
    """按原文顺序收集完整句子（过滤短署名/模板句，超长句按完整分句收束）。"""
    sentences: list[tuple[int, str]] = []
    seen: set[str] = set()
    for para in article.paragraphs:
        for s in split_sentences(para):
            if len(s) < 12 or _is_boilerplate(s):
                continue
            if len(s) > 160:
                s = complete_sentence(s, 150)
            key = re.sub(r"[\W_]+", "", s)[:60]
            if not key or key in seen:
                continue
            seen.add(key)
            sentences.append((len(sentences), s))
    if not sentences and article.description:
        for s in split_sentences(article.description):
            if len(s) >= 10:
                sentences.append((len(sentences), complete_sentence(s, 120)))
    return sentences


def _score_sentence(s: str, title_grams: set[str], order: int) -> float:
    grams = _bigrams(s)
    overlap = len(grams & title_grams) / max(1, len(title_grams))
    has_num = 1.0 if re.search(r"\d|百分之|亿元|万人|公里|美元|%", s) else 0.0
    has_quote = 0.8 if re.search(r"(表示|宣布|称|指出|显示|根据|发布|印发|发生|决定|回应|消息|规定|要求|明确)", s) else 0.0
    pos_bonus = max(0.0, 0.9 - order * 0.05)
    len_bonus = min(0.5, len(s) / 100.0)
    return overlap * 2.2 + has_num * 0.9 + has_quote + pos_bonus + len_bonus


def _pick_sentences(article: ArticleContent, max_items: int, *, speech: bool) -> list[str]:
    """抽取式挑选：按与标题相关度、数字与信息量评分，去重后按原文顺序返回完整句子。"""
    if not article or not article.ok:
        return []
    pool = _article_sentences(article)
    if not pool:
        return []
    title_grams = _bigrams(article.title)
    scored = []
    for order, s in pool:
        if speech and len(s) < 52:
            g = _bigrams(s)
            if len(g & title_grams) / max(1, len(g)) > 0.7:  # 与标题几乎重复的句子不入口播
                continue
        scored.append((_score_sentence(s, title_grams, order), order, s))
    scored.sort(key=lambda x: (-x[0], x[1]))
    chosen: list[tuple[int, str]] = []
    grams_list: list[set[str]] = []

    def add(order: int, s: str) -> bool:
        g = _bigrams(s)
        if any(len(g & g2) / max(1, len(g | g2)) >= 0.55 for g2 in grams_list):
            return False
        chosen.append((order, s))
        grams_list.append(g)
        return True

    if speech:
        # 口播先保留原文的导语/第一句，让叙述从“发生了什么”自然开始；
        # 如果第一句只是标题的同义重复（如“某某被公诉，曾任某职”），跳过它，从正文第一句有信息量的话讲起
        lead = None
        for o, s in pool:
            g = _bigrams(s)
            like_title = len(g & title_grams) / max(1, len(g))
            if len(s) >= 14 and not (len(s) < 52 and like_title > 0.7):
                lead = (o, s)
                break
        if lead is None and pool:
            lead = pool[0]
        if lead:
            add(lead[0], lead[1])
    for _, order, s in scored:
        if len(chosen) >= max_items:
            break
        if any(o == order for o, _ in chosen):
            continue
        add(order, s)
    if speech:
        chosen.sort(key=lambda x: x[0])
    return [s for _, s in chosen]


def extract_speech_sentences(article: ArticleContent, max_items: int = 5, max_chars: int = 300) -> list[str]:
    """给口播用的完整句子序列：原句、原顺序、句意完整，可一段话连贯读下来。"""
    chosen = _pick_sentences(article, max_items=max_items, speech=True)
    out: list[str] = []
    total = 0
    for s in chosen:
        s = _clean_text(s)
        if len(s) > 150:
            s = complete_sentence(s, 140)
        if not s:
            continue
        if out and total + len(s) > max_chars + 40:
            break
        out.append(s)
        total += len(s)
    return out


def extract_key_points(article: ArticleContent, max_items: int = 4, max_chars: int = 72) -> list[str]:
    """抽取式摘要：完整短句/完整分句，最多 4 条，供封面首条 + 要点页 3 条使用，绝不以省略号结尾。"""
    if not article or not article.ok:
        return []
    chosen = _pick_sentences(article, max_items=max_items + 2, speech=False)
    if not chosen and article.description:
        chosen = split_sentences(article.description) or [article.description]
    out: list[str] = []
    seen: set[str] = set()
    for s in chosen:
        b = complete_sentence(s, max_chars)
        if not b or b in seen:
            continue
        # 太短的残句不要；如果与已选要点高度重合则跳过
        if len(b) < 10:
            continue
        g = _bigrams(b)
        if any(len(g & _bigrams(x)) / max(1, len(g | _bigrams(x))) >= 0.6 for x in out):
            continue
        seen.add(b)
        out.append(b)
        if len(out) >= max_items:
            break
    return out


def article_brief(points: list[str], limit: int = 140) -> str:
    """把完整要点拼成适合口播的 1~3 句：整句取舍，不截半句、不加省略号。"""
    if not points:
        return ""
    out = ""
    for raw in points:
        p = re.sub(r"(?:…+|\.{3,})+$", "", _clean_text(raw)).rstrip("，,、；;：: ")
        if not p:
            continue
        if not p.endswith(tuple(_SENT_ENDS + _CLOSING_QUOTES)):
            p += "。"
        if out and len(out + p) > limit:
            break
        if not out and len(p) > limit:
            p = complete_sentence(p, limit)
        out += p
        if len(out) >= limit * 0.8:
            break
    return out


def article_to_fact(article: ArticleContent) -> dict:
    """把一篇原文压缩成事实卡附带的 article 字段（完整句、有序、无省略号截断）。"""
    if not article or not article.ok:
        return {"ok": False, "error": (article.error if article else "未抓取") or "未抓取"}
    speech = extract_speech_sentences(article)
    points = extract_key_points(article)
    if not speech and points:
        speech = [complete_sentence(p, 140) for p in points[:3]]
    if not points and speech:
        points = [complete_sentence(speech[0], 72)]
    if not points and article.description:
        points = [complete_sentence(article.description, 72)]
    if not speech and points:
        speech = list(points)
    brief = article_brief(speech, 96) or article_brief(points, 96)
    return {
        "ok": bool(points or speech),
        "url": article.final_url or article.url,
        "source": article.source or urlparse(article.final_url or article.url).hostname or "",
        "title": article.title,
        "brief": brief,
        "speech_sentences": speech,
        "key_points": points,
        "paragraphs": [p for p in article.paragraphs[:8] if p],
        "image_urls": article.images[:8],
        "video_urls": article.videos[:2],
        "error": "" if (points or speech) else (article.error or "未抽取到有效要点"),
    }


def _article_urls(fact: dict) -> list[str]:
    urls: list[str] = []
    for u in [fact.get("url")] + list(fact.get("urls") or []):
        u = str(u or "").strip()
        if u.startswith(("http://", "https://")) and u not in urls:
            urls.append(u)
    ranked = [( _article_priority(u), i, u) for i, u in enumerate(urls)]
    return [u for pr, _, u in sorted(ranked) if pr >= 0][:3]


def enrich_facts_with_articles(
    facts: list[dict],
    cache_dir: str | Path | None = None,
    timeout: float = 5.0,
    ttl: float = DEFAULT_TTL,
    progress=None,
    fetch: bool = True,
) -> list[dict]:
    """给每个事实卡补充原文要点（原地更新并返回列表）。

    facts 里应包含 url / urls；按新闻正文优先级挑选链接（跳过搜索/热榜聚合页），每事件最多 3 个。
    progress(done, total, title) 在主线程回调。
    """
    if not facts or not fetch:
        for f in facts or []:
            f.setdefault("article", {"ok": False, "error": "已关闭原文抓取"})
        return facts

    def work(fact: dict) -> tuple[dict, ArticleContent | None, str]:
        urls = _article_urls(fact)
        last_err = "没有可抓取的原文链接"
        for u in urls:
            art = fetch_article_cached(u, cache_dir=cache_dir, ttl=ttl, timeout=timeout)
            if art.ok:
                info = article_to_fact(art)
                if info.get("ok"):
                    return fact, art, ""
                last_err = info.get("error") or "原文要点为空"
            else:
                last_err = art.error or "抓取失败"
        return fact, None, last_err

    total = len(facts)
    done = 0
    with ThreadPoolExecutor(max_workers=min(4, max(1, total))) as pool:
        fut_map = {pool.submit(work, f): f for f in facts}
        for fut in as_completed(fut_map):
            fact = fut_map[fut]
            try:
                _, art, err = fut.result()
            except Exception as exc:  # noqa: BLE001
                art, err = None, f"抓取异常：{exc}"
            fact["article"] = article_to_fact(art) if art is not None else {"ok": False, "error": err}
            fact["article_excerpt"] = (art.text[:1800] if art is not None else "")
            done += 1
            if progress:
                try:
                    progress(done, total, str(fact.get("title") or ""))
                except Exception:  # noqa: BLE001
                    pass
    return facts


def clear_article_cache(cache_dir: str | Path | None = None) -> int:
    root = Path(cache_dir) if cache_dir else paths.articles_cache_dir()
    n = 0
    for sub in ("pages", "media"):
        d = root / sub
        if d.exists():
            for p in d.iterdir():
                if p.is_file():
                    try:
                        p.unlink()
                        n += 1
                    except OSError:
                        pass
    return n