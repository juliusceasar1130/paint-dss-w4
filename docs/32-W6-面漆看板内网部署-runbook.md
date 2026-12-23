# W6 面漆看板内网部署 runbook

适用于三线实时监控、班次汇总和计算规则页。执行示例按 Windows 内网主机编写，数据库、账号、访问地址和目录由现场填写。

## 1. 发布包和现场资料

| 提供方 | 上线前备齐 |
| --- | --- |
| 应用交付方 | 同一版本的代码 ZIP、运行环境包或内网依赖源、发布清单及 SHA-256、本手册、[配置模板](../deploy/w6-monitor.env.example)、[W6 功能 spec](31-W6-面漆实时监控与班次汇总-spec.md) |
| 数据库负责人 | PG 主机、端口、库名、登录账号、凭据交接方式、登录账号切换到 `agent_ro` 的权限 |
| 机器人数据负责人 | 上游仓库 `docs/ext_schema_handoff.md`、三线镜像和水位说明、同步任务及联系人。确认 `booth1/2/3` 与 1/2/3 线对应，以及停产无新增时成功水位是否推进 |
| 内网运维 | 主机名、Windows 系统和架构、服务账号、安装/数据/日志/备份位置、看板访问范围、开机守护方式 |
| 面漆班组 | 试运行联系人、正常喷涂和停喷的现场样本、用于核对的日班和中班首末车及异常记录。3 线可用健康无作业样本 |

现场填写：主机 ______　PG 地址/端口/库 ______　看板地址 ______　服务账号 ______　数据目录 ______　应用/数据/班组联系人 ______。密码按现场凭据渠道交接。

**代码资料。** 最小运行代码保留原有目录结构：

- `spike_w6/__init__.py`、`spike_w6/monitor_*.py`、`spike_w6/monitor_static/`。
- `spike_w6/line_mode_config.py`、`spike_w6/line_mode_robot.py`、`spike_w6/line_mode_robot_source.py`。
- `spike_w3/__init__.py`、`spike_w3/common.py`、`spike_w1/common.py`、`spike_w2/shifts.py`。采集器通过这些共享模块连接 PG。
- `environment.yml`、本手册、配置模板和功能 spec。

打包前以 `git status --short` 检查候选版本。当前看板包含工作区中尚未跟踪的文件，直接归档旧提交会漏掉采集器和页面。按文件清单核对 `rules.html`、`rules.js` 等实际收入包中。发布清单记录源提交或文件快照、规则版本、打包日期、平台及依赖版本。用 `Get-FileHash -Algorithm SHA256` 生成并核对交付物校验值。实际 `.env`、开发机 SQLite、原始作业和作息表分别留在各自授权环境。

**环境资料。** 采用仓库 [环境定义](../environment.yml)。现场有 Conda 和可用的内网依赖源时，从发布根目录执行 `conda env create -f environment.yml`。无法访问依赖源时，交付与目标系统和架构一致、已验证可解包的便携环境。按环境包说明完成解包和初始化，再用第 4 节验证解释器及 PG 连接。

## 2. 主机与访问

- 同一主机运行一个采集器和 Web 服务。采集器读 PG 并发布到本机 SQLite，Web 只读同一个 SQLite。首次启动由采集器创建 SQLite。
- 目录示例为 `D:/paint-w6/releases/<发布编号>`、`D:/paint-w6/data`、`D:/paint-w6/logs`、`D:/paint-w6/backups`。数据文件放本机磁盘和版本目录之外。给采集账号数据目录写权限，包含创建 SQLite 事务文件的权限。同步主机时钟，业务时间使用北京时间。
- 放通部署机到 PG 的端口。先在本机用 `127.0.0.1:8066` 验证，工位经获批的内网反向代理访问，或绑定获批的内网地址并在防火墙限制来源。应用无内置登录，访问控制由内网入口负责。
- 实际 `.env` 仅允许部署管理员和服务账号读取。Web 无需访问 PG，独立账号部署时可为其注入同一 SQLite 路径与规则配置。

## 3. 预检 PostgreSQL

从部署机用拟上线的**非超管登录账号**执行以下只读事务。DBA 按现场流程配置数据库连接、角色切换、schema 使用权及两张表的查询权限。

```sql
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL TIME ZONE 'Asia/Shanghai';
SET LOCAL ROLE agent_ro;
SELECT current_database(), session_user, current_user,
       current_setting('TimeZone'), current_setting('transaction_read_only');

SELECT booth_line, fid, fcarvin, fentertime, fouttime, fduration,
       fconsumption, fcartype, fcolortype, code_b_paint_mode, synced_at
FROM ext.paint_robot_production_log
LIMIT 0;

SELECT source_name, watermark_value, updated_at
FROM meta.refresh_watermark
WHERE source_name IN (
    'ext.paint_robot.booth1.last_sync_at',
    'ext.paint_robot.booth2.last_sync_at',
    'ext.paint_robot.booth3.last_sync_at'
)
ORDER BY source_name;
ROLLBACK;
```

预期 `current_user=agent_ro`，时区 `Asia/Shanghai`，事务只读为 `on`，两个查询成功。逐线检查 `watermark_value` 是带时区的成功同步时间，正常同步的线在默认 360 秒内。空值、缺行或过期找数据负责人核对。3 线即使没有新作业，也要有可信水位才能确认当前停喷。

## 4. 首次启动与开机守护

