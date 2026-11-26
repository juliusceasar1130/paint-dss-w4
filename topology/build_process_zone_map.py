# -*- coding: utf-8 -*-
"""工艺区探测点与读写站可视化地图 —— T1 落位引擎（数据层，不渲染）

spec: docs/30-工艺区探测点与读写站可视化地图-spec.md（v2，2026-11-15）
验收基线: output/工艺区探测点地图-立项与阶段设计_qoder_20261115.md §4.1/§4.2

红线（spec §5）：只读 topology/*.json，不连 DB，不写既有文件。
确定性（R12）：无随机、显式 sorted 迭代。

T1 范围：块映射 / 线号规则 A / 分层（status 优先）/ 02IS120 去重 /
         MAP_CORE_STATIONS 代码常量 AST 提取（R6）/ 自检报告。
T2 将接流量聚合与三单体边界模块；T3 渲染层。
"""
from __future__ import annotations

import ast
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = REPO_ROOT / "topology" / "stations_catalog.json"
DRAWING_ONLY_PATH = REPO_ROOT / "topology" / "drawing_only_stations.json"
TOPOLOGY_JSON_PATH = REPO_ROOT / "topology" / "shop_topology.json"

# ---------------------------------------------------------------------------
# 块映射：59 种细分 stage -> 11 块（stage_order 0-10）
# 与 build_shop_topology_graph.py 的 stage_order 1:1（自检断言 0 死键 0 遗漏）
# ---------------------------------------------------------------------------
STAGE_ORDER: dict[str, int] = {
    # 0. 预处理与车身上线
    "车身上线": 0, "预处理": 0, "工位交接": 0, "预处理线1": 0, "预处理线2": 0,
    # 1. 电泳工艺
    "电泳线1": 1, "电泳线2": 1, "电泳烘房线1": 1, "电泳烘房线2": 1,
    "电泳缓存线1": 1, "电泳缓存线2": 1, "电泳检查": 1,
    # 2. 雪橇转运
    "雪橇转运": 2, "雪橇缓存": 2,
    # 3. 粗密封与PVC
    "粗密封": 3, "PVC转运": 3, "PVC1线": 3, "PVC2线": 3, "PVC3线": 3,
    # 4. UBS与底盘
    "UBS": 4, "UBS准备": 4, "UBS喷涂": 4, "UBS审计1线": 4, "UBS审计2线": 4,
    "UBS审计3线": 4, "PVC烘房": 4, "PVC缓存1线": 4, "PVC缓存2线": 4,
    # 5. 细密封与准备
    "细密封": 5, "大返准备1线": 5, "大返准备2线": 5, "大返准备3线": 5,
    # 6. 色漆喷涂与打磨（含分色线 / 14米层枢纽）
    "打磨1线": 6, "打磨2线": 6, "打磨3线": 6, "面漆缓存": 6,
    "面漆1线": 6, "面漆2线": 6, "面漆3线": 6,
    "面漆分色线1线": 6, "面漆分色线2线": 6, "面漆分色线3线": 6,
    "14米层枢纽2线": 6, "14米层枢纽3线": 6,
    # 7. 面漆烘房与检查
    "面漆烘房1线": 7, "面漆烘房2线": 7, "面漆烘房3线": 7,
    # 8. 双色漆与修补
    "点修补1线": 8, "点修补2线": 8, "点修补3线": 8, "面漆储存线3线": 8, "bypass黑顶": 8,
    # 9. 报交与出站
    "报交1线": 9, "报交2线": 9, "报交3线": 9, "报交下线": 9, "Audit/HRK": 9,
    # 10. 空腔注蜡与出厂
    "空腔注蜡": 10, "出站延续": 10,
}

BLOCK_NAMES = [
    "预处理与车身上线", "电泳", "雪橇转运", "粗密封与PVC", "UBS与底盘",
    "细密封与准备", "色漆喷涂与打磨", "面漆烘房与检查", "双色漆与修补",
    "报交与出站", "空腔注蜡与出厂",
]

# 规划站 stage 死键的显式 override（spec R8/F8：fallback 链末端）
DRAWING_ONLY_BLOCK_OVERRIDE = {"35IS425": "Audit/HRK"}  # HRK旁路1，stage/section 双死键

# ---------------------------------------------------------------------------
# 角色组：代码常量为权威（spec §2 R6/F6）——运行时 AST 提取，不手抄 README
# ---------------------------------------------------------------------------
_CONSTANT_SOURCES = [
    # (相对仓库根路径, 常量名, 角色标签)
    ("spike_w2/eta_v2.py", "UNIVERSAL_EXIT_STATIONS", "UNIVERSAL_EXIT"),
    ("spike_w2/eta_v2.py", "BLACKTOP_ONLINE_WHITELIST", "BLACKTOP_ONLINE"),
    ("spike_w2/eta_v2.py", "SPRAY_QUEUE_BLACKLIST", "SPRAY_QUEUE"),
    ("spike_w2/eta_v2.py", "OVEN_OUT_STATIONS", "OVEN_OUT"),
    ("spike_w2/eta_v2.py", "LOOP_EXIT_GATEWAYS", "LOOP_EXIT"),
    ("spike_w3/common.py", "POST_EXIT_STATIONS", "POST_EXIT"),
    ("spike_w1/common.py", "ENTRY_STATIONS", "ENTRY"),
    ("spike_w1/common.py", "EXIT_STATIONS", "EXIT"),
    ("spike_w1/01_learn_takt.py", "REWORK_CLUSTER", "REWORK"),
]

# 单点探针字面量（README.md「计算用站角色对照」单点探针行，无代码常量载体，
# 在此定义并注明来源脚本；qoder F6 实测 4 站为纯字面量新增）
PROBE_LITERALS = {
    "11IS240": "W2 11IS A/B 并行线 rel_diff 检查",
    "11IS310": "W2 11IS A/B 并行线 rel_diff 检查",
    "21IS565": "W2-S3 补偿豁免集必含 (2N54Y-)",
    "L3ACC21IS02": "W1 调试脚本",
}


def _extract_str_literals(node) -> set[str]:
    """从 set/frozenset/list/tuple 字面量节点提取全部 str 元素（frozenset 是 Call 节点，解包）。"""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
            and node.func.id == "frozenset" and node.args:
        node = node.args[0]
    if isinstance(node, (ast.Set, ast.List, ast.Tuple)):
        return {e.value for e in node.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)}
    return set()


def load_core_stations() -> dict[str, list[str]]:
    """AST 提取角色常量并集 -> {station_id: [角色标签...]}（多角色保留全部）。"""
    stations: dict[str, list[str]] = {}
    for rel, const_name, role in _CONSTANT_SOURCES:
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        found = False
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign) and node.target is not None:
                targets = [node.target]
            if any(isinstance(t, ast.Name) and t.id == const_name for t in targets):
                for sid in sorted(_extract_str_literals(node.value)):
                    stations.setdefault(sid, [])
                    if role not in stations[sid]:
                        stations[sid].append(role)
                found = True
        if not found:
            raise RuntimeError(f"常量 {const_name} 未在 {rel} 找到（角色源漂移，spec R6 违规）")
    for sid in PROBE_LITERALS:
        stations.setdefault(sid, []).append("PROBE")
    return stations


# ---------------------------------------------------------------------------
# 线号规则（spec §3.2 方案 A / R5/F5）
# ---------------------------------------------------------------------------
_NOTE_PREFIXES = ("[探测点]", "[过程站")
_NOTE_LANE_RE = re.compile(r"([123])(?:\.\d+)?线")
_STAGE_LANE_TAIL_RE = re.compile(r"([123])线$")
_STAGE_LANE_SUFFIX_RE = re.compile(r"线([123])$")


def lane_of(note: str, stage: str, is_planned: bool = False, section: str | None = None) -> tuple[int | None, str]:
    """返回 (线号 1/2/3 或 None=通用区, 命中规则 'note'/'stage'/'section'/'generic')。"""
    if not is_planned:
        # ① note 结构化正则（须前缀 + 小数子线取整数位）
        if note and note.startswith(_NOTE_PREFIXES) and (m := _NOTE_LANE_RE.search(note)):
            return int(m.group(1)), "note"
        # ② stage 尾缀
        if (m := _STAGE_LANE_TAIL_RE.search(stage)) or (m := _STAGE_LANE_SUFFIX_RE.search(stage)):
            return int(m.group(1)), "stage"
        return None, "generic"
    # 规划站：section 尾缀（F8 fallback 链的线号来源）
    sec = section or ""
    if (m := _STAGE_LANE_TAIL_RE.search(sec)) or (m := _STAGE_LANE_SUFFIX_RE.search(sec)):
        return int(m.group(1)), "section"
    return None, "generic"


def block_of(stage: str, is_planned: bool = False, section: str | None = None,
             station_id: str = "") -> int:
    """块映射：catalog 站 = stage -> stage_order；规划站走 fallback 链（R8/F8）。"""
    if not is_planned:
        if stage not in STAGE_ORDER:
            raise KeyError(f"catalog 站 stage 不在 stage_order（死键，spec R1 违规）: {stage!r}")
        return STAGE_ORDER[stage]
    for candidate in (stage, section or ""):
        if candidate in STAGE_ORDER:
            return STAGE_ORDER[candidate]
    if station_id in DRAWING_ONLY_BLOCK_OVERRIDE:
        return STAGE_ORDER[DRAWING_ONLY_BLOCK_OVERRIDE[station_id]]
    raise KeyError(f"规划站块映射 fallback 链断裂: {station_id} stage={stage!r} section={section!r}")


