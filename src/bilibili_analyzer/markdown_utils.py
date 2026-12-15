"""
Markdown → HTML 转换工具

从 web.py 抽取，供桌面版和 Flask 版共用。
"""


def markdown_to_html(md_text: str) -> str:
    """将 Markdown 文本转为 HTML。优先使用 markdown 库，否则用简单正则 fallback。"""
    try:
        import markdown
        return markdown.markdown(
            md_text,
            extensions=["tables", "fenced_code", "codehilite"],
        )
    except ImportError:
        return _simple_md_to_html(md_text)


def _simple_md_to_html(md_text: str) -> str:
    """简易 Markdown → HTML 转换（不依赖 markdown 库）。"""
    import re

    lines = md_text.split("\n")
    html_lines = []
    in_list = False
    in_ordered_list = False

    for line in lines:
        # 标题
        if line.startswith("### "):
            html_lines.append(f"<h3>{line[4:]}</h3>")
            continue
        if line.startswith("## "):
            html_lines.append(f"<h2>{line[3:]}</h2>")
            continue
        if line.startswith("# "):
            html_lines.append(f"<h1>{line[2:]}</h1>")
            continue

        # 水平线
        if line.strip() == "---" or line.strip() == "***":
            html_lines.append("<hr>")
            continue

        # 引用
        if line.startswith("> "):
            html_lines.append(f"<blockquote>{_inline_md(line[2:])}</blockquote>")
            continue

        # 无序列表
        ul_match = re.match(r"^(\s*)[-*]\s+(.*)", line)
        if ul_match:
            if not in_list:
                html_lines.append("<ul>")
                in_list = True
            html_lines.append(f"<li>{_inline_md(ul_match.group(2))}</li>")
            continue
        elif in_list and not ul_match:
            html_lines.append("</ul>")
            in_list = False

        # 有序列表
        ol_match = re.match(r"^(\s*)\d+\.\s+(.*)", line)
        if ol_match:
            if not in_ordered_list:
                html_lines.append("<ol>")
                in_ordered_list = True
            html_lines.append(f"<li>{_inline_md(ol_match.group(2))}</li>")
            continue
        elif in_ordered_list and not ol_match:
            html_lines.append("</ol>")
            in_ordered_list = False

        # 表格（简易处理：| 分隔的行）
        if line.startswith("|") and line.endswith("|"):
            cells = [c.strip() for c in line[1:-1].split("|")]
            if all(c.startswith("---") or c.startswith(":--") for c in cells if c.strip()):
                continue  # 跳过分隔行
            html_lines.append("<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in cells) + "</tr>")
            continue

        # 空行
        if not line.strip():
            html_lines.append("<br>")
            continue

        # 普通段落
        html_lines.append(f"<p>{_inline_md(line)}</p>")

    if in_list:
        html_lines.append("</ul>")
    if in_ordered_list:
        html_lines.append("</ol>")

    return "\n".join(html_lines)


def _inline_md(text: str) -> str:
    """处理行内 Markdown：粗体、代码、链接等。"""
    import re
    # 粗体
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    # 行内代码
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    # 斜体
    text = re.sub(r"\*(.+?)\*", r"<em>\1</em>", text)
    return text
