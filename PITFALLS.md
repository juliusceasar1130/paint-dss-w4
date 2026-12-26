# PITFALLS — 踩坑与调试经验症状索引

> **定位**：BM 线程笔记（`basic-memory/projects/paint-dss/`）踩坑条目的**授权症状索引快照**，与 README 口径表同属授权派生物。完整叙事（理由 / 讨论 / 日期）在 BM 笔记；冲突以 BM 为准。本文件为人工 / agent 维护快照，**不自动自愈**——靠关账时显式同步，未同步即漂移违规。
> **入选门槛**：只收**跨波次复发 / 环境 / PG / 协议层隐蔽性**、带**精确错误码或字面量**的坑；普通业务 typo 与单点代码 bug 禁入（归 BM 叙事与 CHANGELOG）。
> **检索**：撞新报错，先 grep 本文件症状关键词（错误串 / 退出码 / 命令形状），未命中再走 BM `bm_search`。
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
- **变体（2026-11-15）**：无 Unicode 符号、纯中文 CJK 输出 → 不崩溃但**静默乱码**（`python -c` 直接打 catalog stage 分布，中文变 `Ԥǻע` 类怪字符；git-bash 直打控制台，无重定向）——处置同本条：产物写 UTF-8 文件（`encoding='utf-8'`）再读回，或 `PYTHONIOENCODING=utf-8`；控制台显示的中文不可信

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

### P34 截图/图片转录：视觉通道全关，且截图可能比 xlsx 表单新
- **现象**：用户把排班表/报表**截图**发给 agent 要求转录，但 `models.json` 全部条目 `input` 均为 `["text"]` → pi 把图片剥成占位符；绕过 pi 直连 ninfer 发 image_url 报 400 `vision_disabled`（服务端关）；换 qianfan glm-5.3 报 `image_url is only supported by certain models`。即当前环境**无任何可用视觉通道**，不等于“这条需求做不了”。另一头：同一周的两处数据源会不同步（本次 `KW46.jpg` 截图 11-13 版 vs `2026每周生产计划.xlsx` 的 KW46 sheet 11-10 版，周四/周五/周六进出车全不同，xlsx 版自身与分条线行对不上、截图版自洽）
- **方案**：① 兜底用 Windows 自带 `Windows.Media.Ocr`（PowerShell WinRT，中英混排可用，免装 OCR 依赖）：`StorageFile::GetFileFromPathAsync` **只吃反斜杠路径**；中文输出先设 UTF8 否则控制台 GBK 压成 `?`；单次 OCR 图宽别超 ~3300px（6564 宽条带直接空结果），按“行带 × 左右半”裁切后放大 6x；字高只剩 8px 时 OCR 仍会漏，最后一招用 `PIL+numpy` 打**逐像素 ASCII 艺术图**肉眼看字形（靠它对出 `B/A` 班组行、`11/11` 工时行、`PF` 停产格）
  ② 若能落回源文件（xlsx 同一 sheet）优先读单元格，不依赖 OCR；③ 两处数据源不一致时以**用户最近一次给的载体**为准（本次=截图），并在 `plan_inbox/README.md` 该周行写明“载体日期 + 差异明细”，防下次回放误判为转录错误；④ 写完用 `spike_w3.plan_loader.parse_csv` 冒烟（`bad_rows=[]` + 周日进 `rest_days()`）
- **出处**：KW46 周计划录入（2026-11-13，`plan_inbox/week_plan_2026KW46.csv`）· retro 登记于 BM 线程笔记同日节

### P36 .ps1 丢 UTF-8 BOM（write/edit 后中文注释被 PowerShell 5.1 按 GBK 读乱码）
- **现象**：`write`/`edit` 工具写 .ps1 为 UTF-8 **无 BOM**，Windows PowerShell 5.1 默认按系统 ANSI（GBK）读无 BOM 的 .ps1 → 中文注释/字符串乱码报错（解析失败或变量名被烧坏）。本会话改 `deploy/setup_task_scheduler.ps1`/`deploy_drill.ps1`/`run_forever.ps1` 时**每次 write/edit 后都要手动重加 BOM**（Python bytes 补 EF BB BF），一次会话重加 14 次；漏加则该 .ps1 一跑就炸。
- **根因**：write/edit 落盘不带 BOM；PowerShell 5.1 对无 BOM 的 .ps1 不假设 UTF-8，按 GBK 解码。
- **方案**：确定性 pytest 测试 `tests/test_ps1_bom.py`——任何含非 ASCII 的 .ps1 必须以 `EF BB BF` 开头，否则 fail 并列出违规文件 + 修法。搭进现有 `pytest tests/` 检查命令（无新 pre-commit 基建），跑一次套件即拦截。正向 pass / 负向（造无 BOM 中文 .ps1）fail 已验证。
- **出处**：2026-11-15 一键部署闭合（三个 deploy .ps1 反复丢 BOM）· retro 候选 #3

