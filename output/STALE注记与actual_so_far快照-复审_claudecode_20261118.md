# STALE 停产/数据断注记 + 快照 actual_so_far — 复审报告（claudecode，2026-11-18）

> 审核方：claudecode（只读复审）
> 任务书：`scratch/herdr_brief_claudecode_stale_actualsofar_review.md`
> 审核基线：分支 `w5-3`，HEAD `c1622fe`（工作区含主 agent 未提交改动 4 文件）
> 取证方式：自读源码 / git diff + 自建只读探针（`scratch/_cl_*`）+ DB SELECT-only 对拍 + 全量 pytest 复跑
> 红线遵守：未修改仓库任何文档 / 代码 / BM / PITFALLS；未派单；DB 只读（仅 SELECT，会话 `SET TIME ZONE 'Asia/Shanghai'`）；冻结基线 `.scratch/replay_m5_w5.json` md5 复核 = `0e9844477727bad79b9925f250658427` 未变；本报告是唯一写入产物。

## 0. 裁定

**有条件通过（CONDITIONAL PASS）——按任务书「通过 / 需再修」二口径归入「需再修」，但仅因文档层 1 条 P2。**

- **代码 / 测试 / 契约 / 判定逻辑全部通过，无 P0、无 P1。**
- Task 1（STALE 3 处注记）：清单 ②③④⑤ 通过；① 部分符合——dashboard / SOP / docs/25 三处口径核心一致，但 **SOP §1 的巡检引用指向 `docs/24` §5+§6，而 docs/24 未同步**（P2-1）。本改动要防的"运维半夜白跑查 ETL"，恰恰写在 docs/24 的巡检表里，该路径仍是旧口径。
- Task 2（快照 `actual_so_far`）：清单 ①~⑦ **全部通过**；另有 3 条 P3 边界观察 + 1 条口径存量观察，均不阻塞。
- 回归：全量 pytest `1 failed, 1097 passed in 53.88s`，唯一失败为已知 `db_smoke` 数据漂移（非本改动引入）；专项 3 文件 55 passed。

**放行条件**：补 P2-1（docs/24 §5 / §6.2 两行同步，或改 SOP 引用指向）后即视为通过；P3 项由主 agent 按需取舍，不构成复审门槛。

## 1. 审核基线（独立复核）

`git rev-parse --short HEAD` = `c1622fe`；`git diff --numstat`（限四个文件）：

```
1  1  docs/25-新方法内网重训与试运行runbook.md
1  1  docs/试运行治理与收账SOP.md
13 4  spike_w3/dashboard.py
22 0  tests/test_w3_snapshot.py
```

- `spike_w3/stream_pipeline.py`、`spike_w3/common.py`、`spike_w3/predictor.py`、`spike_w3/02_shadow_replay.py`、`spike_w3/04_m5_acceptance.py` **均不在 diff / git status 中**——B3 判定逻辑与 G2 收账路径物理上未被触碰（Task1②、Task2②③ 的结构性证据）。
- 全量 pytest 复跑：`1 failed, 1097 passed in 53.88s`（日志 `scratch/_cl_pytest_full.log`）。唯一失败 = `tests/test_db_smoke.py::test_flag_distribution_product_vehicles`——断言钉死 2026-10-18 存量快照 flag 分布 `{"0":5764124,"1":510801,"2":239187,"-":4927,"3":2}`，而 DB 已续更至 `2026-11-17 23:08:26`（探针实测 `SELECT max("DATE_EVT")`），属存量数据漂移，非本改动回归。
- 专项：`pytest tests/test_w3_snapshot.py tests/test_w3_t64_hook.py tests/test_w3_cap_wiring.py -q` → **55 passed**。

## 2. Task 1 逐条核对（STALE 停产/数据断注记）

### ① 三处注记口径一致 —— 部分符合（P2-1 + 2 条 P3）

**改后原文（自读，非转述）**：

