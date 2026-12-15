"""pipeline P1+P2 集成测试"""

import json
import os
import tempfile
import unittest

from bilibili_analyzer.pipeline import main


class TestPipelineResume(unittest.TestCase):
    def setUp(self):
        fd, self.csv_path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(
                "评论ID,评论内容,点赞,时间\n"
                "1,活动奖励太抠门了，建议加大力度,50,2026-08-01 10:00:00\n"
                "2,匹配机制太坑了，一直遇到碾压局,30,2026-08-02 11:00:00\n"
                "3,剧情真好哭,5,2026-08-04 13:00:00\n"
            )
        self.out_dir = tempfile.mkdtemp(prefix="pipeline_resume_")
        self.addCleanup(os.remove, self.csv_path)

    def test_resume_skips_ok_stages(self):
        code = main([
            self.csv_path,
            "--analyze",
            "--analyzer", "heuristic",
            "--seed", "42",
            "--out", self.out_dir,
        ])
        self.assertEqual(code, 0)
        log1 = open(os.path.join(self.out_dir, "run.log"), encoding="utf-8").read()
        self.assertIn("阶段 analyze 完成", log1)

        code2 = main([
            self.csv_path,
            "--analyze",
            "--analyzer", "heuristic",
            "--seed", "42",
            "--resume",
            "--out", self.out_dir,
        ])
        self.assertEqual(code2, 0)
        log2 = open(os.path.join(self.out_dir, "run.log"), encoding="utf-8").read()
        self.assertIn("阶段 analyze 上次已成功", log2)


class TestPipelineP2(unittest.TestCase):
    def setUp(self):
        fd, self.csv_path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(
                "评论ID,评论内容,点赞,时间\n"
                "1,活动奖励太抠门了，建议加大力度,50,2026-08-01 10:00:00\n"
                "2,匹配机制太坑了，一直遇到碾压局,30,2026-08-02 11:00:00\n"
                "3,匹配机制太离谱,10,2026-08-03 12:00:00\n"
                "4,剧情真好哭,5,2026-08-04 13:00:00\n"
                "5,希望优化性能，增加跳过功能,2,2026-08-05 14:00:00\n"
            )
        self.out_dir = tempfile.mkdtemp(prefix="pipeline_test_")
        self.addCleanup(os.remove, self.csv_path)

    def test_analyze_heuristic_flow(self):
        code = main([
            self.csv_path,
            "--game", "测试游戏",
            "--platform", "bilibili",
            "--analyze",
            "--analyzer", "heuristic",
            "--seed", "42",
            "--out", self.out_dir,
        ])
        self.assertEqual(code, 0)

        expected_files = [
            "data_meta.json", "cleaning_stats.json", "sampling_config.json",
            "clean_comments.csv", "filtered_comments.csv", "sample.csv",
            "analysis_results.json", "analysis_stats.json", "sample_annotated.csv",
            "report_v1.json", "report_v1.md", "qa_report.json", "pipeline_summary.json",
            "run_state.json", "run.log", "run_log.json",
        ]
        for name in expected_files:
            self.assertTrue(os.path.exists(os.path.join(self.out_dir, name)), name)

        stats = json.load(open(os.path.join(self.out_dir, "analysis_stats.json"), encoding="utf-8"))
        # 5 条评论，小数据全量，全部被分析
        self.assertEqual(stats["total_analyzed"], 5)
        self.assertEqual(sum(stats["sentiment"].values()), 5)
        # 匹配相关痛点应被聚类（频率 ≥ 2）
        self.assertGreaterEqual(stats["pain_points"][0]["frequency"], 2)

        results = json.load(open(os.path.join(self.out_dir, "analysis_results.json"), encoding="utf-8"))
        self.assertEqual(len(results), 5)
        self.assertEqual(results[0]["source"], "heuristic")

        summary = json.load(open(os.path.join(self.out_dir, "pipeline_summary.json"), encoding="utf-8"))
        self.assertEqual(summary["pipeline"], "P1+P2+P3+P4")
        self.assertTrue(summary["qa"]["passed"])
        self.assertIn("analyze", summary["workflow"]["stages"])
        self.assertEqual(summary["workflow"]["stages"]["analyze"]["status"], "ok")


if __name__ == "__main__":
    unittest.main()