# ---------------------------------------------------------------------------
# 分层（spec §3.3 / R9/F9：status 优先）
# ---------------------------------------------------------------------------
def classify(status: str, note: str, is_core: bool) -> str:
    """L1/L2/L1+L2/L3/L4。非 MATCHED 一律 L4（先于 note/角色判定）。"""
    if status != "MATCHED":
        return "L4"
    probe = "[探测点]" in (note or "")
    if probe and is_core:
        return "L1+L2"
    if probe:
        return "L1"
    if is_core:
        return "L2"
    return "L3"


# ---------------------------------------------------------------------------
# 加载与落位
# ---------------------------------------------------------------------------
def load_stations() -> list[dict]:
    """catalog 222 + drawing_only 10，02IS120 去重（catalog 为准，R3/F3）-> 231 唯一站。"""
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    entries = catalog if isinstance(catalog, list) else list(catalog.values())
    assert len(entries) == 222, f"catalog 条目数漂移: {len(entries)} != 222（自检基线失效，须重算）"
    stations = [
        {
            "station_id": e["station_id"],
            "stage": e["stage"],
            "status": e["status"],
            "note": e.get("note", "") or "",
            "name": e.get("name", "") or "",
            "plc": e.get("plc", "") or "",
            "is_planned": False,
            "source": "catalog",
        }
        for e in entries
    ]
    drawing_only = json.loads(DRAWING_ONLY_PATH.read_text(encoding="utf-8"))
    d_entries = drawing_only if isinstance(drawing_only, list) else list(drawing_only.values())
    assert len(d_entries) == 10, f"drawing_only 条目数漂移: {len(d_entries)} != 10"
    catalog_ids = {s["station_id"] for s in stations}
    dup = catalog_ids & {e["station_id"] for e in d_entries}
    assert dup == {"02IS120"}, f"双源重复集合漂移: {dup}（基线 = 02IS120 唯一重复）"
    for e in d_entries:
        if e["station_id"] in catalog_ids:
            continue  # 02IS120 去重：catalog 记录为准
        stations.append({
            "station_id": e["station_id"],
            "stage": e.get("stage", ""),
            "status": e.get("status", "DRAWING_ONLY_NOT_IN_PG"),
            "note": e.get("note", "") or "",
            "name": e.get("name", "") or "",
            "plc": e.get("plc", "") or "",
            "section": e.get("section", "") or "",
            "is_planned": True,
            "source": "drawing_only",
        })
    assert len(stations) == 231, f"全图唯一站数漂移: {len(stations)} != 231"
    return stations


def place_all(stations: list[dict], core: dict[str, list[str]]) -> list[dict]:
    """每站落位：块 + 车道/通用区 + 层级。返回按 (块, 车道, station_id) 排序的落位表。"""
    placed = []
    for s in stations:
        section = s.get("section", "")
        bid = block_of(s["stage"], s["is_planned"], section, s["station_id"])
        lane, lane_rule = lane_of(s["note"], s["stage"], s["is_planned"], section)
        layer = classify(s["status"], s["note"], s["station_id"] in core)
        placed.append({**s, "block": bid, "block_name": BLOCK_NAMES[bid],
                       "lane": lane, "lane_rule": lane_rule, "layer": layer,
                       "roles": sorted(core.get(s["station_id"], []))})
    placed.sort(key=lambda p: (p["block"], p["lane"] if p["lane"] is not None else 99, p["station_id"]))
    return placed


# ---------------------------------------------------------------------------
# 自检（对钉 qoder 报告 §4.1/§4.2 基线）
# ---------------------------------------------------------------------------
BASELINE_BLOCK_COUNTS = {0: 12, 1: 20, 2: 14, 3: 23, 4: 20, 5: 6, 6: 39, 7: 5, 8: 28, 9: 20, 10: 35}  # catalog 222
BASELINE_FULL_BLOCK_COUNTS = {0: 12, 1: 22, 2: 20, 3: 23, 4: 20, 5: 6, 6: 39, 7: 5, 8: 28, 9: 21, 10: 35}  # 全图 231
BASELINE_LANE_TABLE = {  # (块): (lane1, lane2, lane3, 通用) —— catalog 222，方案 A
    0: (4, 4, 0, 4), 1: (9, 8, 0, 3), 2: (0, 0, 0, 14), 3: (6, 6, 6, 5),
    4: (5, 6, 2, 7), 5: (1, 1, 1, 3), 6: (12, 13, 12, 2), 7: (2, 2, 1, 0),
    8: (6, 4, 8, 10), 9: (6, 6, 5, 3), 10: (3, 4, 5, 23),
}


def selfcheck() -> str:
    stations = load_stations()
    core = load_core_stations()
    placed = place_all(stations, core)
    lines = ["=== T1 落位自检（对钉 qoder §4.1/§4.2 基线）==="]

    # 1) stage_order 与 catalog stage 1:1（R1/F1）
    cat_stages = {s["stage"] for s in placed if not s["is_planned"]}
    dead = cat_stages - set(STAGE_ORDER)
    orphan = set(STAGE_ORDER) - cat_stages
    assert not dead and not orphan, f"stage 1:1 断裂: 死键={dead} 孤儿={orphan}"
    lines.append(f"[PASS] stage 1:1（catalog {len(cat_stages)} 种 = stage_order 59 键，0 死键 0 孤儿）")

    # 2) 站数与层级（§4.1）
    cat = [p for p in placed if not p["is_planned"]]
    l_counts = {}
    for p in placed:
        l_counts[p["layer"]] = l_counts.get(p["layer"], 0) + 1
    l1 = sum(v for k, v in l_counts.items() if k in ("L1", "L1+L2"))
    l2 = sum(v for k, v in l_counts.items() if k in ("L2", "L1+L2"))
    l3 = l_counts.get("L3", 0)
    l4 = l_counts.get("L4", 0)
    lines.append(f"[CHECK] 全图 {len(placed)} 站（基线 231）: "
                 f"L1={l1}(基线117) L2={l2}(基线62) L3={l3}(基线71) L4={l4}(基线14)")
    assert len(placed) == 231 and l1 == 117 and l2 == 62 and l3 == 71 and l4 == 14, "层级计数偏离基线"

    # 3) 块计数（§4.2）
    bcat = {}
    for p in cat:
        bcat[p["block"]] = bcat.get(p["block"], 0) + 1
    bfull = {}
    for p in placed:
        bfull[p["block"]] = bfull.get(p["block"], 0) + 1
    assert bcat == BASELINE_BLOCK_COUNTS, f"catalog 块计数偏离: {bcat}"
    assert bfull == BASELINE_FULL_BLOCK_COUNTS, f"全图块计数偏离: {bfull}"
    lines.append(f"[PASS] 块计数 catalog {sum(bcat.values())} 站 + 全图 {sum(bfull.values())} 站（基线 12/20/14/23/20/6/39/5/28/20/35 及规划站 +2/+6/+1）")

    # 4) 车道分布表（§4.2 方案 A，catalog 222）
    for bid, (a, b, c, g) in BASELINE_LANE_TABLE.items():
        actual = (
            sum(1 for p in cat if p["block"] == bid and p["lane"] == 1),
            sum(1 for p in cat if p["block"] == bid and p["lane"] == 2),
            sum(1 for p in cat if p["block"] == bid and p["lane"] == 3),
            sum(1 for p in cat if p["block"] == bid and p["lane"] is None),
        )
        assert actual == (a, b, c, g), f"块{bid} 车道分布偏离基线: {actual} != {(a, b, c, g)}"
    rule_hits = {"note": 0, "stage": 0, "generic": 0}
    for p in cat:
        rule_hits[p["lane_rule"]] += 1
    assert rule_hits == {"note": 112, "stage": 36, "generic": 74}, f"线号规则命中偏离: {rule_hits}"
    lines.append(f"[PASS] 11 块 × 3 车道分布表全对钉 + 线号规则命中 note=112/stage=36/通用=74")

    # 5) 角色源 62 对钉（R6/F6）
    assert len(core) == 62, f"MAP_CORE_STATIONS 并集漂移: {len(core)} != 62"
    lines.append(f"[PASS] 角色源并集 62 站（AST 提取，0 手抄）")

    # 6) 关键站断言（F5 小数子线 / 3 法定下线口 / 去重 / RB）
    by_id = {p["station_id"]: p for p in placed}
    for sid, want_lane in [("22IS170", 1), ("22IS120", 1), ("23IS110", 2), ("23IS005", 2),
                           ("24IS115", 3), ("24IS060", 3), ("K1IS135", 1), ("K2IS075", 2),
                           ("K3IS140", 3), ("25IS010", 1)]:
        got = by_id[sid]["lane"]
        assert got == want_lane, f"{sid} 车道偏离: {got} != {want_lane}"
    p120 = by_id["02IS120"]
    assert p120["layer"] == "L4" and p120["block"] == 1 and p120["lane"] == 1 and p120["source"] == "catalog"
    assert by_id["1J440RB"]["layer"] in ("L1+L2", "L2") and by_id["1L360RB"]["layer"] in ("L1+L2", "L2")
    lines.append("[PASS] 关键站断言（小数子线/法定下线口线号/02IS120 去重 L4 块1 线1/RB 核心）")

    lines.append("=== T1 自检全 PASS ===")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# T2 流量聚合与三单体边界（spec §3.4 / R1/R2/R7；基线 = qoder 报告 §4.3/§4.4/§4.5）
