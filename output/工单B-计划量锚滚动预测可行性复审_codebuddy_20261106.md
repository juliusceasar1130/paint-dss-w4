# 工单 B — 计划量锚在 5 分钟滚动预测（生产在线）下的可行性复审（codebuddy）

> 2026-11-06。实证脚本 `scratch/codebuddy_rolling_feasibility.py`（a_of/build 延迟实测 + 26 班 dprog(t) 全轨迹）；在线路径逐行读 `dashboard.py make_t6_hook/build_t6_components`、`alert_engine.py evaluate`、`predictor.py predict/plan_anchor_predict/build_plan_anchor_tables`。
> **一句话裁定：方案 A 可行且 5h 单点门是正确设计（连续门控 p(t) 有实证反证）；接线点在 hook 层不改引擎；但发现一个必须先拍板的口径碰撞——shift 目标按工时对半拆 vs 残量 pred，会让每个正常中班从班首起恒定红。**

---

## 一、在线路径图（复审底座，先对齐事实）

生产在线 = T6 主循环每 5 分钟一帧调 `make_t6_hook` 的 hook（`dashboard.py:596-679`）：

```
每帧: pv = _pool_view(pool, t, tables, comp_excl, cfg)     # 池直推 by_vehicle（:604）
      a_fn_local = predictor.a_of(conn_, s, t_)             # A(t) 实时查库（:607）
      alerts = engine.evaluate(t, [active], day_done,
                               pred_fn=lambda s,t_: pv,     # ← pred_fn 返回 pv（:654-658）
                               a_fn=a_fn_local)
      ctx = build_frame_ctx(..., pred_fn=(lambda t_: pv), ...)  # 帧显示同源（:660）
```

- **alert_engine 引擎侧已完全就绪**：`evaluate` 内 `plan_source` 三分支（可靠→采信 pred / 不可靠→跳过 scope=N-a / day_total 选项 B）都在（`alert_engine.py:222-279`），引擎零改动；
- **predict() 的 plan-anchor 早退分支 `by_vehicle={}`**（`predictor.py:446-465` 实读）——直接把它接进在线 pred_fn 会清空 dashboard 车辆表；
- stream_pipeline 是数据管道（上游池维护），不含 hook 调用节拍本身。

## 二、逐问裁定

### Q1 可行性：方案 A 可行；5h 前显示"预测=计划量"有意义但要标注来源

- 方案 A 下 pred 是**时间不变量**（H_plan 常量 → 5h 一步修正 → 常量），5 分钟滚动 = 重绘同一数 + A(t) 新鲜度。技术上无障碍；
- **5h 前的信息量分班种**：中班 H_plan = total − day_act，班首（16:30）即可得且**吸收了日班实际**（有信息）；日班 H_plan = plan×share 是纯计划基线（无进度信息）；
- **业务建议**：显示，但 UI 用已有的 `plan_source=plan_anchor` 标注"计划锚"（日班尤其不要伪装成投影）；不显示会在 dashboard 留 5h 空窗，且去抖状态机需要基线档；
- 5h 前不门控（方案 A 本意）——这正是下文 Q5 实证支持的：5h 前门控=大面积假触发。

### Q2 在线接线：hook 层换 pred_fn，不改引擎（推荐），不把引擎改调 predict()

**推荐接法（改动集中在 `make_t6_hook`）**：
```
开关开（cfg.plan_anchor_enabled=1）时，hook 内：
  r = plan_anchor_predict(conn_, s, t_, pa_tables, cfg_, stale=guard_stale)  # 纯计算+1次a_of
  pred_fn 返回 merged 帧：
    r 可靠   → {"pred": r["pred"], "plan_source": r["source"], "plan_reliable": True,
               "by_vehicle": pv["by_vehicle"], ...}      # ← 保 by_vehicle，车辆表不清空
    r 不可靠 → 维持现行 N-a 语义（引擎 skip scope；是否落回 by_vehicle 路径需拍板，
               Phase2 拍的是"不采信"，落回=恢复 A+0 误报路径，不建议）
  build_frame_ctx 的 pred_fn 同步用 merged 帧（headline=pred 锚值，车辆表=by_vehicle）
```
- 引擎零改动（N2/N-a/N-b 分支现成）；`pa_tables` 见 Q3；
- **不推荐**让 alert_engine 改调 predict()：predict 需要 pool/tables/comp_excl 全套，且其 plan-anchor 早退分支 `by_vehicle={}`（实读 `predictor.py:456`）会把车辆表清空；
- STALE 已闭环：plan_anchor_predict 收 `stale` 参数 → plan_reliable=False → 引擎冻结，B3 熔断自然生效。

