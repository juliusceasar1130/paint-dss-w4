# -*- coding: utf-8 -*-
"""学表版本锁定（精简版）：内容指纹 + 覆盖前快照 + 一行版本日志。

不做 PG 版本表、不加 DSS_LEARN_APPROVED 硬闸门（全量版可在此之上补：
fingerprint 逻辑已有，补 record_version / require_approval 即可）。

三个函数：
- fingerprint(conn, table) -> (md5, row_count)：确定性内容指纹（全列排序全行 md5 + 行数）。
  指纹变 = 内容变 = 发生了重训/漂移。
- snapshot(conn, table, tag) -> 备份表名：CREATE TABLE IF NOT EXISTS dss.<table>_bak_<tag> AS SELECT *。
  已存在则跳过（同内容不重复备份）。autocommit 下立即持久化。
- append_log(path, table, fp, phase, reason, approved_by)：向 md 版本日志追加一行；
  文件不存在则建文件 + 表头。phase ∈ {initial, before_retrain, after_retrain}。

约定（见 AGENTS.md「学表版本锁定」）：任何覆盖学表的学习脚本跑前，用户须显式批准；
agent 把批准人 + 理由记进版本日志，并在覆盖前快照当前表。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from pathlib import Path

_LOG_HEADER = (
    "# 学表版本日志（精简版：快照 + 一行）\n"
    "\n"
    "重训前学习脚本自动快照当前表并追加 before 行；学完追加 after 行。\n"
    "hash = 全列排序全行 md5 前 12 位；hash 变 = 内容变 = 发生了重训/漂移。\n"
    "约定：覆盖学表前须用户显式批准，批准人 + 理由记于此。\n"
    "\n"
    "| 时间戳 | 表 | hash | 行数 | 阶段 | 理由 | 批准人 |\n"
    "|:--|:--|:--|:--|:--|:--|:--|\n"
)


def check_approved(approved_by) -> bool:
    """批准闸（F3，2026-11-09）：approved_by 须为真实批准人（str、非默认 "user"、非空/空白）。

    全量学表覆盖须走显式用户批准（AGENTS.md「学表版本锁定」）。返回 True=放行，False=拒跑。
    对齐 run_2d_learn_pipeline.py 的 --approved-by 硬闸（P1-3）。
    F-06 加固：.strip() 去空白 + R-01 大小写归一 + R-02 拒非 str（恢复类型防护）。
    """
    if not isinstance(approved_by, str):   # R-02：拒非 str（0/None/list 等），避免 str() 放宽
        return False
    s = approved_by.strip().lower()         # R-01：去空白 + 大小写归一（"USER"/" user " 均拒）
    return bool(s) and s != "user"


def fingerprint(conn, table: str) -> tuple[str, int]:
    """dss.<table> 的内容指纹：(全列排序全行 md5, 行数)。表不存在/空列返回 ("", 0)。"""
    cur = conn.cursor()
    try:
        cur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='dss' AND table_name=%s ORDER BY ordinal_position",
            (table,),
        )
        cols = [r[0] for r in cur.fetchall()]
        if not cols:
            return "", 0
        colsql = ", ".join(f'"{c}"' for c in cols)
        order = ", ".join(f'COALESCE("{c}"::text,\'\')' for c in cols)
        cur.execute(f'SELECT {colsql} FROM dss."{table}" ORDER BY {order}')
        h = hashlib.md5()
        n = 0
        for row in cur.fetchall():
            h.update(repr(row).encode("utf-8"))
            n += 1
        return h.hexdigest(), n
    finally:
        cur.close()


def snapshot(conn, table: str, tag: str) -> str:
    """快照 dss.<table> 为 dss.<table>_bak_<tag>（IF NOT EXISTS，已存在跳过）。返回备份表名。"""
    bak = f"{table}_bak_{tag}"
    cur = conn.cursor()
    try:
        cur.execute(f'CREATE TABLE IF NOT EXISTS dss."{bak}" AS SELECT * FROM dss."{table}"')
        conn.commit()  # autocommit 下为 no-op，显式写以兼容事务模式
        return bak
    finally:
        cur.close()


def append_log(path, table: str, fp: tuple[str, int], phase: str, reason: str, approved_by: str) -> None:
    """向 md 版本日志追加一行。fp=(md5,行数)；文件不存在则建文件+表头。"""
    p = Path(path)
    md5, rows = fp
    line = (f"| {datetime.now():%Y-%m-%d %H:%M} | {table} | {md5[:12]} | {rows} "
            f"| {phase} | {reason} | {approved_by} |\n")
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(_LOG_HEADER, encoding="utf-8")
    with p.open("a", encoding="utf-8") as f:
        f.write(line)
