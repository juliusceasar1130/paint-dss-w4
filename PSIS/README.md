# PSIS 油漆车间智能排产系统

PSIS 在当前仓库的 `PSIS/` 下作为独立安装的 Python 子项目开发。开发起点是按缓存区读取 PG 里的在制车身，后续再接工艺拓扑、面漆排产和仿真。

## 目录

| 路径 | 用途 |
|:--|:--|
| `pyproject.toml` | Python 包构建、版本和依赖声明 |
| `src/psis/` | 可安装的业务代码 |
| [`docs/`](docs/README.md) | 基础文档、专项设计、模板与核对记录，含文档索引和版本管理方案 |
| `data/` | 当前填写的采集表、滚床配置与数据说明，遵循仓库的 `data/` 忽略规则 |
| `tests/` | 随功能建立，保存可脱离生产 PG 运行的测试和小型脱敏样例 |
| `outputs/` | 首次运行时创建，保存本机生成的 CSV，目录已加入 Git 忽略规则 |

采用与已有开发环境一致的 Python 3.13。进入 `PSIS/` 后可执行 `python -m pip install -e .`，用可编辑安装开发。本子项目的运行依赖在实际使用时声明在 `pyproject.toml`，PG 连接信息通过运行环境提供。

## 首个功能

首版提供一个按区域查询的命令行入口。程序从配置的 `process_area` 选出滚床，按 `(plc, tag)` 只读查询 PG，再生成区域汇总和车身明细 CSV。代码随实现放入 `src/psis/`，数据库读取与汇总统计可独立验证。排产模块后续将消费在制快照、已确认的容量与放行规则。

### 用法（首版）

```bash
# 开发环境（paint-dss conda 环境，Python 3.13；psycopg2 驱动由环境提供）
conda run --no-capture-output -n paint-dss python -m psis.cache_query L2面漆储存线

# editable 安装（python -m pip install -e .）后也可用控制台脚本：
#   psis-cache-query L2面漆储存线 [--config PATH] [--out DIR]
```

- **输入**：一个完整 `process_area` 标签（原样精确匹配、保留空格；区域见[标签清单](docs/PSIS_缓存区process_area标签清单.md)）。
- 默认路径改为每次一个 `outputs/<快照>/`，CLI 成功时会打印发布路径。传 `--out DIR` 可指定本次快照的新目录，路径已存在时命令报错。每份快照一次发布 `area_summary.csv`（区域汇总一行）与 `vehicle_details.csv`（逐车明细，按 `(plc, tag)` 排序）。两表都用带表头的 UTF-8 CSV，时间为北京时间 ISO 8601（+08:00）。零车身也会发布汇总行和带表头的空明细。
- 成功返回 0。配置、PG 查询或文件发布失败返回 1，原因写入 stderr，目标路径只会出现完整快照。
- **计数不变式**（核验用）：`configured = read + missing + ambiguous`；`read = positions_without_body_id + 明细行数`。
- PG 设置按 `DSS_DB_HOST`、`DSS_DB_PORT`、`DSS_DB_NAME`、`DSS_DB_USER`、`DSS_DB_PASSWORD` 读取，优先使用进程环境变量，其次使用仓库根目录 `.env`，最后使用本机开发库 `analytics_db` 的缺省设置。源码树或 editable 安装可自动定位根目录 `.env`。wheel 安装可用进程环境变量，并显式传入 `--config` 和 `--out`。密码未设或为空时由 libpq 处理，例如读取 `.pgpass`。数据库查询使用只读会话。
- 在 `PSIS/` 下运行 `python -m pytest` 执行离线测试。真库冒烟须显式运行 `conda run --no-capture-output -n paint-dss python -m pytest --live-pg tests/test_cache_query_live.py`，沿用 CLI 的连接配置。实际连接失败或本机设备配置缺失时跳过。
- **模块与口径**：`src/psis/cache_query/` 六模块（model 数据契约 / config / pg / aggregate 纯函数 / csv_out / cli 薄接线）；复用入口 = 各子模块，聚合层纯函数、快照字段名对齐 CSV 列（P2 WIP 输入雏形）。执行 spec 与验收 = BM 任务卡 `psis: 实现缓存区在制车身查询首版`；口径原件 = [首版输出规范](docs/PSIS_缓存区在制车身查询_首版输出规范.md)。

