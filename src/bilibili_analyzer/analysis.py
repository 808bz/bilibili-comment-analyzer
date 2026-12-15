"""
结构化 AI 分析模块（P2）

职责：对抽样样本做逐条结构化分析（情绪三分类、主题、痛点、需求），
输出可复核的统计结果。支持 DeepSeek（LLM）与离线启发式两种分析器；
LLM 解析失败时自动回退到启发式分析，并记录来源便于追溯。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .config import Config
from .loader import Comment

SENTIMENTS = ("positive", "neutral", "negative")
SENTIMENT_LABELS = {"positive": "正面", "neutral": "中性", "negative": "负面"}

# 预设主题分类（V1 3.4：玩法/匹配/数值/活动/氪金/bug/剧情/画面/社交等）
TOPIC_TAXONOMY = [
    "玩法", "匹配", "数值", "活动", "氪金", "bug",
    "剧情", "画面", "音乐", "社交", "性能", "运营", "内容",
]

DEFAULT_BATCH_SIZE = 20
# 提示词版本号：修改提示词后需递增，使分析缓存失效
PROMPT_VERSION = "1"
LOW_CONFIDENCE_THRESHOLD = 0.6
PAIN_CATEGORIES = ("问题描述", "原因推测", "解决建议")

# 启发式分析用词典（仅用于离线/回退，明确标注来源）
POSITIVE_WORDS = (
    "好玩", "喜欢", "很棒", "赞", "绝", "强", "丝滑", "良心", "精彩", "满意",
    "惊艳", "泪目", "神", "优秀", "爱了", "好看", "爽", "不错", "顶", "支持",
    "期待", "感动", "燃", "精致", "舒适", "舒服", "好听",
)
NEGATIVE_WORDS = (
    "坑", "差", "烂", "贵", "慢", "卡", "崩", "闪退", "垃圾", "无聊", "失望",
    "恶心", "难", "不行", "过分", "毛病", "问题", "炸", "凉", "劝退", "离谱",
    "敷衍", "骗", "亏", "烦", "糟糕", "bug", "崩溃",
)
NEED_WORDS = (
    "建议", "希望", "能不能", "要求", "求", "应该", "可以", "优化", "改进",
    "增加", "减少", "快点", "请", "别", "期待", "想要", "快点出",
)
TOPIC_KEYWORDS: dict[str, tuple[str, ...]] = {
    "玩法": ("玩法", "机制", "模式", "系统", "关卡", "操作"),
    "匹配": ("匹配", "排位", "队友", "匹配机制"),
    "数值": ("数值", "平衡", "超标", "强度", "属性", "伤害", "装备"),
    "活动": ("活动", "福利", "奖励", "版本", "更新", "副本", "任务"),
    "氪金": ("氪金", "充值", "付费", "月卡", "抽卡", "礼包", "消费", "氪"),
    "bug": ("bug", "闪退", "崩溃", "卡死", "故障", "bug了"),
    "剧情": ("剧情", "故事", "主线", "文案"),
    "画面": ("画面", "画质", "美术", "特效", "建模", "风格"),
    "音乐": ("音乐", "bgm", "音效", "配乐"),
    "社交": ("社交", "组队", "好友", "联机", "聊天"),
    "性能": ("优化", "发热", "卡顿", "掉帧", "帧率", "性能"),
    "运营": ("运营", "官方", "策划", "客服", "维护", "公告"),
    "内容": ("内容", "二创", "创作", "视频", "直播"),
}


@dataclass
class CommentAnalysis:
    """单条评论的结构化分析结果。"""

    comment_id: str
    sentiment: str = "neutral"
    topics: list[str] = field(default_factory=list)
    other_topics: list[str] = field(default_factory=list)
    is_pain: bool = False
    is_need: bool = False
    pain_text: str = ""
    pain_category: str = ""
    confidence: float = 0.0
    source: str = "llm"  # llm / heuristic / heuristic_fallback
    needs_review: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "comment_id": self.comment_id,
            "sentiment": self.sentiment,
            "topics": self.topics,
            "other_topics": self.other_topics,
            "is_pain": self.is_pain,
            "is_need": self.is_need,
            "pain_text": self.pain_text,
            "pain_category": self.pain_category,
            "confidence": round(self.confidence, 2),
            "source": self.source,
            "needs_review": self.needs_review,
        }


# ──────────────────────────────────────────────
# LLM 分析
# ──────────────────────────────────────────────

_SYSTEM_PROMPT = """你是游戏社区舆情分析师。下面是一批玩家评论，请对【每条评论】输出结构化分析，严格按 JSON 格式返回，不要输出其他任何内容。

