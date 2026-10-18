# -*- coding: utf-8 -*-
"""环境变量覆盖门：代码读取的每个 DSS_* 键必须在 .env.example 声明。

规则来源：AGENTS.md「参数配置与调试规范」（2026-09-22 拍板）——关键业务与
算法参数一律支持 DSS_* 环境变量配置，`.env.example` 提供配置模版。

扫描口径：`spike_w1/` `spike_w2/` `spike_w3/` 下所有 .py 中，任意函数调用若
第一个实参是以 `DSS_` 开头的字符串常量，即视为一个环境变量键。该广义口径覆盖
`os.environ.get(...)`、`os.environ[...]` 之外的本地读取助手（`_env_*`、
`_strict01` 等），避免助手改名导致漏检；注释与 docstring 不是 Call 实参，天然排除。
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("spike_w1", "spike_w2", "spike_w3")


def _code_env_keys() -> dict:
    keys: dict = {}
    for d in SCAN_DIRS:
        for p in sorted((ROOT / d).glob("*.py")):
            tree = ast.parse(p.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                a0 = node.args[0]
                if (isinstance(a0, ast.Constant) and isinstance(a0.value, str)
                        and a0.value.startswith("DSS_")):
                    keys.setdefault(a0.value, set()).add(f"{d}/{p.name}:{node.lineno}")
    return keys


def _declared_keys() -> set:
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"\bDSS_[A-Z0-9_]+\b", text))


def test_code_env_keys_declared_in_env_example():
    code = _code_env_keys()
    declared = _declared_keys()
    missing = sorted(set(code) - declared)
    assert not missing, (
        "以下 DSS_* 键在代码中被读取但未在 .env.example 声明：\n"
        + "\n".join(f"  {k}  <- {sorted(code[k])}" for k in missing)
    )
