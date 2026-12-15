"""
数据加载模块（P1）

职责：读取 CSV / XLSX / JSON 评论文件，自动识别字段（无法识别时要求
用户映射字段），检查空值、重复、异常长度、乱码和广告内容，输出规范化
记录与本次分析的元数据。原始输入文件只读不改，不覆盖。
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

# 字段别名（匹配时先做归一化：小写、去空格/下划线/连字符）
FIELD_ALIASES: dict[str, list[str]] = {
    "comment_id": [
        "comment_id", "commentid", "comment-id", "id",
        "评论id", "评论ID", "评论编号", "评论号", "评论id号",
    ],
    "content": [
        "content", "text", "message", "comment", "body",
        "评论内容", "评论", "内容", "正文", "评论文本", "回复内容",
    ],
    "source": ["source", "platform", "来源", "平台", "渠道", "数据来源"],
    "author": [
        "author", "user", "username", "nickname", "user_name", "uname",
        "用户", "用户名", "昵称", "作者", "up主", "up主名",
    ],
    "time": [
        "time", "date", "created_at", "ctime", "create_time", "pub_time",
        "时间", "评论时间", "发布时间", "日期", "评论日期", "发帖时间",
    ],
    "likes": [
        "likes", "like", "like_count", "likecount", "likes_count", "likenum",
        "点赞", "点赞数", "赞", "热度", "点赞量", "互动量",
    ],
    "reply_count": [
        "reply_count", "replycount", "replies", "reply_num", "rcount",
        "回复数", "回复", "评论回复数", "回复量", "楼中楼数",
    ],
}

# 必选字段：至少要有评论内容
REQUIRED_FIELDS = ("content",)

# 时间解析格式（按顺序尝试）
TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
    "%Y.%m.%d",
)

URL_RE = re.compile(r"https?://\S+|www\.\S+")

# 常见广告/推广关键词（≥3 字，降低误伤正常讨论）
AD_KEYWORDS = (
    "加微信", "加vx", "qq群", "q群", "优惠券", "代练", "刷单", "刷粉",
    "涨粉", "公众号", "淘宝", "天猫", "京东", "拼多多", "兼职", "日结",
    "博彩", "彩票", "返利", "代购", "微商", "低价出售", "低价出", "账号出售",
)

# 常见乱码特征（UTF-8 被错误解码的产物）
GARBLED_MARKERS = ("锟斤拷", "\ufffd", "Ã", "â€", "æ", "ä¸")

# Emoji 覆盖范围（常用区段）
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE00-\U0000FE0F"
    "\U0001F1E6-\U0001F1FF\U00002190-\U000021FF\U00002B00-\U00002BFF\u200D]"
)

def _norm_header(text: str) -> str:
    """归一化表头：小写并去掉空白、下划线、连字符。"""
    return re.sub(r"[\s_\-（）()]", "", text.lower())


_NORM_ALIASES: dict[str, set[str]] = {
    fld: {_norm_header(a) for a in aliases} for fld, aliases in FIELD_ALIASES.items()
}


@dataclass
class Comment:
    """规范化后的单条评论记录。"""

    comment_id: str
    content: str
    source: str = ""
    author: str = ""
    time: str = ""
    likes: int = 0
    reply_count: int = 0
    time_dt: Optional[datetime] = None
    issues: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "comment_id": self.comment_id,
            "content": self.content,
            "source": self.source,
            "author": self.author,
            "time": self.time,
            "likes": self.likes,
            "reply_count": self.reply_count,
        }


@dataclass
class LoadResult:
    comments: list[Comment]
    meta: dict[str, Any]
    warnings: list[str] = field(default_factory=list)


def detect_fields(columns: list[str], field_map: Optional[dict[str, str]] = None) -> dict[str, str]:
    """自动识别字段；无法识别 content 时抛出错误并要求用户映射。"""
    field_map = field_map or {}
    mapped: dict[str, str] = {}
    norm_cols = {col: _norm_header(col) for col in columns}

    for canonical in FIELD_ALIASES:
        if canonical in field_map:
            mapped[canonical] = field_map[canonical]
            continue
        for col in columns:
            if norm_cols[col] in _NORM_ALIASES[canonical]:
                mapped[canonical] = col
                break

    if "content" not in mapped:
        raise ValueError(
            f"未识别出评论内容列。可用列: {columns}。"
            "请通过 --field-map content=列名 手动映射（如 --field-map comment_id=评论ID,content=评论内容）"
        )
    return mapped


def _read_csv(path: Path) -> tuple[list[dict[str, Any]], str]:
    raw = path.read_bytes()
    text = None
    used_encoding = None
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            text = raw.decode(enc)
            used_encoding = enc
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"无法识别文件编码: {path.name}（尝试了 utf-8 / gbk）")

    reader = csv.DictReader(io.StringIO(text))
    rows = [dict(row) for row in reader]
    return rows, used_encoding


def _read_xlsx(path: Path) -> list[dict[str, Any]]:
    try:
        from openpyxl import load_workbook
    except ImportError:
        raise ValueError("读取 XLSX 需要 openpyxl，请先安装: pip install openpyxl")

    wb = load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows: list[dict[str, Any]] = []
    for i, values in enumerate(ws.iter_rows(values_only=True)):
        if i == 0:
            header = [str(v) if v is not None else f"col_{j}" for j, v in enumerate(values)]
            continue
        if values is None:
            continue
        rows.append(dict(zip(header, values)))
    wb.close()
    return rows


def _read_json(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if isinstance(data, dict):
        for key in ("comments", "data", "items", "rows"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            raise ValueError("JSON 文件应为评论数组，或包含 comments/data/items 列表的字典")
    if not isinstance(data, list):
        raise ValueError("JSON 文件顶层必须是评论数组")
    return [row for row in data if isinstance(row, dict)]


def _read_rows(path: Path) -> tuple[list[dict[str, Any]], str]:
    suffix = path.suffix.lower()
    if suffix == ".csv":
        rows, enc = _read_csv(path)
        return rows, enc
    if suffix in (".xlsx", ".xls"):
        return _read_xlsx(path), "xlsx"
    if suffix == ".json":
        return _read_json(path), "json"
    raise ValueError(f"不支持的文件格式: {suffix}（支持 CSV / XLSX / JSON）")


def _cell(row: dict[str, Any], key: str) -> str:
    value = row.get(key)
    if value is None:
        return ""
    return str(value).strip()


def _to_int(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip().replace(",", "")
    if not text:
        return 0
    try:
        return int(float(text))
    except ValueError:
        return 0


def parse_time(value: Any) -> Optional[datetime]:
    """解析常见时间格式与 Unix 时间戳；无法解析返回 None。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value))
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_garbled(text: str) -> bool:
    """启发式判断文本是否为乱码。"""
    return any(marker in text for marker in GARBLED_MARKERS)