| 位置 | 原文 |
|---|---|
| `spike_w3/dashboard.py:819-820` | `"数据陈旧冻结(停产/断流待确认,先问车间)"` / 恢复 `"数据恢复新鲜"` |
| `docs/试运行治理与收账SOP.md:30` | `**先跟车间确认是停产还是数据断**：确认停产→记时段、剔 G2、不修 ETL；确认非停产→数据恢复后自动解除，持续断流才查 ETL/数据源` |
| `docs/25-新方法内网重训与试运行runbook.md:271` | `**先跟车间确认是停产还是数据断**（停产→记时段、剔 G2、不查 ETL）；不杀进程` |

核心动作三段式——「先确认 → 停产则记时段 + 剔 G2 + 不动 ETL → 非停产才查数据源」——三处一致。差异：
- dashboard 只有前半句「先问车间」，无「剔 G2 / 不修 ETL」后半句（→ **P3-1**，控制台 detail 是提示不是 runbook，可接受）；
- docs/25 用「不查 ETL」，SOP 用「不修 ETL」（→ **P3-2** 措辞统一建议）。

**P2-1（文档，唯一放行条件）**——`docs/试运行治理与收账SOP.md:12`：

```
- **巡检引用**：`docs/24` §5 + **§6**（预期 STALE 停产 vs 真 STALE 区分）。
```

SOP 明确把运维巡检指到 `docs/24`，但本次注记没有改 docs/24：
- `docs/24-M6内网在线验收运行手册.md:235`：`| 状态行变 STALE | 记起止时刻；**不杀进程、不动 ETL** |`——旧口径，无「先跟车间确认停产/数据断」；
- `docs/24:257`（§6.2 真异常）：`| **生产日** guard 持续 STALE | 查 max_ts 滞后 → 找内网数据负责人（RTO≤1h） |`——无「先确认是否停产」前置，正是本改动要避免的「半夜白跑查 ETL」。

即：3 处注记本身改了，但 SOP 指给运维的那份手册仍是旧口径，**改动目的在 SOP 声明的巡检路径上未达成**。修复建议（二选一，推荐 a）：
- **a)** `docs/24:235` 与 `docs/24:257` 各补同款半句：「先跟车间确认是停产还是数据断（停产→记时段、剔 G2、不查 ETL）」；
- b) 把 `SOP:12` 的引用改指 `docs/25` §5 + §6。推荐 a——docs/24 是 M6 法定收账手册，运维实际翻它；docs/25 是重训 runbook。

### ② 没改 B3 判定逻辑 —— 通过

- `common.py:160` `stale_min: int = 30`；`:274` `stale_min=_env_int("DSS_STALE_MIN", 30)`——**不在 diff**（git 工作区无改动）。
- `stream_pipeline.py:665` `fresh = lag < self.cfg.stale_min`；STALE 分支冻结返回（`:683` 前后）——**不在 diff**。
- 快照侧佐证：trial-w6 221 个快照中 25 帧 STALE（区间 01:30~02:40、03:40~04:25），STALE 起点恰好是 lag 越过 30min 阈值（`scratch/_cl_snap_probe.txt`：01:25 帧 `lag=25.45 status=NORMAL` → 01:30 帧 `lag=30.45 status=STALE`），与本版源码阈值一致——判定行为与改动前无差。
- 本改动对 G2 / 池消费零影响：STALE 冻结对象仍只有告警 + 死车 sweep（`guard.status` 语义未动一行）。

### ③ on-change 状态机没破坏 —— 通过

`dashboard.py:692-703` `_alarm_on_change` 全文自读，**不在 diff**：

```python
prev = _alarm_state.get(key)
_alarm_state[key] = active
if active and prev is not True:        # None→True / False→True 触发
    ...
if (not active) and prev is True:      # True→False 恢复
    ...
return False                           # 同态不重发
```

