"""基于关键词权重的新闻分类器（内容优先）。

规则：
- 始终先根据 标题/摘要 的内容关键词打分（标题命中权重×3 + 摘要命中权重×1）；
- 新闻源固定类别 / 榜单分类只作为“提示”（hint）：给该类别加一点基础分，
  当内容明显指向别的类别时，以内容为准（例如东方财富的时政新闻会归入时事政策）；
- 内容关键词最高分达到阈值 → 判为该类别；否则若来源有提示类别则回退到提示类别；
- 都没有才归为“其他”。

关键词表在 config/category_keywords.json 中，可随时自行增删。
"""
from __future__ import annotations

from ..models import Category

# 来源/榜单类别提示的基础加分（低于 min_score，单独不足以决定类别，只影响势均力敌的情况）
DEFAULT_HINT_BONUS = 1.0


class NewsClassifier:
    def __init__(self, keyword_map: dict[str, dict[str, float]] | None, min_score: float = 2.0,
                 hint_bonus: float = DEFAULT_HINT_BONUS):
        self.min_score = float(min_score)
        self.hint_bonus = max(0.0, float(hint_bonus))
        self._keywords: dict[str, list[tuple[str, float]]] = {}
        for cat, kws in (keyword_map or {}).items():
            if cat not in Category.values():
                continue
            self._keywords[cat] = [(str(k).lower(), float(w)) for k, w in kws.items() if str(k).strip()]

    def category_scores(self, title: str, summary: str = "", hint: str | None = None) -> dict[str, float]:
        """返回每个类别的关键词得分；hint 只给对应类别加 hint_bonus 分。"""
        tl = (title or "").lower()
        sl = (summary or "").lower()
        scores: dict[str, float] = {}
        for cat, kws in self._keywords.items():
            score = 0.0
            for kw, weight in kws:
                if kw in tl:
                    score += weight * 3.0
                elif kw in sl:
                    score += weight
            scores[cat] = score
        if hint and hint in Category.values():
            scores[hint] = scores.get(hint, 0.0) + self.hint_bonus
        return {cat: round(s, 3) for cat, s in scores.items()}

    def classify(self, title: str, summary: str = "", hint: str | None = None) -> str:
        """内容关键词优先；内容信号不足时才用 hint（来源/榜单给出的类别提示）兜底。"""
        scores = self.category_scores(title, summary, hint)
        best_cat = Category.OTHER.value
        best = 0.0
        for cat, s in scores.items():
            if s > best:
                best, best_cat = s, cat
        if best >= self.min_score:
            return best_cat
        if hint and hint in Category.values():
            return hint
        return Category.OTHER.value