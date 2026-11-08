# 工单 B — 8h 联合门实现复审（codebuddy，2026-11-08）

> **类型**：实现复审（只读），非研究复审。复审对象＝主 agent 按上一轮《5h 后减速漏判推荐方案复审》选项 2 落地的 8h 联合门（5h OR 8h），核对其是否忠于拍板方案、是否引入回归。

## 红线遵守

- **DB**：本复审自有验证脚本全部 `SELECT` 只读（`SET TIME ZONE 'Asia/Shanghai'`）。按任务书要求运行的法定回放 `replay_m5_w5.py` 原件按其设计会 append 1 行 `dss.dim_replay_log`（预测侧留痕，16:22:12，append-only）及可能的死车审计 `dss.work_alert_log`——均属 AGENTS.md 允许的 `dss` schema 幂等 DDL / append 写入，**未改 `ods/dim/fct/mart/meta` 任何表、未覆盖生产学表**。此写入是回放脚本固有行为，任务书显式要求运行该脚本；特此披露。
- **冻结基线未碰**：`replay_m5_w5.py` 有 P0-1 保护（默认写时间戳文件），本次另设 `DSS_REPLAY_OUT=scratch/_cb_ticketB8_replay.json` 重定向到自有产物；`.scratch/replay_m5_w5.json` md5 开工 / 回放中 / 收尾三次均为 `0e9844477727bad79b9925f250658427`。
- **生产代码未改**：未修改 `predictor.py` / `dashboard.py`（`git diff --stat` 仅主 agent 的 3 文件：`docs/05` +1、`predictor.py` +52/−4、`tests` +63）。
- **审核产物只读**：`scratch/verify_pa8h_1011.py` 仅执行、未编辑；其余主 agent 产物仅读。
- **自有产物**：仅 `scratch/_cb_ticketB8_*` 与本报告。会话期间新增的 `docs/handoff_paint_dss_w6_20261108.md`、`output/w6-t1.1-..._20261109.md` 非本复审产物，未触碰。

---

## 0. 裁定速览

**结论：实现忠于拍板方案，无阻断项，可采纳。** 7 条要求逐条独立核实全部 PASS。另有 1 项 P1 需跟进（非阻断）与 6 项 D 级文档/测试瑕疵。

| 要求 | 结论 | 关键证据 |
|---|---|---|
| 1 p8 正确性 | **PASS** | 独立重算 12/12 逐位相等；`exit_in=EXIT_STATIONS`（上轮站点集 bug 已修）；因果 56d、act≥50、n≥5→None、13:00/00:30 |
| 2 8h 门逻辑 | **PASS** | 日 `dprog8<−0.15` / 中 `e_day<−0.10 且 mprog8<−0.10`；5h 已触发不重评；pred 日 `dprog8` / 中 `e_day` |
| 3 p8 缺失 | **PASS** | 3 种缺失形态 + `A8=100`（兑 p5 必假触发）→ 全部不门控，无 p5 兑底 |
| 4 无回归 | **PASS** | pytest 20/20；法定回放 G2 5.09% / 9-11 PASS / 0 回退；冻结基线 md5 未变；锚点 3~6h 逐位零 diff |
| 5 10-11_mid | **PASS** | 5h mprog=+0.016 不门控 → 8h mprog8=−0.180 门控，pred 337→296.8 |
| 6 测试覆盖 | **PASS（有缺口）** | 4 新测试覆盖 4 主题；6 类边界漏测，但均已由本复审核实正确（覆盖缺口非缺陷） |
| 7 裁定 | **可采纳** | 无阻断项；F1 为拍板/p5 继承的口径缺口，不属实现偏差、不构成回归 |

---

## 1. 复审对象与方法

`git diff`：

```
docs/05-T4详细开发计划.md      |  1 +
spike_w3/predictor.py        | 52 ++++++++++++++++++--
tests/test_w3_plan_anchor.py | 63 +++++++++++++++++++++++
3 files changed, 112 insertions(+), 4 deletions(-)
```