探针 C（`scratch/_cl_actual_so_far_probe.py`，复用 t64 假连接夹具，logging handler 捕 `[ALARM]`）：同一帧时点连续 4 次 hook 调用（NORMAL → STALE → STALE → NORMAL），实际只发 2 条：

```
[ALARM] STALE数据断流 触发 数据陈旧冻结(停产/断流待确认,先问车间)
[ALARM] STALE数据断流 恢复 数据恢复新鲜
```

中间两次同态调用零输出 → 同态不重发成立；触发/恢复文案均随新 detail 生效。

### ④ STALE 报警仍在 `if active` 之外 —— 通过

`dashboard.py:819` 的 `_alarm_on_change("stale", ...)` 缩进 12 空格，在 `:821` `if active is not None:`（缩进 16 空格）**之前**——P2-1 修复结构未变。

探针 C 用的时点 `2026-09-10 04:15`（09-09 中班已收、09-10 日班未开）实测 `pred.shift is None`（快照里 shift=null），STALE 触发与恢复两条告警均正常发出——无活跃班帧的盲区消除仍然有效。

### ⑤ 测试未断言旧文案 —— 通过

- 全仓 grep `数据陈旧冻结`：只命中 `spike_w3/dashboard.py:820`、`docs/试运行治理与收账SOP.md:30`、任务书本身；`tests/` **零命中**。
- `tests/test_w3_t64_hook.py:503-537` STALE 用例仅用 `"STALE" in m` 过滤消息，不依赖 detail 文案。
- 全量 pytest 1097 passed（除已知 db_smoke）反证无测试挂在旧文案上。

## 3. Task 2 逐条核对（快照 actual_so_far）

### ① `actual_so_far = A = a_of(active,t)` = 本班截至当前实际完工数 —— 通过

- `predictor.py:132-136` `_A_OF_SQL` 自读：
  `SELECT COUNT(DISTINCT "BODY_ID") FROM ods.carbody_history WHERE "RW_STATION_ID" IN (<四出口>) AND "BODY_ID" LIKE '78202%' AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s`；
  docstring `:139-153`：`A(t) = [shift.attr_start, t] 内下线产品车数；闭区间两端含；4 出口站并集；COUNT(DISTINCT)`。
- **DB 独立对拍**（`scratch/_cl_a_of_db_probe.txt`，2026-10-15 双班，三种独立 SQL 写法）：`a_of` = 独立 `COUNT(DISTINCT) BETWEEN` = 02 式每车首出 `min(t)` 落窗计数，**四组全等**（day 09:45 `205=205=205`、day 班末 `460=460=460`、mid 21:30 `208=208=208`、mid 班末 `357=357=357`）；窗内多出口车 = 0 → DISTINCT 与首出口计数在该窗无口径差。
- **快照逐帧对拍**（`scratch/_cl_trial_a_crosscheck3.txt`）：11-17 中班可比帧 84，`snapA == a_of(shift, 帧内 data.max_ts)` **81/84 精确一致**；余 3 帧差 1~2 台，方向均为 DB 较新数据多出（迟到事件，快照写入时 DB 快照尚缺），非 A 语义问题。
- 边界行为实测：班次切换时 A 重置（11-18 04:45 日班首帧 A=0）、班内单调不减、无活跃班帧 shift=None（A 不写）。

### ② 没碰 pred / target / A 任何计算 —— 通过

diff 全部 13 行新增可归为：STALE 文案 2 行 + `actual_so_far` 注释 2 行 + 字段 1 行 + `_SHIFT_KEYS` 4 行 + 兼容分支 2 行 + 类型校验 3 行（含缩进瑕疵行）。计算链逐行未变：
- `:229` `A = a_fn(active, t)`；
- `:240` `pred = A + completable`；
- `:241-243` target / delta；
- `:283-293` plan-anchor 覆盖六键。

`predictor.py` 不在 diff，`a_of` SQL 与闭区间语义原样。

### ③ 没改 G2 —— 通过

