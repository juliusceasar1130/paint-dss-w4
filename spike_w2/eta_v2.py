# -*- coding: utf-8 -*-
"""W2 ETA 纯逻辑：W1 直接估计器 + ① 线别 cohort 混合 + ② 周度 p + ⑥ 补偿豁免 + ⑤ 质量标记（TDD）。
W4.3a 新增：双环统一在线引擎（Doc14 §5 逐字 + docs/15 §0.2 规格）——
常量四集合 / resolve_effective_flag / resolve_hierarchical / resolve_expected_delay /
estimate_event_unified（effective_flag 直通通道）/ estimate_for_replay 共享分发（DSS_DUAL_RING 门）。
旧入口 estimate_event 与 quality_mark/resolve_p 等保留不动（DSS_DUAL_RING=0 回滚路径 + 既有测试锚点）。

W1 表行形状（model 含平台前缀行 + 'ALL' 三层，见 spike_w1/eta.py 头注）：
  rem:      {(station, model): (p50, mean, p90, n)}
  loop_rem: {(station, flag, model): (p50, mean, p90, n)}
  loop_dur: {(flag, model): (l, l_mean, l_p90, n)}   # W4.2a 2→4（l=P50 兼容名；消费端 row[0]/row[-1] 零改动）
  takt:     {(frm, to, model): (p50, mean, p90, n)}
W2 表行形状：
  fut_week: {(station, model, week): (p1, p2, n)}   # 滚动 8 周学习（week = "YYYY-Www"）
  fut_all:  {(station, model): (p1, p2, n)}         # 全窗 04-14→08-15（⑥a 前环人群净化）
  cohort:   {(station, cohort, model): (p50, mean, p90, n)}   # cohort ∈ ("08", "09")
  lineprob: {(model, week): (w08, n)}               # 滚动 8 周线概率；week=WEEK_ALL 为全窗
  quality:  {(model, station): mark}                # mark ∈ ok/low_n/mixed/both
W4 新增（doc10 净延误表）：
  expected_delay: {(station, model): (delay_mean_s, delay_p50_s, n_fut, n_clean)}
  # ⚠️ 列序与 rem/loop_rem/loop_dur 相反（mean 在前、p50 第二）：必须显式索引；
  # 两档均消费 row[1]=delay_p50_s（W4.4b 修订 2026-10-06：shift 档原 row[0]=mean，G2 阈值计数
  #  实测证伪「班次级加法无偏」——延误分布右偏 mean≫p50（91% 行 mean>2×p50），mean 列把 ETA
  #  系统性推晚（D 臂 20.78%/−20.78% 低估；b 臂 p50 = 10.60%/+0.71% ≈无偏）；mean 列留表内
  #  仅诊断；rem/loop_rem 列不得连带 p50 化（cc bp 臂 11.17% 反证会恶化）；
  # 回退判定 = 双人群双门槛（n_fut≥30 且 n_clean≥30，缺一降层），独立于其余表 n≥30 通用门槛；
  # 统一引擎 / predictor / dashboard 三处调用点必须走 resolve_expected_delay，禁止行内解析。

α 语义（doc10 L121 / 双审 B10）：α 单次作用于 rem（含 base+delay），在消费点（predict 比较式
rem/α）施加；estimate_event_unified 内部不消费 α、无双重缩放。doc14 §5 伪码的
tables.get('alpha') 不采纳（否则与消费点 α 双重缩放）。
"""
import os
from typing import Optional

ALL = "ALL"
WEEK_ALL = "ALL"
P_WEEK_MIN_N = 50          # 周度 p 行 n≥50 才用，否则回退 fut_all（周窗小样本不稳）
COHORT_MIN_N = 30          # cohort 表行 n≥30 才用（与主分布同门槛）
LINEPROB_MIN_N = 100       # 线概率行 n≥100 才用（分派比小样本噪声大）
MIN_N = 30                 # 主/环分布行 n 门槛（与 W1 resolve 一致）
DELAY_MIN_N = 30           # expected_delay 双人群双门槛：n_fut 与 n_clean 各自 ≥30（缺一降层）

# ---------- W5 第三层路径先验常量（docs/26 §3 域映射 / 收录铁律；单一事实源） ----------
# 学表脚本 spike_w3/05_learn_path 同源 import 本处（避免 spike_w3 → spike_w2 反向循环）。

# 对偶码：同码主线/分支两命，严禁生成 eff=0 表行（17001@14IS065 9.1 万辆主线必须 100% 穿透基线）。
# D1 修复（2026-10-20 双审复审）：18001（TC3 三线返）原漏出——学表实存 eff=0 行 256/9,852 车，
# 实测 65% 为真主线（翻转率 35.1%，对照 17001 23.8%/13025 57.1%）→ 按行为归入对偶码族。
DUAL_CODES: frozenset = frozenset({"17001", "16001", "18001"})

# 黑顶环码：只走 eff=2，eff=0 严禁入表
EFF0_EXCLUDED: frozenset = frozenset({"14130", "14120"})

# eff=0 永不入表集合（admission 拒收 + 白名单结构性违规检查共用）
EFF0_NEVER: frozenset = DUAL_CODES | EFF0_EXCLUDED

# 显式域映射（docs/26 §3，不再三选一）：域 → 码集合
DOMAIN_MAP: dict = {
    "A": frozenset({"22410", "22460", "23410", "23360", "24390", "24440", "24490"}),
    "B": frozenset({"16001", "17001", "18001", "14130", "14120", "13025", "15025"}),
    "C": frozenset({"42290", "42280", "30430", "41240", "42145", "31015"}),
}
_ALL_KNOWN_CODES: frozenset = frozenset().union(*DOMAIN_MAP.values())

# 哨兵/空值（MDS_DATA 切片原始值直透，P1 不正规化）：主线车/空读站写码
PATH_SENTINELS: frozenset = frozenset({"", "-----", "00000"})

PATH_MIN_N = 10            # 路径先验行尾 n_cars 门槛（docs/27 §P3 Task 3.1：行尾 N<10 不可用）


def path_prior_enabled() -> bool:
    """DSS_PATH_PRIOR_ENABLED 总开关（docs/27 §P3 Task 3.5）：严格 1/0，默认 0。
    消融验 G1 置 0、正式开启置 1；非法值报错（_strict01 纪律）。"""
    return _strict01("DSS_PATH_PRIOR_ENABLED", 0) == 1


