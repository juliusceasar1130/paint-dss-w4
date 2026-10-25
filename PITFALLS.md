# PITFALLS — 踩坑与调试经验症状索引

> **定位**：BM 线程笔记（`basic-memory/projects/paint-dss/`）踩坑条目的**授权症状索引快照**，与 README 口径表同属授权派生物。完整叙事（理由 / 讨论 / 日期）在 BM 笔记；冲突以 BM 为准。本文件为人工 / agent 维护快照，**不自动自愈**——靠关账时显式同步，未同步即漂移违规。
> **入选门槛**：只收**跨波次复发 / 环境 / PG / 协议层隐蔽性**、带**精确错误码或字面量**的坑；普通业务 typo 与单点代码 bug 禁入（归 BM 叙事与 CHANGELOG）。
> **检索**：撞新报错，先 grep 本文件症状关键词（错误串 / 退出码 / 命令形状），未命中再走 BM `search_notes`。
> **同步**：主 agent 解决新坑后**当场**登记 BM 线程笔记 + 本文件（task 内，不等波次关账）；非主 agent 遇坑在自己的产物（复审报告 / scratch）里提一句，主 agent 见到时收录；波次关账逐项核对本文件与 BM 同步。
> **条目格式**：标题（症状短语 + 错误串/退出码/命令形状关键词）+ 现象 / 根因 / 方案 / 出处各一行（根因可省），合计 ≤5 行。

## A. Windows / 环境 / shell

### P01 psycopg2.connect access violation / 0xC0000005
- **现象**：直调环境解释器 `...\envs\paint-dss\python.exe` 跑连库脚本，`psycopg2.connect` 处崩溃 exit -1073741819（0xC0000005），非必现（09-19 / 09-21 两次触发）
- **根因**：依赖 shell 的 DLL/PATH 状态
- **方案**：连库脚本一律 `conda run --no-capture-output -n paint-dss python <脚本>`；`conda activate paint-dss` 后交互直跑 `python` 正常
- **出处**：AGENTS.md 运行坑① · docs/15 §5 · 2026-09-21
- **变体（2026-10-19/20）**：同一处置下（conda run）连库脚本仍可能早期崩溃，新退出码 **1073807364（0x40010004 = STATUS_STACK_BUFFER_OVERRUN，/GS 安全 cookie 检查失败）**，**零输出**（死在 import/connect 阶段，第一行 print 都来不及）；本会话 2026-10-19 晚连续两次触发，同会话内 PG 服务器侧还出现过一次瞬断（`server closed the connection unexpectedly`，Arm A bootstrap 重建中）——三起均重启电脑后消失，与 P01 同属「环境 DLL/状态不稳定」家族；处置：先重试（非必现），连续失败/伴 PG 瞬断时重启机器，勿误判为代码回归

### P02 conda run -c 多行代码报错
- **现象**：`conda run -n paint-dss python -c "多行代码"` 报错
- **方案**：`-c` 仅限单行；多行必须走脚本文件
- **出处**：AGENTS.md 运行坑② · 2026-09-21

### P03 `ERROR conda.cli... failed` 误判为运行失败
- **现象**：门判脚本按约定 `exit 2` 时，conda run 打印 `ERROR conda.cli.conda_runtime.main ... failed` 行
- **方案**：属退出码上报约定而非运行失败，以产物为准
- **出处**：AGENTS.md 运行坑② · 2026-09-21

### P04 UnicodeEncodeError 崩溃（GBK 系统输出重定向含 ✓/✗/⚠）
- **现象**：GBK 系统下 python 输出重定向到文件含 Unicode 符号 → `UnicodeEncodeError` 进程崩溃
- **方案**：设 `PYTHONIOENCODING=utf-8`（控制台启动时 + 每脚本头部 `sys.stdout.reconfigure(encoding="utf-8", errors="replace")`）
- **出处**：docs/09 L91-93 · 内网实测 2026-10-08

### P05 PowerShell `*>` 重定向乱码烧进日志
- **现象**：PS5.1 `*>` 先按 GBK 解读子进程 UTF-8 输出再写文件 → 日志文件本身乱码
- **方案**：改用 cmd 的 `>`（原始字节直拷无转码）；PowerShell 查看日志须 `Get-Content -Encoding UTF8`
- **出处**：docs/09 L93-95 · 内网实测 2026-10-08

### P06 文件哈希幂等破坏（LF↔CRLF）
- **现象**：`read_text`/`write_text` 回环后哈希不一致，幂等检查误报"有变更"
- **根因**：Windows 文本模式换行 LF↔CRLF
- **方案**：文件哈希比较 / 临时副本必须字节级（`read_bytes`/`write_bytes`）
- **出处**：CHANGELOG W3-T1 踩坑 · 2026-09-27

