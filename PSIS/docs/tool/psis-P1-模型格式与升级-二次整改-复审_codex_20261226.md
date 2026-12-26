# PSIS P1 第一批模型格式与升级二次整改独立复审

> owner: codex

2026-12-26 · 工作分支 `w5-3` · HEAD `222f926` · 未提交实现。

## 1. 复审结论与边界

本轮 [整改复验](psis-P1-模型格式与升级-整改-复审_codex_20261226.md) 剩余的 R01、R07、R10，以及本轮独立复审新发现的两个子问题，均已整改并通过独立定向复验。依据 [第一批详设 V0.2](psis-P1-模型格式与升级-spec_V0.2.md) §2.2、§4.3、§5、B1-04/10/12 与 [E3 C09](PSIS_Process_Model_Editor_E3_Spec.md)。

本报告记录送审工件及离线证据，不替代 BM 主线/任务卡的正式阶段状态。BM MCP 未暴露，CLI 读取 Startup Router 因用户目录日志写入权限被拒；真实 HTTP 环回连接也因 WinError 10013 被拒。完整验收及阶段关账未完成。未连接真实 PG、未执行现场 A10 或真实模型迁移。

## 2. 整改与独立复验

| 项 | 修正与复验证据 | 结论 |
| --- | --- | --- |
| R01 · §4.3 | [基准边界](../../src/psis/topology/boundary_v2.py) 按原 target 识别同 ID 改挂。旧目标失去限制时报 `BASELINE_CONFLICT`，四许可视图全空；旧目标存在独立等价限制时可正常发行；新工况核销核原 target。 | 通过 |
| R07 · §4.3、§5 | [存储](../../src/psis/topology/storage.py) 分离可信和不可信来源。缺最高修订可信覆盖时清范围、退核、留见证；可信备份保留硬限制；同修订可信发行可覆盖失信草稿，结构重建仍候选；单纯计数器跳号不误阻。 | 通过 |
| R07 · 本轮新增 | 同摘要异索引冻结件首次发现时持久化原字节标记；配置字节变化不解除，已标记直读拒绝 `BASELINE_MISSING`。独立合成 rev4 失信件、rev3 可信稿复证跨现配变化仍 `review_required/source_revision=3`。冻结后增量再证 marked rev3 自报 source_revision=999 不污染可信 rev2；待登记标记对应发行件直读拒绝，其他发行件在登记不安全时拒 `IO_FAILED`。 | 通过 |
| R10 · §2.2、E3 C09 | [静态校验](../../src/psis/topology/validation_v2.py) 将可定位的正式下线站点或事件与交付业务角色分别判定；泛称、出环、下线延续、明确否定及虚假事件标识均不授许可，正式站与角色正例通过。自由文本判定采用保守规则，不代表现场身份已核。 | 通过 |

新增覆盖见 [整改回归测试](../../tests/test_topology_v2_remediation.py)。独立审核角色只读，被审文件及 BM 未由审核者写入；开发角色只修改下列四文件。主线程对账发现送审后 storage 文件发生两处加固，已冻结源文件并重新独立复验；结论仅对应下列指纹。

## 3. 最终送审工件 SHA-256

| 文件 | SHA-256 |
| --- | --- |
| `src/psis/topology/boundary_v2.py` | `2B8EBE54FC25EB39A431A125A5F5E363665863369086E93C8A8567701106A14B` |
| `src/psis/topology/storage.py` | `D0277611947533A8A2BD7A809152411E0FC89F3F7AC0F6A1A424959A8FD52C95` |
| `src/psis/topology/validation_v2.py` | `72C89328B24B284FB2C42945BB8F6C99A3C319B9042113D27F73A8128BE8B3BD` |
| `tests/test_topology_v2_remediation.py` | `75A93098DF6D15C257D11599456E2B4D8DDB9809AACE30884B409FE850FBEA2E` |

## 4. 离线测试记录

环境：`paint-dss` conda；隔离临时目录；无真实生产数据。

| 执行方／范围 | 结果 |
| --- | --- |
| 开发 · 冻结后 `test_topology_v2_remediation.py -k 'R01 or R07 or R10'` | 32 passed、16 deselected，6.86s，退出 0 |
| 开发 · `test_topology.py`、`test_topology_v2.py`、`test_topology_v2_remediation.py` 非 HTTP 回归 | 111 passed、4 deselected，37.15s，退出 0；该轮后仅有 storage 的两处加固，冻结后重新执行定向回归 |
| Codex 独立审核 · 定向 R01/R07/R10（上次 storage 指纹） | 32 passed、16 deselected，7.06s，退出 0 |
| Codex 独立审核 · 最终 storage 增量 R07 | 11 passed、37 deselected，5.82s，退出 0；另独立合成两个失信来源及待登记标记的失败闭合案例均通过 |
| 主线程 · `test_cache_query_cli.py` | 26 passed，0.64s，退出 0 |

第一次两组 v2/remediation 原有回归 34 passed、4 failed：失败均在 HTTP fixture `uvicorn server.started=False`，未进入业务断言。栈显示 Windows ProactorEventLoop 初始化时 socketpair 的 `accept` 阻塞。主线程独立最小 socket 探测证明 bind/listen 成功而 connect 报 `PermissionError: [WinError 10013]`。没有绕过权限、修改 HTTP 测试或将其记为通过。`test_topology_editor.py` 的完整回归未重跑；各行存在测试重叠，不合计为独立通过数。

独立定向命令（`<TEMP>` 每次独立）：

```powershell
conda run --no-capture-output -n paint-dss python -B -m pytest -q -p no:cacheprovider --basetemp=<TEMP> PSIS/tests/test_topology_v2_remediation.py -k 'R01 or R07 or R10'
```

## 5. 后续验收条件

- 在允许本机环回的环境复跑五组完整离线回归及最终冻结版本，保留退出码与完整输出。
- 恢复 BM MCP/CLI 后按 Startup Router 对照 PSIS 方案主线和原任务卡，登记本报告与验收结果；未确认前不关账。
- 第二批仍须接通前端契约生成、2.0 创建/重开、核对及发布交互；第三至五批按[总体 SPEC V0.2](psis-P1-spec_V0.2.md) 后续范围推进。现场测点认证、真实模型及 A10 不在本次离线整改范围。

未执行 Git commit、未更改业务口径、未修改旧复审原件。工作区已有其他 PSIS 及 DSS 未提交改动，应由用户核对后自行提交。

### 补验：冻结版本非 HTTP 完整回归

主线程核对四个文件 SHA-256 与 §3 完全一致后，使用独立临时目录复跑 `test_topology.py`、`test_topology_v2.py`、`test_topology_v2_remediation.py`、`test_cache_query_cli.py`，仅排除 `B1_01_legacy_v1_contract_version_dispatch_and_readonly`、`B1_09_normal_save_demotion_and_batch_confirm`、`B1_http_v2_upgrade_confirm_publish_and_replay`、`R09_ruling1_v1_background_upload_and_strict_request_contract` 四个环回 HTTP 用例。结果：**137 passed、4 deselected，31.25s，退出 0**。另对 `test_topology_editor.py` 执行 `--collect-only`，确认 63 个用例均依赖真实环回服务。五组共 204 项，尚需在允许环回的环境执行完整回归（67 项未在本补验执行）。这次补验未修改源代码或测试，不替代 HTTP 验收和 BM 登记。
