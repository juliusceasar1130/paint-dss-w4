# -*- coding: utf-8 -*-
"""F4（2026-11-09）：run_mainline_retrain 主线车原表月度重训编排器测试。

钉死：① 7 周滚动窗（最新数据 − 49 天 → 最新数据）；② 步骤顺序 W1→W2→2D（先原表后 2D）；
③ 参数名（W1/2D 用 --win-start/--win-end，W2 用 --learn-start/--learn-end）；④ --approved-by/--reason 透传；
⑤ 审批门（默认 user 拒跑）；⑥ --dry-run 只算窗 + 打印、不实际执行。无 DB（FakeConn）。
"""
from __future__ import annotations

import importlib
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

rmr = importlib.import_module("spike_w3.run_mainline_retrain")
CST = ZoneInfo("Asia/Shanghai")


class FakeCursor:
    def __init__(self, max_dt):
        self._max_dt = max_dt
    def execute(self, sql, params=None):
        self._last = sql
    def fetchone(self):
        return (self._max_dt,)
    def close(self):
        pass


class FakeConn:
    def __init__(self, max_dt):
        self._max_dt = max_dt
    def cursor(self):
        return FakeCursor(self._max_dt)
    def close(self):
        pass


def test_compute_window_7week_rolling(monkeypatch):
    """7 周滚动窗：止于最新数据、向前推 49 天（对齐 2D 协议，不落后 33 天）。"""
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    ws, we = rmr.compute_window(FakeConn(max_dt))
    assert we == max_dt, "窗止须为最新数据"
    assert (we - ws).days == 49, f"窗长须 49 天（7 周），实际 {(we - ws).days} 天"
    assert ws < we


def test_latest_data_date_reads_max_date_evt(monkeypatch):
    """latest_data_date 读 max DATE_EVT（Asia/Shanghai）。"""
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    conn = FakeConn(max_dt)
    assert rmr.latest_data_date(conn) == max_dt


def test_build_steps_order_w1_w2_2d():
    """步骤顺序 W1→W2→2D→环内表（先原表后 2D，2D 由原表派生；环内表 N-01 补入）。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "reason")
    assert len(steps) == 4, f"应为 4 步（W1→W2→2D→环内表），实际 {len(steps)} 步"
    # 子串匹配（命令元素带路径前缀 spike_w1/...，非裸名）
    assert any("01_learn_takt.py" in c and "--only-loop" not in steps[0] for c in steps[0]), "步骤1 须为 W1 全量学习器"
    assert any("01_learn_v2.py" in c for c in steps[1]), "步骤2 须为 W2 学习器"
    assert any("run_2d_learn_pipeline.py" in c for c in steps[2]), "步骤3 须为 2D 编排器"
    assert any("01_learn_takt.py" in c for c in steps[3]) and "--only-loop" in steps[3], "步骤4 须为 --only-loop 环内表"


def test_w2_step_has_rolling_replay_window():
    """N-02：W2 步须传滚动 --replay-start/--replay-end（=7 周窗），周度 p 随窗滚、不写死 W33~W38。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "reason")
    w2 = steps[1]
    assert "--replay-start" in w2 and "--replay-end" in w2, "W2 步须传 --replay-start/--replay-end"
    rs = w2[w2.index("--replay-start") + 1]
    re_ = w2[w2.index("--replay-end") + 1]
    assert rs == "2026-09-15" and re_ == "2026-11-02", f"replay 窗须 = 7 周滚动窗（实际 {rs}~{re_}）"


