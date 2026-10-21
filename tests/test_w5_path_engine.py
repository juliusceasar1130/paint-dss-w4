# -*- coding: utf-8 -*-
"""W5 第三层 Phase 3 票1：引擎契约层纯契约测试（无 DB，先例 test_w5_learn_path.py）。

覆盖 docs/27 §P3 任务 3.1/3.2/3.3 的契约面：
- resolve_path_hierarchical：三层回退（车型→前缀→ALL）/ 行尾 N≥10 门（n_cars=row[4]）/
  vehicle 取 p50_sec=row[0]、shift 取 mean_sec=row[1]（raw 秒）/ 缺表空 dict → None
- path_prior_admissible：G1 穿透组显式跳过判据（哨兵/域外码/域关/EFF0_NEVER eff=0 全拒）
- estimate_event_unified：skiddest 默认 '' 零漂移；路径命中 → rem=raw 秒 + delay=0（D3）；
  miss/不可准入 → 既有分支逐位不变
- path_prior_enabled / path_prior_domains：开关纪律（严格 1/0 默认 0 / 域白名单子集）
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from spike_w2 import eta_v2


# --- fixtures：最小 tables 假件（形状与 load_tables 产物一致） ---

PATH_ROW = (120000, 150000, 90000, 180000, 50, 120, 2)  # p50/mean/p25/p75 sec, n_cars, n_events, n_censored
PATH_ROW_LOW_N = (120000, 150000, 90000, 180000, 5, 10, 0)  # n_cars=5 < 10
REM_ROW = (3600, 4000, 5000, 100)  # p50, mean, p90, n（基线 rem 表形状）
LOOP_ROW = (7200, 8000, 9000, 80)  # 环分布形状
LOOPDUR_ROW = (10000, 11000, 12000, 60)
DELAY_ROW = (99999, 7200, 40, 40)  # delay_mean_s, delay_p50_s, n_fut, n_clean（双人群门槛过）


def _tables(path_rows=None, delay=True):
    t = {
        # 基线表键序（load_tables 形状）：rem = (station, model)；loop_rem = (station, flag, model)；
        # loop_dur = (flag, model)；expected_delay = (station, model)——与引擎 resolve 查找同序
        "rem": {("22IS340", "2N54Y-"): REM_ROW, ("13IS065", "2N54Y-"): REM_ROW,
                ("14IS065", "2N54Y-"): REM_ROW},
        "loop_rem": {("13IS065", "1", "2N54Y-"): LOOP_ROW},
        "loop_dur": {("1", "2N54Y-"): LOOPDUR_ROW},
        "cohort": {},
        "lineprob": {},
        "fut_week": {},
        "fut_all": {},
        "expected_delay": {("22IS340", "2N54Y-"): DELAY_ROW} if delay else {},
        "expected_delay_shift": {},
        "path_rem": path_rows or {},  # 路径表键 = (body_type, station, path_key, eff)，引擎自定形状
    }
    return t


# --- resolve_path_hierarchical ---

def test_resolve_path_exact_model_vehicle_p50():
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    rem = eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "vehicle")
    assert rem == 120000  # p50_sec = row[0]，raw 秒


def test_resolve_path_exact_model_shift_mean():
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    rem = eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "shift")
    assert rem == 150000  # mean_sec = row[1]


def test_resolve_path_fallback_prefix():
    tables = _tables(path_rows={("2N", "22IS340", "13025", "0"): PATH_ROW})
    rem = eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "vehicle")
    assert rem == 120000  # 精确车型缺 → LEFT(model,2) 前缀层


def test_resolve_path_fallback_all():
    tables = _tables(path_rows={("ALL", "22IS340", "13025", "0"): PATH_ROW})
    rem = eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "shift")
    assert rem == 150000  # 车型/前缀缺 → ALL 层


def test_resolve_path_n_gate_downgrades():
    tables = _tables(path_rows={
        ("2N54Y-", "22IS340", "13025", "0"): PATH_ROW_LOW_N,  # n_cars=5 < 10 降层
        ("2N", "22IS340", "13025", "0"): PATH_ROW,
    })
    rem = eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "vehicle")
    assert rem == 120000  # 车型层 N<10 → 前缀层


def test_resolve_path_n_gate_all_layers_none():
    tables = _tables(path_rows={
        ("2N54Y-", "22IS340", "13025", "0"): PATH_ROW_LOW_N,
        ("2N", "22IS340", "13025", "0"): PATH_ROW_LOW_N,
        ("ALL", "22IS340", "13025", "0"): PATH_ROW_LOW_N,
    })
    assert eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "vehicle") is None


def test_resolve_path_empty_table_none():
    assert eta_v2.resolve_path_hierarchical(
        {}, ("22IS340", "13025", "0"), "2N54Y-", "vehicle") is None


def test_resolve_path_custom_min_n():
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    # 默认 min_n=10 命中；min_n=100 → n_cars=50 不可用
    assert eta_v2.resolve_path_hierarchical(
        tables["path_rem"], ("22IS340", "13025", "0"), "2N54Y-", "vehicle", min_n=100) is None


# --- path_prior_admissible（G1 穿透组显式跳过判据） ---

ALL_DOMAINS = frozenset({"A", "B", "C"})


@pytest.mark.parametrize("skiddest", ["", "-----", "00000"])
def test_admissible_sentinel_rejected(skiddest):
    assert eta_v2.path_prior_admissible(skiddest, "0", ALL_DOMAINS) is False
    assert eta_v2.path_prior_admissible(skiddest, "1", ALL_DOMAINS) is False


@pytest.mark.parametrize("skiddest", ["00370", "33040", "99999", "10440"])
def test_admissible_unknown_code_rejected(skiddest):
    assert eta_v2.path_prior_admissible(skiddest, "0", ALL_DOMAINS) is False
    assert eta_v2.path_prior_admissible(skiddest, "1", ALL_DOMAINS) is False


@pytest.mark.parametrize("skiddest", ["17001", "16001", "18001", "14130", "14120"])
def test_admissible_eff0_never_rejected(skiddest):
    assert eta_v2.path_prior_admissible(skiddest, "0", ALL_DOMAINS) is False
    assert eta_v2.path_prior_admissible(skiddest, "1", ALL_DOMAINS) is True
    assert eta_v2.path_prior_admissible(skiddest, "2", ALL_DOMAINS) is True


@pytest.mark.parametrize("skiddest", [
    "22410", "22460", "23410", "23360", "24390", "24440", "24490",
    "16001", "17001", "18001", "14130", "14120", "13025", "15025",
    "42290", "42280", "30430", "41240", "42145", "31015",
])
def test_admissible_all_20_codes_eff1(skiddest):
    assert eta_v2.path_prior_admissible(skiddest, "1", ALL_DOMAINS) is True


def test_admissible_domain_disabled():
    only_a = frozenset({"A"})
    assert eta_v2.path_prior_admissible("22410", "1", only_a) is True   # 域 A 内
    assert eta_v2.path_prior_admissible("16001", "1", only_a) is False  # 域 B 关
    assert eta_v2.path_prior_admissible("42290", "1", frozenset()) is False  # 全关


# --- estimate_event_unified：skiddest 零漂移 + 路径命中 + delay=0 ---

T0 = 1_000_000  # 事件绝对秒


def test_unified_skiddest_default_zero_drift():
    tables = _tables()
    base = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0")
    explicit = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="")
    assert base == explicit  # 不传与传 '' 逐位一致（零漂移契约）


def test_unified_path_hit_delay_zero(monkeypatch):
    # 基线：base=3600 + delay=7200 = 10800；路径命中 → 只取 path p50=120000，delay 不计入
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    eta, used = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="vehicle",
        effective_flag="0", skiddest="13025")
    assert eta == T0 + 120000  # 若误加 delay 会是 T0+127200
    assert used is False


def test_unified_path_hit_eff1_uses_path_not_loop(monkeypatch):
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables(path_rows={("2N54Y-", "13IS065", "16001", "1"): PATH_ROW})
    eta, _ = eta_v2.estimate_event_unified(
        T0, "13IS065", "1", "1", "2N54Y-", "2026-W10", tables, mode="vehicle",
        effective_flag="1", skiddest="16001")
    assert eta == T0 + 120000  # 路径先验替换环分布 7200


def test_unified_path_pass_through_18001_eff0_even_with_table_row(monkeypatch):
    # D1 修复（2026-10-20）：18001 对偶码 eff=0 穿透基线——即使历史误学的 18001 eff=0 表行仍在，
    # 准入闸门必须拒收、输出与 skiddest='' 逐位一致（G1 穿透契约，不依赖表行不存在）。
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables(path_rows={("2N54Y-", "15IS065", "18001", "0"): PATH_ROW})
    with_row = eta_v2.estimate_event_unified(
        T0, "15IS065", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="18001")
    without = eta_v2.estimate_event_unified(
        T0, "15IS065", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="")
    assert with_row == without  # 逐位一致（若误消费 path p50=120000 会是 T0+120000）


def test_unified_path_miss_falls_back_to_baseline(monkeypatch):
    # 13025 准入但表无行 → 落回既有 eff='0' 分支（shift：base=mean 4000 + delay 7200 逐位不变）
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables()  # path_rem 空
    eta, used = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="13025")
    assert eta == T0 + int(round(4000 + 7200))
    assert used is False


def test_unified_path_pass_through_eff0_dual_code(monkeypatch):
    # 17001 eff=0（对偶码主线车）→ 穿透准入拒 → 基线逐位不变（shift：mean 4000 + delay 7200）
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables(path_rows={("2N54Y-", "14IS065", "17001", "1"): PATH_ROW})
    tables["expected_delay"][("14IS065", "2N54Y-")] = DELAY_ROW
    eta, _ = eta_v2.estimate_event_unified(
        T0, "14IS065", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="17001")
    assert eta == T0 + int(round(4000 + 7200))  # 走基线，非路径 120000


def test_unified_path_disabled_env_zero_drift(monkeypatch):
    monkeypatch.delenv("DSS_PATH_PRIOR_ENABLED", raising=False)
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    eta, _ = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="vehicle",
        effective_flag="0", skiddest="13025")
    assert eta == T0 + int(round(3600 + 7200))  # 总开关默认 0 → 基线


def test_unified_path_shift_mode_mean(monkeypatch):
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    tables = _tables(path_rows={("2N54Y-", "22IS340", "13025", "0"): PATH_ROW})
    eta, _ = eta_v2.estimate_event_unified(
        T0, "22IS340", "1", "0", "2N54Y-", "2026-W10", tables, mode="shift",
        effective_flag="0", skiddest="13025")
    assert eta == T0 + 150000  # shift 模式取 mean_sec


# --- 开关纪律 ---

def test_path_prior_enabled_default_off(monkeypatch):
    monkeypatch.delenv("DSS_PATH_PRIOR_ENABLED", raising=False)
    assert eta_v2.path_prior_enabled() is False


def test_path_prior_enabled_strict(monkeypatch):
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
    assert eta_v2.path_prior_enabled() is True
    monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "true")
    with pytest.raises(ValueError):
        eta_v2.path_prior_enabled()


def test_path_prior_domains_default(monkeypatch):
    monkeypatch.delenv("DSS_PATH_PRIOR_DOMAINS", raising=False)
    assert eta_v2.path_prior_domains() == ALL_DOMAINS


def test_path_prior_domains_subset_and_invalid(monkeypatch):
    monkeypatch.setenv("DSS_PATH_PRIOR_DOMAINS", "A")
    assert eta_v2.path_prior_domains() == frozenset({"A"})
    monkeypatch.setenv("DSS_PATH_PRIOR_DOMAINS", "A,C")
    assert eta_v2.path_prior_domains() == frozenset({"A", "C"})
    monkeypatch.setenv("DSS_PATH_PRIOR_DOMAINS", "X")
    with pytest.raises(ValueError):
        eta_v2.path_prior_domains()


# --- load_tables path_rem 键（假游标，无 DB；票2 装载契约） ---

PATH_ROWS = [
    ("2N54Y-", "22IS340", "13025", 0, 120000, 150000, 90000, 180000, 50, 120, 2),
    ("ALL", "22IS340", "13025", 0, 110000, 140000, 80000, 170000, 500, 900, 10),
    ("2N54Y-", "13IS065", "16001", 1, 200000, 290000, 150000, 350000, 800, 1200, 5),
]


class _FakeCursor:
    def __init__(self, dispatch):
        self._dispatch = dispatch
        self._rows = []

    def execute(self, sql, *params):
        self._rows = self._dispatch(sql)

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class _FakeConn:
    def __init__(self, dispatch):
        self._dispatch = dispatch

    def cursor(self):
        return _FakeCursor(self._dispatch)


def _load_tables(path_present: bool):
    import importlib.util
    from pathlib import Path as _P

    root = _P(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "w2_replay_p3_test", root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def dispatch(sql):
        s = " ".join(sql.split())
        if "to_regclass('dss.dim_remaining_time_by_path')" in s:
            return [("dss.dim_remaining_time_by_path",)] if path_present else [(None,)]
        if "FROM dss.dim_remaining_time_by_path" in s:
            return PATH_ROWS
        return []

    return m.load_tables(_FakeConn(dispatch))


def test_load_tables_path_rem_present_str_eff():
    tables = _load_tables(path_present=True)
    assert tables["path_rem"] == {
        ("2N54Y-", "22IS340", "13025", "0"): (120000, 150000, 90000, 180000, 50, 120, 2),
        ("ALL", "22IS340", "13025", "0"): (110000, 140000, 80000, 170000, 500, 900, 10),
        ("2N54Y-", "13IS065", "16001", "1"): (200000, 290000, 150000, 350000, 800, 1200, 5),
    }  # D5：SMALLINT eff → str 键；七元组行形状（秒列在前，n_cars=row[4]）


def test_load_tables_path_rem_missing_empty_dict():
    tables = _load_tables(path_present=False)
    assert tables["path_rem"] == {}  # 缺表 → 空 dict，引擎回退基线 = 零漂移
