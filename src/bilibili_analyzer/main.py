"""
入口模块

职责：串联整个流程 ——
  1. 解析 BV 号 → 获取视频 oid
  2. 拉取评论
  3. 调用 AI 分析
  4. 生成报告

用法: python -m bilibili_analyzer.main BV1xx411c7mD
      或安装后: bili-analyze BV1xx411c7mD
"""

import sys
import os

# 修复 Windows 控制台 GBK 编码问题（emoji 等字符无法在 GBK 下输出）
if sys.platform == "win32":
    import io
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"): sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from .config import Config
from .fetcher import fetch_comments, extract_comment_texts, get_comment_count, calc_target_count
from .analyzer import analyze
from .reporter import generate_report
from .utils import bv_to_oid, get_video_title


def main(argv: list[str] | None = None):
    if argv is None:
        argv = sys.argv[1:]

    if not argv:
        print("用法: python -m bilibili_analyzer.main <BV号>")
        print("示例: python -m bilibili_analyzer.main BV1xx411c7mD")
        sys.exit(1)

    bv = argv[0].strip()
    print(f"🔍 正在获取视频信息... BV: {bv}")

    # 1. 获取视频基础信息
    oid = bv_to_oid(bv)
    title = get_video_title(bv)
    print(f"   标题: {title}")

    # 2. 拉取评论（智能采样策略）
    print("📥 正在拉取评论...")
    total_comment_count = get_comment_count(oid)
    target = calc_target_count(total_comment_count)
    print(f"   评论总数: {total_comment_count} → 采集目标: {target} 条")
    replies = fetch_comments(oid, target_count=target)
    all_comments = extract_comment_texts(replies)
    print(f"   实际采集 {len(all_comments)} 条评论")

    # 3. AI 分析
    if not Config.DEEPSEEK_API_KEY:
        print("⚠️  未配置 DEEPSEEK_API_KEY，跳过 AI 分析。请复制 .env.example 为 .env 并填入密钥。")
        sys.exit(1)

    print("🤖 正在调用 DeepSeek 分析评论...")
    ai_result = analyze(all_comments)
    print("   分析完成")

    # 4. 生成报告
    print("📝 正在生成报告...")
    path = generate_report(
        bv=bv,
        title=title,
        comment_count=total_comment_count,
        fetched_count=len(all_comments),
        ai_analysis=ai_result,
    )
    print(f"✅ 报告已生成: {path}")


if __name__ == "__main__":
    main()
