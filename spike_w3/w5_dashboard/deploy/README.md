# W5 预测看板部署

看板安装在独立 Python 3.13 环境，读取既有 W5 快照与可选班后收账 JSON。

## 构建和启动

在 `spike_w3/w5_dashboard/` 下构建 wheel。内网部署时，在可用依赖源或相同平台的 wheelhouse 中准备发布环境。

```powershell
python -m pip wheel . --no-deps --wheel-dir ./dist
python -m pip install ./dist/paint_dss_w5_dashboard-0.1.0-py3-none-any.whl
```

复制 [配置样例](w5-dashboard.example.json)，填入实际目录及收账文件路径。JSON 内的相对路径基于配置文件。Windows 绝对路径可用正斜杠。进程环境变量优先于启动目录的 `.env`。两处均为空时，从启动目录读 `w5-dashboard.json`。

```powershell
$env:DSS_W5_DASHBOARD_CONFIG = 'D:/w5-dashboard/w5-dashboard.json'
python -m uvicorn w5_dashboard.app:create_app --factory --host 127.0.0.1 --port 8065
```

浏览器打开 `http://127.0.0.1:8065/`。实时批次设置 `mode: "live"`，页面默认每 30 秒检查新帧。导出数据回看设置 `mode: "archive"`。工位访问由现场内网入口转发，若以子路径挂载，入口使用带末尾斜杠的路径。预测守护进程继续写原快照和日志，看板的标准输出及错误流单独收集。

## 批次与收账来源

- 每批提供一个快照目录和可选的一份 `04_m5_acceptance.py --out-json` 结果。正式报告覆盖同一批次已经收账的日期。跨机器复制报告时，在 `report_snapshot_dirs` 中登记报告 `snap_dirs` 的原始值。
- 缺班末实绩显示「待收账」。若收账范围包含 5h 缺帧班次，报告的可选 `shift_actuals` 可提供同一只读真值查询取得的 `date`、`kind`、`actual`，8h 将单独使用此实绩。每条可带 `published_at`，供已经确认发布时间的实绩参与历史时点的全天推算。
- 核实逐车投影的 seg、upstream、cdf 实验开关全关后，设置 `shadow_is_legacy`，页面显示老方法并计算配对精度。
- 全天推算默认关闭。只有已经校核两班无重复计数的批次，才设置 `additive_actuals_verified`。报告文件的修改时间作为实绩发布时间，使用原始时间戳迁移可保留对应的历史可见性。

发布现场检查两个页面、当前批次的日期范围、次日 00:30 中班锚点、收账报告的批次匹配及停更横幅。