### P43 Windows pytest `--basetemp` 过长触发 `os.link` `[WinError 3]`
- **现象**：PSIS 完整回归在长临时根下的 B1-12 归档目标达 264 字符，`os.link` 返回 `WinError 3`，同轮 U09 底图上传由 201 变为 503。
- **方案**：在短路径下每轮分配唯一 `--basetemp`，日志另存。同一冻结工件改用短临时根后，原 204 项与新增 12 项全部通过。
- **出处**：PSIS 方案主线「P1 第一批第三轮整改验收」· 2026-12-26。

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

### P35 LAG/LEAD 先 WHERE 过滤目标站再开窗 → 前驱全 None / 驻留口径错
- **现象**：算 prev_station / 单跳驻留时先 `WHERE station IN (目标站)` 再 `LAG(...) OVER (PARTITION BY body ORDER BY ts)` → 前驱全 None（或只剩同站自环），误判「该线无入口站」；单跳驻留变成同站两次事件间隔
- **根因**：窗口函数只见过滤后行集，全车轨迹被截断
- **方案**：CTE 内全车序列（不带站过滤）先开窗，外层再过滤目标站；前驱分布与单车全程轨迹互证（模板 `scratch/_qcl_t13_gate_probe.py` seq CTE）
- **出处**：BM 线程笔记 2026-11-14 勘误 [pitfall]（电泳线入口误判）· 2026-11-15 补索引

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

### P42 pymssql 连 SQL Server 默认 TDS 版本被拒（20002 TDS server connection failed）
- **现象**：`pymssql.connect` 连面漆外喷站 SQL Server（`.98`/`.129`）默认参数报 `OperationalError: (20002, 'TDS server connection failed')`，13-14ms 快速失败（非超时）；同库 DBeaver（微软/jTDS 驱动）能连
- **根因**：pymssql/freetds 默认（`tds_version=None`）发出的 pre-login 被部分实例拒绝；显式 TDS 7.0 通过（失败在握手、认证前 → 非账号/网络不通）
- **方案**：连这些 SQL Server 一律显式 `tds_version="7.0"`（`pymssql.connect(..., tds_version="7.0")`），三台统一最干净
- **出处**：面漆外喷站 3 库读取测试（`scratch/_tbproduction_*.py`）· 2026-11-24 · BM 线程笔记同日节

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

### P31 写议案/报告前不对账 `output/`：漏读同日已落盘结论，议案把已否证方案当"下一步"
- **现象**：主 agent 15:50 写开发方向议案，把 Arm20/21/22 列为"下一步实验"并保留"双成分+分段 w 为主修"；而 14:59 已落盘 `output/工单B-Arm20-23决策实验-研究报告_20261105.md`（Arm20 4/6、Arm21 4/6、Arm22 只改善 0.12pp、报告已判"分段 w 不成立""表形态已穷尽 24 臂""A 降为辅助"）。双审均以"证据链未对齐"为第 1 硬伤打回。同批还有：臂数四处不一致（BM 卡 16 / Arm16-17 报告 22 / Arm20-23 报告 24 / 最新 JSON 27）、四套 KW42 基线混用无协议指纹
- **方案**：① 写议案/复审/关账文档前先 `ls -lt output/ | head` + `ls -lt scratch/*_out.json`，把当日新落盘产物全部读一遍再动笔；② 议案设"证据清单"节时，清单必须与当日 `output/` 增量对齐（缺项即红）；③ 臂数/基线等计数类事实，取证源固定为最新 JSON（`*_out.json` 的 `arms`/`g2` keys），不从旧报告文字抄；④ 任何 G2 数字旁标注协议指纹（法定 5.59 / both_stop 5.74 / 现网 6.70 / 双腿关 23.18 不可混用）
- **出处**：工单 B 开发方向议案 + pi 复审 §1.3 + codebuddy 复审 §1.4（双审共同第 1 硬伤）· 2026-11-05