def path_prior_domains() -> frozenset:
    """DSS_PATH_PRIOR_DOMAINS 域生效列表（docs/27 §P3 Task 3.5）：默认 "A,B,C"，
    白名单子集校验（仅 A/B/C 字母），非法值报错；单开点修补设 "A"。"""
    v = os.environ.get("DSS_PATH_PRIOR_DOMAINS")
    if v is None:
        return frozenset(DOMAIN_MAP.keys())
    parts = frozenset(p.strip() for p in v.split(",") if p.strip())
    bad = parts - set(DOMAIN_MAP.keys())
    if bad or not parts:
        raise ValueError(f"DSS_PATH_PRIOR_DOMAINS 必须为 {sorted(DOMAIN_MAP.keys())} 的非空子集，当前: {v!r}")
    return parts


def path_prior_admissible(skiddest: str, eff: str, enabled_domains: frozenset) -> bool:
    """G1 穿透组显式跳过判据（docs/27 §P3 Task 3.1 R1-1，纯函数）：
    哨兵/空值 → False；域映射外码（主线/未解释）→ False；域不在生效列表 → False；
    EFF0_NEVER（对偶码 17001/16001 + 黑顶码 14130/14120）且 eff='0' → False；
    其余 → True（表内准入已含纯度护栏，查询 miss 自然回退基线）。"""
    if not skiddest or skiddest in PATH_SENTINELS:
        return False
    if skiddest not in _ALL_KNOWN_CODES:
        return False
    domain = next((d for d, codes in DOMAIN_MAP.items() if skiddest in codes), None)
    if domain is None or domain not in enabled_domains:
        return False
    if eff == "0" and skiddest in EFF0_NEVER:
        return False
    return True


def resolve_path_hierarchical(path_rem: dict, key: tuple, model: str, mode: str,
                              min_n: int = PATH_MIN_N) -> Optional[float]:
    """路径先验三层回退（车型 → 平台前缀 → ALL，行尾 n_cars≥min_n）；列语义：
    vehicle → row[0]=p50_sec；shift → row[1]=mean_sec（raw 剩余秒，无 α/换算，
    单消费点铁律 docs/27 §P3 Task 3.2）。key = (station, path_key, eff)；表键 =
    (body_type, station, path_key, eff)。行形状七元组：
    (p50_sec, mean_sec, p25_sec, p75_sec, n_cars, n_events, n_censored)，n = row[4]。
    空 dict（缺表回退）/全层缺/门槛不过 → None，调用方落回基线分支。"""
    for m in _model_tiers(model):
        row = path_rem.get((m,) + key)
        if row is not None and row[4] >= min_n:
            return row[1] if mode == "shift" else row[0]
    return None

# ================= 物理常量四集合（单一事实源 = 本模块，W3 import；值与 Doc14 §5 逐字一致） =================

# 1. 通用出环物理工位集合（双环通用解冻网关：三线网关组、注蜡走廊与出站口全集，共 37 站）
UNIVERSAL_EXIT_STATIONS: frozenset = frozenset({
    # 1. 三线报交物理网关组与直接移载站
    '25IS010', '25IS110', '25IS210', '25IS365', '25IS395', '25IS460',
    # 2. 注蜡与总装主干支路 A (32IS010 系)
    '32IS010', '32IS230', '32IS408', '33IS005', '33IS025',
    '35IS025', '35IS045', '35IS050',
    # 3. 总装并行支路 B (32IS015 / 42IS 系，实测高频补漏站)
    '32IS015', '32IS130', '32IS406', '34IS230', '34IS340',
    '35IS075', '35IS080', '41IS315',
    '42IS050', '42IS210', '42IS230', '42IS245', '42IS455',
    # 4. 高频交接与出站走廊必经站
    'L3ATK11IS01', 'L3ATK11IS02', 'K3IS055', 'K3IS140', 'K3IS230',
    'K2IS055', 'K2IS075', 'K1IS135', '1J440RB', '09IS360',
})

# 2. 黑顶二喷在线准入白名单（报交入口簇 6 站 88.1% + 打磨返修线 4 站 10.8%，含 14IS120）
BLACKTOP_ONLINE_WHITELIST: frozenset = frozenset({
    '24IS185', '24IS115', '22IS170', '23IS170', '23IS110', '22IS110',
    '14IS120', '14IS065', '13IS065', '15IS065',
})

# 3. 一喷喷房前排队缓存线（黑顶假首发闪现高发区）
SPRAY_QUEUE_BLACKLIST: frozenset = frozenset({'14IS260', '13IS260'})

# 4. 面漆烘房出口站（黑顶物理前置门槛；Doc14 勘误：20IS010 移出 = 2 线储存线入口，
#    紧随 17IS305 中位间隔 46s，实测 0 辆次早于三出口——W4.0c 留痕）
OVEN_OUT_STATIONS: frozenset = frozenset({'16IS305', '17IS305', '18IS345'})

# 5. 出环守卫站（Doc14 v1.4 R3'，2026-10-06 W4.4c (α)）：三线通往注蜡/总装的物理交接出口
#    = 净化窗三站（sqlbase.tmp_loop_bounds 的 t_rw_end/t_bt_end 站集，镜像离线语义）。MDS 139 位
#    出环后残留不清除（实测 2026-09 全窗：返修车 96% / 黑顶车 45%）→ 在线状态机以本站集
#    感知「已出环」，R3'/R2.4 守卫将残留位冻结为主线 '0'。
LOOP_EXIT_GATEWAYS: frozenset = frozenset({'25IS010', '25IS110', '25IS210'})


def resolve_main(table: dict, station: str, model: str, min_n: int = MIN_N) -> Optional[float]:
    """W1 主分布两级回退：(station, model) → (station, 'ALL')；行尾 n < min_n 视为不可用。"""
    for m in (model, ALL):
        row = table.get((station, m))
        if row is not None and row[-1] >= min_n:
            return row[0]
    return None


def _row_n(table: dict, key: tuple, min_n: int):
    row = table.get(key)
    if row is not None and row[-1] >= min_n:
        return row
    return None


def resolve_rem_row(table: dict, station: str, model: str) -> Optional[tuple]:
    """rem 表行 (p50, mean, p90, n) 三层回退（车型→前缀→ALL，行尾 n≥MIN_N）。

    CDF 概率命中专用（工单 B，2026-11-05）：需 p50/p90 定 sigma，与 rem 点值同一条
    回退链（复用 _model_tiers/_row_n，不另抄一份层级解析）。
    缺失 → None（调用方 cdf_hit_prob 自有回退到点值）。
    """
    for m in _model_tiers(model):
        row = _row_n(table, (station, m), MIN_N)
        if row is not None:
            return row
    return None