独立性保证：自建 `scratch/_cb_ticketB8_01~05` 五个脚本，**不调用主 agent 的 `_p8`**，用自有 SQL 重算 p8；门控边界用纯内存注入探针；无回归用真实回放 + 逐位对比。所有证据均来自本机实跑，非照抄主 agent 结论。

---

## 2. 要求 1 — p8 正确性（重点：站点集）

### 2.1 站点集 = 生产 EXIT_STATIONS ✓（上轮 B1 bug 已修）

`predictor.py:386` `exit_in = ",".join(f"'{e}'" for e in EXIT_STATIONS)` → `('K3IS140','1J440RB','K2IS075','K1IS135')`（`spike_w3/common.py:41` → `spike_w1/common.py:33`）。`_p8` 用的 `cnt` 闭包（`predictor.py:388-392`）正是用这个 `exit_in`，**没有再硬编码 `01IS205/02IS105/03IS055` 那套错站点集**。

对照证据（`_cb_ticketB8_01_p8.py`，6 日 × 2 班）：

```
date_kind              impl(主agent)  mine(EXIT_STATIONS)  mine(闭区间)  study错集   n    差
2026-09-11_day           0.7309          0.7309            0.7309      0.7657   40   OK
2026-09-11_mid           0.9516          0.9516            0.9516      0.9442   36   OK
2026-09-19_day           0.7280          0.7280            0.7280      0.7582   44   OK
2026-10-11_day           0.7232          0.7232            0.7232      0.7582   41   OK
2026-10-11_mid           0.8722          0.8722            0.8722      0.8995   40   OK
2026-10-20_mid           0.8682          0.8682            0.8682      0.8908   40   OK
（12/12 全部 OK）
```

最右列若换成上轮的 study 错集，p8 立刻偏移（0.7309→0.7657、0.8722→0.8995）→ 反证实现用的是生产站点集。

### 2.2 口径逐项

| 项 | 拍板 | 实现 | 复核 |
|---|---|---|---|
| 站点集 | 生产 EXIT_STATIONS | `:386 exit_in` + `cnt` | ✓ 12/12 |
| 因果 56d | 只用 date 前历史 | `for i in range(1, cfg.p5_window_days+1): dd=d−i`（`p5_window_days=56`） | ✓ 无未来泄漏 |
| A(8h)/act | 日 13:00 / 中 00:30 比班末 | 日 `cnt(4:45,13:00)/cnt(4:45,16:30)`；中 `cnt(16:30,次日00:30)/cnt(16:30,次日04:00)` | ✓ |
| act≥50 | `ac>=50` | `:441 if ac >= 50 and a8 > 0` | ✓ |
| 样本<5→None | 不用 p5 兑 | `:443 return median if len(rs)>=5 else None`；`:445 p8[dk]={"day":p8d,"mid":p8m}`（无 cfg 回退） | ✓ 有效样本 n=36~45 |
| 闭区间 | 任务书写「闭区间」 | `cnt` 为 `< hi` 半开（同 p5 口径） | 实测**闭/半开逐位相同**（13:00、00:30、16:30、04:00 边界该秒事件量=0），无实质差异；实现按拍板「同 p5 口径」正确 |

**PASS**。附注：任务书「闭区间」措辞与 `cnt` 半开不完全一致，但该差异在本数据上为零，且拍板明确要求「同 p5 口径」，实现无误。

---

## 3. 要求 2 — 8h 门逻辑（5h 没触发才评估、双条件、pred 下调口径）

### 3.1 代码走查

**日班**（`predictor.py:300-327`）：
- `anchor8 = work_start + 8h`；`p8 = (tables.get("p8") or {}).get(date_key)`；`dprog8 = None` 初始化。
- 8h 块位于 `if t < anchor ... else` 内（即 t≥5h），条件 `not gated and t >= anchor8 and p8 is not None and p8.get("day") is not None`（`:314`）。
- `A_g8 = tables.get("anchor8_A")` 否则 `a_of(conn, shift, anchor8)`（`:315-317`）；`dprog8 = A_g8/(plan_day*p8["day"])−1`。
- 触发条件 `mid_h is not None and (not stale) and dprog8 < -cfg.gate_thr_day`（`:319`，0.15）；触发后 `dprog = dprog8`（`:321`）→ `pred = h_plan*max(1+dprog, 0.70)` 用 8h dprog 下调 ✓。