- 全仓 grep `actual_so_far`：仅 `spike_w3/dashboard.py`（写入 + 键集 + 校验）与 `tests/test_w3_snapshot.py`。**`02_shadow_replay.py` / `04_m5_acceptance.py` / `replay_m5_w5.py` / `07_sim_min5.py` 零引用**——`actual_so_far` 是纯快照监控信号，未进入任何验收计算。
- G2 三条路径原样：02 静态 `actual` = 窗内每车最早出口 `min(t)` 落窗（`:240-258`、`:293`）；04 `query_actual` = `COUNT(DISTINCT) ... BETWEEN` 闭区间（`:160-179`，注释「与 a_of 同源」）；07 模拟 `actual_end = a_of(conn, s, s.end)`（`:57`）。

### ④ 兼容分支正确 —— 通过

`dashboard.py:1135-1138`：

```python
_optional = {"pred_by_vehicle", "actual_so_far"}
_shift_keys = _SHIFT_KEYS - (_optional - set(sh))
if set(sh) != _shift_keys: errs.append(...)
```

语义核实：旧快照缺某可选键 → 该键从严格键集剔除 → 放行；新快照含键 → 键保留在 `_shift_keys` → 仍严格。探针 D 矩阵（`scratch/_cl_actual_so_far_probe.txt`）实测：

| 用例 | errs |
|---|---|
| 新快照（含 `actual_so_far=87`） | `[]` |
| 旧-old（两键都缺） | `[]` |
| 旧-L5（有 `pred_by_vehicle`、缺 `actual_so_far`） | `[]` |
| 混合（有 `actual_so_far`、缺 `pred_by_vehicle`） | `[]`（见 P3-5） |
| 未知键 `bogus_key` | `['shift 键集异常: [\'bogus_key\']']` |
| `actual_so_far="87"` | `['actual_so_far 须 int']` |
| `actual_so_far=87.0` | `['actual_so_far 须 int']` |
| `actual_so_far=True` | `[]`（见 P3-4） |

真实 trial-w6 旧快照（`snap_20261117T202500.json`、`snap_20261118T013000.json`）`validate_snapshot` 均 `[]`——G1 历史文件全兼容。

### ⑤ 类型校验用 `in` / `.get()` —— 通过

`dashboard.py:1176` `if "actual_so_far" in sh and not isinstance(...)`——旧快照缺键短路，无 KeyError（探针 D 旧快照两用例通过即证）。

### ⑥ 命名红线 —— 通过

快照键名 `actual_so_far`；注释（`:258-259`）写明「班中后顾累计；班末 = 最终 a_of/G2 用它」。未新增 `actual` / `a_of` 键（grep `"actual"`、`"a_of"` 在 `_SHIFT_KEYS` / `shift_obj` 零命中）。

### ⑦ plan-anchor 帧仍正确 —— 通过

`:283-293` 覆盖只写 `pred / target / delta / grade / plan_source / gated` 六键，**不碰 `A` / `actual_so_far`**。探针 B（plan-anchor 强制帧）：ctx 与落盘文件均 `A=87, actual_so_far=87, pred=111.0, plan_source=plan_anchor`，`validate=[]`——pred 被 plan-anchor 覆盖成 111 时，actual_so_far 仍等于 A=87，未跟随 pred。

## 4. 发现清单（P0 / P1 / P2 / P3）

### P0（阻断）
无。

### P1（必须修）
无。

### P2（应修，放行条件）

**P2-1 — 巡检引用路径未同步，改动目的在 SOP 指定路径上未达成**
- 位置：`docs/试运行治理与收账SOP.md:12`（引用）→ 未同步目标 `docs/24-M6内网在线验收运行手册.md:235`、`:257`。
- 证据：上文 §2① 三条引用原文（自读）。`docs/24:235` 仍「不杀进程、不动 ETL」；`:257` 仍「查 max_ts 滞后 → 找数据负责人」，均无「先跟车间确认停产/数据断」。
- 修复建议：docs/24 两行补同款半句（推荐），或 SOP:12 改指 docs/25 §5+§6。修完只需核这两行，无需全量重审。