主题范围（只能从中选择，最多 2 个）：玩法、匹配、数值、活动、氪金、bug、剧情、画面、音乐、社交、性能、运营、内容。
如果评论主题不在上述列表，把它写进 other_topics（1 条短语，不超过 8 字）。
情绪三选一：positive（正面）、neutral（中性）、negative（负面）。注意：客观描述、提问、信息分享、无明确情绪偏向的评论判为 neutral；只有明确的负面抱怨/批评才判 negative。
is_pain：评论是否在抱怨或指出问题（负面或中性且包含问题）。
is_need：评论是否提出建议、诉求或期待。
pain_category：仅当 is_pain 或 is_need 为 true 时填写：问题描述 / 原因推测 / 解决建议。
pain_text：把问题或诉求浓缩成一句话（不超过 20 字），没有则填空字符串。
confidence：0~1，你对该条判断的把握程度；低于 0.6 表示需要人工复核。

JSON 格式：
{"results":[{"index":1,"sentiment":"positive","topics":["玩法"],"other_topics":[],"is_pain":false,"is_need":false,"pain_text":"","pain_category":"","confidence":0.9}]}"""


def _default_llm_call(model: str, temperature: float, max_tokens: int) -> Callable[[str], str]:
    """构造默认 LLM 调用：使用 DeepSeek（OpenAI 兼容）。"""
    if not Config.DEEPSEEK_API_KEY:
        raise ValueError("未配置 DEEPSEEK_API_KEY，无法使用 LLM 分析")

    from openai import OpenAI

    client = OpenAI(
        api_key=Config.DEEPSEEK_API_KEY,
        base_url=Config.DEEPSEEK_BASE_URL,
    )
    model = model or Config.DEEPSEEK_MODEL

    def _call(prompt: str) -> str:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""

    return _call


def _parse_batch_json(text: str) -> list[dict[str, Any]]:
    """解析 LLM 返回的 JSON，提取 results 列表。"""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            raise ValueError("LLM 返回内容中未找到 JSON")
        data = json.loads(match.group(0))
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise ValueError("JSON 缺少 results 列表")
    return data["results"]


def _sanitize_result(item: dict[str, Any], fallback: CommentAnalysis) -> CommentAnalysis:
    """校验并规整单条 LLM 结果。"""
    sentiment = item.get("sentiment", "neutral")
    if sentiment not in SENTIMENTS:
        sentiment = fallback.sentiment if fallback.sentiment in SENTIMENTS else "neutral"

    topics = [str(t).strip() for t in (item.get("topics") or []) if str(t).strip()]
    topics = [t for t in topics if t in TOPIC_TAXONOMY][:2]
    other_topics = [str(t).strip() for t in (item.get("other_topics") or []) if str(t).strip()][:1]

    pain_category = str(item.get("pain_category") or "")
    if pain_category not in PAIN_CATEGORIES:
        pain_category = "问题描述" if pain_category else ""

    try:
        confidence = float(item.get("confidence", 0.0))
    except (TypeError, ValueError):
        confidence = 0.0
    confidence = max(0.0, min(1.0, confidence))

    return CommentAnalysis(
        comment_id=fallback.comment_id,
        sentiment=sentiment,
        topics=topics,
        other_topics=other_topics,
        is_pain=bool(item.get("is_pain", False)),
        is_need=bool(item.get("is_need", False)),
        pain_text=str(item.get("pain_text") or "").strip()[:40],
        pain_category=pain_category,
        confidence=confidence,
        source="llm",
        needs_review=confidence < LOW_CONFIDENCE_THRESHOLD,
    )


def analyze_sample(
    comments: list[Comment],
    *,
    llm_call: Optional[Callable[[str], str]] = None,
    batch_size: int = DEFAULT_BATCH_SIZE,
    model: str = "",
    temperature: float = 0.2,
    max_tokens: int = 4096,
    retries: int = 1,
    retry_delay: float = 0.5,
) -> tuple[list[CommentAnalysis], list[str]]:
    """对评论批量执行结构化分析，返回（结果列表, 警告列表）。

    llm_call 可注入（测试用）；未提供且无 API Key 时全部回退启发式分析。
    retries：单批 LLM 调用失败后的重试次数（指数退避 retry_delay * 2**n）。
    """
    warnings: list[str] = []
    if llm_call is None:
        try:
            llm_call = _default_llm_call(model=model, temperature=temperature, max_tokens=max_tokens)
        except ValueError as exc:
            warnings.append(str(exc) + "，已回退为启发式分析")
            llm_call = None

    results: list[CommentAnalysis] = []
    for start in range(0, len(comments), batch_size):
        batch = comments[start : start + batch_size]
        if llm_call is None:
            for comment in batch:
                results.append(_heuristic_analyze(comment, source="heuristic"))
            continue

        prompt_lines = [f"[{i + 1}] {c.content}" for i, c in enumerate(batch)]
        prompt = "\n".join(prompt_lines)
        batch_ok = False
        for attempt in range(retries + 1):
            try:
                raw_items = _parse_batch_json(llm_call(prompt))
                by_index = {int(item.get("index", 0)): item for item in raw_items}
                batch_ok = True
                break
            except Exception:
                if attempt < retries:
                    time.sleep(retry_delay * (2 ** attempt))
                else:
                    warnings.append(
                        f"第 {start // batch_size + 1} 批 LLM 重试 {retries} 次仍失败，已回退启发式分析"
                    )
                continue

        if not batch_ok:
            for comment in batch:
                results.append(_heuristic_analyze(comment, source="heuristic_fallback"))
            continue

        for i, comment in enumerate(batch):
            item = by_index.get(i + 1)
            if item is None:
                warnings.append(f"评论 {comment.comment_id} 缺少 LLM 结果，已回退启发式分析")
                results.append(_heuristic_analyze(comment, source="heuristic_fallback"))
            else:
                results.append(_sanitize_result(item, _heuristic_analyze(comment, source="heuristic_fallback")))

    return results, warnings


# ──────────────────────────────────────────────
# 启发式分析（离线 / 回退）
# ──────────────────────────────────────────────

def _count_hits(text: str, words: tuple[str, ...]) -> int:
    lowered = text.lower()
    return sum(1 for word in words if word.lower() in lowered)


def heuristic_analyze(comment: Comment) -> CommentAnalysis:
    return _heuristic_analyze(comment, source="heuristic")


def _heuristic_analyze(comment: Comment, *, source: str) -> CommentAnalysis:
    text = comment.content
    pos = _count_hits(text, POSITIVE_WORDS)
    neg = _count_hits(text, NEGATIVE_WORDS)
    if pos > neg and pos > 0:
        sentiment = "positive"
    elif neg > pos:
        sentiment = "negative"
    else:
        sentiment = "neutral"

    topics: list[str] = []
    for topic, keywords in TOPIC_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            topics.append(topic)
    topics = topics[:2]

    is_need = _count_hits(text, NEED_WORDS) > 0
    is_pain = neg > 0 or _count_hits(text, ("不行", "能不能", "太难", "太贵", "太慢", "太多")) > 0

    pain_text = ""
    pain_category = ""
    if is_pain or is_need:
        sentence = re.split(r"[，。！？;；\n]", text)
        candidate = next((s for s in sentence if _count_hits(s, NEGATIVE_WORDS) or _count_hits(s, NEED_WORDS)), text)
        pain_text = candidate.strip()[:20] or text[:20]
        if is_need:
            pain_category = "解决建议" if any(w in candidate for w in ("建议", "希望", "能不能", "求", "应该", "请", "快点")) else "问题描述"
        else:
            pain_category = "问题描述"

    return CommentAnalysis(
        comment_id=comment.comment_id,
        sentiment=sentiment,
        topics=topics,
        is_pain=is_pain,
        is_need=is_need,
        pain_text=pain_text,
        pain_category=pain_category,
        confidence=0.5,
        source=source,
        needs_review=False,
    )


# ──────────────────────────────────────────────
# 统计汇总
# ──────────────────────────────────────────────

def build_analysis_stats(
    analyses: list[CommentAnalysis],
    comments: Optional[dict[str, Comment]] = None,
    top_n: int = 10,
) -> dict[str, Any]:
    """把逐条分析汇总为可复核的统计结果。"""
    from .clusterer import cluster_pain_texts, merge_topic_labels

    comments = comments or {}

    def _evidence_ids(items: list[CommentAnalysis], limit: int = 3) -> list[str]:
        ordered = sorted(
            items,
            key=lambda a: (
                comments[a.comment_id].likes if a.comment_id in comments else 0,
                len(comments[a.comment_id].content) if a.comment_id in comments else 0,
            ),
            reverse=True,
        )
        return [a.comment_id for a in ordered[:limit]]

    def _evidence_text(comment_id: str) -> str:
        comment = comments.get(comment_id)
        return comment.content[:120] if comment else ""

    # 1. 情绪
    sentiment_counts = {s: 0 for s in SENTIMENTS}
    for analysis in analyses:
        sentiment_counts[analysis.sentiment] = sentiment_counts.get(analysis.sentiment, 0) + 1
    total = len(analyses) or 1

    # 2. 主题
    topic_counts, comment_topics = merge_topic_labels(analyses)

    topic_stats = []
    for topic, count in sorted(topic_counts.items(), key=lambda kv: -kv[1]):
        members = [a for a in analyses if topic in comment_topics.get(a.comment_id, [])]
        senti = {s: 0 for s in SENTIMENTS}
        for a in members:
            senti[a.sentiment] = senti.get(a.sentiment, 0) + 1
        topic_stats.append({
            "topic": topic,
            "count": count,
            "share": round(count / total, 4),
            "sentiment": senti,
            "evidence_ids": _evidence_ids(members),
            "evidence": [_evidence_text(cid) for cid in _evidence_ids(members)],
        })

    # 3. 痛点聚类
    pain_entries = [a for a in analyses if a.is_pain or (a.is_need and a.pain_text)]
    pain_clusters = cluster_pain_texts(pain_entries)
    pain_points = []
    for cluster in pain_clusters:
        items = cluster["items"]
        neg_count = sum(1 for a in items if a.sentiment == "negative")
        categories = {cat: sum(1 for a in items if a.pain_category == cat) for cat in PAIN_CATEGORIES}
        pain_points.append({
            "rank": len(pain_points) + 1,
            "problem": cluster["representative"],
            "frequency": len(items),
            "severity": round(neg_count / len(items), 4) if items else 0.0,
            "categories": categories,
            "evidence_ids": _evidence_ids(items),
            "evidence": [_evidence_text(cid) for cid in _evidence_ids(items)],
        })
    pain_points.sort(key=lambda p: (-p["frequency"], -p["severity"]))
    for rank, point in enumerate(pain_points, start=1):
        point["rank"] = rank
    pain_points = pain_points[:top_n]

    # 4. 需求聚类
    need_entries = [a for a in analyses if a.is_need]
    need_clusters = cluster_pain_texts(need_entries)
    needs = []
    for cluster in need_clusters:
        items = cluster["items"]
        needs.append({
            "need": cluster["representative"],
            "frequency": len(items),
            "evidence_ids": _evidence_ids(items),
        })
    needs.sort(key=lambda n: -n["frequency"])
    needs = needs[:top_n]

    review_ids = [a.comment_id for a in analyses if a.needs_review or a.source == "heuristic_fallback"]

    return {
        "total_analyzed": len(analyses),
        "sentiment": sentiment_counts,
        "sentiment_share": {s: round(c / total, 4) for s, c in sentiment_counts.items()},
        "topics": topic_stats,
        "pain_points": pain_points,
        "needs": needs,
        "review_ids": review_ids,
        "review_count": len(review_ids),
        "sources": {s: sum(1 for a in analyses if a.source == s) for s in ("llm", "heuristic", "heuristic_fallback")},
    }