**中班**（`predictor.py:340-366`）：同构；`mprog8 = A_g8/(h_plan*p8["mid"])−1`；触发条件 `(not stale) and e_day < −0.10 and mprog8 < −0.10`（`:359`，双条件）；`pred = h_plan*max(1+e_day, 0.50)`（`:362`）**仍是 e_day，mprog8 只参与门控决策** ✓。

`mid_h is not None` 也加在日班 8h 触发条件里，与 5h 门既有的「PF 日不启用」一致（拍板未明示但保持一致，非偏差）。

### 3.2 独立探针（`_cb_ticketB8_02_gate.py`）

```
A. 5h 已触发 且 t=14:00(≥8h), A5=200, A8=350:
   gated=True  dprog=−0.348  dprog8=None  pred=455.0   → 5h 用 dprog5、8h 不重复评估 ✓
E. t=13:00:00(=8h锚):  gated=True  dprog8=−0.780   → 恰在锚点即评估
   t=12:59:59(差1秒):  gated=False dprog8=None      → 差 1 秒不评估 ✓
F. 中班 8h 门（h_plan=337）:
   e_day=−0.119 & mprog8=−0.180 → gated=True  pred=296.9 = 337×0.881（用 e_day）✓
   e_day=−0.05  & mprog8=−0.180 → gated=False（e_day 不满足）✓
   e_day=−0.119 & mprog8=−0.05  → gated=False（mprog8 不满足）✓
G. t=12:00（5h~8h 之间）, A5=400 健康:  dprog8=None, gated=False  → 不提前评估 ✓
D. stale=True 且 t=14:00:  gated=False（8h 门跳过）✓
```

**PASS**。日/中班逻辑、双条件、pred 下调口径、5h 不重复评估全部与拍板一致。

---

## 4. 要求 3 — p8 缺失处理（不用 p5 兑）

关键反证设计：令 `anchor8_A=100`。若实现静默用 p5 兑底，`dprog8=100/(650×0.472)−1=−0.674 <−0.15` 必**假触发**；正确实现应跳过 8h 门 → 不门控。

```
p8 整表缺失                → gated=False  dprog8=None  ✓
p8 = None                  → gated=False  dprog8=None  ✓
p8 = {"day":None,"mid":None}（样本<5 的真实形态）→ gated=False  dprog8=None  ✓
```

三种形态全部不门控、无 p5 兑底。代码 `:314/:354` 的 `p8 is not None and p8.get("day"/"mid") is not None` 确实真跳过；`_p8` 样本<5 返回 `None` 并以 `{"day":None,"mid":None}` 落表（`:443-445`）。**PASS**。

---

## 5. 要求 4 — 无回归

### 5.1 pytest

```
pytest tests/test_w3_plan_anchor.py -v  →  20 passed in 0.24s
```

含 4 个新测试全部 PASSED。

### 5.2 法定回放（`DSS_PLAN_ANCHOR_ENABLED=1 replay_m5_w5.py`）

```
1. M5 现场原跑:            G2 27.64% | 2/11  | FAIL
2. Phase 3 (α=off):       G2  5.09% | 9/11
3. Phase 3 (α=on):        G2  5.09% | 9/11
4. W5 Phase 4 (α=off):    G2  5.09% | 9/11
5. W5 完整修复栈 (α=on):  G2  5.09% | 9/11 (81.8%) | 判: PASS   ← 法定 G2
   稳态 W5:                G2  5.09% | 7/9
>> [plan-anchor 日志] source 分布: {'plan_anchor': 10, 'plan_anchor_gated': 5}（回退 0 班）
```

**G2 5.09% / 9-11 PASS、0 回退**，与拍板预期一致。

### 5.3 结构性 + 逐位无回归证明

