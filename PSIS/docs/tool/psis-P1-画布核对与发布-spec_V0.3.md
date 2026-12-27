# PSIS P1 第二批画布、核对与确认发布详细 SPEC

> owner: psis_spec_writer

**V0.3 · 详细设计定稿候选 · 2026-12-27**

## 1. 交付范围与接缝

在现有本机编辑器内完成模型格式 2.0 的编辑、核对、选择确认范围、发布与冻结重开，提供模型格式 1.0 的只读查阅及显式升级。复用画布、设备目录、右侧属性面板、单独和批量核对、撤回弹窗、范围选择、发布预检、恢复及冻结查看入口。升级入口放在打开模型与查看冻结版的现有流程内。各流程共用第一批的 Python 校验、退核、版本分派和冻结重放。

| 边界 | 第二批交付 | 对接依据 |
| --- | --- | --- |
| 第一批 | 消费原 1.0 和 2.0 严格模型、对象键、核对回执、基准边界、许可、出路和升级契约。现有写路由沿用 §2.2，展示契约的补齐与对齐项见 §8.2 | [第一批详设 V0.3](psis-P1-模型格式与升级-spec_V0.3.md) §2–6 |
| 第三批 | 模型与对象面板可查已有规则、适用性、清单、资源及精确版本引用，可定位、显式核对和选择已有对象。第二批单独／批量核对仅开放既有第三批对象的通用核对元数据 `owner/effective_from/context/evidence`。业务内容、身份与版本只读，具体写边界见 §2.1。PG／文件刷新、手工清单、规则与共享资源编辑及专项影响预览在第三批交付 | [P1 总体 SPEC V0.2](psis-P1-spec_V0.2.md) §2、§4 |
| 第四、五批 | 交付可重放的静态许可和出路约束。单车准入、实际移出或重入、时窗、开停及容量由下游判断。综合验证、正式现场建模、实车与 A10 证据按总体规格推进 | [P1 总体 SPEC V0.2](psis-P1-spec_V0.2.md) §4–6 |

离线闭环用第一批契约生成最小夹具。预置已核规则、适用性、清单与共享资源，以及合法的双向引用、设备键、工段、区间和角色。另存保持已核范围的独立静态反例。验收用合成工况、样例证据和隔离模型根。[第一批样例构造器](../../tests/topology_v2_helpers.py) · [第一批验收](../../tests/test_topology_v2.py)

## 2. 双版本契约与会话

### 2.1 类型、身份与保真

- `api_version=1` 是 HTTP 外壳版本。先按草稿或冻结文档的 `schema_version` 分派 `Draft | DraftV2`、`Release | ReleaseV2`，再核 `document_type`、请求模型 ID 和修订。无版本、版本类型错误及混入异版字段按 `FORMAT_INVALID`，未知版本字符串按 `VERSION_UNSUPPORTED`。只读文档使用共享图投影和属性查阅适配器。冻结模型保持 `document_type=release`，发布字段和逐映射冻结键可直接查看。
- 核对、范围、诊断与历史统一使用完整 `ObjectKey`。普通键为 `{type,id}`，`purpose_permission` 为 `{type,id:edge_id,purpose}`，`rule/catalog/resource` 为 `{type,id,version}`。其他普通键包括 `node/edge/mapping/capability/production_section/baseline_role/production_relation/pvc_oven_mode/rule_applicability`。PVC 配置键的 ID 取 `node_id`。画布组、模型、代理边与工段检查器各有独立定位类型。状态和列表键用有鉴别项的结构化键，保留原始 ID、精确用途及版本。诊断的 `related_objects`、`witness_edge_ids` 和 JSON Pointer 分别承担对象、路径与字段定位。
- 编辑从完整的 2.0 业务文档复制后按键改所选字段。构造请求、比较脏态、建立历史及重放时保留 `rules/rule_applicability/catalogs/resources`、精确版本、数组顺序、可空字段、反向引用和出路挂接。成功保存才接纳规范回执。既有 `rules/rule_applicability/catalogs/resources` 仅在统一单独／批量核对面板开放通用 `ReviewedV2` 字段 `owner/effective_from/context/evidence`。确认、撤回与纳入／退出范围按通用入口办理，`review_status` 由后端维护。第二批禁止改规则定义、类型、明细或覆盖域，适用目标、适用性状态和规则引用列表，清单明细与来源，共享资源定义、计量位置与容量，以及对象 ID 和 `version`。禁止新增、删除或重定向第三批对象。对已存在且指向当前目标的适用项，仅可维护该目标自身允许编辑的挂接，须满足结构与反向引用一致性。保存、撤销及重做逐字段保真，服务端退核与范围变化单列。
- 版本号、修订号及其他参与身份、引用或写入匹配的整数在解析、拟稿、去重和序列化前须满足 `Number.isSafeInteger` 及各字段闭集或正整数规则。超限给出字段与所在对象诊断，禁据舍入值定位或编辑写回。可独立下载已核验冻结原字节。
- `Comparison` 增加 `ObjectChange.key: ObjectKey | null`、`affected_keys: ObjectKey[]`。完整键按规范排序，原 `object_type/object_id/affected_ids` 保留。技术规则与旧回执降级见 §2.3、§8.2。
- `migration` 和 `baseline_boundary` 是完整 DraftV2 的必备字段，写请求原样透传所用已存基线中的这两个字段，服务端以可信值覆盖。前端禁设表单写入口、禁将预览派生值写回、禁从撤销历史重置。前端同样禁止恢复旧 `revision`、设备摘要、索引、已核标志或用历史范围扩回已因退核退出的授权。范围编辑可在当前会话撤销至依然有效的显式选择，重新校验后才能保存。恢复对象行时用原业务 ID 和当前状态，缺现行状态以待核起步。

**契约生成。** 扩展 `check_contract.py`，按两个版本的 Schema 整理文档定义，再依 [HTTP OpenAPI](../../src/psis/topology_editor/app.py) 生成路由请求、响应和可达类型。稳定处理 `$ref`、`anyOf/oneOf`、具鉴别键的联合、字面量、字典、必填与可空。解析时按定义所属来源区分同名类型，重复定义须结构等价或稳定重命名。用联合类型表达文档、范围、清单与诊断，不依赖 Python 联合选择的顺序。覆盖 `DraftV2/ReleaseV2/ScopeV2/ObjectKey/IssueV2/PermitView/ReviewResult/UpgradeBinding` 及两组升级请求与响应。线上默认发出的字段按响应实际契约生成，入口可省略字段保持可省略。`UpgradeApplyRequest.binding` 按 §2.2 收窄。CI 使用默认的只读比较模式。[现有生成器](../../ui/topology_editor/check_contract.py) · [HTTP 类型](../../src/psis/topology_editor/contracts.py) · [2.0 模型类型](../../src/psis/topology/model_v2.py)

### 2.2 路由和载荷

以 `E = {model_id,expected_revision,expected_device_sha256}` 指示目标已存修订及实际观察到的现配摘要。表中“省略”表示 JSON 中缺该键。客户端避免用空对象、空列表或显式 `null` 占位。文档内修订也须与 `E` 一致，外层摘要与文档内基线摘要在设备对账时可能不同。

| 入口 | 输入 | 回执与解释 |
| --- | --- | --- |
| `GET /api/models`、`GET /api/model` | 列表，或指定 `model_id` | `ModelListItem` 提供 `schema_version/read_only`。打开回执 `DraftState` 含 `working_copy,revision,device_sha256,needs_reconcile,comparison,issues,resolved_issues,read_only,review_result,permits`。现配不可用时外层摘要可空。打开所得可能是设备对账或可信历史的工作投影 |
| `POST /api/model` | `model_id,name,context,as_of,expected_device_sha256` 和 `schema_version="2.0"` | 201 `DraftState`，候选空范围。全新无历史计数目录为修订 1，残留可信计数器可分配 `counter+1`。第二批创建入口只构造 2.0 |
| `POST /api/model/validate` | `E`，按 §4 发送 `working_copy` 或操作键 | `ValidationState` 含 `validated_draft,checklist,can_save,mapping_summary,permission,read_only,review_result,permits,effective_review_keys`。预览保留原修订。内层结构有问题可返回 200 及空 `validated_draft`。版本、目标身份、路径或冲突沿用结构化 HTTP 错误。1.0 只读校验省略工作副本、确认及撤回键，`can_save=false` |
| `PUT /api/model` | `E`，2.0 普通保存提交完整 `working_copy`。纯确认只附 `confirm_keys`。撤回按 §4.3 | 200 `DraftState`。按提交种类核实修订及 `review_result`。合法 1.0 普通写请求报 `MODEL_READ_ONLY`。旧 `confirm` 字段仅由 `SaveModel` 声明，`EditModel` 无此字段。2.0 禁 `confirm`，1.0 禁 `confirm_keys/withdraw_keys`，显式空值亦按字段出现判断。两种确认字段混传或同一键兼确认与撤回报 422 `FORMAT_INVALID`，缺对象报 `REF_MISSING` |
| `GET /api/model/recovery`、`POST /api/model/recovery` | 预览指定 `model_id`，应用 `{model_id,restore_token}` | `RecoveryState` 的备份、重建预览和令牌可空，按下表验形。应用成功得到新 `DraftState`，`resolved_issues` 单列 |
| `GET /api/model/export/preview`、`POST /api/model/export` | 查询或 JSON 均为 `E` | `ExportPreview` 含已存 `scope,checklist,permission,can_publish,permits`。201 `ExportReceipt` 含 `model_id,revision,device_sha256,scope,published_at,checklist`。许可、摘要和发布内容通过冻结查看取得 |
| `GET /api/model/release` | `model_id,revision`，附件另给 `download=true` | 200 `ReleaseState={api_version,release_view,permission,permits,effective_review_keys}` 或同一份已验证原字节附件。2.0 冻结元数据见 `release_view.freeze`。1.0 `permits=null`，取原 `permission` |
| `POST /api/model/upgrade/preview`、`POST /api/model/upgrade` | §6 的源版本请求，应用按 OpenAPI 的 `UpgradeBinding` 声明回传原 `{binding,preview_sha256}`，运行期校验与错误顺序见 §6.2、§8.2 | `UpgradePreviewResponse` 及 201 `UpgradeApplyResponse`。后者可返回 `current_revision=null` 与诊断 |

#### 恢复预览分支

| 分支 | 回执与门控 |
| --- | --- |
| `restore_backup` | `read_only=false`，`backup` 提供 2.0 备份工作投影，`rebuild_preview=null`。可比较备份带令牌。已判不可比的备份可带预览及 `BASELINE_MISSING`，令牌为 null，供核对原件 |
| `rebuild_baseline` | `read_only=false`，`backup=null`，提供 `rebuild_preview` 和有效令牌。用于完好但基线不可比的 2.0 草稿，显示将重建的待核状态 |
| `read_only` | `read_only=true` 为分支标识，现有 `action` 枚举保持不变。1.0 的 `backup/rebuild_preview/restore_token` 均为 null，恢复应用禁用。合法直写先按 `MODEL_READ_ONLY` 分流 |

#### HTTP 错误与重试

请求遵循本机回环同源、严格 UTF-8 JSON、`Cache-Control: no-store`，非 GET/HEAD 需同源 Origin 与 `X-PSIS-Editor: 1`。显示 `ErrorState.issues` 和可信 `conflict`。恢复、升级和写结果待核另见 §2.3、§6.2。

| 状态 | 处理 |
| --- | --- |
| 403 `ORIGIN_FORBIDDEN` | 提示从正确的回环地址打开并发起操作，拒绝自动重试 |
| 404 | 定位缺失模型、源修订或发行。写结果待核时按相应读回分支处置 |
| 409 | 按 `REVISION_CONFLICT/CONFIG_CHANGED/BASELINE_MISSING/RELEASE_EXISTS/MODEL_READ_ONLY/TARGET_EXISTS` 及具体工作流处理，禁替换摘要或修订后直接重发 |
| 413 `BODY_TOO_LARGE` | 显示体量限制，保留本地内容，修正后由用户重新操作 |
| 415 `MEDIA_UNSUPPORTED/BACKGROUND_UNSUPPORTED` | 指出需要 JSON 或支持的 PNG/JPEG，修正后由用户重新操作 |
| 422 `JSON_INVALID` 或结构、路径、准入等问题 | 严格 JSON 拒绝重复键、非有限数值及坏编码，保留本地输入。结构错定位到字段，例如 `/confirm_keys/0/purpose`。修正并取得当前预览后才能写 |
| 503 | 显示本机输入或存取故障。无法确定写入位置时进入结果待核 |

