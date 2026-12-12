"""全局配置：路径、时区、指数与权重。"""

import os
from datetime import timedelta, timezone

from dotenv import load_dotenv

# big_a_regime/core/config.py -> 项目根目录
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
load_dotenv(os.path.join(ROOT, ".env"))

CST = timezone(timedelta(hours=8))
BASE_URL = "https://fuyao.aicubes.cn"

DATA_DIR = os.path.join(ROOT, "data")
REPORT_DIR = os.path.join(ROOT, "report")

# thscode 必须带市场后缀
INDICES = [
    ("000300.SH", "沪深300"),
    ("000905.SH", "中证500"),
    ("399006.SZ", "创业板指"),
    ("000688.SH", "科创50"),
]

WEIGHTS = {"沪深300": 0.4, "中证500": 0.2, "创业板指": 0.2, "科创50": 0.2}
