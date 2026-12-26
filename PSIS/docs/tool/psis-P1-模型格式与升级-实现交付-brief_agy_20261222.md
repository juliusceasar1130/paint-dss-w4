# PSIS P1 第一批模型格式与升级 实现交付回执

> owner: agy

2026-12-22 · 第一批实施交付、复审整改闭环与全量离线验收回执（供主线程、`psis_reviewer` 及后续批次 agent 独立复验）

- **实施依据**：[第一批详设 V0.2](psis-P1-模型格式与升级-spec_V0.2.md)（§2–§6 实施，§7 B1-01–B1-12 验收；SHA-256 `dbd6d7c8f4a09d6f86cfc473d2376b32aed0868f339762ed036983cf2a52bdf9`）、[P1 升级总体规格 V0.2](psis-P1-spec_V0.2.md)、[第一批详设 V0.2 独立复验](psis-P1-模型格式与升级-复审_codex_20261222.md)、[第一批实现复审（codex）](psis-P1-模型格式与升级-实现-复审_codex_20261222.md)（R01–R10、两项裁决与 4 项补验要求）。
- **本轮整改结论**：已按 codex 复审报告逐项完成 **R01–R10 全部 10 项高优先级缺陷修复**、**裁决 1（旧测试迁移与严格 OpenAPI / 422 先于 409 校验）**、**裁决 2（前端契约/回执故障显式标注，留第二批）**及 **4 项补验**。全量 5 个 PSIS 离线测试文件 **180/180 通过（0 失败、0 警告）**，可复核离线证据包已同步更新。
- **写入边界**：仅写入第一批 PSIS 源码、JSON Schema、离线测试及隔离证据；未改任何规格/复审原件、未改 `PSIS/docs/README.md`（保留用户已有修改）、未改 `PSIS/ui/topology_editor/`（第二批）、未改 Basic Memory、未执行 `git commit` / `push` / 清理、未写实际模型或站点配置、未接 PG。

---

## 1. 工作区、分支、基点 HEAD 与变更文件清单

- **工作区**：`F:/000_dev/Python/workplace/paint-dss-w5-3`
- **分支**：`w5-3`（跟踪 `origin/w5-3`）
- **HEAD 核对说明**：派单时查得 HEAD 为 `f536c3f39c34385ed535eb91fb9ed8d90a73098d`，当前实核 HEAD 为 **`0d38d2f688d967ba984b94531f72ccbfadbc8477`**（`docs(psis): P1 第一批模型格式与升级详设升 V0.2 入库，附 agy/codex 复验报告，文档索引同步`）。`PSIS/docs/tool/psis-P1-模型格式与升级-spec_V0.2.md` SHA-256 保持不变。

### 变更与新增文件清单（本批写入：12 个修改文件 + 12 个新增未跟踪文件；另有用户/复审方既有的 `PSIS/docs/README.md` 与 `psis-P1-模型格式与升级-实现-复审_codex_20261222.md` 未动）