### P32 探针分组用 `dict.get(d, 0)` 把"无事件日"并入档位：样本膨胀 + 效应污染 + 可加拆解失效
- **现象**：`scratch/probe_line_vs_exit.py` 组 A/B 用 `low_days = [d for d,v in main.items() if v<300 and d in byday]`（27 天），组 C/D 却用 `for d in byday: if main.get(d,0)<300` —— `main.get(d,0)` 把"当日无 01IS205 入口事件"的停产/零入口日也算进低产档，样本从 4,874 膨胀到 6,734；据此得出的"低产日面漆1线开→更慢 7.94h"在正确口径（27 天）下是 **5.51h**。更严重的是三段对照（总量档 → K3 → 1线）把不同天集的数字并列比较，掩盖了三维交互（控制 K3 后效应强异质：K3可用 +11.03h / K3停 +1.20h），使"一维可加拆解"的结论整段失效
- **方案**：① 分组前先显式定义并打印"参与分组的天集"（`len(days)` 与集合哈希），各对比组共用同一 `days` 列表；② 缺失值不隐式填 0——用 `None` 并显式排除，或在 SQL 侧 `INNER JOIN` 日表过滤；③ 任何"分档 → 再分档"的效应拆解，必须先做**分层交叉表**看异质性，异质则禁止报可加结论；④ 效应结论须附阈值敏感性（th=20/50/100/200）与时段排除检验（剔除停机周）
- **出处**：工单 B 低产线体探针 + codebuddy 复审 §1.3 B1（样本口径与混杂）+ pi 复审 Q2（三重检验）· 2026-11-05

### P33 把「产品结构变化」误读成「产量变化」：分层结论用代理变量当条件化维度
- **现象**：按日产量分档看 `17IS200→下线口` 的 rem，得"低产日 p50 32~45h vs 高产日 5.07h（6~8.9 倍）"，据此设计"按 `total_plan` 产量档条件化 rem 表"。真实根因是**出口车型结构**：4 法定下线口各对应不同专属车型（K3IS140=2N54Y-/IM186- 主线；1J440RB=YM33J-/YM34K-/YM31H-/XV32Q- Audi 紫线；K1IS135=DM833- 98.1%），低产日当天上线的主线车还没到 K3（入口仅 6~42 台、K3=0），当天出的是**积压的慢路径车型**（紫线 rem 25~34h、DM833- 走黑顶环）→ 合并算 rem 就是 30~45h。按主口占比分层才是真信号（>80% 5.14h / <20% 45.57h，8.9 倍）；同产量档内控制后结构增量仅 0.87h（高产档）、中产档反向（8.83 vs 14.84h）
- **方案**：① 任何"按 A 分层看 B 差异"的结论，必须补"**控制 A 后看 C 是否仍有稳定增量**"的检验——若无，A 只是 C 的代理；② 分母事件有多个专属出口/专属通道时，先做**出口/通道 × 车型构成交叉表**再解读总量差异（出口 0 车 ≠ 出口停摆，可能是专属车型缺席）；③ "低产""高产"这类总量档，在结构可变场景下不得直接作学表条件键
- **出处**：工单 B 二次修正（用户业务事实"注蜡车间与 bypass 不同车型有不同专属出口"）+ `scratch/probe_port_bodytype.py` / `probe_rem_vs_portmix.py` · 2026-11-05

### P34 干跑"通过"≠注册路径可用：干跑在 return 处提前退出，永远执行不到 Register 行
- **现象**：`deploy/setup_task_scheduler.ps1` 的干跑分支在 `Register-ScheduledTask` 之前 `return`，因此干跑只验证对象构造/字段打印，**永远不执行注册绑定**。脚本用了 PS 5.1 不存在的 `-TaskObject` 参数（正确是 `-InputObject`），非干跑路径第一个任务即抛 `ParameterBindingException`、三任务一个注册不上，但两条干跑都"通过"。连续 3 轮 subagent 审核（均只跑干跑 + 静态读）全栽在这——干跑证据无法覆盖注册路径的参数绑定错误
- **方案**：① 凡"干跑/preview"分支在真正执行语句（Register/写盘/网络调用）之前 `return` 的，干跑通过**只能证明"构造阶段无错"，不能证明执行路径可用**；审核/复验必须把"执行路径的参数/命令是否在本机真实有效"列为独立核对项（本机 `Get-Command <cmdlet> -Syntax` 核对参数名）；② 关键 cmdlet 的参数名在写脚本时就 `Get-Command ... -Syntax` 机验，不靠记忆（`Register-ScheduledTask` 无 `-TaskObject`，只有 `-InputObject`）；③ 完整执行路径（注册→验证→注销）用一次性自清理演练脚本实跑（`deploy/deploy_drill.ps1`），需交互式管理员 PowerShell（UAC）；④ 审核报告里若"本会话无 shell/未跑非干跑路径"，注册路径**从未被任何一轮实跑**，不能凭干跑判通过
- **出处**：工单 B 一键部署闭合 claudecode pane 最终复审（output/工单B-一键部署闭合复审_claudecode_20261114.md P1）+ 主 agent 非管理员实跑取证（错误从 ParameterBindingException 变 PermissionDenied 证明 -InputObject 绑定成功）· 2026-11-15