def resolve_cohort_p50(cohort: dict, station: str, model: str,
                       lineprob: dict, week: str) -> Optional[float]:
    """① 线别 cohort 混合：P50 = w08·P50_08 + w09·P50_09。
    各 cohort P50 走 model→ALL 回退（n≥COHORT_MIN_N）；线概率走 (model, week) → (model, WEEK_ALL)
    → (ALL, week) → (ALL, WEEK_ALL)（n≥LINEPROB_MIN_N）。任一缺失 → None（调用方回退 W1 主分布）。
    非后见：线概率用过去 8 周学出（Task 3），不是该车自己的实际走线。
    """
    if not cohort:
        return None

    def c50(coh):
        for m in (model, ALL):
            row = _row_n(cohort, (station, coh, m), COHORT_MIN_N)
            if row is not None:
                return row[0]
        return None

    p50_08, p50_09 = c50("08"), c50("09")
    if p50_08 is None or p50_09 is None:
        return None
    w08 = None
    for m in (model, ALL):
        for wk in (week, WEEK_ALL):
            row = _row_n(lineprob, (m, wk), LINEPROB_MIN_N)
            if row is not None:
                w08 = row[0]
                break
        if w08 is not None:
            break
    if w08 is None:
        return None
    return w08 * p50_08 + (1.0 - w08) * p50_09


def resolve_p(fut_week: dict, fut_all: dict, station: str, model: str,
              week: str) -> tuple:
    """② 周度 p：(station, model, week) n≥P_WEEK_MIN_N → 用；否则 fut_all (station, model)
    （model→ALL 回退，行 n≥30，与 W1 resolve 默认门槛一致）；全缺 → (0.0, 0.0)。"""
    if fut_week:
        for m in (model, ALL):
            row = _row_n(fut_week, (station, m, week), P_WEEK_MIN_N)
            if row is not None:
                return row[0], row[1]
    if fut_all:
        for m in (model, ALL):
            row = _row_n(fut_all, (station, m), MIN_N)
            if row is not None:
                return row[0], row[1]
    return 0.0, 0.0


def estimate_event(t: int, station: str, flag: str, model: str, week: str,
                   tables: dict, comp_excl: frozenset = frozenset()
                   ) -> tuple:
    """单事件 ETA（W1 直接估计器 v2）。返回 (eta 绝对秒|None, used_cohort bool)。

    flag ∈ {1,2} → 环分布 P50（model→ALL，n≥30）；不加补偿（已在环内），不走 cohort。
    flag = 0 → 主分布 P50：① 先试 cohort 混合（缺 → W1 rem 表）
              + 补偿 p1·L1 + p2·L2（② 周度 p；⑥b (model,station) ∈ comp_excl → 补偿 = 0）。
    L1/L2 走 loop_dur model→ALL（n≥30），缺 → 0。
    """
    if flag in ("1", "2"):
        base = None
        for m in (model, ALL):
            row = tables["loop_rem"].get((station, flag, m))
            if row is not None and row[-1] >= MIN_N:
                base = row[0]
                break
        if base is None:
            return None, False
        return t + int(round(base)), False

    used_cohort = False
    base = resolve_cohort_p50(tables.get("cohort"), station, model,
                              tables.get("lineprob"), week)
    if base is not None:
        used_cohort = True
    if base is None:
        base = resolve_main(tables["rem"], station, model)
    if base is None:
        return None, used_cohort

    p1 = p2 = 0.0
    if (model, station) not in comp_excl:
        p1, p2 = resolve_p(tables.get("fut_week"), tables.get("fut_all"),
                           station, model, week)

    def ld(flagc):
        for m in (model, ALL):
            row = tables["loop_dur"].get((flagc, m))
            if row is not None and row[-1] >= MIN_N:
                return row[0]
        return 0.0

    eta = t + int(round(base + p1 * ld("1") + p2 * ld("2")))
    return eta, used_cohort


def quality_mark(quality: dict, model: str, station: str) -> str:
    """⑤ 质量标记：未标记默认 'ok'。mark ∈ ok/low_n/mixed/both。"""
    return quality.get((model, station), "ok")


# ================= W4.3a 双环统一在线引擎（Doc14 §5 逐字 + docs/15 §0.2） =================

def _model_tiers(model: str) -> list:
    """层级回退序列：车型 → 平台前缀 LEFT(model,2) → ALL（与 W1 学习侧三层行对齐）。
    model 为空/'ALL' → 仅 ('ALL',)；len<2 的车型无意义前缀层。"""
    tiers = []
    if model and model != ALL:
        tiers.append(model)
        if len(model) >= 2:
            tiers.append(model[:2])
    tiers.append(ALL)
    return tiers


def resolve_effective_flag(station: str, flag137: str, flag139: str,
                           passed_oven: bool, loop_exited: bool = False) -> str:
    """双环统一在线物理状态机解析器（Doc14 §5，v1.4 出环守卫修订）。纯函数。

    R1：station ∈ 37 站通用出环网关 → 强制解冻 '0'（优先级最高；解冻后按车型干净基线行预测）；
    R2：139=2 四重防护：2.1 单色车（137≠1，含 '-' 缺失）→ '0'；2.2 一喷排队缓存线且未出炉 → '0'；
        2.3 未出烘房且不在白名单 → '0'；2.4 出环守卫（v1.4）：loop_exited → '0'——
        出炉/白名单防御只护未出炉态，出环后车恒已出炉（防御穿透）且真库实测 45% 黑顶车
        出环后 raw '2' 残留（agy-2 审核纠偏 1，2026-10-06）；否则 '2'；
    R3'：139=1 且未出环（loop_exited=False）→ '1'（打磨站集中度 97.12%）；139=1 且出环 → '0'——
        raw 位出环后残留不清除（实测返修车 96%），把离线净化窗语义 [首 raw-1, 25IS 出口]
        镜像回在线（Doc14 v1.4，2026-10-06 W4.4c (α)）；
    其余 '0'。

    loop_exited 缺省 False = 旧语义（DUAL_RING=0 回滚路径 / 静态 effective_flag 直通 / 既有单测不变）。
    """
    if station in UNIVERSAL_EXIT_STATIONS:
        return '0'
    if flag139 == '2':
        if flag137 != '1':
            return '0'
        if station in SPRAY_QUEUE_BLACKLIST and not passed_oven:
            return '0'
        if not passed_oven and station not in BLACKTOP_ONLINE_WHITELIST:
            return '0'
        if loop_exited:
            return '0'
        return '2'
    if flag139 == '1':
        return '0' if loop_exited else '1'
    return '0'


