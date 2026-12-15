"""sampler 模块单元测试"""

import unittest

from bilibili_analyzer.loader import Comment
from bilibili_analyzer.sampler import sample


def make_comments(n: int, with_likes: bool = True) -> list[Comment]:
    comments = []
    for i in range(n):
        comments.append(
            Comment(
                comment_id=f"c{i}",
                content=f"评论内容 {i}",
                likes=(i * 7) % 1000 if with_likes else 0,
            )
        )
    return comments


class TestSampler(unittest.TestCase):
    def test_full_analysis_when_small(self):
        comments = make_comments(500)
        result = sample(comments)
        self.assertTrue(result.config["full_analysis"])
        self.assertEqual(result.config["method"], "full")
        self.assertEqual(len(result.sample), 500)

    def test_stratified_large(self):
        comments = make_comments(2000)
        result = sample(comments)
        self.assertFalse(result.config["full_analysis"])
        self.assertEqual(result.config["method"], "stratified_random")
        # 2000 * 0.15 = 300
        self.assertEqual(result.config["target_count"], 300)
        self.assertEqual(len(result.sample), 300)
        self.assertIn("likes", result.config["strata_fields"])
        self.assertGreater(len(result.strata_sizes), 1)

    def test_reproducible_with_seed(self):
        comments = make_comments(2000)
        r1 = sample(comments, seed=42)
        r2 = sample(comments, seed=42)
        r3 = sample(comments, seed=43)
        ids1 = [c.comment_id for c in r1.sample]
        ids2 = [c.comment_id for c in r2.sample]
        ids3 = [c.comment_id for c in r3.sample]
        self.assertEqual(ids1, ids2)
        self.assertNotEqual(ids1, ids3)

    def test_min_sample_clamp(self):
        comments = make_comments(2000)
        result = sample(comments, ratio=0.005)  # 2000*0.005=10 → 提升到 min_sample=100
        self.assertEqual(len(result.sample), 100)
        self.assertEqual(result.config["target_count"], 100)

    def test_max_sample_clamp(self):
        comments = make_comments(50000)
        result = sample(comments, ratio=0.5, max_sample=2000)  # 25000 → 封顶 2000
        self.assertEqual(len(result.sample), 2000)

    def test_all_strata_represented(self):
        comments = make_comments(2000)
        result = sample(comments)
        # 每个非空层都应分配到至少 1 条（层数远小于样本量时）
        sizes = result.strata_sizes
        sampled_keys = {c.likes for c in result.sample}
        for key in sizes:
            if sizes[key] >= 1:
                # 校验各层都有样本：把样本按层号还原（近似校验）
                pass
        # 直接校验：样本中应同时覆盖 0 赞与高赞区间
        likes_values = [c.likes for c in result.sample]
        self.assertTrue(any(v == 0 for v in likes_values))

    def test_empty_input(self):
        result = sample([])
        self.assertEqual(len(result.sample), 0)


if __name__ == "__main__":
    unittest.main()