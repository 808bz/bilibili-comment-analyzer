"""clusterer 模块单元测试（P2）"""

import unittest

from bilibili_analyzer.analysis import CommentAnalysis
from bilibili_analyzer.clusterer import (
    cluster_pain_texts,
    cluster_phrases,
    merge_topic_labels,
    normalize_phrase,
    phrase_similarity,
)


def analysis(comment_id: str, topics=None, other_topics=None) -> CommentAnalysis:
    return CommentAnalysis(
        comment_id=comment_id,
        topics=list(topics or []),
        other_topics=list(other_topics or []),
    )


class TestPhrase(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize_phrase(" 匹配 机制！"), "匹配机制")
        self.assertEqual(normalize_phrase("哈哈😀😀"), "哈哈")

    def test_similarity(self):
        self.assertGreater(phrase_similarity("匹配机制太坑了", "匹配机制太离谱了"), 0.5)
        self.assertLess(phrase_similarity("匹配机制", "剧情很棒"), 0.5)


class TestClusterPhrases(unittest.TestCase):
    def test_basic(self):
        clusters = cluster_phrases(["匹配太坑", "匹配太离谱", "剧情很棒"])
        self.assertEqual(len(clusters), 2)


class TestClusterPainTexts(unittest.TestCase):
    def test_grouping(self):
        entries = [
            CommentAnalysis("a", is_pain=True, pain_text="匹配机制太坑了"),
            CommentAnalysis("b", is_pain=True, pain_text="匹配机制太离谱"),
            CommentAnalysis("c", is_pain=True, pain_text="剧情太拖沓了"),
        ]
        clusters = cluster_pain_texts(entries)
        sizes = sorted(len(c["items"]) for c in clusters)
        self.assertEqual(sizes, [1, 2])


class TestMergeTopicLabels(unittest.TestCase):
    def test_synonym_merge(self):
        analyses = [
            analysis("1", topics=["氪金"]),
            analysis("2", other_topics=["抽卡"]),
            analysis("3", topics=["玩法"]),
        ]
        counts, comment_topics = merge_topic_labels(analyses)
        self.assertEqual(counts.get("氪金"), 2)  # 氪金 + 同义词抽卡
        self.assertEqual(counts.get("玩法"), 1)
        self.assertEqual(comment_topics["2"], ["氪金"])

    def test_frequency_promotion_and_other(self):
        analyses = [
            analysis("1", other_topics=["服务器排队"]),
            analysis("2", other_topics=["服务器排队"]),
            analysis("3", other_topics=["匹配时间太长"]),
        ]
        counts, _ = merge_topic_labels(analyses)
        self.assertEqual(counts.get("服务器排队"), 2)  # 高频新主题被提升
        self.assertEqual(counts.get("其他"), 1)         # 低频归入其他

    def test_taxonomy_count_per_comment(self):
        analyses = [
            analysis("1", topics=["玩法", "数值"]),
            analysis("2", topics=["玩法"]),
        ]
        counts, _ = merge_topic_labels(analyses)
        self.assertEqual(counts.get("玩法"), 2)
        self.assertEqual(counts.get("数值"), 1)


if __name__ == "__main__":
    unittest.main()