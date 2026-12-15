"""
AI 分析模块

职责：将评论文本发送给 DeepSeek API，获取情感分析、观点总结等结果。
DeepSeek 兼容 OpenAI SDK，直接使用 openai 库。
"""

from openai import OpenAI
from .config import Config


def analyze(comments: list[str]) -> str:
    """
    将评论列表发送给 DeepSeek，返回分析结果文本。

    参数:
        comments: 评论文本列表

    返回:
        DeepSeek 分析后的文本（后续由 reporter 整合到报告中）
    """
    client = OpenAI(
        api_key=Config.DEEPSEEK_API_KEY,
        base_url=Config.DEEPSEEK_BASE_URL,
    )

    # 拼接评论文本（如有必要可以分批，此处先用简单的拼接方案）
    comment_block = "\n---\n".join(
        [f"[{i+1}] {c}" for i, c in enumerate(comments)]
    )

    prompt = f"""你是一位专业的舆情分析师。请分析以下 B站视频评论，用中文输出分析结果：

{comment_block}

请从以下维度分析：
1. **情感倾向**：正面、负面、中性的比例（大致估算）
2. **高频观点**：提炼 3-5 个主流观点
3. **争议焦点**：若存在争议，指出核心矛盾
4. **代表性评论**：挑选 3 条最能体现整体态度的评论（标注编号）
5. **整体总结**：一段 2-3 句话的概括
"""

    response = client.chat.completions.create(
        model=Config.DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": "你是一个专业的舆情分析师，擅长分析社交媒体评论。"},
            {"role": "user", "content": prompt},
        ],
        temperature=0.3,
        max_tokens=2048,
    )

    return response.choices[0].message.content or ""
