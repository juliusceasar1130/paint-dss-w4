# -*- coding: utf-8 -*-
"""环境变量覆盖 + 值一致门（2026-11-28 v2；按 codex 独立评审 output/env-governance-独立评审_codex_20261128.md D1/D5/D7/D8 修正）。

规则来源：AGENTS.md「参数配置与调试规范」（2026-09-22 拍板）+「.env 三层制与默认值规定」（2026-11-28 拍板）。
三层制：代码内置默认 = 当前政策（政策参数）/ 安全缺省（off-by-default 开关）；`.env.example` = 模版（有效赋值
必须与代码默认一致）；`.env` = 本机部署（模版 + 声明的 override 清单，见 AGENTS.md，由人工对账，本文件不管 .env）。

四道门：
  T1 key 声明：代码真实读取的每个 DSS_* 键必须在 .env.example 出现（模版全文提及即声明，宽松口径同 v1）。
  T2 值一致：代码默认可静态解析的键，须 代码默认 == 模版值（仅对模版**有效赋值**断言——注释行不激活；
     缺失/空值区分；数值归一化；同键多读取点分别验证）。
  T3 反向孤儿：模版有效赋值键在代码中无读取证据时，必须在 ORPHAN_TABLE 登记理由（孤儿键要报出来，不静默）。
  T4 行为级抽检：静态解析不到的表达式的键（MANUAL_TABLE）以「读取点 + 行为/表达式断言」验证；
     另含 DSS_BOOTSTRAP_HOURS 跟随死车窗的行为断言与裸环境 = 当前政策的 G2 常设断言。

静态默认解析口径（codex D1/D5）：
  - 第二个位置实参为常量（含 UnaryOp 负数，ast.literal_eval）→ 该值
  - os.environ.get(K)（无第二参）外层为 `... or <常量>`（允许 _clean 等单参包装）→ 该常量
  - DSS_STORAGE_AGE_MIN_<st> 动态键 → _STORAGE_AGE_DEFAULTS 字典展开（None = 无站级配置，artifact 代理）
  - 其余（表达式回退 / 行为耦合缺省）→ 键必须在 MANUAL_TABLE
  - Exception 消息串里的 DSS_* 提及不是读取（codex D5 反例 line_mode_config.py:394/422）
"""
import ast
import re
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIRS = ("spike_w1", "spike_w2", "spike_w3", "spike_w6", "spike_w3/w5_dashboard/src/w5_dashboard")
KEY_RE = re.compile(r"^DSS_[A-Z0-9_]+$")

# 模版有效赋值里有值、但代码读取点静态解析不到默认（表达式/行为耦合）的键：
# 键 -> 理由（对应读取位置与行为）。新增此类键必须在此登记并给行为/表达式断言（见 T4）。
MANUAL_TABLE = {
    "DSS_W6_ROBOT_EARLY_DAY_START": "表达式 min(05:00, day_start)；默认 day_start=06:00 时 = 模版 05:00（spike_w6/line_mode_config.py:442-444）",
    "DSS_W6_ROBOT_MIDDLE_END": "表达式 MID_END_TIMES['11h']=04:00（spike_w6/line_mode_config.py:446；spike_w2/shifts.py:25）",
    "DSS_2D_GATE_ENABLED": "日志序列化差异（codex 评审 D1 第五类）：replay_m5_w5.py:131 未设→'off'、模版 0→'0'，消费侧 eta_v2.dss_2d_gate_enabled() 两者均为关（_strict01 缺省 0）；T4 断言关语义。",
    "DSS_PATH_PRIOR_DOMAINS": "表达式回退：未设→全部域 frozenset(DOMAIN_MAP.keys())（spike_w2/eta_v2.py:79-88）；模版值 A,B,C 与未设语义等价，T4 断言等价性。",
}

# 模版有效赋值但代码无读取证据的键（孤儿）：键 -> 理由。新孤儿必须先查明（是否漏读/废弃）再登记。
ORPHAN_TABLE = {
    "DSS_2D_LEARN_ENABLED": "预留键：代码零读取点（01_learn_2d.py 为 CLI 驱动 + 用户审批版本锁治理）；实际生效的分段学习开关是 DSS_2D_LEARN_SEGMENTED（spike_w3/run_2d_learn_pipeline.py:465-468）。2026-11-28 codex 评审发现，保留键供重训文档兼容。",
}

_MISSING = object()
_UNSET = object()


# ---------------------------------------------------------------- T1：真实读取点

def _parent_map(tree):
    pm = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            pm[child] = node
    return pm


def _is_exception_call(node):
    f = node.func
    return isinstance(f, ast.Name) and (f.id == "Error" or f.id.endswith("Error"))


def _lit(node):
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError):
        return None