### P07 产物覆盖事故（重跑前核哈希）
- **现象**：09-21 产物被重跑 / `write` 工具整文件覆盖（追加必用 `edit`）
- **方案**：重跑前核磁盘文件哈希；追加内容用 `edit` 不用 `write`
- **出处**：docs/15 §5 · CHANGELOG W3-T6 · 2026-09-21

### P29 后台运行日志全程为空（stdout 块缓冲）
- **现象**：后台长任务 `conda run … python <脚本> > log 2>&1`，日志文件全程空（print 不刷盘），分不清「在跑 / 崩溃 / 完成」，只能靠进程数 + 产物 mtime 猜
- **根因**：Python stdout 重定向到文件（非 TTY）默认块缓冲，print 攒满或进程退出才批量写盘
- **方案**：要轮询日志的后台长任务一律 `python -u`（unbuffered）或设 `PYTHONUNBUFFERED=1` 启动，日志随写随刷、进度可查
- **出处**：2026-10-20 锚点测量双臂后台回放日志全程空 · retro #1

## B. Postgres / SQL

### P08 班次边界错位 8 小时（会话默认 UTC）
- **现象**：时间 / 班次查询边界全部错位 8 小时
- **根因**：会话默认 UTC，工厂时 = Asia/Shanghai
- **方案**：每个会话 `SET TIME ZONE 'Asia/Shanghai'`（`common.connect()` 已做，新脚本勿漏）
- **出处**：AGENTS.md 数据访问 · docs/15 §5 · 常设纪律

### P09 psycopg2 `execute()` 返回 None（禁链式 fetch）
- **现象**：`conn.execute(...).fetchall()` → `TypeError: 'NoneType' object has no attribute 'fetchall'`
- **根因**：本环境 `connection` 无 `.execute()`
- **方案**：一律 `cur = conn.cursor(); cur.execute(...); cur.fetchall()`
- **出处**：CHANGELOG W3-T4 真库踩坑 · 2026-09-25

### P10 SQL 站名单双引号静默查空
- **现象**：站名用双引号 → 静默查空 / 潜在 bug（`_A_OF_SQL`/`_EXIT_HOURS_SQL` 曾中招）
- **根因**：双引号 = 标识符，非字符串字面量
- **方案**：站名单单引号；测试断言单引号形状
- **出处**：CHANGELOG W3-T4 真库踩坑 · 2026-09-25

### P11 MDS_DATA flag 正则全 NULL
- **现象**：用 `flag=` 类正则从 `"MDS_DATA"` 提取 flag → 全 NULL
- **根因**：flag = 定长位 139，非键值对
- **方案**：`SUBSTRING(h."MDS_DATA" FROM 139 FOR 1)`
- **出处**：CHANGELOG W3-T4 · docs/13 L339 · 2026-09-25

### P12 全表窗口函数崩 Postgres
- **现象**：全表（633.9 万行）窗口函数查询崩库 / 超时
- **方案**：一律 ts 区间有界 `GROUP BY`（先时间窗收窄再聚合）
- **出处**：CHANGELOG W3-T2 质量门 · docs/15 §5 · 2026-09-24

### P13 EXTRACT(EPOCH) 是秒，误当分钟
- **现象**：中班三分类失效、全窗中班一律判 11h（阈值 300/510/630 是分钟，实取秒）
- **方案**：`EXTRACT(EPOCH FROM ...)` 返回秒，`/60` 转分钟；拉取后加自检断言（如 `_ml_max ≤ 800`）
- **出处**：w2 计划修订 I-1（superpowers/plans/2026-09-19-w2 L1848）· 2026-09-21

### P14 `round(double, 4)` 无重载
- **现象**：`round(p1,4)` 报错（double precision 无该重载，T3 实测复现）
- **方案**：`round(p1::numeric,4)`
- **出处**：w2 计划修订 7 · 2026-09-21

### P15 UNION ALL 分支直接带 ORDER BY / LIMIT
- **现象**：UNION ALL 分支直接带 ORDER BY / LIMIT 语义错误 / 报错
- **方案**：每分支子查询包裹后再 UNION
- **出处**：w2 计划 PG 坑（L43）· 2026-09-19

### P16 psycopg2 LIKE 内联通配符必须 `%%`
- **现象**：参数化 SQL 内联 LIKE 通配符写法存疑
- **方案**：内联 LIKE 通配符写 `%%`（双通配在 LIKE 里语义 ≡ 单通配，带不带参数序列传 `%%` 都正确，2026-09-19 实测）
- **出处**：w2 计划 psycopg2 规则（L42）· 2026-09-19