# ---------------------------------------------------------------------------

# 回流五类判据（用户 D4 拍板；白名单固化于本脚本，不手抄文档）
OVEN_OUT = {"16IS305", "17IS305", "18IS345"}  # = eta_v2.OVEN_OUT_STATIONS（与 T1 角色源同源）
GAD_STATION_PREFIXES = ("L3AGA", "L3AUB")  # GAD 内表面 / UBS 二层工艺穿越站
GAD_EXPLICIT_EDGES = {("09IS005", "09IS055"), ("09IS100", "09IS175")}  # GAD 主流工序穿越 stage 块序
IN_BLOCK_LOOP_EDGES = [  # 块 6 内部环（分色线→面漆 + 14米层枢纽中转），显式清单
    ("14IS330", "14IS260"), ("13IS330", "13IS260"), ("15IS330", "15IS260"),
    ("22IS625", "21IS580"), ("21IS580", "22IS625"),
]

# 三单体边界锚点（§4.5 七站，catalog stage 实测已验）
BOUNDARY_MAIN_SHOP_GATEWAYS = ("25IS010", "25IS110", "25IS210")  # 主车间 | 架空连廊
BOUNDARY_CORRIDOR = ("32IS015", "32IS010", "32IS130", "32IS230")  # 连廊进出（块10内子结构）

MAIN_FLOW_THRESHOLD = 5000  # 主流箭头阈值（用户 D1 拍板）

# qoder §4.3 全 31 对跨块边基线（a块, b块): 聚合 car_count
BASELINE_CROSS_BLOCK = {
    (0, 1): 108597, (0, 2): 116, (1, 2): 244275, (1, 3): 108732,
    (2, 0): 125, (2, 1): 135772, (2, 3): 108623, (3, 1): 28743,
    (3, 4): 217435, (3, 5): 108377, (4, 1): 79989, (4, 3): 28841,
    (4, 6): 116207, (4, 8): 278, (5, 3): 108372, (5, 6): 11384,
    (6, 4): 7426, (6, 7): 124467, (6, 8): 24091, (6, 9): 132931, (6, 10): 77095,
    (7, 6): 124507, (8, 4): 278, (8, 5): 11412, (8, 6): 23929,
    (8, 9): 27658, (8, 10): 18445, (9, 6): 100365, (9, 8): 38981,
    (9, 10): 31329, (10, 8): 18461,
}
BASELINE_MAIN_FLOW = {  # ★15 对 = 前向且 >= 5,000
    (0, 1), (1, 2), (1, 3), (2, 3), (3, 4), (3, 5), (4, 6), (5, 6),
    (6, 7), (6, 8), (6, 9), (6, 10), (8, 9), (8, 10), (9, 10),
}
# qoder §4.4 回流类合计基线
BASELINE_CATEGORY_TOTALS = {"烘房出口": 124507, "雪橇回送": 135897, "块内环": 52806}


def load_links() -> list[dict]:
    d = json.loads(TOPOLOGY_JSON_PATH.read_text(encoding="utf-8"))
    links = d["links"]
    assert len(links) == 383, f"links 数漂移: {len(links)} != 383"
    for l in links:
        assert set(l) == {"source", "target", "car_count", "duration_median", "duration_p90"}, \
            f"links 字段名漂移（spec R10/F10）: {set(l)}"
    return links


def classify_edge(src_id: str, tgt_id: str, src_block: int, tgt_block: int) -> str:
    """回流五类分流（spec R7/D4）。P2-6：分类域限定反向边+块内环；前向跨块边一律「前向」，
    前向腿（GAD 白名单/雪橇）不再打回流类别，仅作块内着色语义。"""
    if (src_id, tgt_id) in IN_BLOCK_LOOP_EDGES:  # (e) 块内环（先于其它判定，防误入真返修）
        return "块内环"
    if tgt_block < src_block:                    # 以下仅反向边参与回流分类
        if tgt_id in OVEN_OUT:                   # (a) 烘房出口
            return "烘房出口"
        if src_block == 2:                       # (b) 雪橇回送
            return "雪橇回送"
        if (src_id, tgt_id) in GAD_EXPLICIT_EDGES \
                or src_id.startswith(GAD_STATION_PREFIXES) or tgt_id.startswith(GAD_STATION_PREFIXES):
            return "GAD工艺环"                    # (c) GAD/转换工艺环白名单
        return "真返修"                          # (d) 其余反向边 = 真返修/修补
    return "前向"                                 # 非反向边（主流/普通前向）


def aggregate_traffic(stations: list[dict]) -> dict:
    """links × catalog join（R1：块号由 station_id→catalog→stage→stage_order，json 节点 stage 禁用）。"""
    stage_of = {s["station_id"]: s["stage"] for s in stations if not s["is_planned"]}
    links = load_links()
    cross: dict[tuple[int, int], dict] = {}
    edges = []
    orphan = 0
    for l in links:
        s_id, t_id = l["source"], l["target"]
        if s_id not in stage_of or t_id not in stage_of:
            orphan += 1
            continue
        sb, tb = STAGE_ORDER[stage_of[s_id]], STAGE_ORDER[stage_of[t_id]]
        edges.append({"source": s_id, "target": t_id, "car_count": l["car_count"],
                      "src_block": sb, "tgt_block": tb,
                      "category": classify_edge(s_id, t_id, sb, tb)})
        if sb != tb:
            agg = cross.setdefault((sb, tb), {"cars": 0, "edge_count": 0})
            agg["cars"] += l["car_count"]
            agg["edge_count"] += 1
    return {"cross_block": cross, "edges": edges, "orphan_links": orphan}


def write_selfcheck_artifact(traf: dict, out_path: str | Path) -> Path:
    """P1-2/§6.3：全量分类清单自检产物（383 边逐边 + 31 对聚合 + 55 反向 + 5 环边）。
    确定性（R12）：sorted 迭代、固定字段序、无时间戳。"""
    import json
    edges = [
        {"source": e["source"], "target": e["target"], "car_count": e["car_count"],
         "src_block": e["src_block"], "tgt_block": e["tgt_block"], "category": e["category"],
         "direction": "块内" if e["src_block"] == e["tgt_block"] else ("前向" if e["tgt_block"] > e["src_block"] else "反向")}
        for e in sorted(traf["edges"], key=lambda q: (q["source"], q["target"]))
    ]
    reverse = [e for e in traf["edges"] if e["src_block"] != e["tgt_block"] and e["tgt_block"] < e["src_block"]]
    data = {
        "edges_total": len(edges),
        "edges": edges,
        "cross_block_aggregate": {f"{a}→{b}": c["cars"] for (a, b), c in sorted(traf["cross_block"].items())},
        "reverse_edges": [{"source": e["source"], "target": e["target"],
                           "car_count": e["car_count"], "category": e["category"]}
                          for e in sorted(reverse, key=lambda q: (q["source"], q["target"]))],
        "in_block_loop_edges": [{"source": e["source"], "target": e["target"], "car_count": e["car_count"]}
                                for e in sorted((e for e in traf["edges"] if (e["source"], e["target"]) in IN_BLOCK_LOOP_EDGES),
                                                key=lambda q: (q["source"], q["target"]))],
    }
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return out