### P3（建议，不阻塞）

- **P3-1 控制台文案缺动作后半句** — 位置 `spike_w3/dashboard.py:820`。detail 只有「先问车间」，无「停产→剔 G2、不修 ETL」。可接受（detail 是提示、runbook 是 SOP）；若想让控制台自闭环，可加极简半句「停产→剔G2,不修ETL」。
- **P3-2 措辞不统一** — `docs/25:271`「不查 ETL」 vs `docs/试运行治理与收账SOP.md:30`「不修 ETL」。建议统一为 SOP 的「不修 ETL」（动作口径；「查/不查」留给「持续断流才查」那半句）。
- **P3-3 validate 未锁别名恒等** — 位置 `spike_w3/dashboard.py:1175-1177`。只验 `actual_so_far` 为 int，不验 `== A`。写入端是一行 `"actual_so_far": A`（`A` 不可变 int），正常路径不会裂；但若快照被后处理/手改，G1 不拦。建议加一条恒等式（有先例：`day_total.pred 非 null → A_all 非 null`）：
  `if "actual_so_far" in sh and sh["actual_so_far"] != sh["A"]: errs.append("actual_so_far 须 == A")`
- **P3-4 bool 穿透 int 校验** — 探针 D：`actual_so_far=True → errs=[]`（Python `bool ⊂ int`）。与既有 `A` 校验（`:1173` `isinstance(sh["A"], int)`）同款行为，**非本改动引入**。若严格可加 `and not isinstance(x, bool)`；不阻塞。
- **P3-5 per-key 兼容放行混合快照** — 探针 D「有 `actual_so_far`、缺 `pred_by_vehicle`」→ `[]`。这是任务书指定的实现（`_optional` 逐键剔除）；历史快照不会含 `actual_so_far`，实际风险极低。记录知悉即可；若要锁死可改为「缺任一新增键 → 整组按旧快照放宽」两档制。
- **P3-6 测试只验 schema，未验写入接线** — `tests/test_w3_snapshot.py:120-140` 只覆盖 `validate_snapshot`；无「`build_frame_ctx` / hook → 快照文件里 `actual_so_far == A`」断言。我的探针 A/B 已实测通过（常规帧与 plan-anchor 帧都写对），但回归防护建议补：在 `tests/test_w3_t64_hook.py::test_hook_snapshot_and_frame` 加 2~3 行断言 `sh["actual_so_far"] == sh["A"] == 87`，并断言 plan-anchor 帧 `pred≠A` 时 `actual_so_far` 仍 `=A`。
- **P3-7 无 P2-1 无活跃班告警的回归测试** — 探针 C 实测 no-active 帧触发/恢复各 1 次，但仓储测试无此用例（存量测试缺口，本改动未破坏）。建议补一条：no-active 帧 + guard 翻 STALE → 恰好 1 条触发告警。
- **P3-8 口径存量观察（非本改动）** — `a_of(班末)` 与 02 静态 first-exit 在「跨班重复出口车」上可差 1 台：11-17 日班 `a_of(end)=576` vs 全史首出口计数 `575`（body `78202664702509` 于 11-12 11:01 与 11-17 15:11 两次出口；DB 全史重复出口车 27 台）。快照 `actual_so_far` 与试运行收账（04 `query_actual` 同 a_of 口径）**不受影响**；仅法定 02 静态口径存在此细节。属存量口径边界，记录供知悉。

## 5. 独立取证记录（可复核）

