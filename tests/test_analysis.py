"""analysis 模块单元测试（P2）"""

import json
import unittest
from unittest import mock

from bilibili_analyzer.analysis import (
    CommentAnalysis,
    analyze_sample,
    build_analysis_stats,
    heuristic_analyze,
)
from bilibili_analyzer.config import Config
from bilibili_analyzer.loader import Comment


def make_comment(comment_id: str, content: str, likes: int = 0) -> Comment:
    return Comment(comment_id=comment_id, content=content, likes=likes)


class FakeLLM:
    """可编程的假 LLM：按批返回预设 JSON。"""

    def __init__(self, payload: str, fail_times: int = 0):
        self.payload = payload
        self.fail_times = fail_times
        self.calls = 0

    def __call__(self, prompt: str) -> str:
        self.calls += 1
        if self.calls <= self.fail_times:
            raise RuntimeError("模拟网络故障")
        return self.payload


def json_payload(*items) -> str:
    return json.dumps({"results": list(items)}, ensure_ascii=False)


class TestHeuristicAnalyze(unittest.TestCase):
    def test_positive(self):
        result = heuristic_analyze(make_comment("1", "这游戏真好玩，太棒了"))
        self.assertEqual(result.sentiment, "positive")
        self.assertEqual(result.source, "heuristic")

    def test_negative_with_pain(self):
        result = heuristic_analyze(make_comment("2", "匹配机制太坑了，一直闪退"))
        self.assertEqual(result.sentiment, "negative")
        self.assertTrue(result.is_pain)
        self.assertIn("匹配", result.topics)
        self.assertLessEqual(len(result.topics), 2)  # 主题最多 2 个

    def test_need(self):
        result = heuristic_analyze(make_comment("3", "希望官方优化一下性能，增加跳过功能"))
        self.assertTrue(result.is_need)
        self.assertEqual(result.pain_category, "解决建议")

    def test_neutral(self):
        result = heuristic_analyze(make_comment("4", "今天更新了一个版本"))
        self.assertEqual(result.sentiment, "neutral")
        self.assertFalse(result.is_pain)


class TestAnalyzeSample(unittest.TestCase):
    def test_llm_alignment(self):
        comments = [make_comment("a", "好玩"), make_comment("b", "很坑"), make_comment("c", "一般")]
        llm = FakeLLM(json_payload(
            {"index": 1, "sentiment": "positive", "topics": ["玩法"], "other_topics": [], "is_pain": False, "is_need": False, "pain_text": "", "pain_category": "", "confidence": 0.9},
            {"index": 2, "sentiment": "negative", "topics": ["数值"], "other_topics": [], "is_pain": True, "is_need": False, "pain_text": "数值超标", "pain_category": "问题描述", "confidence": 0.8},
            {"index": 3, "sentiment": "neutral", "topics": [], "other_topics": [], "is_pain": False, "is_need": False, "pain_text": "", "pain_category": "", "confidence": 0.7},
        ))
        results, warnings = analyze_sample(comments, llm_call=llm, batch_size=3)
        self.assertEqual(len(results), 3)
        self.assertEqual([r.comment_id for r in results], ["a", "b", "c"])
        self.assertEqual(results[0].sentiment, "positive")
        self.assertEqual(results[1].is_pain, True)
        self.assertEqual(results[1].pain_text, "数值超标")
        self.assertEqual([r.source for r in results], ["llm", "llm", "llm"])
        self.assertEqual(warnings, [])

    def test_llm_retry_then_success(self):
        comments = [make_comment("a", "好玩")]
        llm = FakeLLM(json_payload(
            {"index": 1, "sentiment": "positive", "topics": [], "other_topics": [], "is_pain": False, "is_need": False, "pain_text": "", "pain_category": "", "confidence": 0.9},
        ), fail_times=1)
        results, warnings = analyze_sample(comments, llm_call=llm, batch_size=1)
        self.assertEqual(llm.calls, 2)  # 失败一次后重试成功
        self.assertEqual(results[0].source, "llm")
        self.assertEqual(warnings, [])

    def test_llm_all_fail_falls_back(self):
        comments = [make_comment("a", "好玩")]
        llm = FakeLLM("not json", fail_times=0)
        with mock.patch.object(Config, "DEEPSEEK_API_KEY", ""):
            results, warnings = analyze_sample(comments, llm_call=llm, batch_size=1)
        self.assertEqual(results[0].source, "heuristic_fallback")
        self.assertEqual(len(warnings), 1)
        self.assertIn("回退启发式分析", warnings[0])

    def test_no_key_uses_heuristic(self):
        comments = [make_comment("a", "好玩")]
        with mock.patch.object(Config, "DEEPSEEK_API_KEY", ""):
            results, warnings = analyze_sample(comments)
        self.assertEqual(results[0].source, "heuristic")
        self.assertTrue(any("回退" in w for w in warnings))

    def test_missing_index_falls_back(self):
        comments = [make_comment("a", "好玩"), make_comment("b", "很坑")]
        llm = FakeLLM(json_payload(
            {"index": 1, "sentiment": "positive", "topics": [], "other_topics": [], "is_pain": False, "is_need": False, "pain_text": "", "pain_category": "", "confidence": 0.9},
        ))
        results, warnings = analyze_sample(comments, llm_call=llm, batch_size=2)
        self.assertEqual(results[0].source, "llm")
        self.assertEqual(results[1].source, "heuristic_fallback")
        self.assertEqual(len(warnings), 1)