def test_only_loop_step_eff1_7week_eff2_wide():
    """N-01：第 4 步 --only-loop，eff1 返修环 = 7 周滚动（--win-start/--win-end）、eff2 黑顶环 = 16 周宽窗（--eff2-win-start/--eff2-win-end）。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "reason")
    ol = steps[3]
    assert "--only-loop" in ol, "第 4 步须为 --only-loop"
    ws = ol[ol.index("--win-start") + 1]
    we = ol[ol.index("--win-end") + 1]
    assert ws == "2026-09-15" and we == "2026-11-02", f"eff1 窗须 = 7 周滚动窗（实际 {ws}~{we}）"
    assert "--eff2-win-start" in ol and "--eff2-win-end" in ol, "须显式传 eff2 宽窗参数"
    e2s = ol[ol.index("--eff2-win-start") + 1]
    e2e = ol[ol.index("--eff2-win-end") + 1]
    # 16 周 = 112 天：2026-11-02 − 112 天 = 2026-07-13
    assert e2s == "2026-07-13" and e2e == "2026-11-02", f"eff2 窗须 = 16 周宽窗（实际 {e2s}~{e2e}）"


def test_build_steps_uses_sys_executable_and_unbuffered():
    """P0-1a（claude docs/25 复审 2026-11-16）：子步骤解释器 = sys.executable（conda-pack 便携环境无 conda.exe）+ -u（P29）。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "reason")
    for i, s in enumerate(steps, 1):
        assert s[0] == sys.executable, f"步骤{i} 解释器须 = sys.executable（可移植，dev conda 环境与内网 conda-pack 都跑）"
        assert "conda" not in s, f"步骤{i} 不应再用 conda run 包装（conda-pack 环境无 conda.exe）"
        assert "-u" in s, f"步骤{i} 须带 -u（P29：unbuffered，日志随写随刷）"


