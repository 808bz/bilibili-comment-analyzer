"""
评论获取模块

职责：通过 B站 API 获取指定视频的评论数据。
使用 /x/v2/reply/main 端点，支持游标翻页，无需登录即可获取更多评论。
"""

import requests
from .config import Config


# B站评论接口
# /x/v2/reply       — 旧接口，未登录只能拿到 3 条
# /x/v2/reply/main  — 新接口，未登录可拿到每页 20 条，支持游标翻页
# /x/v2/reply/reply — 子回复接口，用于拉取被折叠的楼中楼
COMMENT_API = "https://api.bilibili.com/x/v2/reply/main"
SUB_REPLY_API = "https://api.bilibili.com/x/v2/reply/reply"


def _make_headers() -> dict:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://www.bilibili.com/",
    }
    if Config.BILIBILI_COOKIE:
        headers["Cookie"] = Config.BILIBILI_COOKIE
    return headers


def calc_target_count(total: int) -> int:
    """
    根据评论总数计算建议采集条数（智能采样策略）。

    规则:
        - 少于 1000 条 → 全量分析
        - 1000~5000 条 → 600~800 条（适度采样）
        - 超过 5000 条 → 封顶 1000 条
    """
    if total < 1000:
        return total
    if total >= 5000:
        return 1000
    # 1000~5000: 线性从 600 增长到 800
    # 公式: 600 + (total - 1000) * 0.05
    #   1000→600, 2000→650, 3000→700, 4000→750, 5000→800
    return int(600 + (total - 1000) * 0.05)


def fetch_comments(oid: str, target_count: int = 0, progress_cb=None) -> list[dict]:
    """
    获取视频评论，自动翻页直到达到目标条数或 API 返回结束。

    参数:
        oid: 视频 aid
        target_count: 目标采集条数（0 = 不限制，拉到底）
        progress_cb: 可选回调 progress_cb(page, got)，每抓完一页调用一次

    返回:
        评论列表（字典格式，包含 content、ctime、like 等字段）
    """
    import time

    headers = _make_headers()
    all_replies: list[dict] = []
    cursor_next = 0

    page = 0
    while True:
        page += 1
        params = {
            "oid": oid,
            "type": 1,
            "mode": Config.COMMENT_SORT_MODE,
            "next": cursor_next,
        }
        resp = requests.get(COMMENT_API, params=params, headers=headers, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        if data.get("code") != 0:
            print(f"  ⚠️ API 返回异常: code={data.get('code')}, message={data.get('message')}")
            break

        cursor = data.get("data", {}).get("cursor", {})
        replies = data.get("data", {}).get("replies") or []

        if not replies:
            break

        all_replies.extend(replies)
        if progress_cb:
            try:
                progress_cb(page, len(all_replies))
            except Exception:
                pass
        print(f"   第 {page} 页: 获取 {len(replies)} 条评论 (累计 {len(all_replies)} 条)")

        # 达到目标条数，停止
        if target_count > 0 and len(all_replies) >= target_count:
            print(f"   已达到目标采集量 ({target_count} 条)")
            break

        # API 返回结束标志
        if cursor.get("is_end"):
            print(f"   已到达评论末尾")
            break

        cursor_next = cursor.get("next", 0)
        if cursor_next == 0:
            break

        time.sleep(0.3)  # 请求间隔，避免触发限流

    # 填充被折叠的子回复
    _fill_sub_replies(all_replies, oid, headers)

    return all_replies


def _fill_sub_replies(replies: list[dict], oid: str, headers: dict):
    """
    对于每条子回复数超过 API 默认返回量的评论，额外请求子回复接口补全。
    B站主接口每条评论最多默认返回 3 条子回复，其余的需通过 /reply/reply 拉取。
    """
    import time

    for r in replies:
        rcount = r.get("rcount", 0)
        existing_subs = r.get("replies") or []
        if rcount <= len(existing_subs):
            continue  # 子回复已完整

        rpid = r.get("rpid")
        if not rpid:
            continue

        all_subs = list(existing_subs)
        page = 1
        while len(all_subs) < rcount:
            params = {
                "oid": oid,
                "type": 1,
                "root": rpid,
                "ps": 20,
                "pn": page,
            }
            try:
                resp = requests.get(SUB_REPLY_API, params=params, headers=headers, timeout=15)
                resp.raise_for_status()
                data = resp.json()
            except Exception:
                break

            if data.get("code") != 0:
                break

            page_replies = data.get("data", {}).get("replies") or []
            if not page_replies:
                break

            all_subs.extend(page_replies)

            cursor = data.get("data", {}).get("cursor", {})
            if cursor.get("is_end"):
                break

            page += 1
            time.sleep(0.3)

        r["replies"] = all_subs


def get_comment_count(oid: str) -> int:
    """
    快速获取评论总数（只请求第 1 页，不翻页）。
    """
    headers = _make_headers()
    params = {
        "oid": oid,
        "type": 1,
        "mode": Config.COMMENT_SORT_MODE,
        "next": 0,
    }
    resp = requests.get(COMMENT_API, params=params, headers=headers, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    cursor = data.get("data", {}).get("cursor", {})
    return cursor.get("all_count", 0)


def extract_comment_texts(replies: list[dict]) -> list[str]:
    """
    从 API 返回的评论列表中提取纯文本（递归提取所有层级子回复）。
    """
    comments = []

    def _extract(comment_list: list[dict]):
        for r in comment_list:
            content = r.get("content", {})
            message = content.get("message", "")
            if message:
                comments.append(message)
            # 递归提取更深层的子回复
            subs = r.get("replies")
            if subs:
                _extract(subs)

    _extract(replies)
    return comments
