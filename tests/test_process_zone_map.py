# -*- coding: utf-8 -*-
"""T1 落位引擎单测（spec docs/30 §6.1/§6.2 数据侧；基线 = qoder 报告 §4.1/§4.2）

覆盖票面用例：小数子线 9 站 / 描述性 note 5 站 / 规划站 fallback / 02IS120 去重 /
RB 站 / 分层 status 优先 / 角色源 62 对钉 README 对称差空。
模块从文件直载（避开 topology/__init__ 的 matplotlib 依赖）。
"""
import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "build_process_zone_map", REPO_ROOT / "topology" / "build_process_zone_map.py")
mod = importlib.util.module_from_spec(_spec)
sys.modules["build_process_zone_map"] = mod
_spec.loader.exec_module(mod)


# README「计算用站角色对照」62 站（ENTRY 3 + EXIT 4 + OVEN 3 + POST_EXIT 5 +
# REWORK 3 + BLACKTOP 10 + SPRAY 2 + UNIVERSAL 37 + 探针新增 4，并集去重后 62）
README_62 = {
    # ENTRY / EXIT / OVEN
    "01IS045", "01IS205", "1L360RB",
    "K1IS135", "K2IS075", "K3IS140", "1J440RB",
    "16IS305", "17IS305", "18IS345",
    # POST_EXIT
    "09IS350", "09IS360", "K3IS230", "K2IS165", "K1IS225",
    # REWORK + BLACKTOP（REWORK 3 ⊂ BLACKTOP 10）
    "13IS065", "14IS065", "15IS065",
    "24IS185", "24IS115", "22IS170", "23IS170", "23IS110", "22IS110",
    "14IS120",
    # SPRAY
    "13IS260", "14IS260",
    # UNIVERSAL 36 IS + 1J440RB（K1IS135/K2IS075/K3IS140/09IS360/K3IS230 已在列）
    "25IS010", "25IS110", "25IS210", "25IS365", "25IS395", "25IS460",
    "32IS010", "32IS230", "32IS408", "33IS005", "33IS025",
    "35IS025", "35IS045", "35IS050",
    "32IS015", "32IS130", "32IS406", "34IS230", "34IS340",
    "35IS075", "35IS080", "41IS315",
    "42IS050", "42IS210", "42IS230", "42IS245", "42IS455",
    "L3ATK11IS01", "L3ATK11IS02", "K3IS055", "K2IS055",
    # 探针字面量 4
    "11IS240", "11IS310", "21IS565", "L3ACC21IS02",
}


@pytest.fixture(scope="module")
def core():
    return mod.load_core_stations()


@pytest.fixture(scope="module")
def stations():
    return mod.load_stations()


@pytest.fixture(scope="module")
def placed(core, stations):
    return mod.place_all(stations, core)


@pytest.fixture(scope="module")
def by_id(placed):
    return {p["station_id"]: p for p in placed}


def test_stage_order_1_to_1(stations):
    """catalog 59 种 stage 与 stage_order 59 键双向 1:1（R1/F1 防死键）。"""
    cat_stages = {s["stage"] for s in stations if not s["is_planned"]}
    assert cat_stages == set(mod.STAGE_ORDER), (
        f"死键={cat_stages - set(mod.STAGE_ORDER)} 孤儿={set(mod.STAGE_ORDER) - cat_stages}")


def test_unique_count_231(stations):
    assert len(stations) == 231
    assert len({s["station_id"] for s in stations}) == 231


def test_layer_counts(placed):
    l = {}
    for p in placed:
        l[p["layer"]] = l.get(p["layer"], 0) + 1
    l1 = l.get("L1", 0) + l.get("L1+L2", 0)
    l2 = l.get("L2", 0) + l.get("L1+L2", 0)
    assert (l1, l2, l.get("L3", 0), l.get("L4", 0)) == (117, 62, 71, 14)


def test_core_62_symmetric_diff_empty(core):
    """角色源并集 = 62，与 README 62 站表对称差空（R6/F6）。"""
    assert len(core) == 62
    assert set(core) == README_62, f"对称差={set(core) ^ README_62}"