### Q3 p5/share 在线计算：每日批算（首帧懒算 + memoize），绝不每帧算

- `build_plan_anchor_tables` **实测 3033ms/日期**（~285 次窗口计数查询）——每帧算不可接受，每日一次完全可接受；
- 在线形态：hook 首帧遇到新日期 → 懒算当日 tables 并按日期 memoize（或班界 04:40/16:25 预算）；日期翻转时重算。p5/share 窗只含 D−1 及以前 → 天然无泄漏；
- **act≥50 过滤在线无特殊问题**：过滤对象是历史完结日的统计（静态），build 函数已实现（`predictor.py:376`）；
- 附带通用性缺口（沿袭前几轮）：build 的 p5 中班窗硬编码 [16:30,21:30)/[16:30,04:00)（11h），10h/8h 中班需班型化；285 次逐窗查询可用"一次 SQL 拉全史+内存分窗"优化（我复审脚本做法，47k 事件 <1s），但 3s/日不值得先做。

### Q4 A(t) 实时查库性能：实测无压力，a_of 本就在环上

- **a_of 实测（10-22_day 5h 窗，5 次）：21.2 / 8.0 / 6.8 / 7.8 / 6.9 ms，中位 7.8ms**（首次含预热）——占 5min 帧周期 **0.003%**；
- 关键事实：**a_of 今天就已经每帧在跑**（engine a_fn + ctx，每帧 1~2 次）——plan-anchor 不引入新查询模式；
- 唯一优化点：plan_anchor_predict 内部会对称 a_of（tables["A"] 缺失时，`predictor.py:267-269`）——hook 每帧算一次 A 注入 `tables["A"]` 可省重复查询（不做也无碍，8ms×2）；
- 与离线预计算无冲突：离线回放/在线 hook 各自构建 tables，互不共享。

### Q5 p(t) 连续曲线必要性：**不需要，实证反证充分**

26 班 dprog(t) 每 30min 轨迹（因果 56d p_h、act≥50；`scratch/codebuddy_rolling_feasibility_out.json`）：

| 证据 | 数字 |
|---|---|
| 班内某时点 dprog 越阈值（连续门控会触发） | **21/26 班** |
| 5h 时点在触发中（单点门触发） | 9/26 班 |
| → 连续门控的**假触发**（触发过但 5h 已恢复） | **12 班** |
| 触发区间 >1 连续段（显示抖动） | **6/9 触发班**（如 10-12_day 0.5-2.0 + 3.0-5.5、10-27_mid 2.0 + 3.5-9.0） |
| 日班早班 ramp 结构性假触发带 | 10/14 日班 0.5h 即触发、多数 4h 内恢复（如 10-22_day 0.5-3.5、10-27_day 0.5-3.5） |
| 先砍后放型 | 10-28_mid 触发 0.5-9.0 后恢复——连续门会在班中把 pred 砍下去又放回来 |

- 机制：p_h 是"历史平均累计进度"，而真实班内节奏有系统性 ramp（日班早晨爬坡、中班饭点）——**任何早于 5h 的进度比对都把 ramp 误判为落后**；5h（日 10:00/中 21:30）恰好越过 ramp 段，是判别力与反应时间的平衡点（这与门点当初的业务设定一致）；
- 且连续门控的组合语义未定义（取最新/取最差/滞回——每种给出不同 pred 序列），单点门语义干脆且与法定 G2 门定义对齐；
- **结论：方案 A 的"5h 单点门 + 5h 前显示 H_plan 不修"是正确设计，p(t) 不做**；
- 诚实披露：轨迹用单信号 mid 门（与上轮探针同偏离）+ 30min 采样（真实 5min 采样只会更抖）；但假触发结论由日班主导（生产规格日班本就是单信号），稳健。

## 三、新发现（主 agent 漏掉的）

