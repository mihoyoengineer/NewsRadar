"""文稿生成：内置模板（离线可用）+ OpenAI 兼容大模型改写（可选）。

模板坚持“只用事实卡里的内容”；大模型只做语言组织和口语化改写，
输出后仍按固定分镜骨架合并，事实性字段（分数、平台、板块、来源）由程序保留。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime

from .article import complete_sentence, split_sentences
from .facts import clip_text, summary_brief
from .models import SCENE_KINDS, VideoScene, VideoScript

DISCLAIMER = "AI 辅助生成 · 信息以原文为准"


class ScriptGenerationError(Exception):
    """文稿生成失败。"""


# ---------------------------------------------------------------------- 模板文稿
def _plat_text(platforms: list[str], limit: int = 3, ellipsis: bool = True) -> str:
    names = [p for p in (platforms or []) if p]
    if not names:
        return "多个平台"
    text = "、".join(names[:limit])
    if ellipsis and len(names) > limit:
        text += "等"
    return text


def _point_metrics(fact: dict) -> list[dict]:
    return [
        {"label": "综合热度", "value": f"{float(fact.get('score') or 0):.1f}"},
        {"label": "报道平台", "value": f"{int(fact.get('platform_count') or 1)} 个"},
        {"label": "所属板块", "value": str(fact.get("category") or "其他")},
    ]


def _finish_sentence(text: str) -> str:
    """收束成完整句子：去掉末尾省略号/半截标点，再补句号。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip().strip("，；;、 ")
    s = re.sub(r"(?:…+|\.{3,})+$", "", s).rstrip("，,；;、：: ")
    if not s:
        return ""
    if s[-1] in "”’」』" and len(s) >= 2 and s[-2] in "。！？!?":
        return s
    return s if s.endswith(("。", "！", "？", "!", "?")) else s + "。"


def _bullet_text(text: str, limit: int = 72) -> str:
    """画面要点：完整短句或完整分句，结尾永远不是省略号。"""
    return complete_sentence(text, limit)


