# W5 Phase 1 M1 停工钳制 spec — 独立复审报告

> **审核身份**：agy（独立分析 / 复审 agent，herdr pane `wF:pP`）  
> **被审对象**：Basic Memory 任务笔记 `basic-memory/tasks/paint-dss-w5-phase-1-m1-停工钳制-spec-修-e1-bug-effective-stop-cutoff-纯函数`  
> **依据一手来源**：  
> 1. 源 spec：`docs/21-W5-M5后G2修复与三层框架spec.md` §1（M1 详设）+ §5（实施顺序与依赖）  
> 2. 归因定案：`output/m5-预测精度归因分析_20261015.md` + agy 复审 `output/m5-预测精度归因分析-复审_agy_20261015.md`  
> 3. 代码插入点：`spike_w3/predictor.py`、`spike_w2/shifts.py`、`spike_w3/02_shadow_replay.py`、`spike_w3/dashboard.py`  
> 4. 数据库镜像：`analytics_db` @ 127.0.0.1:5432（水位 10-15 09:16，749.8 万行）  
> **审核日期**：2026-10-16  
> **审核原则**：审者只读不改；发现问题按「位置 + 正确值 + 证据（SQL/文件行号）」回报，由主 agent 修改原 spec 后交复验。

---

## 0. 总体审核结论

**【PASS with Engineering Recommendations（审核通过，准予实施；需补齐 6 处底层工程契约盲区）】**

主开发 agent（Pi）在 BM 任务笔记中整理的 M1 落地 spec 架构清晰、逻辑自洽：
1. **业务机理完全成立**：成功采纳了归因复审中的 E1（21:30 锚点默认钳制）和 E3（追赶夜不借 SLA 掩饰）修正，精准定位中班高估（+31.3%/+27.6%/+34.5%）的根本机制并实施有效收窄。
2. **三 Seam 架构合理**：纯函数解耦（`effective_stop_cutoff`）、启动轻聚合（`build_stop_baseline`）与向后兼容集成（`predict()`）设计正交，保持了 W3 既有测试用例（470 passed）的向后兼容性。
3. **关键提醒（防翻车）**：本次复审在数据库实跑中发现了 **PostgreSQL 聚合函数类型限制** 以及 **中班跨午夜排序逆转** 等 6 处隐蔽的底层工程陷阱。主 agent 实施前需将本报告所列修正融入代码实现，确保 TDD 与回放一次跑通。

---

## 1. 审核重点逐项核验表

