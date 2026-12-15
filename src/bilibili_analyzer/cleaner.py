"""
数据清洗模块（P1）

职责：对加载后的评论执行去重（完全重复与高度相似重复）与过滤
（纯表情、纯数字、明显广告、乱码、无意义内容），输出 clean_comments
数据集，并记录过滤数量与过滤原因，计算有效率。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Optional

from .loader import Comment, find_ad, is_emoji_only, is_garbled, is_pure_number

# 相似度去重阈值：归一化后文本相似度 ≥ 0.90 视为高度相似重复
SIMILARITY_THRESHOLD = 0.90
# 相似度比较窗口：最多与最近 N 条已保留评论比较，避免大数据下 O(n^2)
SIMILARITY_WINDOW = 200


@dataclass
class FilteredItem:
    comment: Comment
    reason: str
    detail: str = ""


@dataclass
class CleaningResult:
    cleaned: list[Comment]
    filtered: list[FilteredItem]
    stats: dict[str, Any]


def _normalize_for_dedup(content: str) -> str:
    """去重用归一化：折叠空白与换行。"""
    return " ".join(content.split())


def _find_similar(recent: list[tuple[str, str]], normalized: str) -> Optional[str]:
    """在最近窗口中查找高度相似的已保留评论，返回其 comment_id。"""
    for prev_id, prev_norm in recent:
        if SequenceMatcher(None, prev_norm, normalized, autojunk=False).ratio() >= SIMILARITY_THRESHOLD:
            return prev_id
    return None


def clean(comments: list[Comment]) -> CleaningResult:
    """执行去重与过滤，返回保留集、被过滤集与统计。"""
    cleaned: list[Comment] = []
    filtered: list[FilteredItem] = []
    seen: dict[str, str] = {}
    recent: list[tuple[str, str]] = []

    empty_count = 0
    exact_duplicate_count = 0
    similar_duplicate_count = 0
    filtered_counts: dict[str, int] = {}

    for comment in comments:
        content = comment.content
        normalized = _normalize_for_dedup(content)

        if not content:
            empty_count += 1
            filtered.append(FilteredItem(comment, "empty_content", "内容为空"))
            continue

        if normalized in seen:
            exact_duplicate_count += 1
            filtered.append(FilteredItem(comment, "exact_duplicate", f"与评论 {seen[normalized]} 完全重复"))
            continue

        dup_id = _find_similar(recent, normalized)
        if dup_id is not None:
            similar_duplicate_count += 1
            filtered.append(FilteredItem(comment, "similar_duplicate", f"与评论 {dup_id} 高度相似"))
            continue

        reason, detail = _filter_reason(comment)
        if reason:
            filtered_counts[reason] = filtered_counts.get(reason, 0) + 1
            filtered.append(FilteredItem(comment, reason, detail))
            continue

        cleaned.append(comment)
        seen[normalized] = comment.comment_id
        recent.append((comment.comment_id, normalized))
        if len(recent) > SIMILARITY_WINDOW:
            recent.pop(0)

    raw_count = len(comments)
    valid_count = len(cleaned)
    total_filtered = len(filtered)
    dedup_count = exact_duplicate_count + similar_duplicate_count

    stats: dict[str, Any] = {
        "raw_count": raw_count,
        "valid_count": valid_count,
        "valid_rate": round(valid_count / raw_count, 4) if raw_count else 0.0,
        "empty_count": empty_count,
        "exact_duplicate_count": exact_duplicate_count,
        "similar_duplicate_count": similar_duplicate_count,
        "dedup_count": dedup_count,
        "dedup_rate": round(dedup_count / raw_count, 4) if raw_count else 0.0,
        "total_filtered": total_filtered,
        "filtered_rate": round(total_filtered / raw_count, 4) if raw_count else 0.0,
        "filtered_counts": filtered_counts,
        "kept_flagged_long": sum(1 for c in cleaned if "too_long" in c.issues),
    }

    return CleaningResult(cleaned=cleaned, filtered=filtered, stats=stats)


def _filter_reason(comment: Comment) -> tuple[Optional[str], str]:
    """按规则判断是否过滤，返回 (原因, 细节)。"""
    content = comment.content

    ad_hit = find_ad(content)
    if ad_hit:
        return "ad", f"命中广告特征: {ad_hit}"

    if is_garbled(content):
        return "garbled", "检测到乱码特征"

    if is_emoji_only(content):
        return "emoji_only", "纯表情/纯emoji"

    if is_pure_number(content):
        return "pure_number", "纯数字内容"

    if len(content) < 2:
        return "meaningless", "内容过短（少于2个字符）"

    return None, ""


from typing import Optional  # noqa: E402