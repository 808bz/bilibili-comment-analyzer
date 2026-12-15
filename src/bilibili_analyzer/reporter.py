"""
报告生成模块

职责：将原始数据和分析结果整合，生成 Markdown 格式的舆情报告，并保存到 output/ 目录。
"""

import os
from datetime import datetime
from .config import Config


def generate_report(
    *,
    bv: str,
    title: str,
    comment_count: int,
    fetched_count: int,
    ai_analysis: str,
) -> str:
    """
    生成 Markdown 舆情报告，返回报告文件路径。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    safe_bv = bv.replace("/", "_").replace("\\", "_")
    filename = f"舆情报告_{safe_bv}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
    filepath = os.path.join(Config.OUTPUT_DIR, filename)

    content = f"""# B站视频舆情分析报告

> 生成时间：{now}

---

## 📺 视频信息

| 字段 | 内容 |
|------|------|
| BV 号 | `{bv}` |
| 视频标题 | {title} |
| 评论总数 | {comment_count} |
| 本次采集 | {fetched_count} 条 |

---

## 🤖 AI 分析结果

{ai_analysis}

---

> ⚠️ 声明：本报告由 AI 自动生成，仅供学习参考，不代表任何立场。
"""

    os.makedirs(Config.OUTPUT_DIR, exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)

    return filepath
