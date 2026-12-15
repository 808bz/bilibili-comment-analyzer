"""GamePulse AI V1 共享前端（web.py 与 desktop.py 共用）

- BV号分析：保留原有「BV → 抓取 → AI 分析 → 报告」流程
- 文件分析：文件 → 清洗 → 抽样 → 结构化分析 → V1 报告（P1-P4 管线）

前端 JS 通过 window.pywebview 检测运行环境：
  桌面版（pywebview）→ pywebview.api.* 桥接 + 服务端主动推送进度
  Web 版（Flask）   → fetch /api/* + 轮询进度
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any, Optional


def default_output_dir(base: Optional[Path] = None) -> Path:
    """默认输出目录：output/pipeline_时间戳/（可指定基础目录）。"""
    base = base or Path.cwd()
    return base / "output" / f"pipeline_{datetime.now():%Y%m%d_%H%M%S}"


def build_file_result(summary: dict[str, Any]) -> dict[str, Any]:
    """把 pipeline_summary 转成前端可直接渲染的结果字典（含报告 HTML）。"""
    meta = summary.get("input") or {}
    cleaning = summary.get("cleaning") or {}
    sampling = summary.get("sampling") or {}
    analysis = summary.get("analysis") or {}
    qa = summary.get("qa") or {}

    out_dir = Path(summary.get("out_dir", ""))
    report_html = ""
    report_path = out_dir / "report_v1.md"
    if report_path.exists():
        try:
            from .markdown_utils import markdown_to_html
            report_html = markdown_to_html(report_path.read_text(encoding="utf-8"))
        except Exception:
            report_html = ""

    return {
        "ok": True,
        "out_dir": str(out_dir),
        "raw_count": meta.get("row_count"),
        "valid_count": cleaning.get("valid_count"),
        "valid_rate": cleaning.get("valid_rate"),
        "filtered_count": cleaning.get("total_filtered"),
        "actual_count": sampling.get("actual_count"),
        "sample_ratio": sampling.get("sample_ratio"),
        "sentiment": analysis.get("sentiment") or {},
        "topics": (analysis.get("topics") or [])[:10],
        "pain_points": (analysis.get("pain_points") or [])[:10],
        "needs": (analysis.get("needs") or [])[:10],
        "qa_passed": qa.get("passed"),
        "qa_issues": qa.get("issues") or [],
        "sources": analysis.get("sources") or {},
        "report_html": report_html,
        "files": {
            "report_md": "report_v1.md",
            "report_json": "report_v1.json",
            "sample_csv": "sample_annotated.csv",
        },
    }


INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>GamePulse AI V1 · 游戏社区舆情分析</title>
<style>
    :root {
        --bg:            #f7f5f0;
        --surface:       #ffffff;
        --surface-hover: #faf9f6;
        --text:          #2c2c2c;
        --text-muted:    #8a857d;
        --text-faint:    #bfbab0;
        --border:        #e5e0d8;
        --border-light:  #f0ece5;
        --accent:        #fb7299;
        --accent-glow:   rgba(251,114,153,0.18);
        --accent-soft:   rgba(251,114,153,0.08);
        --danger-bg:     #fef2f2;
        --danger-border: #fecaca;
        --danger-text:   #b91c1c;
        --ok-bg:         #ecfdf5;
        --ok-border:     #a7f3d0;
        --ok-text:       #047857;
        --code-bg:       #f3f0ea;
        --shadow-sm:     0 1px 2px rgba(0,0,0,0.04);
        --shadow-md:     0 4px 24px rgba(0,0,0,0.06);
        --radius-sm:     6px;
        --radius-md:     10px;
    }
    @media (prefers-color-scheme: dark) {
        :root {
            --bg:            #0f0f14;
            --surface:       #1a1a22;
            --surface-hover: #1f1f29;
            --text:          #e4e2dd;
            --text-muted:    #8a8680;
            --text-faint:    #524e48;
            --border:        #2a2a35;
            --border-light:  #22222c;
            --accent:        #fb7299;
            --accent-glow:   rgba(251,114,153,0.25);
            --accent-soft:   rgba(251,114,153,0.10);
            --danger-bg:     #1f1215;
            --danger-border: #3a1f25;
            --danger-text:   #fca5a5;
            --ok-bg:         #0d1f18;
            --ok-border:     #14532d;
            --ok-text:       #6ee7b7;
            --code-bg:       #1e1e28;
        }
    }
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
        font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei",
                     "Segoe UI", system-ui, -apple-system, sans-serif;
        background-color: var(--bg);
        background-image:
            linear-gradient(rgba(128,128,128,0.03) 1px, transparent 1px),
            linear-gradient(90deg, rgba(128,128,128,0.03) 1px, transparent 1px);
        background-size: 32px 32px;
        color: var(--text);
        min-height: 100vh;
        display: flex;
        justify-content: center;
        padding: 40px 20px 80px;
        -webkit-font-smoothing: antialiased;
    }
    .container { width: 100%; max-width: 880px; }

    .header { text-align: center; margin-bottom: 28px; }
    .header .brand-mark {
        display: inline-block; width: 48px; height: 48px; border-radius: 13px;
        background: linear-gradient(135deg, #fb7299 0%, #ff8eac 100%);
        color: #fff; font-size: 24px; line-height: 48px; margin-bottom: 14px;
        box-shadow: 0 4px 20px var(--accent-glow);
    }
    .header h1 { font-size: 26px; font-weight: 700; letter-spacing: 0.02em; }
    .header .subtitle { color: var(--text-muted); margin-top: 6px; font-size: 14px; letter-spacing: 0.03em; }

    .tabs { display: flex; gap: 8px; justify-content: center; margin-bottom: 22px; }
    .tab-btn {
        padding: 9px 22px; border-radius: 999px; border: 1px solid var(--border);
        background: var(--surface); color: var(--text-muted); font-size: 14px;
        cursor: pointer; transition: all .15s ease;
    }
    .tab-btn:hover { border-color: var(--accent); color: var(--accent); }
    .tab-btn.active {
        background: var(--accent); border-color: var(--accent); color: #fff;
        box-shadow: 0 4px 16px var(--accent-glow);
    }
    .panel { display: none; }
    .panel.active { display: block; }

    .card {
        background: var(--surface); border: 1px solid var(--border);
        border-radius: var(--radius-md); padding: 24px; box-shadow: var(--shadow-sm);
        margin-bottom: 18px;
    }
    .card h2 { font-size: 16px; margin-bottom: 16px; }
    .row { display: flex; gap: 12px; flex-wrap: wrap; align-items: center; }
    .row + .row { margin-top: 12px; }
    .field { display: flex; flex-direction: column; gap: 6px; flex: 1; min-width: 140px; }
    .field label { font-size: 12px; color: var(--text-muted); }
    input[type=text], input[type=number], select {
        padding: 9px 12px; border: 1px solid var(--border); border-radius: var(--radius-sm);
        background: var(--surface); color: var(--text); font-size: 14px; width: 100%;
        outline: none; transition: border-color .15s ease;
    }
    input:focus, select:focus { border-color: var(--accent); }

    .btn {
        padding: 10px 22px; border: none; border-radius: var(--radius-sm);
        background: var(--accent); color: #fff; font-size: 14px; cursor: pointer;
        box-shadow: 0 4px 14px var(--accent-glow); transition: all .15s ease;
    }
    .btn:hover:not(:disabled) { filter: brightness(1.06); }
    .btn:disabled { opacity: .55; cursor: not-allowed; }
    .btn.secondary {
        background: var(--surface); color: var(--text); border: 1px solid var(--border);
        box-shadow: var(--shadow-sm);
    }
    .btn.small { padding: 6px 14px; font-size: 13px; }

    .hint { font-size: 12px; color: var(--text-faint); line-height: 1.6; margin-top: 8px; }

    #progress-area { display: none; }
    #progress-text { font-size: 13px; color: var(--text-muted); margin-bottom: 10px; }
    #progress-lines {
        font-family: Consolas, "Courier New", monospace; font-size: 12.5px;
        background: var(--code-bg); border: 1px solid var(--border-light);
        border-radius: var(--radius-sm); padding: 12px; max-height: 240px;
        overflow-y: auto; white-space: pre-wrap; word-break: break-all; line-height: 1.7;
        color: var(--text);
    }
    .spinner {
        display: inline-block; width: 14px; height: 14px; border-radius: 50%;
        border: 2px solid var(--border); border-top-color: var(--accent);
        animation: spin .8s linear infinite; vertical-align: -2px; margin-right: 6px;
    }
    @keyframes spin { to { transform: rotate(360deg); } }

    .progress-head { display: flex; justify-content: space-between; align-items: center; font-size: 13px; color: var(--text-muted); margin-bottom: 10px; }
    .progress-step { font-weight: 600; color: var(--text); }
    .progress-pct { font-variant-numeric: tabular-nums; }
    .progress-track {
        height: 12px; background: var(--code-bg); border: 1px solid var(--border-light);
        border-radius: 999px; overflow: hidden;
    }
    .progress-fill {
        height: 100%; width: 0%; border-radius: 999px;
        background: linear-gradient(90deg, #4f8cff, #7c5cff);
        transition: width .35s ease;
    }
    .progress-fill.busy {
        background: linear-gradient(90deg, #4f8cff, #7c5cff, #4f8cff);
        background-size: 200% 100%;
        animation: progress-slide 1.1s linear infinite;
    }
    @keyframes progress-slide { 0% { background-position: 100% 0; } 100% { background-position: -100% 0; } }
    .progress-label { font-size: 13.5px; color: var(--text); margin-top: 10px; }
    .progress-detail { font-size: 12.5px; color: var(--text-muted); margin-top: 4px; min-height: 1em; }
    .progress-lines {
        font-family: Consolas, "Courier New", monospace; font-size: 12px;
        background: var(--code-bg); border: 1px solid var(--border-light);
        border-radius: var(--radius-sm); padding: 10px 12px; max-height: 150px;
        overflow-y: auto; white-space: pre-wrap; word-break: break-all; line-height: 1.6;
        color: var(--text); margin-top: 12px;
    }

    .error-msg {
        background: var(--danger-bg); border: 1px solid var(--danger-border);
        color: var(--danger-text); padding: 12px 16px; border-radius: var(--radius-sm);
        font-size: 13px; white-space: pre-wrap; word-break: break-all; line-height: 1.6;
    }
    .ok-msg {
        background: var(--ok-bg); border: 1px solid var(--ok-border);
        color: var(--ok-text); padding: 10px 16px; border-radius: var(--radius-sm);
        font-size: 13px;
    }

    .stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 12px; margin-bottom: 18px; }
    .stat-card {
        background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-md);
        padding: 14px 16px; text-align: center;
    }
    .stat-card .num { font-size: 22px; font-weight: 700; color: var(--accent); }
    .stat-card .lbl { font-size: 12px; color: var(--text-muted); margin-top: 4px; }
    .sentiment-row { display: flex; gap: 10px; margin: 14px 0; flex-wrap: wrap; }
    .sentiment-chip {
        padding: 10px 18px; border-radius: var(--radius-sm); font-size: 13px;
        border: 1px solid var(--border); background: var(--surface);
    }
    .sentiment-chip b { font-size: 18px; margin-left: 6px; }
    .s-pos { color: #16a34a; } .s-neu { color: #d97706; } .s-neg { color: #dc2626; }
    .chip-list { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .chip {
        background: var(--accent-soft); border: 1px solid var(--border-light);
        color: var(--text); border-radius: 999px; padding: 5px 12px; font-size: 12.5px;
    }
    .chip b { color: var(--accent); margin-left: 5px; }
    .sub-head { font-size: 14px; font-weight: 600; margin: 16px 0 6px; }

    .report-content { margin-top: 8px; }
    .report-content h1 { font-size: 20px; margin: 18px 0 8px; }
    .report-content h2 { font-size: 16px; margin: 16px 0 8px; padding-bottom: 6px; border-bottom: 1px solid var(--border-light); }
    .report-content h3 { font-size: 14px; margin: 12px 0 6px; }
    .report-content p { font-size: 13.5px; line-height: 1.8; margin: 6px 0; color: var(--text); }
    .report-content ul, .report-content ol { margin: 6px 0 6px 20px; font-size: 13.5px; line-height: 1.8; }
    .report-content li { margin: 3px 0; }
    .report-content table { border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 13px; }
    .report-content th, .report-content td { border: 1px solid var(--border); padding: 7px 10px; text-align: left; }
    .report-content th { background: var(--code-bg); font-weight: 600; }
    .report-content code { background: var(--code-bg); padding: 1px 6px; border-radius: 4px; font-size: 12.5px; }
    .report-content blockquote { border-left: 3px solid var(--accent); padding-left: 12px; color: var(--text-muted); margin: 8px 0; }
    .report-content hr { border: none; border-top: 1px solid var(--border); margin: 16px 0; }
    .result-footer { display: flex; gap: 10px; margin-top: 16px; flex-wrap: wrap; }
    .file-row { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
    #file-name { font-size: 13px; color: var(--text-muted); max-width: 380px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
</style>
</head>
<body>
<div class="container">

    <div class="header">
        <div class="brand-mark">🎮</div>
        <h1>GamePulse AI · V1</h1>
        <div class="subtitle">游戏社区舆情分析 · 数据清洗 / 抽样 / 结构化分析 / 报告</div>
    </div>

    <div class="tabs">
        <button class="tab-btn active" id="tab-bv" onclick="switchTab('bv')">BV 号分析</button>
        <button class="tab-btn" id="tab-file" onclick="switchTab('file')">文件分析</button>
    </div>

    <!-- ─────────── BV 分析 ─────────── -->
    <div class="panel active" id="panel-bv">
        <div class="card">
            <h2>🎬 按 BV 号分析 B 站视频评论</h2>
            <div class="row">
                <div class="field" style="flex:3;">
                    <label>BV 号</label>
                    <input type="text" id="bv-input" placeholder="例如 BV1xx411c7mD" />
                </div>
                <div class="field" style="flex:1; justify-content:flex-end;">
                    <button class="btn" id="bv-btn" onclick="startBv()">开始分析</button>
                </div>
            </div>
            <div class="hint">抓取该视频评论 → DeepSeek 分析 → 生成舆情报告（需配置 DEEPSEEK_API_KEY）</div>
        </div>
        <div id="bv-progress-area" class="card" style="display:none;">
            <div class="progress-head">
                <span class="progress-step" id="bv-progress-step"></span>
                <span class="progress-pct" id="bv-progress-pct">0%</span>
            </div>
            <div class="progress-track"><div class="progress-fill" id="bv-progress-fill"></div></div>
            <div class="progress-label" id="bv-progress-text"></div>
            <div class="progress-detail" id="bv-progress-detail"></div>
            <div class="progress-lines" id="bv-progress-lines"></div>
        </div>
        <div id="bv-error-area"></div>
        <div id="bv-result-area" style="display:none;"></div>
    </div>

    <!-- ─────────── 文件分析 ─────────── -->
    <div class="panel" id="panel-file">
        <div class="card">
            <h2>📁 上传评论数据文件（V1 标准管线）</h2>
            <div class="row">
                <div class="field" style="flex:3;">
                    <label>评论文件（CSV / XLSX / JSON）</label>
                    <div class="file-row">
                        <input type="file" id="file-input" style="display:none;" accept=".csv,.xlsx,.json" onchange="onFilePicked()" />
                        <button class="btn secondary small" id="pick-btn" onclick="pickFile()">选择文件</button>
                        <span id="file-name">未选择文件</span>
                    </div>
                </div>
            </div>
            <div class="row">
                <div class="field">
                    <label>游戏名称</label>
                    <input type="text" id="game-input" placeholder="例如：原神 / 黑神话：悟空" />
                </div>
                <div class="field">
                    <label>平台</label>
                    <select id="platform-input">
                        <option value="bilibili">B站 (bilibili)</option>
                        <option value="xiaohongshu">小红书 (xiaohongshu)</option>
                        <option value="douban">豆瓣 (douban)</option>
                        <option value="other">其他</option>
                    </select>
                </div>
            </div>
            <div class="row">
                <div class="field">
                    <label>抽样比例</label>
                    <input type="number" id="ratio-input" value="0.15" step="0.05" min="0.05" max="1" />
                </div>
                <div class="field">
                    <label>随机种子</label>
                    <input type="number" id="seed-input" value="42" step="1" />
                </div>
                <div class="field">
                    <label>分析器</label>
                    <select id="analyzer-input">
                        <option value="llm">LLM（DeepSeek，自动回退）</option>
                        <option value="heuristic">离线启发式（无需 API）</option>
                    </select>
                </div>
            </div>
            <div class="row">
                <div class="field" style="justify-content:flex-end;">
                    <button class="btn" id="file-btn" onclick="startFile()">开始分析</button>
                </div>
            </div>
            <div class="hint" id="api-hint"></div>
            <div class="hint">流程：读取 → 清洗去重 → 分层随机抽样 → 情绪/主题/痛点/需求分析 → V1 报告 + QA</div>
        </div>

        <div id="file-progress-area" class="card" style="display:none;">
            <div class="progress-head">
                <span class="progress-step" id="file-progress-step"></span>
                <span class="progress-pct" id="file-progress-pct">0%</span>
            </div>
            <div class="progress-track"><div class="progress-fill" id="file-progress-fill"></div></div>
            <div class="progress-label" id="file-progress-text"></div>
            <div class="progress-detail" id="file-progress-detail"></div>
            <div class="progress-lines" id="file-progress-lines"></div>
        </div>
        <div id="file-error-area"></div>
        <div id="file-result-area" style="display:none;"></div>
    </div>

</div>

<script>
(function () {
    "use strict";

    function isDesktop() {
        return !!(window.pywebview && window.pywebview.api);
    }

    function $(id) { return document.getElementById(id); }
    function esc(s) {
        var d = document.createElement("div");
        d.textContent = (s == null ? "" : String(s));
        return d.innerHTML;
    }
    function fmtPercent(x) {
        if (x == null) return "-";
        return (x * 100).toFixed(1) + "%";
    }

    /* ── API 适配层：桌面版走 pywebview 桥接，Web 版走 HTTP ── */
    var API = {
        analyzeBv: function (params) {
            if (isDesktop()) { return window.pywebview.api.analyze(params); }
            return fetch("/analyze", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(params)
            }).then(function (r) { return r.json(); });
        },
        selectFile: function () {
            if (isDesktop()) { return window.pywebview.api.select_file(); }
            $("file-input").click();
            return Promise.resolve(null);
        },
        startPipeline: function (params) {
            if (isDesktop()) { return window.pywebview.api.start_pipeline(params); }
            return fetch("/api/pipeline/run", { method: "POST", body: params })
                .then(function (r) { return r.json(); });
        },
        pipelineStatus: function (runId) {
            if (isDesktop()) { return null; }
            return fetch("/api/pipeline/status/" + runId).then(function (r) { return r.json(); });
        },
        pipelineReport: function (runId) {
            if (isDesktop()) { return null; }
            return fetch("/api/pipeline/report/" + runId).then(function (r) { return r.json(); });
        },
        openFolder: function (dir) {
            if (isDesktop()) { return window.pywebview.api.open_folder(dir); }
            return null;
        },
        downloadUrl: function (runId, file) {
            return "/api/pipeline/download/" + runId + "/" + encodeURIComponent(file);
        }
    };

    /* ── 标签切换 ── */
    window.switchTab = function (name) {
        var on = name === "bv" ? "bv" : "file";
        var off = on === "bv" ? "file" : "bv";
        $("tab-" + on).classList.add("active");
        $("tab-" + off).classList.remove("active");
        $("panel-" + on).classList.add("active");
        $("panel-" + off).classList.remove("active");
    };

    /* ── 通用 UI ── */
    function showProgress(area, textArea, linesArea, firstMsg) {
        $(area).style.display = "block";
        $(textArea).textContent = firstMsg || "";
        $(linesArea).textContent = "";
        var el = $(linesArea);
        el.scrollTop = el.scrollHeight;
    }
    function addProgressLine(area, linesArea, msg) {
        var el = $(linesArea);
        el.textContent = (el.textContent ? el.textContent + "\n" : "") + msg;
        el.scrollTop = el.scrollHeight;
        if ($(area).style.display === "none") $(area).style.display = "block";
    }
    function setProgressLines(linesArea, lines) {
        $(linesArea).textContent = (lines || []).join("\n");
        var el = $(linesArea);
        el.scrollTop = el.scrollHeight;
    }
    function progressEls(target) {
        var pre = target === "bv" ? "bv" : "file";
        return {
            area: $(pre + "-progress-area"),
            step: $(pre + "-progress-step"),
            pct: $(pre + "-progress-pct"),
            fill: $(pre + "-progress-fill"),
            text: $(pre + "-progress-text"),
            detail: $(pre + "-progress-detail"),
            lines: $(pre + "-progress-lines")
        };
    }
    function initProgress(target, firstLabel) {
        var el = progressEls(target);
        el.area.style.display = "block";
        el.step.textContent = "准备中…";
        el.pct.textContent = "0%";
        el.fill.style.width = "0%";
        el.fill.classList.remove("busy");
        el.text.textContent = firstLabel || "";
        el.detail.textContent = "";
        el.lines.textContent = "";
    }
    function renderProgress(p) {
        if (!p || !p.target) return;
        var el = progressEls(p.target);
        if (el.area.style.display === "none") el.area.style.display = "block";
        if (p.kind === "step") {
            var pct = (p.pct != null) ? p.pct : (p.total ? (p.cur / p.total) * 100 : 0);
            el.step.textContent = p.total ? ("第 " + p.cur + " / " + p.total + " 步") : ("步骤 " + p.cur);
            el.pct.textContent = Math.round(pct) + "%";
            el.fill.style.width = Math.max(2, pct) + "%";
            el.fill.classList.toggle("busy", !!(p.busy) && pct < 100);
            if (p.label) el.text.textContent = p.label;
            el.detail.textContent = p.detail || "";
        } else if (p.kind === "log") {
            el.lines.textContent = (el.lines.textContent ? el.lines.textContent + "\n" : "") + p.msg;
            el.lines.scrollTop = el.lines.scrollHeight;
        }
    }
    function showError(area, msg) {
        $(area).innerHTML = '<div class="card"><div class="error-msg">' + esc(msg) + "</div></div>";
        $(area).scrollIntoView({ behavior: "smooth", block: "start" });
    }
    function hideError(area) { $(area).innerHTML = ""; }

    /* ── BV 分析 ── */
    window.startBv = function () {
        var bv = $("bv-input").value.trim();
        if (!bv) { showError("bv-error-area", "请输入 BV 号"); return; }
        hideError("bv-error-area");
        $("bv-result-area").style.display = "none";
        $("bv-btn").disabled = true;
        initProgress("bv", "正在获取视频信息…");

        API.analyzeBv({ bv: bv }).then(function (data) {
            $("bv-btn").disabled = false;
            $("bv-progress-area").style.display = "none";
            if (data.error) { showError("bv-error-area", data.error); return; }
            var html =
                '<div class="card">' +
                '<h2>' + esc(data.title || "分析结果") + "</h2>" +
                '<div class="stat-grid">' +
                '<div class="stat-card"><div class="num">' + (data.comment_count || 0) + '</div><div class="lbl">评论总数</div></div>' +
                '<div class="stat-card"><div class="num">' + (data.fetched_count || 0) + '</div><div class="lbl">本次采集</div></div>' +
                "</div>" +
                '<div class="report-content">' + data.report_html + "</div>" +
                "</div>";
            $("bv-result-area").innerHTML = html;
            $("bv-result-area").style.display = "block";
            $("bv-result-area").scrollIntoView({ behavior: "smooth", block: "start" });
        }).catch(function (err) {
            $("bv-btn").disabled = false;
            $("bv-progress-area").style.display = "none";
            showError("bv-error-area", "请求失败: " + (err.message || err));
        });
    };

    /* ── 文件选择 ── */
    window.pickFile = function () {
        if (isDesktop()) {
            API.selectFile().then(function (path) {
                if (path) { $("file-name").textContent = path; $("file-name").title = path; }
            });
        } else {
            $("file-input").click();
        }
    };
    window.onFilePicked = function () {
        var f = $("file-input").files[0];
        if (f) { $("file-name").textContent = f.name; $("file-name").title = f.name; }
    };

    /* ── 文件分析（V1 管线） ── */
    function collectParams() {
        var ratio = parseFloat($("ratio-input").value);
        var seed = parseInt($("seed-input").value, 10);
        if (isNaN(ratio) || ratio <= 0) ratio = 0.15;
        if (isNaN(seed)) seed = 42;
        return {
            game: $("game-input").value.trim(),
            platform: $("platform-input").value,
            analyzer: $("analyzer-input").value,
            seed: seed,
            sample_ratio: ratio
        };
    }

    window.startFile = function () {
        hideError("file-error-area");
        $("file-result-area").style.display = "none";
        $("file-btn").disabled = true;
        initProgress("file", "正在启动管线…");

        if (isDesktop()) {
            var path = $("file-name").textContent.trim();
            if (!path || path === "未选择文件") {
                $("file-btn").disabled = false;
                $("file-progress-area").style.display = "none";
                showError("file-error-area", "请先选择评论文件");
                return;
            }
            var params = collectParams();
            params.path = path;
            API.startPipeline(params).then(function () {
                /* 结果通过 window.pipelineDone 回传 */
            }).catch(function (err) {
                $("file-btn").disabled = false;
                $("file-progress-area").style.display = "none";
                showError("file-error-area", "启动失败: " + (err.message || err));
            });
        } else {
            var f = $("file-input").files[0];
            if (!f) {
                $("file-btn").disabled = false;
                $("file-progress-area").style.display = "none";
                showError("file-error-area", "请先选择评论文件");
                return;
            }
            var p = collectParams();
            var fd = new FormData();
            fd.append("file", f);
            fd.append("game", p.game);
            fd.append("platform", p.platform);
            fd.append("analyzer", p.analyzer);
            fd.append("seed", p.seed);
            fd.append("sample_ratio", p.sample_ratio);
            API.startPipeline(fd).then(function (data) {
                if (data.error) { failFile(data.error); return; }
                pollFileStatus(data.run_id);
            }).catch(function (err) {
                failFile("请求失败: " + (err.message || err));
            });
        }
    };

    function failFile(msg) {
        $("file-btn").disabled = false;
        $("file-progress-area").style.display = "none";
        showError("file-error-area", msg);
    }

    function pollFileStatus(runId) {
        API.pipelineStatus(runId).then(function (st) {
            if (st.error) { failFile(st.error); return; }
            setProgressLines("file-progress-lines", st.progress);
            if (st.status === "done") {
                API.pipelineReport(runId).then(function (data) {
                    window.pipelineDone(data);
                });
            } else if (st.status === "error") {
                failFile(st.error || "管线运行失败");
            } else {
                setTimeout(function () { pollFileStatus(runId); }, 1200);
            }
        }).catch(function (err) {
            failFile("状态查询失败: " + (err.message || err));
        });
    }

    /* 桌面版：Python 通过 evaluate_js 主动推送 */
    window.pushProgress = function (p) {
        if (p && typeof p === "object" && p.kind) {
            renderProgress(p);
            return;
        }
        addProgressLine("file-progress-area", "file-progress-lines", String(p));
    };

    window.pipelineDone = function (data) {
        $("file-btn").disabled = false;
        $("file-progress-area").style.display = "none";
        if (!data || data.error) { showError("file-error-area", (data && data.error) || "管线运行失败"); return; }
        renderFileResult(data);
    };

    function renderFileResult(data) {
        var senti = data.sentiment || {};
        var topics = data.topics || [];
        var pains = data.pain_points || [];
        var needs = data.needs || [];
        var qaPassed = data.qa_passed;

        var html = '<div class="card">';
        html += "<h2>✅ 分析完成</h2>";

        html += '<div class="stat-grid">' +
            '<div class="stat-card"><div class="num">' + (data.raw_count || 0) + '</div><div class="lbl">原始评论</div></div>' +
            '<div class="stat-card"><div class="num">' + (data.valid_count || 0) + '</div><div class="lbl">清洗后有效（' + fmtPercent(data.valid_rate) + '）</div></div>' +
            '<div class="stat-card"><div class="num">' + (data.actual_count || 0) + '</div><div class="lbl">抽样分析</div></div>' +
            '<div class="stat-card"><div class="num">' + (qaPassed === true ? "通过" : "异常") + '</div><div class="lbl">数据 QA</div></div>' +
            "</div>";

        html += '<div class="sentiment-row">' +
            '<div class="sentiment-chip s-pos">😄 正面 <b>' + (senti.positive || 0) + "</b></div>" +
            '<div class="sentiment-chip s-neu">😐 中性 <b>' + (senti.neutral || 0) + "</b></div>" +
            '<div class="sentiment-chip s-neg">😡 负面 <b>' + (senti.negative || 0) + "</b></div>" +
            "</div>";

        html += '<div class="sub-head">热门主题</div>';
        if (topics.length) {
            html += '<div class="chip-list">' + topics.map(function (t) {
                return '<span class="chip">' + esc(t.name) + "<b>" + t.count + "</b></span>";
            }).join("") + "</div>";
        } else { html += '<div class="hint">暂无主题统计</div>'; }

        html += '<div class="sub-head">痛点 TOP</div>';
        if (pains.length) {
            html += "<ul class=\"report-content\" style=\"margin-left:18px;font-size:13.5px;line-height:1.8;\">" + pains.map(function (p) {
                return "<li>" + esc(p.name) + " <b>(" + p.count + ")</b></li>";
            }).join("") + "</ul>";
        } else { html += '<div class="hint">未识别出明显痛点</div>'; }

        if (needs.length) {
            html += '<div class="sub-head">玩家诉求</div>';
            html += "<ul style=\"margin-left:18px;font-size:13.5px;line-height:1.8;\">" + needs.map(function (n) {
                return "<li>" + esc(n.name) + " <b>(" + n.count + ")</b></li>";
            }).join("") + "</ul>";
        }

        html += '<div class="result-footer">';
        if (isDesktop() && API.openFolder) {
            html += '<button class="btn secondary small" onclick=\'window.pywebview.api.open_folder(' +
                JSON.stringify(data.out_dir) + ')\'>📂 打开输出文件夹</button>';
        }
        if (!isDesktop()) {
            var mdFile = (data.files && data.files.report_md) || "report_v1.md";
            html += '<a class="btn secondary small" style="text-decoration:none;" href="' + API.downloadUrl(data.run_id, mdFile) + '">⬇️ 下载报告</a>';
        }
        html += "</div>";

        html += '<div class="report-content"><div class="sub-head">📄 V1 报告</div>' + data.report_html + "</div>";
        html += "</div>";

        $("file-result-area").innerHTML = html;
        $("file-result-area").style.display = "block";
        $("file-result-area").scrollIntoView({ behavior: "smooth", block: "start" });
    }

    /* ── API Key 提示 ── */
    window.setApiHint = function (hasKey) {
        $("api-hint").textContent = hasKey
            ? "✓ 已检测到 DEEPSEEK_API_KEY，LLM 分析可用（失败时自动回退启发式）"
            : "⚠ 未检测到 DEEPSEEK_API_KEY，LLM 分析将自动回退为离线启发式";
    };

    function initHint() {
        if (isDesktop()) {
            window.pywebview.api.status().then(function (st) { window.setApiHint(!!st.api_key); }).catch(function () {});
            return;
        }
        if (window.pywebview) { setTimeout(initHint, 200); return; }
        try {
            fetch("/api/status").then(function (r) { return r.json(); }).then(function (st) {
                window.setApiHint(!!st.api_key);
            }).catch(function () {});
        } catch (e) {}
    }
    window.addEventListener("pywebviewready", function () {
        if (isDesktop()) {
            window.pywebview.api.status().then(function (st) { window.setApiHint(!!st.api_key); }).catch(function () {});
        }
    });
    initHint();
})();
</script>
</body>
</html>
"""