403、413、415、422 均禁止自动重试。安全展示与错误归属依据 [app.py](../../src/psis/topology_editor/app.py)、[service.py](../../src/psis/topology_editor/service.py) 和 [errors.py](../../src/psis/topology_editor/errors.py)。

### 2.3 客户端会话与回执

| 状态或通道 | 生效规则 |
| --- | --- |
| 已存基线、可编辑稿 | 每次打开或重开分配新会话令牌。状态单列已存修订、已存基线摘要、观察现配摘要、编辑代次、写入/重审门控、只读及历史。设备待对账工作投影保留其来源标识，须显式接纳并保存为新修订，再办理纯确认或发布 |
| 当前校验、面板预览、范围预览、发布预检、冻结查看、升级预览 | 独立通道。请求票据含会话、模型、文档来源、期望修订、所见摘要、编辑代次及通道序号，核对面板另含对象、输入及选择签名。冻结版绑定独立 (模型 ID, 修订)，升级绑定源种类、源修订、目标 ID 与 UUID。旧响应、切回同 ID 的旧会话及取消后响应均丢弃。新编辑、提交、失去可信读入或现配变化时清掉依赖旧结果的确认入口和许可 |
| 读回检查 | 按文档版本检查模型头、文档类型、原始键与必备结构、外内修订、摘要形状及响应所承诺的视图。2.0 四视图须顺序为 `permitted/production/storage/transit` 且无重复。对 `IssueV2`、范围键、出路、发布冻结字段与 `ReviewResult` 按实装契约验形。`permission` 保留作 1.0 及兼容信息。2.0 可空视图的读取回执表示该通道未给许可，相关视图等待可信校验 |
| 写回检查 | 普通新建核对请求身份、2.0 候选空范围和内外一致的安全正整数修订，允许可信历史计数后的跳号。2.0 普通保存与有效撤回要求实际修订严格推进，可跳号。纯确认分零成功原修订及有成功新修订两支，见 §4.2。恢复推进修订并建立新会话。发布匹配原请求修订、摘要、预检范围，冻结响应单独查看。升级以原始凭据及当前修订两步核实 |
| 结果待核 | `unknownCreate` 保留原模型 ID、名称、工况、日期和观察摘要，按原 ID 读回核实。`unknownSave` 记录原始保存／确认／撤回步骤、输入快照、目标完整键及票据。`unknownWrite` 记录发布／恢复／升级的待核工作流和原请求。掉线、超时、无效成功回执以及无法确定提交位置的服务端错误均冻结依赖旧状态的写入口，保留面板输入和上次可展示物理稿。清除旧许可。相同请求的升级应用可按 §6.2 明示重送。其余写动作先读核实，由用户继续，不自动补发 |

设备差异优先按 `ReviewResult` 完整键定位退核和范围收缩，再显示 `ObjectChange.key/affected_keys`。服务端从实际变更及严格可识别的前后对象记录取得身份。前后身份不同或缺足够字段时该行 `key=null`，可证明的两侧键仍可进入 `affected_keys`。前端遇旧回执或异常缺键仅在前后值与模型可唯一佐证时精确定位，其余按组保守展示并废弃可能受影响的历史。禁止用 `(object_type,object_id)` 的 Map 覆盖同边双用途或同 ID 双版本。

#### 纯确认零成功回执与重开

以下对照假定同一可信修订、请求携请求时的最新现配摘要、零确认成功。GET 一栏按无其他写者且配置在三次操作期间稳定列示。GET 可再观察新历史或现配，按实际读回处理。

| 字段 | POST validate 纯预览 | PUT 零成功 | 随后 GET 原模型 |
| --- | --- | --- | --- |
| 外／内 `revision` | 原修订 | 原修订 | 原修订 |
| 工作文档及设备摘要 | `validated_draft` 是当前重审拟稿 | `working_copy` 可含最新摘要、设备索引、重审后的对象状态和收缩范围 | `working_copy` 重新计算相同类型的安全投影 |
| `confirmed_keys/rejected_confirm_keys` | 零新增，列本次预览拒绝键 | 零新增，列本次实际请求的拒绝键 | 开启重审产生的回执不重放该次确认请求的拒绝 |
| `demoted_keys/removed_scope_only_keys` | 保留拟退核／仅移出范围集合 | 强制清空两集合 | 保留重审影响 |
| `permit_before` | 可信原稿许可 | 取 `permit_after` | 可信原稿许可 |
| `permit_after` 与顶层 `permits` | 当前重审许可 | 当前重审许可 | 当前重审许可 |
| `baseline_boundary` | 本次拟计算边界 | 恢复锁内可信原边界 | 根据可信历史重读 |
| `needs_reconcile` | 无字段 | `false`，因为 `service._state()` 未设 `opening=True` | 可比较且摘要变化时为 `true` |
| `comparison` | 无此字段 | 仍可含设备差异、对象变化、范围收缩及前后 SHA-256 | 从可信存储重新计算 |
| 持久化 | 无 | 无草稿、备份或计数器写入 | 无业务写入 |

零成功 PUT 依此归一化验形，锁定修订，要求新增键与两组落盘影响为空、前后许可一致，并核实际拒绝组。边界允许来自锁内更新的可信历史，不能把预览的拟边界要求为零成功实际边界。禁止把 PUT 投影和历史当作已存业务稿接纳。用 `comparison.previous_sha256/current_sha256` 分别对照会话已存基线及当前观察摘要，再核工作投影与外层摘要。即使纯摘要变化、对象和范围差异为空，只要发现漂移、既有待对账、缺前后摘要或无法证明已对账，立即保留门控并重新 GET 原模型。重开为可比待对账时须显式接纳并普通保存，才可纯确认或发布。可信原基线与现配一致且无既有门控时维持原已存状态。旧摘要请求走 `409 CONFIG_CHANGED`，可带安全差异供重新对账，和携最新摘要的 200 零成功分别处理。原修订不意味着可继续操作。参照 [零成功存储分支](../../src/psis/topology/storage.py)、[HTTP 打开投影](../../src/psis/topology_editor/service.py)。

#### 恢复、创建与结果待核

恢复令牌按预览动作校验。两种动作均绑定模型 ID、动作、当前稿原字节摘要、修订计数器和观察到的设备摘要。

- `restore_backup` 还绑定实际读取的备份原字节（`previous_bytes` 的摘要）。任一绑定项变化即令令牌失效，须重新预览。
- `rebuild_baseline` 以可解析的当前稿为重建对象，另绑定现有契约中的重建预览修订，外层 `previous_bytes=null`。在各绑定项不变且重建仍可用时，备份或发行历史的变化本身不使旧令牌失效。服务端在模型锁内重读可信历史并计算实际恢复结果。实际回执的边界来源修订、验证状态或发布范围与预览有差异时，客户端以实际新修订重新展示并停止依赖旧预览的后续操作。

令牌空、失效、跨模型、服务重启、任一绑定输入变化或会话失效时停用应用，改取同模型最新预览，再由用户明确提交。提交中锁定输入、模型切换、快捷键与重复点击。执行前须单独处理未存编辑，禁止合并进恢复写入。若当前故障使其不可保存，保留独立本地副本供核对，显式确认恢复后仍可查看该副本。可信恢复成功后建立新会话，清空旧历史、范围缓存、预览票据和旧许可，按新回执或新校验显示当前许可。当前阻断诊断与已解除的 `resolved_issues` 分列。

显式重建把原不可比诊断列入 `resolved_issues`，重建后边界是否可证明按锁内可信历史另判。可比备份恢复的 `resolved_issues` 可为空。最高历史不可证明时显示 `baseline_boundary.verification=review_required`，范围退为候选并清空，四视图无获准成员。最高历史由可信发行证明时继承已验证边界，保留仍满足要求的已核确认和许可，按实际回执展示范围。详见 B2-18。

创建回执缺失或不可验证时进入 `unknownCreate`，保留原创建意图并用 `GET /api/model` 查原 ID。根据读回结果和诊断来源分流。

1. **模型目录不存在**（404 `BASELINE_MISSING`）。核实目标缺失、重新核对现配后，由用户明确按原 ID 重试 `POST /api/model`。
2. **模型目录存在但缺 `draft.json`**（409 `BASELINE_MISSING`，诊断为草稿文件缺失）。计数器已写而草稿原子替换前失败可产生此结果。保持待核及原意图。在缺稿诊断明确、未发现既有历史时，提示用户核对该 ID 的残留情况及现配。用户明确选择按原意图重试后，才按原 ID 发送 `POST /api/model`。由既有创建入口在锁内检查已存草稿、备份、发行、归档及升级凭据，并核验历史与计数器。只有满足创建条件才分配修订，合法残留可信计数器分配 `counter+1`。若锁内发现既有历史或计数器不可信，按实际故障或恢复诊断处置。
3. **已存稿损坏或格式不合法**。保留故障诊断，进入适用的故障排查或恢复预览流程。即使诊断同时含 `BASELINE_MISSING`，也禁止从创建入口重试。
4. **已有可信历史或不可比基线**。可信读回核对身份、名称、工况、日期及候选初态，可比较时核对设备基线。若已推进，显示实际修订及可证意图，不宣称本次新建成功。缺稿但仍有既有历史，或已存稿基线不可比，走相应的故障排查或恢复分支，不得重试创建。

读取故障或 `BASELINE_MISSING` 来源无法判明时维持待核。禁止把错误码直接当作可重建依据，禁止自动重试、换 ID 或创建第二份。

保存或撤回结果待核时，读回原模型实际已存修订、业务值、范围、核对状态和摘要，比较本次明确意图。只有读回原修订且设备与基线一致时，才可保留本地输入重新预览。已推进时显示落盘对照，用户选择重新打开。读回状态可证明当前目标结果，无法证明其他写者是否代为改变该对象，故须保留「回执未取得」信息。确认零成功的拒绝原因依有效原回执。丢回执后可重新预览补证。恢复结果待核重开原模型，核对新版本或重新取得有效恢复预览。发布结果待核先查原冻结修订，404 后核实当前稿和设备，再重新预检。已验证冻结结果保持独立可读。读写协调复用 [session.ts](../../ui/topology_editor/src/session.ts)、[api.ts](../../ui/topology_editor/src/api.ts) 与 [E3 规格](PSIS_Process_Model_Editor_E3_Spec.md) §2.2–3.4。

## 3. 画布、属性和诊断

### 3.1 工作区与统一文案

复用左右面板、React Flow、图层切换、分组折叠、局部查看、精确设备标签及滚床绑定、底图与底部诊断。物理图保留全部物理节点、方向和边。许可图可筛选、导航、查阅及定位。模型、物理对象及核对资料的改动从 2.0 可写物理图进入。箭头、文字和线形同时传递方向与限制。键盘可操作视图、列表和面板。1.0 只读及冻结页操作见 §5.3、§6.1。

| 业务字段或阅读场景 | 统一界面用语 |
| --- | --- |
| `node.kind` · `scope.context` · 核对对象 `context` | 节点主类型 · 基准工况 · 对象适用工况 |
| `scope.purpose=candidate/confirmed` · `edge.kind` | 候选发布／确认范围发布 · 连线分类 |
| `production/storage/transit` · `capability.kind=operation/storage/transport` | 流转用途「加工／暂存／通过」 · 作业能力「工艺作业／暂存／输送」 |
| `excluded/blocked/review_required/passed` | 排除／禁止／待核／校验通过 |

「加工」对应词汇表正式流转用途「生产」。许可视图的「通过」指经过节点，结果标签用「校验通过」。操作成功用「已保存」「已确认」「已发布」等具体结果。菜单、选项、范围、确认单、空状态、错误跳转、冻结页、辅助标签和历史动作文本统一。来源证据、用户自填名称及旧冻结原字节保留原文。[PSIS 词汇表](../../GLOSSARY.md) · [P1 总体 SPEC](psis-P1-spec_V0.2.md) §3

### 3.2 节点与 PVC

