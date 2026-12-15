"""
配置管理模块

职责：统一管理所有配置项，从环境变量 / .env 文件中读取。
所有模块从这里获取配置，避免硬编码。
"""

import os
import sys
from dotenv import load_dotenv

# 优先从应用所在目录加载 .env（适配 PyInstaller 打包后的 exe）
load_dotenv()
if getattr(sys, 'frozen', False):
    app_dir = os.path.dirname(sys.executable)
    load_dotenv(os.path.join(app_dir, '.env'), override=True)


class Config:
    """应用全局配置"""

    # --- DeepSeek API ---
    DEEPSEEK_API_KEY: str = os.getenv("DEEPSEEK_API_KEY", "")
    DEEPSEEK_BASE_URL: str = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    DEEPSEEK_MODEL: str = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    # --- B站 ---
    BILIBILI_COOKIE: str = os.getenv("BILIBILI_COOKIE", "")

    # 评论获取配置
    # 最多拉取页数（每页 20 条），0 = 不限制（拉到底为止）
    MAX_COMMENT_PAGES: int = int(os.getenv("MAX_COMMENT_PAGES", "0"))
    # 评论排序模式：2 = 按时间, 3 = 按热度
    COMMENT_SORT_MODE: int = int(os.getenv("COMMENT_SORT_MODE", "3"))

    # --- 输出 ---
    OUTPUT_DIR: str = os.getenv("OUTPUT_DIR", "output")