@pytest.mark.parametrize("sid,want_lane", [
    ("22IS170", 1), ("22IS120", 1), ("23IS110", 2), ("23IS005", 2),
    ("24IS115", 3), ("24IS060", 3), ("24IS185", 3), ("24IS130", 3), ("23IS060", 2),
])
def test_decimal_subline_nine_stations(by_id, sid, want_lane):
    """「报交N.M线」小数子线取整数位（F5：裸正则会把 22IS170 误读成 2线、把 23IS110 的 2.1 读成 1线）。"""
    p = by_id[sid]
    assert p["lane"] == want_lane, f"{sid}: note={p['note'][:60]}"
    # 0 冲突性质：note 规则整数位 == stage 尾缀（qoder F5 方案 A 实测 0 冲突）
    import re as _re
    m = _re.search(r"([123])线$", p["stage"])
    assert m and int(m.group(1)) == want_lane, f"{sid} note/stage 冲突: stage={p['stage']}"


@pytest.mark.parametrize("sid", ["07IS100", "08IS010", "11IS345", "25IS025", "25IS125"])
def test_descriptive_note_not_misrouted(by_id, sid):
    """描述性 note 含「3线」但非本站线号（agy 核实为低频侧支）——不得被 note 规则误拉。"""
    p = by_id[sid]
    assert p["lane_rule"] != "note" or p["lane"] != 3 or "3线" not in p["note"], \
        f"{sid} 被 note 规则误拉: note={p['note'][:60]}"
    # 最终落位与 qoder §4.2 车道分布表一致（块级计数断言在 test_lane_table）


def test_planned_station_fallback_chain(by_id):
    """规划站 fallback 链（R8/F8）：stage 死键 → section → 显式 override。"""
    assert by_id["35IS425"]["block"] == 9 and by_id["35IS425"]["stage"] not in mod.STAGE_ORDER
    assert by_id["04IS410"]["block"] == 1 and by_id["04IS410"]["lane"] == 1
    assert by_id["05IS230"]["block"] == 1 and by_id["05IS230"]["lane"] == 2


def test_02is120_dedup(by_id):
    """02IS120 双源去重：catalog 为准，L4 空心、块1、线1（R3/F3/D2）。"""
    p = by_id["02IS120"]
    assert (p["layer"], p["block"], p["lane"], p["source"]) == ("L4", 1, 1, "catalog")
    assert p["status"] == "REGISTERED_NO_FLOW"


def test_rb_stations_core(by_id):
    assert by_id["1J440RB"]["layer"] in ("L1+L2", "L2")
    assert by_id["1L360RB"]["layer"] in ("L1+L2", "L2")


def test_layer_status_priority(by_id):
    """规划站 note 含[探测点] 仍归 L4（R9/F9：status 先于 note 判定）。"""
    for sid in ("04IS410", "05IS230"):
        p = by_id[sid]
        assert "[探测点]" in p["note"] and p["layer"] == "L4", f"{sid} 误标 L1"


def test_exit_gates_lane(by_id):
    """3 法定下线口获得线号落位（F5 方案 A 收益）。"""
    assert by_id["K1IS135"]["lane"] == 1
    assert by_id["K2IS075"]["lane"] == 2
    assert by_id["K3IS140"]["lane"] == 3


def test_lane_table_baseline(placed):
    """11 块 × 3 车道分布表全对钉 qoder §4.2（catalog 222，方案 A）。"""
    cat = [p for p in placed if not p["is_planned"]]
    for bid, (a, b, c, g) in mod.BASELINE_LANE_TABLE.items():
        actual = tuple(
            sum(1 for p in cat if p["block"] == bid and (p["lane"] == n if n else p["lane"] is None))
            for n in (1, 2, 3, None))
        assert actual == (a, b, c, g), f"块{bid}: {actual} != {(a, b, c, g)}"


def test_selfcheck_passes():
    out = mod.selfcheck()
    assert "T1 自检全 PASS" in out
    assert "[CHECK]" not in out or "基线" in out  # CHECK 行仅为展示，断言在 selfcheck 内


# ---------------- T2 ----------------

def test_cross_block_31_pairs(stations):
    """links × catalog join 全 31 对跨块边聚合对钉 qoder §4.3（R1：json 节点 stage 禁用）。"""
    traf = mod.aggregate_traffic(stations)
    assert set(traf["cross_block"]) == set(mod.BASELINE_CROSS_BLOCK)
    for pair, want in mod.BASELINE_CROSS_BLOCK.items():
        assert traf["cross_block"][pair]["cars"] == want, f"{pair}: {traf['cross_block'][pair]['cars']} != {want}"
    assert (4, 5) not in traf["cross_block"] and (7, 8) not in traf["cross_block"]  # 零流量不建边


