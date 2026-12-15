"""
GamePulse P1+P2+P3+P4 数据管线 CLI

阶段：load → clean → sample → analyze → report → finalize
- 每阶段独立记录状态/耗时/输出文件（run_state.json）
- 运行日志：run.log（可读）+ run_log.json（结构化）
- --resume：上次已成功的阶段自动跳过，从产物文件恢复
- --llm-retries / --no-cache：LLM 重试与结果缓存控制

用法示例:
    python -m bilibili_analyzer.pipeline data/demo_comments.csv --game "演示游戏" --platform bilibili --analyze --seed 42
    python -m bilibili_analyzer.pipeline 评论.csv --analyze --resume --llm-retries 2
    python -m bilibili_analyzer.pipeline 评论.csv --stage analyze --resume

输出目录（默认 output/pipeline_时间戳/）:
    data_meta.json / cleaning_stats.json / sampling_config.json
    clean_comments.csv / filtered_comments.csv / sample.csv
    analysis_results.json / analysis_stats.json / sample_annotated.csv
    report_v1.json / report_v1.md / qa_report.json
    pipeline_summary.json / run_state.json / run.log / run_log.json
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Optional

if sys.platform == "win32" and not getattr(sys, "frozen", False):
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"): sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from .analysis import PROMPT_VERSION, analyze_sample, build_analysis_stats, heuristic_analyze
from .cleaner import clean
from .loader import Comment, load_data
from .report_v1 import render_report
from .sampler import sample
from .workflow import RunLogger, Workflow

OUTPUT_COLUMNS = ["comment_id", "content", "source", "author", "time", "likes", "reply_count"]


# ──────────────────────────────────────────────
# 基础工具
# ──────────────────────────────────────────────

def _parse_field_map(text: Optional[str]) -> dict[str, str]:
    """解析 --field-map 'comment_id=评论ID,content=评论内容'。"""
    if not text:
        return {}
    field_map: dict[str, str] = {}
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        if "=" not in item:
            raise ValueError(f"字段映射格式错误: {item}（应为 字段=列名）")
        key, _, value = item.partition("=")
        field_map[key.strip()] = value.strip()
    return field_map


def _write_csv(rows: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def _write_json(data: Any, path: Path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def _comment_rows(comments: list[Comment]) -> list[dict[str, Any]]:
    return [c.to_dict() for c in comments]


def _filtered_rows(filtered) -> list[dict[str, Any]]:
    rows = []
    for item in filtered:
        row = item.comment.to_dict()
        row["filter_reason"] = item.reason
        row["filter_detail"] = item.detail
        rows.append(row)
    return rows


def _write_annotated_csv(comments: list[Comment], analyses, path: Path) -> None:
    """写出带结构化标注的样本 CSV。"""
    analysis_by_id = {a.comment_id: a for a in analyses}
    rows = []
    for comment in comments:
        row = comment.to_dict()
        analysis = analysis_by_id.get(comment.comment_id)
        if analysis:
            row.update({
                "sentiment": analysis.sentiment,
                "topics": "|".join(analysis.topics),
                "other_topics": "|".join(analysis.other_topics),
                "is_pain": int(analysis.is_pain),
                "is_need": int(analysis.is_need),
                "pain_text": analysis.pain_text,
                "pain_category": analysis.pain_category,
                "confidence": round(analysis.confidence, 2),
                "source": analysis.source,
                "needs_review": int(analysis.needs_review),
            })
        else:
            row.update({
                "sentiment": "", "topics": "", "other_topics": "",
                "is_pain": "", "is_need": "", "pain_text": "",
                "pain_category": "", "confidence": "", "source": "", "needs_review": "",
            })
        rows.append(row)
    columns = OUTPUT_COLUMNS + [
        "sentiment", "topics", "other_topics", "is_pain", "is_need",
        "pain_text", "pain_category", "confidence", "source", "needs_review",
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


# ──────────────────────────────────────────────
# 产物加载（断点续跑时从文件恢复）
# ──────────────────────────────────────────────

def _load_json_if_missing(workflow: Workflow, key: str, filename: str) -> Optional[dict[str, Any]]:
    if key in workflow.data:
        return workflow.data[key]
    path = workflow.out_dir / filename
    if path.exists():
        value = json.loads(path.read_text(encoding="utf-8"))
        workflow.data[key] = value
        return value
    return None


def _load_meta(workflow: Workflow) -> dict[str, Any]:
    return _load_json_if_missing(workflow, "meta", "data_meta.json") or {}


def _load_cleaning_stats(workflow: Workflow) -> dict[str, Any]:
    return _load_json_if_missing(workflow, "cleaning_stats", "cleaning_stats.json") or {}


def _load_sampling_config(workflow: Workflow) -> dict[str, Any]:
    return _load_json_if_missing(workflow, "sampling_config", "sampling_config.json") or {}


def _load_analysis_stats(workflow: Workflow) -> Optional[dict[str, Any]]:
    return _load_json_if_missing(workflow, "analysis_stats", "analysis_stats.json")


def _load_comments(workflow: Workflow, args: argparse.Namespace) -> list[Comment]:
    if "comments" in workflow.data:
        return workflow.data["comments"]
    meta = _load_meta(workflow)
    field_map = {k: v for k, v in meta.get("fields_detected", {}).items()}
    result = load_data(meta.get("input_file", args.input), field_map=field_map)
    workflow.data["comments"] = result.comments
    return result.comments


def _load_cleaned(workflow: Workflow) -> list[Comment]:
    if "cleaned_comments" in workflow.data:
        return workflow.data["cleaned_comments"]
    path = workflow.out_dir / "clean_comments.csv"
    if not path.exists():
        raise ValueError(f"缺少清洗产物: {path}")
    workflow.data["cleaned_comments"] = load_data(path).comments
    return workflow.data["cleaned_comments"]


def _load_sample(workflow: Workflow) -> list[Comment]:
    if "sample" in workflow.data:
        return workflow.data["sample"]
    path = workflow.out_dir / "sample.csv"
    if not path.exists():
        raise ValueError(f"缺少抽样产物: {path}")
    workflow.data["sample"] = load_data(path).comments
    return workflow.data["sample"]


# ──────────────────────────────────────────────
# 各阶段
# ──────────────────────────────────────────────

def _stage_load(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """Step 0/1：任务解析 + 数据检查。"""
    field_map = workflow.data["field_map"]
    print(f"📥 读取文件: {args.input}")
    load_result = load_data(
        args.input,
        field_map=field_map,
        game=args.game,
        platform=args.platform,
        source=args.source,
    )
    workflow.data["meta"] = load_result.meta
    workflow.data["comments"] = load_result.comments
    meta = load_result.meta

    for warning in load_result.warnings:
        print(f"   ⚠️ {warning}")
        workflow.logger.warning(warning, stage="load")
    print(f"   原始评论: {meta['row_count']} 条 | 字段映射: {meta['fields_detected']}")
    if meta["time_range"]:
        print(f"   时间范围: {meta['time_range'][0]} ~ {meta['time_range'][1]}")

    # 任务解析与异常主动报告
    if meta["row_count"] == 0:
        raise ValueError("输入文件没有数据行，无法分析")
    if meta["row_count"] < 10:
        workflow.logger.warning(f"数据量过小（{meta['row_count']} 条），结论仅供参考", stage="load")

    _write_json(meta, workflow.out_dir / "data_meta.json")
    workflow.logger.info(
        f"load 完成: {meta['row_count']} 条原始评论",
        stage="load",
        row_count=meta["row_count"],
    )
    return {"output_files": ["data_meta.json"]}


def _stage_clean(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """Step 2：清洗与去重。"""
    comments = _load_comments(workflow, args)
    print("🧹 清洗中...")
    cleaning = clean(comments)
    workflow.data["cleaned_comments"] = cleaning.cleaned
    workflow.data["cleaning_stats"] = cleaning.stats
    stats = cleaning.stats
    print(f"   有效 {stats['valid_count']}/{stats['raw_count']} 条（有效率 {stats['valid_rate'] * 100:.1f}%）")

    if stats["valid_count"] == 0:
        raise ValueError("清洗后无有效评论，无法继续分析")
    if stats["valid_rate"] < 0.5:
        workflow.logger.warning(
            f"有效率偏低（{stats['valid_rate'] * 100:.1f}%），大量评论被过滤，请检查数据质量",
            stage="clean",
        )

    _write_json(stats, workflow.out_dir / "cleaning_stats.json")
    _write_csv(_comment_rows(cleaning.cleaned), workflow.out_dir / "clean_comments.csv")
    _write_csv(_filtered_rows(cleaning.filtered), workflow.out_dir / "filtered_comments.csv")
    workflow.logger.info(
        f"clean 完成: 有效 {stats['valid_count']} 条，过滤 {stats['total_filtered']} 条",
        stage="clean",
    )
    return {"output_files": ["cleaning_stats.json", "clean_comments.csv", "filtered_comments.csv"]}


def _stage_sample(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """Step 3：分层随机抽样。"""
    cleaned = _load_cleaned(workflow)
    print("🎯 抽样中...")
    sampling = sample(
        cleaned,
        ratio=args.sample_ratio,
        seed=args.seed,
        min_sample=args.min_sample,
        max_sample=args.max_sample,
        full_threshold=args.full_threshold,
    )
    workflow.data["sampling_config"] = sampling.config
    workflow.data["sample"] = sampling.sample
    if not sampling.sample:
        raise ValueError("抽样结果为空，无法分析")
    print(f"   方法: {sampling.config['method']} | 样本 {len(sampling.sample)} 条 | seed {args.seed}")

    _write_json(sampling.config, workflow.out_dir / "sampling_config.json")
    _write_csv(_comment_rows(sampling.sample), workflow.out_dir / "sample.csv")
    workflow.logger.info(
        f"sample 完成: 方法 {sampling.config['method']}，样本 {len(sampling.sample)} 条",
        stage="sample",
    )
    return {"output_files": ["sampling_config.json", "sample.csv"]}


def _analysis_cache_key(sample: list[Comment], model: str, analyzer: str) -> str:
    """分析缓存键：样本内容 + 模型 + 分析器 + 提示词版本。"""
    content = "\n".join(f"{c.comment_id}|{c.content}|{c.likes}" for c in sample)
    raw = f"{analyzer}|{model}|{PROMPT_VERSION}|{content}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _stage_analyze(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """Step 4~7：结构化分析（带重试与结果缓存）。"""
    sample_comments = _load_sample(workflow)
    print("🤖 结构化分析中...")

    if args.analyzer == "heuristic":
        results = [heuristic_analyze(c) for c in sample_comments]
        warnings = ["使用启发式分析器（离线规则，非 LLM 结果）"]
        cache_path = None
    else:
        cache_dir = workflow.out_dir.parent / ".analysis_cache"
        cache_key = _analysis_cache_key(sample_comments, args.model, args.analyzer)
        cache_path = cache_dir / f"{cache_key}.json"
        if not args.no_cache and cache_path.exists():
            payload = json.loads(cache_path.read_text(encoding="utf-8"))
            from .analysis import CommentAnalysis
            results = [CommentAnalysis(**item) for item in payload["results"]]
            warnings = [f"命中分析缓存（{cache_path.name}），未调用 LLM"]
            workflow.logger.info("分析缓存命中，跳过 LLM 调用", stage="analyze", cache=cache_path.name)
        else:
            results, warnings = analyze_sample(
                sample_comments,
                batch_size=args.batch_size,
                model=args.model,
                retries=args.llm_retries,
            )
            if cache_path is not None:
                cache_dir.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(
                    json.dumps(
                        {"key": cache_key, "results": [r.to_dict() for r in results]},
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                workflow.logger.info("分析结果已写入缓存", stage="analyze", cache=cache_path.name)

    for warning in warnings:
        print(f"   ⚠️ {warning}")
        workflow.logger.warning(warning, stage="analyze")

    comments_by_id = {c.comment_id: c for c in sample_comments}
    analysis_stats = build_analysis_stats(results, comments=comments_by_id)
    workflow.data["results"] = results
    workflow.data["analysis_stats"] = analysis_stats
    sentiment = analysis_stats["sentiment"]
    print(
        f"   情绪: 正{sentiment['positive']} 中{sentiment['neutral']} 负{sentiment['negative']}"
        f" | 主题 {len(analysis_stats['topics'])} 个 | 痛点 TOP {len(analysis_stats['pain_points'])}"
    )

    _write_json([r.to_dict() for r in results], workflow.out_dir / "analysis_results.json")
    _write_json(analysis_stats, workflow.out_dir / "analysis_stats.json")
    _write_annotated_csv(sample_comments, results, workflow.out_dir / "sample_annotated.csv")
    workflow.logger.info(
        f"analyze 完成: {len(results)} 条，情绪 {sentiment}",
        stage="analyze",
    )
    return {
        "output_files": [
            "analysis_results.json",
            "analysis_stats.json",
            "sample_annotated.csv",
        ]
    }


def _stage_report(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """Step 8：V1 标准报告 + Step 9 QA。"""
    meta = _load_meta(workflow)
    cleaning_stats = _load_cleaning_stats(workflow)
    sampling_config = _load_sampling_config(workflow)
    analysis_stats = _load_analysis_stats(workflow)
    if not analysis_stats:
        raise ValueError("缺少分析统计（analysis_stats.json），无法生成报告")

    print("📄 生成报告...")
    report_result = render_report(
        out_dir=workflow.out_dir,
        meta=meta,
        cleaning_stats=cleaning_stats,
        sampling_config=sampling_config,
        analysis_stats=analysis_stats,
        model=args.model,
        analyzer=args.analyzer,
    )
    workflow.data["qa"] = report_result["qa"]
    qa_status = "✅ QA 通过" if report_result["qa"]["passed"] else f"⚠️ QA 发现问题: {report_result['qa']['issues']}"
    print(f"📄 报告已生成: {workflow.out_dir / 'report_v1.md'}")
    print(qa_status)
    if not report_result["qa"]["passed"]:
        workflow.logger.warning(
            f"QA 未通过，问题: {report_result['qa']['issues']}",
            stage="report",
        )
    return {"output_files": ["report_v1.json", "report_v1.md", "qa_report.json"]}


def _stage_finalize(workflow: Workflow, args: argparse.Namespace) -> dict[str, Any]:
    """写 pipeline_summary.json 汇总（含工作流状态）。"""
    meta = _load_meta(workflow)
    cleaning_stats = _load_cleaning_stats(workflow)
    sampling_config = _load_sampling_config(workflow)
    analysis_stats = _load_analysis_stats(workflow)

    outputs: dict[str, str] = {}
    for name in workflow.records:
        for filename in workflow.output_files_of(name):
            outputs.setdefault(filename, str(workflow.out_dir / filename))

    summary = {
        "pipeline": "P1" if not args.analyze else "P1+P2+P3+P4",
        "run_at": datetime.now().isoformat(timespec="seconds"),
        "input": meta,
        "cleaning": cleaning_stats,
        "sampling": sampling_config,
        "analysis": analysis_stats,
        "qa": workflow.data.get("qa"),
        "workflow": {
            "stages": {name: rec.to_dict() for name, rec in workflow.records.items()},
            "run_log": str(workflow.out_dir / "run_log.json"),
            "run_state": str(workflow.out_dir / "run_state.json"),
        },
        "outputs": outputs,
    }
    _write_json(summary, workflow.out_dir / "pipeline_summary.json")
    return {"output_files": ["pipeline_summary.json"]}


# ──────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────

def _parse_args(argv: Optional[list[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="GamePulse 数据管线：文件 → 清洗 → 抽样 → 分析 → 报告")
    parser.add_argument("input", help="评论文件（CSV / XLSX / JSON）")
    parser.add_argument("--game", default="", help="游戏名称（写入元数据）")
    parser.add_argument("--platform", default="", help="平台（如 bilibili / xiaohongshu）")
    parser.add_argument("--source", default="", help="数据来源说明")
    parser.add_argument("--field-map", default=None, help="字段映射，如 comment_id=评论ID,content=评论内容")
    parser.add_argument("--sample-ratio", type=float, default=0.15, help="抽样比例（默认 0.15）")
    parser.add_argument("--seed", type=int, default=42, help="随机种子（默认 42）")
    parser.add_argument("--min-sample", type=int, default=100, help="最低样本数（默认 100）")
    parser.add_argument("--max-sample", type=int, default=2000, help="最高样本数（默认 2000）")
    parser.add_argument("--full-threshold", type=int, default=1000, help="低于该数量直接全量（默认 1000）")
    parser.add_argument("--analyze", action="store_true", help="执行结构化 AI 分析 + 报告（P2/P3）")
    parser.add_argument("--analyzer", choices=("llm", "heuristic"), default="llm", help="分析器：llm（DeepSeek）/ heuristic（离线规则）")
    parser.add_argument("--batch-size", type=int, default=20, help="LLM 分析批量大小（默认 20）")
    parser.add_argument("--model", default="", help="覆盖 LLM 模型（默认取 .env DEEPSEEK_MODEL）")
    parser.add_argument("--llm-retries", type=int, default=1, help="LLM 单批调用重试次数（默认 1，指数退避）")
    parser.add_argument("--no-cache", action="store_true", help="禁用分析结果缓存")
    parser.add_argument("--stage", default="all", help="目标阶段：all / load / clean / sample / analyze / report")
    parser.add_argument("--resume", action="store_true", help="从上次运行状态续跑（跳过已成功阶段）")
    parser.add_argument("--out", default=None, help="输出目录（默认 output/pipeline_时间戳/）")
    return parser.parse_args(argv)


def run_pipeline(
    input_path: str | Path,
    out_dir: str | Path | None = None,
    *,
    game: str = "",
    platform: str = "",
    source: str = "",
    field_map: Optional[dict[str, str]] = None,
    sample_ratio: float = 0.15,
    seed: int = 42,
    min_sample: int = 100,
    max_sample: int = 2000,
    full_threshold: int = 1000,
    analyze: bool = False,
    analyzer: str = "llm",
    batch_size: int = 20,
    model: str = "",
    llm_retries: int = 1,
    no_cache: bool = False,
    stage: str = "all",
    resume: bool = False,
    log_cb: Optional[Callable[[str], None]] = None,
) -> dict[str, Any]:
    """可复用的管线 API（供 CLI / Web / 桌面端调用）。

    返回 pipeline_summary 内容（含 out_dir）；log_cb 用于逐行接收运行输出（进度）。
    失败时抛出 RuntimeError。
    """
    import contextlib
    import io as _io

    args = argparse.Namespace(
        input=str(input_path),
        game=game,
        platform=platform,
        source=source,
        sample_ratio=sample_ratio,
        seed=seed,
        min_sample=min_sample,
        max_sample=max_sample,
        full_threshold=full_threshold,
        analyze=analyze,
        analyzer=analyzer,
        batch_size=batch_size,
        model=model,
        llm_retries=llm_retries,
        no_cache=no_cache,
        stage=stage,
        resume=resume,
        out=str(out_dir) if out_dir else None,
    )

    out = Path(args.out) if args.out else Path("output") / f"pipeline_{datetime.now():%Y%m%d_%H%M%S}"
    out.mkdir(parents=True, exist_ok=True)

    workflow = Workflow(out_dir=out, resume=args.resume)
    workflow.data["field_map"] = {k: v for k, v in (field_map or {}).items()}
    workflow.data["args"] = args

    workflow.add_stage("load", lambda wf: _stage_load(wf, args))
    workflow.add_stage("clean", lambda wf: _stage_clean(wf, args))
    workflow.add_stage("sample", lambda wf: _stage_sample(wf, args))
    workflow.add_stage("analyze", lambda wf: _stage_analyze(wf, args), skip=not args.analyze)
    workflow.add_stage("report", lambda wf: _stage_report(wf, args), skip=not args.analyze)
    workflow.add_stage("finalize", lambda wf: _stage_finalize(wf, args))

    class _ProgressWriter(_io.TextIOBase):
        """把 print 输出逐行转发给 log_cb（用于 UI 实时进度）。"""

        def __init__(self) -> None:
            super().__init__()
            self._buf = ""

        def write(self, text: str) -> int:
            self._buf += text
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if log_cb:
                    log_cb(line)
            return len(text)

        def flush(self) -> None:
            if self._buf and log_cb:
                log_cb(self._buf)
                self._buf = ""

    print(f"📁 输出目录: {out}")
    if log_cb:
        with contextlib.redirect_stdout(_ProgressWriter()):
            records = workflow.run(target=args.stage)
    else:
        records = workflow.run(target=args.stage)

    failed = [r for r in records if r.status == "failed"]
    if failed:
        raise RuntimeError(f"工作流失败于阶段: {[r.name for r in failed]}")

    summary_path = out / "pipeline_summary.json"
    summary: dict[str, Any] = {}
    if summary_path.exists():
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["out_dir"] = str(out)
    return summary


def main(argv: Optional[list[str]] = None) -> int:
    args = _parse_args(argv)
    field_map = _parse_field_map(args.field_map)
    try:
        run_pipeline(
            args.input,
            out_dir=args.out,
            game=args.game,
            platform=args.platform,
            source=args.source,
            field_map=field_map,
            sample_ratio=args.sample_ratio,
            seed=args.seed,
            min_sample=args.min_sample,
            max_sample=args.max_sample,
            full_threshold=args.full_threshold,
            analyze=args.analyze,
            analyzer=args.analyzer,
            batch_size=args.batch_size,
            model=args.model,
            llm_retries=args.llm_retries,
            no_cache=args.no_cache,
            stage=args.stage,
            resume=args.resume,
        )
    except Exception as e:
        print(f"❌ {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())