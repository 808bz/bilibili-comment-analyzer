"""桌面版入口（PyWebView）— GamePulse AI V1

启动方式: python -m bilibili_analyzer.desktop_v1
功能：
  1. BV 号分析：BV → 抓取评论 → DeepSeek 分析 → 舆情报告（保留原流程）
  2. 文件分析：文件 → 清洗 → 抽样 → 结构化分析 → V1 报告（P1-P4 管线）
"""

import io
import json
import math
import os
import sys
import threading
import traceback
from pathlib import Path
from typing import Optional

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

import webview

from .config import Config
from .fetcher import fetch_comments, extract_comment_texts, get_comment_count, calc_target_count
from .analyzer import analyze as ai_analyze
from .pipeline import run_pipeline
from .reporter import generate_report
from .markdown_utils import markdown_to_html
from .webui import INDEX_HTML, build_file_result, default_output_dir
from .utils import bv_to_oid, get_video_title


def _app_base_dir() -> Path:
    """输出/临时文件基础目录：打包后为 exe 所在目录，开发时为当前目录。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path.cwd()


def _log_error(exc: Exception) -> None:
    # 把异常堆栈写入应用目录 error.log，便于排查桌面版运行问题。
    try:
        with open(_app_base_dir() / "error.log", "a", encoding="utf-8") as f:
            print("[" + __import__("datetime").datetime.now().isoformat() + "] " + repr(exc), file=f)
            print(traceback.format_exc(), file=f)
    except Exception:
        pass


def _push_js(js: str) -> None:
    """向 pywebview 前端执行 JS（窗口未就绪时忽略）。"""
    try:
        if webview.windows:
            webview.windows[0].evaluate_js(js)
    except Exception:
        pass


def _push_progress(msg: str) -> None:
    _push_js(f"window.pushProgress({json.dumps(msg, ensure_ascii=False)})")


def _push_done(result: dict) -> None:
    _push_js(f"window.pipelineDone({json.dumps(result, ensure_ascii=False)})")


# 结构化进度：前端进度条显示的步骤定义
_BV_STEPS = ["获取视频信息", "获取评论统计", "抓取评论", "AI 舆情分析", "生成报告"]
_FILE_STEPS = ["读取文件", "清洗去重", "分层抽样", "结构化分析", "生成报告", "汇总输出"]


def _classify_pipeline_step(line: str) -> Optional[int]:
    """按关键字把管线日志行映射到阶段序号（0 起）。"""
    for idx, kw in enumerate(["读取", "清洗", "抽样", "分析", "报告", "输出"]):
        if kw in line:
            return idx
    return None


def _push_event(payload: dict) -> None:
    """向前端推送结构化进度事件（进度条 / 日志）。"""
    _push_js(f"window.pushProgress({json.dumps(payload, ensure_ascii=False)})")


def _push_step(target: str, cur: int, total: int, label: str, detail: str = "", pct: Optional[float] = None, busy: bool = False) -> None:
    """推送一步进度：第 cur/total 步 + 标签 + 详情 + 可选整体百分比。"""
    payload: dict = {"kind": "step", "target": target, "cur": cur, "total": total, "label": label}
    if detail:
        payload["detail"] = detail
    if pct is not None:
        payload["pct"] = round(float(pct), 1)
    if busy:
        payload["busy"] = True
    _push_event(payload)


def _push_log(target: str, msg: str) -> None:
    _push_event({"kind": "log", "target": target, "msg": msg})


class Api:
    """pywebview JS bridge：前端通过 window.pywebview.api.xxx() 调用。"""

    # ── BV 号分析（保留原流程，同步执行并推送进度） ──
    def analyze(self, params: dict) -> dict:
        try:
            bv = (params or {}).get("bv") or ""
            bv = bv.strip()
            if not bv:
                return {"error": "请输入 BV 号"}

            step_total = len(_BV_STEPS)

            _push_step("bv", 1, step_total, _BV_STEPS[0])
            oid = bv_to_oid(bv)
            title = get_video_title(bv)

            _push_step("bv", 2, step_total, _BV_STEPS[1], detail=f"视频：{title}")
            total_count = get_comment_count(oid)
            target = calc_target_count(total_count)

            target_pages = max(1, math.ceil(target / 20)) if target > 0 else 1

            def _on_fetch_page(page: int, got: int) -> None:
                pct = (2 / step_total) + (1 / step_total) * min(1.0, page / target_pages)
                _push_step("bv", 3, step_total, _BV_STEPS[2],
                           detail=f"正在抓取评论… 第 {page}/{target_pages} 页（已获取 {got} 条）",
                           pct=pct * 100, busy=True)

            _push_step("bv", 3, step_total, _BV_STEPS[2],
                       detail=f"评论总数 {total_count}，目标采集 {target} 条",
                       pct=(2 / step_total) * 100, busy=True)
            replies = fetch_comments(oid, target_count=target, progress_cb=_on_fetch_page)
            comments = extract_comment_texts(replies)

            if not Config.DEEPSEEK_API_KEY:
                return {"error": "未配置 DEEPSEEK_API_KEY，请检查 .env 文件"}

            _push_step("bv", 4, step_total, _BV_STEPS[3],
                       detail=f"已获取 {len(comments)} 条评论，正在调用 DeepSeek…（通常需要 30~60 秒）", busy=True)
            ai_result = ai_analyze(comments)

            _push_step("bv", 5, step_total, _BV_STEPS[4],
                       detail=f"DeepSeek 分析完成，共 {len(comments)} 条评论", busy=True)
            report_path = generate_report(
                bv=bv,
                title=title,
                comment_count=total_count,
                fetched_count=len(comments),
                ai_analysis=ai_result,
            )

            with open(report_path, "r", encoding="utf-8") as f:
                report_md = f.read()
            report_html = markdown_to_html(report_md)

            _push_event({"kind": "done", "target": "bv"})
            return {
                "title": title,
                "comment_count": total_count,
                "fetched_count": len(comments),
                "report_html": report_html,
            }
        except ValueError as e:
            _log_error(e)
            return {"error": str(e)}
        except Exception as e:
            _log_error(e)
            return {"error": f"分析失败: {e}\n\n{traceback.format_exc()}"}

    # ── 文件分析（V1 管线，后台线程执行，进度/结果主动推送） ──
    def start_pipeline(self, params: dict) -> dict:
        try:
            params = params or {}
            file_path = (params.get("path") or "").strip()
            if not file_path:
                return {"error": "未选择评论文件"}
            if not Path(file_path).exists():
                return {"error": f"文件不存在: {file_path}"}

            out_dir = default_output_dir(_app_base_dir())
            job = {
                "path": file_path,
                "out_dir": out_dir,
                "game": params.get("game") or "",
                "platform": params.get("platform") or "bilibili",
                "analyzer": params.get("analyzer") or "llm",
                "seed": int(params.get("seed") or 42),
                "sample_ratio": float(params.get("sample_ratio") or 0.15),
            }
            threading.Thread(target=self._run_file_pipeline, args=(job,), daemon=True).start()
            return {"started": True}
        except Exception as e:
            return {"error": f"启动失败: {e}"}

    def _run_file_pipeline(self, job: dict) -> None:
        try:
            def log_cb(line: str) -> None:
                _push_log("file", line)
                idx = _classify_pipeline_step(line)
                if idx is not None:
                    _push_step("file", idx + 1, len(_FILE_STEPS), _FILE_STEPS[idx], detail=line.strip(), busy=True)

            summary = run_pipeline(
                job["path"],
                out_dir=job["out_dir"],
                game=job["game"],
                platform=job["platform"],
                analyzer=job["analyzer"],
                seed=job["seed"],
                sample_ratio=job["sample_ratio"],
                analyze=True,
                log_cb=log_cb,
            )
            _push_step("file", len(_FILE_STEPS), len(_FILE_STEPS), _FILE_STEPS[-1], detail="管线完成，正在汇总结果")
            _push_event({"kind": "done", "target": "file"})
            result = build_file_result(summary)
            result["run_id"] = ""
            _push_done(result)
        except Exception as e:
            _log_error(e)
            _push_done({"error": f"管线运行失败: {e}\n\n{traceback.format_exc()}"})

    # ── 文件选择（原生对话框） ──
    def select_file(self) -> str:
        try:
            if not webview.windows:
                return ""
            paths = webview.windows[0].create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=("评论文件 (*.csv;*.xlsx;*.json)",),
            )
            if paths:
                return str(paths[0])
            return ""
        except Exception:
            return ""

    # ── 打开输出文件夹 ──
    def open_folder(self, path: str) -> str:
        try:
            if path and os.path.isdir(path):
                os.startfile(path)  # type: ignore[attr-defined]
            else:
                os.startfile(str(_app_base_dir()))  # type: ignore[attr-defined]
            return "ok"
        except Exception as e:
            return f"打开失败: {e}"

    # ── 应用状态（供前端提示 API Key） ──
    def status(self) -> dict:
        return {
            "api_key": bool(Config.DEEPSEEK_API_KEY),
            "version": "V1",
            "frozen": bool(getattr(sys, "frozen", False)),
            "app_dir": str(_app_base_dir()),
        }


def main() -> None:
    """启动桌面应用。"""
    api = Api()
    window = webview.create_window(
        title="GamePulse AI V1 · 游戏社区舆情分析",
        html=INDEX_HTML,
        js_api=api,
        width=980,
        height=780,
        min_size=(720, 560),
        text_select=True,
    )
    webview.start(gui="edgechromium" if sys.platform == "win32" else None)


if __name__ == "__main__":
    main()
