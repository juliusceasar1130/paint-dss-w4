"""PSIS 测试路径引导：免 editable 安装也能在 PSIS/ 下直接 `python -m pytest`。

已 editable 安装时本引导与安装指向同一源码，无副作用；
离线测试使用脱敏配置及临时输出路径。
"""

import sys
from pathlib import Path

_SRC = Path(__file__).resolve().parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def pytest_addoption(parser):
    parser.addoption(
        "--live-pg",
        action="store_true",
        help="显式运行 PSIS 的真实 PG 冒烟测试",
    )
