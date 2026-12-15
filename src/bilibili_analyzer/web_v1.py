"""Web 可视化入口 — GamePulse AI V1

启动方式: python -m bilibili_analyzer.web_v1
功能：
  1. BV 号分析：BV → 抓取评论 → DeepSeek 分析 → 舆情报告（保留原流程）
  2. 文件分析：文件上传 → 清洗 → 抽样 → 结构化分析 → V1 报告（P1-P4 管线）
"""

import io
import json
import sys
import threading
import traceback
import uuid
from datetime import datetime
from pathlib import Path

if sys.platform == "win32":
    if getattr(sys, "frozen", False):
        # PyInstaller 窗口模式：把 stdout/stderr 指到独立 devnull 流
        # （自带 .buffer 供 pythonnet 使用，且不受 bootloader 流关闭影响，print 不崩溃）
        import os
        # 保持 devnull 流强引用：即使其他模块重新包装 stdout/stderr，底层 buffer 也不会被 GC 关闭
        _stdout_devnull = open(os.devnull, "w", encoding="utf-8")
        _stderr_devnull = open(os.devnull, "w", encoding="utf-8")
        sys.stdout = _stdout_devnull
        sys.stderr = _stderr_devnull
    else:
        if sys.stdout is not None:
            if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stderr is not None:
            if hasattr(sys.stderr, "reconfigure"): sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from flask import Flask, jsonify, request, send_from_directory

from .analyzer import analyze
from .config import Config
from .fetcher import (calc_target_count, extract_comment_texts, fetch_comments,
                      get_comment_count)
from .markdown_utils import markdown_to_html
from .pipeline import run_pipeline
from .reporter import generate_report
from .utils import bv_to_oid, get_video_title
from .webui import INDEX_HTML, build_file_result, default_output_dir

app = Flask(__name__)

# 后台管线任务状态（内存态，进程内有效）
RUNS: dict[str, dict] = {}
RUNS_LOCK = threading.Lock()


# ──────────────────────────────────────────────
# 基础
# ──────────────────────────────────────────────

@app.after_request
def _no_cache(response):
    """禁用浏览器缓存，确保前端更新后立即生效。"""
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.route("/")
def index():
    return INDEX_HTML


@app.route("/api/status")
def api_status():
    return jsonify({"api_key": bool(Config.DEEPSEEK_API_KEY), "version": "V1"})


# ──────────────────────────────────────────────
# BV 号分析（保留原流程）
# ──────────────────────────────────────────────

@app.route("/analyze", methods=["POST"])
def analyze_route():
    data = request.get_json(silent=True) or {}
    bv = (data.get("bv") or "").strip()
    if not bv:
        return jsonify({"error": "请输入 BV 号"}), 400

    try:
        oid = bv_to_oid(bv)
        title = get_video_title(bv)
        total_count = get_comment_count(oid)
        target = calc_target_count(total_count)
        replies = fetch_comments(oid, target_count=target)
        comments = extract_comment_texts(replies)

        if not Config.DEEPSEEK_API_KEY:
            return jsonify({"error": "未配置 DEEPSEEK_API_KEY，请检查 .env 文件"}), 500

        ai_result = analyze(comments)
        report_path = generate_report(
            bv=bv,
            title=title,
            comment_count=total_count,
            fetched_count=len(comments),
            ai_analysis=ai_result,
        )
        report_md = Path(report_path).read_text(encoding="utf-8")

        return jsonify({
            "title": title,
            "comment_count": total_count,
            "fetched_count": len(comments),
            "report_html": markdown_to_html(report_md),
        })
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"分析失败: {e}\n\n{traceback.format_exc()}"}), 500


# ──────────────────────────────────────────────
# 文件分析（V1 管线：上传 → 后台运行 → 轮询状态 → 查看报告）
# ──────────────────────────────────────────────

@app.route("/api/pipeline/run", methods=["POST"])
def api_pipeline_run():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "请选择评论文件"}), 400

    run_id = uuid.uuid4().hex[:12]
    upload_dir = Path("output/uploads") / run_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    src_path = upload_dir / Path(f.filename).name
    f.save(str(src_path))

    params = {
        "game": request.form.get("game", ""),
        "platform": request.form.get("platform", "bilibili"),
        "analyzer": request.form.get("analyzer", "llm"),
        "seed": int(request.form.get("seed") or 42),
        "sample_ratio": float(request.form.get("sample_ratio") or 0.15),
    }
    state = {
        "run_id": run_id,
        "status": "running",
        "progress": [],
        "done": False,
        "error": "",
        "result": None,
        "out_dir": "",
    }
    with RUNS_LOCK:
        RUNS[run_id] = state

    def job() -> None:
        try:
            lines: list[str] = []

            def cb(line: str) -> None:
                lines.append(line)
                with RUNS_LOCK:
                    state["progress"] = list(lines)

            out_dir = default_output_dir()
            summary = run_pipeline(
                src_path,
                out_dir=out_dir,
                game=params["game"],
                platform=params["platform"],
                analyzer=params["analyzer"],
                seed=params["seed"],
                sample_ratio=params["sample_ratio"],
                analyze=True,
                log_cb=cb,
            )
            result = build_file_result(summary)
            result["run_id"] = run_id
            with RUNS_LOCK:
                state["result"] = result
                state["out_dir"] = summary.get("out_dir", "")
                state["status"] = "done"
                state["done"] = True
        except Exception as e:
            with RUNS_LOCK:
                state["status"] = "error"
                state["done"] = True
                state["error"] = f"管线运行失败: {e}\n\n{traceback.format_exc()}"

    threading.Thread(target=job, daemon=True).start()
    return jsonify({"run_id": run_id})


@app.route("/api/pipeline/status/<run_id>")
def api_pipeline_status(run_id):
    with RUNS_LOCK:
        st = RUNS.get(run_id)
    if not st:
        return jsonify({"error": "任务不存在"}), 404
    return jsonify({
        "status": st["status"],
        "progress": st["progress"],
        "done": st["done"],
        "error": st["error"],
    })


@app.route("/api/pipeline/report/<run_id>")
def api_pipeline_report(run_id):
    with RUNS_LOCK:
        st = RUNS.get(run_id)
    if not st or not st["result"]:
        return jsonify({"error": "报告未就绪"}), 404
    return jsonify(st["result"])


@app.route("/api/pipeline/download/<run_id>/<path:filename>")
def api_pipeline_download(run_id, filename):
    with RUNS_LOCK:
        st = RUNS.get(run_id)
    if not st or not st["out_dir"]:
        return jsonify({"error": "报告未就绪"}), 404
    safe = Path(filename).name
    return send_from_directory(st["out_dir"], safe, as_attachment=True)


# ──────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────

def main():
    print("🚀 GamePulse AI V1 Web 版启动中...")
    print("   打开浏览器访问: http://127.0.0.1:5000")
    print("   按 Ctrl+C 退出\n")
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