**N1（最重要，必须先拍板再上线）：shift 目标口径碰撞 → 中班恒定红。**
`split_target` 按**工时对半**拆（11h/11h → 505/505，`alert_engine.py:390-403`），而实际日中产出比 ≈ **65/35**。plan-anchor 残量 pred ≈ 0.35×total vs 目标 0.50×total → mid delta 结构性 **−27~−35%**：
- 实算：10-22_mid delta=(1120−753−560)/560=**−34.5%**、10-13 −27.4%、10-27 **−30.7%（该日日班完全准点 +0.4%）**——全部 ≪ alert_red=−0.10 → **每个正常中班从班首起红**（去抖 10min 确认后全班红，零判别力、告警疲劳）；
- 这不是 plan-anchor 引入的新错——W4 KW39 回测（by-vehicle 路径）mid 已频繁红（−5~−30%，`output/w4-W4.4e-KW39-缺口告警回测.json` 实读 14 red+14 yellow）——但 by-vehicle 的 pred 随实际进度演化、转换带信息；plan-anchor 把它变成**班首即恒定红**，问题显性化；
- **建议（docs/05 口径变更，需 BM/用户拍板，非我裁定）**：plan-anchor 激活时 shift-scope target=H_plan（delta=(pred−H_plan)/H_plan）：正常班恒 0 → green；仅门控切入时 pred<H_plan → 负 delta → 告警=门控缺口告警。KW42-44 实测：正好 5 个门控班各出 1 条红（10-15/16/20_day、10-15/16_mid），信噪比最高；day_total 维持选项 B（delta≡0）不动。

**N2：plan-anchor 下告警形态变化要预期管理**：pred 常量化 → shift-scope 告警 = 班首 1 条基线 + 5h 门控至多 1 次转换（对比 by-vehicle 的连续转换流）。告警量骤降是特性不是故障，需在验收口径里写明。

**N3：merged 帧契约**：在线帧需同时承载 plan-anchor headline（pred/plan_source/plan_reliable）与 by_vehicle（车辆表）——predict() 早退分支两者不可兼得（by_vehicle={}），hook 层合并时注意别把引擎的"by_vehicle 不采信"判断绕掉（引擎只看 plan_source 分支，安全）。

## 四、落地清单（给主 agent）

1. **先拍板 N1**（shift 目标口径：H_plan 替代 split_target 或维持现状）——BM 记录，docs/05 同步；
2. hook 层接线（Q2 方案）：开关开 → merged pred_fn + 每日懒算 pa_tables（Q3）+ A 注入（Q4）；
3. UI：plan_source 标注"计划锚"（5h 前尤其）；车辆表保留 by_vehicle；
4. 告警验收口径：写明 N2 的形态变化（基线+门控转换）；
5. 不做 p(t)（Q5 实证）；不做每帧 tables 重算。

## 五、红线自检

- DB 只读（SET TIME ZONE 'Asia/Shanghai'，全程 SELECT）✓
- 生产学表未触碰 ✓；冻结基线 md5 未变（0e9844477727bad79b9925f250658427）✓
- 受跟踪文件零修改（本轮 git M 清单 0 项新增；仅新增 scratch/codebuddy_rolling_feasibility.py、scratch/codebuddy_rolling_feasibility_out.json 与本报告）✓
- 未改任何生产代码/门定义/口径 ✓（N1 建议待拍板）
- 过程披露：首版脚本 `time` 模块名被 `datetime.time` 遮蔽报错，已修复重跑；a_of 实测含 1 次预热样本已如实列出。

## 六、证据与复现

- 实证脚本：`scratch/codebuddy_rolling_feasibility.py`；轨迹输出：`scratch/codebuddy_rolling_feasibility_out.json`
- 在线路径：`dashboard.py:570-679`（hook/pred_fn/a_fn）、`alert_engine.py:195-280`（evaluate + plan_source 三分支）、`predictor.py:238-282`（plan_anchor_predict）/ `:323-382`（build_plan_anchor_tables）/ `:445-465`（predict 早退分支 by_vehicle={}）
- 口径碰撞数字：`alert_engine.py:390-403`（split_target 工时拆）+ `output/w4-W4.4e-KW39-缺口告警回测.json`（by-vehicle 时代 mid 已频红）
- 前序定案：接线三层拆分（`output/工单B-生产路径plan-anchor接线gap复审_codebuddy_20261106.md`）、N-a/N-b 语义（Phase2 复审/复验/最终复核三篇）、5h 单点门（`output/工单B-计划量锚多锚点复审_codebuddy_20261106.md`）

**完成**
