"""
Web 可视化入口

启动方式: python -m bilibili_analyzer.web
打开浏览器访问 http://127.0.0.1:5000，输入 BV 号即可分析。
"""

import sys
import os
import io
import json
import traceback

# 修复 Windows 控制台 GBK 编码问题
if sys.platform == "win32":
    if hasattr(sys.stdout, "reconfigure"): sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"): sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from flask import Flask, request, jsonify
from .config import Config
from .utils import bv_to_oid, get_video_title
from .fetcher import fetch_comments, extract_comment_texts, get_comment_count, calc_target_count
from .analyzer import analyze
from .reporter import generate_report
from .markdown_utils import markdown_to_html

app = Flask(__name__)


# ──────────────────────────────────────────────
# 页面模板
# ──────────────────────────────────────────────
INDEX_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>B站评论舆情分析</title>
<style>
    /* ═══════════════════════════════════════════
       Design: "Washi Paper + Neon Trace"
       Dark editorial base, B站 pink as sole accent,
       subtle grid texture, Japanese stationery cues.
       ═══════════════════════════════════════════ */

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
        --code-bg:       #f3f0ea;
        --table-stripe:  #faf8f4;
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
            --code-bg:       #1e1e28;
            --table-stripe:  #1d1d27;
            --shadow-sm:     0 1px 2px rgba(0,0,0,0.3);
            --shadow-md:     0 4px 32px rgba(0,0,0,0.5);
        }
    }

    * { margin: 0; padding: 0; box-sizing: border-box; }

    /* ── subtle grid texture on body ── */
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
        padding: 48px 20px 80px;
        -webkit-font-smoothing: antialiased;
    }

    .container {
        width: 100%;
        max-width: 780px;
    }

    /* ── header ── */
    .header {
        text-align: center;
        margin-bottom: 40px;
    }
    .header .brand-mark {
        display: inline-block;
        width: 44px;
        height: 44px;
        border-radius: 12px;
        background: linear-gradient(135deg, #fb7299 0%, #ff8eac 100%);
        color: #fff;
        font-size: 22px;
        line-height: 44px;
        margin-bottom: 16px;
        box-shadow: 0 4px 20px var(--accent-glow);
    }
    .header h1 {
        font-size: 26px;
        font-weight: 700;
        letter-spacing: 0.02em;
        color: var(--text);
    }
    .header .subtitle {
        color: var(--text-muted);
        margin-top: 6px;
        font-size: 14px;
        letter-spacing: 0.03em;
    }
    /* decorative line below header */
    .header::after {
        content: "";
        display: block;
        width: 48px;
        height: 3px;
        background: var(--accent);
        border-radius: 2px;
        margin: 20px auto 0;
        opacity: 0.7;
    }

    /* ── input card ── */
    .card {
        background: var(--surface);
        border: 1px solid var(--border);
        border-radius: var(--radius-md);
        padding: 28px 30px;
        box-shadow: var(--shadow-md);
        margin-bottom: 20px;
        transition: border-color 0.2s;
    }

    .input-row {
        display: flex;
        gap: 10px;
        align-items: center;
    }
    .input-row input {
        flex: 1;
        padding: 13px 18px;
        font-size: 15px;
        border: 1.5px solid var(--border);
        border-radius: var(--radius-sm);
        background: var(--bg);
        color: var(--text);
        outline: none;
        transition: border-color 0.25s, box-shadow 0.25s;
        font-family: "SF Mono", "Cascadia Code", "JetBrains Mono",
                     "PingFang SC", "Microsoft YaHei", monospace;
        letter-spacing: 0.02em;
    }
    .input-row input::placeholder {
        color: var(--text-faint);
        font-family: "PingFang SC", "Microsoft YaHei", sans-serif;
    }
    .input-row input:focus {
        border-color: var(--accent);
        box-shadow: 0 0 0 4px var(--accent-soft);
    }
    .input-row button {
        padding: 13px 32px;
        font-size: 15px;
        font-weight: 600;
        border: none;
        border-radius: var(--radius-sm);
        background: var(--accent);
        color: #fff;
        cursor: pointer;
        transition: all 0.2s;
        white-space: nowrap;
        letter-spacing: 0.03em;
        position: relative;
        overflow: hidden;
    }
    .input-row button::after {
        content: "";
        position: absolute;
        inset: 0;
        background: linear-gradient(180deg, rgba(255,255,255,0.15) 0%, transparent 60%);
        pointer-events: none;
    }
    .input-row button:hover {
        background: #e85d7a;
        box-shadow: 0 4px 18px var(--accent-glow);
        transform: translateY(-1px);
    }
    .input-row button:active { transform: translateY(0); }
    .input-row button:disabled {
        opacity: 0.55;
        cursor: not-allowed;
        transform: none;
        box-shadow: none;
    }

    /* ── progress ── */
    #progress-area {
        display: none;
        padding: 40px 0;
        text-align: center;
    }
    /* B站 TV-icon inspired pulsing dot */
    .loader-dots {
        display: flex;
        gap: 8px;
        justify-content: center;
        margin-bottom: 20px;
    }
    .loader-dots span {
        width: 10px;
        height: 10px;
        border-radius: 50%;
        background: var(--accent);
        animation: dotPulse 1.4s ease-in-out infinite;
    }
    .loader-dots span:nth-child(2) { animation-delay: 0.16s; opacity: 0.7; }
    .loader-dots span:nth-child(3) { animation-delay: 0.32s; opacity: 0.45; }
    @keyframes dotPulse {
        0%, 80%, 100% { transform: scale(0.6); opacity: 0.35; }
        40% { transform: scale(1); opacity: 1; }
    }
    #progress-text {
        color: var(--text-muted);
        font-size: 13px;
        letter-spacing: 0.04em;
    }

    /* ── result ── */
    #result-area {
        display: none;
        animation: fadeSlideUp 0.5s ease;
    }
    @keyframes fadeSlideUp {
        from { opacity: 0; transform: translateY(16px); }
        to   { opacity: 1; transform: translateY(0); }
    }
    .result-header {
        margin-bottom: 10px;
    }
    .result-header h2 {
        font-size: 20px;
        font-weight: 700;
        letter-spacing: 0.02em;
        color: var(--text);
    }
    .result-meta {
        display: flex;
        gap: 24px;
        padding: 10px 0 18px;
        margin-bottom: 24px;
        border-bottom: 1px solid var(--border-light);
        color: var(--text-muted);
        font-size: 13px;
        letter-spacing: 0.03em;
    }
    .result-meta .stat-value {
        color: var(--text);
        font-weight: 600;
        font-variant-numeric: tabular-nums;
    }

    /* ── report content ── */
    .report-content { line-height: 1.75; }
    .report-content h1 {
        font-size: 21px; font-weight: 700;
        margin: 28px 0 14px;
        letter-spacing: 0.03em;
    }
    .report-content h2 {
        font-size: 17px; font-weight: 700;
        margin: 24px 0 12px; padding-bottom: 8px;
        border-bottom: 1px solid var(--border-light);
        letter-spacing: 0.03em;
    }
    .report-content h3 {
        font-size: 15px; font-weight: 600;
        margin: 18px 0 8px;
        color: var(--text);
    }
    .report-content p {
        margin: 10px 0;
        color: var(--text);
    }
    .report-content ul, .report-content ol {
        padding-left: 22px; margin: 10px 0;
    }
    .report-content li { margin: 4px 0; }
    .report-content strong {
        color: var(--accent);
        font-weight: 700;
        background: var(--accent-soft);
        padding: 1px 4px;
        border-radius: 2px;
    }
    .report-content em { font-style: italic; color: var(--text-muted); }
    .report-content table {
        width: 100%; border-collapse: collapse;
        margin: 14px 0; font-size: 14px;
        border-radius: var(--radius-sm);
        overflow: hidden;
        border: 1px solid var(--border);
    }
    .report-content th, .report-content td {
        padding: 10px 14px; text-align: left;
        border-bottom: 1px solid var(--border-light);
    }
    .report-content th {
        background: var(--code-bg);
        font-weight: 600;
        font-size: 12px;
        text-transform: uppercase;
        letter-spacing: 0.06em;
        color: var(--text-muted);
    }
    .report-content tr:last-child td { border-bottom: none; }
    .report-content tr:nth-child(even) td { background: var(--table-stripe); }
    .report-content code {
        background: var(--code-bg);
        padding: 2px 6px; border-radius: 3px;
        font-size: 0.88em;
        font-family: "SF Mono", "Cascadia Code", "JetBrains Mono", monospace;
    }
    .report-content blockquote {
        border-left: 3px solid var(--accent);
        padding: 8px 16px; margin: 14px 0;
        color: var(--text-muted);
        background: var(--accent-soft);
        border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
        font-size: 14px;
    }
    .report-content hr {
        border: none;
        border-top: 1px solid var(--border-light);
        margin: 24px 0;
    }

    /* ── error ── */
    .error-msg {
        background: var(--danger-bg);
        border: 1px solid var(--danger-border);
        color: var(--danger-text);
        padding: 14px 18px;
        border-radius: var(--radius-sm);
        font-size: 13px;
        line-height: 1.65;
        letter-spacing: 0.02em;
    }

    /* ── responsive ── */
    @media (max-width: 600px) {
        body { padding: 28px 14px 60px; }
        .header h1 { font-size: 22px; }
        .card { padding: 20px; }
        .input-row { flex-direction: column; }
        .input-row button { width: 100%; }
        .result-meta { flex-direction: column; gap: 6px; }
    }