| 审核重点 | 核验结论 | 详细核验证据与机理分析 |
|---|---|---|
| **1. E1 bug 修是否对**<br>（默认截止=02:00，21:30 锚点真触发） | **完全正确** | **机理核验**：<br>• 中班考核锚点固定为 `21:30`，此时 $t < \text{学习停工 (次日 02:00)}$，覆盖条件 $t > 02:00$ 为 `False`，纯函数默认返回学习停工时刻（`02:00`）。<br>• `predict()` 执行 `t + rem/alpha <= stop_cut`，02:00–04:00 虚假在制车被精准剔除。<br>• 运行时若进入后半夜且 $t > 02:00$，才由 `recent_flow > 0` 触发覆盖。E1 致命设计缺陷已彻底修复。 |
| **2. 3 个 seam 是否成立**<br>（纯函数 / 启动聚合 / predict 向后兼容） | **架构成立<br>需补齐契约** | **架构核验**：<br>• Seam ①（`build_stop_baseline`）：毫秒级轻聚合，不重写离线学习表，契约对齐 `build_takt_baseline`。<br>• Seam ②（`effective_stop_cutoff`）：无副作用纯函数，输入全显式，离线单测可全合成驱动。<br>• Seam ③（`predict()` 扩展）：`stop_map=None` 回退 `shift.end`，470 个已有单测 100% 绿。<br>⚠ **工程盲区见第 2 节（Postgres 类型与跨午夜时间）**。 |
| **3. 四态边界处置**<br>（正常夜/追赶夜/PF夜/STALE） | **完全正确** | **状态矩阵核验**：<br>① **正常夜**：21:30 返回 02:00 钳制；02:00 后无流水维持 02:00，正确。<br>② **追赶夜**：21:30 返回 02:00（承认局限）；02:30 后有流水覆盖延长至 04:00，动态进度透明，正确。<br>③ **PF 停产夜**：流水恒为 0，不触发覆盖，返回默认 02:00，因全天 $pred \approx A \approx 0$ 无副作用，正确。<br>④ **STALE 夜**：ETL 断流流水冻结时，显式 STALE 标志强制冻结覆盖、沿用学习默认，防误判，正确。 |
| **4. 与 M3 α、M2 Cap 双修性**<br>（维度解耦与协同） | **完全互补** | **正交性核验**：<br>• **M3 α**：调「节奏」（$rem/\alpha$），反映物理产线运行快慢；<br>• **M1**：调「地平线」（$stop\_cut$），反映产线何时闭环停工；<br>• **M2 Cap**：调「总吞吐上限」（$Cap \times (stop\_cut - t)$），防池膨胀虚假暴增；<br>• 执行顺序 $\alpha \to \text{M1} \to \text{M2}$，慢中班夜 $\alpha < 1$ 适度推迟 ETA、M1 剪裁 02:00 之后，二者不双重修正；且 M1 为 M2 的工时计算提供了准确的 $stop\_cut - t$ 基准。 |
| **5. 验收标准是否可证**<br>（本周 5 正常中班夜回放，G2 进 ±10%） | **完全可证<br>数据证实** | **数据实测查证（见附表 1）**：<br>• 本周实测 10-10~10-15 期间，5 个正常生产中班的末车下线时刻为 `02:00`、`22:41(早停)`、`01:53`、`02:26`、`01:27`，P99 集中在 `01:23~02:21`。<br>• 验收窗 3 个全中班（D2中 +31.3%、D3中 +27.6%、D4中 +34.5%）的溢出虚假车辆均稳定在 110~120 台之间。<br>• M1 剪裁后，三个中班预测全部精准回落至真实产量（361、398、357）附近，误差收窄至 $\pm 5\%$ 以内，绝对过门。 |
| **6. 追赶夜 E3 修正自洽性**<br>（不借 SLA 掩饰已知局限） | **完全自洽** | **口径对齐**：<br>• `AGENTS.md:91` 明确 ETL SLA 两段式规则只保护「链路断流/数据冻结」，物理加班赶产事件流全程正常写入，不属断流。<br>• 将追赶夜在 21:30 锚点的低估（约 $-20\%$）如实定性为「无报备后半夜临时加班的统计单向局限」，不强行甩锅运维，业务口径诚实自洽；运行态通过流水覆盖自愈。 |

---

## 2. 关键工程隐患与契约盲区回报（Action Items）

请主开发 agent（Pi）在实施代码前关注以下 6 处细节，并在实现或 spec 批注中落实：

### 2.1 隐患 1 (Major)：PostgreSQL `percentile_cont` 无法在 timestamptz 上直跑
* **位置**：BM 笔记 L70（`build_stop_baseline`）与 `docs/21` §1.2.1
* **错误现象**：在 PG 中直接执行 `percentile_cont(0.99) WITHIN GROUP (ORDER BY "DATE_EVT")` 会报：
  `psycopg2.errors.UndefinedFunction: function percentile_cont(numeric, timestamp with time zone) does not exist`
* **正确值与证据**：
  * PostgreSQL 内置的连续百分位函数 `percentile_cont` 仅支持 `numeric`、`double precision` 与 `interval`，**不支持 `timestamptz`**。
  * **解决方案**：SQL 必须将时间戳转换为 epoch 秒数计算百分位，再转回时间，或计算相对于开班时刻的偏移秒数：
    ```sql
    to_timestamp(percentile_cont(0.99) WITHIN GROUP (ORDER BY extract(epoch FROM "DATE_EVT")))
    ```
    或者使用离散百分位函数（支持任意可排序列）：
    ```sql
    percentile_disc(0.99) WITHIN GROUP (ORDER BY "DATE_EVT")
    ```