### P17 逐分支 join → Nested Loop 超时（>600s）
- **现象**：每分支各自 join，planner 选 Nested Loop（outer ff × materialized tmp_ev_base，~3.68M 行重扫，>600s 超时）；单 join 形式 ~6s hash join
- **方案**：join 预物化进 CTE（join 一次复用）
- **出处**：W4.2b 实测 · openwiki learner-pipeline · 2026-10-05

### P18 120h 窗 ID 序 ts 逆序率 52%（bootstrap 15min 超时）
- **现象**：bootstrap 按 ID 序喂 skew 分流 = 13.6 万次 per-car 日志子查询，15min 超时
- **根因**：120h 窗内 ID 序 ts 逆序率 52%（13.6 万条落 15min skew 窗）
- **方案**：拉取后按 (ts, ID) 排序再 dispatch
- **出处**：docs/03 性能踩坑定版 · 2026-09-24

### P19 MDS 空值字符集并非单一 `-`
- **现象**：「按 dash 判空」的解析逻辑把尾部 / Reserve2 的 `4`/`_`/空格误判为值
- **方案**：判空对照实测字符集（docs/16），不假设单一 `-`
- **出处**：output/mds_audit_report_recheck §6.9 · 2026-10-09

## C. Python / 代码

### P20 变量遮蔽（循环 / section 变量遮蔽顶层对象）
- **现象**：`for d, ... in day_audit` 遮蔽顶层 DataFrame `d` → TypeError 写产物前崩溃；G1 section `t0` 遮蔽顶层 `datetime.now()`（datetime−float）
- **根因**：静态验证（ast/grep/审查）检不出 NameShadowing
- **方案**：循环 / section 变量不与顶层对象重名；计划代码块须受控环境首跑验证后再定稿
- **出处**：w2 计划修订 7 · CHANGELOG W3-T4 首跑踩坑 · 2026-09-21/26

### P21 importlib 动态模块名禁含 `.`
- **现象**：`sys.modules` 注册名含 `.` → 模块重复执行 / 注册失败
- **方案**：注册名不含 `.`（无点形式）
- **出处**：CHANGELOG W3-T6 踩坑 · openwiki testing-strategy · 2026-09-28

### P22 JSON 产物含 Decimal 序列化崩溃
- **现象**：快照 / JSON 产物含 psycopg2 NUMERIC → Decimal 字段，`json.dumps` 崩溃
- **方案**：序列化前显式转 str / float
- **出处**：CHANGELOG W3-T6 踩坑 · 2026-09-28

## D. 数据 / 领域

### P23 幽灵车（出站后延续站回填收养已下线车）
- **现象**：120h 累积 3,028 台幽灵车——车出站后，连廊 / 总装交接记录站（09IS360/09IS350/K3IS230/K2IS165/K1IS225）仍发事件，中途收养把已下线车收回池
- **方案**：R4 双保险 = `POST_EXIT_STATIONS`（5 站，不在池仅审计不收养）+ 动态历史锁（已出站车未重过入口站前禁止任何非入口站事件触发收养）
- **出处**：docs/02 L83 · docs/03 R4 · 2026-09-24

### P24 cohort 污染（原始流 `LIKE '09IS%'` 取线别）
- **现象**：线别 cohort 从原始流 `LIKE '09IS%'` 构建 → 09IS360/350 是出口后记录站、几乎全车都过 → cohort 全量污染
- **方案**：cohort 必须从 `tmp_ev_base`（entry/exit 截断）构建
- **出处**：w2 计划 cohort 污染条款（L45）· 2026-09-19

### P25 死车移除误清 `_seen_row_ids`
- **现象**：死车移除连带清 `_seen_row_ids` → 生命周期去重失效（与出站站 / 延续站移除路径不一致）
- **方案**：只清 `_vehicles + _visited`（不变式成对）；`_seen_row_ids` 保留
- **出处**：docs/03 清理口径定版 · 2026-09-25

## E. 学习脚本 / 批处理

### P26 临时表无统计信息上的关联子查询退化（30+min 未返回）+ 杀查询 PG 瞬断
- **现象**：学表脚本 `SQL_LEARN_PATH` 对刚灌入的 `tmp_path_anchor`（~35 万行、无 ANALYZE）逐行关联 `ods.carbody_history`（760 万行）子查询 → 执行计划退化，30+ 分钟未返回；`pg_terminate_backend` 杀查询时 PG 瞬断（`server closed the connection unexpectedly`，P01 症状，重启前可重试恢复）
- **方案**：大表关联搜索一律先预物化成带索引的小临时表（`tmp_exit_ev` + `CREATE INDEX (BODY_ID, t)` + `ANALYZE` 两张临时表），学习 SQL 只查小表；临时表灌数后必须 `ANALYZE`（无统计信息 = 规划器盲猜行数）
- **出处**：W5 第3层 Phase 2 票2 实测 · 2026-10-20

