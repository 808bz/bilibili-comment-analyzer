"""report_v1 模块单元测试（P3）"""

import json
import os
import tempfile
import unittest

from bilibili_analyzer.analysis import CommentAnalysis, build_analysis_stats
from bilibili_analyzer.loader import Comment
from bilibili_analyzer.report_v1 import (
    build_qa_issues,
    build_report_data,
    generate_markdown,
    render_report,
)


def fake_meta():
    return {
        "row_count": 1500,
        "game": "测试游戏",
        "platform": "bilibili",
        "fields_detected": {"comment_id": "评论ID", "content": "评论内容"},
        "time_range": ["2026-08-01T00:00:00", "2026-08-16T00:00:00"],
    }


def fake_cleaning():
    return {"raw_count": 1500, "valid_count": 1200, "total_filtered": 300}


def fake_sampling():
    return {
        "method": "stratified_random",
        "ratio": 0.15,
        "seed": 42,
        "actual_count": 4,
        "full_analysis": False,
        "strata_fields": ["likes", "length"],
    }


def fake_analysis():
    comments = {
        "a": Comment("a", "活动奖励太少了", likes=50),
        "b": Comment("b", "活动奖励太少啊", likes=30),
        "c": Comment("c", "匹配机制太坑了", likes=10),
        "d": Comment("d", "剧情真好哭", likes=5),
    }
    analyses = [
        CommentAnalysis("a", sentiment="negative", topics=["活动"], is_pain=True, pain_text="活动奖励太少", pain_category="解决建议", confidence=0.9),
        CommentAnalysis("b", sentiment="negative", topics=["活动"], is_pain=True, pain_text="活动奖励太少啊", pain_category="问题描述", confidence=0.9),
        CommentAnalysis("c", sentiment="negative", topics=["匹配"], is_pain=True, pain_text="匹配机制太坑", pain_category="问题描述", confidence=0.9),
        CommentAnalysis("d", sentiment="positive", topics=["剧情"], is_pain=False, pain_text="", confidence=0.9),
    ]
    return build_analysis_stats(analyses, comments=comments)


class TestBuildReportData(unittest.TestCase):
    def setUp(self):
        self.report = build_report_data(
            meta=fake_meta(),
            cleaning_stats=fake_cleaning(),
            sampling_config=fake_sampling(),
            analysis_stats=fake_analysis(),
            analyzer="heuristic",
            model="",
        )

    def test_schema_keys(self):
        self.assertEqual(self.report["project"]["name"], "GamePulse AI")
        self.assertEqual(self.report["project"]["version"], "V1")
        self.assertEqual(self.report["data_overview"]["raw_count"], 1500)
        self.assertEqual(self.report["data_overview"]["sample_count"], 4)
        self.assertEqual(self.report["data_overview"]["sampling_method"], "stratified_random")
        self.assertEqual(self.report["game"], "测试游戏")

    def test_topics_structure(self):
        topics = self.report["topics"]
        self.assertTrue(any(t["topic"] == "活动" for t in topics))
        activity = next(t for t in topics if t["topic"] == "活动")
        self.assertEqual(activity["count"], 2)
        self.assertGreater(len(activity["key_opinions"]), 0)
        self.assertGreater(len(activity["evidence_ids"]), 0)

    def test_pain_points_structure(self):
        pain = self.report["pain_points"][0]
        self.assertEqual(pain["rank"], 1)
        self.assertIn(pain["severity"], ("高", "中", "低"))
        self.assertTrue(pain["recommendation"])
        self.assertGreaterEqual(pain["frequency"], 1)

    def test_insights_and_limitations(self):
        self.assertTrue(self.report["insights"])
        self.assertTrue(any("抽样" in lim for lim in self.report["limitations"]))


class TestMarkdown(unittest.TestCase):
    def test_sections_and_numbers(self):
        report = build_report_data(
            meta=fake_meta(),
            cleaning_stats=fake_cleaning(),
            sampling_config=fake_sampling(),
            analysis_stats=fake_analysis(),
        )
        md = generate_markdown(report)
        for header in (
            "A. Executive Summary", "B. Data Overview", "C. Sentiment Overview",
            "D. Topic Landscape", "E. Player Opinions", "F. Pain Points",
            "G. Player Needs", "H. Evidence", "I. Operational Insights",
            "J. Risk & Limitations", "K. Appendix",
        ):
            self.assertIn(header, md)
        self.assertIn("1500", md)  # 原始评论数
        self.assertIn("活动", md)


class TestQA(unittest.TestCase):
    def test_consistent_no_issues(self):
        issues = build_qa_issues(
            meta=fake_meta(),
            cleaning_stats=fake_cleaning(),
            sampling_config=fake_sampling(),
            analysis_stats=fake_analysis(),
        )
        self.assertEqual(issues, [])

    def test_sentiment_mismatch_detected(self):
        analysis = fake_analysis()
        analysis["sentiment"]["positive"] += 1  # 人为制造不一致
        issues = build_qa_issues(
            meta=fake_meta(),
            cleaning_stats=fake_cleaning(),
            sampling_config=fake_sampling(),
            analysis_stats=analysis,
        )
        self.assertTrue(any("情绪数量合计" in issue for issue in issues))


class TestRenderReport(unittest.TestCase):
    def test_writes_files(self):
        out_dir = tempfile.mkdtemp(prefix="report_test_")
        result = render_report(
            out_dir=out_dir,
            meta=fake_meta(),
            cleaning_stats=fake_cleaning(),
            sampling_config=fake_sampling(),
            analysis_stats=fake_analysis(),
        )
        for name in ("report_v1.json", "report_v1.md", "qa_report.json"):
            self.assertTrue(os.path.exists(os.path.join(out_dir, name)), name)
        qa = json.load(open(os.path.join(out_dir, "qa_report.json"), encoding="utf-8"))
        self.assertTrue(qa["passed"])
        self.assertEqual(result["qa"]["passed"], True)


if __name__ == "__main__":
    unittest.main()