def resolve_hierarchical(table: dict, key: tuple, model: str, mode: str,
                         min_n: int = MIN_N) -> Optional[float]:
    """三层回退（车型 → 平台前缀 → ALL，行尾 n≥min_n）；mode 消费列：
    vehicle → row[0]（P50/l）；shift → row[1]（mean/l_mean）。非 shift 一律按 vehicle 取（防误用）。"""
    for m in _model_tiers(model):
        row = table.get(key + (m,))
        if row is not None and row[-1] >= min_n:
            return row[1] if mode == 'shift' else row[0]
    return None


def resolve_expected_delay(tables: dict, station: str, model: str,
                           mode: str) -> Optional[int]:
    """doc10 净延误专用解析器（双审 agy 建议 3）：车型 → 前缀 → ALL → None；
    双人群双门槛（n_fut≥30 且 n_clean≥30，缺一降层）；显式列索引：
    两档均 → row[1]=delay_p50_s（mode 参数保留契约显式性，两档取值语义相同）。
    W4.4b 修订（2026-10-06）：shift 档原 → row[0]=delay_mean_s，G2 阈值计数实测
    （D 臂 20.78%/−20.78% 低估；cc 独立重跑复现 + agy-2 交叉一致）证伪 doc10 §2.1
    「班次级加法无偏」假设——延误分布肥尾右偏（mean ≫ p50），mean 列把 ETA 系统性推晚，
    有偏阈值计数下班次产量低报；p50 臂（b 实验）= 10.60%/+0.71% ≈无偏。mean 列留表内仅诊断。
    统一引擎 / predictor / dashboard 三处调用点必须走此函数，禁止行内解析。"""
    table = tables.get("expected_delay") or {}
    for m in _model_tiers(model):
        row = table.get((station, m))
        if row is not None and row[2] >= DELAY_MIN_N and row[3] >= DELAY_MIN_N:
            return int(row[1])  # 两档均消费 delay_p50_s（W4.4b 2026-10-06）
    return None


def resolve_expected_delay_shift(tables: dict, station: str, model: str,
                                 shift: str) -> Optional[int]:
    """W4.4h 班次型档净延误解析（DSS_SHIFT_TIER_DELAY=1 消费）：车型 → 前缀 → ALL → None；
    与 resolve_expected_delay 同纪律（显式列索引：row[1]=delay_p50_s；双人群双门槛
    n_fut≥30 且 n_clean≥30，缺一降层）；键 = (station, model, shift)，shift ∈ {'DAY','MID'}。
    缺行/门槛不过/表缺失（空 dict）→ None，调用方回退共享行（不猜数纪律；
    回退路径与开关 off 完全一致 = 零漂移）。"""
    table = tables.get("expected_delay_shift") or {}
    for m in _model_tiers(model):
        row = table.get((station, m, shift))
        if row is not None and row[2] >= DELAY_MIN_N and row[3] >= DELAY_MIN_N:
            return int(row[1])
    return None


def entry_shift_of(ts) -> str:
    """W4.4h 入口事件班次归属（固定带，计划无关，纯函数）：
    DAY = [04:45, 16:30)，MID = [16:30, 次日 04:45)——与 shifts.py 归属窗同口径
    （日班窗末 16:30 含 30min 交班尾；提早开工 04:45–正式开班计日班）；低谷尾隙
    （中班窗末, 04:45）并入 MID 尾（事件量可忽略，固定带无空档）。
    ts 必须 aware（Asia/Shanghai 工厂时）；返回 'DAY'/'MID'。"""
    m = ts.hour * 60 + ts.minute
    return "DAY" if 4 * 60 + 45 <= m < 16 * 60 + 30 else "MID"


def shift_tier_delay_enabled() -> bool:
    """DSS_SHIFT_TIER_DELAY 门（W4.4h，2026-10-07 用户拍板）：=1 → 统一引擎 delay 优先
    查班次型档行（expected_delay_shift，入口事件班次归属）；缺行/门槛不过回退共享行；
    默认 0 = 现状（共享行，零漂移）。仅影响 estimate_event_unified/estimate_for_replay
    的 DUAL_RING=1 路径；旧引擎路径不消费。"""
    return _strict01("DSS_SHIFT_TIER_DELAY", 0) == 1


def u3_pl_weighted_delay_enabled() -> bool:
    """DSS_U3_PL_WEIGHTED_DELAY 门（U3 上游班次预测修法，2026-11-01 agy 提案/pi×cc×agy 双审）：
    =1 → 主线 eff='0' 分支的净延误改加暴露加权延误（U3）= 期望延误 delay_p50 × 进环暴露度 p_loop=p1+p2
    （即 delay×(p1+p2)），让不进环的 ~85% 正常车卸下延误包袱、消除二值完工门非对称截断低估。
    定性 = 机制动机 + 量纲巧合型工程近似（非严格概率推导）：期望延误 delay_p50=p1×(条件延误 p50_diff)
    已含一次 p1，U3（暴露加权延误）再乘 (p1+p2) 系针对二值门非线性截断的补偿性多折（积分泰勒展开下严格等效延误应为
    p×上游可完工窗宽 ~2h，U3 借数值相近的期望延误 delay_p50~1.7h 充当窗宽标尺），regime 切换/学表重训后
    p1 或 Δ 变动会使巧合失效（p1 翻倍→延误暴涨 4 倍），须与双分支软计数（U4_true）对拍重验。
    仅 mode='shift'（班次二值计数）生效、mode='vehicle'（dashboard 单车 ETA）不折小；
    默认 0 = 零 diff（期望延误 delay_p50 全额加，现网基线逐位不变）。"""
    return _strict01("DSS_U3_PL_WEIGHTED_DELAY", 0) == 1


def rem_p50_calib_enabled() -> bool:
    """DSS_REM_P50_CALIB 门（docs/28 票3 上游 hit_up 低估校准，2026-11-10 段生存配套）：
    =1 → 统一引擎 shift（班次计数）模式下 rem 族（rem 三层回退 / loop_rem / loop_dur 兜底 /
    2D 链原表兜底）消费 p50 列（row[0]）而非 mean 列（row[1]）。mode='vehicle'
    （dashboard 单车 ETA）不受影响（vehicle 本就消费 row[0]）；delay 不受影响
    （两档本就消费 delay_p50_s，W4.4b）；cohort 混合本就消费 p50（resolve_cohort_p50）。
    根因（agy 审计 09 PART 4，KW42 11 班实测）：上游站 rem mean 右偏（mean/p50 = 1.45~3.34x）
    把刚过站活车（gap 中位 0.03~0.96h）rem 拉大，硬阈值 r=α·budget/rem 把 +53.91 台/班
    真实完工车截 0（上游低估 −28.55 台/班，32 站口径）；段内修复与本校准必须配套上线，
    单独修任一侧打破正负抵消、破门（docs/28 §0/§2 核心约束）。
    仅统一引擎（DUAL_RING=1 路径）生效；旧引擎/ND retrofit 回滚路径不消费 = 零漂移。
    默认 0 = 零 diff（mean 列消费逐位不变，现网基线逐位不变）。"""
    return _strict01("DSS_REM_P50_CALIB", 0) == 1


