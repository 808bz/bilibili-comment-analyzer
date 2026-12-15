"""
工具模块

提供 B站视频信息提取等公共函数，供 CLI 和 Web 端共享。
"""

import re
import requests


def bv_to_oid(bv: str) -> str:
    """
    从 BV 号对应的视频页面中提取 oid（aid）。
    通过解析 B站网页 HTML 中的 meta 数据获取。
    （后续可用正式 BV→aid API 替换）
    """
    url = f"https://www.bilibili.com/video/{bv}"
    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()

    # 从页面中提取 aid
    match = re.search(r'"aid":(\d+)', resp.text)
    if not match:
        raise ValueError(f"无法从页面提取 aid，请检查 BV 号是否正确：{bv}")
    return match.group(1)


def get_video_title(bv: str) -> str:
    """从 B站视频页面提取标题"""
    url = f"https://www.bilibili.com/video/{bv}"
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(url, headers=headers, timeout=15)
    resp.raise_for_status()

    match = re.search(r'<title>(.*?)</title>', resp.text)
    if match:
        title = match.group(1)
        # B站标题格式通常是 "xxx_哔哩哔哩_bilibili"，去掉后缀
        return title.replace("_哔哩哔哩_bilibili", "").strip()
    return bv