### P36 share 计算「按 prev×f139 分组车级去重数再求和」→ 双重重复计数静默压低占比
- **现象**：算 rework_share 用 `GROUP BY prev,f139` + `COUNT(DISTINCT body)` 再跨组求和 → 同车 f0/f1 各计一次、同车经 015/120 两入口各计一次；3线 4月 77.34% vs 自洽车级 79.07% vs 事件级 79.36%，数字貌似合理实则口径错（v5 B2 数值作废事故）
- **方案**：事件级 `COUNT(*)` 或车级干净 cohort（先全车去重再分类）二选一，不可混；报数必注口径（事件/车级、含/剔 AS、窗型）；双口径交叉差 >1pp 必须查因
- **出处**：W6-T1.2 v5 终审 cc §2.1（output/w6-t1.2方案v5-终审_cc_20261115.md）· 2026-11-15

### P37 matplotlib `bbox_inches="tight"` + 默认 subplot 边距锁死像素图宽：密度布局 pitch 与 fig_w/归一总量无关
- **现象**：`figsize=(23,9.5)` + `savefig(bbox_inches="tight")` 渲染密度布局图，改 `fig_w` 或归一总量 `scale=17/total→22/total` 后 PNG 恒为 2703px（18in）宽——默认 left/right margin 把 axes 压到 figure 宽的 ~77.5%，tight crop 只裁空白不扩内容；块内 pitch 实测仅从 9.03px 变 10.0px（标签宽 17.8px 不变），宣称的 26px pitch 与实测差 2 倍。叠加 `ax.get_position().width`（figure 分数 0.98 而非像素）漏乘 `fig.get_size_inches()[0]` 的单位 bug，簿记宽放大 23 倍、碰撞检测全盲回退默认位，反新增硬碰撞
- **方案**：① 密度布局图必须 `fig.subplots_adjust(left≈0.01, right≈0.99)` full-bleed，图宽才随 fig_w 走；② 算 px_per_unit 用 `ax.get_position().width * fig.get_size_inches()[0] * fig.get_dpi() / xlim_range`，量纲自检（正常 100–200 px/unit，算出个位数/几十就该怀疑）；③ 文本重叠判据用真实 extent（spy `Axes.text` 拦截 window extent，spy 渲染 md5 与官方对钉），不用公式复刻 bbox——字号是像素不变量，不随数据 scale 变，公式 bbox 会系统性误判「归零」
- **出处**：工艺区地图 T5 复审 P1-1 四修四验（output/工艺区探测点地图-复审_qoder_20261116.md §9–§12）· 2026-11-16

### P38 herdr agent 长会话静默退出：结果丢失，须在幸存 pane 重启重发
- **现象**：claude/qoder 等 agent 长会话（10–40 分钟深度分析）跑完或跑着进程消失：`herdr agent get <name>` 报 `agent_not_found`，pane 有时幸存（缓冲只剩裸 PS 提示符=结果丢失）有时同死；重发前若 pane 被占，`agent start` 报 `agent_pane_busy`/`agent_name_taken`
- **方案**：① 长任务期间短轮询（25–30s 一次）而非长 sleep，及时发现退出；② 幸存 pane 直接 `herdr agent start <同名> --kind <kind> --pane <id>` 重启（新 terminal，干净上下文）重发任务书；③ 任务书写成自包含（范围/红线/证据位置/报告路径），重发零成本；④ 让 agent 把结论写文件（报告落盘）而非只打终端——进程死了报告还在；⑤ 卡死识别：成本/上下文 % 连续 5 分钟纹丝不动 = 卡 auto-compact 边界，`send-keys Escape` + `ctrl+c` 打断后重启
- **出处**：工艺区地图 T3/T5 期间 claude-worker、qoder-review 多次退出（2026-11-16）· 2026-11-16