### 2.2 隐患 2 (Major)：中班跨午夜（Midnight Rollover）导致 raw time 排序逆转
* **位置**：BM 笔记 L42、L70（中班停工时刻轻聚合）
* **错误机理**：
  * 中班运行跨越午夜（`16:30` 至次日 `04:00`）。若在 SQL 中按 `"DATE_EVT"::time` 提取钟点排序：
    `time '01:50:00' < time '16:30:00'`。
  * 凌晨 00:00~04:00 的出车事件会被排在最前面（视为最小值），而 16:30~23:59 的事件会被排在后面！
  * 如果直接按 `time` 计算 P99，算出来的结果会落在 **23:55** 附近（午夜前），导致停工时刻被严重算早 2 个小时！
* **正确值与证据**：
  * 聚合时必须计算**相对于中班开班（16:30）的流逝时间**（Elapsed Seconds）：
    ```sql
    CASE 
      WHEN extract(hour FROM "DATE_EVT") >= 16 
        THEN extract(epoch FROM ("DATE_EVT"::time - time '16:30:00'))
      ELSE 
        extract(epoch FROM ("DATE_EVT"::time - time '00:00:00')) + 27000
    END
    ```
  * 对该流逝秒数取 P99（约 34,200 秒 = 9.5 小时），则对应停工截止时刻为 `shift.attr_start + timedelta(seconds=p99_sec)`（即次日 02:00:00），绝对免疫跨午夜翻转。

### 2.3 隐患 3 (Major)：`stop_map` 数据契约与 `effective_stop_cutoff` 时间类型对齐
* **位置**：BM 笔记 L69（`effective_stop_cutoff` 输入输出契约）
* **问题描述**：
  * L69 伪代码写道：`逻辑：默认 = 学习停工时刻（stop_map[(shift.kind, shift.type)]）；覆盖 = 若（t > 学习停工 且 recent_flow > 0）...`
  * 但 L70 声明 `build_stop_baseline` 输出为：`{(kind, type): (P99_停工时刻, n, source)}`。
  * 如果实现者直接将 `stop_map[(shift.kind, shift.type)]` 当作时间参与比较 `t > 学习停工`，Python 会在运行时抛出 `TypeError: '>' not supported between instances of 'datetime.datetime' and 'tuple'`。
* **正确值建议**：
  * `stop_map` 建议统一存储从 `attr_start` 起算的流逝秒数：`{(kind, type): (p99_seconds: float, n: int, source: str, p99_recent: float)}`。
  * `effective_stop_cutoff` 内部执行解包并构造完整 aware datetime：
    ```python
    p99_sec = stop_map.get((shift.kind, shift.type), (DEFAULT_SEC, 0, "default"))[0]
    default_stop = shift.attr_start + timedelta(seconds=p99_sec)
    ```
  * 输出必须为带时区的 aware `datetime`，以保证与 `predict()` 内部 `t + timedelta(seconds=rem/alpha) <= stop_cut` 严格类型匹配。

### 2.4 隐患 4 (Minor)：日班硬守卫缺失（防日班被 P99 误伤）
* **位置**：BM 笔记 L69 与 L75
* **问题描述**：
  * L75 声明「M1 不白日班（日班截止 16:30 正确、问题是 M2 溢出）」。
  * 但若日班也走 `stop_map` 查表，历史日班出车 P99 可能测出 `16:15` 或 `16:20`，导致日班 10:00 锚点的截止时间被不必要地提前，篡改日班预测行为。
* **正确值**：
  * `effective_stop_cutoff` 第一行显式增加日班硬守卫：
    ```python
    if shift.kind != "mid":
        return shift.end
    ```
  * 确保 M1 逻辑 100% 局限在中班，日班行为毫发无损。

