# W5 预测与看板内网重部署

面向 Windows AMD64 内网主机。预测代码采用 `w5-3@8880b8b`，看板为 `0.1.0`。从干净目录重装程序，同时检查内网库内现有学表能否复用。预测负责写快照和日志，看板用独立进程只读这批快照。

## 1. 出发前备齐

| 资料 | 用途 |
| --- | --- |
| `w5-code-8880b8b.zip`、`paint-dss-win-amd64-env.tar.gz`、`paint_dss_w5_dashboard-0.1.0-py3-none-any.whl` | 预测代码、含看板依赖的便携 Python 3.13、看板安装包 |
| `w5-redeploy-dashboard.example.json`、`start_w5_dashboard.ps1`、`check_w5_redeploy.py`、本手册、`SHA256SUMS.txt` | 实时看板配置、启动入口、计划与连库预检、校验清单 |
| 内网 PostgreSQL 主机、端口、库名、应用账号和凭据 | 在目标机现场填写。应用权限需包含读取 ODS、读取现有学表及写入本应用使用的 `dss` 对象 |
| 车间确认的 KW50 CSV（若运行超过 12-13，还需其后各周） | 12 月 4 日属于 KW49，资料包已含截至 KW49 的版本库历史计划（KW36~KW49）；部署前补齐 KW50（12-07 起）。按照 [周计划规范](08-周计划与排班输入数据规范.md) 覆盖实际运行日期 |
| 现场管理员、运行账号、内网访问范围 | 供注册计划任务、设置目录权限和配置内网入口。准备旧任务信息、上一批次运行日志、原配置及学表元数据，用于选择基线或回退 |

建议把资料放到 `D:\w5-package`，新版本放到 `D:\dss-w5-8880b8b`。旧目录和快照留在原位。注册前记录旧 `DSS.*` 任务的动作、账号、触发器和当前状态，必要时导出任务 XML。确认旧守护及其派生的预测进程均已停止。

## 2. 校验并离线安装

以下命令在 Windows PowerShell 中逐段执行。每段检查结果后再进入下一段。SHA-256 校验失败时重新拷贝对应文件。

```powershell
$ErrorActionPreference = 'Stop'
$pkg = 'D:\w5-package'
$root = 'D:\dss-w5-8880b8b'
foreach ($line in Get-Content -LiteralPath "$pkg\SHA256SUMS.txt") {
    $expected, $name = $line -split '  ', 2
    if ((Get-FileHash -LiteralPath (Join-Path $pkg $name) -Algorithm SHA256).Hash -ne $expected) {
        throw "Checksum mismatch: $name"
    }
}
if (Test-Path -LiteralPath $root) { throw "Use a new installation directory: $root" }
New-Item -ItemType Directory -Path $root, "$root\env" | Out-Null
tar.exe -xf "$pkg\w5-code-8880b8b.zip" -C $root
if ($LASTEXITCODE) { throw 'Code extraction failed' }
tar.exe -xf "$pkg\paint-dss-win-amd64-env.tar.gz" -C "$root\env"
if ($LASTEXITCODE) { throw 'Environment extraction failed' }
& "$root\env\Scripts\conda-unpack.exe"
if ($LASTEXITCODE) { throw 'Environment relocation failed' }
$py = "$root\env\python.exe"
& $py -m pip install --no-index "$pkg\paint_dss_w5_dashboard-0.1.0-py3-none-any.whl"
if ($LASTEXITCODE) { throw 'Dashboard installation failed' }
& $py -c 'import psycopg2, fastapi, uvicorn; from w5_dashboard.app import create_app; print("runtime OK")'
if ($LASTEXITCODE) { throw 'Runtime import failed' }
Copy-Item -LiteralPath "$pkg\start_w5_dashboard.ps1" -Destination "$root\deploy\start_w5_dashboard.ps1"
Copy-Item -LiteralPath "$pkg\check_w5_redeploy.py" -Destination "$root\deploy\check_w5_redeploy.py"
Copy-Item -LiteralPath "$pkg\w5-redeploy-dashboard.example.json" -Destination "$root\w5-dashboard.json"
Copy-Item -LiteralPath "$root\.env.example" -Destination "$root\.env"
Set-Location -LiteralPath $root
```

便携环境在最终目录解包并初始化。首次运行连库检查使用与计划任务相同的账号，便于发现凭据、路径和 Windows DLL 加载问题。

## 3. 配置预测并决定学表来源

在目标机编辑新目录的 `.env`，现场填写 `DSS_DB_HOST/PORT/NAME/USER/PASSWORD` 五项。核对运行账号是否有覆盖同名键的进程或用户环境变量。设置 `DSS_PLAN_ANCHOR_ENABLED=1`、`DSS_RUN_TAG=w5-redeploy-20261204`、`DSS_CONSOLE=1`。保留 `DSS_CLOCK_MODE=wall_clock`，以及 `DSS_CDF_HIT_ENABLED`、`DSS_SEG_SURVIVAL_ENABLED`、`DSS_UPSTREAM_SURVIVAL_ENABLED` 为 0。若改批次名，同步修改看板 JSON 内批次 ID、快照和收账路径。章程与取数口径见 [新方法预测引擎手册](25-新方法内网重训与试运行runbook.md)。

先跑 D0 快查（包内 `d0_check.py`，随代码解压在安装根）：`& $py d0_check.py`——DB 连通 + ETL 活性 + dss 表盘点；ETL 时差 <5min 正常，>30min 别开跑、找内网数据负责人。