| 状态 | 文件路径 | 对应详设章节 / 复审项 | 说明 |
| --- | --- | --- | --- |
| 新增 | [canonical.py](../../src/psis/topology/canonical.py) | §5、§6 | RFC 8785 风格规范 UTF-8 JSON 编码器与 SHA-256（`-0.0`→`0`、整数化、最短往返 IEEE 754、拒 NaN/Inf/孤立代理项） |
| 新增 | [model_v2.py](../../src/psis/topology/model_v2.py) | §2、§3.5、§4.3、§5、§6 | 2.0 严格 Pydantic Schema（`extra="forbid"`, `strict=True`）、13 类 `ObjectKey` 鉴别联合、`DraftV2`/`ReleaseV2`、`IssueV2`（`related_objects` 去重与 10 键稳定排序）、`BaselineBoundary`、`FreezeV2`、`ReviewResult`、`Upgrade*`、2.0 `content_sha256` |
| 新增 | [process_model_v2.schema.json](../../src/psis/topology/process_model_v2.schema.json) | §2.1–2.2 | 与 `document_schema("2.0")` 同源固化的 2.0 JSON Schema |
| 新增 | [structure_v2.py](../../src/psis/topology/structure_v2.py) | §2.2、§3.1、§3.4、R03/R04 | 2.0 对象索引（含 `ra_by_target`/`resources_by_target` 反向查找表）、唯一性、外键、PVC+`dry` 约束、规则/覆盖域/计量与双向引用双侧报错、适用性 `step_codes` 范围匹配 |
| 新增 | [boundary_v2.py](../../src/psis/topology/boundary_v2.py) | §2.2、§4.3、§5、R01/R02 | 捕获并比较全部 8 类 §4.3 基准边界（`route`/`stopped_spray`/`pvc_oven_mode`/`capability`/`role`/`resource`/`rule`/`rule_applicability`）；按修订合并且无新增边界时保原 `source_revision`；按用途精确前向∩后向走廊可达判定（移除 32 条静默上限，覆盖沿用旧 ID 拆边，无法穷举时保守报 `REVIEW_REQUIRED`）；同源平行通道取证区分度检查；新工况出路硬依赖与核销凭据写入 |
| 新增 | [validation_v2.py](../../src/psis/topology/validation_v2.py) | §2.2、§3.1–3.5、§4.2、§5、R02–R05/R10/补验 1–4 | 2.0 静态校验；有效核对缺项并报 `REVIEW_REQUIRED`+细项（补验 1）；免绑定 `delivery_point` 须兼具正式下线站点/事件与交付业务角色，排除出环/下线延续/总装交接（R10）；从依据侧发现 `node`/`baseline_role` 关联规则与资源并在旧通用投影中排除受限边（R04）；共用的工段/区间/工序与适用性匹配检查（R03）；D 态按节点统一校验 `existing_stock_evidence`、实物暂存强制核物理适配（R05）；只漏选已核上游用途报 `SCOPE_OPEN`（补验 2）；清单硬删已引用代码保留旧值并报 `SOURCE_CODE_MISSING`（补验 4）；四类 `PermitView` 与独立重放及 2.0→1.0 转换 |
| 新增 | [review_v2.py](../../src/psis/topology/review_v2.py) | §3.1、§4.1–4.2、§5、R02/R03/R05/R06/R07 | 2.0 可信业务差异与前后双图多跳退核；撤回上游生产用途/中间输送能力沿生产关系传播退核并剪除失依下游及孤立中间段、保全独立线与暂存并附 `dependency_demoted` 见证（R06）；新增草稿关系不误退核既有独立线；确认先决共享 R02 平行通道、R03 供喷工序与非空能力、R05 实物暂存适配；不可比/坏历史时 `permit_before` 置空（R07） |
| 新增 | [upgrade.py](../../src/psis/topology/upgrade.py) | §6、R08 | 1.0→2.0 显式隔离升级；最终提交前复核源原字节、源底图（`REVISION_CONFLICT`）与实时设备配置全态含 `None→有` 变更（`CONFIG_CHANGED`）；幂等重试核验目标不可比账本与现配可比性，目标不可信时回 `current_revision=None`+`TARGET_DRAFT_INVALID`（R08） |
| 修改 | [model.py](../../src/psis/topology/model.py) | §2.1、§3.5、§5 | 严格版本分派、`document_schema("1.0"|"2.0")`、`encode_document`、2.0 诊断排序消歧 |
| 修改 | [validation.py](../../src/psis/topology/validation.py) | §2.1、§5 | 2.0 分派至 `validate_model_v2`；1.0 `ModelValidation` 增 `read_only=True` |
| 修改 | [graph.py](../../src/psis/topology/graph.py) | §3.2、§5 | `build_graph` 支持 2.0 五视图（`physical`/`permitted`/`production`/`storage`/`transit`）并附 `decisions`/`storage_exits` |
| 修改 | [storage.py](../../src/psis/topology/storage.py) | §2.1、§4.3、§5、§6、R07/裁决 1 | 1.0 写入口只读 `MODEL_READ_ONLY`（且先验 `confirm`/`confirm_keys` 结构报 `FORMAT_INVALID`）；`open_draft` 始终校验历史/计数器且复用已读草稿不二次读盘，坏/倒退计数器清空许可（R07）；不可比 `_rebuild` 合并 `previous.json`/已验发行较新边界、无法证明时标 `verification=review_required`，恢复不把 `review_required` 备份升格为 `verified`（R07） |
| 修改 | [\_\_init\_\_.py](../../src/psis/topology/__init__.py)、[pyproject.toml](../../pyproject.toml) | §2.1、§5 | 导出 2.0 公开 API；打包 `process_model_v2.schema.json` |
| 修改 | [errors.py](../../src/psis/topology_editor/errors.py)、[contracts.py](../../src/psis/topology_editor/contracts.py)、[service.py](../../src/psis/topology_editor/service.py)、[app.py](../../src/psis/topology_editor/app.py) | §2.1、§3.5、§5、§6、R09/裁决 1 | `POST /api/backgrounds` 对 1.0 返回 `409 MODEL_READ_ONLY` 且零写入（R09）；`EditModel`/`SaveModel` 严格类型化 `ObjectKey`/`Confirm`/`DraftV2 \| Draft` 并输出强类型 OpenAPI；显式空跨版本确认键（`confirm_keys: null` / `confirm: null`）与非法旧确认优先返回 `422 FORMAT_INVALID`（裁决 1） |
| 修改 | [test_topology.py](../../tests/test_topology.py)、[test_topology_editor.py](../../tests/test_topology_editor.py) | §7、裁决 1 | 保留全部 1.0 读取/解析/校验/原规则重放/字节保护并改断言 1.0 写只读；将保存、并发、确认、设备漂移、恢复、不可比账本、底图与发布回归迁至 2.0 夹具；`test_U01` 核对 13 条路由与强类型 OpenAPI，增 `test_U01_v1_readonly_http_and_release_replay` |
| 新增 | [topology_v2_helpers.py](../../tests/topology_v2_helpers.py)、[test_topology_v2.py](../../tests/test_topology_v2.py)、[test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) | §5、§7、R01–R10、补验 1–4 | 离线 2.0 合成构建器（含 `demo_v2_dict`/`topcoat_v2_dict`）、B1-01–B1-12 + HTTP 端到端（14 项）与 R01–R10 + 裁决 1 + 4 项补验专项回归（24 项） |
| 新增 | [psis-P1-模型格式与升级-实现交付-brief_agy_20261222.md](psis-P1-模型格式与升级-实现交付-brief_agy_20261222.md) | 交付回执 | 本交付与整改复验回执 |

