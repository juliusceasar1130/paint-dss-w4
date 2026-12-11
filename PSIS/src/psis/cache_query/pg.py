"""PG 位置读取：按 (plc, tag) 只读查询 analytics_db.ods.rb_position_data。

- 连接配置按进程环境、仓库根目录 .env、本机开发库默认值的顺序读取。
  未设置密码时由 libpq 处理认证；
- psycopg2 由运行环境提供（paint-dss conda 环境已含 2.9.12），本包不声明
  pip 驱动依赖——避免 psycopg2-binary 与 conda 版 psycopg2 同环境文件互覆、
  影响 DSS 脚本；故为惰性导入；
- 只读原则：会话 set_session(readonly=True)，仅 SELECT，不写任何 schema；
- 每次运行一次读数：fetch_positions 单次 SELECT 返回原始行（含多匹配），
  归类由 aggregate 负责；两表共用同一读数与 read_at。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from dotenv import dotenv_values

from .model import AreaPoint, PositionRow

_SOURCE_ROOT = Path(__file__).resolve().parents[2]
_DOTENV_PATH = _SOURCE_ROOT.parents[1] / ".env" if _SOURCE_ROOT.name == "src" else None

_COLUMNS = (
    "plc",
    "tag",
    "rb_index",
    "vehicle_id",
    "body_type",
    "color_code",
    "vehicle_updated_at",
)


class ConnectionConfigError(ValueError):
    """PG 连接配置无效，提示可直接显示。"""


class ConnectionFailed(RuntimeError):
    """PG 驱动未能建立连接，提示可直接显示。"""


def _dsn() -> dict[str, str | int]:
    """每次读取配置，避免修改进程环境。"""
    file_values = dotenv_values(_DOTENV_PATH) if _DOTENV_PATH is not None else {}
    settings = {
        key: value for key, value in file_values.items() if value is not None
    }
    settings.update(os.environ)
    try:
        port = int(settings.get("DSS_DB_PORT", "5432"))
    except ValueError:
        raise ConnectionConfigError("DSS_DB_PORT 必须是 1 到 65535 的整数") from None
    if not 1 <= port <= 65535:
        raise ConnectionConfigError("DSS_DB_PORT 必须是 1 到 65535 的整数")

    dsn = {
        "host": settings.get("DSS_DB_HOST", "127.0.0.1"),
        "port": port,
        "dbname": settings.get("DSS_DB_NAME", "analytics_db"),
        "user": settings.get("DSS_DB_USER", "root"),
    }
    if password := settings.get("DSS_DB_PASSWORD"):
        dsn["password"] = password
    return dsn


def fetch_positions(points: Iterable[AreaPoint]) -> list[PositionRow]:
    """按 (plc, tag) 只读查询位置表，返回原始行列表。

    空点列表 → 空结果（不连库）。建立连接失败时抛 ConnectionFailed。
    参数化占位符显式展开（99 点 = 198 参数，远低于 PG 上限），不做字符串拼接。
    """
    pairs = [(p.plc, p.tag) for p in points]
    if not pairs:
        return []

    import psycopg2  # 惰性导入：仅真正读库时需要驱动

    placeholders = ",".join(["(%s,%s)"] * len(pairs))
    sql = (
        "SELECT " + ", ".join(_COLUMNS) + " "
        "FROM ods.rb_position_data "
        f"WHERE (plc, tag) IN ({placeholders})"
    )
    args = tuple(value for pair in pairs for value in pair)

    dsn = _dsn()
    try:
        conn = psycopg2.connect(**dsn)
    except psycopg2.OperationalError:
        raise ConnectionFailed("请检查 DSS_DB_* 连接配置和 PG 服务") from None
    try:
        conn.set_session(readonly=True, autocommit=True)  # 只读原则的会话级护栏
        with conn.cursor() as cur:
            cur.execute(sql, args)
            return [
                PositionRow(
                    plc=row[0],
                    tag=row[1],
                    rb_index=row[2],
                    vehicle_id=row[3],
                    body_type=row[4],
                    color_code=row[5],
                    vehicle_updated_at=row[6],
                )
                for row in cur.fetchall()
            ]
    finally:
        conn.close()
