"""cleaner 模块单元测试"""

import os
import tempfile
import unittest

from bilibili_analyzer.cleaner import clean
from bilibili_analyzer.loader import Comment, load_data


def c(comment_id: str, content: str, likes: int = 0) -> Comment:
    return Comment(comment_id=comment_id, content=content, likes=likes)


class TestCleaner(unittest.TestCase):
    def test_exact_duplicate(self):
        result = clean([c("1", "这游戏真好玩"), c("2", "这游戏真好玩")])
        self.assertEqual(len(result.cleaned), 1)
        self.assertEqual(result.cleaned[0].comment_id, "1")
        self.assertEqual(result.stats["exact_duplicate_count"], 1)
        self.assertEqual(result.filtered[0].reason, "exact_duplicate")

    def test_similar_duplicate(self):
        result = clean([c("1", "这游戏真好玩"), c("2", "这游戏真好玩啊")])
        self.assertEqual(len(result.cleaned), 1)
        self.assertEqual(result.stats["similar_duplicate_count"], 1)

    def test_filters(self):
        result = clean(
            [
                c("1", ""),
                c("2", "😂😂😂"),
                c("3", "666"),
                c("4", "加微信 xxx 优惠券"),
                c("5", "锟斤拷烫烫烫"),
                c("6", "a"),
                c("7", "这游戏真的好玩"),
            ]
        )
        self.assertEqual(
            [item.reason for item in result.filtered],
            ["empty_content", "emoji_only", "pure_number", "ad", "garbled", "meaningless"],
        )
        self.assertEqual([c.comment_id for c in result.cleaned], ["7"])

    def test_whitespace_dup(self):
        result = clean([c("1", "好玩 好玩"), c("2", "好玩  好玩")])
        self.assertEqual(len(result.cleaned), 1)

    def test_stats(self):
        comments = [
            c("1", "重复内容"),
            c("2", "重复内容"),
            c("3", "正常评论一"),
            c("4", "正常评论二"),
            c("5", "https://example.com/ad"),
        ]
        result = clean(comments)
        stats = result.stats
        self.assertEqual(stats["raw_count"], 5)
        self.assertEqual(stats["valid_count"], 3)
        self.assertEqual(stats["exact_duplicate_count"], 1)
        self.assertEqual(stats["dedup_count"], 1)
        self.assertEqual(stats["filtered_counts"]["ad"], 1)
        self.assertAlmostEqual(stats["valid_rate"], 0.6)
        self.assertAlmostEqual(stats["filtered_rate"], 0.4)

    def test_kept_flagged_long(self):
        long_content = "长" * 2500
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write("评论ID,评论内容\n")
            f.write(f"1,正常评论\n2,{long_content}\n")
        self.addCleanup(os.remove, path)
        loaded = load_data(path)
        result = clean(loaded.comments)
        self.assertEqual(len(result.cleaned), 2)
        self.assertEqual(result.stats["kept_flagged_long"], 1)

    def test_emoji_with_text_kept(self):
        result = clean([c("1", "😂 太好笑了")])
        self.assertEqual(len(result.cleaned), 1)


if __name__ == "__main__":
    unittest.main()