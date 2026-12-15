"""workflow 工作流引擎单元测试（P4）"""

import json
import tempfile
import unittest
from pathlib import Path

from bilibili_analyzer.workflow import RunLogger, Workflow


def _out_dir() -> Path:
    return Path(tempfile.mkdtemp(prefix="workflow_test_"))


class TestRunLogger(unittest.TestCase):
    def test_writes_logs(self):
        out = _out_dir()
        logger = RunLogger(out)
        logger.info("开始分析", stage="load")
        logger.warning("数据量过小", stage="load")
        logger.error("阶段失败", stage="analyze", retries=2)
        logger.save()

        log_text = (out / "run.log").read_text(encoding="utf-8")
        self.assertIn("开始分析", log_text)
        self.assertIn("WARN", log_text)
        self.assertIn("阶段失败", log_text)

        entries = json.loads((out / "run_log.json").read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["stage"], "load")
        self.assertEqual(entries[2]["retries"], 2)


class TestWorkflow(unittest.TestCase):
    def test_runs_stages_in_order(self):
        out = _out_dir()
        wf = Workflow(out_dir=out)
        order: list[str] = []
        wf.add_stage("a", lambda w: order.append("a") or {"output_files": ["a.txt"]})
        wf.add_stage("b", lambda w: order.append("b") or {"output_files": ["b.txt"]})
        records = wf.run()
        self.assertEqual(order, ["a", "b"])
        self.assertEqual([r.status for r in records], ["ok", "ok"])
        self.assertTrue((out / "run_state.json").exists())
        self.assertEqual(wf.output_files_of("a"), ["a.txt"])
        self.assertGreaterEqual(records[0].duration, 0)

    def test_failure_records_and_raises(self):
        out = _out_dir()
        wf = Workflow(out_dir=out)
        wf.add_stage("a", lambda w: {"output_files": []})

        def boom(w):
            raise RuntimeError("模拟失败")

        wf.add_stage("b", boom)
        with self.assertRaises(RuntimeError):
            wf.run()
        state = json.loads((out / "run_state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["stages"]["b"]["status"], "failed")
        self.assertIn("模拟失败", state["stages"]["b"]["error"])
        self.assertEqual(state["stages"]["a"]["status"], "ok")

    def test_skip_flag(self):
        out = _out_dir()
        wf = Workflow(out_dir=out)
        wf.add_stage("a", lambda w: {"output_files": []})
        wf.add_stage("b", lambda w: {"output_files": []}, skip=True)
        records = wf.run()
        self.assertEqual(records[0].status, "ok")
        self.assertEqual(records[1].status, "skipped")

    def test_target_stage_runs_prefix(self):
        out = _out_dir()
        wf = Workflow(out_dir=out)
        order: list[str] = []
        wf.add_stage("a", lambda w: order.append("a") or {})
        wf.add_stage("b", lambda w: order.append("b") or {})
        wf.add_stage("c", lambda w: order.append("c") or {})
        wf.run(target="b")
        self.assertEqual(order, ["a", "b"])

    def test_resume_skips_ok_stages(self):
        out = _out_dir()
        calls: list[str] = []

        def make(name):
            def fn(w):
                calls.append(name)
                return {"output_files": [f"{name}.txt"]}
            return fn

        wf1 = Workflow(out_dir=out)
        wf1.add_stage("a", make("a"))
        wf1.add_stage("b", make("b"))
        wf1.run()

        wf2 = Workflow(out_dir=out, resume=True)
        wf2.add_stage("a", make("a"))
        wf2.add_stage("b", make("b"))
        records = wf2.run()
        self.assertEqual([r.status for r in records], ["skipped", "skipped"])
        self.assertEqual(calls, ["a", "b"])  # 第二次完全未执行

    def test_resume_reruns_failed_stage(self):
        out = _out_dir()
        wf1 = Workflow(out_dir=out)
        wf1.add_stage("a", lambda w: {"output_files": ["a.txt"]})
        wf1.add_stage("b", lambda w: (_ for _ in ()).throw(RuntimeError("失败")))
        with self.assertRaises(RuntimeError):
            wf1.run()

        wf2 = Workflow(out_dir=out, resume=True)
        wf2.add_stage("a", lambda w: {"output_files": ["a.txt"]})
        wf2.add_stage("b", lambda w: {"output_files": ["b.txt"]})
        records = wf2.run()
        self.assertEqual(records[0].status, "skipped")  # a 跳过
        self.assertEqual(records[1].status, "ok")        # b 重跑成功


if __name__ == "__main__":
    unittest.main()