- [缓存区在制车身查询首版输出规范](docs/PSIS_缓存区在制车身查询_首版输出规范.md)
- [缓存区标签清单](docs/PSIS_缓存区process_area标签清单.md)
- [缓存专项开展方案](docs/PSIS_缓存专项开展方案与输入清单.md)

## 工艺模型数据基础

在 `PSIS/` 下执行 `python -m pip install -e ".[topology]"`，安装工艺建模所需的 Pydantic 和 NetworkX。缓存查询使用 `python -m pip install -e .` 即可。

`psis.topology` 使用脱敏设备配置或本机只读设备配置，提供精确标签索引、设备映射、模型校验、物理图和基准许可图。草稿、备份和冻结发布共用版本化 JSON，包内附带 `process_model.schema.json`。工作模型目录由调用方指定，本机数据可放在 `PSIS/data/topology/`。

按 E1 详细规格第 8 节准备 `demo` 草稿和设备配置后，可以按模型 ID 查询物理邻接关系。

```python
from psis.topology import ModelStore, build_graph

store = ModelStore("data/topology", "data/demo-devices.json")
draft = store.open_draft("demo")
physical = build_graph(draft.working_copy, "physical")
neighbors = physical.adjacent("b", "out")
```

保存时把 `draft.revision` 和 `draft.device_sha256` 分别传给 `expected_revision` 和 `expected_device_sha256`。对已发布的版本使用 `store.load_release(model_id, revision)`，再按用途选择 `physical` 或 `permitted` 图。

离线验收使用 `conda run --no-capture-output -n paint-dss python -m pytest -q`。如果 Windows 上已有的 pytest 临时目录无法写入，在命令末尾加 `-p no:cacheprovider --basetemp=outputs/e1-test`。字段、示例和预期结果见 [E1 详细规格](docs/tool/PSIS_Process_Model_Editor_E1_Spec.md)。

## 本机工艺模型编辑器

在 `PSIS/ui/topology_editor/` 中执行 `npm ci` 和 `npm run build`。返回 `PSIS/` 后安装编辑器依赖并启动。

```powershell
python -m pip install -e ".[editor]"
python -m psis.topology_editor --model-root data/topology --device-config data/deviceConfig.json
```

打开 `http://127.0.0.1:8765`。端口可用 `--port` 改选。启动者指定模型目录与只读设备配置，页面在同一地址加载静态资源和 API。前端构建产物就绪后，运行只需要 Python 和相应依赖，可离线使用。构建 wheel 前也先执行前端构建，让包包含静态资源。

试编辑时，可将 [脱敏面漆草稿](tests/fixtures/topology/topcoat_draft.json) 复制到临时模型根下的 `topcoat-demo/draft.json`。在该目录用 `Set-Content -LiteralPath revision.counter -Value 4 -Encoding ascii -NoNewline` 写入样例修订号。启动参数指向这个临时模型根和[脱敏设备配置](tests/fixtures/topology/topcoat_device.json)。面漆样例使用测试工况。

前端验收执行 `npm run typecheck`、`npm run test` 和 `npm run build`。安装 `editor` 依赖后，从 `PSIS/` 运行 `python ui/topology_editor/check_contract.py`，核对 TypeScript 类型与 E1 Schema、OpenAPI 一致。Python 验收沿用本项目 pytest 入口。接口和浏览器用例见 [E2 详细规格](docs/tool/PSIS_Process_Model_Editor_E2_Spec.md)。

## Python 工程参考

- [PyPA 的 src 布局说明](https://packaging.python.org/en/latest/discussions/src-layout-vs-flat-layout/)
- [PyPA 的 pyproject.toml 指南](https://packaging.python.org/en/latest/guides/writing-pyproject-toml/)