| 证据 | 命令 / 产物 | 关键结果 |
|---|---|---|
| 改动面 | `git diff --numstat` | 4 文件：dashboard 13+/4-、test_w3_snapshot 22+/0、两 docs 各 1+/1-；stream_pipeline/common/predictor 零改动 |
| 冻结基线 | `md5sum .scratch/replay_m5_w5.json` | `0e9844477727bad79b9925f250658427` ✓ |
| 全量回归 | `pytest -q`（日志 `scratch/_cl_pytest_full.log`） | `1 failed, 1097 passed in 53.88s`；唯一失败 = 已知 db_smoke flag 分布（DB 已续更至 2026-11-17 23:08:26） |
| A 语义（DB） | `scratch/_cl_a_of_db_probe.py` | 10-15 双班 4 时点三写法全等；窗内多出口 0 |
| A 语义（快照） | `scratch/_cl_trial_a_crosscheck3.py` | 84 可比帧 81 帧 `snapA == a_of(data.max_ts)`；3 帧迟到事件差 1~2 |
| 写接线 + plan-anchor | `scratch/_cl_actual_so_far_probe.py` §A/§B | 常规帧/PA 帧 `actual_so_far == A`；PA 帧 `pred=111 ≠ A=87` 时别名仍 87 |
| 无活跃班告警 | 同上 §C | shift=None 帧触发 1 + 恢复 1，同态 2 次零输出 |
| validate 矩阵 | 同上 §D/§E | 新/旧/旧-L5 全过，unknown/str/float 报错，真实 trial 旧快照全过 |
| STALE 阈值未动 | `scratch/_cl_snap_probe.txt` | 25 STALE 帧；01:25 lag=25.45 NORMAL → 01:30 lag=30.45 STALE（=30min 阈值） |
| 文案引用面 | grep `数据陈旧冻结` | tests/ 零命中；仅 dashboard:820 + SOP:30 |

## 6. 红线遵守声明

- 只读：仓库既有文档 / 代码 / BM / PITFALLS 零修改（`git status` 复核：无新增改动文件）；本报告为唯一写入产物。
- 未派单、未调度任何子 agent，未自称主 agent。
- DB 只读：全部探针仅 `SELECT`；会话均 `SET TIME ZONE 'Asia/Shanghai'`。
- 探针产物仅写 `scratch/_cl_*`（gitignore 范围）。
- 冻结基线 `.scratch/replay_m5_w5.json` 未触碰，md5 复核一致。

## 7. 结论

代码与测试质量达标：B3 判定逻辑零改动（diff 结构可证），告警状态机行为实测正确，`actual_so_far` 语义经 DB 三写法对拍与 84 帧快照对拍确认，兼容性矩阵与 plan-anchor 边界全部符合设计。**唯一实质缺口是 P2-1 文档同步**：SOP 巡检引用指向的 docs/24 未更新，导致注记在运维实际路径上失效。补 docs/24 两行（或改 SOP 引用）后即可关账；P3 项建议按价值取舍，其中 P3-3（别名恒等校验）与 P3-6（写入接线测试）值得顺手补上。

## 8. 复验（2026-11-18，第二轮）

> 复验方：claudecode（仍只读）。主 agent 已修 P2-1、P3-3、P3-6。本轮按约定只核四项，不重审全量。
> 基线：HEAD `c1622fe` + 未提交工作区；`git diff --numstat` 复确认改动面 = docs/24 2+/2-、docs/25 1+/1-、SOP 1+/1-、dashboard.py 17+/4-、test_w3_snapshot.py 27+/0、test_w3_t64_hook.py 4+/0。

### 8.1 逐项结论

| # | 项 | 结论 |
|---|---|---|
| ① | P2-1：docs/24 巡检两行补「先跟车间确认停产/数据断」 | **通过** |
| ② | P3-3：validate 加 `actual_so_far == A` 恒等校验 | **通过** |
| ③ | P3-6：`test_hook_snapshot_and_frame` 加写入接线断言（ctx + 落盘文件） | **通过** |
| ④ | 全量 pytest 维持 1097 passed / 1 已知 db_smoke | **通过** |

**复验裁定：通过。** P2-1 关闭；P3-3 / P3-6 已落实；上轮无 P0/P1，本轮未发现新问题。