| 区域 | 交互及结构 |
| --- | --- |
| 画布节点卡片 | 保留名称、节点主类型、线别、点数/设备状态与核对状态。只增一行作业能力和限制摘要，限制优先，空间不足截断并可查完整说明。根据同次可信校验的 `effective_review_keys`、节点、能力和基准限制即时派生，例如「停喷 · 暂存待核」。已核的能力仍按基准限制呈现。有效键字段缺失、为 null 或回执过期时显示「待校验」，可单独保留已有服务端限制见证。摘要无持久字段和开关 |
| 节点基本资料及设备 | 编辑 `kind/group_id/line/process_section_id` 等现有属性。每节点共用同一组设备映射，精确标签与唯一 `(plc,tag)` 按 E2 合拆。能力各自显示引用后定位共用映射。实物暂存须为 `mapped`、有有效映射和车型及载具物理适配证据。以 `pending/not_required` 表达实物暂存可留待核提案，核准 `storage` 时拒绝。范围内已映射节点选齐全部关联映射。点数仅用于设备索引对账 |
| 三类能力 | `capabilities[]` 按所属节点分三组。工艺作业可多选 `electrocoat/spray/dry/sand`，每项独立 ID 和核对记录，分别选择匹配工序码。PVC「涂胶」归 `spray`，现场注释可显示，工序码用 `pvc_seal`。喷涂其余工序 `main_color/blacktop/respray` 各自显示。电泳、烘干、打磨取同名码。暂存与输送各至多一项，`operation=null,step_codes=[]`。创建预填待核资料，移除列出该能力的依赖及范围变化 |
| PVC 烘房 | 在 PVC 工段且具 `dry` 固有能力的节点显示「烘房基准配置」，编辑 `pvc_oven_modes[]` 的 `configuration=normal/C/D`。正常配置仍需有效烘干能力及进入许可。C 标「停烘」，已核暂存与通过分别展示，通用或加工拟入许可冲突。D 标「全面停用」，所有新进入用途禁止，存量出路需要独立在位证据。保留固有烘干能力、占位及未完成工序的含义，画布控制不产生完工 |
| 暂存及烘房出路 | `capabilities[].exit_paths` 仅暂存编辑，烘房另用 `pvc_oven_modes[].exit_paths`。逐条从本节点开始按方向选择 `edge_ids`，非空、无重复、保留顺序，选择 `purpose` 与适用的预置 `rule_applicability_ids`。D 单独录 `existing_stock_evidence` 的来源、版本或日期和定位。D 缺证据可记录为 `null` 并显示出路待核。出路核验取服务端的路径、范围、许可和见证。异向、断链、缺适用许可或独立证据均显示具体失效原因 |