def dss_2d_gate_enabled() -> bool:
    """DSS_2D_GATE_ENABLED 门（工单A 137位×紫色支线二维门控，消费侧）：
    =1 → 主线 eff='0' 分支按象限解析 base（2D 服务链：cohort_2d 抢占 → rem_2d → 前缀 → 原表），
    direct（Q1）短路原路径（零 diff 成构造性质）。默认 0 = 零 diff（门控分支不执行，
    全象限逐位等于现状基线）。
    须与学习侧 DSS_2D_LEARN_ENABLED 配套 + 6 表 set_id 校验：消费侧校验 6 表 set_id
    一致且 = dim_2d_meta 的 active set_id，不一致 → 拒绝门控（自动回 direct）+ 告警。
    step 1：分支定义已接入，2D 查表未接线（resolve_2d_base 返 None → 落原路径 = 零 diff）。"""
    return _strict01("DSS_2D_GATE_ENABLED", 0) == 1


def dss_2d_segmented_enabled() -> bool:
    """DSS_2D_SEGMENTED_ENABLED 开关（T7 分段灰度）：=1 → resolve_2d_base 用站级 vol/post 分段组合
    （combine_2d_segmented，替代整段 rem_2d 链）；默认 0 = 现状（整段 rem_2d 链，零漂移）。"""
    return _strict01("DSS_2D_SEGMENTED_ENABLED", 0) == 1


def resolve_quadrant(flag137: Optional[str], model: str,
                     purple_whitelist: set) -> str:
    """工单A 二维门控象限路由（纯函数，唯一新缝）。

    键 = 137位（flag137，双色黑顶环前标志）× 紫白名单（学习派生，经 1L360RB 的
    body_type，guard: share≥0.9 ∧ (n_360≥30 ∨ n_cars<30)）。Q1 direct（137=0 非紫，不进门控）/
    Q2 purple（137=0 紫）/ Q3 two_color（137=1 非紫）/ Q4 two_color_purple（137=1 紫）。
    flag137/model 在线已有（VehicleState.flag_137 / MDS_DATA 137位），零新在线字段
    （N10 砍 entry_station 管道）。返回 'direct'/'purple'/'two_color'/'two_color_purple'。
    P2-1：flag137 is None（无 137 位信息）→ 恒 'direct'（不进门控，零 diff 保证不依赖紫行恒 0）。
    """
    if flag137 is None:
        return 'direct'
    is_two_color = (flag137 == '1')
    is_purple = (model in purple_whitelist) if purple_whitelist else False
    if is_two_color and is_purple:
        return 'two_color_purple'
    if is_two_color:
        return 'two_color'
    if is_purple:
        return 'purple'
    return 'direct'


def _cohort_2d_p50(cohort_2d: dict, station: str, model: str, quad: str,
                   coh: str) -> Optional[float]:
    """2D cohort 逐 cohort model→ALL（n≥COHORT_MIN_N）。缺 → None。"""
    for m in (model, ALL):
        row = _row_n(cohort_2d, (station, m, coh, quad), COHORT_MIN_N)
        if row is not None:
            return row[0]
    return None


def _cohort_2d_p50_segmented(cohort_seg: dict, station: str, model: str, quad: str,
                             coh: str) -> Optional[float]:
    """T3 分段 cohort 查找（vol/post cohort 表，键=(station, model, cohort, quadrant)）。
    车型→ALL（n≥COHORT_MIN_N）。防 cohort 抢占绕过分段（cc P0-3）。缺 → None。"""
    for m in (model, ALL):
        row = _row_n(cohort_seg, (station, m, coh, quad), COHORT_MIN_N)
        if row is not None:
            return row[0]
    return None


def _lineprob_2d_w08(lineprob_2d: dict, model: str, quad: str) -> Optional[float]:
    """2D 线概率 w08 model→ALL（n≥LINEPROB_MIN_N）。缺 → None。"""
    for m in (model, ALL):
        row = _row_n(lineprob_2d, (m, quad), LINEPROB_MIN_N)
        if row is not None:
            return row[0]
    return None