### P39 qodercn（Qoder CLI CN）非 Auto Mode 时 Bash 命令逐个弹权限确认
- **现象**：herdr 派 qodercn 跑含 Bash 的只读复审，herdr 侧状态表现为 `blocked`（非 working），实际是 CLI 内「Allow this command to run?」弹窗在等输入；不处理就一直 blocked
- **方案**：`herdr agent send-keys <name> Enter` 放行（选 Allow once）；或启动时进 Auto Mode（`Shift+Tab to Don't Ask`）。poll 到 blocked 先 `agent read` 看是不是弹窗再动手
- **出处**：工艺区地图 T5 复审派单（2026-11-16）· 2026-11-16

### P40 `shop_topology.json` 节点 stage 属性滞后于 catalog 重命名：直接读 json 节点 stage 会拿到陈旧值
- **现象**：catalog 重命名/拆分 stage 后，`shop_topology.json` 的节点 stage 属性不自动跟随（2026-11 实测 39/217 节点 stage 陈旧 + 9 个死键）；直接消费 json 节点 stage 做块归属/角色判定会落错块或落空。T2 流量聚合发现后绕行：join 走 catalog（station_id → catalog.stage → stage_order），json 节点 stage 仅作禁用备查
- **方案**：① 凡按 stage 做归属/聚合的逻辑，stage 一律从 `stations_catalog.json` 取（单一事实源），`shop_topology.json` 节点 stage 只当拓扑连接用、不当属性源；② 需要最新 stage 进 json 时显式重跑 `build_shop_topology_graph.py` 重生成（独立动作，不在消费脚本里顺手改共享资产）；③ 新消费 shop_topology.json 的脚本先跑一次 stage 陈旧度自检（节点 stage ∈ catalog 现存 stage 集合的比例）
- **出处**：工艺区地图 T2 流量聚合（qoder 立项复审 F1 发现，T2 join 绕行）· 2026-11-16

### P41 渲染函数不自含字体 rcParams：产出随「谁先跑」漂移（53KB / 1px），独立复检图 ≠ 交付图
- **现象**：`render_map_tracks`(v2) 不在函数内设字体，依赖 `render_map`(v1) 先行设置全局 `plt.rcParams["font.sans-serif"]=["Microsoft YaHei",...]`。main() 顺序跑 v1→v2 得 Microsoft YaHei 渲染（交付 PNG 1,151,027 字节 / 4670×1992）；绕过 v1 独立渲染 v2 回退 env 默认 SimHei，字形宽度不同 → PNG 1,097,650 字节 / 4670×1993（差 53KB、紧 bbox 高差 1px）。据此做的 bbox 重叠扫描扫的不是交付那张图——自查"全零重叠"与交付件实际内容脱钩
- **方案**：① 渲染函数自含全部全局状态（字体 rcParams 在函数内显式设），产出不得依赖调用顺序；② 任何"对交付产物做全量几何复检"的脚本，必须复刻 main() 的真实调用序并在扫描前把复检渲染的 md5 与交付文件 md5 对钉（不等 = 扫的是另一张图）；③ 发现两渲染 md5 不同先查副作用（deepcopy diff placed/traf 为 0 → 定性为 matplotlib 全局状态而非数据变异）
- **出处**：工艺区地图 v2 交付（2026-11-17 用户目检驱动交付，先 render_map 后 render_map_tracks 顺序对钉）

### P42 .env 空值+行内注释行：值变成注释文本（python-dotenv 1.2.3；`KEY=  # 注释` → 值 = `'# 注释…'`）
- **现象**：`.env` 里空值 key 带行内注释（如 `DSS_BYPASS_DWELL_MAX=  # …`）时 `dotenv_values`/`load_dotenv` 把注释文本当值返回（值以 `#` 开头）；非空值行 `KEY=22  # …` 正常剥离
- **根因**：python-dotenv 1.2.3 `_equal_sign=(=[^\S\r\n]*)` 把 `=` 后空白吞掉 → `#` 前无空白，`parse_unquoted_value` 的 `\s+#.*` 剥离失效（仅空值行中招）
- **方案**：空值 key 一律显式 `KEY=""  # 注释`（带引号空串不受此 bug 影响、注释被 `_comment` 剥离）；`spike_w6/line_mode_config._clean` 已有 `split('#',1)[0].strip()` 兜底（W6 期所写、docstring 注明本坑）；其他消费者勿依赖空值行行内注释
- **出处**：2026-11-26 .env→.env.example 同步全量核验（唯一命中 key = `DSS_BYPASS_DWELL_MAX`；两文件该行已改显式 `""`，W6 `load_mode_config` 端到端复验 OK）