def _or_fallback_default(call, pm):
    """os.environ.get(K) 无第二参时，向外找 `... or <常量>` 回退（允许 _clean 等单参调用包装）。"""
    node = call
    while True:
        parent = pm.get(node)
        if parent is None:
            return None
        if isinstance(parent, ast.BoolOp) and isinstance(parent.op, ast.Or) and len(parent.values) == 2:
            other = parent.values[1] if parent.values[0] is node else parent.values[0]
            return _lit(other)
        if isinstance(parent, ast.Call) and len(parent.args) == 1 and parent.args[0] is node:
            node = parent
            continue
        return None


def _collect_reads():
    """key -> list[(location, static default | None=解析不到)]"""
    reads = {}

    def add(key, loc, default):
        reads.setdefault(key, []).append((loc, default))

    for d in SCAN_DIRS:
        for p in sorted((ROOT / d).glob("*.py")):
            tree = ast.parse(p.read_text(encoding="utf-8"))
            pm = _parent_map(tree)
            for node in ast.walk(tree):
                if isinstance(node, ast.Subscript):  # os.environ["DSS_X"]
                    v = node.value
                    if isinstance(v, ast.Attribute) and v.attr == "environ" and isinstance(v.value, ast.Name) and v.value.id == "os":
                        sl = node.slice
                        if isinstance(sl, ast.Constant) and isinstance(sl.value, str) and KEY_RE.match(sl.value):
                            add(sl.value, f"{d}/{p.name}:{node.lineno}", None)
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                if _is_exception_call(node):
                    continue
                a0 = node.args[0]
                if not (isinstance(a0, ast.Constant) and isinstance(a0.value, str)):
                    continue
                key = a0.value
                if not KEY_RE.match(key):
                    continue
                if len(node.args) >= 2:
                    default = _lit(node.args[1])
                else:
                    default = _or_fallback_default(node, pm)
                add(key, f"{d}/{p.name}:{node.lineno}", default)

    # 动态键：DSS_STORAGE_AGE_MIN_<st> 经 _STORAGE_AGE_DEFAULTS 字典展开
    lmc = ROOT / "spike_w6" / "line_mode_config.py"
    tree = ast.parse(lmc.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        is_assign = isinstance(node, ast.Assign) and len(node.targets) == 1 \
            and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "_STORAGE_AGE_DEFAULTS"
        is_ann = isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
            and node.target.id == "_STORAGE_AGE_DEFAULTS"
        if (is_assign or is_ann) and isinstance(node.value, ast.Dict):
            for k, v in zip(node.value.keys, node.value.values):
                st = _lit(k)
                if isinstance(st, str):
                    add(f"DSS_STORAGE_AGE_MIN_{st}", "spike_w6/line_mode_config.py:_STORAGE_AGE_DEFAULTS", _lit(v))
    return reads


def _template_values():
    """有效赋值（dotenv 解析；注释行不激活）；区分缺失 vs 空值。"""
    return dict(dotenv_values(str(ROOT / ".env.example")))


def _norm(v):
    """归一化：None/'' → _UNSET；数值（含 '0.4'/'4320'）→ float；其余 → str。"""
    if v is None:
        return _UNSET
    if isinstance(v, str):
        s = v.strip()
        if s == "":
            return _UNSET
        try:
            return float(s)
        except ValueError:
            return s
    if isinstance(v, (int, float)):
        return float(v)
    return str(v)


# ---------------------------------------------------------------- 门

def test_t1_code_keys_declared_in_env_example():
    code = _collect_reads()
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    declared = set(re.findall(r"\bDSS_[A-Z0-9_]+\b", text))
    missing = sorted(set(code) - declared)
    assert not missing, (
        "以下 DSS_* 键在代码中被读取但未在 .env.example 声明：\n"
        + "\n".join(f"  {k}  <- {sorted(set(loc for loc, _ in code[k]))}" for k in missing)
    )


def test_t2_value_consistency():
    reads = _collect_reads()
    tpl = _template_values()
    problems, manual_needed = [], set()
    for key, sites in sorted(reads.items()):
        if key in MANUAL_TABLE:
            continue  # MANUAL_TABLE 键由 T4 的表达式/行为断言管（读取点+行为）
        tv = tpl.get(key, _MISSING)
        if tv is _MISSING:
            continue  # 模版无有效赋值（注释行/未启用）：声明由 T1 管，值门不断言
        for loc, default in sites:
            if default is None:
                if _norm(tv) is not _UNSET:
                    manual_needed.add(key)
                continue
            cd = _norm(default)
            t = _norm(tv)
            if cd is _UNSET:
                if t is not _UNSET:
                    problems.append(f"{key} @ {loc}: 代码默认未设（None/''），模版有效赋值 = {tv!r}")
            elif cd != t:
                problems.append(f"{key} @ {loc}: 代码默认 {default!r} != 模版 {tv!r}")
    unregistered = sorted(manual_needed - set(MANUAL_TABLE))
    assert not problems, "值一致门 T2 失败（代码默认 != 模版有效赋值）：\n" + "\n".join(problems)
    assert not unregistered, (
        "以下键的模版有效赋值在代码读取点静态解析不到默认，必须在 MANUAL_TABLE 登记（读取点+行为断言）：\n"
        + "\n".join(f"  {k}  <- {sorted(set(loc for loc, _ in reads[k]))}" for k in unregistered)
    )


def test_t3_orphan_template_keys_registered():
    reads = _collect_reads()
    tpl = _template_values()
    orphans = sorted(set(tpl) - set(reads))
    unregistered = sorted(set(orphans) - set(ORPHAN_TABLE))
    assert not unregistered, (
        "以下模版键在代码中无读取证据（孤儿），必须在 ORPHAN_TABLE 登记理由（先查明是漏读还是废弃）：\n"
        + "\n".join(f"  {k} = {tpl[k]!r}" for k in unregistered)
    )


def test_t4_manual_expressions_hold():
    tpl = _template_values()
    from datetime import time as dtime

    def _to_time(s):
        h, m = (x for x in s.split(":")[:2])
        return dtime(int(h), int(m))

    # DSS_W6_ROBOT_EARLY_DAY_START = min(05:00, day_start)；默认 day_start = 06:00
    assert min(dtime(5, 0), dtime(6, 0)) == _to_time(tpl["DSS_W6_ROBOT_EARLY_DAY_START"]), MANUAL_TABLE["DSS_W6_ROBOT_EARLY_DAY_START"]
    from spike_w2 import shifts
    assert shifts.MID_END_TIMES["11h"] == _to_time(tpl["DSS_W6_ROBOT_MIDDLE_END"]), MANUAL_TABLE["DSS_W6_ROBOT_MIDDLE_END"]

    # DSS_PATH_PRIOR_DOMAINS：模版值与未设语义等价（均为全部域）
    import os
    from spike_w2 import eta_v2
    try:
        os.environ.pop("DSS_PATH_PRIOR_DOMAINS", None)
        base = eta_v2.path_prior_domains()
        os.environ["DSS_PATH_PRIOR_DOMAINS"] = tpl["DSS_PATH_PRIOR_DOMAINS"]
        assert eta_v2.path_prior_domains() == base, MANUAL_TABLE["DSS_PATH_PRIOR_DOMAINS"]
    finally:
        os.environ.pop("DSS_PATH_PRIOR_DOMAINS", None)


def test_t4_2d_gate_off_semantics():
    """DSS_2D_GATE_ENABLED 未设 / =0 均为关（消费侧语义等价；replay 日志 off/0 表示差异已知）。"""
    import os
    from spike_w2 import eta_v2
    try:
        os.environ.pop("DSS_2D_GATE_ENABLED", None)
        assert eta_v2.dss_2d_gate_enabled() is False, "未设 = 关（_strict01 缺省 0）"
        os.environ["DSS_2D_GATE_ENABLED"] = "0"
        assert eta_v2.dss_2d_gate_enabled() is False, "=0 = 关（与未设语义等价）"
    finally:
        os.environ.pop("DSS_2D_GATE_ENABLED", None)


def test_t4_bootstrap_follows_dead_vehicle_window():
    """DSS_BOOTSTRAP_HOURS 未设 → 跟随 DSS_DEAD_VEHICLE_HOURS（不是固定 120；common.py:267-270 两值绑定）。"""
    import os
    import spike_w3.common as C
    os.environ["DSS_DEAD_VEHICLE_HOURS"] = "99"
    try:
        cfg = C.load_config()
        assert cfg.bootstrap_hours == 99.0, (
            f"DSS_BOOTSTRAP_HOURS 未设时应 = DSS_DEAD_VEHICLE_HOURS(99)，实际 {cfg.bootstrap_hours}"
        )
    finally:
        del os.environ["DSS_DEAD_VEHICLE_HOURS"]


def test_t4_bare_config_is_current_policy():
    """G2 常设断言：裸环境（无 .env、无进程 DSS_*）= 当前政策，而非出厂旧值。
    新增政策参数值决策后（代码默认 + 模版 + .env 三方同步），本门同步更新期望值。"""
    import os
    import tempfile
    import spike_w3.common as C
    real_root = C._ROOT
    saved = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("DSS_")}
    try:
        C._ROOT = Path(tempfile.mkdtemp(prefix="env_bare_"))
        cfg = C.load_config()
        assert cfg.gate_thr_day == 0.12, "日班门控当前政策 0.12（2026-11-09 用户拍板召回优先）"
        assert (cfg.learn_win_start, cfg.learn_win_end) == ("2026-08-22", "2026-09-30"), "W5 Phase 1~3 重训窗（旧 W1 窗已作废）"
        assert cfg.plan_anchor_enabled == 0, "安全开关：新环境默认关，开启走 override 清单（见 AGENTS.md）"
    finally:
        C._ROOT = real_root
        os.environ.update(saved)