class TestBuildStats(unittest.TestCase):
    def _comments(self):
        return {
            "a": make_comment("a", "活动奖励太抠门，建议加大力度", likes=50),
            "b": make_comment("b", "匹配机制坑，一直遇到碾压局", likes=30),
            "c": make_comment("c", "匹配机制太离谱了", likes=10),
            "d": make_comment("d", "剧情真好哭", likes=5),
            "e": make_comment("e", "希望优化性能", likes=2),
        }

    def test_sentiment_and_topics(self):
        comments = self._comments()
        analyses = [
            CommentAnalysis("a", sentiment="negative", topics=["活动"], is_pain=True, is_need=True, pain_text="活动奖励抠门", pain_category="问题描述", confidence=0.9),
            CommentAnalysis("b", sentiment="negative", topics=["匹配"], is_pain=True, pain_text="匹配机制坑", pain_category="问题描述", confidence=0.9),
            CommentAnalysis("c", sentiment="negative", topics=["匹配"], is_pain=True, pain_text="匹配机制离谱", pain_category="问题描述", confidence=0.8),
            CommentAnalysis("d", sentiment="positive", topics=["剧情"], is_pain=False, pain_text="", confidence=0.9),
            CommentAnalysis("e", sentiment="neutral", topics=["性能"], is_need=True, pain_text="优化性能", pain_category="解决建议", confidence=0.5, needs_review=True),
        ]
        stats = build_analysis_stats(analyses, comments=comments)
        self.assertEqual(stats["total_analyzed"], 5)
        self.assertEqual(stats["sentiment"]["negative"], 3)
        self.assertEqual(stats["sentiment"]["positive"], 1)
        # 主题：匹配 2 条
        topic_counts = {t["topic"]: t["count"] for t in stats["topics"]}
        self.assertEqual(topic_counts.get("匹配"), 2)
        self.assertEqual(topic_counts.get("剧情"), 1)
        # 痛点聚类：匹配相关应合并为一个簇（相似度阈值内）
        pain_rank1 = stats["pain_points"][0]
        self.assertEqual(pain_rank1["frequency"], 2)
        # 低置信度进入复核列表
        self.assertIn("e", stats["review_ids"])
        # 需求聚类
        need_freqs = {n["need"]: n["frequency"] for n in stats["needs"]}
        self.assertEqual(sum(need_freqs.values()), 2)

    def test_evidence_ids_ranked_by_likes(self):
        comments = {
            "x1": make_comment("x1", "活动奖励太少了", likes=1),
            "x2": make_comment("x2", "活动奖励太少了啊", likes=99),
        }
        analyses = [
            CommentAnalysis("x1", sentiment="negative", topics=["活动"], is_pain=True, pain_text="活动奖励太少", confidence=0.9),
            CommentAnalysis("x2", sentiment="negative", topics=["活动"], is_pain=True, pain_text="活动奖励太少啊", confidence=0.9),
        ]
        stats = build_analysis_stats(analyses, comments=comments)
        self.assertEqual(stats["pain_points"][0]["evidence_ids"][0], "x2")


if __name__ == "__main__":
    unittest.main()