将正式计划 CSV 放入 `DSS_PLAN_FOLDER` 实际使用的目录，缺省为项目根的 `plan_inbox`（本包已含 KW36~KW49，KW50 到位后放入同目录）。按下面的命令检查整个日期范围的计划和连库情况。日期示例应替换为实际运行范围。只校验计划时附加 `--plan-only`。

```powershell
$env:PYTHONUTF8 = '1'
& $py -u deploy\check_w5_redeploy.py --start 2026-12-04 --end 2026-12-13
if ($LASTEXITCODE) { throw 'Deployment preflight failed' }
```

- **原库学表可复用。** 对照上次部署记录、`dim_learner_meta`、`v2_learner_meta` 和启动完整性检查，确认表存在、内容非空且版本适配。把 `DSS_LEARN_WIN_START/END` 与 `DSS_PROFILE_START/END` 设置为该基线实际对应窗口。关停服务本身不触发重训。
- **基线缺失、版本不明或需要重训。** 先查 ODS 最新时间和历史跨度，按学习协议确认覆盖到所需 16 周。用 `run_mainline_retrain.py --dry-run` 查看将使用的窗口和步骤。确需覆盖学表时，由现场取得明确批准，再使用 `--approved-by` 和 `--reason` 执行。检查版本锁、快照、表行数和学习窗，更新运行配置及学习日志。内网 ODS、DIM、FCT、MART、META 保持只读。恢复学表基线须走版本锁记录和现场批准。[重训步骤](25-新方法内网重训与试运行runbook.md#34-内网重训学表f3f4-治理本次核心) · [重训协议](retrain_protocol.md)

## 4. 手动冒烟，随后注册守护

在生产时段手动启动一次预测，等待完成 bootstrap 并写出快照。停产时可验证程序链路，数据新鲜度和生产预测以实际开班时段为准。

```powershell
& $py -u spike_w3\01_boot_online.py
```

检查周计划已加载、运行批次正确、基线表通过、bootstrap 完成。在生产时段检查新帧的 `pred.shift.plan_source` 为 `plan_anchor` 或 `plan_anchor_gated`，且 `pred.shift.pred_by_vehicle` 有值。检查 `logs\dss_online.log` 有 `[FRAME]`，快照目录持续写入。用 Ctrl+C 退出手动实例后再执行注册，避免两个预测实例同时运行。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -RepoRoot $root -PythonExe $py -TrialMode -DryRun
powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -RepoRoot $root -PythonExe $py -TrialMode
Get-ScheduledTask -TaskName 'DSS.*' | Select-Object TaskName, State
```

第一条只检查任务定义。第二条会更新同名 `DSS.*` 定义并启动守护，因此先核实账号、旧任务备份和试运行模式。确认计划任务指向新目录，再等一帧验证从任务实际启动的进程。

## 5. 启动看板与验收

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File deploy\start_w5_dashboard.ps1
```

另开 PowerShell 验证两页和批次接口。默认监听回环地址。其他车间工位由现场批准的内网反向代理转发。若绑定内网地址，按现场访问范围配置，而后从目标工位验证。

```powershell
$base = 'http://127.0.0.1:8065'
Invoke-WebRequest -UseBasicParsing "$base/" | Select-Object StatusCode
Invoke-WebRequest -UseBasicParsing "$base/accuracy" | Select-Object StatusCode
Invoke-RestMethod "$base/api/v1/runs" | ConvertTo-Json -Depth 5
Invoke-RestMethod "$base/api/v1/overview?run=w5-redeploy-20261204" |
    Select-Object production_date, frame_at, source_at, guard, snapshot_issue
```

| 测试 | 通过条件 |
| --- | --- |
| 持续更新 | 跨两个有效快照，页面时间及数值随批次输出变化，日志与快照时间一致 |
| 双方法 | 当班预测帧显示计划量锚和逐车投影。确认三项实验开关均关闭后，在 JSON 将 `shadow_is_legacy` 设为 `true` 并重启 Web |
| 双锚点 | 班中或历史回看能定位 5h 和 8h。中班 8h 在次日 00:30，仍归属开班生产日 |
| 数据异常 | 有快照但源数据 STALE 时显示冻结。预测停更超过配置阈值时有停更提示 |
| 移植与独立性 | 停 Web 后预测日志和快照继续更新。需要常驻时，以现场账号创建独立的开机任务，例如 `DSS.W5Dashboard`，动作为执行上面的启动命令并附 `-LogToFile`，工作目录为新安装目录，设置失败重启和禁止重复实例 |
| 班后精度 | 收账文件缺失先显示待收账。写入同批次报告后核对 5h 正式结果、8h 观察和配对样本数 |

班后按生产日执行收账。以下例子应在该生产日所有计划班次结束后执行。收账程序由预测环境连接内网数据库，Web 读取结果文件。多日试运行将已收账日期累积传给 `--dates`，保持同一批次报告覆盖范围。

```powershell
$batch = 'w5-redeploy-20261204'
& $py -u spike_w3\04_m5_acceptance.py --snap-dir "./output/snapshots/$batch" --dates '2026-12-04' `
    --out-json "output/$batch-acceptance.json" --out-md "output/$batch-acceptance.md"
```

## 6. 交付记录与回退

记录代码提交、批次、首末帧时刻、运行账号、计划覆盖范围、学表来源和窗口、页面地址及现场核对结果。内网实测前保留上一部署目录和任务备份。

网页问题先停独立 Web 任务，生产预测继续运行。若预测版本需要回退，先停止新守护并确认子进程退出，再恢复旧任务定义和对应配置。若本次已覆盖学表，先由现场按学习版本记录恢复与旧程序匹配的基线并核对指纹，再启动旧任务。最后核对旧快照是否恢复增长。