1. 将 [W6 配置模板](../deploy/w6-monitor.env.example) 复制到发布目录根部，命名为 `.env`。填全五个 `DSS_DB_*` 配置和 `DSS_W6_MONITOR_DB_PATH`。核对实际运行账号的同名环境变量，因为它们优先于文件配置。算法参数沿用当前版本默认值，在 `/rules` 核对生效值。
2. 在发布根目录先运行单次采集。退出成功代表 PG 查询和快照发布成功，水位和业务状态还需按第 5 节检查。

```powershell
conda run --no-capture-output -n paint-dss python -u -m spike_w6.monitor_collector --once
if ($LASTEXITCODE -ne 0) { throw "W6 first collection failed" }
```

3. 单次采集退出后，在同一发布根目录的两个 PowerShell 窗口分别启动采集和 Web。

```powershell
conda run --no-capture-output -n paint-dss python -u -m spike_w6.monitor_collector
```

```powershell
conda run --no-capture-output -n paint-dss python -u -m uvicorn spike_w6.monitor_web:create_app --factory --host 127.0.0.1 --port 8066
```

   用便携环境时，用该环境的 `python.exe` 绝对路径替换 `conda run --no-capture-output -n paint-dss python`，保留后续参数。便携解释器连接 PG 如遇 DLL 加载或访问冲突，核对环境初始化和启动 PATH，并在有 Conda 的环境复核。

4. 冒烟通过后，用现场服务管理器或 Windows 任务计划程序登记两个开机任务，例如 `W6.Monitor.Collector`、`W6.Monitor.Web`。任务工作目录填发布根，使用同一版本与共同配置。设置失败重启、长驻、禁止重复实例，分别保留 stdout 和 stderr 并轮转。先结束手工实例，再启动任务。用实际服务账号验证重启、PG 查询及 SQLite 读写。

## 5. 冒烟与现场验收

部署机本地执行，工位用获批的访问地址复核。

```powershell
$w6Base = 'http://127.0.0.1:8066'
$w6Live = Invoke-RestMethod "$w6Base/api/w6/live"
$w6Live | Select-Object collector_status, source_read_ok, as_of, collector_heartbeat_at
$w6Live.lines | Select-Object line, production_status, reason, last_sync_at
Invoke-RestMethod "$w6Base/api/w6/rules" | Select-Object source, rule_version, snapshot_at
Invoke-RestMethod "$w6Base/api/w6/shifts" | Select-Object shift
```

| 核对项 | 通过条件 |
| --- | --- |
| 实时链路 | `collector_status=RUNNING`、`source_read_ok=True`，三线都返回。跨一个采集周期复查时心跳推进 |
| 页面和参数 | `/`、`/shifts`、`/rules` 可访问。正常发布后规则来源为 `collector_snapshot`。默认日班参考 06:00，满足提前开线条件时 05:00；17:00 切中班，次日 04:00 收中班 |
| 喷涂状态 | 用 1、2 线已知喷涂时段核对在产和累计。停喷达到规则条件时当前显示停喷，本班已确认的生产和台数保留。3 线健康且无喷涂时可确认当前停喷 |
| 班末结果 | 核对日班和中班各一班。班末先预览，日班默认观察 90 分钟、中班 30 分钟，覆盖和归属充分后为 `FINAL`。冷启动应跨完整班次验证 |
| 断流与恢复 | 约定演练时段停本机采集器，超过心跳阈值后应显示证据不足。恢复后心跳推进且已有历史可查。单线水位过期时按线定位，缺数区间保留待核 |

验收记录包含采集时间、规则版本、线别、班次、机器人核对区间、首末车及台数、看板结论、现场结论、覆盖和修订、差异原因及处理人。作息表用于人工对照，实际生产以现场确认和机器人作业核对。

## 6. 值守、备份与回退

| 现象 | 排查入口 |
| --- | --- |
| 页面打不开 | 查 Web 进程、监听地址、端口、代理和防火墙。本机可访问而工位不可访问时，检查内网入口 |
| `WAITING` 或 `COLLECTOR_STALE` | 查采集进程、日志和两进程 SQLite 路径。默认超过 180 秒无发布心跳转为证据不足 |
| `ROBOT_READ_ERROR` 或 `source_read_ok=False` | 查连接配置、网络和第 3 节权限查询。采集日志有错误类型或 SQLSTATE |
| `ROBOT_SYNC_STALE` / `ROBOT_SYNC_UNKNOWN` | 查分线水位，交由数据负责人核实上游同步。分别核对机器人有没有作业和镜像有没有成功 |
| 接口 `503` 或日志有 publication failed | 查磁盘空间、SQLite 目录权限、重复采集进程和数据库完整性 |
| 历史 `PENDING` | 查缺数区间、跨班归属和来源水位。上游证明区间完整后按 [覆盖凭证流程](31-W6-面漆实时监控与班次汇总-spec.md#应用历史覆盖凭证) 修复。默认可重算窗口为最近 48 小时内可完整重算的班次 |

- **备份**：用 SQLite backup API 做一致性备份，或在维护窗口停止采集器、确认退出后复制数据库文件。留存发布包、配置版本、日志和数据库备份，凭据单独保存。巡检剩余空间及历史库增长。
- **升级**：保留上一版代码和环境，备份 SQLite，记下规则版本。停止两个任务，切换发布目录，单次采集成功后启动两个任务并重复冒烟。
- **回退**：停止两个任务，保存故障日志及当前 SQLite，切回上一发布版和配置。需要恢复旧存储时用对应的一致性备份。先单次采集再恢复服务。恢复备份会使备份之后的班次记录和修订暂不可见，登记并核对补算范围。

手册按开发工作区和上游 handoff 编写。正式内网账号权限、依赖包在目标机的兼容性及验收结果由部署当天逐项记录。