def test_build_steps_arg_names_and_passthrough():
    """参数名：W1/2D 用 --win-start/--win-end，W2 用 --learn-start/--learn-end；--approved-by/--reason 透传。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "月度重训理由")
    # W1 / 2D 用 --win-start/--win-end
    for s in (steps[0], steps[2]):
        assert "--win-start" in s and "--win-end" in s, f"{s[1]} 须用 --win-start/--win-end"
    # W2 用 --learn-start/--learn-end
    assert "--learn-start" in steps[1] and "--learn-end" in steps[1], "W2 须用 --learn-start/--learn-end"
    assert "--win-start" not in steps[1], "W2 不应有 --win-start"
    # 2D 步骤须带 --stab-start/--stab-end（12 周滚动，不传会回退硬编码 2026-07-20 旧窗）
    assert "--stab-start" in steps[2] and "--stab-end" in steps[2], "2D 步骤须传 --stab-start/--stab-end（防回退旧窗）"


def test_w1_step_uses_16week_window():
    """Step 1 (W1) 用 16 周窗（主线表+dim_loop_duration 共用单窗，环内车样本少需 16 周过 S3/S4/S6）；
    Steps 2-4 用 7 周窗。"""
    steps = rmr.build_steps(datetime(2026, 9, 15, tzinfo=CST), datetime(2026, 11, 2, tzinfo=CST), "julius(x)", "月度重训理由")
    # Step 1 (W1)：16 周窗（2026-11-02 − 112 天 = 2026-07-13）
    s1 = steps[0]
    ws1 = s1[s1.index("--win-start") + 1]
    we1 = s1[s1.index("--win-end") + 1]
    assert ws1 == "2026-07-13" and we1 == "2026-11-02", f"Step 1 (W1) 须用 16 周窗（实际 {ws1}~{we1}）"
    # Step 3 (2D)：7 周窗（2026-09-15 → 2026-11-02）
    s3 = steps[2]
    ws3 = s3[s3.index("--win-start") + 1]
    assert ws3 == "2026-09-15", f"Step 3 (2D) 须用 7 周窗（实际 {ws3}）"
    # --approved-by / --reason 透传到每一步
    for s in steps:
        assert "--approved-by" in s and "julius(x)" in s, "须透传 --approved-by"
        assert "--reason" in s and "月度重训理由" in s, "须透传 --reason"


def test_main_gate_rejects_default_user(monkeypatch, capsys):
    """审批门：默认 approved_by=user 拒跑（return 1），不连 DB、不执行任何步骤。"""
    monkeypatch.setattr(sys, "argv", ["run_mainline_retrain.py"])
    # 若误连 DB 会报错（FakeConn 未装），故断言 rc=1 且无 [window] 输出（没到算窗那步）
    rc = rmr.main()
    assert rc == 1, "默认 user 须拒跑"
    out = capsys.readouterr().out
    assert "[gate] FAIL" in out
    assert "[window]" not in out, "拒跑时不应算窗"


def test_main_dry_run_no_execution(monkeypatch, capsys):
    """--dry-run：算窗 + 打印命令清单、不实际执行（rc=0，输出含 [dry-run] 和三步）。"""
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    monkeypatch.setattr(rmr.common, "connect", lambda: FakeConn(max_dt))
    monkeypatch.setattr(sys, "argv", ["run_mainline_retrain.py", "--approved-by", "julius(x)", "--dry-run"])
    rc = rmr.main()
    assert rc == 0, "dry-run 应 rc=0"
    out = capsys.readouterr().out
    assert "[window]" in out, "dry-run 须算窗"
    assert "[dry-run]" in out
    assert "01_learn_takt.py" in out and "01_learn_v2.py" in out and "run_2d_learn_pipeline.py" in out
    assert "2026-09-14" in out, "窗起应为最新数据 − 49 天（2026-11-02 − 49d = 2026-09-14）"


# --- R-01/R-02（codebuddy 二轮）：占位符定点替换 + rc≠0 中止 + cwd ---

def test_dry_run_placeholder_at_approved_by_index(monkeypatch, capsys):
    """R-01：dry-run 占位符按 --approved-by 索引定点替换，不误遮 conda wrapper 的 python token。"""
    from datetime import datetime
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    monkeypatch.setattr(rmr.common, "connect", lambda: FakeConn(max_dt))
    # approver="python"（与 wrapper 路径里的 python 同词）→ 定点替换只遮批准人，不遮 sys.executable 路径
    monkeypatch.setattr(sys, "argv", ["run_mainline_retrain.py", "--approved-by", "python", "--dry-run"])
    rc = rmr.main()
    assert rc == 0
    out = capsys.readouterr().out
    assert "--approved-by <批准人>" in out, "批准人须被遮成占位符"
    # wrapper 的 sys.executable 路径不应被遮（定点替换，非全量等值替换；全量遮 "python" 会破坏路径）
    assert sys.executable in out, "sys.executable 路径不应被误遮"
    assert "-u spike_w1/01_learn_takt.py" in out, "wrapper 的脚本参数不应被误遮"
    assert out.count("<批准人>") == 4, "四步各遮一个批准人（共 4 个占位符），不多遮"


def test_step_failure_aborts_no_continuation(monkeypatch):
    """R-02：任一步 rc≠0 即中止，不发起后续步骤（subprocess.run 只调一次）。"""
    from datetime import datetime
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    monkeypatch.setattr(rmr.common, "connect", lambda: FakeConn(max_dt))
    monkeypatch.setattr(sys, "argv", ["run_mainline_retrain.py", "--approved-by", "julius(x)"])
    calls = []
    class _R:
        returncode = 1
    def _fake_run(cmd, cwd=None):
        calls.append((cmd, cwd))
        return _R()
    monkeypatch.setattr(rmr.subprocess, "run", _fake_run)
    rc = rmr.main()
    assert rc == 1, "失败步 rc=1 须透传"
    assert len(calls) == 1, f"失败后须中止，不再发起后续步骤（实际发起 {len(calls)} 次）"
    assert calls[0][1] == str(rmr.ROOT), "subprocess.run 须 cwd=ROOT（相对脚本路径可解析）"


def test_failure_prints_cross_gen_warning(monkeypatch, capsys):
    """R-02/F4-06：失败中止时打印跨代不一致告警。"""
    from datetime import datetime
    max_dt = datetime(2026, 11, 2, 16, 35, 6, tzinfo=CST)
    monkeypatch.setattr(rmr.common, "connect", lambda: FakeConn(max_dt))
    monkeypatch.setattr(sys, "argv", ["run_mainline_retrain.py", "--approved-by", "julius(x)"])
    class _R:
        returncode = 1
    monkeypatch.setattr(rmr.subprocess, "run", lambda cmd, cwd=None: _R())
    rc = rmr.main()
    assert rc == 1
    out = capsys.readouterr().out
    assert "[WARN] 现网可能处于跨代不一致" in out, "失败须打印跨代不一致告警"
    assert "_bak" in out, "告警须提示回滚 _bak 快照"