def resolve_2d_base(tables: dict, quad: str, station: str, model: str,
                    mode: str, week: str) -> tuple:
    """工单A 2D 服务链 base 解析（step 3 接线；N4 学-服链一致不变量）。

    链 = COALESCE(
        cohort_2d 抢占[双 cohort 齐全 + 逐 cohort model→ALL + w08 model→ALL 加权],
        rem_2d 车型(n≥30), rem_2d 前缀(n≥30),
        原 dim_remaining_time(车型→前缀→ALL))
    —— 与学习侧 _base2d_cte 逐位一致。回退链终点 = 原表（不用 2D ALL 当兜底）。
    返回 (base 秒|None, used_cohort bool, fell_to_original bool)：
      - used_cohort=True → cohort_2d 抢占命中；
      - fell_to_original=True → 落到原 dim_remaining_time（2D rem 无行）。
    """
    # T7：分段开关开 → 用站级 vol/post 分段组合（替代整段 rem_2d 链）；miss 回退旧链（构造性零漂移）
    if dss_2d_segmented_enabled():
        vol_2d = tables.get('vol_2d') or {}
        post_2d = tables.get('post_2d') or {}
        seg_map = tables.get('seg_map') or {}
        gw = tables.get('gateway_station') or '25IS110'  # P1-3：vol 站 post 段默认取主流网关 110（93% 车走 110；010 少数 3.3k 偏 0.82h 可接受）
        if vol_2d and post_2d and seg_map:
            # P1-2 分段 cohort 抢占（防 46-64% 被整段 cohort 绕过）：按 seg_map 判段，双 cohort 齐全 + w08 加权
            seg = seg_map.get(station)
            if seg is not None:
                cv = _cohort_2d_p50_segmented(tables.get('cohort_vol_2d') or {}, station, model, quad, '08')
                cv9 = _cohort_2d_p50_segmented(tables.get('cohort_vol_2d') or {}, station, model, quad, '09')
                w08 = _lineprob_2d_w08(tables.get('lineprob_2d') or {}, model, quad)
                if w08 is None:
                    w08 = 0.5
                if seg == 'vol':
                    # 网关前站 = vol 段双 cohort[站] 加权 + post[网关] 段双 cohort 加权
                    cp = _cohort_2d_p50_segmented(tables.get('cohort_post_2d') or {}, gw, model, quad, '08')
                    cp9 = _cohort_2d_p50_segmented(tables.get('cohort_post_2d') or {}, gw, model, quad, '09')
                    if None not in (cv, cv9, cp, cp9):
                        return (w08 * cv + (1.0 - w08) * cv9 + w08 * cp + (1.0 - w08) * cp9), True, False
                else:  # 'post'（含网关站）= 仅 post 段双 cohort[站] 加权（post 站用自身站的 post cohort，非网关）
                    cp = _cohort_2d_p50_segmented(tables.get('cohort_post_2d') or {}, station, model, quad, '08')
                    cp9 = _cohort_2d_p50_segmented(tables.get('cohort_post_2d') or {}, station, model, quad, '09')
                    if cp is not None and cp9 is not None:
                        return w08 * cp + (1.0 - w08) * cp9, True, False
            rem_seg, reason = combine_2d_segmented(vol_2d, post_2d, seg_map, gw, station, model, quad)
            if rem_seg is not None:
                return rem_seg, False, (reason != 'ok_vol' and reason != 'ok_post')
    # ① cohort_2d 抢占（双 cohort 齐全 + 逐 cohort model→ALL + w08 加权）
    c08 = _cohort_2d_p50(tables.get('cohort_2d') or {}, station, model, quad, '08')
    c09 = _cohort_2d_p50(tables.get('cohort_2d') or {}, station, model, quad, '09')
    if c08 is not None and c09 is not None:
        w08 = _lineprob_2d_w08(tables.get('lineprob_2d') or {}, model, quad)
        if w08 is None:
            w08 = 0.5  # 与学习侧 _base2d_cte w08 COALESCE(model, ALL, 0.5) 一致
        return w08 * c08 + (1.0 - w08) * c09, True, False
    # ② rem_2d 车型 → 前缀（n≥30；不用 2D ALL）
    for m in _model_tiers(model)[:-1]:
        row = _row_n(tables.get('rem_2d') or {}, (station, m, quad), MIN_N)
        if row is not None:
            return row[0], False, False
    # ③ 原 dim_remaining_time 兜底（车型→前缀→ALL）
    base = resolve_hierarchical(tables['rem'], (station,), model, mode)
    if base is not None:
        return base, False, True
    return None, False, False


def _seg_p50(table: dict, station: str, model: str, quad: str,
             min_n: int = MIN_N) -> Optional[int]:
    """T1 分段表站级 p50 查找（车型→前缀 层，不用 ALL；n≥min_n 门槛）。
    table 键 = (station, model, quadrant)，值 = (p50_s, n)。缺行/门槛不过 → None。"""
    for m in _model_tiers(model)[:-1]:
        row = table.get((station, m, quad))
        if row is not None and row[1] >= min_n:
            return int(row[0])
    return None


def combine_2d_segmented(vol_table: dict, post_table: dict, seg_map: dict,
                         gateway_station: str, station: str, model: str,
                         quad: str, min_n: int = MIN_N) -> tuple:
    """T1 分段组合纯函数（cc P0-5：站级 vol/post，非单值）。

    组合规则（消费侧不重建网关，只查 seg_map 静态映射）：
      - 网关前站（seg_map[station]='vol'）：rem = vol(站→网关) + post(网关→出口)
      - 网关及之后站（seg_map[station]='post'）：rem = post(站→出口)
    回退（任何 miss 不许用另一段顶替，cc P1-2）：
      - seg_map miss → 回退旧链（reason='miss_seg'）
      - vol miss（含 post[gateway] miss）→ 回退旧链（reason='miss_vol'）
      - post miss → 回退旧链（reason='miss_post'）
      - 禁止 post-only 回退（少 vol p50 19-35h，系统性偏早）
    返回 (rem_s|None, reason str)；None = 调用方回退旧 resolve_2d_base 链。
    reason ∈ {'ok_vol','ok_post','miss_seg','miss_vol','miss_post'}。
    """
    seg = seg_map.get(station)
    if seg is None:
        return None, 'miss_seg'
    if seg == 'vol':
        v = _seg_p50(vol_table, station, model, quad, min_n)
        p = _seg_p50(post_table, gateway_station, model, quad, min_n)
        if v is None or p is None:
            return None, 'miss_vol'
        return v + p, 'ok_vol'
    # seg == 'post'（含网关站）
    p = _seg_p50(post_table, station, model, quad, min_n)
    if p is None:
        return None, 'miss_post'
    return p, 'ok_post'


def resolve_expected_delay_2d(tables: dict, station: str, model: str,
                              quad: str) -> Optional[int]:
    """工单A 2D 站级净延误解析：车型 → 前缀 → ALL → None（不回退原 delay 表）。
    与 resolve_expected_delay 同纪律（显式列索引 row[1]=delay_p50_s；双人群双门槛
    n_fut≥30 且 n_clean≥30）。键 = (station, model, quadrant)。缺行/门槛不过/空表 → None，
    调用方回退 0（P2-③：不跨到原 delay 表——2D delay 与 2D rem 同批，跨原表会 F1 双计）。"""
    table = tables.get('delay_2d') or {}
    for m in _model_tiers(model):
        row = table.get((station, m, quad))
        if row is not None and row[2] >= DELAY_MIN_N and row[3] >= DELAY_MIN_N:
            return int(row[1])
    return None


def resolve_expected_delay_shift_2d(tables: dict, station: str, model: str,
                                    shift: str, quad: str) -> Optional[int]:
    """工单A 2D 班次型档净延误解析：车型 → 前缀 → ALL → None。键 = (station, model, shift, quadrant)。
    与 resolve_expected_delay_shift_2d 同纪律。缺行/门槛不过/空表 → None。"""
    table = tables.get('delay_shift_2d') or {}
    for m in _model_tiers(model):
        row = table.get((station, m, shift, quad))
        if row is not None and row[2] >= DELAY_MIN_N and row[3] >= DELAY_MIN_N:
            return int(row[1])
    return None