- `spike_w2/shifts.py:30` `ANCHOR_HOURS=(3,4,5,6)`、`GATE_ANCHOR_H=5`：法定回放 `run_rolling` 只在 3/4/5/6h 锚点调 `predict`，**全部 <8h** → 8h 门在回放中永不评估（`t >= anchor8` 恒 False）。这是 G2 不变的构造性原因。
- `_cb_ticketB8_05_noregress.py` 逐位对比（同一 `plan_anchor_predict`，`tables` 带/不带 `p8`）：

```
h=3 08:00 : 有/无 p8 结果相同=True   gated=False  dprog8=None  pred=650.0
h=4 09:00 : 相同=True                gated=False  dprog8=None  pred=650.0
h=5 10:00 : 相同=True                gated=False  dprog8=None  pred=650.0
h=6 11:00 : 相同=True                gated=False  dprog8=None  pred=650.0
h=8 13:00 : 相同=False（8h 门生效）  p8有 gated=True dprog8=−0.787 / p8无 gated=False
```

即：回放锚点逐位零 diff，8h 门只在 t≥8h 生效。

### 5.4 兼容性与基线

- 所有 `build_plan_anchor_tables` 调用方均用 `.get()` / `k in t`，无严格解包，新增 `p8` 键不破坏任何调用方（`verify_build_pa_tables.py` 的 `all(k in t ...)` 仍通过）。
- 冻结基线 `.scratch/replay_m5_w5.json` md5 开工/中/收尾均 `0e9844477727bad79b9925f250658427`，未变；回放产物写到 `scratch/_cb_ticketB8_replay.json`（P0-1 + `DSS_REPLAY_OUT` 双保护），冻结路径未被覆盖。

**PASS**。

---

## 6. 要求 5 — 10-11_mid 抓回

`scratch/verify_pa8h_1011.py` 实跑（真实 `build_plan_anchor_tables` + `plan_anchor_predict`，非注入）：

```
p8={'day': 0.7232, 'mid': 0.8722}, p5={'day': 0.4709, 'mid': 0.5609}
10-11_mid 班终实绩=241
=== 5h 锚点（21:30）===  source=plan_anchor        gated=False  mprog=+0.0158  pred=337.0
=== 8h 锚点（00:30）===  source=plan_anchor_gated  gated=True   mprog8=−0.1801 pred=296.8
✓ 8h 联合门抓回 10-11_mid 真减速漏判（5h 没门控 → 8h 门控，mprog8=−0.180）
```

5h 快照健康（mprog≈0）→ 5h 门不触发；8h 快照 `mprog8=−0.180<−0.10` 且 `e_day=−0.119<−0.10` 双条件齐备 → 8h 门触发，pred 按 e_day 下调 337→296.8。**PASS**，与上一轮复审的量化预测（8h 能救回 `10-11_mid`）一致。

---

## 7. 要求 6 — 测试覆盖

4 个新测试（`tests/test_w3_plan_anchor.py:152-213`）：

| 测试 | 覆盖主题 | 判定 |
|---|---|---|
| `test_8h_union_gate_catches_slowdown` | 日班 5h 健康 / 8h 落后 → 门控 + pred 用 dprog8 | ✓ |
| `test_5h_gate_still_works` | 5h 就落后 → 5h 门不变、pred 用 dprog5 | ✓（但见缺口 1） |
| `test_union_gate_no_false_trigger` | 5h+8h 都健康 → 不门控 | ✓ |
| `test_8h_gate_p8_missing_skips` | p8 缺失 → 跳过 | ✓ |

**四个主题均覆盖，但存在 6 类边界漏测**（本复审均已独立核实正确，属覆盖缺口而非实现缺陷）：