在能力与配置折叠组内显示身份、已存资料、核对状态、规则和资源引用以及出路见证入口。增删喷涂作业时提示核对 `spray_ids` 登记。用户可在同一编辑动作中明确应用对应清单调整，并先看退核影响。工段、区间或配置不相容时定位字段。基准停喷、停烘的旧限制继续受 §3.4 约束。[第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §2.2、§3.3–3.4 · [模型与校验](../../src/psis/topology/model_v2.py)

### 3.3 连线与按用途许可

1. 连线端点使用真实节点 ID。一条同向物理通道用一条边，可在其上登记三用途。重复连线操作先定位已有边，另建同向边须给各平行边填写可区分实体路径的 `channel_identity={channel_id,station_sequence,evidence}`，必要时先补已有边证据。站序保留走行顺序，站序缺失时须有可定位实体通道的依据。只改 ID、用途或样式不足以证明独立。同 `channel_id`、两侧非空站序相同或有交集、任一侧缺站序且证据三元组相同，均视为不可区分。UI 新建时先证明本组新增实体独立。后端在静态准入时检查同向组的活动授权边（`allowed/purpose_restricted`）及与该组其他已取证边的区分性。反向按新的物理边生成独立 ID、资料与许可。升级转入的旧平行边可按原 ID 查看，缺取证的边留待核。画布平行偏移、汇总线、原边展开及回路沿用 E2 稳定边键。
2. 属性面板分别展示 `edge.kind`（连线分类）和整边 `route_status`。普通边四态按整边编辑。选整边 `allowed` 时维护 `production_capability_ids/storage_capability_ids/transit_capability_ids`，核对应目标能力及已存依赖。其他整边状态三个数组须为空，切换时显示会清掉的引用。子项历史保留在 `purpose_permissions`，普通边下只读追溯，从该父边的确认范围退出。切回 `purpose_restricted` 后按原用途键重新激活历史子项，须用当次可信校验核实状态并显式重选，旧范围与许可不得复活。
3. 选 `purpose_restricted` 后就地展开「加工／暂存／通过」。每项单独创建或维护 `unknown/conditional/blocked/allowed`、`capability_ids`、已存在的规则/资源挂接、证据和核对状态。缺记录显示「未配置 · 待核」。创建只增加该对级记录，父边不复制。加工进入作业节点选相符作业，中间段选输送并检查下游生产区间。暂存选目标实物暂存能力。通过选输送能力。父边共用约束和各用途独有依赖分栏按实际引用查阅。
4. 选中摘要使用连线分类及当前服务端返回的许可结果。输入区的 `allowed` 等显示为「拟填状态」，旁边显示当前核验修订与各用途判定、理由及入范围状态。可选整边待核和对级独立待核的入口指向相应登记磁贴，互不替代。断开、重连、改向、删边与改通道所影响的对象和跨用途依赖经服务端预览后应用。折叠的组间汇总线先选稳定原边，再看原边同一套结果。

### 3.4 模型属性、基准和引用

| 面板分组 | 行为 |
| --- | --- |
| 模型与工段 | 维护基准工况、基准日期、发布用途及工段 `process_sections`，工段有稳定 `section_id`、名称及闭集类别。工段自身无核对键。生产区间 `production_sections` 维护工段、作业、工序与 `same_line/local`，主车间面漆与 Bypass 41 的生产区间均强制 `same_line`，两者分别核对自身线别和起点至入口的路径。Bypass 41 必须使用独立本地线别、起点和入口。其他工段在已核本地区间规则下可用 `local`，仍查本地起点、入口和路径 |
| 生产关系、基准角色 | 以稳定对象键分别维护 `production_relations` 与 `baseline_roles`。关系选择物理边、区间及 `forward/sequencing/same_round/return_or_transfer`，前 3 类用于本轮闭合。角色分别选 `production_start/spray_production_entry/delivery_point`。起点指节点与区间、`edge_id=null`。喷涂生产入口指真实入边、目标喷房、区间，映射须归目标节点。交付测点的入边及区间均空，按第一批要求核正式下线证据及绑定。B2 通过既有角色区域跳到对象及有序走行见证 |
| 基准清单 | 五组分别维护 `pre_start_ids/spray_ids/stopped_spray_ids/conditional_edge_ids/conditional_purposes`。最后一项以 `{edge_id,purpose}` 单独选择，可先记录独立待核再补用途明细。显示喷涂能力与喷房登记的双向覆盖、停喷子集、起点和喷房分设。显式提示真实清单变化清空范围且影响对象退核，排序差异无此效力 |
| 迁移与可信基准 | 展开查看 `migration` 源身份、修订、摘要、差异及证据。`baseline_boundary` 另列基准工况/日期、可信来源修订、历史约束、后继与核销记录。`source_revision=null` 显示「无已证明来源修订」。`verification=review_required` 常显「基准待核」及服务端理由。历史已删除对象显示稳定键和历史证据。新工况扩权先保存并全量退核，从统一单／批核对面板重新取证和确认，再选范围并发布。包括既有第三批依赖的通用核对元数据，具体写边界见 §2.1。日期变化也全退核，扩大旧整边禁行到暂存另须已核出路。服务端负责界定和持久化核销 |
| 第三批资料 | 从模型面板列出规则、适用性、清单和资源，可按 ID、精确版本及引用方查阅。从节点能力、用途和出路点引用即进入对应业务只读记录，含双方关联与证据，可从该记录跳到统一核对面板维护四项通用核对元数据。已预置且有效的适用性可在同一目标对象内选择合法挂接位置，遵循本体和各出路适用性去重并集。各出路分别保有自身条件。需要新建规则或重新指定第三批对象目标时，保持待核并提示所缺对象 |

删除或迁移仍以一次结构操作和一次撤销记录为单位。列出节点、边、映射、角色、关系、能力、用途、PVC 配置、出路、范围和基准登记等正反向引用。需联动改写第三批只读对象的操作先定位阻挡引用，保留待办。无授权时不静默重定向或清除。`graph.ts` 的建边、重连和依赖删除须按 2.0 完整引用闭包原子更新，覆盖该结构操作影响的全部新增对象、按用途子项、出路有序边及双向挂接。`history.ts` 的快照、撤销和重做须覆盖完整可编辑集合及这些引用，含第三批通用核对元数据。结构编辑及其撤销不得部分成功，撤销用现行状态重新验证，不复用旧核权和过期范围。修订、布局与选择维持独立。诊断优先用完整键定位真实对象，再取 JSON Pointer 聚焦当前有效表单。按服务端原顺序逐步展开 `witness_edge_ids`、显示失效或已删除引用的历史键。设备诊断保持精确键跳转。相同边上的多用途、同名对象和同一规则 ID 的不同版本分别定位。保留并行问题及各自位置，例如 `SCOPE_OPEN` 与 `BASELINE_CONFLICT` 同时存在。参照 [第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §2–4、[E2](PSIS_Process_Model_Editor_E2_Spec.md) §3–5 与 [Inspector.tsx](../../ui/topology_editor/src/Inspector.tsx)、[graph.ts](../../ui/topology_editor/src/graph.ts)。

## 4. 核对、确认与撤回

### 4.1 核对资料与预览

- 单独核对固定选中当前完整键，直接展示该对象资料、依赖和差异。批量沿用区域／无分组筛选、共用资料及逐项展开，需补的先决对象可以显式加入。切换区域或暂时去画布定位保留选择、异常行输入、滚动与返回位置。逐项区分已有、共用及明确覆盖。默认共用补空，已有值和多条证据顺序保留。责任人、生效日和对象适用工况由用户明确填写或明确采用，工况与基准相等，本地生效日不晚于基准日期。
- 证据三项为 `source/version_or_date/locator`。空白新增行忽略，半条证据阻断包含该行的写入，允许逐行清除或补齐。多证据按指定行增加、替换或删除，新应用按三元组去重。诊断可定位字段、证据行、依赖或设备。批量未选行的暂存错误不妨碍当前计划。既有第三批对象可沿用原资料或在同一面板维护 `owner/effective_from/context/evidence`，用于当前工况重新取证。其他字段按 §2.1 锁定。
- 面板以当前稿深拷贝和所选资料形成拟稿。对业务修改，保存前以相同输入组合取得 `can_save`、结构诊断和 `ReviewResult`。显示已有未存改动（含业务、设备、模型、布局和范围）及本次新增影响。先前稿和本次结果按同一服务端观察上下文比较。没有可比回执则写明「影响待核」。点击取消清理面板自己的输入，未应用资料提示确认放弃，主稿与历史保留。
- 依赖预览分别显示已满足、本批可能满足、缺失与绑定异常。直接引用及已存在的对象可作为定位提示。核对先决与范围闭合是两种检查，允许区分同批确认的可满足依赖和实际选择范围的相互引用。缺项、生产供喷路径和 D3 等最终用服务端结果。选择、原已核、拟确认与纯预览可确认按下表分流。面板只计入明确选中的对象，单纯展示的依赖不计入。

| 集合 | 完整键与转换 |
| --- | --- |
| `S` 用户选择 | 用户明确选择并去重的完整键，新增依赖须由用户明确纳入。删除或重定向影响选择时停在计划页 |
| `C` 原已核 | `S` 中当前有效已核且按同输入编辑预览将继续已核的键。原已核但因资料或依赖变化拟退核的键移出 C，重新按资料就绪条件参加拟确认。有效性缺证据时保守留待预览，不把原标志当成有效授权 |
| `P` 拟确认 | `P = (S ∖ C) ∩ L`，L 指现行稿或拟稿中仍存在、资料齐全且通过可证静态前置检查的键。待处理组为 `S ∖ (C ∪ P)`，逐键列原因。P 给出脏稿保存前的拟确认，动态依赖由后端判定 |
| `A` 纯预览可确认 | 纯预览请求发送 P，`A = preview.review_result.confirmed_keys ⊆ P`。预览拒绝组取 `R_p = preview.review_result.rejected_confirm_keys`。复算时服务端跳过的原已核项在当前可信稿核实后重归 C，既未新增又未拒绝且无法证明系跳过的键使计划失效 |

核对预览回执检查 `P = A ⊔ R_p ⊔ K_p`，`K_p` 是有可信状态佐证的已核跳过键。三个组两两不交，未选、重复、不可定位或状态不符的键使预览失效。重归已有已核后重算 P，展示原已核、待处理、预览拒绝及可确认四分组。预览拒绝键随定位和诊断展示，实际确认请求排除这组。

### 4.2 仅保存、确认与回执

| 用户动作 | 预览和应用 | 成功判据 |
| --- | --- | --- |
| 仅保存 | `POST /api/model/validate {…E,working_copy}` 预览，普通 `PUT /api/model {…E,working_copy}`。提交实际拟稿，省略操作键及旧 `confirm` | 有可保存实际改动才启用。取得新修订、规范稿和退核／范围回执。资料齐全后仍须显式确认 |
| 干净稿「确认 N 项」 | 无未处理设备对账，按 §4.1 纯预览。最终按钮 `N = count(A)`，实际提交 `T = A`，`PUT {…E,confirm_keys:T}`，省略 `working_copy` | 原已核、缺项、预览拒绝及实际回执分别归账。若 `A=∅`，禁纯确认。只有存在合法未存改动时开放仅保存 |
| 脏稿「保存并确认 N 项」 | 保存前按钮 `N = count(P)` 并标「拟确认」。以普通编辑预览与一次普通 PUT 保存，再基于实际新修订重新计算 S/C/P，纯预览取 A。预先锁定拟确认计划和用户所见资料 | 只有保存后的 S/C/P、A 与先前承诺的计划对账一致，尤其 `A` 等于保存前展示的 `P`，且资料、依赖、实际退核、范围和设备符合预期，才自动续发一次纯确认 `T=A`。任何键、分组或资格变化（含等量换键）立即停止，重新展示实际新修订和 `N = count(A)`，等用户明确点击。全拒绝且已保存时显示保存结果及拒绝原因 |

脏稿不使用「工作副本加确认键」混合预览推断落盘后的资格。服务端会拒绝同次业务修改及其影响对象。点击时锁定会话、实际资料及来源、依赖、完整键、退核、范围、设备和预览票据。普通保存的合法新修订、时间戳和可信基准来源按第一批契约验形。锁内复算发现未预期回执差异时显示实际已存修订并停止后续确认。既有路由足以完成两阶段核实。

确认回执按 `T = F ⊔ R_w ⊔ K_w` 对账。`F = confirmed_keys` 为新增，`R_w = rejected_confirm_keys` 为服务端否决，`K_w` 为回执及可信状态证明已核、无需重提的跳过键。须核完整键互斥、属于 T、对象当前状态与所处修订。缺证据的键、身份不符或回执形状错误进入 §2.3 结果待核，保持门控。部分成功可通过同修订历史竞争或受控 API 回执注入验证，本次实际有新增确认只推进一个实际修订，可跳号。逐组展示「已确认」「原已核」「缺项未提交」「预览未通过」「服务端未通过」。后续操作依据实际可信回执，不得扩大确认范围。输入焦点在面板时隔离底层快捷键，保留原生输入撤销。

零成功使用 §2.3 三方表验形。零新增、同修订、两组落盘影响为空、前后许可归一化相等，允许返回安全重审投影及锁内可信原边界。它只证明无该次写入。确认选择或回执变化须重新取得纯预览；PUT 为 200 且 `needs_reconcile=false` 仍依 §2.3 检查摘要、重开及门控。零成功接口回归通过 API 注入，界面禁止发送已知全不可确认请求。

### 4.3 修改影响与撤回并保存

对已存且可编辑的已核目标显示「撤回确认」。待对账、预览无效、同键已被其他提交退核或已有撤回在途时禁止应用。收到外部退核或冲突后按原键重开核实，不自动重复撤回。若同一对象已在当前编辑的预览中因其他变化退核，解释原因并引导普通保存。核对面板尚有暂存输入时，先提供仅保存、放弃该输入或返回。撤回始终带目标完整键并保留资料。

| 打开弹窗时 | 撤回预览 | 点击「撤回并保存」 |
| --- | --- | --- |
| 干净稿且无对账前置 | 一次 `POST /api/model/validate {…E,withdraw_keys:[key]}` | 一次 `PUT /api/model {…E,withdraw_keys:[key]}`。省略 `working_copy`，非空撤回键会走提交分支 |
| 有未存编辑且目标仍可撤回 | 先以实际 `working_copy` 做无键普通预览，再用同一稿和同一 `E` 附 `withdraw_keys:[key]`，区分已有影响和新增影响 | 一次 `PUT /api/model {…E,working_copy,withdraw_keys:[key]}`。提交当前实际拟稿及显式撤回键。禁止提前手改 `review_status` 或提交已规范化的预览稿 |

预览与写入使用相同模型修订、现配摘要、完整键和传入工作副本。分别列「将退回待核」`demoted_keys`、「仅移出确认范围」`removed_scope_only_keys`、删除对象及其原范围、`review_result.issues` 和四视图变化。被删对象按业务差异单列，回执两组均指当前仍存在的键。对同时退核与退出范围的对象只在退核组列一次，附实际范围变化。按视图比较节点/边成员增减、决策及并存原因、`storage_exits` 状态和见证变化，相关对象与路径可定位。脏稿撤回显示已存→普通预览、普通预览→合并撤回两段，按各对象状态及视图成员计算差异，防止相同 ID 在不同用途结果互相抵销。设备或修订变化使对照失效，缺任一有效回执时禁止提交依赖该影响的撤回。

普通业务编辑同样先预览影响。只修改一项用途时服务端仅沿真实引用追溯，底图和布局变更按第一批无业务变化口径。撤回一线起点应追到非直连供喷路径。无关二线保留。取消不应用撤回。应用后按原键和更高修订复核资料、退核与范围，说明再次确认后仍须另行选择范围。撤销与重做适用于同次提交中的可编辑资料，不能恢复旧核对权。

参照 [确认流程优化 V0.2](psis-工艺模型编辑器-确认流程与证据体验-优化_V0.2.md) §2–6、[第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §4–5、[review_v2.py](../../src/psis/topology/review_v2.py) 及 [storage.py](../../src/psis/topology/storage.py)。主要复用 [ReviewBatch.tsx](../../ui/topology_editor/src/ReviewBatch.tsx)、[reviewPlan.ts](../../ui/topology_editor/src/reviewPlan.ts)、[WithdrawModal.tsx](../../ui/topology_editor/src/WithdrawModal.tsx) 和 [history.ts](../../ui/topology_editor/src/history.ts)。

## 5. 基准许可、范围和发布

### 5.1 多视图和理由

物理图与基准许可图沿用同一工作区入口。2.0 在许可图内提供「通用／加工／暂存／通过」四个选择，分别对应 `permitted/production/storage/transit`。1.0 保留原单许可视图。2.0 图形仅投影本视图的 `node_ids/edge_ids`，允许合格孤立节点。选中原边的说明可同时打开四视图结果，显示编号、端点、最强判定及全部见证。兼容通用视图只取真正满足兼容条件的通用边。按用途许可即使三项齐全，未指明用途的消费者及通用视图仍排除该边。

- `decisions[].key` 兼容视图为边键，用途视图为边和用途键。有效静态范围内按「排除 > 禁止 > 待核 > 校验通过」展示强结果，保留 `reasons` 的各条理由。父边或端点范围外优先排除，明确禁行胜过独立待核，两种理由可同时查。整边 `blocked/unknown/conditional` 对全部用途生效，历史子项可查。受限父边内，失缺、未选或未有效确认的单用途待核，独立硬禁依优先序继续生效。
- 全局静态失败时四个视图的节点、边必须为空，物理图与诊断仍可定位。服务端可以保留逐用途局部 `decisions` 作见证，其中有局部 `passed` 时取整体准入结果及成员空集，文案为「本次范围未通过」且该边无获准标记。缺可信视图时显示「待校验／不可核验」，避免将未知显示为业务空集。候选发布表示空范围、空许可。诊断与无可用图的状态可并显。
- `storage_exits` 由暂存视图提供，按 `owner_key/entry_key` 定位能力/炉体及入口，无对应暂存入边时，普通暂存能力和炉体的出路都可返回 `entry_key=null`，按 `owner_key` 定位。PVC D 的独立在位证据按节点约束能力与炉体两类出路。保留全部 `reasons` 与已核见证 `witness_edge_ids` 的顺序。状态 `review_required` 用「仅盘点可用 · 出路待核」及服务端原因。`confirmed` 用「出路已核」及获核路径，同时显示其他未通过出路的原因和见证。出路已核仅交付静态前提。没有合格移出路径时，满足其他条件的盘点范围可发布，静态暂存结果可保留，后续新增调入需要另核出路及运行条件。这项本身无 `SCOPE_OPEN`。D3 旧整边禁行扩权仍须已核出路。

### 5.2 范围选择和发布预检

复用确认范围弹窗，按组或对象类别选入。紧凑展示节点、映射、边及边下用途、能力、生产区间、角色、生产关系、PVC 配置、适用性、规则版本、清单版本和资源版本。依赖提示可展开、定位和显式选入。未核、待绑定、失效引用与缺依赖有各自说明。确认范围有至少一个节点，每个已映射节点须选齐所有关联映射。已核范围外对象仍随物理图保存。范围键实现如下。

| 类型 | `ScopeV2` 对应 |
| --- | --- |
| 节点、连线、映射 | `node_ids/edge_ids/mapping_ids` |
| 按用途许可 | `purpose_keys: [{edge_id,purpose}]`，子项独立选入并依赖受限父边、两端及本用途真实依赖 |
| 能力、生产区间、角色、关系、烘房、适用性 | `capability_ids/production_section_ids/baseline_role_ids/production_relation_ids/pvc_oven_node_ids/rule_applicability_ids` |
| 规则、清单、共享资源 | `rule_refs/catalog_refs/resource_refs`，各项 `{id,version}` |

展开依赖时按完整键去重、防循环。依据显式引用给出提示，以服务端 `SCOPE_OPEN`、`REVIEW_REQUIRED`、`BASELINE_CONFLICT` 等核对闭合及资格。生产用途还检查全图必要起点、同轮连续关系、入口及线别，纯暂存或通过免查供喷起点。选入父边不会默认选中用途，独立待核也不会创建用途选入。普通保存中因范围收缩被剔除的依赖明确列出，包括仍保留已核的行。未核对象可以定位并转核对面板，确认后再次显式选入。

用户切到候选发布时在同一次本地操作中清空全部 13 个集合，预览并保存。`Inspector.tsx` 模型属性和 `PublicationScope.tsx` 弹窗共用 2.0 完整范围转换，两处分别测试。从既存边界恢复选择须重新明确操作。若已存候选带范围，预检和发布应用报 `SCOPE_OPEN`，给清空范围的修复入口，保留服务端原范围以便核对。合法候选可带待核对象及清单。范围更改保存成可核验修订后，由现有发布入口预检已存稿。脏态先用保存、放弃或取消选择。预检显示发布用途、模型及已存修订、摘要、基准工况/日期、全部范围与诊断、四视图和出路，`can_publish` 且票据有效才开放最后发布。

发布仅提交 `E`，服务端锁内以可信稿重验配置、历史、范围与完整性。候选与确认范围均冻结完整物理图及证据。发布打包对同模型同修订唯一。已存在时显式打开该修订，若需发布不同范围先保存新修订。预检拒绝时保留物理图与并行原因，不发应用请求。对外层请求注入旧修订、未核范围、非法候选或静态冲突时，服务端独立拒绝。超时先核实原修订是否有可信冻结件，下载失败可单独重试。

### 5.3 冻结查看与原字节下载

沿用「查看冻结版」按模型 ID 和正整数修订查找，发布成功可直达。1.0 展示原物理图、单基准许可、原范围、证据、诊断和冻结设备键。2.0 再展示全部范围、四视图、`storage_exits`、`freeze.validation_version/dependency_keys/content_sha256`、引用版本及内容、`baseline_boundary` 和 `migration`。设备归属由 `resolved_keys` 与冻结索引浏览，旧版背景缺失按历史提示。`VersionViews.tsx` 以 `Release | ReleaseV2` 只读适配器复用图与属性，禁止通过改写 `document_type=draft` 进入编辑路径。冻结底图另发独立请求，读取当前草稿或底图失败时仅显示底图不可用，冻结物理图、许可、证据和下载继续独立可用。冻结查阅有独立属性、组展开、缩放、诊断定位和资料查看。临时浏览状态保留在该查看会话，不复用当前可编辑稿的数据或状态。

展示使用服务端已验证投影。下载由同一路由 `download=true` 提供已验证原 JSON 字节及服务端文件名。下载字节摘要和 2.0 内容摘要含义分别标注。冻结重放不读取现配或当前清单、规则，业务输出以当次冻结内容为准。未知版本、损坏、不一致、目标原字节标记命中或账本不可读时留安全诊断，禁把历史许可套给当前稿。冻结调阅通过不解除当前稿故障。2.0 无关原字节待登记时按第一批直接调阅条款处理。

承接 [第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §3、§5、[E3 规格](PSIS_Process_Model_Editor_E3_Spec.md) §3。复用 [PublicationScope.tsx](../../ui/topology_editor/src/PublicationScope.tsx)、[scopeSelection.ts](../../ui/topology_editor/src/scopeSelection.ts)、[VersionViews.tsx](../../ui/topology_editor/src/VersionViews.tsx)、[Canvas.tsx](../../ui/topology_editor/src/Canvas.tsx)。

## 6. 1.0 只读与显式升级

### 6.1 只读打开

模型列表和已打开草稿显示格式版本、实际修订和「只读」。1.0 打开后保留物理图、原单许可、只读属性和核对资料、设备信息、诊断定位及冻结查看/下载。无现配或草稿基线不可比时保留可读物理图、已存资料提示及诊断，当前许可不可核验。已验证的冻结版仍按原版规则可查。只读模式同时约束界面入口和会话动作，覆盖新增、删除、拖拽写布局、映射/底图上传、表单编辑、保存、撤销重做、确认、撤回、修改范围、发布和恢复写入及快捷键。平移缩放、临时展开和选择可用。草稿或冻结件的入口提供「升级为 2.0」。直接进入历史发行时按所读文件版本分派，兼顾该模型的草稿不可用或未出现在列表。

2.0 新建入口以用户给定身份或现有 UUID 流程生成新模型，基准日期按工厂当地日期显示可改，采用第一批默认候选空范围。普通创建修订按可信计数分配，回执按 §2.3 验形；待核按原模型 ID 核实。正常打开 1.0 或冻结发行没有隐式转换。1.0 设备对账投影只供查阅。相关文件与设备源保护由第一批服务端落实。[第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §2.1、§6 · [App.tsx](../../ui/topology_editor/src/App.tsx)

### 6.2 升级预览、应用和核实

1. 在现有打开／冻结查看流程内选择「当前 1.0 草稿修订」或「指定 1.0 冻结修订」，输入新的 `target_model_id`。冻结修订可直接输入或从已打开冻结件带入。预览请求 `{source_model_id,source_kind,source_revision,target_model_id,request_id?}`，`source_kind=draft/release`。草稿来源绑定实际已存修订。UUID 小写，一次预览意图一个标识，表单更改、重选源及重新预览使旧票据失效。
2. `POST /api/model/upgrade/preview` 展示 `binding` 源身份、源原字节摘要、现配观察摘要、底图字节摘要和差异摘要。按 `carried/review_required/mismatch/added` 显示「已转入／待核／失配／新增」，逐项显示完整对象键、原/新路径、值、证据和原因。一对象可跨类出现。`key` 与两侧路径、值均按契约接受 null，优先以完整键定位，其次定位可用路径或模型级差异，空值区分无旧值和无新值。显示 HTTP 阻断及 `issues`，`can_apply=false` 时禁用应用。摘要为空按对应资产的未观察或不可用解释。转换规则取第一批，旧 `allowed` 转为非授权待核，旧明禁保留，旧整边待核及停喷限制仍有效，重登新起点和用途，目标为 2.0 候选修订 1。
3. 用户显式应用时，只透传本次服务端原 `binding,preview_sha256` 到 `POST /api/model/upgrade`，保留待核核实所需的同一请求和 UUID。目标目录独立提交。按下表区分源校验、并发与结果核实，确定需要新预览时由用户明确再次应用。目标历史存取故障保留原待核状态。目标只写新 2.0 工件，1.0 草稿、备份、旧发行、底图与设备配置源保持原字节。
4. 201 回执核验 `target_model_id,initial_revision=1,initial_draft_sha256,current_revision,issues`。明确告知首稿已创建并提供打开目标。若 `current_revision>1`，显示实际现存修订，禁止重置成首稿。若为 `null` 且有 `TARGET_DRAFT_INVALID`，显示目标曾成功创建并引导目标的 E3 恢复核验。GET 打开目标后核对格式 2.0、身份、来源及可用修订。只有实际打开修订 1 才展示该首稿的候选空范围回执。冻结源缺现配仍可成功创建，目标须恢复现配、可信打开及校验后才可编辑或授权。
5. 响应丢失、超时或非可信回执时进入「升级结果待核」。可先查看目标是否出现，最终由用户点「核实升级结果」按相同应用请求幂等补取首次凭据。结果待核期间保留原绑定，禁止先用改过的目标、UUID 或新预览替代它。匹配请求优先读现存首次凭据，即使原源随后改变。收到可信凭据后继续步骤 4。若首次应用从未提交，同请求须通过锁内的源与目标校验才可安全作首次提交。失败按服务器返回的冲突和诊断处置。

| 时点 | 草稿源 `draft` | 冻结源 `release` | 客户端处置 |
| --- | --- | --- | --- |
| 预览 · 200 | 有可信可比草稿和可用现配才返回预览 | 冻结源独立重放成功即可预览，现配缺失或不可用时 `observed_device_sha256=null` | 目标目录已占用可返回 `can_apply=false` 与 `TARGET_EXISTS` 诊断，禁止应用 |
| 预览 · 404 / 409 / 422 / 503 | 源目录或文件缺失 404。实际修订已变或基线不可比 409。源格式、类型、身份或结构坏 422。草稿现配不可用、源或历史账本读失败 503 | 源目录或冻结修订缺失 404。源格式、类型、身份、冻结修订或重放完整性错 422，实际状态以诊断归属为准。源或历史账本读失败 503，单纯缺现配按 200 分支 | 依据具体错误码定位并保留输入。预览失败禁沿用绑定 |
| 首次应用，目标尚未提交 · 404 / 409 / 422 / 503 | 重算源已消失 404。仍可读但源修订、原字节、底图或差异改变 409 `REVISION_CONFLICT`；现配摘要改变 409 `CONFIG_CHANGED`。草稿现配或源存取失败 503 | 重算指定发行缺失 404，格式／身份／冻结完整性错误 422；源原字节、底图或差异已变 409 `REVISION_CONFLICT`，现配观察摘要变化（含 null 双向转换）409 `CONFIG_CHANGED`；若冻结预览及应用观察均 null，仍可 201 | 两类均在严格绑定／摘要无效时返回 422，在有效其他请求占用目标时返回 409 `TARGET_EXISTS`。已进入阶段写入后的原件读取、存储失败可报 503，未知提交位置按待核处理 |
| 原请求核实 · 201 / 409 / 422 / 503 | 与冻结源共用，先读已存在目标凭据，再考虑重算源 | 与草稿源共用，匹配凭据核实独立于原源后来变化 | 锁内匹配原凭据返回 201，含首稿固定修订与摘要及实际后继修订。目标稿损坏或基线不可信时可返回 `current_revision=null` 和 `TARGET_DRAFT_INVALID`。凭据缺失、损坏或不匹配返回 409 `TARGET_EXISTS`，凭据存取失败返回 503，申请绑定或摘要非法返回 422。目标未提交时走首次应用核实，含源已失的 404。保留原意图，禁止自动切换目标或凭据 |

OpenAPI 以 `UpgradeBinding` 精确声明 `binding`，运行期先按既有次序验证绑定、预览摘要形状、源目标身份和绑定摘要，再在目标锁内先检查既存凭据；无既存目标时重算源，先比观察摘要，再比源、底图与差异，最终提交前再次检查。错误路径与优先顺序按现行实现，安全投影按 §8.2。

升级请求及边界参照 [第一批详设](psis-P1-模型格式与升级-spec_V0.3.md) §6、[service.py](../../src/psis/topology_editor/service.py) 及 [upgrade.py](../../src/psis/topology/upgrade.py)。

## 7. 第二批离线验收

样例分三类。正常交互夹具经 UI 编辑、保存、核对、选范围、冻结及重开。静态反例作为独立可信已存稿，保留相关已核资料、限制和选入状态，避免正常退核提前消除受检冲突。1.0 夹具取 E3 草稿与原冻结件，按实际修订初始化计数和隔离资产。用 [2.0 夹具构造器](../../tests/topology_v2_helpers.py)、[第一批 Python 与 HTTP 用例](../../tests/test_topology_v2.py)、[第一批整改用例](../../tests/test_topology_v2_remediation.py) 及 [E3 离线浏览器夹具](../../ui/topology_editor/e2e/editor-fixture.ts) 复用可对账身份。

| 编号 | 场景与操作 | 通过标准及留证 |
| --- | --- | --- |
| B2-01 双版本与新建 | 列表打开 1.0 与 2.0，常规创建、预置可信计数器后创建、创建成功丢回执及写前失败。注入计数器已更新但草稿原子替换前失败。另对照缺稿时仍有既有历史、已存稿损坏（含同时报 `BASELINE_MISSING`）及基线不可比。注入缺版本、未知版本、异版字段、损坏冻结和版本号超出 JS 安全整数 | 全新无历史修订 1，可信计数器分配 `counter+1`，内外正整数修订与模型身份一致，候选 13 组皆空、边界无来源。各创建待核分支按原 ID 查证，不重复建模。目录未建时 GET 返回 404 `BASELINE_MISSING`。计数器已更新而无 `draft.json` 时 GET 返回 409 `BASELINE_MISSING`，保留原意图和待核状态，用户明确核实后按原 ID 重试 POST，由创建入口在锁内确认无历史、计数器可信，再以残留 `counter+1` 创建。对照组不得误判为缺稿可重建，已有历史及损坏稿、不可比基线分别显示故障或恢复分流。非法结构各自诊断，超限禁写，契约生成可复现 |
| B2-02 节点、工段、能力与布局 | 编辑节点、设备、工段、分组、底图与三类能力，PVC 加涂胶，注入同节点重复同作业、错工序码和缺有效键字段回执 | 逐 ID 对账绝对坐标、同名组、折叠代理和映射。现行结构拒绝重复作业及不匹配工序码。涂胶为 `spray/pvc_seal`，铭牌仅增一行摘要；未核验或字段缺失时待校验，改名/移动/布局无关核对仍保留 |
| B2-03 物理通道与三用途 | 重连同正向通道，按一条边登记三用途。另建可定位实体的平行边和独立反向边。分别构造缺证据、同 channel_id、站序相同／交叠及一侧缺站序且证据三元组相同。往返普通边和受限边，删除、重连、撤销、重开及折叠定位 | UI 拒绝不可区分的新边。已有历史重边可显示，活动授权时 HTTP 给出 `REVIEW_REQUIRED` 及通道证据理由；无拟授权的历史重边按模型原口径保留。反向与独立平行边逐 ID 保真。切换普通边退出历史子项范围，切回以原完整键重核或核实现态，再显式选入，旧范围不复活 |
| B2-04 三线停喷、仅准暂存 | 预置完整工段与基准角色、实物映射、车型及载具适配规则、适用性与精确双向引用。登记三线停喷、受限入边，核对并仅选暂存子项及全部依赖；保存、预检、发布并重开 | 同一边加工 `blocked` 含 `stopped_spray`，暂存 `passed` 且在暂存视图，通过 `review_required`；通用成员排除。逐项核 UI、validate、预检、冻结视图、原字节和独立重放，物理结构保持 |
| B2-05 无出路的盘点发布 | 从 B2-04 分支独立注入缺出路、未选但存在的出路依赖、结构合法但许可不合格的出路。分别注入有边但断链或反向起步的方向反例，以及路径引用已删除边的结构反例。另选无入边的暂存能力，混合一条可用与一条不合格路径 | 合法盘点分支 `can_publish=true`，静态暂存仍在，`review_required` 及原因可定位，无仅因缺核准出路触发的 `SCOPE_OPEN`。方向反例分别返回 `exit_path_disconnected/exit_path_reversed_or_disconnected`，禁止把该路径显示为已核。悬空引用（含删除路径段形成的断链）触发 `REF_MISSING` 结构阻断，不能用于允许盘点正例。无入边能力 `entry_key=null`，混合分支可 `confirmed`，获核见证按顺序，其他失败理由同时展示 |
| B2-06 候选范围 | Inspector 和范围弹窗分别从确认切候选；参数化 13 组，每组在候选独立夹具强塞一项真实存在且结构合法的键，直接预检及应用 | 正例 13 组合清空、无回填、四视图成员皆空且物理图可核。反例逐组 `SCOPE_OPEN`、`can_publish=false`、拒发且无新增冻结，并可定位清空。不可因引用不存在先命中 `REF_MISSING` |
| B2-07 PVC C | 合法 C 夹具核暂存、通过和出路，冻结后重开。另用两份独立已核范围分别保留通用允许、加工允许，并保留无关局部 passed 边 | 正例停烘、加工禁止（`pvc_c_production_blocked`），暂存、通过获准。烘干固有能力保留，留存未完成工序与占位语义；静态许可无完工状态转移。两反例分别 `BASELINE_CONFLICT`、全空、拒发，局部 passed 仅作见证 |
| B2-08 PVC D | 正例按节点填写炉体或能力出路的独立在位证据并发布重开；分别移除两类出路证据，注入能力出路试图绕过炉体配置。参数化生产、暂存、通过和兼容通用四类拟入许可 | D 全部新入禁止（`pvc_d_blocked`），缺证据显示 `existing_stock_evidence_missing`，能力出路也不能绕过；同时有有效与无效出路须展示 `confirmed`、有效路径及候选失败理由。其余条件齐备允许盘点。四种拟入授权各自 `BASELINE_CONFLICT`、四视图成员全空、拒发，保留固有能力及存量含义 |
| B2-09 实物暂存及全部映射 | 两条核准有效映射为对照，分别缺车型、缺载具、缺有效映射（含 `pending/not_required`），及已核映射仍存在但漏选一条 | 资料前置缺失以纯确认拒绝与完整键定位。已核对象及映射漏选仅对范围准入报 `SCOPE_OPEN` 并拒发。选齐正例发布，点数无容量推导 |
| B2-10a 两级待核与局部许可 | 按下表分别构造合法但限制生效、单项待核、范围准入失败和独立静态冲突 | 四视图成员与局部决策独立核对，只对确有发布阻断的确认范围要求全空及拒发 |
| B2-10b D4 起点与同线 | 按专项表逐支改动全图角色、范围、同轮关系或线别，必要时用独立保留已核的静态夹具避免保存先退核 | 每支核对生产决策、相关对象与有序见证、四视图成员、预检和实际发布 |
| B2-11 单独／批量资料、计划与提交 | 选 A、B、C，A 可确认、B 因动态条件拒绝、C 原已核，再测原已核 C 随编辑退核、等量换键、全拒绝、半条证据、跨区、补空、覆盖、证据去重、返回与取消。用受控 API 注入第二次 PUT 部分成功 | 留 S/C/P/A、预览拒绝组和 T/F/R_w/K_w。干净例最终 N=1 只发送 A 且省略副本；原已核和拒绝项均不提交。脏稿普通写无操作键，只有新修订纯预览完全对账才发第二写；任一分组变化（含等量换键）停等明确点击；全拒绝仅容许合法仅保存。取消无写，部分成功分组、修订和范围准确 |
| B2-12 纯确认零成功与错载荷 | API 注入同修订全失败、仅摘要漂移、归属漂移三支，均用最新摘要分别发 validate、零成功 PUT 与 GET；再对漂移例用旧摘要。注入 2.0 旧 confirm、1.0 新键、混传、重叠键、缺用途、错版本、业务编辑中确认受影响对象；注入错误矩阵各状态 | 按 §2.3 三方逐字段记录、重点断言两组影响清空、前后许可归一化、原边界及 PUT 假门控与 GET 真门控，逐文件比较草稿／备份／计数器存在性和原字节。UI 不接纳重审投影为落盘，按前后 SHA-256 重开且维持对账门控；旧摘要 409。错误定位正确，无自动重试 |
| B2-13 多跳影响与撤回 | 双线正例撤回一线起点／角色，测干净、脏稿、取消、仅移出范围、单改通过、撤回预览空稿或过期、待对账、另会话已退核、重复点击 | 撤回有效仅一 PUT，干净省略副本，脏稿带原拟稿。保留资料并核多跳、用途隔离、范围差异、四许可及出路。无效预览、对账前置或已退核禁止应用，重复在途不重发。重核与范围重选独立，撤销不恢复授权 |
| B2-14 1.0 只读、冻结及恢复入口 | 1.0 打开、枚举快捷键及直接写（含底图 POST）、缺现配、恢复双空及无令牌。冻结版本在当前草稿损坏时打开并尝试加载底图。2.0 分别核可比备份、不可比备份和重建令牌，测试篡改、失效、跨模型与重启。对 `restore_backup` 分别改变实际备份、当前稿、计数器、设备摘要或动作。对 `rebuild_baseline` 分别改变当前稿、计数器、设备摘要或动作，另在绑定项不变时于预览后新增或变更可信备份或发行，使锁内历史重算结果与预览有差异 | 旧版合法直写 `MODEL_READ_ONLY`、底图直写也拒绝，1.0 两预览和令牌空；已验证旧发行缺现配可重放。底图 GET 故障仅背景降级，物理、单许可或四视图、证据、下载仍可用；文档类型保持 release。两动作的绑定项按 §2.3 校验，令牌无效时不写入，版本类冲突或设备变化分别走 `REVISION_CONFLICT` 或 `CONFIG_CHANGED` 并重取预览。重建分支外层 `previous_bytes=null`，可信历史变化且各绑定项不变的正例中，原令牌通过校验并成功应用。实际边界来源修订、验证状态或范围有变化时，以回执的新修订重新展示并停止依赖旧预览的后续操作。恢复前未存内容保留为独立副本，恢复后仅显示新可信许可与已解除诊断 |
| B2-15 草稿与冻结升级 | 两源跑 §6.2 故障矩阵，覆盖 200 占用阻断、404 缺源、409 源／底图／设备漂移、422 损坏及冻结身份、503 设备或存储读取故障；含冻结源缺现配成功、观察摘要空及四类可空差异，预览取消、应用同请求核实 | 升级首稿修订 1、候选空范围、旧允许待核和独立目标目录。无键差异按路径或模型定位。缺现配的冻结源升级成功后目标等待现配核验。比对源草稿、备份、发行、资产和设备 SHA-256，旧源无写锁 |
| B2-16 写入竞态、差异及结果待核 | 保存、第二次确认、撤回、恢复、发布和升级注入丢回执、无效回执及提交位置不明 503，分别在落盘之前、之后。双会话同修订并发发布改变可信历史；两次确认流程写入之间换设备；设备差异含同边双用途和同 ID 双版本同次变化。测 A→B→A、同量换键和乱序。升级同原请求重取凭据、目标后续推进／损坏、凭据损坏／读失败 | 现行票据才生效，依原模型、原冻结修订或原升级凭据核实，不自动重发。并发发布只有一份发行，允许草稿修订未变而可信历史变化，确认以锁内复算为准，回执超出计划即停续写；设备漂移清除旧许可和计划。完整差异键可区分，未知键保守废弃历史。升级 201 原首稿摘要与后继修订一致，目标坏返回 null 并转恢复，凭据坏 409、读取失败 503 |
| B2-17 第三批数据与冻结保真 | 两版同 ID 规则、适用性、清单、资源及同边双用途，制造同次设备差异；在单、批面板逐对象改四项通用元数据，覆盖无关提交、撤销、重做及重开。尝试业务字段、ID、version、新增、删除、重定向、删除其引用目标。改现配或当前资料后重开旧发行 | 对四第三批集合逐字段深比较，只接受明确编辑的 owner/effective_from/context/evidence 及可信服务端状态、范围变化；所有业务字段、顺序、身份与版本保真。分别核对 ReviewResult、Comparison 完整键与兼容投影；缺键回执按组展示并废弃相关历史。旧冻结引用、摘要、出路、视图及原字节稳定 |
| B2-18 D3 基准与恢复重核 | 新建、升级、首个有效确认、零成功、布局保存及下列三条独立恢复分支。从主界面走完全量重新取证步骤 | 原件因不可比封闭普通写和许可，核原字节。恢复后以实际新修订开启新会话，清空旧编辑历史、范围缓存和旧许可，按实际回执展示边界和许可。禁按日期变化、换相同实体 ID 或回退 C/D 绕过原限制。新工况保存全退核，单／批面板维护第三批四项通用核对元数据 `owner/effective_from/context/evidence` 和其他对象证据，重新核对、选范围、核出路、预检、发布及重开；仅替代证据支持的暂存用途，旧发行独立重放 |
| B2-18 · 显式重建 | 对可解析但基线不可比的草稿预览并应用 `rebuild_baseline` | 原不可比诊断进入 `resolved_issues`。重建后历史是否可证明按实际可信历史另判，按回执展示来源修订、验证状态及范围 |
| B2-18 · 历史待核恢复 | 用可比备份应用 `restore_backup`，最高历史修订缺可信证明 | `baseline_boundary.verification=review_required`，范围退为 `candidate` 且范围集合清空。四视图无获准成员，显示历史待核诊断，`resolved_issues` 可为空 |
| B2-18 · 可证明恢复 | 用可比备份应用 `restore_backup`，最高历史由可信发行证明。复用 [B1-10 已核销暂存扩权夹具](../../tests/test_topology_v2.py)，另对照较新可信边界收紧的情形 | 继承可信边界，`verification=verified`。保留仍符合边界的已核确认及 `confirmed` 范围许可，受较新限制影响的对象按实际回执退核或退出范围。B1-10 暂存核销仍有效，原边在暂存视图获准，加工和通过仍不获准。`resolved_issues` 可为空 |
| B2-19 术语、定位与全车间投影 | 创建、绑定、节点铭牌、边与许可筛选、属性、核对、撤回、范围、预检、冻结、底部诊断、辅助标签及键盘逐入口。用 `whole-shop-candidate` 隔离副本核图 | 稳定 ID 核对点修双去向、HRK 分流与缓存、出环、正式下线的方向与映射。铭牌、筛选状态、诊断定位和键盘可达与对应权限一致，组同 ID、双用途、双版本并行可定位。候选许可空，D4 与授权另用已核范围夹具 |
| B2-20 契约、安全、离线构建与安装包 | 执行以下两阶段命令链和继承表。直接在 HTTP 层注入各嵌套诊断位置的敏感文本、绝对路径及 HTML，分别验证草稿、校验、恢复、预检、冻结查看和冻结附件 | 联合契约可复现，诊断投影清理消息、建议、来源路径并保留完整键、理由码、指针及有序见证，冻结两份许可一致，原件与下载原字节未变。基线、新增和真实 PG 默认跳过分开计数；包内资源和已安装来源可复验 |

### 7.1 B2-10a 两级独立待核

成员断言以基线夹具的全四视图 `node_ids/edge_ids` 为对照。下列有效确认范围中节点成员保持所选节点，指定边仅在对应视图变化。全局失败时四组成员各自为空，逐用途决策及理由保留作诊断见证。通过预检和直接发布应用分别留证。

| 类别 | 独立夹具与应验结果 |
| --- | --- |
| 合法但限制生效 | 整边明禁叠独立待核且无拟授权冲突，受检边各用途 `blocked`，保留 `edge_blocked` 与对应 `conditional_edge/conditional_purpose`。停喷另测父边范围外，生产 `excluded`，保留 `outside_scope` 与 `stopped_spray`。边不在许可成员，无关成员延续，`can_publish=true` 且冻结重开一致 |
| 单项待核 | 仅通过独立待核且未选，暂存 `passed`、通过 `review_required`（`conditional_purpose` 加实际未配置或未选原因），通用排除；已核暂存成员和节点保留，`can_publish=true` 且可发布。再独立测整边登记待核、两级待核同时生效且无拟授权，受影响用途 `review_required` 按级保留理由，成员排除而其余可发布 |
| 范围准入失败 | 强选未有效核对的 `allowed` 子项，父边与端点已核且在范围中，该用途 `review_required` 含 `purpose_unconfirmed`，另见 `REVIEW_REQUIRED` 清单。再强选与独立待核叠加的已核允许用途，按服务端报告 `conditional_purpose_conflict`，该用途 `review_required`，无关暂存局部仍 `passed`。两例全空、`can_publish=false`、拒发 |
| 独立静态冲突 | 使用已核且静态不兼容的拟授权，例如停喷仍拟准加工。加工 `blocked` 含 `stopped_spray`，无关局部许可可 `passed`。独立 `BASELINE_CONFLICT`、全空、`can_publish=false`，拒发 |

### 7.2 B2-10b D4 打磨起点、同轮与同线

以 B1-07/08 同类结构生成已核确认范围，含多起点、主车间分段、Bypass 41 和独立已核暂存边。以下「准」表示指定生产用途局部 `passed`、理由为空且边入生产视图，受限边仍从通用视图排除。合法例四视图 `node_ids` 等于有效范围节点，分别核 `edge_ids` 和范围，`can_publish=true` 且 201 后重放一致。以下「拒」表示四视图 `node_ids/edge_ids` 皆空、`can_publish=false`、直接 POST 422 且无冻结件。每个拒例同时断言独立暂存边局部 `passed`、理由为空且无成员。D4 理由从全局清单读取，局部 `decision.result` 与自身 `reasons` 单独按表断言。

| 检查 | 操作、局部决策／理由及全局结果 |
| --- | --- |
| 1 全图角色覆盖 | 从角色面板逐键核起点、喷房和入口，正例准。删范围外喷房的登记、保留起点角色但漏起点登记、令起点和喷房重叠、删已拟授权入口角色及该角色键的范围项，各为独立拒例。完整选入的生产边局部仍 `passed`、无局部理由，清单按扰动给 `spray_id_missing/start_role_not_in_pre_start_ids/start_spray_overlap/spray_entry_role_missing`，定位全图登记或角色及相关入口 |
| 2 必需起点及同轮连续路径 | 漏选已登记且已核起点、角色及上游边；另仅漏选同轮中段的边、用途和关系，最后以实际同轮断链作对照。漏选边 `excluded/outside_scope`，末端局部 `passed`，`SCOPE_OPEN` 及漏选起点／断点见证；真实断路保留末端局部 `passed`，清单另报 `BASELINE_CONFLICT` 路径中断或必要起点缺失。均拒 |
| 3 异线直连与无线别错接 | 把拟准边接异线喷房，一支直连、一支经 `line=null`。两支受检拟准边局部 `passed`、理由为空；全局 `BASELINE_CONFLICT`，理由 `same_line_edge_mismatch/same_line_path_mismatch`，见证分别为直连边或贯通的有序走行边。均拒 |
| 4 同线分段与异线分段 | 选择已核同线底色→无线别闪干→同线清漆的 `same_round`，准。独立反例改接二线清漆，保留完整拟授权，分段边局部 `passed`、无局部理由，`BASELINE_CONFLICT/same_round_line_mismatch`，见证从上游喷涂段沿有向分段至错接喷房，拒 |
| 5 Bypass 41 合法本地组合 | 配独立本地线别、起点、起点角色及喷房真实入口角色，区间 `same_line`，确认本地供喷边准且无主车间跨接。另去掉本地起点声明（`BASELINE_CONFLICT`）或仅漏选已核入口角色（`SCOPE_OPEN/spray_entry_role_omitted`），局部生产 `passed`、理由为空但均拒 |
| 6 Bypass 41 复线或跨接 | 复用主线线别、缺本地线别、区间误置 `local`、已核主车间供喷关系直跨或经中间点跨接分别注入。既有本地拟准边局部 `passed`、无理由；全局 `BASELINE_CONFLICT`，原因按支为 `bypass41_shares_main_line/bypass41_line_missing/topcoat_requires_same_line/cross_building_supply`，定位线别字段或按关系见证展开。均拒 |
| 7 并发诊断 | 同一范围遗漏一个必要起点并保留可独立证明的异线拟接。漏选边 `excluded/outside_scope`，错接边局部 `passed`、理由为空。必须同时有 `SCOPE_OPEN` 和 `BASELINE_CONFLICT`，分别可聚焦遗漏键和有序错接见证，拒 |

### 7.3 B2-20 离线执行与证据

**阶段一 · 依赖预置。** 以锁文件及当前 checkout 为基准，预置同一 `paint-dss` 构建解释器中的 editor、pytest、pip、setuptools 等依赖；按本仓库 `package-lock.json` 准备完整 npm 缓存及匹配 Playwright 锁定版本的浏览器。另备兼容同一 Python 版本和平台的本地 wheelhouse，含 `psis[editor]` 传递依赖及所需安装工具的 wheel。记录 checkout、Python 可执行路径和版本、Node/npm/浏览器版本、锁文件摘要、缓存与 wheelhouse 位置。预置可以联机。下阶段开始前切换到只放行本机回环的离线环境，禁止调用真实 PG。

**阶段二 · 断网执行。** 每步核退出码，失败保留完整输出。以下为 PowerShell 从 `PSIS/` 发起；四个预置路径由执行者替换。运行目录须为独占、可写、短的绝对路径，下面命令使用新目录避免复用品混入。

```powershell
$ErrorActionPreference = 'Stop'

function Invoke-Checked {
    param([string]$FilePath, [string[]]$ArgumentList)

    $PSNativeCommandUseErrorActionPreference = $false
    $global:LASTEXITCODE = $null
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "Native command failed (exit code $LASTEXITCODE): $FilePath $($ArgumentList -join ' ')"
    }
}

Remove-Item Env:PYTEST_ADDOPTS -ErrorAction SilentlyContinue
$runRoot = 'F:/p1t/b2-01'
$npmCache = 'F:/p1deps/npm'
$wheelhouse = 'F:/p1deps/wheels'
$browserCache = 'F:/p1deps/pw'
New-Item -ItemType Directory -Path $runRoot -ErrorAction Stop
$wheelOut = Join-Path $runRoot 'wh'
New-Item -ItemType Directory -Path $wheelOut -ErrorAction Stop
$env:PYTHONPATH = (Resolve-Path -LiteralPath ./src).Path
Invoke-Checked 'conda.exe' @('run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', '-c', "from pathlib import Path; import psis.topology, psis.topology_editor.app; src = Path('src').resolve(); assert Path(psis.topology.__file__).resolve().is_relative_to(src); assert Path(psis.topology_editor.app.__file__).resolve().is_relative_to(src)")
Invoke-Checked 'conda.exe' @('run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', 'ui/topology_editor/check_contract.py')
Invoke-Checked 'conda.exe' @(
    'run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', '-u', '-m', 'pytest',
    '-q', '-p', 'no:cacheprovider', "--basetemp=$runRoot/t1",
    'tests/test_topology.py', 'tests/test_topology_v2.py', 'tests/test_topology_v2_remediation.py',
    'tests/test_topology_editor.py', 'tests/test_cache_query_cli.py'
)
Invoke-Checked 'conda.exe' @('run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', '-u', '-m', 'pytest', '-q', '-rs', '-p', 'no:cacheprovider', "--basetemp=$runRoot/t2")
Push-Location ui/topology_editor
try {
    Invoke-Checked 'npm.cmd' @('ci', '--offline', '--cache', $npmCache, '--no-audit')
    Invoke-Checked 'npm.cmd' @('run', 'typecheck')
    Invoke-Checked 'npm.cmd' @('run', 'test')
    Invoke-Checked 'npm.cmd' @('run', 'build')
} finally {
    Pop-Location
}
Invoke-Checked 'conda.exe' @('run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', '-m', 'pip', 'wheel', '--no-index', '--find-links', $wheelhouse, '--no-deps', '--no-build-isolation', '.', '--wheel-dir', $wheelOut)
$wheels = @(Get-ChildItem -LiteralPath $wheelOut -File -Filter '*.whl')
if ($wheels.Count -ne 1 -or $wheels[0].Name -notlike 'psis-*.whl') { throw 'Expected exactly one PSIS wheel' }
$wheel = $wheels[0]
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Invoke-Checked 'conda.exe' @('run', '--no-capture-output', '-n', 'paint-dss', 'python', '-B', '-m', 'venv', "$runRoot/v")
$installedPython = (Resolve-Path -LiteralPath "$runRoot/v/Scripts/python.exe").Path
Invoke-Checked $installedPython @('-I', '-B', '-m', 'pip', 'install', '--no-index', '--find-links', $wheelhouse, "$($wheel.FullName)[editor]")
Invoke-Checked $installedPython @('-I', '-B', '-c', "from pathlib import Path; import sysconfig; from zipfile import ZipFile; import psis.topology, psis.topology_editor.app; import sys; site = Path(sysconfig.get_path('purelib')).resolve(); assert Path(psis.topology.__file__).resolve().is_relative_to(site); assert Path(psis.topology_editor.app.__file__).resolve().is_relative_to(site); z = ZipFile(sys.argv[1]); names = set(z.namelist()); assert {'psis/topology/process_model.schema.json','psis/topology/process_model_v2.schema.json','psis/topology_editor/static/index.html'} <= names; assert any(n.startswith('psis/topology_editor/static/') and n.endswith('.js') for n in names)", $wheel.FullName)
Push-Location ui/topology_editor
try {
    $env:PSIS_EDITOR_PYTHON = $installedPython
    $env:PLAYWRIGHT_BROWSERS_PATH = $browserCache
    Invoke-Checked 'npm.cmd' @('run', 'test:e2e')
} finally {
    Pop-Location
}
```

源码 pytest 使用显式 `src` 并验导入自当前 checkout，契约比较使用相同解释器与导入来源。安装包验证清除源码 `PYTHONPATH`，执行 isolated 导入断言，Playwright 用相同安装解释器启动回环服务，不启用 Node/Vite 开发服务。验证生产静态入口及其引用的资源均可从安装包加载，两个 Schema 可独立读取。wheelhouse 与 npm 缓存缺依赖则离线失败，回到预置阶段补齐后重新以新短目录执行。仅 E2E 测试驱动依赖 Node；被测 Python 安装包运行不依赖 Node/Vite。浏览器和服务在隔离模型根、脱敏配置下运行，拦截并记录任何外部请求。

证据单列第一批五文件基线 217 项（以复审冻结记录为对照，按测试 node ID 归账，即使同文件增加第二批用例也分别计数）、第二批新增 Python/HTTP、Vitest、Playwright 各自的测试数及结果，以及默认跳过的 `test_cache_query_live.py`（真实 PG 冒烟需显式 `--live-pg`）。保留完整退出码、输出和跳过原因，附 wheel 与冻结 SHA-256、模型/修订/设备、UI 操作与请求记录。用 [项目 README](../../README.md)、[第一批三次整改复验记录](psis-P1-模型格式与升级-三次整改-复审_codex_20261226.md) 和 [E3 验收](PSIS_Process_Model_Editor_E3_Spec.md) 对账。

### 7.4 首版与核对流程用例继承表

A 编号取 [E3](PSIS_Process_Model_Editor_E3_Spec.md) §5.1–5.2，RC01–RC06 取 [确认优化 V0.1](psis-工艺模型编辑器-确认流程与证据体验-优化_V0.1.md)，单击及后续用例以 [确认优化 V0.2](psis-工艺模型编辑器-确认流程与证据体验-优化_V0.2.md) 为准。既有证据中 1.0 只读或冻结重放仍使用原格式，写入覆盖使用等义 2.0 夹具。

| 原用例 | 第二批处置 | B2 与必留证据 |
| --- | --- | --- |
| A01 | 继承 | 02、19、20。精确空格标签、PLC 回退、去重保序、非法键和缺标签 |
| A02 | 继承 | 02、13、17。改名、移组、保存重开按 ID 对账 |
| A03 | 继承 | 02、04、09。脱敏 98／99／97、枢纽交集、改键复算及容量待核 |
| A04 | 继承 | 02、06、09。合拆、同节点／跨节点重叠、范围外归属冲突阻断两类发行 |
| A05 | 替换物理通道判据 | 03、19。旧同通道异用途合为单边多用途；只有各自实体证据明确才保留平行边。方向、跨线、返修、撤销定位及稳定边键继续核对 |
| A06 | 替换许可与范围模型 | 03、04、06、07、08、10a、10b、14。四态、未核端点、候选、正常退核与独立静态冲突；旧冻结按原许可重放 |
| A07 | 继承并扩展 | 01、02、12、13、14、16、18。过期写、悬空、组环、坏稿/备份/计数器、恢复令牌失效、归档原字节与超时核实 |
| A08 | 继承并扩展 | 12、16、17、18。差异、重开、显式重建、恢复后历史待核及旧冻结原字节 |
| A09 | 继承并扩展 | 04、06、07、08、14、16、17、20。范围准入、原稿冻结、`SOURCE_ALIAS` 等安全诊断、下载原字节、并发、失配及独立重放 |
| A10 | 延后现场验收 | 用户按 E3 §5.2 实操与 P1 正式现场取证。工具通过不代替这项证据 |
| A11 | 继承 | 20。生产安装包、回环离线、契约、CLI 离线及各层测试 |
| A12 | 继承 | 02、03、14、19。节点/组同 ID、折叠和原边、底图调整及兼容故障降级 |
| A13 | 继承 | 02、09、17。设备映射三态、容量未知及设备源字节 |
| A14 | 继承工具投影，正式现场取证随总体计划 | 19。全车间候选与 C01–C09 及四组基准角色对账，缺项可定位；候选许可空 |
| RC01 | 继承 | 01、06、09。保存待核物理图、候选空及设备归属冲突 |
| RC02 | 继承 | 11、17。共用资料、逐项例外、证据去重与重开 |
| RC03 | 继承 | 09、11、13。缺资料／工况／依赖、退核与取消 |
| RC04 | 替换确认载荷 | 11、12。资料先保存，同批依赖、部分成功、范围保真 |
| RC05 | 替换范围与基准契约 | 06、18。显式选入 13 组，换工况或日期触发相应退核、候选及清空 |
| RC06 | 替换许可模型，保留旧冻结重放 | 04、07、08、10a、14。停喷等限制的正反例及冻结完整性 |
| RC07 | 替换为两阶段确认契约 | 11、12、16。一写或两写，触发门控时停止后续确认 |
| RC08 | 继承 | 11、19。单独面板、逐证据、依赖加入及移除 |
| RC09 | 继承 | 11、19。跨区、返回、输入与会话隔离 |
| RC10 | 继承 | 11。空行、半条、例外、清除及顺序 |
| RC11 | 继承 | 11、16。保留既有值、显式覆盖及不可操作的按钮状态 |
| RC12 | 替换为完整键退核 | 11、13、17。关联退核、实际提交集合、原范围收缩 |
| RC13 | 替换撤回载荷 | 13、16。撤回仅一次写入、多跳、取消、重复保护 |
| RC14 | 继承并扩展 | 11、12、16。乱序、键的等量变化、设备和无效载荷 |
| RC15 | 继承并扩展 | 11、12、13、16。记录请求次数、两次写之间漂移、结果待核与再核实 |
| RC16 | 替换 2.0 编辑契约，旧格式只读重放 | 04、06、14、18、19。快捷键、候选、工况、停喷、两版冻结和原字段保真 |

## 8. 追溯、接口契约与现场核实

### 8.1 追溯

| 条款类别 | 来源 | 本稿落实与验收 |
| --- | --- | --- |
| 已确认决策 | [P1 总体 SPEC V0.2](psis-P1-spec_V0.2.md) §2–3、§5–6、[架构 V1.1](../psis-工艺模型领域概念与架构-扩展_V1.1.md) §4–6、§8–9，以及主线程交付的 PSIS 方案主线已确认口径 | 节点方案 B、连线方案 A、用途与独立限制、三线及盘点、D3/D4、PVC 和实物适配、1.0 只读与显式升级。B2-01–10、14–15、18–19 |
| 已确认交互 | [首版编辑器 V0.3](PSIS_Process_Model_Editor_Spec_V0.3.md) §2、§6、[确认流程 V0.2](psis-工艺模型编辑器-确认流程与证据体验-优化_V0.2.md) §2–6、[E2](PSIS_Process_Model_Editor_E2_Spec.md) §3–5、[E3](PSIS_Process_Model_Editor_E3_Spec.md) §2–3 | 单/批共用资料、一次点击的连续确认、撤回一写、许可/冻结入口和会话核实。2.0 用操作键替代旧确认载荷和直接改已核状态。B2-11–16、20 |
| 工程约定 | [第一批详设 V0.3](psis-P1-模型格式与升级-spec_V0.3.md) §2–7 与本文 §2–6 | 保真状态与历史、回执计划、过期隔离、诊断投影、候选范围序列化和离线取证。B2-01、06、12–18、20 |

### 8.2 第二批接口与前端接缝验收契约

| 项 | 第一批实装事实 | 第二批验收条款 |
| --- | --- | --- |
| 1 · 有效核对键 | `validate_model_v2` 局部计算 `effective_keys`，旧回执只给规范稿、清单、许可等结果 | 同一次可信 2.0 校验透传至 `ValidationState.effective_review_keys: ObjectKey[] \| null`，已验证冻结重放透传至 `ReleaseState.effective_review_keys: ObjectKey[] \| null`。排序用 `object_key_order` 的规范完整键顺序。未核验、输入阻断或 1.0 为 null，可信空集为 []。仅证明对象自身资料、工况和可解析归属有效。动态先决、范围闭合及许可另取服务端回执。缺字段禁止客户端自行推算有效授权。字段不写入 DraftV2/ReleaseV2 或内容摘要。B2-01、02、04、14 |
| 2 · 核对与范围先决 | `direct_scope_dependencies_v2`、纯确认的核对先决和 D4 路径分别计算，现有路由可给出保存后精确资格 | 依模型显式引用提示，动态资格用纯预览与回执。按 §4 的 S/C/P/A、最终 N、实际提交 T、拒绝组及回执分组验收。脏稿先显示拟确认，确切资格在普通保存后以现有 validate 核实，沿用现有路由。B2-10b、11 |
| 3 · 视图缺值与局部结果 | 草稿加载的 `DraftState.permits` 从 `review_result.permit_after` 投影；新建通常为空。正常 2.0 恢复成功走 `_preview`，通常已有当前许可。输入结构失败可空 | 明确区分缺值（待校验）、合法业务空集（候选）、全局失败（确认范围成员全空）和可见的局部决策。全局失败可保留局部 passed 作见证。发布判据取服务端 `ExportPreview.can_publish`，零成功的视图和门控按 §2.3。B2-06、10a、12、14 |
| 4 · 嵌套诊断安全展示 | 第一批外层问题及发布清单已有 `safe_issues` 投影，嵌套诊断与冻结许可路径需要覆盖 | HTTP 层递归清理 `DraftState`、`ValidationState`、`RecoveryState` 的 backup 和 rebuild_preview、`ExportPreview`、`ReleaseState` 及错误中的内嵌展示副本。覆盖外层问题/清单，`review_result.issues`、`permit_before/permit_after/permits[].decisions[].reasons`、`storage_exits[].reasons` 及 `release_view.freeze.permits`。按 `safe_issues` 规则统一清理 `message/suggestion/source_paths/path` 等诊断文本，对敏感内容用安全模板或脱敏，保留完整键、理由码、安全可定位指针及有序见证。冻结响应的顶层 `permits` 与 `freeze.permits` 共享同一安全投影；校验输入、冻结原件、内容摘要及附件原字节保持原数据。前端按文本渲染。B2-20 HTTP 注入逐条对账 |
| 5 · 联合契约与升级绑定 | `check_contract.py` 现从 1.0 Schema 及 OpenAPI 生成，`binding` 在 OpenAPI 为开放字典，应用层严格校验 `UpgradeBinding` | 按 §2.1 生成两版文档、路由与可达联合类型。OpenAPI 的 `UpgradeApplyRequest.binding` 引用 `UpgradeBinding`，运行时校验与错误优先顺序依 §6.2 和既有实现。旧 `confirm` 仅属 `SaveModel`，不在 `EditModel`。B2-01、12、15、20 |
| 6 · 列表、1.0 许可与第三批挂接 | 草稿列表和按确定修订读取冻结件；1.0 草稿许可需现配，冻结重放独立；结构检查保证第三批对象和反向引用一致 | 复用既有列表及冻结查询，发行范围选择由原模型 ID/修订入口承担。按 §2.1 仅通过统一核对面板维护第三批通用元数据，保真所有业务字段和版本。1.0 现配缺失时草稿只查可读物理资料，可信冻结仍可看许可。B2-14、15、17、18 |
| 7 · 同修订可信历史变化 | 发布可在草稿修订保持原值时改变可信历史，原 E 只绑定草稿修订和现配摘要 | 沿用第一批锁内复算及回执差异门控。实际保存回执与前置预览有差异时，显示实际已存状态并停止后续确认。写请求按既有 E，无额外历史指纹绑定。同修订并发发布见 B2-16 |
| 8 · 差异完整身份 | 旧 `Comparison` 只提供 `object_type/object_id/affected_ids` 聚合，`ReviewResult` 已有完整键 | 仅展示投影增加 `ObjectChange.key: ObjectKey \| null` 与 `Comparison.affected_keys: ObjectKey[]`，保留兼容字段和持久模型。按 §2.3 处理无法唯一识别的旧回执，优先按 ReviewResult 与新键定位；禁二元组覆盖。B2-16、17 |
| 9 · 零成功、恢复及创建 | PUT 零成功强制归一化且 `opening` 为假；恢复令牌和预览可空。`restore_backup` 绑定实际备份字节，`rebuild_baseline` 的外层 `previous_bytes=null`，备份和发行历史在锁内重读。可信残余计数器可能提升首次普通创建的修订 | 按 §2.2–2.3 和 §4.2 分流，B2-01、12、14、16、18 断言原件及界面门控。创建待核区分 404 无目录、409 缺稿、损坏稿及已有历史或不可比基线。恢复按动作分别覆盖绑定项变化导致令牌失效，以及重建令牌仍有效而锁内历史重算改变实际边界来源修订、验证状态或范围。后者以实际新修订重新展示并停止依赖旧预览的后续操作。备份恢复按实际验证状态展示待核候选或继承的可信确认及许可 |
| 10 · 双版本冻结展示 | 旧 `VersionViews.tsx` 暂改冻结文档类型为 draft | 按 §5.3 使用双版本只读适配器，保留文档类型、原许可和冻结字段，底图独立降级。B2-14 |
| 11 · 两处候选范围入口 | 旧 `Inspector.tsx`、`PublicationScope.tsx` 各自清空旧三组 | 两处共同迁移至 §5.2 的 13 组完整转换。B2-06 |
| 12 · 历史与结构原子操作 | 旧 `history.ts` 只抽取旧编辑对象，`graph.ts` 按旧形状创建及删除 | 按 §3.4 覆盖全部 2.0 可改对象、出路和引用的单次原子编辑及撤销，保留第三批业务字段与服务端授权边界。B2-02、03、13、17 |

项 1、4、5、8 属于只读 HTTP 投影或生成契约，沿用现有持久模型及写路由。接口实现依据 [service.py](../../src/psis/topology_editor/service.py)、[validation_v2.py](../../src/psis/topology/validation_v2.py)、[review_v2.py](../../src/psis/topology/review_v2.py)、[storage.py](../../src/psis/topology/storage.py) 及 [errors.py](../../src/psis/topology_editor/errors.py)。

### 8.3 待现场核实

- **待现场核实**　用户最终拓扑及来源、首轮正式范围、面漆三线暂存边界和真实出路、PVC 各炉的 C/D、实物在位及移出证据、旧平行通道的实体区分、主车间与 Bypass 41 的正式起点、入口和分流，正式交付测点及设备取法、实际车型和载具适配及基准切换责任。缺项以待核及诊断呈现。隔离夹具可完成工具验收。[P1 总体 SPEC](psis-P1-spec_V0.2.md) §5–6 · [E3 规格](PSIS_Process_Model_Editor_E3_Spec.md) §4–5
- **追溯入口**　项目业务裁决见 Basic Memory《PSIS-油漆车间智能排产系统-方案主线》，阶段状态和复审记录由主线程按 [PSIS 子项目指引](../../AGENTS.md) 登记。

## 版本记录

| 版本 | 日期 | 内容 |
| --- | --- | --- |
| V0.3 | 2026-12-27 | 依 [V0.2 独立复验报告](psis-P1-画布核对与发布-V0.2-复审_codex_20261227.md)定向修订。补齐普通创建缺稿 409 的待核退出，按动作区分恢复令牌绑定与锁内历史重算，拆分 D3 三条恢复验收，修复确认计划表格，落实 PowerShell 逐命令退出码门控及离线环境防护 |
| [V0.2](psis-P1-画布核对与发布-spec_V0.2.md) | 2026-12-27 | 依[独立复审](psis-P1-画布核对与发布-V0.1-复审_codex_20261227.md)修订。固化零成功和对账、第三批通用核对字段、完整键和安全投影、确认计划、创建恢复升级分流、D4 专项以及可复跑离线验收与继承表 |
| [V0.1](psis-P1-画布核对与发布-spec_V0.1.md) | 2026-12-26 | 第二批详设初稿，接入双版本前端、画布与核对、许可和发布、隔离升级，列明接口补齐及离线验收 |