def estimate_event_unified(t: int, station: str, flag137: Optional[str],
                           flag139: Optional[str], model: str, week: str,
                           tables: dict, mode: str = 'vehicle',
                           passed_oven: bool = False,
                           comp_excl: frozenset = frozenset(),
                           effective_flag: Optional[str] = None,
                           loop_exited: bool = False,
                           entry_shift: Optional[str] = None,
                           skiddest: str = "") -> tuple:
    """统一单车 ETA 与班次产量在线推断核心函数（Doc14 §5 语义 + W2 既有 week/comp_excl 超集参数）。

    W5 第三层（docs/27 §P3 Task 3.1/3.2）：skiddest（MDS_DATA 切片 5 字符目标位码，
      默认 '' = 零漂移）+ DSS_PATH_PRIOR_ENABLED=1 → 准入码查路径先验
      （resolve_path_hierarchical 三层回退 + N≥10 门），命中 → rem = raw 剩余秒且
      delay=0（D3：端到端分布，前决策缺口由码自解决，同分支 A 环分布不加 delay 语义）；
      G1 穿透组（哨兵/域外码/域关/EFF0_NEVER eff=0）显式跳过、miss 亦落回既有分支逐位不变。
      严禁在本函数内除 α（单消费点铁律，α 只在 predict() 缩一次）。

    W4.4h（2026-10-07）：entry_shift（'DAY'/'MID'/None = 入口事件班次归属，
      eta_v2.entry_shift_of 派生）+ DSS_SHIFT_TIER_DELAY=1 → delay 优先班次型档行
      （resolve_expected_delay_shift），缺行/门槛不过回退共享行；
      开关 off 或 entry_shift=None → 与 W4.4h 前逐位一致（零漂移）。
    返回 (eta 绝对秒|None, used_cohort bool)，与旧入口同形状。

    eff = effective_flag if effective_flag is not None \
        else resolve_effective_flag(station, flag137, flag139, passed_oven, loop_exited)
    ⚠️ loop_exited（Doc14 v1.4，W4.4c (α)）= 出环守卫信号（池状态 VehicleState.loop_exited /
      单车 CLI 25IS 出口轨迹派生）：139='1'/'2' 出环后残留位 → 主线 '0'；缺省 False = 旧语义。
      仅全状态机路径消费（effective_flag=None）；effective_flag 直通路径不消费（净化 flag 已含窗语义）。
    ⚠️ effective_flag = 离线净化 flag 直通通道（双审 agy 阻断项 3 修复）：
      02_replay_shift 回放端 / 单测端传 tmp_ev_base 已净化 flag（'0'/'1'/'2'），跳过在线状态机——
      离线净化打标即真值，在线状态机是其无状态镜像；若回放端改传 raw 137/139 + passed_oven，
      缺 137 位会把纯净黑顶（fl='2'）全部误杀回 '0'，G2 门判失真。在线端（predictor）恒传 None 走全状态机。
    分支 A（eff ∈ {'1','2'}）：rem = 环内剩余（车型→前缀→ALL，n≥30；vehicle→P50/shift→mean）；
      缺 → loop_dur L 兜底（同回退；vehicle→l/shift→l_mean）；再缺 → (None, False)。
      C8：loop_rem/loop_dur 训练目标为 station→exit（含网关后主线段），eta = t + round(rem) 不叠加任何项。
    分支 B（eff == '0'）：base = ① 线别 cohort 混合（与旧引擎同机制，model→ALL）
      → 缺则 rem 三层回退；base 缺 → (None, used_cohort)。
      delay = 0（station ∈ 37 站通用出环后）否则：W4.4h shift 档（DSS_SHIFT_TIER_DELAY=1
      ∧ entry_shift 非 None）优先 resolve_expected_delay_shift → 回退 resolve_expected_delay
      （缺 → 0）；新表替代旧 p×L1+p×L2（doc10 合流日语义）；comp_excl 参数仅旧路径消费，本函数不消费。
    α 不在本函数消费（消费点 rem/α 单次，doc10 L121 / 双审 B10，无双重缩放）。
    票3 上游校准（DSS_REM_P50_CALIB，docs/28，2026-11-10）：=1 时 shift 模式 rem 族
    （rem/loop_rem/loop_dur/2D 链原表兜底）改消费 p50 列（rem_mode 映射，见下）；
    与段内 seg 生存修复配套上线（打破正负抵消会破门）；off 逐位不变。
    """
    eff = effective_flag if effective_flag is not None \
        else resolve_effective_flag(station, flag137, flag139, passed_oven, loop_exited)
    # 票3 上游校准（docs/28）：shift 计数模式 rem 族 mean→p50（根因 = mean 右偏拉大 rem、
    # 硬阈值把真实完工车截 0；delay/cohort 混合本就 p50，不重复校准）。vehicle 模式不映射
    # （本就消费 row[0]=p50/l，映射是恒等）。
    rem_mode = 'vehicle' if (mode == 'shift' and rem_p50_calib_enabled()) else mode

    # W5 第三层路径先验（准入 → 查表 → 命中 raw 秒 + delay=0；miss/不可准入/开关 off → 既有分支）
    if path_prior_enabled() and skiddest \
            and path_prior_admissible(skiddest, eff, path_prior_domains()):
        rem_path = resolve_path_hierarchical(
            tables.get("path_rem") or {}, (station, skiddest, eff), model, mode)
        if rem_path is not None:
            return t + int(round(rem_path)), False

    if eff in ('1', '2'):
        rem = resolve_hierarchical(tables['loop_rem'], (station, eff), model, rem_mode)
        if rem is None:
            rem = resolve_hierarchical(tables['loop_dur'], (eff,), model, rem_mode)
        if rem is None:
            return None, False
        return t + int(round(rem)), False

    used_cohort = False
    fell_to_original = False
    # 工单A 2D 门控（step 3：2D 服务链接线——非 direct 走 resolve_2d_base（cohort_2d→rem_2d→原表），
    # direct（Q1）短路原路径（零 diff 成构造性质））
    quad = resolve_quadrant(flag137, model, tables.get('purple_whitelist') or frozenset()) \
        if dss_2d_gate_enabled() else 'direct'
    # 工单A P1 护栏（稳定性分类器）：nonstable/unknown/缺失 → 2D 行不用，回退原路径（防 +45h/-187h 离谱值）；
    # stable → 走 2D 链（B1 改善后续做）。空 model_stability 表 = 无护栏（全走 2D 链，零漂移）。
    if quad != 'direct':
        _stab = tables.get('model_stability') or {}
        if _stab and _stab.get((quad, model)) != 'stable':
            quad = 'direct'
    if quad != 'direct':
        base, used_cohort, fell_to_original = resolve_2d_base(
            tables, quad, station, model, rem_mode, week)
    else:
        # direct（Q1）：原路径（零 diff）
        base = resolve_cohort_p50(tables.get('cohort'), station, model,
                                  tables.get('lineprob'), week)
        if base is not None:
            used_cohort = True
        if base is None:
            base = resolve_hierarchical(tables['rem'], (station,), model, rem_mode)
    if base is None:
        return None, used_cohort

    if station in UNIVERSAL_EXIT_STATIONS:
        delay = 0.0
    else:
        delay = None
        if quad != 'direct':
            # 工单A 2D delay 侧（P2-③：同批路由 delay_2d/_shift_2d，防 F1 与 2D rem base 双计）
            if shift_tier_delay_enabled() and entry_shift is not None:
                delay = resolve_expected_delay_shift_2d(tables, station, model, entry_shift, quad)
            if delay is None:
                delay = resolve_expected_delay_2d(tables, station, model, quad)
        else:
            if shift_tier_delay_enabled() and entry_shift is not None:
                delay = resolve_expected_delay_shift(tables, station, model, entry_shift)
            if delay is None:
                delay = resolve_expected_delay(tables, station, model, mode)
        if delay is None:
            delay = 0.0
        if u3_pl_weighted_delay_enabled() and mode == 'shift':
            # U3（暴露加权延误 = 期望延误 delay_p50 × 进环暴露度 p_loop）：缩放在完整 delay 解析（含 shift-tier/共享行/None→0 回退）之后，
            # 天然统一覆盖且保留回退语义；resolve_p 显式锁 WEEK_ALL 全窗（与期望延误 delay_p50 的全窗学习人群一致，
            # 不透传滚动 week——fut_week 仅 W33~W38，窗内周回测会静默用周度 p 漂移）。
            p1, p2 = resolve_p(tables.get('fut_week'), tables.get('fut_all'),
                               station, model, WEEK_ALL)
            delay = (p1 + p2) * delay
    eta = t + int(round(base + delay))
    return eta, used_cohort


