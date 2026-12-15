"""
主题聚类模块（P2）

职责：合并同义主题（避免碎片化），对痛点/需求文本做相似聚类，
自动把高频未预设主题提升为正式主题，低频归入「其他」。
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .analysis import TOPIC_TAXONOMY

# 主题同义词表（归一化后匹配）
TOPIC_SYNONYMS: dict[str, tuple[str, ...]] = {
    "氪金": ("氪金", "充值", "付费", "月卡", "抽卡", "花钱", "礼包", "消费", "氪", "课金"),
    "bug": ("bug", "闪退", "崩溃", "卡死", "故障", "黑屏"),
    "性能": ("优化", "发热", "卡顿", "掉帧", "帧率", "性能", "流畅度"),
    "数值": ("数值", "强度", "平衡", "超标", "属性", "伤害", "装备"),
    "匹配": ("匹配", "排位", "队友", "匹配机制", "elo"),
    "运营": ("运营", "官方", "策划", "客服", "维护", "公告", "补偿"),
    "活动": ("活动", "福利", "奖励", "版本", "更新", "副本", "任务"),
    "剧情": ("剧情", "故事", "主线", "文案", "剧情线"),
    "画面": ("画面", "画质", "美术", "特效", "建模", "风格", "立绘"),
    "音乐": ("音乐", "bgm", "音效", "配乐"),
    "社交": ("社交", "组队", "好友", "联机", "聊天", "公会"),
    "玩法": ("玩法", "机制", "模式", "系统", "关卡", "操作", "手感"),
    "内容": ("内容", "二创", "创作", "视频", "直播"),
}

DEFAULT_PHRASE_THRESHOLD = 0.55
DEFAULT_TOPIC_THRESHOLD = 0.6
PROMOTE_MIN = 2
OTHER_TOPIC = "其他"


def normalize_phrase(text: str) -> str:
    """归一化短语：小写、去空白/标点/emoji。"""
    text = text.lower()
    text = re.sub(r"[\s\W_]+", "", text, flags=re.UNICODE)
    return text


def phrase_similarity(a: str, b: str) -> float:
    """短语相似度（归一化后）。"""
    na, nb = normalize_phrase(a), normalize_phrase(b)
    if not na or not nb:
        return 0.0
    return SequenceMatcher(None, na, nb, autojunk=False).ratio()


def cluster_phrases(phrases: list[str], threshold: float = DEFAULT_PHRASE_THRESHOLD) -> list[list[str]]:
    """贪心聚类：按出现顺序，与已有簇代表比较，相似则入簇。"""
    clusters: list[list[str]] = []
    for phrase in phrases:
        for cluster in clusters:
            if phrase_similarity(phrase, cluster[0]) >= threshold:
                cluster.append(phrase)
                break
        else:
            clusters.append([phrase])
    return clusters


def cluster_pain_texts(entries: list[Any], threshold: float = DEFAULT_PHRASE_THRESHOLD) -> list[dict[str, Any]]:
    """对痛点/需求条目按 pain_text 聚类。

    entries: 含 pain_text 属性的对象（CommentAnalysis）。
    返回 [{"representative": str, "items": [...]}]，按簇大小降序。
    """
    clusters: list[dict[str, Any]] = []
    for entry in entries:
        text = (entry.pain_text or "").strip()
        if not text:
            continue
        for cluster in clusters:
            if phrase_similarity(text, cluster["representative"]) >= threshold:
                cluster["items"].append(entry)
                break
        else:
            clusters.append({"representative": text, "items": [entry]})
    clusters.sort(key=lambda c: -len(c["items"]))
    return clusters


def merge_topic_labels(
    analyses: list[Any],
    *,
    taxonomy: tuple[str, ...] = tuple(TOPIC_TAXONOMY),
    synonym_map: dict[str, tuple[str, ...]] = TOPIC_SYNONYMS,
    threshold: float = DEFAULT_TOPIC_THRESHOLD,
    promote_min: int = PROMOTE_MIN,
) -> tuple[dict[str, int], dict[str, list[str]]]:
    """把每条评论的主题/其他主题合并为规范主题。

    返回:
        counts: 规范主题 -> 评论条数
        comment_topics: comment_id -> 规范主题列表
    """
    # 同义词归一化查找表
    synonym_lookup: dict[str, str] = {}
    for canonical, synonyms in synonym_map.items():
        for synonym in synonyms:
            synonym_lookup[normalize_phrase(synonym)] = canonical

    counts: dict[str, int] = {}
    comment_topics: dict[str, list[str]] = {}
    free_clusters: list[dict[str, Any]] = []  # {"norm", "raw", "members": [comment_id]}

    for analysis in analyses:
        assigned: list[str] = []
        for label in list(analysis.topics) + list(analysis.other_topics):
            label = (label or "").strip()
            if not label:
                continue
            norm = normalize_phrase(label)

            # 1) 预置主题 / 同义词
            if label in taxonomy or label in synonym_lookup:
                canonical = label if label in taxonomy else synonym_lookup[label]
                if canonical not in assigned:
                    assigned.append(canonical)
                continue

            # 2) 相似聚类
            for cluster in free_clusters:
                if SequenceMatcher(None, norm, cluster["norm"], autojunk=False).ratio() >= threshold:
                    cluster["members"].append(analysis.comment_id)
                    cluster["raws"].add(label)
                    if cluster["canonical"] not in assigned:
                        assigned.append(cluster["canonical"])
                    break
            else:
                canonical = label[:10]
                free_clusters.append({
                    "norm": norm,
                    "canonical": canonical,
                    "raws": {label},
                    "members": [analysis.comment_id],
                })
                if canonical not in assigned:
                    assigned.append(canonical)

        if assigned:
            comment_topics[analysis.comment_id] = assigned

    # 3) 自由簇：高频提升为新主题，低频归入「其他」
    free_canonicals: set[str] = set()
    for cluster in free_clusters:
        size = len(cluster["members"])
        canonical = cluster["canonical"] if size >= promote_min else OTHER_TOPIC
        free_canonicals.add(canonical)
        counts[canonical] = counts.get(canonical, 0) + size

    # 4) 预置主题计数（每条评论每个主题计 1 条）
    for comment_id, topics in comment_topics.items():
        for topic in topics:
            if topic not in free_canonicals:
                counts[topic] = counts.get(topic, 0) + 1

    return counts, comment_topics