</style>
</head>
<body>
<div class="container">
    <div class="header">
        <div class="brand-mark">〓</div>
        <h1>B站评论舆情分析</h1>
        <p class="subtitle">输入 BV 号 · AI 自动分析评论情感与核心观点</p>
    </div>

    <div class="card">
        <div class="input-row">
            <input type="text" id="bv-input"
                   placeholder="BV1xx411c7mD"
                   autofocus autocomplete="off" spellcheck="false">
            <button id="analyze-btn" onclick="startAnalyze()">开始分析</button>
        </div>
    </div>

    <div id="progress-area">
        <div class="loader-dots"><span></span><span></span><span></span></div>
        <div id="progress-text">正在获取视频信息...</div>
    </div>

    <div id="result-area"></div>
    <div id="error-area"></div>
</div>

<script>
(function() {
    "use strict";

    const PROGRESS = [
        "正在获取视频信息...",
        "正在拉取评论数据...",
        "正在获取更多评论...",
        "AI 正在分析评论情感与观点...",
        "正在生成舆情报告..."
    ];

    let timer = null;
    const $ = id => document.getElementById(id);
    const input = $("bv-input");
    const btn = $("analyze-btn");
    const progressArea = $("progress-area");
    const progressText = $("progress-text");
    const resultArea = $("result-area");
    const errorArea = $("error-area");

    // ── auto-focus on any key when input is not focused ──
    document.addEventListener("keydown", function(e) {
        if (document.activeElement !== input &&
            !e.ctrlKey && !e.metaKey && !e.altKey &&
            e.key.length === 1) {
            input.focus();
        }
    });

    input.addEventListener("keydown", function(e) {
        if (e.key === "Enter") startAnalyze();
    });

    window.startAnalyze = function() {
        var bv = input.value.trim();
        if (!bv) { input.focus(); return; }

        btn.disabled = true;
        btn.textContent = "分析中...";
        progressArea.style.display = "block";
        resultArea.style.display = "none";
        errorArea.innerHTML = "";

        var step = 0;
        progressText.textContent = PROGRESS[0];
        timer = setInterval(function() {
            step = Math.min(step + 1, PROGRESS.length - 1);
            progressText.textContent = PROGRESS[step];
        }, 4000);

        fetch("/analyze", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ bv: bv })
        })
        .then(function(r) { return r.json(); })
        .then(function(data) { onDone(data); })
        .catch(function(err) { onFail(err); });
    };

    function onDone(data) {
        clearInterval(timer);
        progressArea.style.display = "none";
        btn.disabled = false;
        btn.textContent = "开始分析";

        if (data.error) {
            errorArea.innerHTML =
                '<div class="card"><div class="error-msg">' +
                data.error.replace(/</g,"&lt;").replace(/>/g,"&gt;") +
                '</div></div>';
            return;
        }

        var title = data.title || "";
        resultArea.style.display = "block";
        resultArea.innerHTML =
            '<div class="card">' +
            '<div class="result-header"><h2>' +
            esc(title) + '</h2></div>' +
            '<div class="result-meta">' +
            '<span>评论总数 <span class="stat-value">' +
            (data.comment_count || 0) + '</span></span>' +
            '<span>本次采集 <span class="stat-value">' +
            (data.fetched_count || 0) + '</span> 条</span>' +
            '</div>' +
            '<div class="report-content">' + data.report_html + '</div>' +
            '</div>';
        resultArea.scrollIntoView({ behavior: "smooth", block: "start" });
    }

    function onFail(err) {
        clearInterval(timer);
        progressArea.style.display = "none";
        btn.disabled = false;
        btn.textContent = "开始分析";
        errorArea.innerHTML =
            '<div class="card"><div class="error-msg">' +
            '请求失败: ' + (err.message || err) +
            '</div></div>';
    }

    function esc(s) {
        var d = document.createElement("div");
        d.textContent = s;
        return d.innerHTML;
    }

})();
</script>
</body>
</html>"""


# ──────────────────────────────────────────────
# 路由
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


@app.route("/analyze", methods=["POST"])
def analyze_route():
    data = request.get_json()
    bv = (data.get("bv") or "").strip()

    if not bv:
        return jsonify({"error": "请输入 BV 号"}), 400

    # 捕获 fetcher 的 print 输出作为进度（保留但不返回给前端，V1 前端自带动画）
    progress_output = io.StringIO()
    old_stdout = sys.stdout
    sys.stdout = progress_output

    try:
        # 1. 获取视频信息
        oid = bv_to_oid(bv)
        title = get_video_title(bv)

        # 2. 拉取评论
        total_count = get_comment_count(oid)
        target = calc_target_count(total_count)
        replies = fetch_comments(oid, target_count=target)
        comments = extract_comment_texts(replies)

        # 3. AI 分析
        if not Config.DEEPSEEK_API_KEY:
            return jsonify({"error": "未配置 DEEPSEEK_API_KEY，请检查 .env 文件"}), 500

        ai_result = analyze(comments)

        # 4. 生成报告文件 + 获取 Markdown 内容
        report_path = generate_report(
            bv=bv,
            title=title,
            comment_count=total_count,
            fetched_count=len(comments),
            ai_analysis=ai_result,
        )

        # 读取报告内容并转 HTML
        with open(report_path, "r", encoding="utf-8") as f:
            report_md = f.read()

        report_html = markdown_to_html(report_md)

        return jsonify({
            "title": title,
            "comment_count": total_count,
            "fetched_count": len(comments),
            "report_html": report_html,
        })

    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"分析失败: {e}\n\n{traceback.format_exc()}"}), 500
    finally:
        sys.stdout = old_stdout


# ──────────────────────────────────────────────
# 入口
# ──────────────────────────────────────────────

def main():
    print("🚀 B站评论舆情分析 Web 版启动中...")
    print(f"   打开浏览器访问: http://127.0.0.1:5000")
    print(f"   按 Ctrl+C 退出\n")
    # 禁用 Flask 的 reloader，避免 Windows 下双击 bat 时的进程问题
    app.run(host="127.0.0.1", port=5000, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