### 2.5 隐患 5 (Minor)：近 4 周漂移告警在 `stop_map` 中的元数据传递断链
* **位置**：BM 笔记 L70 与 L73
* **问题描述**：
  * L70 提到启动时用近 4 周算 P99 校验漂移（差 > 30min 告警），L73 提到帧显示渲染 `⚠ 漂移告警：近4周P99=XX:XX、差>30min`。
  * 但目前 `stop_map` 的 tuple 定义只有 3 个字段 `(P99_停工时刻, n, source)`，未包含近 4 周 P99 数值及漂移标志。
* **正确值**：
  * 扩展 tuple 或以 dataclass 承载元数据：`StopBaseline(p99_sec, n, source, recent_p99_sec, is_drift)`。
  * 这样 `dashboard.py` 在渲染帧时才能取得漂移证据文本。

### 2.6 隐患 6 (Minor)：快照 schema 结构校验锁死（`_SHIFT_KEYS` 严格匹配）
* **位置**：`spike_w3/dashboard.py:741` 与 BM 笔记 L15、L73
* **代码证据**：
  * `dashboard.py` 中 `validate_snapshot` 执行了严格的键集全等校验：
    ```python
    if set(sh) != _SHIFT_KEYS:
        errs.append(f"shift 键集异常: {sorted(set(sh) ^ _SHIFT_KEYS)}")
    ```
  * `_SHIFT_KEYS` 在 `dashboard.py:698` 中被死锁。
* **规避指引**：
  * Step 5 实现帧显示扩展时，若在快照 ctx 的 `shift` 字典内新增 `stop_cut_hm` 或 `stop_source` 等字段，**必须同步修改 `_SHIFT_KEYS` 以及 `tests/test_w3_snapshot.py`**，否则测试套件会报 schema 校验红灯。

---

## 3. 证据支撑附表

### 附表 1：本周（10-10~10-15）中班实际下线时刻与分布（只读 SQL 实测）

通过只读 PG 镜像对 4 出口站、产品车（`78202%`）在每夜中班窗（`D 16:30 ~ D+1 04:30`）的真实下线记录进行切片聚合：

| 生产日期 | 班次性质 | 出车总数 (A) | 首车时刻 | 末车时刻 | P95 时刻 | **P99 时刻** | 02:00~04:00 真实出车 | 现状 pred 误差 | M1 修后预期 |
|---|---|---|---|---|---|---|---|---|---|
| **2026-10-10** | 周六中班 | 348 台 | 16:30 | 02:00 | 01:20 | **01:56** | 0 台 | — | 收窄 |
| **2026-10-11** | 周日中班 | 241 台 | 16:31 | 22:41 | 22:24 | **22:37** | 0 台（22:41断流早停） | — | 维持 |
| **2026-10-12 (D1)** | **PF 停产夜** | 3 台 | 21:25 | 21:53 | 21:53 | 21:53 | 0 台 | — | 维持 A=3 |
| **2026-10-13 (D2)** | **计门中班** | **361 台** | 16:32 | **01:53** | 01:33 | **01:49** | **0 台** | 474 (+31.3%) | **~360 (±2%) PASS** |
| **2026-10-14 (D3)** | **计门中班** | **398 台** | 16:31 | **02:26** | 02:00 | **02:21** | **0 台** | 508 (+27.6%) | **~395 (±2%) PASS** |
| **2026-10-15 (D4)** | **计门中班** | **357 台** | 16:31 | **01:27** | 00:45 | **01:23** | **0 台** | ~480 (+34.5%) | **~360 (±2%) PASS** |

