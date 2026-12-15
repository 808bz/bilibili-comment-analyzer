"""
抽样模块（P1）

职责：根据点赞/互动量、时间、文本长度等可用字段进行分层随机抽样，
保存抽样规则、随机种子与最终样本量，保证结果可复现。
数据量较小时直接全量分析。
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional

from .loader import Comment

# 默认抽样比例：V1 建议 10% ~ 20%，取 15%
DEFAULT_RATIO = 0.15
MIN_SAMPLE_SIZE = 100
MAX_SAMPLE_SIZE = 2000
# 评论数不超过该值时直接全量分析
FULL_ANALYSIS_THRESHOLD = 1000

_STRATA_CANDIDATES = ("likes", "time", "length")


def _likes_bin(likes: int) -> str:
    if likes <= 0:
        return "0"
    if likes <= 10:
        return "1-10"
    if likes <= 100:
        return "11-100"
    if likes <= 1000:
        return "101-1000"
    return "1000+"


def _length_bin(length: int) -> str:
    if length <= 20:
        return "0-20"
    if length <= 50:
        return "21-50"
    if length <= 100:
        return "51-100"
    if length <= 200:
        return "101-200"
    return "200+"


def _time_key(comment: Comment) -> str:
    if comment.time_dt is None:
        return "unknown"
    return comment.time_dt.strftime("%Y-%m-%d")


def _stratum_key(comment: Comment, fields: tuple[str, ...]) -> str:
    parts = []
    for fld in fields:
        if fld == "likes":
            parts.append(_likes_bin(comment.likes))
        elif fld == "time":
            parts.append(_time_key(comment))
        elif fld == "length":
            parts.append(_length_bin(len(comment.content)))
    return "|".join(parts)


def _available_strata_fields(comments: list[Comment]) -> tuple[str, ...]:
    """按 V1 优先级选择可用分层字段：点赞/互动量 → 时间 → 文本长度。"""
    fields: list[str] = []
    if any(c.likes > 0 for c in comments):
        fields.append("likes")
    if sum(1 for c in comments if c.time_dt is not None) >= max(1, len(comments) // 2):
        fields.append("time")
    fields.append("length")
    return tuple(fields)


def _allocate(target: int, strata: dict[str, list[int]], rng: random.Random) -> dict[str, int]:
    """按规模比例分配各层样本量（每非空层至少 1 条），再按最大余数法补齐。"""
    sizes = {key: len(pool) for key, pool in strata.items() if pool}
    total = sum(sizes.values())
    if target <= 0 or total == 0:
        return {}

    alloc = {key: max(1, (target * size) // total) for key, size in sizes.items()}
    used = sum(alloc.values())

    if used > target:
        # 超发时从占比最大的层开始削减
        for key in sorted(sizes, key=lambda k: (-sizes[k], alloc[k])):
            if used <= target:
                break
            if alloc[key] > 1:
                alloc[key] -= 1
                used -= 1
    elif used < target:
        # 不足时按剩余小数部分从大到小补足
        remaining = target - used
        fractions = {
            key: sizes[key] * target / total - (target * size) // total
            for key, size in sizes.items()
        }
        for key in sorted(fractions, key=lambda k: -fractions[k]):
            if remaining == 0:
                break
            alloc[key] += 1
            remaining -= 1

    return {key: count for key, count in alloc.items() if count > 0}


@dataclass
class SamplingResult:
    sample: list[Comment]
    config: dict[str, Any]
    strata_sizes: dict[str, int] = field(default_factory=dict)


def sample(
    comments: list[Comment],
    *,
    ratio: float = DEFAULT_RATIO,
    seed: int = 42,
    min_sample: int = MIN_SAMPLE_SIZE,
    max_sample: int = MAX_SAMPLE_SIZE,
    full_threshold: int = FULL_ANALYSIS_THRESHOLD,
    strata_fields: Optional[list[str]] = None,
) -> SamplingResult:
    """对清洗后的评论执行抽样。"""
    n = len(comments)
    if n == 0:
        return SamplingResult(
            sample=[],
            config={
                "method": "full",
                "reason": "无有效评论",
                "ratio": ratio,
                "seed": seed,
                "target_count": 0,
                "actual_count": 0,
                "strata_fields": [],
                "strata_sizes": {},
                "full_analysis": True,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            },
        )

    chosen_fields = tuple(strata_fields) if strata_fields else _available_strata_fields(comments)
    chosen_fields = tuple(f for f in chosen_fields if f in _STRATA_CANDIDATES)

    if n <= full_threshold:
        return SamplingResult(
            sample=list(comments),
            config={
                "method": "full",
                "reason": f"有效评论数 {n} 不超过阈值 {full_threshold}，全量分析",
                "ratio": ratio,
                "seed": seed,
                "target_count": n,
                "actual_count": n,
                "strata_fields": list(chosen_fields),
                "strata_sizes": {},
                "full_analysis": True,
                "timestamp": datetime.now().isoformat(timespec="seconds"),
            },
        )

    target = int(round(n * ratio))
    target = max(min_sample, min(target, max_sample, n))

    strata: dict[str, list[int]] = {}
    for idx, comment in enumerate(comments):
        key = _stratum_key(comment, chosen_fields)
        strata.setdefault(key, []).append(idx)

    rng = random.Random(seed)
    allocation = _allocate(target, strata, rng)
    chosen_indices: list[int] = []
    for key, count in allocation.items():
        pool = strata[key]
        chosen_indices.extend(rng.sample(pool, min(count, len(pool))))
    chosen_indices.sort()

    sample_comments = [comments[idx] for idx in chosen_indices]
    config: dict[str, Any] = {
        "method": "stratified_random",
        "strata_fields": list(chosen_fields),
        "ratio": ratio,
        "seed": seed,
        "target_count": target,
        "actual_count": len(sample_comments),
        "min_sample": min_sample,
        "max_sample": max_sample,
        "full_analysis": False,
        "full_analysis_threshold": full_threshold,
        "strata_sizes": {key: len(pool) for key, pool in strata.items()},
        "sampled_ratio": round(len(sample_comments) / n, 4),
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }

    return SamplingResult(sample=sample_comments, config=config, strata_sizes=config["strata_sizes"])