def selfcheck_t2(stations: list[dict], date_tag: str | None = None, artifact_path: str | Path | None = None) -> str:
    lines = ["=== T2 流量自检（对钉 qoder §4.3/§4.4/§4.5 基线）==="]
    traf = aggregate_traffic(stations)
    cross = traf["cross_block"]

    # 1) 全 31 对跨块边聚合对钉
    assert set(cross) == set(BASELINE_CROSS_BLOCK), \
        f"跨块边集合漂移: 多出={set(cross) - set(BASELINE_CROSS_BLOCK)} 缺失={set(BASELINE_CROSS_BLOCK) - set(cross)}"
    for pair, want in sorted(BASELINE_CROSS_BLOCK.items()):
        got = cross[pair]["cars"]
        assert got == want, f"{pair[0]}→{pair[1]} 聚合偏离: {got} != {want}"
    lines.append(f"[PASS] 全 31 对跨块边聚合 car_count 全对钉（同块边 {sum(1 for e in traf['edges'] if e['src_block'] == e['tgt_block'])} 条不入箭头，孤儿边 {traf['orphan_links']} 条）")
    for (a, b), c in sorted(cross.items()):  # P2-12：成功路径打印逐对表
        lines.append(f"  {a}→{b}: {c['cars']:,}")

    # 2) 主流 15 对（前向且 >= 5,000）
    main_flow = {p for p, c in cross.items() if p[0] < p[1] and c["cars"] >= MAIN_FLOW_THRESHOLD}
    assert main_flow == BASELINE_MAIN_FLOW, f"主流集漂移: 多出={main_flow - BASELINE_MAIN_FLOW} 缺失={BASELINE_MAIN_FLOW - main_flow}"
    lines.append("[PASS] 主流箭头集 = 15 对（阈值 5,000；4→5 与 7→8 无流量不在表中）")

    # 3) 回流五类全量分类（反向边 + 块内环 0 未分类）
    cat_total = {}
    for e in traf["edges"]:
        if e["src_block"] != e["tgt_block"]:
            if e["tgt_block"] < e["src_block"]:
                cat_total[e["category"]] = cat_total.get(e["category"], 0) + e["car_count"]
        else:
            if e["category"] == "块内环":
                cat_total[e["category"]] = cat_total.get(e["category"], 0) + e["car_count"]
    for cat, want in BASELINE_CATEGORY_TOTALS.items():
        got = cat_total.get(cat, 0)
        assert got == want, f"类别 {cat} 合计偏离: {got} != {want}"
    reverse_edges = [e for e in traf["edges"] if e["src_block"] != e["tgt_block"] and e["tgt_block"] < e["src_block"]]
    unclassified = [e for e in reverse_edges if e["category"] not in ("烘房出口", "雪橇回送", "GAD工艺环", "真返修")]
    assert not unclassified, f"反向边未分类: {[(e['source'], e['target']) for e in unclassified]}"
    lines.append(f"[PASS] 回流五类分流全量分类（反向边 {len(reverse_edges)} 条 0 未分类；烘房出口 {cat_total['烘房出口']}/雪橇回送 {cat_total['雪橇回送']}/块内环 {cat_total['块内环']} 对钉基线）")

    # 4) 块内环 5 边计数
    loop = {(e["source"], e["target"]): e["car_count"] for e in traf["edges"] if (e["source"], e["target"]) in IN_BLOCK_LOOP_EDGES}
    assert loop == {("14IS330", "14IS260"): 25677, ("13IS330", "13IS260"): 1460, ("15IS330", "15IS260"): 3082,
                    ("22IS625", "21IS580"): 14038, ("21IS580", "22IS625"): 8549}, f"块内环计数偏离: {loop}"
    lines.append("[PASS] 块内环 5 边计数（25,677/1,460/3,082/14,038/8,549 = 52,806）")

    # 5) 三单体边界七站（§4.5）
    by_id = {s["station_id"]: s for s in stations}
    for sid in BOUNDARY_MAIN_SHOP_GATEWAYS:
        assert by_id[sid]["stage"] in ("报交1线", "报交2线", "报交3线") and STAGE_ORDER[by_id[sid]["stage"]] == 9, \
            f"边界站 {sid} stage 漂移: {by_id[sid]['stage']}"
    for sid in BOUNDARY_CORRIDOR:
        assert by_id[sid]["stage"] == "空腔注蜡" and STAGE_ORDER[by_id[sid]["stage"]] == 10, \
            f"边界站 {sid} stage 漂移: {by_id[sid]['stage']}"
    lines.append("[PASS] 边界七站（25IS010/110/210 报交块9 + 32IS015/010/130/230 空腔注蜡块10）")

    # P1-2：全量分类清单落自检产物
    if artifact_path is not None:
        write_selfcheck_artifact(traf, artifact_path)
        lines.append(f"[PASS] 全量分类清单落自检产物 {artifact_path}（383 边逐边 + 31 对聚合 + 55 反向 + 5 环边）")

    lines.append("=== T2 自检全 PASS ===")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# T3 渲染层（spec §3.1–§3.5 / §5 确定性 R12；样式：块/车道/分级/箭头/边界/徽标）
# ---------------------------------------------------------------------------
ROLE_COLORS = {  # 角色环主角色颜色（固定优先级 = 键序）
    "EXIT": "#dc2626", "ENTRY": "#16a34a", "OVEN_OUT": "#ea580c",
    "LOOP_EXIT": "#b91c1c", "POST_EXIT": "#9333ea", "REWORK": "#e11d48",
    "BLACKTOP_ONLINE": "#7c3aed", "SPRAY_QUEUE": "#0891b2",
    "UNIVERSAL_EXIT": "#2563eb", "PROBE": "#64748b",
}
LAYER_COLORS = {"L1": "#f59e0b", "L2": "#3b82f6", "L1+L2": "#f59e0b", "L3": "#cbd5e1", "L4": "#ffffff"}
BADGE_STATIONS = {"25IS395": "报交移载", "25IS460": "报交移载"}  # 25IS395/460 专项（catalog stage=面漆缓存）；P2-2：恢复 spec 措辞