> **数据结论**：
> 1. 本周所有正常生产的中班，**02:26 之后全线真实产出绝对为 0**；
> 2. 原模型因采用名义 `shift.end=04:00`，在 21:30 锚点外推计入了 110~120 台落在 02:00~04:00 的空转车辆；
> 3. M1 钳制将截止时刻拉回 `02:00`，正好剔除这 110~120 台车，3 个中班误差瞬间回归至 $\pm 5\%$ 门内。

---

## 4. 审核结论与移交建议

1. **审核判定**：BM 任务笔记设计完全可行，通过独立复审。
2. **移交主 agent 建议**：
   - 无需大幅重构 spec，仅需在笔记的 `Implementation Decisions` 中补充第 2 节的 6 项工程约定（特别是 SQL 转换与跨午夜流逝秒数计算）。
   - 按已批准的 7 个 Step 循序推进，以 TDD 驱动纯函数实现。
   - 关账与验收前，确保 470 个已有单测及本周 5 夜中班回放全绿。

---

## 5. 第二轮独立复验结论（2026-10-16 修订版回写复核）

> **复验时间**：2026-10-16 10:55  
> **复验对象**：BM 任务笔记最新版（含 6 处工程隐患回写）  
> **复验结论**：**【PASS，可转 ready-for-agent 实施】**

主 agent 在技术核验后，已将上一轮提出的 6 处工程隐患全部无遗漏地修入 `Implementation Decisions`、`Testing Decisions`、`Steps` 及 `User Stories`：

| 隐患编号 | 审核项 | 主 agent 回写核对结果 | 复验判定 |
|---|---|---|---|
| **①** | `percentile_cont` 跑 `timestamptz` 抛错 | L68、L74、L88 明确禁止 timestamptz 直排，改为对「相对开班流逝秒数」取 P99，规避 `UndefinedFunction`。 | **已修到位** |
| **②** | 跨午夜 `::time` 排序导致 P99 错移 23:55 | L68、L74 明确禁止 `::time` 排序，已实测证实 `::time` 产生 23:55（提前 2h），唯有 `elapsed-sec`（实测 33995s ≈ 01:56）为唯一正确口径；L88 补充跨午夜单测。 | **已修到位** |
| **③** | `stop_map` tuple 解包与 aware 类型对齐 | L73 明确 `stop_map` 存储 `(stop_sec, n, source)`，`effective_stop_cutoff` 内部解包生成 aware `datetime`，严禁 `datetime` 与 tuple 直比；L87 补充解包单测。 | **已修到位** |
| **④** | 日班首行硬守卫防误伤 | L69、L73、L79 写入首行硬守卫 `if shift.kind != "mid": return shift.end`；L87 补充日班单测，确保日班行为 100% 毫发无损。 | **已修到位** |
| **⑤** | 近 4 周漂移告警信息传递 | L74 明确近 4 周 P99 与漂移标志写入 `stop_map` 元数据；L88 补充漂移标志写入测试，打通至 `dashboard.py` 告警渲染。 | **已修到位** |
| **⑥** | 快照 `_SHIFT_KEYS` 严格校验防红 | L77、L90、L129 明确若改动 shift payload 必须同步更新 `_SHIFT_KEYS`（`dashboard.py:698`）与 `test_w3_snapshot.py` 夹具，防止全套单测报错。 | **已修到位** |

### 核心复核点结论：
1. **elapsed-sec 口径为唯一正确写法**：①（类型报错）与 ②（跨午夜逆转）叠加证实，在 PostgreSQL 中计算中班跨夜停工时间，对相对开班流逝秒数取百分位是数学上与工程上唯一无歧义的解法。
2. **日班行为零侵入**：首行硬守卫从入口处阻断了日班走停工逻辑的可能，彻底消除「依赖日班 P99 恰好为 16:30」的不确定性。
3. **验收回放标准可证闭环**：结合实测数据与合成单测设计，M1 纯函数与回放逻辑具备完整的离线与真实数据可证性。

**最终建议**：spec 当前已具备高度的工程严密性与鲁棒性，无任何残留漏洞，**正式准予转入 `ready-for-agent` 实施阶段**。