### 8.2 逐项证据

**① docs/24 两行（自读原文，2026-11-18 复验）**

- `docs/24-M6内网在线验收运行手册.md:235`：
  `| 状态行变 STALE | 记起止时刻；**先跟车间确认是停产还是数据断**（停产→记时段、剔 G2、不修 ETL）；不杀进程 |`
- `docs/24-M6内网在线验收运行手册.md:257`：
  `| **生产日** guard 持续 STALE | **先跟车间确认是停产还是数据断**（确认停产→记时段、剔 G2、不查 ETL）；确认非停产才查 max_ts 滞后 → 找内网数据负责人（RTO≤1h） |`
- `git diff --numstat` 该文件 = `2 2`，与两行改动吻合。SOP:12 的巡检引用（docs/24 §5+§6）现在指向的正是新口径，**P2-1 路径缺口闭合**。
- 观察（不阻塞）：同文件内 `:235`「不修 ETL」与 `:257`「不查 ETL」措辞仍不统一（原 P3-2 建议在同一文件内再现）——建议下次触碰时统一为「不修 ETL」。

**② dashboard.py 恒等校验（自读 + 探针实测）**

`spike_w3/dashboard.py:1178-1181` 新增：

```python
# P3-3（claudecode 复审）：别名恒等 actual_so_far == A（写入端 =A 不可变 int，防后处理/手改裂别名；
# 顺带挡 bool 穿透——True≠A 会报）
if "actual_so_far" in sh and sh["actual_so_far"] != sh["A"]:
    errs.append("actual_so_far 须 == A")
```

探针 `scratch/_cl_validate_recheck.py`（纯解析、不连库）输出（`scratch/_cl_validate_recheck.txt`）：

```
actual_so_far=99 / A=87: errs=['actual_so_far 须 == A']    ← 要求的用例
actual_so_far=87 / A=87: errs=[]
旧快照(缺 actual_so_far): errs=[]                          ← 兼容分支不被恒等校验破坏
actual_so_far=True / A=87: errs=['actual_so_far 须 == A']  ← bool 穿透被顺带挡住（A≠1 时）
```

边界备注：恒等比较 `True == 1` 成立，若 A 恰为 1 且 actual_so_far 被改成 True 则仍放行——仅剩此数值巧合边缘，实际风险可忽略。

**③ 写入接线测试（自读）**

`tests/test_w3_t64_hook.py:158-166`（`test_hook_snapshot_and_frame` 内，新增 4 行）：

```python
# P3-6（claudecode 复审）：写入接线——actual_so_far 别名 == A（ctx + 落盘快照文件都验）
assert ctx["pred"]["shift"]["actual_so_far"] == ctx["pred"]["shift"]["A"] == 87
...
# P3-6：落盘快照文件也验 actual_so_far == A（写入接线贯通到磁盘）
assert obj["pred"]["shift"]["actual_so_far"] == obj["pred"]["shift"]["A"] == 87
```

ctx 与落盘快照文件两处断言均在；全量回归 1097 passed 覆盖该用例实际执行（非 skip）。

**④ 全量 pytest 复跑**

- 命令：`conda run --no-capture-output -n paint-dss python -m pytest -q`
- 结果：`1 failed, 1097 passed in 51.37s`
- 唯一失败 = `tests/test_db_smoke.py::test_flag_distribution_product_vehicles`：断言钉 2026-10-18 存量 flag 分布，DB 已续更（本轮实测差异进一步扩大：`'0': 6953800 vs 5764124`、`'1': 608564 vs 510801`），与上轮同因，**非本改动回归**。
- 冻结基线 `.scratch/replay_m5_w5.json` md5 复核 = `0e9844477727bad79b9925f250658427`，未变。

### 8.3 复验红线声明

只读；除本报告追加本节外未写任何既有文件（探针仅新增 `scratch/_cl_validate_recheck.py/.txt`）；未派单；本轮探针纯解析，未连 DB。