### P27 ETL 事件序工件：ID 序 ≠ (DATE_EVT, ID) 序，状态机对比会分叉
- **现象**：任何「按 ID 流式 vs 按时间消费」的状态机（学习路径 `_stream_events` ID 序分页 vs 在线引擎 (DATE_EVT, ID) 序）在 ETL 插入延迟时解算出不同状态——S10 实测回放窗 3 车 @23IS170@10-12 06:0x：23IS170@06:01 的事件 ID（120632590 等）大于 25IS110 出环@06:03 的 ID（120632423 等），ID 序下离线机先见出环（loop_exited=True → 残留 139 不计返工 → eff=0），(ts,ID) 序下在线机未见出环（eff=1）；学习窗同类 eff 敏感逆序 154 对（全库相邻逆序 88,974 对之 0.17%）
- **方案**：先做**同序对照**定性（两机同以 (ts,ID) 序跑 → 0 不一致 = 状态机语义忠实，工件在数据不在代码），再量化涉事站逆序对；消费端用在线 eff 查表，统计影响可忽略则接受、不可忽略则改流式序重学
- **出处**：W5 第3层 Phase 3 票3 S10 实测 · 2026-10-20

### P28 契约护栏只护显式枚举：硬编码列表 + 退化自动信号 = 唯一护栏
- **现象**：W5 第三层 18001（TC3 三线返，docs/26 明列对偶码族 16001/17001/18001）漏出 `DUAL_CODES`，学表实存 eff=0 行 256/9,852 车被引擎消费；退出门 G1 校验 SQL 同样硬编码只查 4 码、测试只覆盖 17001——同一遗漏在三处复刻并全部「自证通过」（假绿）。自动纯度信号因「全轨迹布尔」退化（99.55% 车经 branch 站）失效，唯一有效护栏 = 手写黑名单
- **方案**：① 常量单一事实源（退出门/测试/引擎共用同一集合派生，不各自硬编码）；② 测试用**等值断言**非子集断言（缺项即红）；③ 族级验证不挑实例（穿透验证覆盖全族 × 全站，不选「最高风险单点」）；④ 用决定性测量（翻转率）而非代理信号（纯度比）定归属
- **出处**：W5 第三层全体复审（cc DS-1/DS-2 + agy 1.1）· D1 修复实测 · 2026-10-20

### P29 学习窗/回放窗边界约定差：日期串参数 vs 23:59:59 截止，跨协议对比锚点会错位
- **现象**：rv3pi 重算脚本用日期串传窗参（`ev_base_sql("…","2026-08-15")` → PG 解释为当日 00:00，base 不含末日），学习器 main 用 23:59:59 截止（base 含末日）→ 同窗参数下 base 人群差 51,854 事件（3,632,841 vs 3,684,695）；S4' 事件量「逐位相等」检查按 rv3pi 前值套在 23:59:59 学表上必 FAIL（实测 179,816 vs 179,025，Δ=末日出口车 +791）。更隐蔽的是 eff 流窗（右开 `< end`）两种约定下相同 → 学习人群逐位一致，只有 base 全集差。另一变体：绝对锚点门（≤9h，在锚点窗标定）被误套到长窗（含不同拥塞期）→ 假 FAIL（9.92h vs 现网 24.14h 实为大改善）
- **方案**：① 跨协议事件量/锚点对比先对齐窗约定（同用日期串或同用 23:59:59），再比数字；② 事件量哨兵改用独立界（下界=小窗协议前值、上界=×1.05 防膨胀），不做逐位相等；③ 绝对锚点门只在标定它的窗上生效，跨窗用相对不恶化门；④ 需要逐位一致时用交集验证（按产生锚点的协议重算，证派生协议一致）
- **出处**：W5 环内表 eff 键重学与分环窗刷新执行（S4' 两度 FAIL 归因 + A/B 长窗门判修正）· 2026-10-22

### P30 pandas 3.0 时间单位：datetime64 分辨率 ≠ Timestamp.value 纳秒
- **现象**：`datetime64` 默认分辨率可能是微秒，而 `pd.Timestamp.value` 是纳秒；混用在有序查找/比较（`searchsorted`）里量纲不一致，把「锚点前最后站」错解成「全程最后一站」，数值静默错位、无报错
- **方案**：数值比较前一律 `to_numpy(dtype='datetime64[ns]').astype('int64')` 统一纳秒；复跑勿改回裸 `astype('int64')`
- **出处**：herdr claude 注蜡bypass段改善模式挖掘研究（output/注蜡bypass段改善模式挖掘-研究报告_20261024.md §8.3）· 2026-10-24