1. **`test_5h_gate_still_works` 被 t 混淆**：用 `t=10:00`（< 8h 锚 13:00），即使删掉 `not gated` 守卫，8h 块也因 `t>=anchor8` 为假而不执行 → `dprog8 is None` 仍成立。**该测试并未真正验证「5h 已触发时 8h 不重复评估」**。本复审探针 A 在 `t=14:00` 补齐了这条证据。建议补一个 t≥8h 的用例。
2. **无中班 8h 门单测**：4 个新测试全是日班。中班双条件与「pred 仍用 e_day」仅由 scratch `verify_pa8h_1011.py` 覆盖，未进测试套件（本复审探针 F 已验证三种组合）。
3. **样本<5 的真实形态未测**：只测 `p8: None`（整表缺失），没测 `p8={"day":None,"mid":None}`（`_p8` 样本不足时的实际落表形态）。探针 B/C 已验证两者都跳过。
4. **stale 且 t≥8h 未测**：现有 `test_stale_skips_gate` 在 5h 锚点。探针 D 验证 `stale=True @14:00` 时 8h 门确实跳过（`dprog8` 仍被算出但 `gated=False`，无害）。
5. **8h 锚点边界未测**：`t == anchor8` 与 `t = anchor8−1s` 的开关。探针 E 验证 13:00:00 触发、12:59:59 不触发。
6. **8h 锚点恰在/近班末、非 11h 班型未测**：见 §9 F1——这是唯一有实质内容的漏测边界。

另：`anchor8_A` 真实 DB 回退路径（`a_of(conn, shift, anchor8)`）无法在纯内存单测覆盖，但 `verify_pa8h_1011.py` 用真实 `build_plan_anchor_tables`（无注入）已实跑该路径，等价覆盖。

**测试注释数字瑕疵（D 级）**：
- `test_8h_union_gate_catches_slowdown` 注释写 `A(5h)=300 → dprog5=−0.022`，实际注入 `A=400` → `dprog5=+0.304`；
- `test_union_gate_no_false_trigger` 注释写 `A(5h)=320 → +0.043`、`A(8h)=400 → dprog8=+0.121`，实际注入 `A=450`（`dprog5=+0.467`）、`dprog8=−0.121`（符号写反，且仅高于阈值 0.029）。
两处断言本身正确、测试仍通过，但注释与注入值不符，建议订正。

---

## 8. 要求 7 — 裁定

**实现忠于拍板方案：可采纳，无阻断项。**

七条要求逐条独立核实全部 PASS：门控 = 5h OR 8h（`:314/:354` 的 `not gated` 守卫）；日 `dprog8<−0.15` / 中 `e_day<−0.10 且 mprog8<−0.10` 双条件；pred 日 `dprog8`、中 `e_day`；p8 样本<5→None 跳过且不用 p5 兑；锚点 13:00/00:30；法定回放 G2 5.09%/9-11 PASS、0 回退、逐位零 diff；10-11_mid 抓回。上轮的站点集 B1 阻断项已彻底修复。

### 需跟进项（不阻断本次验收）

