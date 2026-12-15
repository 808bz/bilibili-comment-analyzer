"""loader 模块单元测试"""

import json
import os
import tempfile
import unittest

from bilibili_analyzer.loader import Comment, load_data


def _write_temp(content: str, suffix: str = ".csv") -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w", encoding="utf-8-sig", newline="") as f:
        f.write(content)
    return path


class TestLoader(unittest.TestCase):
    def tearDown(self):
        for path in getattr(self, "_temp_files", []):
            try:
                os.remove(path)
            except OSError:
                pass

    def _temp(self, content: str, suffix: str = ".csv") -> str:
        path = _write_temp(content, suffix)
        self._temp_files = getattr(self, "_temp_files", []) + [path]
        return path

    def test_csv_auto_detect(self):
        path = self._temp(
            "评论ID,评论内容,点赞,评论时间\n"
            "1,这个游戏真好玩,25,2026-08-01 12:00:00\n"
            "2,剧情有点拖沓,3,2026-08-02 09:00:00\n"
        )
        result = load_data(path)
        self.assertEqual(len(result.comments), 2)
        c = result.comments[0]
        self.assertEqual(c.comment_id, "1")
        self.assertEqual(c.content, "这个游戏真好玩")
        self.assertEqual(c.likes, 25)
        self.assertIsNotNone(c.time_dt)
        self.assertEqual(result.meta["fields_detected"]["content"], "评论内容")
        self.assertEqual(result.meta["time_range"][0], "2026-08-01T12:00:00")

    def test_english_headers(self):
        path = self._temp(
            "comment_id,content,likes,created_at\n"
            "c1,很好玩,10,2026-08-01\n"
            "c2,一般般,0,2026-08-02\n"
        )
        result = load_data(path)
        self.assertEqual(len(result.comments), 2)
        self.assertEqual(result.comments[1].comment_id, "c2")
        self.assertEqual(result.comments[1].likes, 0)

    def test_field_map_override(self):
        path = self._temp("ID,正文\n1,测试内容\n")
        result = load_data(path, field_map={"comment_id": "ID", "content": "正文"})
        self.assertEqual(result.comments[0].comment_id, "1")
        self.assertEqual(result.comments[0].content, "测试内容")

    def test_missing_content_raises(self):
        path = self._temp("ID,点赞\n1,5\n")
        with self.assertRaises(ValueError) as ctx:
            load_data(path)
        self.assertIn("未识别出评论内容列", str(ctx.exception))
        self.assertIn("--field-map", str(ctx.exception))

    def test_auto_generated_ids(self):
        path = self._temp("评论内容\n第一条\n第二条\n")
        result = load_data(path)
        self.assertEqual(result.comments[0].comment_id, "auto_000001")
        self.assertEqual(result.comments[1].comment_id, "auto_000002")
        self.assertTrue(any("未识别出评论 ID 列" in w for w in result.warnings))

    def test_json_list_input(self):
        path = self._temp(
            json.dumps(
                [
                    {"comment_id": "j1", "content": "好看", "likes": 3},
                    {"comment_id": "j2", "content": "一般", "likes": 0},
                ],
                ensure_ascii=False,
            ),
            suffix=".json",
        )
        result = load_data(path)
        self.assertEqual(len(result.comments), 2)
        self.assertEqual(result.comments[0].content, "好看")
        self.assertEqual(result.meta["input_format"], "json")

    def test_gbk_csv(self):
        path = self._temp(
            "评论ID,评论内容\n1,GBK编码测试\n", suffix=".csv"
        )
        # 覆盖写为 GBK 编码
        with open(path, "w", encoding="gbk", newline="") as f:
            f.write("评论ID,评论内容\n1,GBK编码测试\n")
        result = load_data(path)
        self.assertEqual(result.comments[0].content, "GBK编码测试")
        self.assertEqual(result.meta["encoding"], "gbk")

    def test_xlsx(self):
        try:
            from openpyxl import Workbook
        except ImportError:
            self.skipTest("openpyxl 未安装")
        path = os.path.join(tempfile.gettempdir(), "test_comments.xlsx")
        wb = Workbook()
        ws = wb.active
        ws.append(["评论ID", "评论内容", "点赞"])
        ws.append(["x1", "XLSX内容", 7])
        wb.save(path)
        self._temp_files = getattr(self, "_temp_files", []) + [path]
        result = load_data(path)
        self.assertEqual(result.comments[0].content, "XLSX内容")
        self.assertEqual(result.comments[0].likes, 7)

    def test_quality_issues(self):
        path = self._temp(
            "评论ID,评论内容\n"
            "1,\n"
            "2,a\n"
            "3,😀😀😀\n"
            "4,666\n"
            "5,加微信 xxx 优惠券\n"
            "6,锟斤拷烫烫烫\n"
            "7,正常评论内容\n"
        )
        result = load_data(path)
        issues = {c.comment_id: c.issues for c in result.comments}
        self.assertIn("empty_content", issues["1"])
        self.assertIn("too_short", issues["2"])
        self.assertIn("emoji_only", issues["3"])
        self.assertIn("pure_number", issues["4"])
        self.assertIn("ad", issues["5"])
        self.assertIn("garbled", issues["6"])
        self.assertEqual(issues["7"], [])


if __name__ == "__main__":
    unittest.main()