def _headline(text: str, limit: int = 52) -> str:
    """头条/看点标题：保留完整标题，过长时按完整分句收束，不加省略号。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = re.sub(r"(?:…+|\.{3,})+$", "", s).rstrip("，,；;、：: ")
    if len(s) <= limit:
        return s
    return complete_sentence(s, limit)


def _lead_and_rest(sentences: list[str], lead_limit: int = 110) -> tuple[list[str], list[str]]:
    """把完整句子序列分成“开头 1~3 句（不超过 lead_limit 字）”和“后续句子”，整句取舍不截断。"""
    items = [str(s).strip() for s in (sentences or []) if str(s).strip()]
    if not items:
        return [], []
    lead = [items[0]]
    total = len(lead[0])
    for s in items[1:]:
        if len(lead) >= 3 or total + len(s) > lead_limit:
            break
        lead.append(s)
        total += len(s)
    return lead, items[len(lead):]


def _summary_units(summary: str, limit: int = 72, max_items: int = 3) -> list[str]:
    """没有原文时，用完整摘要句生成要点（替代旧的“截断加省略号”做法）。"""
    sents = split_sentences(summary)
    out: list[str] = []
    for s in sents:
        b = _bullet_text(s, limit)
        if b and b not in out:
            out.append(b)
        if len(out) >= max_items:
            break
    if not out and str(summary or "").strip():
        b = _bullet_text(summary, limit)
        if b:
            out.append(b)
    return out


_SPEECH_SOURCE_MAP = (
    ("eastmoney", "东方财富"), ("qq.com", "腾讯新闻"), ("sina", "新浪新闻"), ("163.com", "网易新闻"),
    ("thepaper", "澎湃新闻"), ("people.com", "人民网"), ("news.cn", "新华网"), ("xinhuanet", "新华网"),
    ("cctv", "央视新闻"), ("chinanews", "中国新闻网"), ("ifeng", "凤凰网"), ("yicai", "第一财经"),
    ("stcn", "证券时报"), ("cls.cn", "财联社"), ("36kr", "36氪"), ("ithome", "IT之家"),
    ("huanqiu", "环球网"), ("guancha", "观察者网"), ("jiemian", "界面新闻"), ("caixin", "财新网"),
)


def _speech_source(source: str) -> str:
    """把原文来源转换成适合口播的媒体名：域名（如 finance.eastmoney.com）说成“东方财富”，不认识的说“公开报道”。"""
    s = str(source or "").strip()
    if not s:
        return "公开报道"
    if not re.search(r"[A-Za-z]", s):
        return s
    low = s.lower()
    for key, name in _SPEECH_SOURCE_MAP:
        if key in low:
            return name
    zh = re.sub(r"[A-Za-z0-9._\-/:·|]+", "", s).strip(" ·|/-")
    return zh or "公开报道"


def _article_info(fact: dict) -> dict:
    """读取事实卡里的原文摘编（没有抓取原文时 ok=False，自动回退到摘要）。

    v0.5.1：要点与口播句子全部按完整分句保留，不再截断成 38/76 字加省略号。
    """
    art = fact.get("article") if isinstance(fact.get("article"), dict) else {}
    points: list[str] = []
    for p in (art.get("key_points") or []):
        b = _bullet_text(p, 72)
        if b and b not in points:
            points.append(b)
    brief = re.sub(r"(?:…+|\.{3,})+$", "", str(art.get("brief") or "").strip()).rstrip("，,；;、：: ")
    speech: list[str] = []
    for s in (art.get("speech_sentences") or []):
        t = _finish_sentence(str(s))
        if t and t not in speech:
            speech.append(t)
    if not speech and brief:
        speech = split_sentences(brief) or [_finish_sentence(brief)]
    if not points and speech:
        points = [_bullet_text(speech[0], 72)]
    ok = bool(art.get("ok") and (points or speech or brief))
    return {
        "ok": ok,
        "points": points[:4],
        "speech": speech,
        "brief": _finish_sentence(brief) if brief else "".join(speech[:2]),
        "source": str(art.get("source") or fact.get("lead_source") or "").strip(),
        "url": str(art.get("url") or "").strip(),
    }


def _cover_takeaway(points: list[str], summary: str) -> str:
    """封面首条要点：优先选前三条里简短完整、最利落的一句；没有就用首条或完整摘要句。"""
    for p in (points or [])[:3]:
        if 12 <= len(p) <= 42:
            return p
    if points:
        return points[0]
    units = _summary_units(summary, 42, 1)
    return units[0] if units else ""


def _single_script(fact: dict, meta: dict) -> VideoScript:
    title = str(fact.get("title") or "热点速览").strip()
    summary = str(fact.get("summary") or "").strip()
    category = str(fact.get("category") or "其他")
    score = float(fact.get("score") or 0.0)
    score_s = f"{score:.1f}"
    pc = max(1, int(fact.get("platform_count") or 1))
    platforms = list(fact.get("platforms") or [])
    plat_text = _plat_text(platforms, ellipsis=False)
    lead_source = str(fact.get("lead_source") or (platforms[0] if platforms else "公开报道"))
    views_label = str(fact.get("views_total_label") or "")
    level = str(fact.get("level") or "普通")
    art = _article_info(fact)
    src_name = art["source"] or lead_source
    src_url = art["url"] or str(fact.get("url") or "")

    cover_point = _cover_takeaway(art["points"], summary)
    if art["ok"] and art["speech"]:
        lead, rest = _lead_and_rest(art["speech"], 110)
        cover_body = "".join(lead) if lead else art["brief"]
        cover_narration = _finish_sentence(
            f"今天关注：{title}。据{_speech_source(src_name)}报道，{cover_body}"
        )
    else:
        sum_sents = split_sentences(summary)
        lead, rest = _lead_and_rest(sum_sents, 90)
        if lead:
            cover_narration = _finish_sentence(
                f"今天关注：{title}。{''.join(lead)}目前已有{pc}个平台报道，综合热度{score_s}分。"
            )
        else:
            cover_narration = f"今天关注：{title}。目前已有{pc}个平台报道，综合热度{score_s}分。"
    cover = VideoScene(
        kind="cover",
        heading=f"{category} · {level}",
        title=title,
        narration=cover_narration,
        bullets=[cover_point] if cover_point else [],
        platforms=platforms[:6],
        platform_total=pc,
        category=category,
        level=level,
        score=score,
        footnote=f"{meta.get('date_label', '')} · 原文来源：{src_name}",
        event_key=str(fact.get("key") or ""),
        source_name=src_name,
        source_url=src_url,
    )

    if art["ok"]:
        bg_points = [p for p in art["points"] if p != cover_point]
        bg_bullets = (bg_points or art["points"])[:3]
        if not bg_bullets:
            bg_bullets = _summary_units(summary, 72, 3) or [_bullet_text(title, 72)]
        if rest:
            detail_body = "".join(rest)
            # 后续句子本身已有过渡词（公开简历显示 / 其中 / 截至目前…）时不再硬加“具体来看”，读起来更自然
            if re.match(r"^(公开简历|简历|公开资料|资料显示|据介绍|据悉|其中|此外|与此同时|截至目前|数据显示|据了解)", detail_body):
                bg_narration = _finish_sentence(detail_body)
            else:
                bg_narration = _finish_sentence(f"具体来看，{detail_body}")
        elif art["speech"]:
            bg_narration = _finish_sentence(
                f"具体来看，{''.join(art['speech'])}"
            )
        else:
            bg_narration = _finish_sentence(
                f"目前，这条新闻已有{pc}个平台报道，综合热度{score_s}分，属于{category}板块。"
            )
    else:
        sum_sents = split_sentences(summary)
        lead, rest = _lead_and_rest(sum_sents, 100)
        bg_bullets = _summary_units(summary, 72, 3) or [
            _bullet_text(title, 72),
            _bullet_text(f"所属板块：{category}", 72),
        ]
        if lead:
            bg_narration = _finish_sentence(f"先看事件背景。{''.join(lead)}")
        elif art["brief"]:
            bg_narration = _finish_sentence(f"先看事件背景。{art['brief']}")
        else:
            bg_narration = f"这条消息来自{lead_source}，目前已有{pc}个平台报道，综合热度{score_s}分。"
    background = VideoScene(
        kind="point",
        heading="01 · 原文要点",
        title=title,
        narration=bg_narration,
        bullets=bg_bullets[:3],
        metrics=_point_metrics(fact),
        platforms=platforms[:8],
        category=category,
        level=level,
        score=score,
        event_key=str(fact.get("key") or ""),
        source_name=src_name,
        source_url=src_url,
    )

    views_sentence = f"全平台热度值达到{views_label}。" if views_label else ""
    data = VideoScene(
        kind="data",
        heading="02 · 热度数据",
        title="全网热度一览",
        narration=_finish_sentence(
            f"最后来看热度数据。这条新闻综合热度{score_s}分，处于{level}级别，属于{category}板块，"
            f"目前共有{pc}个平台报道。{views_sentence}"
        ),
        bullets=[],
        metrics=[
            {"label": "综合热度", "value": score_s},
            {"label": "报道平台", "value": f"{pc} 个"},
            {"label": "全平台热度", "value": views_label or "—"},
            {"label": "所属板块", "value": category},
        ],
        platforms=platforms[:10],
        category=category,
        level=level,
        score=score,
        event_key=str(fact.get("key") or ""),
    )
    outro = VideoScene(
        kind="outro",
        heading="热点雷达 NewsRadar",
        title="看懂全网热点",
        narration=_finish_sentence(
            f"以上就是这条热点速览。信息来自{plat_text}等公开报道，更多细节请以原文为准。"
            "打开热点雷达，查看完整事件和全部来源。"
        ),
        bullets=["全平台聚合 · 热度分级 · 原文可溯源。"],
        platforms=[],
        category=category,
        level=level,
        score=score,
        footnote=DISCLAIMER,
        event_key=str(fact.get("key") or ""),
    )
    source_note = (
        f"信息来源：{_plat_text(platforms, 6)}（共 {pc} 个平台）｜事件 ID：{fact.get('key', '')}"
        + (f"｜原文摘编：{src_name}" if art["ok"] else "")
    )
    return VideoScript(
        kind="single",
        title=clip_text(title, 28),
        subtitle=f"{category} · {level} · {pc} 个平台关注",
        date_label=meta.get("date_label", ""),
        source_note=source_note,
        generator="template",
        created_at=time.time(),
        scenes=[cover, background, data, outro],  # v0.5.1：去掉“各平台跟进报道”分镜，单条固定 4 屏
        event_keys=[str(fact.get("key") or "")],
    )


def _daily_script(facts: list[dict], meta: dict) -> VideoScript:
    date_short = meta.get("date_short") or datetime.now().strftime("%m月%d日")
    date_full = meta.get("date_label", "")
    total_events = int(meta.get("event_count") or len(facts))
    platform_total = int(meta.get("platform_total") or 0)
    top_platforms: list[str] = []
    for f in facts:
        for p in f.get("platforms") or []:
            if p not in top_platforms:
                top_platforms.append(p)
            if len(top_platforms) >= 6:
                break
        if len(top_platforms) >= 6:
            break

    script_title = f"{date_short} 热点速览"
    first_art = _article_info(facts[0]) if facts else {"ok": False, "speech": [], "brief": ""}
    first_title = str(facts[0].get("title") or "").strip() if facts else ""
    if first_art.get("ok") and first_art.get("speech"):
        first_lead, _ = _lead_and_rest(first_art["speech"], 70)
        cover_hook = _finish_sentence(f"先看头条：{first_title}。{''.join(first_lead)}")
    elif first_art.get("ok") and first_art.get("brief"):
        cover_hook = _finish_sentence(f"先看头条：{first_title}。{first_art['brief']}")
    else:
        first_summary = str(facts[0].get("summary") or "").strip() if facts else ""
        f_sents = split_sentences(first_summary)
        if f_sents:
            f_lead, _ = _lead_and_rest(f_sents, 70)
            cover_hook = _finish_sentence(f"先看头条：{first_title}。{''.join(f_lead)}")
        elif first_title:
            cover_hook = _finish_sentence(f"先看头条：{first_title}。")
        else:
            cover_hook = "看看今天大家都在关注什么。"
    cover = VideoScene(
        kind="cover",
        heading="热点雷达 · 今日视频",
        title=script_title,
        narration=_finish_sentence(f"今天是{date_short}，带你看今天最受关注的{len(facts)}条热点。{cover_hook}"),
        bullets=[_headline(str(f.get("title") or ""), 52) for f in facts[:4] if f.get("title")],
        platforms=top_platforms[:6],
        platform_total=platform_total,
        footnote=f"{date_full} · 覆盖 {platform_total} 个平台",
    )
    scenes: list[VideoScene] = [cover]
    for i, f in enumerate(facts, start=1):
        title = str(f.get("title") or "").strip()
        summary = str(f.get("summary") or "").strip()
        category = str(f.get("category") or "其他")
        score = float(f.get("score") or 0.0)
        score_s = f"{score:.1f}"
        pc = max(1, int(f.get("platform_count") or 1))
        art = _article_info(f)
        src_name = art["source"] or str(f.get("lead_source") or "")
        src_url = art["url"] or str(f.get("url") or "")
        if art["ok"] and art["speech"]:
            lead, rest = _lead_and_rest(art["speech"], 120)
            body = "".join(lead)
            # 开头一段太短时，再并入下一句完整句子，避免日报口播断断续续
            if len(body) < 48 and rest and len(body) + len(rest[0]) <= 175:
                body += rest[0]
            narration = _finish_sentence(f"第{i}条，{title}。据{_speech_source(src_name)}报道，{body}")
            if len(narration) < 95:
                narration = _finish_sentence(f"{narration.rstrip('。')}。目前共有{pc}个平台报道，综合热度{score_s}分")
            bullets = art["points"][:3] or [_bullet_text(body, 72)]
        else:
            sum_sents = split_sentences(summary)
            lead, _ = _lead_and_rest(sum_sents, 100)
            brief_part = "".join(lead)
            narration = _finish_sentence(
                f"第{i}条，{title}。{brief_part}目前共有{pc}个平台报道，综合热度{score_s}分。"
            )
            bullets = _summary_units(summary, 72, 3) or [_bullet_text(title, 72)]
        scenes.append(VideoScene(
            kind="point",
            heading=f"热点 {i:02d} · {category}",
            title=title,
            narration=narration,
            bullets=bullets[:3],
            metrics=_point_metrics(f),
            platforms=list(f.get("platforms") or [])[:8],
            category=category,
            level=str(f.get("level") or ""),
            score=score,
            event_key=str(f.get("key") or ""),
            source_name=src_name,
            source_url=src_url,
        ))
    outro = VideoScene(
        kind="outro",
        heading="热点雷达 NewsRadar",
        title="明天见",
        narration=(
            "以上就是今天的全网热点。想看每条新闻的完整报道和来源，"
            "欢迎打开热点雷达。我们明天见。"
        ),
        bullets=[
            f"今日共收录 {total_events} 个事件，覆盖 {platform_total} 个平台。",
            "信息来自公开报道，以原文为准。",
        ],
        footnote=DISCLAIMER,
    )
    scenes.append(outro)
    source_note = (
        f"信息来源：{'、'.join(top_platforms)}等公开平台 ｜ 今日共 {total_events} 个事件"
        if top_platforms else f"信息来源：公开平台 ｜ 今日共 {total_events} 个事件"
    )
    return VideoScript(
        kind="daily",
        title=script_title,
        subtitle=f"{date_full} · 精选 {len(facts)} 条热点",
        date_label=date_full,
        source_note=source_note,
        generator="template",
        created_at=time.time(),
        scenes=scenes,
        event_keys=[str(f.get("key") or "") for f in facts],
    )


def build_template_script(kind: str, facts: list[dict], meta: dict | None = None) -> VideoScript:
    """按固定模板生成文稿（不需要网络/大模型）。"""
    meta = dict(meta or {})
    if kind == "single":
        if not facts:
            raise ScriptGenerationError("缺少事件事实卡，无法生成单条视频文稿")
        return _single_script(facts[0], meta)
    if kind == "daily":
        if not facts:
            raise ScriptGenerationError("缺少事件事实卡，无法生成日报视频文稿")
        return _daily_script(facts, meta)
    raise ScriptGenerationError(f"未知的视频类型: {kind}")


# ---------------------------------------------------------------------- 大模型改写
LLM_SYSTEM_PROMPT = (
    "你是严谨的中文新闻短视频编导。你只能使用用户提供的事实卡内容进行口语化改写，"
    "不得编造事实、数字、人物、引语或因果关系；不确定的信息不要补充。"
    "不要使用“震惊”“炸裂”等标题党词汇，不要使用表情符号。只输出 JSON，不要输出 Markdown 代码块或解释。"
)


def llm_is_configured(cfg: dict | None, require_enabled: bool = True) -> bool:
    cfg = cfg or {}
    if require_enabled and not cfg.get("enabled"):
        return False
    return bool(str(cfg.get("api_key") or "").strip() and str(cfg.get("base_url") or "").strip()
                and str(cfg.get("model") or "").strip())


def build_llm_messages(kind: str, facts: list[dict], meta: dict, template: VideoScript) -> list[dict]:
    scene_plan = []
    for i, s in enumerate(template.scenes):
        role = {
            "cover": "封面：钩子与主题",
            "point": "要点场景：讲清来龙去脉",
            "data": "数据场景：复述热度数据（数据由程序保留，可只写过渡口播）",
            "outro": "结尾：总结与提示以原文为准",
        }.get(s.kind, "要点场景")
        scene_plan.append({
            "index": i,
            "kind": s.kind,
            "用途": role,
            "模板口播": s.narration,
            "模板画面标题": s.title,
        })
    limits = []
    for s in template.scenes:
        if s.kind == "cover":
            limits.append("封面口播 40~90 字，先交代事件再展开关键信息")
        elif s.kind == "outro":
            limits.append("结尾口播 <= 60 字")
        elif s.kind == "data":
            limits.append("数据场景口播 <= 65 字")
        elif kind == "daily":
            limits.append("日报单条新闻口播 70~140 字，完整讲清一条新闻")
        else:
            limits.append("单条要点口播 120~240 字，按“背景—进展—细节/数字”的顺序连贯展开")
    schema = (
        '{"title":"视频标题","subtitle":"一句话副标题","scenes":['
        '{"kind":"cover|point|data|outro","heading":"小标题","title":"画面主标题",'
        '"narration":"口播解说","bullets":["画面要点1","画面要点2"],"footnote":"备注"}]}'
    )
    facts_payload = [{k: v for k, v in f.items() if k != "article_excerpt"} for f in (facts or [])]
    prompt = (
        f"视频类型：{kind}（single=单条新闻视频，daily=今日多条热点速览）\n"
        f"日期：{meta.get('date_label', '')}\n"
        f"事实卡（JSON，仅可使用其中信息）：\n{json.dumps(facts_payload, ensure_ascii=False, indent=2)}\n\n"
        f"请严格按以下 {len(template.scenes)} 个场景的顺序和 kind 输出（kind 不要改）：\n"
        f"{json.dumps(scene_plan, ensure_ascii=False, indent=2)}\n\n"
        "要求：\n"
        "- 输出纯 JSON，结构示例：" + schema + "\n"
        "- scenes 数量必须正好是 " + str(len(template.scenes)) + " 个，kind 顺序与上面一致；\n"
        "- 口播限制：" + "；".join(limits) + "；\n"
        "- 每个 point 场景给 2~3 条 bullets，每条 15~45 字（最长不超过 60 字），cover/outro 的 bullets 不超过 2 条；data 场景 bullets 可为空；\n"
        "- bullets 必须是完整的短句或完整分句，句尾用句号；严禁用省略号（… 或 ...）截断，也不要半句话；\n"
        "- 口播要像正常的新闻解说：句子完整、有头有尾、前后连贯，按“背景—进展—细节/数字”的顺序展开；不要用零散短语堆砌，不要断断续续；\n"
        "- 优先完整使用事实卡里 article.speech_sentences（完整原句）和 article.key_points（完整要点）的信息充实口播，讲清“谁、何时、发生了什么、有什么数字”；没有原文时只用 summary；\n"
        "- 单条视频只有 4 屏（封面、要点、数据、结尾），没有“各平台跟进报道”场景；不要新增场景；\n"
        "- title 适合大字展示，不超过 24 字；heading 不超过 14 字；画面要点具体、完整。"
    )
    return [
        {"role": "system", "content": LLM_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]


def _clean_line(text, limit: int = 240) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    s = s.strip("“”\"' ")
    if limit and len(s) > limit:
        s = s[:limit].rstrip("，,；;、：: ")
    return s


def _has_ellipsis_tail(text: str) -> bool:
    return bool(re.search(r"(?:…+|\.{3,})\s*$", str(text or "").strip()))


def parse_llm_response(content: str, template: VideoScript, model: str = "llm") -> VideoScript:
    """解析并校验大模型返回的 JSON，合并回模板骨架；失败抛出 ScriptGenerationError。

    v0.5.1：大模型口播/要点若用省略号截断或为空，直接回退到完整的模板句子，保证成片没有半句、没有省略号结尾。
    """
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ScriptGenerationError("大模型返回内容不是 JSON")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ScriptGenerationError(f"大模型返回 JSON 解析失败: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise ScriptGenerationError("大模型返回缺少 scenes 字段")
    raw_scenes = data["scenes"]
    if len(raw_scenes) != len(template.scenes):
        raise ScriptGenerationError(
            f"大模型返回场景数 {len(raw_scenes)} 与模板 {len(template.scenes)} 不一致"
        )
    new_scenes: list[VideoScene] = []
    for base, raw in zip(template.scenes, raw_scenes):
        if not isinstance(raw, dict):
            raise ScriptGenerationError("大模型返回的场景格式不正确")
        raw_narration = _clean_line(raw.get("narration"), 400)
        if not raw_narration or len(raw_narration) < 4 or _has_ellipsis_tail(raw_narration):
            narration = base.narration
        else:
            if base.kind == "cover":
                n_limit = 110
            elif base.kind == "data":
                n_limit = 90
            elif base.kind == "outro":
                n_limit = 75
            elif template.kind == "daily":
                n_limit = 190
            else:
                n_limit = 280
            narration = complete_sentence(raw_narration, n_limit)
        if not narration:
            raise ScriptGenerationError("大模型返回的口播内容为空")
        bullets: list[str] = []
        for x in (raw.get("bullets") or []):
            t = _clean_line(x, 110)
            if not t or _has_ellipsis_tail(t):
                continue  # 用省略号截断的半句话不采用
            b = complete_sentence(t, 72)
            if b and b not in bullets:
                bullets.append(b)
        bullets = bullets[:3]
        if base.kind == "point":
            if len(bullets) < 2:
                bullets = [complete_sentence(b, 72) for b in base.bullets][:3]
        elif base.kind in ("cover", "data"):
            bullets = [complete_sentence(b, 72) for b in base.bullets]
        elif base.kind == "outro" and not bullets:
            bullets = [complete_sentence(b, 72) for b in base.bullets]
        scene = VideoScene(
            kind=base.kind,  # 场景类型由程序骨架决定，保证版式稳定
            heading=clip_text(_clean_line(raw.get("heading") or base.heading, 24), 16),
            title=clip_text(_clean_line(raw.get("title") or base.title, 40), 28),
            narration=narration,
            bullets=bullets,
            metrics=list(base.metrics),
            platforms=list(base.platforms),
            platform_total=base.platform_total,
            category=base.category,
            level=base.level,
            score=base.score,
            footnote=_clean_line(raw.get("footnote") or base.footnote, 36),
            event_key=base.event_key,
            source_name=base.source_name,
            source_url=base.source_url,
            media_path=base.media_path,
            media_kind=base.media_kind,
            media_credit=base.media_credit,
            media_url=base.media_url,
            media_video=base.media_video,
        )
        new_scenes.append(scene)
    return VideoScript(
        kind=template.kind,
        title=clip_text(_clean_line(data.get("title") or template.title, 40), 28),
        subtitle=clip_text(_clean_line(data.get("subtitle") or template.subtitle, 60), 40),
        date_label=template.date_label,
        source_note=template.source_note,
        generator=f"llm:{model}",
        created_at=time.time(),
        scenes=new_scenes,
        event_keys=list(template.event_keys),
    )


def generate_script_with_llm(kind: str, facts: list[dict], meta: dict, llm_cfg: dict,
                             template: VideoScript | None = None,
                             timeout: float | None = None) -> VideoScript:
    """调用 OpenAI 兼容的 /chat/completions 接口改写文稿；任何失败都抛出 ScriptGenerationError。"""
    cfg = dict(llm_cfg or {})
    if not llm_is_configured(cfg, require_enabled=False):
        raise ScriptGenerationError("未配置大模型：请在 设置 → 视频工坊 填写接口地址、模型和 API Key")
    template = template or build_template_script(kind, facts, meta)
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    url = base_url if base_url.endswith("/chat/completions") else base_url + "/chat/completions"
    model = str(cfg.get("model") or "").strip()
    payload = {
        "model": model,
        "messages": build_llm_messages(kind, facts, meta, template),
        "temperature": 0.5,
        "max_tokens": 2200,
        "stream": False,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {str(cfg.get('api_key') or '').strip()}",
            "User-Agent": "NewsRadar-VideoStudio/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout or cfg.get("timeout") or 60)) as resp:
            body = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", "replace")[:200]
        except Exception:  # noqa: BLE001
            pass
        raise ScriptGenerationError(f"大模型接口返回 HTTP {exc.code}：{detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise ScriptGenerationError(f"无法连接大模型接口：{exc.reason}") from exc
    except Exception as exc:  # noqa: BLE001
        raise ScriptGenerationError(f"调用大模型失败：{type(exc).__name__}: {exc}") from exc
    try:
        data = json.loads(body)
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:  # noqa: BLE001
        raise ScriptGenerationError("大模型接口返回格式异常（缺少 choices[0].message.content）") from exc
    return parse_llm_response(content, template, model=model)


def script_to_markdown(script: VideoScript) -> str:
    """导出人类可读的分镜文稿（Markdown）。"""
    lines = [f"# {script.title or '热点视频文稿'}", ""]
    if script.subtitle:
        lines.append(f"> {script.subtitle}")
    lines.append("")
    lines.append(f"- 类型：{'单条新闻' if script.kind == 'single' else '今日热点速览'}")
    lines.append(f"- 日期：{script.date_label}")
    lines.append(f"- 文稿生成：{script.generator}")
    if script.total_duration:
        lines.append(f"- 预计总时长：{script.total_duration:.1f} 秒")
    lines.append("")
    for i, s in enumerate(script.scenes, start=1):
        dur = f"（约 {s.duration:.1f} 秒）" if s.duration else ""
        lines.append(f"## {i:02d} · {s.kind_label}｜{s.heading or s.title}{dur}")
        lines.append("")
        if s.title and s.kind != "cover":
            lines.append(f"**画面标题：** {s.title}")
            lines.append("")
        lines.append(f"**口播：** {s.narration}")
        if s.bullets:
            lines.append("")
            lines.append("**画面要点：**")
            for b in s.bullets:
                lines.append(f"- {b}")
        if s.source_url:
            lines.append("")
            lines.append(f"**原文来源：** {s.source_name or '公开报道'} · {s.source_url}")
        if s.media_url:
            lines.append(f"**画面素材：** {s.source_name or '图源'} · {s.media_kind or 'image'} · {s.media_url}")
        if s.metrics:
            lines.append("")
            lines.append("**数据：** " + " ｜ ".join(f"{m.get('label')} {m.get('value')}" for m in s.metrics))
        if s.platforms:
            lines.append("")
            lines.append(f"**报道平台：** {'、'.join(s.platforms)}")
        lines.append("")
    if script.source_note:
        lines.append(f"---\n{script.source_note}")
    lines.append("\n> 本视频为 AI 辅助生成的新闻卡片快剪，信息以各平台原文为准。")
    lines.append("")
    return "\n".join(lines)