| # | 级别 | 位置 | 问题 / 正确值 / 证据 |
|---|---|---|---|
| **F1** | **P1** | `predictor.py:436/439-440`（p8 固定边界）vs `:301/:341`（`anchor8=work_start+8h`） | **p8 按 11h 班型固定边界校准，与非 11h 班型的 anchor8 错配**。证据：① `spike_w2/shifts.py:99-107` `shift_windows` 日班 `work_start` = 05:00/06:00/08:00（11h/10h/8h）、中班 `end` = 04:00/03:00/01:00；② 探针 H：10h 日 `anchor8=14:00`、8h 日 `anchor8=16:00`，而 p8 固定 13:00 → `A_g8` 多累 1~3h → `dprog8` 系统性偏高 → 8h 门**欠触发（漏判）**；③ `dim_weekly_plan` 分布含 `day_h=10`（8 日）、`mid_h=10`（10 日）、`mid_h=8`（2 日），`plan_inbox/week_plan_2026KW43.csv` 有 `2026-10-20,11,8`（8h 中班），回放学习基线亦含 `('day','10h')/('day','8h')/('mid','10h')/('mid','8h')` → **真实存在**；④ 10-20_mid 实测：`A(00:30)=177`、`8h班末01:00实绩=194`、`11h班末04:00实绩=195`，`p8_mid=0.8682` vs 8h 型真实比例 `0.9124` → mprog8 偏高、欠触发；且 8h 锚 00:30 距 8h 班末 01:00 **仅 30 分钟**，docs/05「离班末仍早」对 8h 中班不成立。**定性**：此缺口由 p5 同款固定边界设计继承而来（拍板明确「同 p5 口径」），**不是实现偏差、也不构成回归**（8h 门只增加触发，错配方向为欠触发，不引入新假触发；KW42 法定回放窗全 11h，G2 不受影响）。**建议**：后续让 p8 边界随班型参数化，或将 anchor8 固定到 13:00/00:30，使二者同源，并补非 11h 班型用例。 |
| **F2** | D | `docs/05-T4详细开发计划.md:154` | 注记写「pred 下调用 **dprog8/mprog8**」——**中班错**：代码 `predictor.py:362` 用 `e_day`（拍板亦为「中班仍用 e_day，mprog8 只参与门控决策」）。应改为「日班 dprog8 / 中班 e_day」。 |
| **F3** | D | `predictor.py:253-258` docstring、`replay_m5_w5.py:201` 打印 | `tables` 契约未列 `p8` / `anchor8_A` / `dprog8` / `mprog8`；回放日志仍打印「plan/share/p5/day_act」未含 p8。文档滞后（不影响运行）。 |
| **F4** | D | `predictor.py:321` | 日班 8h 门触发时把返回的 `dprog` 覆写成 `dprog8`——返回字段语义变成「生效 dprog」，与「5h dprog」旧语义不一致。全仓 grep 无外部消费者（仅 predictor.py 自身），无实际影响；建议另设 `dprog5` 或不覆写。 |
| **F5** | D | `predictor.py:314-318` / `:354-358` | `stale=True` 且 t≥8h 时仍计算 `dprog8`/`mprog8` 但不门控（`gated` 保持 False）。`plan_reliable=False`，下游不信任 pred，无害；可提前 `continue` 省一次 `a_of` 查询。 |
| **F6** | D | `tests/test_w3_plan_anchor.py:152-213` | 见 §7 测试注释数字与注入值不符；另 `test_5h_gate_still_works` 用例应改到 t≥8h 以真正覆盖「5h 已触发不重评」。 |
| 附 | — | `docs/05:154` | 注记称「回放调 5h 锚点」，实际 `ANCHOR_HOURS=(3,4,5,6)`；结论（max 6h<8h，G2 不变）正确，仅措辞可精确化。 |

### 性能附注（非缺陷）
在线 5min 滚动下，t≥8h 时每次 `plan_anchor_predict` 多一次 `a_of(conn, shift, anchor8)` 查询（窗口固定、结果恒定，每班约 42 次重复），与既有 5h `a_of(anchor)` 同款；可缓存但不影响正确性。

---

## 9. 阻断项汇总

**无阻断项。** 主 agent 的推荐实现按拍板逐条落地，且上轮 B1（站点集）已修复；法定回放、单测、冻结基线、10-11_mid 全部验证通过。F1 为拍板/p5 继承的口径缺口（非 11h 班型 p8 校准），建议列入后续工单，但不阻断本次实现验收。

---

## 10. 产物清单

| 文件 | 用途 |
|---|---|
| `scratch/_cb_ticketB8_01_p8.py/.log` | 独立算 p8（12/12 对照、闭/半开、错站点集反证） |
| `scratch/_cb_ticketB8_02_gate.py` | 8h 门边界探针 A~H（5h 不重评、p8 缺失、stale、锚点边界、中班双条件、班型错配） |
| `scratch/_cb_ticketB8_03_shifttypes.py` | `dim_weekly_plan` 班型分布 |
| `scratch/_cb_ticketB8_04_shifttype_risk.py` | 10-20_mid（8h 中班）p8/anchor8 错配量化 |
| `scratch/_cb_ticketB8_05_noregress.py` | 回放锚点逐位零 diff 证明 + 写库核验 |
| `scratch/_cb_ticketB8_replay.log/.json` | 法定回放 stdout 与产物（G2 5.09%/9-11 PASS、0 回退） |

**完成**