def _strict01(name: str, default: int) -> int:
    """严格 1/0 解析（§0.5 契约：非法值报错，缺省默认值）。"""
    v = os.environ.get(name)
    if v is None:
        return default
    v = v.strip()
    if v not in ("0", "1"):
        raise ValueError(f"{name} 必须为严格 1/0（D6 回滚门纪律），当前: {v!r}")
    return int(v)


def _dual_ring(explicit: Optional[bool] = None) -> bool:
    """DSS_DUAL_RING 门（D6：默认 1 = 统一引擎生产默认，0 = 旧路径 30 秒回滚）。
    explicit 非 None 时用注入值（单测/调用点显式控制）；否则读环境变量（严格 1/0，§0.5）。"""
    if explicit is not None:
        return bool(explicit)
    return _strict01("DSS_DUAL_RING", 1) == 1


def dual_ring_enabled() -> bool:
    """DSS_DUAL_RING 门公开读（消费点：predictor / dashboard；单测 monkeypatch.setenv）。"""
    return _dual_ring(None)


def use_net_delay_enabled() -> bool:
    """DSS_USE_NET_DELAY 门（§0.5 / 双审 B11）：仅 DUAL_RING=0 时生效
    （1 = 旧引擎消费 expected_delay 替代 p×L，doc10 语义）；DUAL_RING=1 时新引擎恒消费、忽略本参数。"""
    return _strict01("DSS_USE_NET_DELAY", 1) == 1


def estimate_event_net_delay(t: int, station: str, flag: str, model: str, week: str,
                             tables: dict, comp_excl: frozenset = frozenset(),
                             mode: str = 'shift') -> tuple:
    """doc10 retrofit（DUAL_RING=0 + DSS_USE_NET_DELAY=1，G5 双重修正复查项）：
    旧引擎 flag=0 分支的 p×L 补偿 → expected_delay 替代（两档均 → delay_p50_s，W4.4b 修订）；
    flag ∈ {1,2} 环分布路径不动（不加 delay）。base 解析与旧引擎同机制（cohort→rem 两层）；
    comp_excl 豁免位与旧 comp 同门（(model,station) ∈ comp_excl → delay=0）；
    expected_delay 缺 → delay=0。返回 (eta|None, used_cohort)，同旧入口形状。
    """
    if flag in ("1", "2"):
        return estimate_event(t, station, flag, model, week, tables, comp_excl)
    used_cohort = False
    base = resolve_cohort_p50(tables.get("cohort"), station, model,
                              tables.get("lineprob"), week)
    if base is not None:
        used_cohort = True
    if base is None:
        base = resolve_main(tables["rem"], station, model)
    if base is None:
        return None, used_cohort
    delay = 0.0
    if (model, station) not in comp_excl:
        d = resolve_expected_delay(tables, station, model, mode)
        if d is not None:
            delay = float(d)
    return t + int(round(base + delay)), used_cohort


def estimate_for_replay(t: int, station: str, flag_purified: str, model: str,
                        week: str, tables: dict, comp_excl: frozenset = frozenset(),
                        dual_ring: Optional[bool] = None,
                        entry_shift: Optional[str] = None,
                        flag137: Optional[str] = None) -> tuple:
    """回放/影子静态参照共享分发（双审 cc 阻断项 3 修复 → G1 恢复同引擎一致性门）。

    DSS_DUAL_RING=1 → estimate_event_unified(mode='shift', effective_flag=flag_purified 直通，
      跳过在线状态机——回放端不维护 137/passed_oven 轨迹态）；
    DSS_DUAL_RING=0 → DSS_USE_NET_DELAY=1 → doc10 retrofit（p×L → expected_delay，
      §0.5 / B11）；=0 → 旧 estimate_event（comp_excl 语义保持）。两侧同调本分发：
    滚动侧（predictor 静态参照）与静态参照侧（02_shadow_replay L266/L295）差异只来自
    滚动池/α 状态；回滚路径两侧同走旧引擎、门判语义保持。
    W4.4h：entry_shift（'DAY'/'MID'/None）仅透传 DUAL_RING=1 分支（班次型档 delay）；
    ND/旧路径不消费。
    工单A：flag137（默认 None = 零 diff）透传 DUAL_RING=1 分支的二维门控象限解析
    （resolve_quadrant 用 flag137 × 紫白名单）；P2-1：None → 象限恒 direct（resolve_quadrant
    显式短路，与工单A 前逐位一致，不依赖紫行恒 0）。
    """
    if _dual_ring(dual_ring):
        return estimate_event_unified(t, station, flag137, flag_purified, model,
                                      week, tables, mode='shift',
                                      comp_excl=comp_excl,
                                      effective_flag=flag_purified,
                                      entry_shift=entry_shift)
    if use_net_delay_enabled():
        return estimate_event_net_delay(t, station, flag_purified, model, week, tables,
                                        comp_excl)
    return estimate_event(t, station, flag_purified, model, week, tables, comp_excl)