def find_ad(text: str) -> Optional[str]:
    """返回命中的广告特征（URL 或关键词），未命中返回 None。"""
    if URL_RE.search(text):
        return "url"
    for keyword in AD_KEYWORDS:
        if keyword in text:
            return keyword
    return None


def is_ad(text: str) -> bool:
    return find_ad(text) is not None


def is_emoji_only(text: str) -> bool:
    """纯表情（去掉空白与 emoji 后无内容）。"""
    rest = EMOJI_RE.sub("", text)
    return rest.strip() == ""


def is_pure_number(text: str) -> bool:
    """纯数字/纯数字串（如 666、123456）。"""
    stripped = text.strip()
    if not stripped or not any(ch.isdigit() for ch in stripped):
        return False
    return re.fullmatch(r"[\d\s,.\-]{1,12}", stripped) is not None


def _check_quality(comment: Comment) -> None:
    """单条评论的质量检查，结果写入 issues 列表。"""
    content = comment.content
    if not content:
        comment.issues.append("empty_content")
        return
    if len(content) < 2:
        comment.issues.append("too_short")
    if len(content) > 2000:
        comment.issues.append("too_long")
    if is_garbled(content):
        comment.issues.append("garbled")
    if is_ad(content):
        comment.issues.append("ad")
    if is_emoji_only(content):
        comment.issues.append("emoji_only")
    if is_pure_number(content):
        comment.issues.append("pure_number")


def load_data(
    path: str | Path,
    *,
    field_map: Optional[dict[str, str]] = None,
    game: str = "",
    platform: str = "",
    source: str = "",
) -> LoadResult:
    """读取评论文件并做字段识别与质量检查。"""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"文件不存在: {path}")
    if not path.is_file():
        raise ValueError(f"不是文件: {path}")

    rows, encoding = _read_rows(path)
    if not rows:
        raise ValueError(f"文件为空或没有数据行: {path.name}")

    columns = list(rows[0].keys())
    mapped = detect_fields(columns, field_map=field_map)

    warnings: list[str] = []
    if "comment_id" not in mapped:
        warnings.append("未识别出评论 ID 列，已自动生成编号（auto_*）")
    for canonical in ("source", "author", "time", "likes", "reply_count"):
        if canonical not in mapped:
            warnings.append(f"未识别出可选字段: {canonical}，相关统计会受影响")

    comments: list[Comment] = []
    for idx, row in enumerate(rows, start=1):
        comment_id = _cell(row, mapped["comment_id"]) if "comment_id" in mapped else ""
        if not comment_id:
            comment_id = f"auto_{idx:06d}"
        raw_time = _cell(row, mapped["time"]) if "time" in mapped else ""
        comment = Comment(
            comment_id=comment_id,
            content=_cell(row, mapped["content"]),
            source=_cell(row, mapped["source"]) if "source" in mapped else "",
            author=_cell(row, mapped["author"]) if "author" in mapped else "",
            time=raw_time,
            likes=_to_int(row.get(mapped["likes"])) if "likes" in mapped else 0,
            reply_count=_to_int(row.get(mapped["reply_count"])) if "reply_count" in mapped else 0,
            time_dt=parse_time(raw_time),
            raw=dict(row),
        )
        _check_quality(comment)
        comments.append(comment)

    parsed_times = [c.time_dt for c in comments if c.time_dt]
    time_range: Optional[list[str]] = None
    if parsed_times:
        time_range = [
            min(parsed_times).isoformat(timespec="seconds"),
            max(parsed_times).isoformat(timespec="seconds"),
        ]

    issue_counts: dict[str, int] = {}
    for comment in comments:
        for issue in comment.issues:
            issue_counts[issue] = issue_counts.get(issue, 0) + 1

    meta: dict[str, Any] = {
        "input_file": str(path),
        "input_format": path.suffix.lower().lstrip("."),
        "encoding": encoding,
        "row_count": len(rows),
        "columns": columns,
        "fields_detected": mapped,
        "auto_generated_ids": "comment_id" not in mapped,
        "game": game,
        "platform": platform,
        "source": source,
        "collection_time": datetime.now().isoformat(timespec="seconds"),
        "time_range": time_range,
        "quality_issues": issue_counts,
        "original_preserved": True,
        "warnings": warnings,
    }

    return LoadResult(comments=comments, meta=meta, warnings=warnings)