def test_main_flow_15_pairs(stations):
    traf = mod.aggregate_traffic(stations)
    main_flow = {p for p, c in traf["cross_block"].items() if p[0] < p[1] and c["cars"] >= mod.MAIN_FLOW_THRESHOLD}
    assert main_flow == mod.BASELINE_MAIN_FLOW
    assert traf["cross_block"][(6, 9)]["cars"] == 132931  # 最大主流


def test_reverse_edges_all_classified(stations):
    """55 条反向边全量分类 0 未分类（F7：烘房出口/雪橇回送不得误判为真返修）。"""
    traf = mod.aggregate_traffic(stations)
    reverse = [e for e in traf["edges"] if e["src_block"] != e["tgt_block"] and e["tgt_block"] < e["src_block"]]
    for e in reverse:
        assert e["category"] in ("烘房出口", "雪橇回送", "GAD工艺环", "真返修"), \
            f"未分类反向边: {e['source']}→{e['target']}"
    # 两大误判源不得进「真返修」
    oven = [e for e in reverse if e["target"] in mod.OVEN_OUT]
    skid = [e for e in reverse if e["src_block"] == 2]
    assert all(e["category"] == "烘房出口" for e in oven) and oven
    assert all(e["category"] == "雪橇回送" for e in skid) and skid
    assert sum(e["car_count"] for e in oven) == 124507
    assert sum(e["car_count"] for e in skid) == 135897


def test_gad_whitelist_not_rework(stations):
    """GAD 工艺环白名单（D4）：L3AGA*/L3AUB* 与 09IS005→09IS055/09IS100→09IS175 不入真返修。"""
    traf = mod.aggregate_traffic(stations)
    for e in traf["edges"]:
        if e["category"] == "真返修":
            assert not (e["source"].startswith(mod.GAD_STATION_PREFIXES)
                        or e["target"].startswith(mod.GAD_STATION_PREFIXES))
            assert (e["source"], e["target"]) not in mod.GAD_EXPLICIT_EDGES


def test_in_block_loop_five_edges(stations):
    traf = mod.aggregate_traffic(stations)
    loop = {(e["source"], e["target"]): e["car_count"] for e in traf["edges"]
            if (e["source"], e["target"]) in mod.IN_BLOCK_LOOP_EDGES}
    assert loop == {("14IS330", "14IS260"): 25677, ("13IS330", "13IS260"): 1460, ("15IS330", "15IS260"): 3082,
                    ("22IS625", "21IS580"): 14038, ("21IS580", "22IS625"): 8549}
    assert sum(loop.values()) == 52806


def test_boundary_seven_stations(stations):
    by_id = {s["station_id"]: s for s in stations}
    for sid in mod.BOUNDARY_MAIN_SHOP_GATEWAYS:
        assert mod.STAGE_ORDER[by_id[sid]["stage"]] == 9
    for sid in mod.BOUNDARY_CORRIDOR:
        assert mod.STAGE_ORDER[by_id[sid]["stage"]] == 10


def test_selfcheck_t2_passes(stations):
    out = mod.selfcheck_t2(stations)
    assert "T2 自检全 PASS" in out


# ---------------- T3/T4 ----------------

def test_t3_id_wall_146(placed):
    id_st = [p for p in placed if p["layer"] in ("L1", "L2", "L1+L2")]
    assert len(id_st) == 146 and len({p["station_id"] for p in id_st}) == 146


def test_t3_selfcheck(placed):
    assert "T3 自检全 PASS" in mod.selfcheck_t3(placed)


def test_t4_csv_231_rows(placed, tmp_path):
    out = mod.write_legend_csv(placed, tmp_path / "leg.csv")
    lines = out.read_text(encoding="utf-8-sig").splitlines()
    assert len(lines) == 232  # 表头 + 231 行
    assert lines[0].split(",") == mod.CSV_COLUMNS
    assert len({l.split(",")[0] for l in lines[1:]}) == 231  # station_id 零重标


def test_t4_multirole_semicolon(placed, tmp_path):
    """R11：多角色站类型列 ; 连接全角色（如 13IS065 = REWORK;BLACKTOP_ONLINE）。"""
    out = mod.write_legend_csv(placed, tmp_path / "leg.csv")
    text = out.read_text(encoding="utf-8-sig")
    row = next(l for l in text.splitlines()[1:] if l.startswith("13IS065,"))
    tcol = row.split(",")[4]
    assert "REWORK" in tcol and "BLACKTOP_ONLINE" in tcol and ";" in tcol


def test_t4_determinism(placed):
    out = mod.selfcheck_t4(placed)
    assert "T4 自检全 PASS" in out
