"""
P3 报告生成模块（GamePulse V1）

职责：把 P1/P2 产物（元数据、清洗统计、抽样配置、分析统计）组装为
V1 标准报告：Markdown（A-K 结构）+ JSON（需求文档第 8 节 Schema），
并做数字一致性 QA（数据源 / JSON / Markdown 三方一致）。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

VERSION = "V1"
PROJECT_NAME = "GamePulse AI"

REPORT_SECTIONS = [
    "A. Executive Summary（执行摘要）",
    "B. Data Overview（数据概览）",
    "C. Sentiment Overview（情绪概览）",
    "D. Topic Landscape（主题格局）",
    "E. Player Opinions（玩家观点）",
    "F. Pain Points（痛点 TOP）",
    "G. Player Needs（玩家需求）",
    "H. Evidence（证据）",
    "I. Operational Insights（运营建议）",
    "J. Risk & Limitations（风险与局限）",
    "K. Appendix（附录）",
]


def _severity_label(severity: float) -> str:
    """把负面占比映射为严重度标签。"""
    if severity >= 0.7:
        return "高"
    if severity >= 0.4:
        return "中"
    return "低"


def _recommendation(pain: dict[str, Any]) -> str:
    """基于痛点分类分布生成规则化建议（P4 可升级为 LLM Insight Generator）。"""
    categories = pain.get("categories", {})
    suggestion = categories.get("解决建议", 0)
    speculation = categories.get("原因推测", 0)
    description = categories.get("问题描述", 0)
    if suggestion and suggestion >= description:
        return "玩家已给出较明确的改进方向，建议运营梳理后优先采纳，并在后续版本公告回应"
    if speculation:
        return "玩家包含原因推测，建议官方及时澄清或给出解释，避免猜测发酵"
    return "建议复盘问题来源，评估影响范围与修复优先级，并在社区同步进展"


def generate_insights(report: dict[str, Any]) -> list[str]:
    """基于统计结果生成运营洞察（规则化；P4 可接入 LLM）。"""
    insights: list[str] = []
    sentiment = report["sentiment"]
    total = sum(sentiment.values())
    if total:
        neg_share = sentiment["negative"] / total
        pos_share = sentiment["positive"] / total
        if neg_share >= 0.5:
            insights.append(f"负面情绪占比达 {neg_share:.0%}，玩家不满较集中，建议优先处理 TOP 痛点并尽快回应")
        elif pos_share >= 0.6:
            insights.append(f"正面情绪占比达 {pos_share:.0%}，整体口碑良好，可顺势做社区传播")
        else:
            insights.append("正面与负面情绪并存，建议先回应负面集中点，再放大正面口碑")

    topics = report.get("topics", [])
    if topics:
        top_topic = topics[0]
        insights.append(
            f"讨论最集中的主题是「{top_topic['topic']}」（占比 {top_topic['share']:.0%}），"
            f"是当前玩家最关心的内容方向"
        )

    pain_points = report.get("pain_points", [])
    if pain_points:
        top = pain_points[0]
        insights.append(
            f"最高频痛点「{top['problem']}」出现 {top['frequency']} 次，"
            f"建议作为第一优先级处理事项"
        )

    needs = report.get("needs", [])
    if needs:
        top_need = needs[0]
        insights.append(f"玩家明确需求集中在「{top_need['need']}」（{top_need['frequency']} 次），可作为迭代方向参考")

    if not insights:
        insights.append("样本量过小或分析未完成，暂无法形成可靠运营洞察")
    return insights


def _default_limitations(
    meta: dict[str, Any],
    sampling_config: dict[str, Any],
    analysis_stats: dict[str, Any],
) -> list[str]:
    limitations = [
        "结论基于用户提供的评论数据，未覆盖其他平台，不代表全量玩家声音",
        "情绪/主题为模型判断，存在一定误差；低置信度结果需人工复核",
    ]
    if not sampling_config.get("full_analysis", False):
        method = sampling_config.get("method", "")
        ratio = sampling_config.get("ratio", 0)
        seed = sampling_config.get("seed", 0)
        limitations.append(
            f"采用{method}抽样（比例 {ratio:.0%}，种子 {seed}），结论存在抽样误差"
        )
    review_count = analysis_stats.get("review_count", 0)
    if review_count:
        limitations.append(f"有 {review_count} 条低置信度结果进入复核清单")
    fallback = analysis_stats.get("sources", {}).get("heuristic_fallback", 0)
    if fallback:
        limitations.append(f"有 {fallback} 条结果因 LLM 解析失败回退为启发式分析")
    return limitations


def build_report_data(
    *,
    meta: dict[str, Any],
    cleaning_stats: dict[str, Any],
    sampling_config: dict[str, Any],
    analysis_stats: dict[str, Any],
    run_at: Optional[str] = None,
    model: str = "",
    analyzer: str = "",
) -> dict[str, Any]:
    """按 V1 JSON Schema 组装报告数据。"""
    raw_count = cleaning_stats.get("raw_count", 0)
    valid_count = cleaning_stats.get("valid_count", 0)
    sample_count = analysis_stats.get("total_analyzed", 0)

    topics = []
    for topic in analysis_stats.get("topics", []):
        topics.append({
            "topic": topic["topic"],
            "count": topic["count"],
            "share": topic["share"],
            "sentiment": topic["sentiment"],
            "key_opinions": topic.get("evidence", [])[:3],
            "evidence_ids": topic.get("evidence_ids", []),
        })

    pain_points = []
    for pain in analysis_stats.get("pain_points", []):
        pain_points.append({
            "rank": pain["rank"],
            "problem": pain["problem"],
            "frequency": pain["frequency"],
            "severity": _severity_label(pain.get("severity", 0.0)),
            "categories": pain.get("categories", {}),
            "evidence_ids": pain.get("evidence_ids", []),
            "evidence": pain.get("evidence", []),
            "recommendation": _recommendation(pain),
        })

    needs = []
    for need in analysis_stats.get("needs", []):
        needs.append({
            "need": need["need"],
            "frequency": need["frequency"],
            "evidence_ids": need.get("evidence_ids", []),
        })

    report = {
        "project": {"name": PROJECT_NAME, "version": VERSION},
        "game": meta.get("game", ""),
        "platform": meta.get("platform", ""),
        "data_overview": {
            "raw_count": raw_count,
            "valid_count": valid_count,
            "sample_count": sample_count,
            "time_range": meta.get("time_range") or [],
            "sampling_method": sampling_config.get("method", ""),
        },
        "sentiment": {
            "positive": analysis_stats.get("sentiment", {}).get("positive", 0),
            "neutral": analysis_stats.get("sentiment", {}).get("neutral", 0),
            "negative": analysis_stats.get("sentiment", {}).get("negative", 0),
        },
        "topics": topics,
        "pain_points": pain_points,
        "needs": needs,
        "insights": generate_insights(
            {
                "sentiment": analysis_stats.get("sentiment", {}),
                "topics": topics,
                "pain_points": pain_points,
                "needs": needs,
            }
        ),
        "limitations": _default_limitations(meta, sampling_config, analysis_stats),
        "appendix": {
            "analyzer": analyzer,
            "model": model,
            "run_at": run_at or datetime.now().isoformat(timespec="seconds"),
            "fields_detected": meta.get("fields_detected", {}),
            "sampling": {
                "method": sampling_config.get("method", ""),
                "ratio": sampling_config.get("ratio", 0),
                "seed": sampling_config.get("seed", 0),
                "strata_fields": sampling_config.get("strata_fields", []),
            },
            "review_ids": analysis_stats.get("review_ids", []),
            "sources": analysis_stats.get("sources", {}),
        },
    }
    return report


def build_qa_issues(
    *,
    meta: dict[str, Any],
    cleaning_stats: dict[str, Any],
    sampling_config: dict[str, Any],
    analysis_stats: dict[str, Any],
) -> list[str]:
    """数字一致性校验：数据源 / 统计 / 抽样 / 分析四方核对。"""
    issues: list[str] = []
    raw_count = cleaning_stats.get("raw_count", 0)
    valid_count = cleaning_stats.get("valid_count", 0)
    total_filtered = cleaning_stats.get("total_filtered", 0)
    sample_count = analysis_stats.get("total_analyzed", 0)

    if meta.get("row_count", -1) != raw_count:
        issues.append(f"元数据 row_count({meta.get('row_count')}) 与清洗 raw_count({raw_count}) 不一致")
    if valid_count + total_filtered != raw_count:
        issues.append(f"有效数({valid_count}) + 过滤数({total_filtered}) != 原始数({raw_count})")
    if sample_count != sampling_config.get("actual_count", -1):
        issues.append(f"分析样本数({sample_count}) 与抽样 actual_count({sampling_config.get('actual_count')}) 不一致")
    if sampling_config.get("full_analysis", False) and sample_count != valid_count:
        issues.append(f"全量分析模式下样本数({sample_count}) 应等于有效数({valid_count})")

    sentiment = analysis_stats.get("sentiment", {})
    sentiment_total = sum(sentiment.values())
    if sentiment_total != sample_count:
        issues.append(f"情绪数量合计({sentiment_total}) != 分析样本数({sample_count})")

    for topic in analysis_stats.get("topics", []):
        if not (0 < topic.get("count", 0) <= sample_count):
            issues.append(f"主题「{topic.get('topic')}」数量({topic.get('count')})超出样本范围")

    pain_total = sum(p.get("frequency", 0) for p in analysis_stats.get("pain_points", []))
    if pain_total > sample_count:
        issues.append(f"痛点频率合计({pain_total}) 超过样本数({sample_count})")

    return issues


# ──────────────────────────────────────────────
# Markdown 渲染（A-K 结构）
# ──────────────────────────────────────────────

def _pct(share: float) -> str:
    return f"{share * 100:.1f}%"


def generate_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append(f"# {PROJECT_NAME} 舆情分析报告（{VERSION}）")
    lines.append("")
    lines.append(f"> 游戏：{report['game']} ｜ 平台：{report['platform']} ｜ 生成时间：{report['appendix']['run_at']}")
    lines.append("")

    # A. Executive Summary
    lines.append("## A. Executive Summary（执行摘要）")
    lines.append("")
    sentiment = report["sentiment"]
    total = sum(sentiment.values()) or 1
    neg_share = sentiment["negative"] / total
    tone = "负面为主" if neg_share >= 0.5 else ("正面为主" if sentiment["positive"] / total >= 0.6 else "正负并存")
    summary = (
        f"对 {report['data_overview']['valid_count']} 条有效评论（样本 {report['data_overview']['sample_count']} 条）"
        f"的舆情以{tone}，讨论集中在「{report['topics'][0]['topic'] if report['topics'] else '未识别'}」等主题，"
        f"最突出的玩家问题是「{report['pain_points'][0]['problem'] if report['pain_points'] else '未识别'}」。"
    )
    lines.append(f"- 一句话结论：{summary}")
    lines.append("- 核心发现：")
    for i, insight in enumerate(report["insights"][:5], start=1):
        lines.append(f"  {i}. {insight}")
    lines.append("")

    # B. Data Overview
    overview = report["data_overview"]
    lines.append("## B. Data Overview（数据概览）")
    lines.append("")
    lines.append("| 指标 | 数值 |")
    lines.append("|------|------|")
    lines.append(f"| 数据来源 | {report['game']} / {report['platform']} |")
    lines.append(f"| 时间范围 | {overview['time_range'][0] if overview['time_range'] else '未知'} ~ {overview['time_range'][1] if overview['time_range'] else '未知'} |")
    lines.append(f"| 原始评论 | {overview['raw_count']} |")
    lines.append(f"| 有效评论 | {overview['valid_count']} |")
    lines.append(f"| 抽样样本 | {overview['sample_count']}（方法：{overview['sampling_method']}） |")
    lines.append("")

    # C. Sentiment Overview
    lines.append("## C. Sentiment Overview（情绪概览）")
    lines.append("")
    lines.append("| 情绪 | 数量 | 占比 |")
    lines.append("|------|------|------|")
    for key, label in (("positive", "正面"), ("neutral", "中性"), ("negative", "负面")):
        count = sentiment.get(key, 0)
        lines.append(f"| {label} | {count} | {_pct(count / total)} |")
    lines.append("")

    # D. Topic Landscape
    lines.append("## D. Topic Landscape（主题格局）")
    lines.append("")
    lines.append("| 主题 | 评论数 | 占比 | 正面 | 中性 | 负面 |")
    lines.append("|------|--------|------|------|------|------|")
    for topic in report["topics"]:
        ts = topic["sentiment"]
        lines.append(
            f"| {topic['topic']} | {topic['count']} | {_pct(topic['share'])} "
            f"| {ts.get('positive', 0)} | {ts.get('neutral', 0)} | {ts.get('negative', 0)} |"
        )
    lines.append("")

    # E. Player Opinions
    lines.append("## E. Player Opinions（玩家观点）")
    lines.append("")
    for topic in report["topics"][:5]:
        lines.append(f"### {topic['topic']}")
        opinions = topic.get("key_opinions") or []
        if opinions:
            for opinion in opinions:
                lines.append(f"- {opinion}")
        else:
            lines.append("- 暂无代表性观点")
        lines.append("")

    # F. Pain Points
    lines.append("## F. Pain Points（痛点 TOP）")
    lines.append("")
    for pain in report["pain_points"]:
        lines.append(f"### {pain['rank']}. {pain['problem']}（{pain['frequency']} 次，严重度：{pain['severity']}）")
        categories = pain.get("categories", {})
        if categories:
            desc = " / ".join(f"{label} {categories.get(label, 0)}" for label in ("问题描述", "原因推测", "解决建议"))
            lines.append(f"- 构成：{desc}")
        lines.append(f"- 建议：{pain['recommendation']}")
        lines.append("")

    # G. Player Needs
    lines.append("## G. Player Needs（玩家需求）")
    lines.append("")
    for need in report["needs"]:
        lines.append(f"- {need['need']}（{need['frequency']} 次）")
    lines.append("")

    # H. Evidence
    lines.append("## H. Evidence（证据）")
    lines.append("")
    lines.append("关键结论对应代表性评论（ID + 原文）：")
    lines.append("")
    for pain in report["pain_points"][:5]:
        lines.append(f"- 痛点「{pain['problem']}」：")
        for cid, text in zip(pain["evidence_ids"][:2], pain.get("evidence", [])[:2]):
            lines.append(f"  - {cid}：{text}")
        lines.append("")
    for topic in report["topics"][:3]:
        lines.append(f"- 主题「{topic['topic']}」：")
        for cid, text in zip(topic["evidence_ids"][:2], topic.get("key_opinions", [])[:2]):
            lines.append(f"  - {cid}：{text}")
        lines.append("")

    # I. Operational Insights
    lines.append("## I. Operational Insights（运营建议）")
    lines.append("")
    for i, insight in enumerate(report["insights"], start=1):
        lines.append(f"{i}. {insight}")
    lines.append("")

    # J. Risk & Limitations
    lines.append("## J. Risk & Limitations（风险与局限）")
    lines.append("")
    for limitation in report["limitations"]:
        lines.append(f"- {limitation}")
    lines.append("")

    # K. Appendix
    lines.append("## K. Appendix（附录）")
    lines.append("")
    appendix = report["appendix"]
    lines.append("| 项 | 值 |")
    lines.append("|----|----|")
    lines.append(f"| 版本 | {report['project']['version']} |")
    lines.append(f"| 分析器 | {appendix['analyzer']} |")
    lines.append(f"| 模型 | {appendix['model'] or 'N/A'} |")
    lines.append(f"| 抽样方法 | {appendix['sampling']['method']} |")
    lines.append(f"| 抽样比例 | {appendix['sampling']['ratio']} |")
    lines.append(f"| 随机种子 | {appendix['sampling']['seed']} |")
    lines.append(f"| 分层字段 | {', '.join(appendix['sampling']['strata_fields']) or 'N/A'} |")
    lines.append(f"| 字段映射 | {appendix['fields_detected']} |")
    lines.append(f"| 复核清单 | {len(appendix['review_ids'])} 条 |")
    lines.append("")

    lines.append("> ⚠️ 本报告由 AI 自动生成，统计以数据源为准；所有结论应结合证据复核后使用。")
    lines.append("")
    return "\n".join(lines)


# ──────────────────────────────────────────────
# 渲染入口
# ──────────────────────────────────────────────

def render_report(
    *,
    out_dir: Path,
    meta: dict[str, Any],
    cleaning_stats: dict[str, Any],
    sampling_config: dict[str, Any],
    analysis_stats: dict[str, Any],
    model: str = "",
    analyzer: str = "",
) -> dict[str, Any]:
    """生成 report_v1.json / report_v1.md / qa_report.json，返回路径与 QA 结果。"""
    out_dir = Path(out_dir)
    report = build_report_data(
        meta=meta,
        cleaning_stats=cleaning_stats,
        sampling_config=sampling_config,
        analysis_stats=analysis_stats,
        model=model,
        analyzer=analyzer,
    )
    qa_issues = build_qa_issues(
        meta=meta,
        cleaning_stats=cleaning_stats,
        sampling_config=sampling_config,
        analysis_stats=analysis_stats,
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report_v1.json"
    md_path = out_dir / "report_v1.md"
    qa_path = out_dir / "qa_report.json"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(generate_markdown(report), encoding="utf-8")
    qa_path.write_text(
        json.dumps({"passed": not qa_issues, "issues": qa_issues}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {
        "paths": {
            "report_json": str(json_path),
            "report_markdown": str(md_path),
            "qa_report": str(qa_path),
        },
        "qa": {"passed": not qa_issues, "issues": qa_issues},
    }


def main(argv: Optional[list[str]] = None) -> int:
    """从已有管线输出目录重新渲染报告：--from output/pipeline_xxx/"""
    parser = argparse.ArgumentParser(description="GamePulse P3 报告渲染")
    parser.add_argument("--from", dest="src_dir", required=True, help="管线输出目录（含 pipeline_summary.json）")
    parser.add_argument("--analyzer", default="llm", help="分析器标签（写入附录）")
    parser.add_argument("--model", default="", help="模型名（写入附录）")
    args = parser.parse_args(argv)

    src = Path(args.src_dir)
    summary = json.loads((src / "pipeline_summary.json").read_text(encoding="utf-8"))
    result = render_report(
        out_dir=src,
        meta=summary["input"],
        cleaning_stats=summary["cleaning"],
        sampling_config=summary["sampling"],
        analysis_stats=summary["analysis"],
        model=args.model,
        analyzer=args.analyzer,
    )
    print(f"📄 报告已生成: {result['paths']['report_markdown']}")
    print(f"📄 JSON: {result['paths']['report_json']}")
    print(f"✅ QA 通过" if result["qa"]["passed"] else f"⚠️ QA 发现问题: {result['qa']['issues']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())