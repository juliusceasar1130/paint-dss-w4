# -*- coding: utf-8 -*-
"""guardrail：.ps1 含中文注释必须带 UTF-8 BOM（retro 候选 #3，2026-11-15 落地）。

Windows PowerShell 5.1 默认按 GBK 读无 BOM 的 .ps1，中文注释即乱码报错。
write/edit 工具写 UTF-8 无 BOM，历史上每次改 .ps1 都要手动重加 BOM（本会话 14 次）。
此测试确定性拦截：任何含非 ASCII 的 .ps1 若不以 EF BB BF 开头即 fail，列出违规文件。
纯文件系统检查，不连 DB、不碰学表，跑在现有 `pytest tests/` 检查命令里。
"""
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BOM = b"\xef\xbb\xbf"


def _ps1_files():
    for p in REPO_ROOT.rglob("*.ps1"):
        if ".git" in p.parts:
            continue
        yield p


def _has_nonascii(data: bytes) -> bool:
    try:
        data.decode("ascii")
        return False
    except UnicodeDecodeError:
        return True


def test_ps1_with_nonascii_has_utf8_bom():
    offenders = []
    for p in _ps1_files():
        data = p.read_bytes()
        if not _has_nonascii(data):
            continue  # 纯 ASCII 的 .ps1 不需要 BOM
        if not data.startswith(BOM):
            offenders.append(p.relative_to(REPO_ROOT).as_posix())
    assert not offenders, (
        "以下 .ps1 含中文/非 ASCII 但缺 UTF-8 BOM（PowerShell 5.1 按 GBK 读会乱码）：\n  "
        + "\n  ".join(offenders)
        + "\n修法：文件开头加 EF BB BF（write/edit 后手动补，或 PowerShell 以 UTF-8 with BOM 存）。"
    )