def render_map(placed: list[dict], traf: dict, out_path: str | Path) -> Path:
    """matplotlib 渲染：密度比例块宽（目检②修复）+ 密车道竖排标签 + 簇级徽标（目检⑥修复）。
    确定性（R12）：显式 sorted 迭代、无时间戳。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyArrowPatch, Circle, FancyBboxPatch

    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Segoe UI", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    from matplotlib.patheffects import withStroke
    HALO = [withStroke(linewidth=2.4, foreground="white")]  # P1-4：白 halo 根治线/框压字

    LANE_Y = {1: 2.0, 2: 1.0, 3: 0.0, None: -1.0}

    by_block: dict[int, list[dict]] = {}
    for p in sorted(placed, key=lambda q: (q["block"], q["station_id"])):
        by_block.setdefault(p["block"], []).append(p)

    # --- 密度比例块宽（目检②：块6/块10 不再被等宽挤压） ---
    def lane_max(bid):
        return max(
            sum(1 for p in by_block[bid] if (p["lane"] is None) == (L is None))
            for L in (1, 2, 3, None))

    raw_w = {bid: 0.55 + 0.13 * lane_max(bid) for bid in sorted(by_block)}  # 密度比例块宽（qoder §9.4：归一总量须 ≥22 才能保住块10 pitch）
    gap = 0.34
    total = sum(raw_w.values()) + gap * (len(raw_w) - 1)
    scale = 22.0 / total  # 归一到 22 单位宽（17 会被归一抵消密度差：块10 pitch 实测仅 0.0702 < 标签宽 0.1381）
    x_left: dict[int, float] = {}
    cursor = 0.0
    for bid in sorted(by_block):
        x_left[bid] = cursor
        cursor += raw_w[bid] * scale + gap

    def block_x(bid, side):  # 块左/右边缘
        return x_left[bid] + (0.04 if side == "L" else raw_w[bid] * scale - 0.04)

    fig_w, fig_h = 34.0, 9.5  # qoder §11.6：pitch_px 随 fig_w 线性（23 时 12.7px < 标签 17.8px），34 → ~19px 留余量
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=150)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.98, bottom=0.05)  # full-bleed：默认边距把 axes 压到 17 英寸，pitch 被锁死
    ax.set_xlim(-0.9, cursor + 0.9)
    ax.set_ylim(-2.95, 3.9)
    ax.axis("off")
    # 簿记宽度按当前渲染 px_per_unit 动态算（qoder §10.6：硬编码常量随归一/边距漂移而失真）
    px_per_unit = ax.get_position().width * fig.get_size_inches()[0] * fig.get_dpi() / (cursor + 1.8)  # get_position().width 是 figure 分数，须×fig_w 才是像素（qoder §11.3②）
    VERT_W = 0.119 * 150 / px_per_unit      # 8pt 竖排旋转 bbox 宽（实测 17.8px@105.8）
    CHAR_W = 0.070 * 150 / px_per_unit      # 8pt 横排字宽/字
    NUM_W = 0.049 * 150 / px_per_unit       # 6pt 粗体数字宽/字（实测 44px/6 字）
    CJK_W = 0.091 * 150 / px_per_unit       # 6.5pt CJK 全角宽/字（实测 68px/5 字）
    pending_badges: list[tuple[float, float, str]] = []  # P1：徽标延后到箭头数字布局后绘制（碰撞抬升）
    text_boxes: list[tuple[float, float, float, float]] = []  # 已绘文本 bbox（cx, cy, w, h）——徽标候选位序搜索用

    # --- 块骨架 ---
    for bid in sorted(by_block):
        w = raw_w[bid] * scale
        ax.add_patch(FancyBboxPatch((x_left[bid], -2.25), w, 5.05, boxstyle="round,pad=0.02",
                                    linewidth=1.2, edgecolor="#475569",
                                    facecolor="#f8fafc" if bid % 2 == 0 else "#eef2f7", zorder=1))
        ax.text(x_left[bid] + w / 2, 2.98, BLOCK_NAMES[bid], ha="center", va="bottom",
                fontsize=9.5, fontweight="bold", color="#1e293b")
        for lane in (1, 2, 3):
            ax.plot([x_left[bid] + 0.03, x_left[bid] + w - 0.03],
                    [LANE_Y[lane] - 0.55] * 2, color="#cbd5e1", lw=0.7, zorder=1)

    # --- 站点落位与绘制（目检②：密车道竖排标签；目检①：ID 8pt） ---
    pos: dict[str, tuple[float, float]] = {}
    for bid in sorted(by_block):
        w = raw_w[bid] * scale
        per_lane: dict = {}
        for p in by_block[bid]:
            per_lane.setdefault(p["lane"], []).append(p)
        for lane in sorted(per_lane, key=lambda l: (l is None, -(l or 0))):
            lane_stations = sorted(per_lane[lane], key=lambda q: q["station_id"])
            n = len(lane_stations)
            inner = w - 0.28
            for i, p in enumerate(lane_stations):
                x = x_left[bid] + (w / 2 if n == 1 else 0.14 + (i / (n - 1)) * inner)
                y = LANE_Y[lane]  # P1-1：通用区取消双排——单行，靠块宽保 pitch
                pos[p["station_id"]] = (x, y)
                layer = p["layer"]
                if layer in ("L1", "L1+L2"):
                    ax.add_patch(Circle((x, y), 0.05, facecolor="#f59e0b", edgecolor="#92400e", lw=0.8, zorder=4))
                elif layer == "L2":
                    ax.add_patch(Circle((x, y), 0.05, facecolor="#3b82f6", edgecolor="#1e3a8a", lw=0.8, zorder=4))
                elif layer == "L3":
                    ax.add_patch(Circle((x, y), 0.019, facecolor="#cbd5e1", edgecolor="none", zorder=3))
                else:
                    ax.add_patch(Circle((x, y), 0.036, facecolor="none", edgecolor="#94a3b8", lw=1.0, ls="--", zorder=3))
                if layer in ("L1", "L2", "L1+L2"):
                    dense = n > 1  # 目检②：自适应——除单站外全竖排（窄块横排放不下 8pt 标签）
                    ly, lva = y - 0.11, "top"  # P1-1：标签统一在点下方（双排外置带与 lane3 标签带 y 向完全重叠，无解）
                    ax.text(x, ly, p["station_id"], ha="center", va=lva, fontsize=8.0,
                            rotation=90 if dense else 0, color="#0f172a", zorder=5, path_effects=HALO)
                    if dense:  # 竖排：真实 bbox（P1-1 根因 2：按字数与 va 方向记录，8pt 字高 ≈0.116 单位）
                        lh = 0.116 * len(p["station_id"])
                        text_boxes.append((x, ly - lh / 2, VERT_W, lh))  # 竖排真实旋转 bbox 宽（动态）
                    else:  # 横排
                        text_boxes.append((x, ly - 0.035, CHAR_W * len(p["station_id"]), 0.07))  # 横排 8pt（动态宽）
                    if p["roles"]:
                        main_role = next(r for r in ROLE_COLORS if r in p["roles"])
                        ring_r = 0.05 if (lane is None and n > 14) else 0.082  # 通用区单行环缩小（pitch 0.12 > 环径 0.10）
                        ax.add_patch(Circle((x, y), ring_r, facecolor="none",
                                            edgecolor=ROLE_COLORS[main_role], lw=1.6, zorder=3))
                badge = BADGE_STATIONS.get(p["station_id"])  # 25IS395/460 专项徽标（spec 措辞 ※报交移载）
                if badge:
                    pending_badges.append((x, y, f"※{badge}"))
        # 簇级徽标（目检⑥：bypass黑顶 10 站不再逐站叠印，改块内一枚居中；P1-4 后避开标签带）
        bypass = [p for p in by_block[bid] if p["stage"] == "bypass黑顶"]
        if bypass:
            ax.text(x_left[bid] + w / 2, 2.78, "※跨线建筑（bypass黑顶 10 站）",
                    ha="center", va="top", fontsize=7.0, fontweight="bold", color="#c2410c", zorder=5, path_effects=HALO)
            text_boxes.append((x_left[bid] + w / 2, 2.73, CJK_W * 14, 0.10))

    def _hits(cx, cy, bw, bh):  # 已绘文本 bbox 碰撞检测（数字/徽标候选位序搜索共用）
        return any(abs(cx - ox) < (bw + ow) / 2 and abs(cy - oy) < (bh + oh) / 2
                   for ox, oy, ow, oh in text_boxes)

    # --- 跨块箭头（P0：同走廊数字碰撞检测 + 白 halo 根治线/框压字） ---
    cross = traf["cross_block"]
    flow_edges = []
    for (a, b) in sorted(cross):
        cars = cross[(a, b)]["cars"]
        is_main = a < b and cars >= MAIN_FLOW_THRESHOLD
        if is_main:
            cat = "主流"
        else:
            cats = {e["category"] for e in traf["edges"] if e["src_block"] == a and e["tgt_block"] == b}
            cat = cats.pop() if len(cats) == 1 else "混合"
        flow_edges.append((a, b, cars, is_main, cat))
    flow_sorted = sorted(flow_edges, key=lambda e: (e[0], e[1]))
    corridors = (2.35, 1.20, 0.23, -0.92)  # P0-2：-0.70→-0.92 避开 11 字长标签带
    for i, (a, b, cars, is_main, cat) in enumerate(flow_sorted):
        y = corridors[i % 4]  # 目检⑤：4 条干净走廊，避开 5 条站点标签带
        style = {
            "主流": dict(color="#1e293b", ls="-", lw=max(1.0, min(4.0, cars / 40000))),
            "烘房出口": dict(color="#1e293b", ls="-", lw=1.2),
            "雪橇回送": dict(color="#2563eb", ls="--", lw=1.2),
            "GAD工艺环": dict(color="#059669", ls="--", lw=1.0),
            "真返修": dict(color="#dc2626", ls="--", lw=max(0.8, min(2.5, cars / 30000))),
            "混合": dict(color="#475569", ls="--", lw=0.9),
            "前向": dict(color="#64748b", ls="-", lw=0.9),
        }[cat]
        arrow = FancyArrowPatch((block_x(a, "R"), y), (block_x(b, "L"), y), arrowstyle="-|>",
                                mutation_scale=12, zorder=2, **style)
        ax.add_patch(arrow)
        mid_x = (block_x(a, "R") + block_x(b, "L")) / 2
        # P1-1 根因 3：数字放置纳入 text_boxes 碰撞搜索（候选位序：线上→线下→x±0.20→x±0.40）
        nw = NUM_W * len(f"{cars:,}")  # 6pt 粗体数字真实宽（动态）
        num_cand = [(mid_x, y + 0.085), (mid_x, y - 0.175), (mid_x - 0.20, y + 0.085),
                    (mid_x + 0.20, y + 0.085), (mid_x - 0.40, y + 0.085), (mid_x + 0.40, y + 0.085)]
        nspot = next((c for c in num_cand if not _hits(c[0], c[1], nw, 0.07)), num_cand[0])
        nv = "bottom" if abs(nspot[1] - (y + 0.085)) < 0.01 else "top"
        ax.text(nspot[0], nspot[1], f"{cars:,}", ha="center", va=nv, fontsize=6.0,  # P2-9：5.5→6.0pt
                color=style["color"], fontweight="bold" if is_main else "normal", zorder=3, path_effects=HALO)
        text_boxes.append((nspot[0], nspot[1], nw, 0.07))

    # --- 站徽标（P1 终审：候选位序搜索，对全部已绘文本 bbox 取首个零相交位） ---
    for bx, by_dot, btext in pending_badges:
        bw_ = CJK_W * len(btext)  # CJK 全角真实宽（动态；旧 0.065 低估一半）
        cand = [(bx, by_dot + 0.15), (bx, by_dot + 0.35), (bx - 0.35, by_dot + 0.15),
                (bx + 0.35, by_dot + 0.15), (bx, by_dot - 0.15)]  # 中心坐标
        spot = next((c for c in cand if not _hits(c[0], c[1], bw_, 0.10)), cand[0])
        ax.text(spot[0], spot[1], btext, ha="center", va="center",
                fontsize=6.5, color="#c2410c", zorder=5, path_effects=HALO)
        text_boxes.append((spot[0], spot[1], bw_, 0.10))

    # --- 块内环（块6，红虚线弧） ---
    for s_id, t_id in IN_BLOCK_LOOP_EDGES:
        if s_id in pos and t_id in pos:
            x1, y1 = pos[s_id]
            x2, y2 = pos[t_id]
            arrow = FancyArrowPatch((x1, y1 + 0.20), (x2, y2 + 0.20), arrowstyle="-|>",
                                    connectionstyle="arc3,rad=-0.5", color="#dc2626", ls="--", lw=1.0, zorder=2)
            ax.add_patch(arrow)

    # --- 三单体边界（目检④⑤⑥：标签缩短换侧、通用区段减淡、块底同步下移） ---
    red_x = (x_left[9] + raw_w[9] * scale + x_left[10]) / 2  # 块9/10 间隙中点
    ax.plot([red_x, red_x], [-0.9, 3.6], color="#dc2626", ls=":", lw=1.8, zorder=1)
    ax.plot([red_x, red_x], [-2.25, -0.9], color="#dc2626", ls=":", lw=1.8, alpha=0.35, zorder=1)
    ax.text(red_x - 0.03, 3.50, "主车间｜连廊", ha="right", va="center",
            fontsize=9.5, fontweight="bold", color="#dc2626", path_effects=HALO)
    ex_x = max(pos[s][0] for s in ("32IS130", "32IS230") if s in pos) + 0.10
    ax.plot([ex_x, ex_x], [-0.9, 3.6], color="#7c3aed", ls=":", lw=1.8, zorder=1)
    ax.plot([ex_x, ex_x], [-2.25, -0.9], color="#7c3aed", ls=":", lw=1.8, alpha=0.35, zorder=1)
    ax.text(ex_x + 0.03, 3.50, "连廊｜跨线建筑", ha="left", va="center",
            fontsize=9.5, fontweight="bold", color="#7c3aed", path_effects=HALO)

    # 全局图例说明（行标签不再逐块重复，消除块框穿字）
    ax.text(-0.9, -2.87, "每块自上而下：线1（MEB）/ 线2 / 线3 / 通用区；粗实线=主流，虚线=回流/返修，数字=car_count 聚合；※报交移载=25IS395/460 跨线专项，※跨线建筑=bypass黑顶簇", ha="left", va="bottom", fontsize=7.5, color="#475569")

    ax.set_title("工艺区探测点与读写站地图（静态参考图，准空间布局：11 工艺区 × 3 车道）",
                 fontsize=13, fontweight="bold", pad=14)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


# ---------------------------------------------------------------------------
# v2 轨道+带范式（2026-11-16 用户 grill 拍板；数据层复用，只换渲染）
# ---------------------------------------------------------------------------
ROLE_COLORS = {
    "ENTRY": "#16a34a", "EXIT": "#dc2626", "LOOP_EXIT": "#ea580c",
    "POST_EXIT": "#7c3aed", "OVEN_OUT": "#92400e", "SPRAY_QUEUE": "#0891b2",
    "REWORK": "#9f1239", "BLACKTOP_ONLINE": "#1e293b", "PROBE": "#64748b",
    "UNIVERSAL_EXIT": "#2563eb",
}
MAIN_KEEP = {"1L360RB", "25IS365", "25IS395", "25IS460"}  # lane=None 但留主线（入口锚点/面漆缓存/报交下线）


def render_map_tracks(placed: list[dict], traf: dict, out_path: str | Path) -> Path:
    """v2 轨道+带范式：3 全长连续轨道 + 11 纵向工艺带 + 右端支线轨 + 两端锚点 + 两档视觉。

    2026-11-17 交付版：每站 station_id 下方第二行站名（密格/支线竖排、超长截断）；
    完整图例框（两档视觉 + 10 角色色 + 4 轨道 + 主流/回流语义 + 工艺带 0–10）；
    支线连接段改最右端竖直下引（避开 lane3 站名带）；主流 15 条全黑粗实线、
    回流 12 条全彩色虚线（多类别块对 → 灰=混合）；环色按 ROLE_COLORS 键序取主角色（R11）。
    """
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.patheffects as pe
    from collections import Counter
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch, Rectangle

    # 字体自含（2026-11-17）：v1 render_map 会设全局 rcParams；v2 独立调用时不得依赖该顺序，
    # 否则字体回退到 env 默认（SimHei）→ 字形宽度不同 → 产出随调用顺序漂移（实测 53KB / 1px 差异）。
    plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "Segoe UI", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False

    HALO = [pe.withStroke(linewidth=2.4, foreground="white")]
    core = [p for p in placed if "L1" in p["layer"] or "L2" in p["layer"]]

    def is_branch(p):
        if p["lane"] is not None:
            return False
        if set(p.get("roles") or []) & {"ENTRY", "EXIT", "POST_EXIT", "LOOP_EXIT"}:
            return False
        return p["station_id"] not in MAIN_KEEP

    branch = [p for p in core if is_branch(p)]
    main = [p for p in core if not is_branch(p)]
    def eff_lane(p):
        return p["lane"] if p["lane"] is not None else 3

    # --- 工艺带（x 轴）：带宽 ∝ 块内主线站数 ---
    block_count = Counter(p["block"] for p in main)
    blocks = sorted(set(p["block"] for p in placed))
    raw_w = {b: 0.55 + 0.13 * block_count.get(b, 0) for b in blocks}
    gap = 0.34
    total = sum(raw_w.values()) + gap * (len(blocks) - 1)
    fig_w, fig_h = 34.0, 14.0
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=150)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.96, bottom=0.05)
    ax.set_aspect("equal")  # P2.7：正圆点（x/y 同 px/unit，圆环不拉椭圆）
    scale = 22.0 / total
    x_left, cursor = {}, 0.0
    for b in blocks:
        w = raw_w[b] * scale
        x_left[b] = cursor
        cursor += w + gap
    cursor -= gap

    def band_x(b, side):
        return x_left[b] + (0.04 if side == "L" else raw_w[b] * scale - 0.04)

    ax.set_xlim(-1.6, cursor + 1.6)
    ax.set_ylim(-5.08, 5.5)
    ax.axis("off")
    # 真实 px/unit（aspect="equal" 后取两轴受限者）→ pt 与数据单位换算（图例/站名间距用）
    fig_dpi = 150
    px_per_unit = min(fig.get_size_inches()[0] * fig_dpi * 0.98 / (cursor + 3.2),
                      fig.get_size_inches()[1] * fig_dpi * 0.91 / 10.58)
    PT = fig_dpi / 72.0 / px_per_unit   # 1pt 对应的数据单位

    def tlen(s: str, fs: float) -> float:
        """文本长度估算（数据单位）：CJK/全角 1.0em，其余 0.56em。"""
        return sum(1.0 if ord(ch) > 0x2E80 else 0.56 for ch in s) * fs * PT

    # --- 11 工艺带背景（纵向软色带 + 顶部 stage 名）---
    band_palette = ["#f1f5f9", "#e2e8f0"]
    for i, b in enumerate(blocks):
        w = raw_w[b] * scale
        ax.add_patch(Rectangle((x_left[b], -1.3), w, 6.4, facecolor=band_palette[i % 2],
                               edgecolor="none", zorder=0))
        ax.text(x_left[b] + w / 2, 5.2, f"{b} {_block_name(b, placed)}",
                ha="center", va="bottom", fontsize=8.0, fontweight="bold", color="#334155", path_effects=HALO, zorder=2)

    # --- 3 全长连续轨道 + 右端支线轨 ---
    LANE_Y = {1: 3.2, 2: 1.6, 3: 0.0}
    lane_color = {1: "#0ea5e9", 2: "#22c55e", 3: "#eab308"}
    BRANCH_Y, BRANCH_SPAN = -2.7, 7.8
    for lane, y in LANE_Y.items():
        ax.plot([-1.4, cursor + 1.2], [y, y], color=lane_color[lane], lw=2.2, alpha=0.5, zorder=1, solid_capstyle="round")
    ax.plot([cursor - BRANCH_SPAN - 0.2, cursor + 1.3], [BRANCH_Y, BRANCH_Y],
            color="#94a3b8", lw=2.0, alpha=0.6, zorder=1, linestyle=(0, (5, 3)))
    # 分岔连接段：最右端竖直下引（保留 P2.10「支线从连廊段分出」语义；避开 lane3 站名带）
    ax.plot([cursor + 1.15, cursor + 1.15], [0.0, BRANCH_Y],
            color="#94a3b8", lw=1.4, alpha=0.5, zorder=1, linestyle=(0, (3, 3)))

    # --- 落点：主线站在 (带 x, 轨 y)，格内 station_id 序横排展开 ---
    by_cell = {}
    for p in main:
        by_cell.setdefault((p["block"], eff_lane(p)), []).append(p)
    pos, dense_cell = {}, set()
    for (b, lane), items in by_cell.items():
        items.sort(key=lambda q: q["station_id"])
        n = len(items)
        if n > 1:
            dense_cell.add((b, lane))
        w = raw_w[b] * scale
        inner = w - 0.28
        for i, p in enumerate(items):
            x = x_left[b] + (w / 2 if n == 1 else 0.14 + (i / (n - 1)) * inner)
            pos[p["station_id"]] = (x, LANE_Y[lane])

    # 支线轨落点（右端，station_id 序横排，竖排标签；跨度 7.8 unit 防相邻环相切）
    branch.sort(key=lambda q: q["station_id"])
    for i, p in enumerate(branch):
        x = cursor - BRANCH_SPAN + (BRANCH_SPAN / 2 if len(branch) == 1 else
                                    0.2 + (i / (len(branch) - 1)) * (BRANCH_SPAN - 0.4))
        pos[p["station_id"]] = (x, BRANCH_Y)

    # --- 两档视觉 + 标签（id + 站名；密格/支线竖排）---
    import re
    def short_name(p):
        n = p.get("name") or ""
        sid = p["station_id"]
        for suf in (f"({sid})", f"（{sid}）"):
            if n.endswith(suf):
                n = n[: -len(suf)]
        n = re.sub(r"\s+", " ", n).strip()
        if len(n) > 8:
            n = n[:8] + "…"
        return n
    ID_ADV = 8.0 * PT * 0.56  # station_id 单字宽（8pt 西文近似）
    for p in core:
        x, y = pos[p["station_id"]]
        is_l2 = "L2" in p["layer"]
        rs = [r for r in ROLE_COLORS if r in (p.get("roles") or [])]  # 键序 = 固定优先级（R11）
        rc = ROLE_COLORS[rs[0]] if rs else "#94a3b8"
        if is_l2:
            ax.add_patch(plt.Circle((x, y), 0.13, facecolor="white", edgecolor=rc, lw=2.2, zorder=4))
            ax.add_patch(plt.Circle((x, y), 0.05, facecolor=rc, edgecolor="none", zorder=5))
        else:
            ax.add_patch(plt.Circle((x, y), 0.085, facecolor="#475569", edgecolor="none", zorder=4))
        # 主线密格竖排、支线竖排、单站横排；与环/点留白（防压圆）
        vert = is_branch(p) or ((p["block"], eff_lane(p)) in dense_cell)
        nm = short_name(p)
        gap0 = 0.175 if is_l2 else 0.115
        if vert:
            id_len = len(p["station_id"]) * ID_ADV
            ax.text(x, y - gap0, p["station_id"], ha="center", va="top", rotation=90, fontsize=8.0,
                    color="#0f172a", zorder=5, path_effects=HALO)
            if nm:
                ax.text(x, y - gap0 - id_len - 0.03, nm, ha="center", va="top", rotation=90, fontsize=6.0,
                        color="#64748b", zorder=5, path_effects=HALO)
        else:
            ax.text(x, y - gap0, p["station_id"], ha="center", va="top", fontsize=8.0,
                    color="#0f172a", zorder=5, path_effects=HALO)
            if nm:
                ax.text(x, y - gap0 - 0.105, nm, ha="center", va="top", fontsize=6.0,
                        color="#64748b", zorder=5, path_effects=HALO)

    # --- 两端锚点大字（ENTRY 左 / EXIT 右，对称；指示线从字下方接轨道端）---
    ax.text(-1.5, 5.0, "入口 ENTRY", ha="left", va="center", fontsize=11, fontweight="bold", color="#16a34a", path_effects=HALO, zorder=6)
    ax.plot([-1.45, -1.2], [4.9, 3.2], color="#16a34a", lw=1.6, zorder=2)  # P2.9 入口指示线
    ax.text(cursor + 1.4, 5.0, "出口 EXIT（4 大下线口 + 出站延续）", ha="right", va="center", fontsize=11, fontweight="bold", color="#dc2626", path_effects=HALO, zorder=6)
    ax.plot([cursor + 1.35, cursor + 1.2], [4.9, 3.2], color="#dc2626", lw=1.6, zorder=2)  # 出口指示线（对称入口）
    ax.text(cursor - BRANCH_SPAN + 0.05, -3.82, "跨线建筑体支线（空腔注蜡 / bypass 黑顶）",
            ha="left", va="top", fontsize=8, color="#64748b", path_effects=HALO, zorder=6)

    # --- 完整图例框（左下空白区）：两档视觉 + 10 角色色 + 4 轨道 + 主流/回流语义 + 工艺带 0–10 ---
    Lx0, Ly1, Lx1, Ly0 = -1.28, -2.54, 10.85, -4.92
    ax.add_patch(FancyBboxPatch((Lx0, Ly0), Lx1 - Lx0, Ly1 - Ly0,
                                boxstyle="round,pad=0.02,rounding_size=0.10",
                                facecolor="#ffffff", edgecolor="#94a3b8", lw=0.9, zorder=5))
    ax.text(Lx0 + 0.16, Ly1 - 0.10, "图例 LEGEND", ha="left", va="top", fontsize=9.0,
            fontweight="bold", color="#0f172a", zorder=6)

    def lg_text(x, y, s, fs=7.0, color="#475569", weight="normal"):
        ax.text(x, y, s, ha="left", va="center", fontsize=fs, color=color, fontweight=weight,
                zorder=6, path_effects=HALO)

    def lg_chip(x, y, color, r=0.030, ring=False):
        if ring:
            ax.add_patch(plt.Circle((x, y), 0.070, facecolor="white", edgecolor=color, lw=2.0, zorder=6))
            ax.add_patch(plt.Circle((x, y), 0.030, facecolor=color, edgecolor="none", zorder=6))
        else:
            ax.add_patch(plt.Circle((x, y), r, facecolor=color, edgecolor="none", zorder=6))

    # 行1：两档视觉（L2 彩色环 / L1 灰实心点，与图面同款）
    y = -3.00
    lg_chip(Lx0 + 0.36, y, ROLE_COLORS["UNIVERSAL_EXIT"], ring=True)
    lg_text(Lx0 + 0.50, y, "L2 核心角色站：彩色圆环，环色 = 角色")
    lg_chip(5.15, y, "#475569", r=0.045)
    lg_text(5.28, y, "L1 探测点：灰色实心圆")
    # 行2：10 角色色（多角色取主角色 = 从左到右的固定优先级）
    y = -3.34
    x = Lx0 + 0.30
    for role, lab in [("ENTRY", "入口·绿"), ("EXIT", "出口·红"), ("LOOP_EXIT", "出环网关·橙"),
                      ("POST_EXIT", "出站延续·紫"), ("OVEN_OUT", "烘房出口·棕"),
                      ("SPRAY_QUEUE", "喷涂队列·青"), ("REWORK", "返修·暗红"),
                      ("BLACKTOP_ONLINE", "bypass黑顶·黑"), ("PROBE", "探针·灰"),
                      ("UNIVERSAL_EXIT", "通用出口·蓝")]:
        lg_chip(x, y, ROLE_COLORS[role], r=0.032)
        lg_text(x + 0.07, y, lab)
        x += 0.07 + tlen(lab, 7.0) + 0.30
    # 行3：4 轨道 + 工艺带底色
    y = -3.68
    x = Lx0 + 0.30
    for lane, lab in [(1, "线1 MEB·蓝"), (2, "线2·绿"), (3, "线3·黄"), (None, "跨线支线·灰虚线")]:
        col = lane_color[lane] if lane else "#94a3b8"
        ax.plot([x, x + 0.42], [y, y], color=col, lw=2.2, alpha=1.0, zorder=6,
                linestyle=(0, (4, 2.5)) if lane is None else "-", solid_capstyle="round")
        lg_text(x + 0.50, y, lab)
        x += 0.50 + tlen(lab, 7.0) + 0.42
    ax.add_patch(Rectangle((x, y - 0.055), 0.14, 0.11, facecolor="#f1f5f9",
                           edgecolor="#cbd5e1", lw=0.6, zorder=6))
    ax.add_patch(Rectangle((x + 0.14, y - 0.055), 0.14, 0.11, facecolor="#e2e8f0",
                           edgecolor="#cbd5e1", lw=0.6, zorder=6))
    lg_text(x + 0.38, y, "工艺带 0–10（灰白相间，顶部标编号 + 工艺区名）")
    # 行4：主流/回流箭头语义（与图面同款）
    y = -4.02
    ax.add_patch(FancyArrowPatch((Lx0 + 0.30, y), (Lx0 + 0.86, y), arrowstyle="-|>",
                                 mutation_scale=9, color="#1e293b", lw=2.4, zorder=6))
    lg_text(Lx0 + 1.02, y, "主流（前向 15 条）：黑粗实线走上方走廊")
    ax.add_patch(FancyArrowPatch((7.35, y), (7.91, y), arrowstyle="-|>",
                                 mutation_scale=9, color="#2563eb", lw=1.8, linestyle="--", zorder=6))
    lg_text(8.07, y, "回流（12 条）：彩色虚线走下方走廊")
    # 行5：回流四色 + 数字语义
    y = -4.36
    x = Lx0 + 0.30
    for lab, col in [("雪橇回送·蓝", "#2563eb"), ("真返修·红", "#dc2626"),
                     ("烘房出口·绿", "#16a34a"), ("GAD工艺环·青", "#0891b2"), ("混合·灰", "#64748b")]:
        ax.plot([x, x + 0.34], [y, y], color=col, lw=1.8, linestyle="--", zorder=6)
        lg_text(x + 0.42, y, lab)
        x += 0.42 + tlen(lab, 7.0) + 0.34
    lg_text(x + 0.15, y, "数字 = car_count 聚合，贴本行箭头")
    # 行6：站名规则说明
    lg_text(Lx0 + 0.30, -4.70,
            "站名：station_id 下方第二行灰色小字（超 8 字截断 …），密格/支线竖排；环色优先级 = 上行从左到右，多角色取首",
            fs=6.5)

    # --- 箭头：按块对聚合（求和 car_count；多类块对 → 灰=混合），前向走上走廊 / 回流走下走廊 ---
    REFLUX_COLOR = {"雪橇回送": "#2563eb", "真返修": "#dc2626", "烘房出口": "#16a34a",
                    "GAD工艺环": "#0891b2", "混合": "#64748b"}
    pair_agg, pair_cats = {}, {}
    for e in traf["edges"]:
        if e["src_block"] == e["tgt_block"]:
            continue
        k = (e["src_block"], e["tgt_block"])
        pair_agg[k] = pair_agg.get(k, 0) + e["car_count"]
        pair_cats.setdefault(k, set()).add(e["category"])
    flow = [(a, b, cc, ("混合" if len(pair_cats[(a, b)]) > 1 else next(iter(pair_cats[(a, b)]))))
            for (a, b), cc in pair_agg.items() if cc >= 1000]
    flow.sort(key=lambda t: (t[0], t[1]))
    fwd = [f for f in flow if f[1] > f[0]]
    rev = [f for f in flow if f[1] < f[0]]
    STEP = 0.062  # 每箭头独立 y 行，解同走廊互盖
    for idx, (a, b, cars, cat) in enumerate(fwd):
        y = 4.70 - idx * STEP
        ax.add_patch(FancyArrowPatch((band_x(a, "R"), y), (band_x(b, "L"), y), arrowstyle="-|>",
                     mutation_scale=11, color="#1e293b", lw=2.4, zorder=3))
        mid_x = (band_x(a, "R") + band_x(b, "L")) / 2
        # 数字中心贴本行箭头线（偏移 0）：halo 只断自己那行、够不着邻行（解 P1 错挂）
        ax.text(mid_x, y, f"{cars:,}", ha="center", va="center", fontsize=6.0,
                color="#1e293b", fontweight="bold", zorder=4, path_effects=HALO)
    for idx, (a, b, cars, cat) in enumerate(rev):
        y = -1.50 - idx * STEP
        color = REFLUX_COLOR.get(cat, "#64748b")
        ax.add_patch(FancyArrowPatch((band_x(a, "R"), y), (band_x(b, "L"), y), arrowstyle="-|>",
                     mutation_scale=10, color=color, lw=1.8, linestyle="--", zorder=3))
        mid_x = (band_x(a, "R") + band_x(b, "L")) / 2
        ax.text(mid_x, y, f"{cars:,}", ha="center", va="center", fontsize=6.0,
                color=color, fontweight="bold", zorder=4, path_effects=HALO)

    ax.set_title("工艺区探测点与读写站地图 v2（轨道+带范式：3 全长轨道 × 11 工艺带 + 右端跨线支线，146 核心站）",
                 fontsize=13, fontweight="bold", pad=14)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def _block_name(b, placed):
    for p in placed:
        if p["block"] == b:
            return p["block_name"]
    return ""


# ---------------------------------------------------------------------------
# T4 图例 CSV 与确定性（spec §3.5 / §6.6 / R3/R11/R12）
# ---------------------------------------------------------------------------
CSV_COLUMNS = ["station_id", "name", "lane", "plc", "type", "block", "block_name", "lane_pos", "lane_rule", "source"]
LAYER_TYPE_LABEL = {"L1": "探测点", "L2": "核心", "L1+L2": "探测点;核心", "L3": "非核心"}
STATUS_TYPE_LABEL = {"EXCLUDED_EMPTY_SKID": "排除", "DRAWING_ONLY": "仅图纸",
                     "REGISTERED_NO_FLOW": "登记", "DRAWING_ONLY_NOT_IN_PG": "规划"}


def write_legend_csv(placed: list[dict], out_path: str | Path) -> Path:
    """231 行全字段对照（R11 多角色 ; 连接）。确定性（R12）：固定列序/行序/换行符/编码。"""
    import csv
    rows = []
    for p in sorted(placed, key=lambda q: (q["block"], q["lane"] if q["lane"] is not None else 99, q["station_id"])):
        if p["status"] != "MATCHED":
            type_label = STATUS_TYPE_LABEL.get(p["status"], p["status"])
        else:
            type_label = LAYER_TYPE_LABEL[p["layer"]]
        if p["roles"]:
            type_label = f"{type_label};{';'.join(p['roles'])}"
        rows.append([p["station_id"], p["name"], f"线{p['lane']}" if p["lane"] else "通用区",
                     p["plc"], type_label, p["block"], p["block_name"],
                     f"lane{p['lane']}" if p["lane"] else "generic", p["lane_rule"], p["source"]])
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        w.writerows(rows)
    assert len(rows) == 231, f"CSV 行数漂移: {len(rows)} != 231"
    return out


def selfcheck_t3(placed: list[dict]) -> str:
    """§6.2 图侧 + §6.4 坐标前提：146 唯一上墙 ID / 边界锚点坐标存在 / 渲染产物非空。"""
    lines = ["=== T3 渲染自检 ==="]
    id_stations = [p for p in placed if p["layer"] in ("L1", "L2", "L1+L2")]
    assert len(id_stations) == 146 and len({p["station_id"] for p in id_stations}) == 146, \
        f"上墙 ID 站数漂移: {len(id_stations)} != 146（§6.2 零重标零遗漏）"
    lines.append("[PASS] 146 唯一 station_id 上墙（L1/L2 层，§6.2）")
    for s in BOUNDARY_MAIN_SHOP_GATEWAYS + BOUNDARY_CORRIDOR:
        assert any(p["station_id"] == s for p in placed), f"边界锚点 {s} 未落位"
    lines.append("[PASS] 边界七站均落位（§6.4 坐标前提）")
    for e in IN_BLOCK_LOOP_EDGES:
        ids = {p["station_id"] for p in placed}
        assert e[0] in ids and e[1] in ids, f"块内环边 {e} 端点未落位"
    lines.append("[PASS] 块内环 5 边端点均落位")
    lines.append("=== T3 自检全 PASS ===")
    return "\n".join(lines)


def selfcheck_t4(placed: list[dict]) -> str:
    """§6.6：同参双跑 + 变 PYTHONHASHSEED 双跑，PNG/CSV 内容 md5 一致（R12）。"""
    import hashlib
    import subprocess
    import sys
    import tempfile
    from pathlib import Path as _P

    lines = ["=== T4 确定性自检 ==="]
    core = load_core_stations()
    traf = aggregate_traffic(load_stations())

    def _render_once(tag: str) -> dict[str, str]:
        with tempfile.TemporaryDirectory() as td:
            png = _P(td) / "m.png"
            csvf = _P(td) / "m.csv"
            jsonf = _P(td) / "m.json"
            png2 = _P(td) / "m2.png"
            render_map(placed, traf, png)
            render_map_tracks(placed, traf, png2)  # v2 轨道图纳入确定性对钉
            write_legend_csv(placed, csvf)
            write_selfcheck_artifact(traf, jsonf)
            return {"png": hashlib.md5(png.read_bytes()).hexdigest(),
                    "png2": hashlib.md5(png2.read_bytes()).hexdigest(),
                    "csv": hashlib.md5(csvf.read_bytes()).hexdigest(),
                    "json": hashlib.md5(jsonf.read_bytes()).hexdigest()}

    r1 = _render_once("a")
    r2 = _render_once("b")
    assert r1 == r2, f"同参双跑 md5 不一致: {r1} vs {r2}"
    lines.append(f"[PASS] 同参双跑 PNG md5={r1['png'][:12]}… v2轨道 md5={r1['png2'][:12]}… CSV md5={r1['csv'][:12]}… JSON md5={r1['json'][:12]}… 一致")

    # 变 hashseed 子进程重跑（与主进程隔离）
    code = (
        "import sys; sys.path.insert(0, r'%s')\n"
        "from pathlib import Path\n"
        "import topology.build_process_zone_map as m\n"
        "core = m.load_core_stations(); placed = m.place_all(m.load_stations(), core)\n"
        "traf = m.aggregate_traffic(m.load_stations())\n"
        "import hashlib, tempfile\n"
        "with tempfile.TemporaryDirectory() as td:\n"
        "    p = Path(td)/'x.png'; c = Path(td)/'x.csv'; j = Path(td)/'x.json'; p2 = Path(td)/'x2.png'\n"
        "    m.render_map(placed, traf, p); m.render_map_tracks(placed, traf, p2); m.write_legend_csv(placed, c); m.write_selfcheck_artifact(traf, j)\n"
        "    print(hashlib.md5(p.read_bytes()).hexdigest()); print(hashlib.md5(p2.read_bytes()).hexdigest()); print(hashlib.md5(c.read_bytes()).hexdigest()); print(hashlib.md5(j.read_bytes()).hexdigest())\n"
    ) % str(REPO_ROOT)
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          env={**__import__("os").environ, "PYTHONHASHSEED": "42"})
    assert proc.returncode == 0, f"hashseed 子进程失败: {proc.stderr[-500:]}"
    png_md5, png2_md5, csv_md5, json_md5 = proc.stdout.strip().splitlines()[-4:]
    assert (png_md5, png2_md5, csv_md5, json_md5) == (r1["png"], r1["png2"], r1["csv"], r1["json"]), \
        f"变 PYTHONHASHSEED=42 后 md5 漂移: {png_md5[:12]}/{png2_md5[:12]}/{csv_md5[:12]}/{json_md5[:12]} vs {r1['png'][:12]}/{r1['png2'][:12]}/{r1['csv'][:12]}/{r1['json'][:12]}"
    lines.append(f"[PASS] 变 PYTHONHASHSEED=42 双跑 md5 逐位一致（含 v2 轨道图 {r1['png2'][:12]}…，与主进程对钉）")
    lines.append("=== T4 自检全 PASS ===")
    return "\n".join(lines)


def main():
    import datetime
    day = f"{datetime.date.today():%Y%m%d}"
    print(selfcheck())
    print()
    stations = load_stations()
    artifact = REPO_ROOT / "output" / f"工艺区探测点地图-自检_{day}.json"
    print(selfcheck_t2(stations, day, artifact))
    core = load_core_stations()
    placed = place_all(stations, core)
    print()
    print(selfcheck_t3(placed))
    print()
    print(selfcheck_t4(placed))
    print()
    traf = aggregate_traffic(stations)
    out = render_map(placed, traf, REPO_ROOT / "output" / f"工艺区探测点地图_{day}.png")
    assert out.exists() and out.stat().st_size > 50000, f"渲染产物异常: {out}"
    print(f"[PASS] 渲染产物 {out.relative_to(REPO_ROOT)}（{out.stat().st_size:,} 字节）")
    # v2 轨道+带范式（146 核心站）
    out2 = render_map_tracks(placed, traf, REPO_ROOT / "output" / f"工艺区探测点地图-轨道_{day}.png")
    assert out2.exists() and out2.stat().st_size > 50000, f"v2 渲染产物异常: {out2}"
    print(f"[PASS] v2 轨道+带范式 {out2.relative_to(REPO_ROOT)}（{out2.stat().st_size:,} 字节）")
    core_n = sum(1 for p in placed if "L1" in p["layer"] or "L2" in p["layer"])
    assert core_n == 146, f"v2 核心站数漂移: {core_n} != 146"
    print(f"[PASS] v2 零遗漏：核心 146 站全上图（L3 71 / L4 14 显式排除）")
    csv_out = write_legend_csv(placed, REPO_ROOT / "output" / f"工艺区探测点地图-图例_{day}.csv")
    print(f"[PASS] 图例表 {csv_out.relative_to(REPO_ROOT)}（231 行）")


if __name__ == "__main__":
    main()