---

## 2. 复审整改对照表（R01–R10、裁决 1–2 与 4 项补验）

| 复审项 | 整改要点与代码位置 | 回归测试文件与用例名 | 结果 |
| --- | --- | --- | --- |
| R01 | [boundary_v2.py:127-380](../../src/psis/topology/boundary_v2.py#L127-L380) 与 [boundary_v2.py:923-1615](../../src/psis/topology/boundary_v2.py#L923-L1615) 捕获并比较全部 8 类边界（含已核能力 `step_codes` 扩大、角色、资源目标/计量/位池、规则与适用性放宽/删除）；新工况重核发布才发核销凭据 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R01_same_context_upper_bounds_for_all_boundary_kinds` | PASS |
| R02 | [boundary_v2.py:419-610](../../src/psis/topology/boundary_v2.py#L419-L610) 与 [boundary_v2.py:1006-1343](../../src/psis/topology/boundary_v2.py#L1006-L1343) 保留缩短/拆边沿用的旧边 ID 入走廊追踪；按用途 $O(V+E)$ 前向∩后向走廊可达检查并取消 32 条路径截断（预算耗尽保守报 `REVIEW_REQUIRED`）；[validation_v2.py](../../src/psis/topology/validation_v2.py) 与 [review_v2.py](../../src/psis/topology/review_v2.py) 共用 `parallel_channel_evidence_issues` 拒收同 ID/重叠站序/无区分同证平行边 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R02_split_reusing_old_id_and_paths_beyond_32_are_caught`、`test_R02_parallel_edges_need_distinct_physical_channel_evidence` | PASS |
| R03 | [structure_v2.py](../../src/psis/topology/structure_v2.py)、[validation_v2.py](../../src/psis/topology/validation_v2.py) 与 [review_v2.py](../../src/psis/topology/review_v2.py) 共用 `capability_matches_production_section` 与按工段/区间/作业/工序严格过滤的 `_effective_ra_condition_keys`；纯确认拒收无能力引用的生产允许子项及工序不匹配项 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R03_section_steps_capability_and_applicability_must_match` | PASS |
| R04 | [structure_v2.py](../../src/psis/topology/structure_v2.py) 增 `ra_by_target`/`resources_by_target`；[validation_v2.py](../../src/psis/topology/validation_v2.py) 从关联依据侧发现节点与角色依赖并在旧通用投影 `_is_edge_compatible_for_universal_permitted` 排除受节点/角色/关系资源或限制规则约束的边 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R04_role_interlock_and_node_resource_close_scope_and_projection` | PASS |
| R05 | [validation_v2.py](../../src/psis/topology/validation_v2.py) 按 PVC D 节点统一核验 `capability` 与 `pvc_oven_mode` 双方出路的 `existing_stock_evidence`；`storage_capability_fit_missing` 在确认与发布两端强制校验实物暂存的 `body_type`+`carrier_type` 适配 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R05_d_state_stock_evidence_per_node_and_storage_fit` | PASS |
| R06 | [review_v2.py](../../src/psis/topology/review_v2.py) 沿上游生产用途/能力→下游生产关系传播退核并剪除失依下游及孤立中间生产段，保全独立二线与暂存，在 `review_result.issues` 输出 `dependency_demoted` 见证 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R06_upstream_withdrawal_prunes_downstream_and_keeps_line2`（2 参数） | PASS |
| R07 | [storage.py](../../src/psis/topology/storage.py) `open_draft` 全量校验计数器/历史并复用已读草稿；[review_v2.py](../../src/psis/topology/review_v2.py) 不可比时 `permit_before` 置空；`_rebuild` 合并可信备份/发行较新边界、无法证明置 `review_required`；恢复不把已标 `review_required` 备份升格为 `verified` | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R07_damaged_or_regressed_counter_and_incomparable_open_emit_no_permits`、`test_R07_rebuild_keeps_newer_blocked_limit_from_backup`、`test_R07_recovery_never_upgrades_review_required_backup` | PASS |
| R08 | [upgrade.py](../../src/psis/topology/upgrade.py) 提交前复查源底图（`REVISION_CONFLICT`）与设备摘要全态含 `None→有`（`CONFIG_CHANGED`）；幂等重试在目标锁内调用 `_baseline_issue`，不可比/损坏返回 `current_revision=None`+`TARGET_DRAFT_INVALID` | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R08_background_change_before_commit_is_rejected`、`test_R08_device_appearing_before_commit_is_config_changed`、`test_R08_retry_against_incomparable_target_reports_target_invalid` | PASS |
| R09 | [app.py:256-265](../../src/psis/topology_editor/app.py#L256-L265) `POST /api/backgrounds` 检查 `isinstance(draft, Draft)` 并直接返 `409 MODEL_READ_ONLY`、零文件写入 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R09_ruling1_v1_background_upload_and_strict_request_contract`、[test_topology_editor.py](../../tests/test_topology_editor.py) `test_U01_v1_readonly_http_and_release_replay` | PASS |
| R10 | [validation_v2.py](../../src/psis/topology/validation_v2.py) `delivery_point_evidence_valid` 拒绝出环网关（`25IS010/110/210`、`出环`）、`下线延续`、`总装交接` 与裸站号/`RFID`，要求同时具备正式下线交付角色与可定位下线测点/事件 | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R10_delivery_point_evidence_requires_formal_offline_role`（4 参数） | PASS |
| 裁决 1 | [contracts.py](../../src/psis/topology_editor/contracts.py)、[app.py](../../src/psis/topology_editor/app.py)、[service.py](../../src/psis/topology_editor/service.py)、[storage.py](../../src/psis/topology/storage.py) 恢复 `EditModel`/`SaveModel` 严格类型与 OpenAPI、`422 FORMAT_INVALID` 优先于 `409 MODEL_READ_ONLY`；迁移 [test_topology.py](../../tests/test_topology.py)（53/53）与 [test_topology_editor.py](../../tests/test_topology_editor.py)（63/63） | [test_topology.py](../../tests/test_topology.py)（53 项）、[test_topology_editor.py](../../tests/test_topology_editor.py)（63 项）、[test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_R09_ruling1_*` | PASS |
| 裁决 2 | 保持 `PSIS/ui/topology_editor/` 未改，于本回执第 4 节显式列出两处前端接口故障与影响范围，移交第二批 | 实跑 `check_contract.py` 复现并核对 `session.ts#L123,L306` | 已记录 |
| 补验 1–4 | 缺责任人/生效日并报 `REVIEW_REQUIRED`+细项；只漏选已核上游用途报 `SCOPE_OPEN`；PVC D 正式发布+无现配独立重放；清单硬删已引用代码保旧值并报 `SOURCE_CODE_MISSING`（且维持 §2.2 覆盖域精确版本一致性） | [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py) `test_S1_*`、`test_S2_*`、`test_S3_*`、`test_S4_*` | PASS |

---

## 3. B1-01 至 B1-12 逐项对照表

主验收用例位于 [test_topology_v2.py](../../tests/test_topology_v2.py)（14 项），对应增强与复审补验用例位于 [test_topology_v2_remediation.py](../../tests/test_topology_v2_remediation.py)（24 项）。

| 编号 | 测试用例名 | 实际断言摘要 | 结果 | 尚未覆盖的子场景 |
| --- | --- | --- | --- | --- |
| 规范 JSON | `test_canonical_json_golden_fixture` | 整数/指数/`-0.0`/非 ASCII/Unicode 键编码、NaN/Inf/孤立代理项拒收 | PASS | 无 |
| B1-01 | `test_B1_01_legacy_v1_contract_version_dispatch_and_readonly` + `test_R09_ruling1_*` + `test_U01_v1_readonly_http_and_release_replay` | 1.0 只读打开/图/无现配冻结重放；Python & HTTP 全写入口（含 `POST /api/backgrounds`）报 `MODEL_READ_ONLY` 且源目录字节不变；版本缺失/类型错/非法确认/显式空跨版本确认键优先报 `422 FORMAT_INVALID`，未知版本 `VERSION_UNSUPPORTED`；1.0 冻结件篡改报 `RELEASE_INCONSISTENT` | PASS | 无 |
| B1-02 | `test_B1_02_isolated_upgrade_draft_and_release_differences` | 1.0 草稿（平行边/反向边/四态/停喷/条件清单/模型内底图）、发行（无现配可升）及共用底图根隔离升级；新 ID 修订 1、范围与四许可全空、`pre_start_ids=[]`、`spray_ids` 与喷涂能力双向相等、旧硬限入 `baseline_boundary`、模型内底图独立副本且非硬链、缺底图报 `BACKGROUND_MISSING`；坏源拒升零写入；源目录/设备/共用底图字节全一致 | PASS | 无 |
| B1-03 | `test_B1_03_upgrade_concurrency_retry_and_failures` + `test_R08_*`（3 项） | 并发竞争仅 1 胜；暂存失败无半包且重启同预览重试成功；提交后丢回执幂等返回与移源后重试；目标破坏或记为不可比返回 `current_revision=None`+`TARGET_DRAFT_INVALID`；提交前源/底图变化报 `REVISION_CONFLICT`，设备摘要变更（含 `None→有`）报 `CONFIG_CHANGED`；同 ID/坏摘要 `FORMAT_INVALID`、越界/别名 `PATH_INVALID` | PASS | HTTP 路由层已测通 `200`/`201` 与只读/格式错路径，其余升级错误码 HTTP 状态映射由 [errors.py](../../src/psis/topology_editor/errors.py) 统一映射（存储层全测，逐码 HTTP 负路径待第二批联调补充） |
| B1-04 | `test_B1_04_schema_evidence_dependencies_delivery_and_exit_rules` + `test_R04_*`、`test_R05_*`、`test_R10_*`、`test_S1_*` | 固化 Schema 与 `document_schema("2.0")` 同源一致；结构/反向引用双侧报错/精确版本缺失；缺责任人或生效日并报 `REVIEW_REQUIRED`+细项；依据侧发现节点资源与角色互锁依赖（漏选 `SCOPE_OPEN`）；实物暂存缺适配拒核拒发；两出路独立挂相反规则不互斥；交付点映射/免绑正式下线证据/拒出环与裸 RFID | PASS | 当前 `paint-dss` 环境未装第三方 `jsonschema` 库，Schema 一致性以同源导出 + 严格 Pydantic 解析核验 |
| B1-05 | `test_B1_05_stopped_spray3_storage_only_and_inventory` | 停喷三线受限边仅核准暂存；未选/无配置通过待核、强选未核 `REVIEW_REQUIRED` 四视图全空；生产因停喷 `blocked`；无/反向/断链/不连贯出路均准盘点发布且 `storage_exit_status=review_required` 无 `SCOPE_OPEN`；非空候选 `SCOPE_OPEN` | PASS | 无 |
| B1-06 | `test_B1_06_whole_edge_independent_pending_and_parallel_diagnostics` + `test_R02_parallel_*` | 父边状态覆盖历史允许按优先序归并；独立待核与明禁并存原因；强选停喷未核 `production=allowed` 子项单独仅报 `REVIEW_REQUIRED` 保留停喷见证、四视图全空、物理图可读、无冻结件，叠加独立异线关系并报 `BASELINE_CONFLICT`；平行边同 ID/重叠站序/无区分同证拒核拒发 | PASS | 无 |
| B1-07 | `test_B1_07_start_closure_and_same_line` + `test_R03_*` + `test_S2_*` | 双起点/调序环/`line=None`/停喷末段通过；漏选起点或仅漏选已核上游生产用途报 `SCOPE_OPEN`（非冲突）；工序/适用性不匹配拒核拒发；直连与经 `line=None` 异线报 `BASELINE_CONFLICT` 附有序边见证 | PASS | 无 |
| B1-08 | `test_B1_08_segmented_bypass41_and_full_graph_coverage` | 同线 `same_round` 分段 + 独立线别 Bypass 41 + 本地 PVC 涂胶通过；全图喷涂覆盖、非法增删、停喷越界、Bypass 41 复用主线/缺线别/缺起点、跨工段及经 `line=None` 局部 `same_round` 异线均报 `BASELINE_CONFLICT` 四视图全空 | PASS | 无 |
| B1-09 | `test_B1_09_normal_save_demotion_and_batch_confirm` + `test_R06_*` | 撤回上游节点/起点角色/上游生产用途/中间输送能力沿生产关系多跳退核并剪除下游、保全二线与暂存并附 `dependency_demoted` 见证；改单一用途不退同边他用途；重排顺序零退核；真改清单清范围；仅退范围保已核；纯确认零通过不升修订、部分成功同批闭合、禁同次确认影响项；严格 HTTP 预览与 422 校验 | PASS | 无 |
| B1-10 | `test_B1_10_pvc_cd_and_d3_baseline_boundary` + `test_R01_*`、`test_R02_split_*`、`test_R05_*`、`test_S3_*` | PVC normal/C/D 正反例与 D 态正式冻结无现配重放、按节点统一校验 D 态在位证据（含挂在 `capability` 上）；全部 8 类 §4.3 基准边界同工况扩权拦截与新工况核销；沿用旧 ID 拆边与超过 32 条走廊路径（35 条）准确捕获；独立实体平行通道放行；A→B 扩暂存出路硬依赖、仅核销 `storage` 及发布后布局编辑/恢复继承凭据 | PASS | 无 |
| B1-11 | `test_B1_11_v2_freeze_refresh_replay_and_conversion` + `test_R04_*`、`test_S4_*` | 冻结重放保留外部提示与 `DUPLICATE_SOURCE_ROW`；展示名变更零退核；新版本清单一键不扩旧域、硬删已引用代码保旧值并报 `SOURCE_CODE_MISSING`；摘要及重算摘要后 6 类篡改全报 `RELEASE_INCONSISTENT` 四视图全空；含节点资源/规则的通用边与受限边排除出兼容 `permitted` 视图；2.0→1.0 显式转换与改标签拒收 | PASS | 无 |
| B1-12 | `test_B1_12_device_isolation_recovery_and_concurrency` + `test_R07_*`（3 项） | 不可比基线跨角色互换/空白变更/重启保标记、账本损坏/写入失败 `IO_FAILED` 封闭；坏/倒退计数器 `open_draft` 与不可比打开四视图及回执 `permit_before`/`permit_after` 全空；不可比重建保留备份较新禁行边界；恢复可证明继承 rev 6 限制、不可证明置 `review_required` 且已标 `review_required` 备份永不误升格 `verified`；并发发布仅 1 胜 | PASS | 无 |
| HTTP & 旧回归迁移 | `test_B1_http_v2_upgrade_confirm_publish_and_replay` + `test_topology.py`（53 项）+ `test_topology_editor.py`（63 项） | 本机 FastAPI/Uvicorn 环回全链路 2.0 升级/确认/预检/发布/重放/下载、强类型 OpenAPI 13 路由、1.0 只读与字节不变、全部旧 E1/E3 写/并发/漂移/恢复/账本/底图/发布回归在 2.0 夹具全通 | PASS | 无 |

---

## 4. 实际执行命令、退出码、测试汇总与样例证据位置

所有命令均在目录 `F:/000_dev/Python/workplace/paint-dss-w5-3/PSIS` 下经 `conda run --no-capture-output -n paint-dss` 离线执行（无 PG 连接）：

| 序号 | 执行命令 | 退出码 | 结果汇总 | 备注 |
| --- | --- | --- | --- | --- |
| 1 | `conda run --no-capture-output -n paint-dss python -B -m pytest -v --tb=short -p no:cacheprovider --basetemp=outputs/b1-final-all tests/test_topology_v2.py tests/test_topology_v2_remediation.py tests/test_topology.py tests/test_topology_editor.py tests/test_cache_query_cli.py` | `0` | **180 passed, 0 failed, 0 warnings**（71.60s）：`test_topology_v2.py` 14 + `test_topology_v2_remediation.py` 24 + `test_topology.py` 53 + `test_topology_editor.py` 63 + `test_cache_query_cli.py` 26 | 全量 PSIS 离线测试套件 100% 通过 |
| 2 | `conda run --no-capture-output -n paint-dss python -B ui/topology_editor/check_contract.py` | `1` | 抛出 `ValueError: Unsupported schema: {'oneOf': [...], 'discriminator': ...}` | 裁决 2 确认的第二批前端契约生成器故障（见第 5 节） |
| 3 | 生成离线证据包脚本（`collect_b1_evidence.py`，基于同套 `psis.topology` 与隔离样例运行） | `0` | 产出 5 份可复核 JSON 证据 | 位于本机 gitignored 目录 `PSIS/outputs/b1_evidence/` |

### 可复核样例证据位置（本机 gitignored 产物，位于 `PSIS/outputs/b1_evidence/`）

- **升级前后摘要**（源目录/设备/底图前后 SHA-256 一致性、`binding`/`preview_sha256`、`apply_result`、2.0 初始修订 1 摘要、`baseline_boundary` 捕获项、差异清单与四视图全空）：[01_upgrade_summary.json](../../outputs/b1_evidence/01_upgrade_summary.json)
- **冲突诊断及见证**（停喷三线强选未核 `production=allowed` 单独仅报 `REVIEW_REQUIRED` 保留 `stopped_spray` 见证，以及叠加独立跨线关系并报 `REVIEW_REQUIRED`+`BASELINE_CONFLICT`、四视图全空且物理图边仍可读）：[02_conflict_diagnostics.json](../../outputs/b1_evidence/02_conflict_diagnostics.json)
- **四类许可视图**（同时含 PVC C 已核出路 `confirmed`、停喷三线无出路盘点 `review_required(storage_exit_missing)` 与通用兼容边在 `permitted/production/storage/transit` 四视图中的节点/边、`decisions` 与 `storage_exits`）：[03_four_permit_views.json](../../outputs/b1_evidence/03_four_permit_views.json)
- **恢复前后修订与许可结果**（可证明恢复：rev 5 允许备份 + rev 6 明禁已验发行 → rev 7 `verified`、e1 退核退出许可；不可证明恢复：rev 5 备份 + 未发行 rev 6 坏当前稿 + 计数器 6 → rev 7 `review_required`、范围清空、四视图全空）：[04_recovery_results.json](../../outputs/b1_evidence/04_recovery_results.json)
- **复审整改专项证据**（R01 主色能力加黑顶同工况拒扩与新工况核销凭据、R02 沿用旧 ID 拆边 `["e_blk", "e2"]` 见证与四视图全空、R06 撤回上游生产用途附 `dependency_demoted` 见证并保全二线与暂存）：[05_remediation_r01_r10.json](../../outputs/b1_evidence/05_remediation_r01_r10.json)

---

## 5. 跨批次接口故障说明（裁决 2）与剩余观察项

### 裁决 2 显式声明：第二批接通前的两处前端接口不兼容（本批按范围未改动 `PSIS/ui/topology_editor/`）

第一批交付的是 2.0 后端数据模型、静态保护与本机 HTTP 契约。**在第二批完成前端联调前，现有 1.0 浏览器界面无法作为 2.0 工具的验收入口**，存在以下两处已复现接口故障：

1. **前端 TypeScript 契约生成器不支持 2.0 鉴别联合**
   - **代码位置**：[check_contract.py:43-62](../../ui/topology_editor/check_contract.py#L43-L62)
   - **复现步骤**：在 `PSIS/` 下运行 `conda run --no-capture-output -n paint-dss python -B ui/topology_editor/check_contract.py`（退出码 `1`）。
   - **现象与影响**：后端 2.0 OpenAPI（[contracts.py](../../src/psis/topology_editor/contracts.py)）对 `ObjectKey`、`StorageExitEntryKey`、`BoundaryLimit` 等输出 Pydantic 鉴别联合（`oneOf` + `discriminator`），而现有生成器仅处理 `anyOf`，抛出 `ValueError: Unsupported schema: {'oneOf': [...], 'discriminator': ...}`。
2. **现有前端创建与打开回执校验仅接受 1.0，与后端默认创建 2.0 冲突**
   - **代码位置**：[contracts.py:48](../../src/psis/topology_editor/contracts.py#L48)（`CreateModel.schema_version` 默认 `"2.0"`）、[session.ts:123](../../ui/topology_editor/src/session.ts#L123)（`validGraph` 写死 `draft.schema_version === '1.0'`）、[session.ts:306-308](../../ui/topology_editor/src/session.ts#L306-L308)（`api.create(create)` 后调用 `validDraftReceipt`）。
   - **影响**：从现有界面新建模型时，后端会成功落盘 2.0 草稿并返回 `201`，而界面随即因 `schema_version !== '1.0'` 抛出 `ApiError(502, [])` 拒绝接收，形成「后台已创建、界面拒收且无法重开」的状态。
- **后续归属**：扩展 `check_contract.py` 支持 `oneOf`/`discriminator`、重生成 `contracts.generated.ts`、适配前端 2.0 创建/重开/只读 1.0 提示与升级交互，均作为第二批交付及工具发布前的必过验收项。

### 剩余环境/范围说明（均已如实标注，无规格冲突待裁决）

1. **第三方 `jsonschema` 包**：当前 `paint-dss` 环境未安装 `jsonschema`，B1-04 通过校验固化的 `process_model_v2.schema.json == document_schema("2.0")` 与同源 Pydantic 严格解析器验证正负用例。
2. **HTTP 升级异常逐码测试**：`B1-03` 与 `R08` 全部异常码（`TARGET_EXISTS`/`REVISION_CONFLICT`/`CONFIG_CHANGED`/`FORMAT_INVALID`/`PATH_INVALID`/`IO_FAILED`/`TARGET_DRAFT_INVALID`）已在 `ModelStore` 层全量实测，HTTP 层已测通 `200`/`201` 正常路径与 `409 MODEL_READ_ONLY` / `422 FORMAT_INVALID`，其余 HTTP 状态映射由 [errors.py](../../src/psis/topology_editor/errors.py) 统一处理，可在第二批前端联调时补齐逐码 HTTP 负向断言。
