# PSIS P1 第一批工艺模型格式、升级与静态保护详细 SPEC

> owner: psis_spec_writer

**V0.3 · 详细设计修订稿 · 2026-12-26**

## 1. 交付范围与依据

交付 1.0／2.0 严格版本分派、2.0 JSON Schema 和同源 Python 校验、独立对象核对和范围闭合、基准静态检查、草稿退核、确认发布与冻结重放、1.0 到 2.0 的显式隔离升级。用本机服务或 Python 调用完成全部验收，样例、设备替身和变更均位于隔离目录。

| 消费方 | 接收的第一批产物 | 后续实现及验收 |
| --- | --- | --- |
| 第二批 | §2 对象及范围键、§3 判定、§5 服务和结构化回执 | 画布、1.0 只读打开、升级交互、单独和批量核对、撤回预览、范围选择、发布。用第一批离线夹具即可接通 |
| 第三批 | 版本化规则、适用性、清单及资源的严格承载、引用和冻结 | 清单刷新、文件和手工录入、共用规则和资源编辑、影响预览。复用首批依赖和重放契约 |
| 第四批 | 已验证冻结输入、逐用途许可及见证、设备归属、规则依赖、出路准入状态 | 实现位置判定、`VehicleState`、指定路线与自动寻路、运行时约束和单车前置条件 |
| 第五批 | 本批 Schema、隔离样例、版本回归和复跑证据 | 与后四批交付合并做综合离线及发包验收 |

现场建模选源、真实迁移及发布、PG 读取、运行模式和开停计划计算、现场 A10、P2 库存事件及 P3 产能求解按总体规格推进。基准许可是静态上限，单车及资源执行资格由后续批次判断。[P1 总体规格 V0.2](psis-P1-spec_V0.2.md) §1–6 · [工艺架构 V1.1](../psis-工艺模型领域概念与架构-扩展_V1.1.md) §3–12 · [PSIS 词汇表](../../GLOSSARY.md)

## 2. 模型文档与引用

### 2.1 版本、身份和共用字段

文件为 UTF-8 严格 JSON。版本先于业务解码分派。`schema_version` 必填字符串，仅接受 `"1.0"` 和 `"2.0"`。缺失或类型错误报 `FORMAT_INVALID`，不支持的字符串版本报 `VERSION_UNSUPPORTED`。1.0 严格接受原 Schema，注入任何 2.0 字段均报 `FORMAT_INVALID`。旧 JSON Schema 与原校验、图投影、复算诊断、排序和外部提示例外保留。1.0 的打开、已存冻结重放和下载为只读，普通编辑、确认、恢复改写和重新发布返回 `MODEL_READ_ONLY`，入口指向显式升级。先诊断文件版本及格式，再判断只读。直接改版本字段仍走严格结构校验。

2.0 继承 E1 的 `document_type`、`model_id`、`name`、`revision`、`updated_at`、`device_sha256`、`device_index`、`nodes`、`edges`、`groups`、`mappings`、`excluded_keys`、`scope`、`baseline` 与 `layout` 的字段和约束。发布件沿用 `published_at`、`checklist`、映射 `resolved_keys`，另加 §5 冻结元数据。`node.kind`、`group_id`、`line`、`edge.kind`、方向与映射字段沿用原契约。草稿禁止出现 `freeze`、`published_at`、`checklist` 或任一映射的 `resolved_keys`，发布件则均须提供。`route_status` 增加 `purpose_restricted`。服务端根据可信设备读取生成摘要、索引及解析键。`layout` 与业务 ID、设备 `(plc, tag)` 分开。禁止在同一方向从用途差异衍生第二条物理边。反向按独立边核对。新建同向平行边须在各边提供实体路径取证，能区分通道、移载路径或端点及站序。旧平行边处理见 §6。

下列字段名、类型和受控目录为首批工程约定。字段均必填，标明可空者显式写 `null`。空默认指服务端创建时填 `[]`。对象封闭，动态布局字典仍按 E1 约束。拒绝重复 JSON 键、未知字段、未知闭集值、非有限数字和类型转换。ID 和代码为非空白字符串，取原值，不裁剪、不折叠大小写。对象 ID 稳定且不回收。`Evidence` 为单个 `{source,version_or_date,locator}`，三个值均为非空白字符串。`Evidence[]` 为证据数组。`VersionRef={id,version}`，`version` 为正整数。`PurposeKey={edge_id,purpose}`，`purpose` 见下表。`ObjectKey` 仅接受下表所列核对对象及 E1 的 `node/edge/mapping`，普通键为 `{type,id}`，`purpose_permission` 增必填 `purpose`、`rule/catalog/resource` 增必填 `version`，其余键拒收这两个附加字段。跨类型或跨版本不匹配，引用及选择集合按完整键去重。引用不存在报 `REF_MISSING`，已声明但待核、缺证或未选按 §3 分别诊断。历史记录中的对象键和引用按其历史身份解释。

### 2.2 2.0 数据结构

每个核对对象继承 `review_status: draft|confirmed`、`owner: string|null`、`effective_from: YYYY-MM-DD|null`、`context: string|null`、`evidence: Evidence[]`。创建预填 `draft`、`null` 和空证据数组。有效核对要求服务端确认、非空白责任人、至少一条可定位的非空白来源与版本证据、`context == scope.context`、真实有效的当地生效日 `<= scope.as_of`。已核明确禁行仍可保有已核身份。附注、历史证据、迁移差异和展示标签没有授权效力。已核不适用、已核不限、已核范围中指定的生产、暂存和通过各有适用对象及证据。

| 字段与对象键 | 业务字段、引用及初值。以 `[]` 标记的集合均为顶层字段，除非明确指定其父对象 |
| --- | --- |
| `nodes[].process_section_id` | 工段 ID 或 `null`。工段登记在 `process_sections[]`，每项 `{section_id,name,kind}`，`kind` 取 `pretreatment_e_coat/pvc/topcoat_main/topcoat_bypass_41/other`。引用及作用范围依据已核对象确认，工段条目本身随稿保存。空值用于尚未归定或纯逻辑节点，需工段的作业或规则进入范围前须补齐 |
| `capabilities[]`，`capability` | `{capability_id,node_id,kind,operation,step_codes,rule_applicability_ids,resource_refs,exit_paths}`。`kind=operation/storage/transport`。`operation` 为 `electrocoat/spray/dry/sand`，仅 `kind=operation` 时为非空，其余为 `null`。`step_codes: StepCode[]`，作业可在未核稿填空，非作业填 `[]`。仅 `storage` 填出路，其余 `exit_paths=[]`。同节点同一具体作业、暂存和输送能力各至多一项。资源引用为 `VersionRef[]`。实物暂存须有 `mapped` 与有效映射及物理适配声明。 |
| `edges[]` 扩展 | `rule_applicability_ids: ID[]`、`resource_refs: VersionRef[]`，为整边共用约束。通用 `allowed` 用 `production_capability_ids/storage_capability_ids/transit_capability_ids: ID[]`，分别登记实际用途能力，其他父边状态三个数组均为空。生产区间及入口通过关系和角色定位。`channel_identity` 可空，非空为 `{channel_id,station_sequence,evidence}`，分别为受证据支持的稳定实体通道标识、按走行顺序的站点代码数组和单个 `Evidence`。允许无站序但可定位实体路径的证据。并行通道不可仅以不同 `channel_id` 主张独立，见 §4.3。 |
| `purpose_permissions[]`，`purpose_permission` | `{edge_id,purpose,route_status,capability_ids,rule_applicability_ids,resource_refs}`。后三个字段分别为 `ID[]/ID[]/VersionRef[]`。用途枚举 `production/storage/transit`，子项四态 `unknown/conditional/blocked/allowed`，初值 `unknown`。键为 `(edge_id,purpose)`。父边 `purpose_restricted` 时子项可单独生效。其他父边状态保留历史明细，用于追溯。确认范围只能激活受限父边下的子项。生产进入作业节点关联本次目标作业；本轮生产在中间段经输送或调序节点时关联本地输送能力并依 §3.3 闭合下游作业区间。暂存关联目标暂存能力，通过关联实际输送能力。父边共用依赖与本项独有依赖分别解析，同一依赖只计算一次 |
| `production_sections[]`，`production_section` | `{production_section_id,process_section_id,operation,step_codes,line_policy}`。标识可连续核对的本轮生产区间，`line_policy=same_line/local`。主车间面漆及 Bypass 41 强制分别使用同线检查，其他工段可依已核本地区间规则使用 `local`。工段 ID、`operation` 和 `step_codes` 按能力字段约定。核对须明确非空作业和工序。`local` 仍查本地起点、入口和路径。面漆专属不适用于其他工段时须以已核规则记录 |
| `baseline_roles[]`，`baseline_role` | `{role_id,kind,production_section_id,node_id,edge_id,mapping_ids}`。`kind=production_start/spray_production_entry/delivery_point`。起点指本轮上游锚点及区间，`edge_id=null`。入口指定区间、真实入边及目标喷涂节点。交付测点用正式下线节点，`edge_id`、`production_section_id` 为 `null`。`mapping_ids: ID[]`，关联键须属该节点。交付角色在 `mapped` 时须有非空测点映射，在 `boundary + not_required` 时可为 `[]`，但须有可定位的正式下线站点或事件及其业务角色的已核证据。仅有免绑声明、出环、下线延续或总装交接证据均不足。`pending` 不准确认该角色。起点由 `baseline.pre_start_ids` 登记，范围见 §3.3。[E3 覆盖表 C09](PSIS_Process_Model_Editor_E3_Spec.md#L120) |
| `production_relations[]`，`production_relation` | `{relation_id,production_section_id,edge_id,kind,rule_applicability_ids}`。`kind=forward/sequencing/same_round/return_or_transfer`。前三项是同轮正向、调序及喷涂后续分段，允许经过工艺主类型为 `transfer` 且只有输送能力的中间节点。按已核区间、生产关系与目标入口联系下游生产作业。第四项保留回流或跨区转运及换轮依据，不能充当本轮供喷路径。`edge.kind` 用于画布分类。按区间、边、关系检查唯一和端点可用性 |
| `baseline` 扩展 | `conditional_purposes: PurposeKey[]`，为对级独立待核。整边 `conditional_edge_ids` 及其他 E1 清单沿用。两级限制随范围冻结，检查效力独立于对象是否入选。 |
| `pvc_oven_modes[]`，`pvc_oven_mode` | 顶层对象 `{node_id,configuration,rule_applicability_ids,exit_paths}`，以 `node_id` 为键。`configuration=normal/C/D`，其余数组见适用性与出路节。目标须在 PVC 工段且登记 `dry` 能力，否则 `FORMAT_INVALID`。已核 `normal` 只核定配置，生产仍核烘干能力和进入许可。 |
| `rules[]`，`rule` | 每项 `{rule_id,version,source_kind,source,kind,definition}`。`source_kind=local/shared`，分别为本模型现场规则与可多处引用的共用规则，`source` 为单个 `Evidence` 或 `null`，单独描述规则来源，和核对人提供的 `evidence[]` 独立，确认须非空。`kind=set/condition`。`set` 记录维度、集合声明、代码明细和可选的覆盖域，见下。`condition` 以声明键、可定位依据与明确对应约束记录非集合条件，按下述结构核对。逻辑条件尚无可执行证据时保留待核。版本间可并存，发布冻结实际引用的精确版本及内容 |
| `rule_applicability[]`，`rule_applicability` | `{applicability_id,target,process_section_id,production_section_id,operation,step_codes,condition_key,status,rule_ref}`。`target` 是能力、边、用途、角色、生产关系、PVC 烘房配置或共享资源的 `ObjectKey`。`condition_key` 为下述受控键。工段、区间、作业字段在该目标不适用时可空，`step_codes` 可空数组。`status=applicable/not_applicable/pending`，默认 `pending`。`applicable` 要有存在的版本化 `rule_ref`，其字段类型为 `VersionRef` 或 `null`。`not_applicable` 要有明确不适用的对象、条件和证据，`rule_ref` 可以为空。适用性记录须与目标、工段、区间、作业和工序相匹配，空值无全局通配效力。去掉适用性记录或改变指向会触发退核 |
| `catalogs[]`，`catalog` | `{catalog_id,version,kind,source,items}`。`kind=body_type/color/carrier_type`，`source` 为单个 `Evidence` 或 `null`，单独描述来源，确认须非空。`items` 每项 `{code,label,source_kind,source_missing}`，其中 `source_kind=source/manual`，`source_missing` 布尔值，默认 `false`。精确代码在一个版本及类别内唯一。禁止清单的补集域须有明确代码集合与清单版本。规则内容以精确代码、已核域和规则版本解释 |
| `resources[]`，`resource` | `{resource_id,version,name,kind,targets,metering,rule_applicability_ids,position_mapping_ids}`。`kind=equipment/positions/throughput`。`targets` 用节点、边、能力或用途键。`metering` 在待核稿可为 `null`，已核为 `{kind,node_id,edge_ids}`，`kind=node/in_edges/out_edges` 三选一。节点模式 `edge_ids=[]`，边集合模式给出本计量节点及其非空同方向边集合。`position_mapping_ids: [ID]` 为空表示尚无实物位池声明；库位资源经这些映射确定物理位全集，运行时有效位须在全集内。计量位置、映射和资源引用须闭合。同一资源按资源 ID 及单次通过事件去重，运行时有效位、JPH 与时间参数独立版本化 |
| `scope` 扩展 | 保留 `node_ids/edge_ids/mapping_ids`，新增 `purpose_keys: [{edge_id,purpose}]`、`capability_ids`、`production_section_ids`、`baseline_role_ids`、`production_relation_ids`、`pvc_oven_node_ids`、`rule_applicability_ids`、`rule_refs/catalog_refs/resource_refs`，分别按对应稳定键选择。用途为 `PurposeKey[]`，版本引用为 `VersionRef[]`，其余为 `ID[]`。所有集合显式填写。候选全部为空。确认范围须至少选入一个节点 |
| `migration` 与 `baseline_boundary` | `migration` 正常新建为 `null`，升级由服务端按 §6 生成且只读。`baseline_boundary` 采用 §4.3 的受控结构。新建无历史依据时 `source_revision=null`、`entries=[]`，工况和日期取新草稿基准，首次重开仍为该状态。边界来源按 §4.3 确定。历史对象键可指已删除的对象，仅按历史条目和证据核查，现行范围和依赖键仍须引用现行对象。提交方不可改写，冻结保存这一可信记录 |

`set` 的 `definition` 为 `{dimension,declaration,codes,complete,unlisted_denied,coverage}`。`dimension=body_type/color/body_type_color/carrier_type`。`declaration=pending/all_allowed_confirmed/allow_list/deny_list`，初值 `pending`。单维 `codes: string[]`，元素为非空白精确代码；组合维 `codes: {body_type,color}[]`，两个字段均为非空白精确代码。按单码或整对去重。`complete` 和 `unlisted_denied` 为布尔值，默认 `false`。`coverage` 为 `null` 或 `{catalog_refs:VersionRef[],codes}`，内层 `codes` 采用与外层同一数组元素类型、类别和去重规则。非空域的清单引用和代码均非空且覆盖所用类别，代码须来自这些精确清单版本。`deny_list` 可填写非空补集域，其余声明填 `null`。仅完整允许清单可声明未列即禁。禁止清单精确命中禁止，未命中限有证且在覆盖域内可用补集。缺覆盖域、适用性未核或陈旧引用待核，清单刷新不得扩域。`condition` 的 `definition` 为 `{condition_key,statement,required_inputs}`，各字段是非空白键、可核对声明和非重复输入键数组。`condition_key` 按工艺使用 `supply/storage_exit/physical_fit/interlock/operation_prerequisite/line_lock/reentry` 及集合维度 `body_type/color/body_type_color/carrier_type` 的闭集。集合适用性须用对应维度键，非集合规则使用前七项。第一批持久化结构和依赖，固定可复算的静态判据，车身条件解释由第四批接入。规则与适用性不共用核对状态。

`StepCode` 首批为闭集。`electrocoat/dry/sand` 分别对应同名作业，`pvc_seal/main_color/blacktop/respray` 对应 `spray`。PVC 涂胶用 `pvc_seal`，黑色主色用 `main_color`，黑顶用 `blacktop`，本轮返喷用 `respray`。确认作业与生产区间须有匹配工段及作业的非空明细，区间工序须由相应作业能力覆盖。新增工序码经契约版本扩展。

凡有业务效力的条件均须有与该条件对应的适用性记录。检查来源包括父边、子项、能力、角色、生产关系、资源显式引用，与工段或用途必查项。物理储存必须核实车型和载具适配，已核不限依然属于有效声明。面漆区间的同线保护、喷涂入口及起点覆盖由静态规则强制，删除规则绑定或伪写 `not_applicable` 不会免查。需以某条件执行判断、但已核对象没有足够条件明细时，必须输出相关待核项，且该条件不得成为默认允许。对未选用途的独有规则和资源不强制入范围。

最小合法候选草稿如下。节点、范围和设备表为空，示例摘要取空原字节的 SHA-256。该样例用于结构及加载器核对，服务保存仍从实际有效离线设备源生成摘要与索引。

```json
{
  "schema_version": "2.0", "document_type": "draft", "model_id": "minimal",
  "name": "最小候选", "revision": 1, "updated_at": "2026-12-22T00:00:00Z",
  "device_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
  "device_index": [], "nodes": [], "edges": [], "groups": [], "mappings": [],
  "excluded_keys": [], "process_sections": [], "capabilities": [], "purpose_permissions": [],
  "production_sections": [], "baseline_roles": [], "production_relations": [],
  "pvc_oven_modes": [], "rule_applicability": [], "rules": [], "catalogs": [], "resources": [],
  "scope": {
    "purpose": "candidate", "context": "offline", "as_of": "2026-12-22",
    "node_ids": [], "edge_ids": [], "mapping_ids": [], "purpose_keys": [],
    "capability_ids": [], "production_section_ids": [], "baseline_role_ids": [],
    "production_relation_ids": [], "pvc_oven_node_ids": [], "rule_applicability_ids": [],
    "rule_refs": [], "catalog_refs": [], "resource_refs": []
  },
  "baseline": {
    "pre_start_ids": [], "spray_ids": [], "stopped_spray_ids": [],
    "conditional_edge_ids": [], "conditional_purposes": []
  },
  "layout": {
    "nodes": {}, "groups": {}, "viewport": {"x": 0, "y": 0, "zoom": 1}, "background": null
  },
  "migration": null,
  "baseline_boundary": {
    "context": "offline", "as_of": "2026-12-22", "source_revision": null,
    "verification": "verified", "entries": []
  }
}
```

## 3. 统一静态校验和许可

### 3.1 依赖和校验顺序

结构校验先核版本、格式、身份、重复键、悬空引用、组环、设备键和安全路径。结构不可靠时停止依赖该数据的分支。可信结构上，归属、证据及范围闭合、静态基准冲突分支分别运行，汇总所有可判定诊断。全图物理 MultiDiGraph 以 `edge_id` 为边键。范围确认以显式选择为准。普通候选允许范围外待核。各发布均阻断 E3 归属错误及不可比基线。

从每个入选对象追踪必要依赖，直至闭合。边依赖两端及边共用条件。映射依赖所属节点，已映射节点反向要求选齐全部关联映射。用途依赖父边、两端、实际使用的映射、能力、角色、适用性、精确规则版本、资源及供喷关系；通用边须核查其拟授予的全部用途所需条件。生产中间段以本地输送能力及已核生产关系闭合至下游作业区间，直接进入作业节点才要求目标节点的本次作业能力。能力依赖所属节点、相关映射、适用性和资源。资源依赖计量位置及参与本项计量的引用，适用性依赖目标及需要执行的规则，规则依赖其覆盖域等实际引用的清单版本。关系依赖区间和物理边，入口、起点按 §3.3 进一步闭合。发布闭合允许相互引用，按完整对象键去重遍历。对象选中且未核、证据缺失、工况不合或生效日在未来，给出 `REVIEW_REQUIRED`，并随具体原因附 `EVIDENCE_MISSING/CONTEXT_MISMATCH` 等细项。已有对象漏选必要依赖报 `SCOPE_OPEN`。候选带任意非空范围报 `SCOPE_OPEN`。

PVC 烘房的进车拟许可和烘干作业所用配置均依赖该节点的 `pvc_oven_mode` 及其有效核对。已核配置漏选 `scope.pvc_oven_node_ids` 报 `SCOPE_OPEN`，不存在或未核报 `REVIEW_REQUIRED`。配置对象依赖所属节点和固有 `dry` 能力。对可独立判明的 C/D 硬限制继续按 §3.4 检查。

**从已存稿共同确认。** 先单独保存资料，以 `model_id,expected_revision,expected_device_sha256,confirm_keys[]` 预览及提交。服务端按下段的确认先决规则，在同一可信原稿及现配上重算请求。确认和选范围分别生效。确认成功形成下一已存修订，再另行选择范围、保存和预检。

**核对先决条件。** 每项先核自身资料、身份、外键、业务意义和 §4.3 基准约束。下表「已核」指已有有效核对或同批最终通过。「定位」核可信身份及明示关联，涉及设备时核实际归属，不要求定位对象先确认。选范围时另按 §3.1 闭合。

| 对象 | 对象先决 |
| --- | --- |
| `mapping` | 定位 `mapped` 所属节点，核设备键和归属 |
| `node` | `mapped` 须已核全部映射。`not_required` 须核免绑依据。`pending` 不准确认 |
| `edge` | 两端已核，核通道依据及整边共用条件。`allowed` 另核三用途先决。`blocked/conditional/unknown/purpose_restricted` 可按自身声明取证，不要求允许授予的能力、生产入口或供喷依赖 |
| `purpose_permission` | 父边已核。`allowed` 另需对应实际用途的先决及独有适用性。`blocked/conditional/unknown` 核自身明禁或待核声明与两端定位，不要求允许授予的能力、入口或出路 |
| `capability` | 所属节点、需要的映射、本体适用性和版本化资源已核。暂存核适配，普通盘点按 §3.4 可缺出路 |
| `production_section` | 定位工段并核具体作业、工序及线别策略 |
| `baseline_role` | 区间（有时）、节点及使用的映射已核。入口定位真实入边并核作业能力。交付测点核 §2.2 证据 |
| `production_relation` | 区间、两端与本关系适用性已核，定位物理边并核方向与区间依据 |
| `pvc_oven_mode` | 烘房节点、固有 `dry` 能力和本体适用性已核。出路分开核算 |
| `rule_applicability` | 定位目标、工段、条件及实际挂接位置。适用时须已核精确规则版本。不适用时核特定目标和条件的依据。待核只记录缺项 |
| `rule` | 核明确来源及声明依据，已声明覆盖域的精确清单版本须已核 |
| `catalog` | 核明确来源、类别和代码明细 |
| `resource` | 核计量、实际参与对象与库位集合。计量位置、参与对象和映射核定位及有效归属，资源适用性须已核 |

明禁与待核声明可以确认其记录事实，不能作为取得允许的先决。`allowed` 的先决取下节实际用途能力、适用性、资源、配置及 §3.3 的区间、角色和关系。检查只看已存未变资料，按明确请求键先检查自身资料，再迭代剔除先决不足项至稳定。仅定位的回指不产生确认环。例如可同批核目标入边及入口角色，角色只定位入边，入边则依赖已核角色。范围闭合可双向遍历。一次只确认最终合格项，失败项保留原状态并回传见证。纯确认至少一项从未核转已核才写新修订，否则返回原修订和结果回执。

**引用一致性。** 适用性以 `rule_applicability.target` 为关联依据，资源以 `resources.targets` 和精确版本为关联依据。有反向数组的对象须和依据侧双向一致。`capability/pvc_oven_mode` 以本体数组和各条 `exit_paths[].rule_applicability_ids` 的去重并集匹配指向该父对象的适用性，规则仅用于实际挂接位置，本体不隐含出路条件，出路之间也不互用。出路专用适用性只有检查该出路才使用。其他对象按其反向数组或目标侧实际挂接检查，角色等无反向数组的按目标侧查找。漏记、错挂或版本不同报 `FORMAT_INVALID`，定位两侧。按工段、区间、作业和用途计算必查条件，缺登记即待核。面漆加工分别核车型、本次目标色和车型×颜色组合。通道、移载设备及库位分别核车型和载具。同一有效版本、对象、工序、维度及条件下互相矛盾的明细报 `BASELINE_CONFLICT`，拒绝确认发布。集合维度、非集合 `condition_key` 须和适用性声明匹配。改一项用途不经共用资源回指退核其它用途。

已核 `not_applicable` 的规则跳过该条件，其他条件继续检查；已核 `all_allowed_confirmed` 仅免查该维代码明细。待核适用性、未核集合或失效证据阻止其条件获得通行资格。选入且强称已核的必要适用性失败时不得授权。候选中可保留相应诊断。刷新或修改清单、规则只影响可编辑版本的真实引用，发布按当时冻结内容解释。

### 3.2 提取拟授权与两级待核

从确认范围提取拟生效许可，先看边和子项声明，再核独立限制。对入选 `allowed` 父边提取通用及三项用途，即便该父边因未核被强选，仍检查拟授权是否触碰硬限制。入选 `purpose_restricted` 父边仅从已入选、已核的 `allowed` 子项提取对应授权。范围存在其他可诊断问题时保留这批拟授权检查。未核子项强选依 §3.1 报错。独立待核清单与整边或具体用途的拟授权重叠、通用态掩盖任一用途的限制、停喷目标取得生产或通用拟授权，均报 `BASELINE_CONFLICT`。用已核受限边仅核准暂存、同边只限制通过时，暂存可继续生效。父边 `blocked/unknown/conditional` 的历史子项不能提出许可。

未核受限子项强选只就该项报 `REVIEW_REQUIRED`，不由其 `allowed` 文本推导拟授权冲突。可从全图关系、角色或其他拟授权独立判明的冲突仍并报。例如该子项指向停喷房时，停喷硬禁始终可作为诊断或逐用途见证保留。

| 拟授权用途 | 能力及其归属 |
| --- | --- |
| `production` | 直接进入作业节点，核选中目标节点本次作业能力及适用工序。进入本轮输送或调序节点，核选中目标节点输送能力及 §3.3 的关系、起点及下游依赖 |
| `storage` | 选择目标节点有效的实物 `storage` 能力、设备归属、实物适配及相关资源。盘点与出路按 §3.4 分开核定 |
| `transit` | 选择目标节点有效 `transport` 能力及适用约束。独立、已核的逻辑交接可建模输送能力，按节点事实核免绑，禁止代填实物暂存能力 |

声明须包含匹配能力。能力缺登记、未核或没有适用证据报 `REVIEW_REQUIRED`，必要能力存在且有效但漏选报 `SCOPE_OPEN`。错误节点、作业或用途的能力不能填补所需依赖。通用 `allowed` 三项必须全部闭合，目标只有输送能力时适用 `purpose_restricted`。同一受限父边下不选的用途独有资料不进入正式闭合。

通过全局静态准入后，逐对 `(edge_id,purpose)` 汇总全部命中项，按 **排除 > 禁止 > 待核 > 校验通过** 归并。缺父边、端点、必要依赖、有效证据或归属的范围准入为排除。整边 `blocked`、受限父边下入选且依据有效的本用途 `blocked`、停喷生产、PVC C/D 硬限制均保留禁止原因。整边 `unknown/conditional`、整边或对级独立待核、受限父边下未选或未配置用途及本用途 `unknown/conditional` 增加待核原因。已核 `blocked` 子项留在范围外时也为待核，独立硬限制仍按原优先序判定。整边四态覆盖历史子项。明确禁止与独立待核可同时出现，父边范围外与停喷也可同时出现。只依据强结果生成对应视图，完整原因清单可查。未指明用途、`view="permitted"` 只取已核通用 `allowed`、范围闭合、无任一用途限制，并满足下述兼容投影条件的边。受限边全用途均获准时亦排除。许可视图保留相应的合格孤立节点。静态失败时全部许可节点和边均为空。

兼容通用投影须在三个用途上均为 `passed`，且有关条件均已核不适用、或属于已核适用且 `all_allowed_confirmed` 的集合维度。若有效条件依赖 `allow_list/deny_list`、非集合条件、计量、出路或任何旧视图无法表达的资格上限，则通用边从兼容投影排除，逐用途视图保留相应条件与见证。已核不限仅消除代码表筛查，作业必需输入仍由下游核对。

### 3.3 全图角色和供喷关系（D4）

1. 以全图显式喷涂能力的节点集合核对 `spray_ids` 双向相等，再用 §4.3 可信设施记录核对仍在册的每个喷涂设施及其对应节点。两表同时漏登、删节点或换节点 ID 仍须报告缺失的原设施及替代候选。PVC 涂胶、Bypass 41 和分段喷涂均计入。`stopped_spray_ids` 是其子集，`pre_start_ids` 与喷房分设。主车间 `sanding-1/2/3` 按本轮取证，`pre_start_ids` 重新登记 2.0 已核打磨锚点。需要线别的锚点及喷涂节点须有线别。Bypass 41 以独立线别、本地起点和入口核对，禁止使用主车间线别。角色或能力漏登、线别错缺、必需起点漏登报 `BASELINE_CONFLICT`。
2. 在全图按区间、工序及已核 `forward/sequencing/same_round` 生产关系识别每条拟生产边对应的全部本轮起点及其下游作业区间。检查对象覆盖供喷入边、喷前关系和同轮喷涂分段，含通用许可中的生产。纯调序、分叉和移载中间段凭已核本轮关系、该段所需输送能力和指向区间喷涂目标的连续路径闭合，实际进入作业节点时才检查目标作业；纯暂存、纯通过及单独登记的 `return_or_transfer` 免供喷起点检查。中间输送或调序段可只具备输送能力，随后按该区间的生产关系到作业节点；生产进入每座喷涂节点都须有已核目标作业能力及对应 `spray_production_entry`。缺角色、缺已核生产关系或必要起点无法判明报 `BASELINE_CONFLICT`。已核登记的依赖漏选报 `SCOPE_OPEN`。逐必要起点验证所选本轮生产关系、端点及拟生产边连续到受检边。下游停喷或明禁可用全图已核关系识别区间，但该边不构成范围内的生产许可路径。末段停喷不自动否决该上游中间生产段，也不为单车授予进入或加工资格。下游作业若仍拟开放，须选齐其区间关系、目标能力与入口依赖。`blocked` 边允许保留历史关系，不能组成生产许可路径；仍须核对选入的本轮关系所声明的方向与归属。喷前错接的静态检查不以下游是否开放为前提。缺项见证列出起点、缺失对象及受影响边。
3. 同线区间逐条检查已选的本轮生产关系。两端线别非空且不等立即报 `BASELINE_CONFLICT`，即使上游未选或后续喷房未开放。逐起点在本轮关系上遍历，沿 `line=null` 中间节点携带起点线别，发现异线给出从起点到首次异线节点的有序 `edge_ids`。先遍历到首喷房，同轮 `same_round` 后续段携带同一锁定继续，所有分支均检查。另从各已核喷涂节点以其自身线别检查 `same_round` 局部路径，经无线别节点仍查错接。这项诊断不替代真实起点、入口或前段路径。按区间、工序、起点和当前节点及分段遍历阶段去重，环路不无限展开。取同等见证时按边 ID 稳定排序。使用已可信、可辨识的关系做诊断，范围漏选仍应报可独立发现的错接，必要时展示全图可识别的上游见证，由范围校验分别报告遗漏。跨建筑供喷直连或经中间节点均拒绝；已核转运或换轮关系独立处理，不改写本轮锁定。

### 3.4 停喷、PVC 停烘和盘点

停喷保留固有喷涂能力、物理图和存量，只禁止喷涂与生产进入。已核暂存、通过、出路分开核对。PVC 配置 C 保留固有烘干能力，禁止烘干作业及生产进入，只核准暂存、通过及出路。向 C 授予通用或生产拟许可时，报 `BASELINE_CONFLICT`。配置 D 禁止一切新进车用途，对任何通用或分用途拟入许可报同一诊断。C 的存量可按已核出路和条件移出，D 还须有独立现场依据，明确关联实际移出边和适用条件。移出是当地存量的有向出路，不能借反向边或正常模式开关授新进车权。C/D 盘点都保留占位和未完成工序，非生产活动不生成烘干完成记录。第一批冻结约束和出路依据，第四批判单车实际可走性。

`exit_paths[]` 每项为 `{edge_ids,purpose,rule_applicability_ids,existing_stock_evidence}`。有序 `edge_ids` 非空，从该暂存或停用节点出发并连续可达已明确的区外去向。用途区分实际 `production/storage/transit`。出路状态检查边、端点及该用途在确认范围内的有效许可，逐段核方向、硬限制及相关适用性，再把时点和车辆条件交下游。可选出路缺失、未核或断链时报告待核，不把提示性出路自动升为发布硬依赖。按 §4.3 需要已核出路的旧全面禁行扩权是硬依赖，其余按本节输出出路诊断。即使配置本身已核，出路专有适用性仍须能在所用范围内验证。配置 D 的存量出路必须有 `existing_stock_evidence`，类型为单个 `Evidence`，须明确在位来源和适用移出路径。同一路径禁止解释为进车许可。该字段统一为 `Evidence|null`。无独立在位证据的 D 出路给出 `REVIEW_REQUIRED` 的移出见证，`storage_exit_status=review_required`，保留盘点资格。

`exit_paths[].edge_ids` 为无重复 `ID[]`，`purpose` 为用途枚举，`rule_applicability_ids` 为 `ID[]`。按拥有出路的 `capability/pvc_oven_mode`、本节适用入口及用途复算。有效出路无设备、方向、连续性、许可、适用性或 D 在位证据缺项，断链或反向仅为出路待核并记录逐段原因。

已核暂存能力及其余依赖齐备时，无已核移出路径仍可发布该盘点范围。暂存的基准许可与实际新增调入分开返回。按暂存能力及其对应入口输出 `storage_exit_status=review_required|confirmed`、已核移出边 ID 和原因。没有有效出路时 `storage_exit_status=review_required`，静态诊断提示盘点可用，原因含缺失出路，在后续单车入口据此拒绝新增调入；该情形自身不产生 `SCOPE_OPEN`。存在已核出路也只满足静态前提，新增调入还要满足时段、容量、互锁及路线可执行性。旧全面禁行入口拟开暂存，须先核准扩大后的基准、单独核准暂存与移出路径，缺有效出路报 `BASELINE_CONFLICT` 并继续保留旧边界。[P1 总体规格 V0.2](psis-P1-spec_V0.2.md) §2–3 · PSIS 方案主线「P1 总体规格修订的两项边界」及「PVC 烘房停烘配置」

### 3.5 失败和诊断载荷

任何范围准入失败或静态 `BASELINE_CONFLICT` 均拒绝确认发布。对本模型、修订、范围及来源（工作稿或冻结）清空通用和每一用途的节点、边结果及依赖路线缓存。缓存如存在，必须以模型身份、修订、文档摘要、范围、规则版本与投影用途隔离。有效历史冻结件按自身版本继续可重放。物理图和详细诊断继续可查。候选许可始终为空，附角色和待核清单，归属、版本和结构错误仍按 E3 拒发。合法冻结结果不受单车条件影响。

2.0 `Issue` 继承 E1 `Issue` 全字段，新增 `purpose: Purpose|null`、`version: int|null`（正整数）、`related_objects: ObjectKey[]`、`witness_edge_ids: ID[]`、`reason: string|null`，均须出现。用途、版本随可定位对象键填写，其余填 `null`，关联及见证缺省为空数组。`reason` 为判据的非空白机器键，`code` 为稳定诊断码。`path` 用 JSON Pointer 定位，空路径指根。见证按走行顺序列边 ID。排序先沿用 E1 的级别、类型、ID、路径、代码，再按用途、版本、原因、见证和关联完整键消歧。HTTP 外壳沿用 E3 `{api_version,issues,conflict?}`，版本、结构、发布准入及冻结不一致为 422，缺资源 404，过期修订、设备变更、占用目标、不可比及只读 409，I/O 或设备不可用 503。API 位置均安全投影。

## 4. 保存、退核与基准切换

### 4.1 可信差异与多跳退核

预览和保存均使用可信已存稿和同批读入的设备快照。服务端核对 `expected_revision` 和 `expected_device_sha256`，忽略编辑副本自报的已核状态、设备索引、摘要及派生结果。根据结构化业务差异，在变更前后依赖图中从变更、删除、被替换引用、作用域变动、设备归属或证据失效的对象追到所有直接及传递引用者。起点、入口或生产关系变更须追到受影响的下游生产边和用途，多起点、无线别中间节点和分段仍追踪，路径见证保留稳定 ID。共享规则、资源及计量位置追至所有受影响引用者。更改单一用途只追实际依赖它的对象。仅退出选定范围且依据未变的对象仍可已核。

直接变化及依据失效的依赖项退回 `draft` 并移出范围。进一步以依赖闭合检查剔除不再闭合的范围项；回执区分退核与仅退出范围，并列出变更前后许可。删除布局、重命名、移动、折叠和分组等沿用 E1 的无业务变更口径。工艺实体、线别、用途或计量边界的调整需按业务约束复算。真变更 `baseline.pre_start_ids/spray_ids/stopped_spray_ids/conditional_edge_ids/conditional_purposes` 中任一注册集合，清空确认范围并退核受影响对象。顺序变化不算业务变更。单独撤回起点节点或 `baseline_role` 且登记集合未变时，仅追该对象实际依赖并保留无关闭合许可。影响无法可靠界定时清空范围。工况或日期改变则所有核对对象退核并清空范围。无关且仍闭合的许可保留，范围空时转候选。普通保存保留可解析的待核稿，不允许同时确认本次业务变化及受影响对象。适用证明、确认与显式选范围成功后才恢复。

用途自身状态、证据或独有规则变更只沿真实用途依赖传播。共享资源的参与集合、计量、库位或适用性实变，沿前后两个依赖图追至实际受影响使用方。删一用途对资源的实际参与关系属于集合变化。同步整理反向索引且真实依赖不变时不退核。

### 4.2 清单及规则刷新隔离

原规则内容按 ID 与版本访问。业务内容、适用对象和版本替换进入差异及退核。已核规则引用源中缺失的代码时保留引用和旧值，标明缺失及复核影响。仅展示名变化不退核，无关精确引用不变。新代码不扩大旧规则的已核覆盖域。取消刷新或失败保留上次有效版本。任何刷新不得重写旧冻结件或采用现配补齐历史依据。第一批离线用新对象／版本替身检验引用和重放，第三批接入真实的导入、刷新编排和预览。

### 4.3 D3 适用于所有既有基准边界
新稿和既有核对范围内尚未确认的细节可以按当前基准补证。要扩大已核边界的能力或许可，须先切换 `scope.context`、保存全量退核的草稿，再用新工况的证据逐项确认、显式选范围及发布。修改日期也要全量退核，日期变化本身不提供新工况依据。扩大包括放开已明确禁止的整边或用途、扩大停喷及 C/D 的可用用途、恢复被基准停用的作业、扩大其他已核能力或资源边界。

`baseline_boundary` 在可信原稿比较时保留记录的旧限制，升级时纳入旧 `blocked` 等明确硬限制与停喷基准。允许先保存业务提案，旧限制及其来源持续随稿保留，直至切换基准并以新工况证据重核相应边界。拆分多次保存、清空再添加旧对象、改名、换模式、或仅改日期均不清除待重核状态。仍试图在旧工况或缺新工况证据的情况下确认扩大后的授权时，返回 `BASELINE_CONFLICT`，附旧限制、新拟授权与待重核对象。边界变化由服务端在可信差异和确认时记录，不接收客户端提供的覆盖值。后续批次的生产模式、运行模式和开停计划只对已核结果求交并可在该边界内恢复，不能写入基准授权或把 C/D、停喷变成正授权。

`baseline_boundary={context,as_of,source_revision,verification,entries}`。`context/as_of` 记录可信基准，`source_revision` 为本模型正整数修订或 `null`，升级源身份见 `migration`。`verification=verified/review_required` 区分可信基准与 §5 无法核实的恢复基准。正常新建及升级候选初值 `verified`。每条记录 `{subject,identity,limit,evidence,successor_keys,replacements}`，`subject` 和 `successor_keys` 分别为 `ObjectKey` 和 `ObjectKey[]`，`evidence: Evidence[]`，后继按完整键稳定排序。`replacements[]` 为服务端写入的核销凭据，每项 `{context,as_of,revision,key,purpose}`，依次为非空工况、基准日期、正整数确认发行修订、后继 `ObjectKey` 及用途或 `null`。`null` 只用于非按用途的设施能力、角色或资源等上限替代。多个用途分别登记。

**基准来源修订。** 文档的 `revision` 标识当前已存文档，`baseline_boundary.source_revision` 记录实际证明所采用边界的本模型修订。首次建立或补入已核边界时，若证据由本次提交确立，则在同一次成功提交中以其实际分配的修订记录来源。若证据来自已存可信草稿或已独立验证的发行，则采用该证据的实有来源。没有本模型可信来源时保留 `null`。只改名称、布局或其他未改变边界依据的内容时沿用原来源。草稿中的来源字段不能自证，分配新修订和计数器跳号均不能补足证据。恢复与重建按 §5 核证来源。

预览可给出拟议边界及其影响，来源字段仅引用已有可信证据，不预填拟分配的新修订。成功提交的草稿、实际回执和重开工作副本在所见设备、历史发行及诊断证据一致时具有相同边界。变化后重新计算仍须追溯到实际可信证据。

| 子结构 | 封闭字段 |
| --- | --- |
| `identity` | `{node_id,device_keys,from_id,to_id,from_device_keys,to_device_keys,channel_identity}`。节点定位键均为 `ID` 或 `null`，设备键集合为 E1 `DeviceKey[]`。设施用节点及其可信键，边或用途用原方向及两端可信键，可附 §2.2 通道取证。无实物键时用原节点 ID 和可定位设施证据。未使用项填空数组或 `null` |
| `limit` | `{kind,context,as_of,value}`。`kind=route/stopped_spray/capability/role/pvc_oven_mode/resource/rule/rule_applicability`。`route` 的 `value={route_status,purpose}`，状态为四态或 `purpose_restricted`，`purpose` 为用途或 `null`，对应原整边或单用途。`stopped_spray` 的 `value=true`。其余 `value` 分别为对应 §2.2 完整已核能力、角色、配置、资源、规则或适用性对象的快照。工况与日期为该条原依据。快照内对象引用是历史身份，无现行外键要求 |

在可信已存原稿的已核状态或已验证发行中捕获有效边界，限制和已核上限写入后须跨草稿修订保留。迁移只继承 §6 的旧硬限制，普通未核提案不生成新明禁边界。比较节点或设施时先用稳定 ID、可信设备归属及已核取证定位。对被移除、替换、变更或新增平行候选的原通道，以匹配原端点的节点集合追踪同向路径，检查原实体通道、路径边和站序证据。可用从原起点正向可达与从原终点反向可达的边交集找候选，按有向方向遍历去重。原对象稳定身份及实体未变时直接继承；改号、拆边或平行路径只有证据证明同一实体通道才判定替代关系。可达但证据不足仍为可能替代，受影响拟许可退出并报 `REVIEW_REQUIRED`。有独立实体证据且能区分原路段时，按新通道正常核对。候选替代未澄清前，不能靠改 ID、改工段、删后重建或插节点绕过。原限制与拟授权可判为冲突时给 `BASELINE_CONFLICT`，附原键、后继键及有序边见证。

原条目一直保留。扩权对象经过新工况的明确核对、原限制与新键对应关系已有证据、所选范围闭合且全局静态校验通过时，才可替代对应限制。旧全面禁行改为暂存还须有独立已核出路。单项资料确认可以先保存，若确认发布时出路仍缺，报 `BASELINE_CONFLICT`、许可全空。同工况仅改配置值、改日期、普通保存或只核能力均不能替代旧限制。

确认发布只从指定可信已存修订取材。在确认冻结件中，就该修订实际通过的每个替代对象和用途增写其 `replacements` 项。整边明禁开放暂存只登记 `purpose=storage`，生产及通过仍受原限制。冻结重放以同一修订冻结的工况、范围、对象、关联和出路独立重算本次新增核销项。历史项保留来源修订，在后继稿中仅对匹配工况、后继实体及所核用途有效，现行范围、核对依据和适用条件仍须成立。保存、重开与恢复采用同模型最近可信已存基准，合并可重放确认发行的累计限制与核销凭据，按修订顺序确定有效限制。新工况发行成功后，布局编辑或恢复该已核范围的编辑资料，均沿用已证明的授权边界，原工况的同一用途限制不会在该工况重新生效。已核范围缩小或单项凭据失效仍按 §4.1 退核，凭据不单独授予许可。

## 5. 存储、服务与冻结

沿用 E1 受控目录、`draft.json`、`previous.json`、`revision.counter`、`releases/<revision>.json`、恢复证据及模型写锁。写入先暂存、刷盘并回读。发布在同一锁内读取可信已存稿、设备及计数，最终提交前再核验设备。修订单调递增，可跳号。发布使用指定已存修订，原子可见且不可覆盖。回执结果未知时走 E3 重开核实。

2.0 沿用 E3 按原字节 SHA-256 的不可比基线记录。`incomparable-baselines.json` 已标记、同设备摘要异索引、账本不可读／不可安全登记或计数器损坏，按操作阻断草稿核验、普通写入、确认、恢复、发布和当前许可。不可安全登记的发现留作本进程待登记标记，登记故障解除前，采用同模型可信历史的这些入口继续执行失效闭合。直接调阅冻结件按本节原字节隔离条款。原字节角色互换、改现配、刷新和重启不解除标记。不可比字节只按 E3 显式重建，通过对账、全量退核和清范围形成新基线。备份恢复要求可比、未标记。只读 1.0 和升级预检只读已有标记，任何新增持久诊断只能写入获授权的 2.0 目录。[E3 §2–3](PSIS_Process_Model_Editor_E3_Spec.md) · [E3 存储实现](../../src/psis/topology/storage.py#L334)

恢复和重建锁内核准最近可信已存基准。读取、校验可用的当前稿与备份，扫描同模型发行并按修订从高到低独立重放，校对路径身份、修订、字节标记和基准有效性。以最高可信的已存基准及其累计限制、已核记录为依据，后续有更高可验证发行则同时核准所证明的限制。备份只提供待恢复的可编辑内容。若可信稿或同修订已验证发行给出较新硬限制，则继承、剔除受影响范围并退核，禁止恢复后在同工况重新打开该限制。若有更新修订的损坏发布、标记或其他已存证据且无法以同修订或更高可信件覆盖，基准无法证明。当前稿缺失或损坏且无法核实修订时，用计数器给出可能的上界。高于可证明基准则仍有未能核实的当前稿，同修订可信发行可作证。当前稿完好可信时，计数器单独领先且无损坏或更高已存证据，只表示分配号可能跳过。

基准无法证明但可结构恢复时持久化 `verification=review_required`，清空范围，可能扩权对象退核，回执 `REVIEW_REQUIRED` 及不可证明来源见证。该标记跨普通保存保留；可能扩权的对象在可信现行基准证据或新工况按 §4.3 重核前不进入确认许可。坏计数器或坏标记保护优先，E3 禁写条件继续生效。

恢复或重建提交更高文档修订时，保留能够验证的基准来源。已知较新稿失信且仅有可信的较早依据时，记录仍可核实的来源及基准待核状态。例：修订 3 的当前稿失信，只有可信的修订 2 备份提供依据时，来源保留 2。若修订 3 有可独立重放且通过全部历史准入检查的发行作为依据，来源可为 3。当无可信来源时为 `null`。坏计数器、先前遇到的失信字节及不能安全留存的诊断，继续按可信历史入口各自规则处理。

| 调用及输入 | 结果与约束 |
| --- | --- |
| `parse_document(bytes_or_data)`，`document_schema(version)` | 按文件版本返回严格草稿或发布模型及版本化 Schema；默认 1.0 的现有调用语义保留，新调用显式选择 2.0 |
| `open_draft(model_id)`、`validate_model(document, operation, …)` | 返回可读工作副本或结构诊断、已存修订、所见现配摘要、只读性、设备对账、`can_save/can_publish`、范围与许可。对 2.0 静态夹具可直接验证可信修订以覆盖范围和独立静态保护 |
| `preview_edit`、`save_draft`、核对及恢复 | 草稿路径复用 E2／E3 服务契约。核对或撤回目标使用 §2 对象键，预览与应用校验相同的身份、修订和设备；显式确认拒绝本次业务变化影响项。重开可核实提交后的实际修订。候选选择、范围选择与发布不隐式替代确认 |
| `publish(model_id,revision,expected_device_sha256)`、`read_release(model_id,revision)` | 沿用 E3 发布预检、发布、查看和下载。冻结重放先验身份与版本，返回冻结字节及校验投影；文件下载返回已验证的同一字节，普通 API 返回安全展示数据 |
| `build_graph` 或统一许可查询 | 明确请求 `physical`、通用 `permitted` 或指定用途。2.0 附对象与逐用途强结果、全部原因、出路状态、节点和边。冻结消费者先验证发布件。图上连通或静态许可不能直接赋予车身执行资格 |
| `preview_upgrade`、`apply_upgrade` | §6 规定输入、预览回执及写入的竞态边界。第一批交付可测服务调用，第二批接交互 |

**操作载荷与回执。** 2.0 保存和预览复用 E2／E3 的 `model_id,expected_revision,expected_device_sha256` 及编辑文档参数，使用可省略的 `confirm_keys: ObjectKey[]` 和 `withdraw_keys: ObjectKey[]`，默认空。纯确认只提交操作键和身份，从已存修订重算。二者不允许同一键，2.0 拒收旧 `confirm`，1.0 拒收 2.0 专用键。错类型、缺键内鉴别字段或两者误传报 422 `FORMAT_INVALID`。未找到对象报 `REF_MISSING`。合法 1.0 写请求按 §2.1 只读。普通编辑和撤回后，确认不得为本次变更或其受影响对象。确认与显式选入范围分别生效。

2.0 预览 `ValidationState` 和保存／确认 `DraftState` 沿用 E2／E3 回执外壳，均新增 `review_result={confirmed_keys,rejected_confirm_keys,demoted_keys,removed_scope_only_keys,permit_before,permit_after,issues}`。前四项分别为本次新确认、请求确认未通过、已核转未核、仅退出范围且未退核的 `ObjectKey[]`。同时退核和退出的对象只进 `demoted_keys`，需从前后范围辨明退出。`issues: Issue[]` 包含定位到拒绝键或影响项的见证。`permit_before/permit_after` 为下述四个 `PermitView` 快照。预览返回拟结果及原修订。分配新修订、确认结果与新确立的基准来源在同一次草稿提交中生效；提交失败不产生已核边界或成功回执。应用回执以实际已存内容为准。纯确认零成功返回原修订、原边界、拒绝见证与相同前后许可。

例如修订 5 已存且设备一致时，提交 `confirm_keys=[{"type":"purpose_permission","id":"e3","purpose":"storage"}]`。校验通过回执列完整键及新修订，后续另行选范围。删除键中的 `purpose` 返回 422 `FORMAT_INVALID`，`path=/confirm_keys/0/purpose`。证据不足返回带用途的 `REVIEW_REQUIRED` 及该拒绝键。

**2.0 冻结内容。** 存完整发布文档，包含 §2 对象及版本依赖、实际范围、内嵌设备索引及摘要、逐映射 `resolved_keys`。`checklist={issues,excluded,unassigned_keys}`，分别为 `Issue[]`、`{key:ObjectKey,reason:string}[]`、`DeviceKey[]`。发布件 `freeze` 定义如下。

| 结构 | 封闭字段 |
| --- | --- |
| `freeze` | `{validation_version,dependency_keys,permits,content_sha256}`。首批校验版本 `"2.0"`，依赖键为排序 `ObjectKey[]`，许可为按 `permitted/production/storage/transit` 顺序的四个 `PermitView`，摘要为 64 位小写十六进制串 |
| `PermitView` | `{view,node_ids,edge_ids,decisions,storage_exits}`，`view` 为上述四值，节点与边均用 `ID[]` |
| `decisions[]` | `{key,result,reasons}`，`key:ObjectKey` 为节点、边或逐用途边键，`result=excluded/blocked/review_required/passed` 对应 §3.2 优先序，`reasons: Issue[]` 保留全部原因 |
| `storage_exits[]` | `{owner_key,entry_key,storage_exit_status,witness_edge_ids,reasons}`。`owner_key:ObjectKey` 只收暂存能力或 PVC 配置，`entry_key` 为 `ObjectKey` 或 `null`，指对应入边或其用途键，无对应入口时为 `null`。状态 `review_required/confirmed`。`witness_edge_ids: ID[]` 是所选已核出路的有序边序列，无已核路则为空，`reasons: Issue[]` 给各出路的复算原因及见证。多条合格路以最短边数、继以边 ID 序列排序取首条。此见证不取代模型内的全部出路 |

许可键、排除、依赖、设备键和诊断稳定排序，见证保留走行顺序。`content_sha256` 对 JSON 移除该字段后的规范 UTF-8 字节计算。复用同一编码器，键递归按 UTF-8 排序，数组用契约顺序，字符串按 JSON 转义且保留其余 Unicode，禁止 NaN 和无穷，负零统一为 `0`，整数十进制，布局等非整数采用最短可往返 IEEE 754 双精度的十进制表示，小写指数、无多余零。用首批固定编码夹具锁定整数、指数、负零及非 ASCII 键。源与下载身份另用完整原字节摘要。

**重放。** 1.0 使用原冻结的内嵌设备索引、原喷前起点和四态规则独立复算，包括 `SOURCE_ALIAS`、可复算诊断和排序、排除、未归属键、已解设备键及图投影。按 E3 保留外部提示例外。2.0 验证冻结摘要及文件身份，再以冻结的 Schema、鉴别版本、范围、角色、规则、清单和设备重做校验，逐项对比冻结依赖、诊断、顺序、解析键、排除、各许可与出路。任何内容损坏、身份、摘要或复算不符报 `RELEASE_INCONSISTENT`，无许可输出。先分派版本，缺版本、未知版本或违反该版本格式的错误仍按 §2.1。重放无现配、PG、最新清单、当前规则、运行模式或底图依赖。底图缺失与源重复行等外部提示按原发行记录保留。2.0 提供服务端安全兼容投影；旧文件型客户端消费原 1.0 冻结件。若另行明确转换，必须绑定源版本、修订与摘要，用 1.0 原规则独立复算，并逐条证明许可等价或更严，无法证明则拒绝交付，禁止改标签冒充 1.0。

**直接调阅冻结件。** 2.0 的查看、下载与加载重放按同一份目标原字节校验。校验目标身份、冻结摘要和可重放内容，同时读取该模型的诊断账本，按目标原字节摘要查持久记录和本进程待登记标记。读取与标记登记并发时，检查须覆盖同一目标标记由待登记转为持久记录的过程，避免两次观测各自错过该标记。命中任一标记时拒绝，报 `BASELINE_MISSING`。账本损坏或不可读时报 `IO_FAILED` 并拒绝，冻结校验失败按本节重放规定拒绝。账本可读且该目标通过上述全部检查时，其他原字节的待登记标记不阻断本目标查看、原字节下载或重放。此条落实 E3 §2.1、§3.3 与 A08 的适用边界；1.0 按本节原版重放规则读取。

直接调阅的结果反映该冻结版本的内容。草稿核验、核对、写入、发布、恢复、升级来源及当前许可仍须分别依照自身入口重新核准可信历史并执行诊断故障保护。直接调阅成功不能作为任何失信当前修订的来源证明。

## 6. 1.0 显式升级

1. **预览输入。** `source_model_id,source_kind,source_revision,target_model_id` 均必填，`source_kind=draft/release`，修订为正整数。`request_id` 由调用方可选提供，省略由服务端生成，统一使用小写 UUID 文本。目标身份不同于源，重复 ID 或合法的非 1.0 源报 422 `FORMAT_INVALID`。文件版本与结构按 §2.1 先判。输入不接受路径。锁外预览只读源原字节和已有标记。发行源须可重放。草稿源须结构与身份有效、有可读现配、未标记，同摘要时设备索引相等。不可比报 409 `BASELINE_MISSING`，草稿现配不可读报 503 `IO_FAILED`。不同摘要按 E1 对账并列入差异，保留原索引核图。发行源可用内嵌数据，在现配不可用时设备观测摘要为 `null`。源缺失报 404。预检不创建源锁、计数、诊断及资产。
2. **转换。** 生成独立新身份，`schema_version="2.0"`、`document_type="draft"`、初次提交修订 1。旧模型修订只写 `migration.source_revision`。仅继承旧硬限制的首稿尚无本模型已核来源，`baseline_boundary.source_revision` 为 `null`，重开保留继承的硬限制和来源状态。所有范围选择和许可为空，本体原图、方向、分组、布局、设备归属、稳定对象 ID 和证据保留。旧 `allowed` 降为 `unknown` 待核，旧 `blocked` 保留并写入硬限制边界。旧 `unknown/conditional` 和 `conditional_edge_ids` 保留待核，不转明禁。保留 `stopped_spray_ids` 并登记硬限制，以旧 `spray_ids` 对应的新待核喷涂能力节点重建 `spray_ids`。`baseline.pre_start_ids=[]`，原喷前分叉只留迁移历史；新的本轮起点、生产关系及入口逐项重核。所有转入对象须重新核对，旧平行边保留而缺实体区分证据时待核，不自动合并或授权。
3. **差异与底图。** `migration={source_model_id,source_kind,source_revision,source_sha256,request_id,differences}`，字段同预览身份并含完整源字节摘要。`differences[]` 固定为 `{category,key,source_path,target_path,before,after,evidence,reason}`。`category=carried/review_required/mismatch/added`，`key:ObjectKey|null`，路径为 JSON Pointer 或 `null`，`before/after: string|null` 为可比较的原值和新值文本，结构值用 §5 规范 JSON 字符串。`evidence: Evidence[]`、`reason:string` 非空白。排序按类别、完整键、源与目标路径、理由及值，允许同一对象多类差异。共用底图根沿用受控相对引用，模型内底图读源字节并在目标独立提交；缺失沿用 `BACKGROUND_MISSING`，无资产的摘要为 `null`。引用非法或别名报 422 `PATH_INVALID`，安全路径上读写失败报 503 `IO_FAILED`。禁止链接回源或改写原件。
4. **应用和可重试提交。** 预览返回 `binding,preview_sha256,differences,can_apply`。`binding={source_model_id,source_kind,source_revision,source_sha256,target_model_id,request_id,observed_device_sha256,background_sha256,differences_sha256}`，后两种资产观测摘要可空即 `observed_device_sha256/background_sha256`；各其余摘要为固定格式。`differences_sha256` 按 §5 编码对差异数组计算，`preview_sha256` 同法对 `binding` 计算。应用回传 `binding,preview_sha256`，重启无需进程内状态。预览所示源、设备和底图均以应用实读复算，客户端不能提交目标稿或改写差异。载荷缺项或摘要自相矛盾报 422 `FORMAT_INVALID`，源修订、源字节、底图或同资产的预览复算变化报 409 `REVISION_CONFLICT`，现配状态或摘要变化报 409 `CONFIG_CHANGED`。提交前复查源、底图、现配和目标。

   目标写者使用目标目录外的互斥或等效防竞态机制，并与普通新建协同。同一目标身份须纳入平台路径比较及别名检查。先查首次凭据，再读源：完整相同请求直接返回 `{target_model_id,initial_revision,initial_draft_sha256,current_revision,issues}`，其中首修订固定 1。当前修订在目标模型写锁下按可信草稿核实。如果目标稿损坏或不可信，返回首次成功身份、`current_revision=null` 与 `TARGET_DRAFT_INVALID` 诊断，提示走 E3 恢复；不重新升级。不同请求、缺或坏凭据的已有目标报 409 `TARGET_EXISTS`。因 I/O 无法读取已有凭据时报 503 `IO_FAILED`，先完成只读核实再重试。首次凭据存于目标内固定受控文件 `upgrade-receipt.json`，不作为可打开模型或发行列出，载荷封闭为 `{binding,preview_sha256,initial_revision,initial_draft_sha256}`，后续保存或恢复无权更改。

   目标不存在时，使用同一文件系统的隔离暂存目录写齐草稿、首修订计数、资产和首次凭据，原子、独占、无覆盖地提交整个目录。源、目标、暂存、互斥、首次凭据和相关资产均纳入设备与底图别名保护，目标文件禁止指向源。半包不进入正常模型列表或打开入口，提交前失败可重试，提交后丢回执按相同请求重取首次凭据。目标路径占用报 `TARGET_EXISTS`，越界或别名报 `PATH_INVALID`，写入失败报 `IO_FAILED`。每种失败均保持源目录、设备和底图字节。

## 7. 第一批离线验收

执行 [PSIS README](../../README.md) 的离线 `pytest`。同时核对版本化 JSON Schema 与加载器的正负数据、服务请求及回执结构。留存命令、隔离输入、模型与原件字节摘要、明确的请求及修订、实际诊断代码和见证、范围与许可快照。正常保存夹具从合格稿开始；静态反例直接使用结构可解析且保持确认、范围及拟授权的可信夹具，避免正常保存退核先移除被测授权。每个静态全局失败样例同时放一条无关合格边，验证两种许可层级的节点与边同步清空且物理图仍在。发布失败核对不存在新增冻结件。

| 用例 | 输入和步骤 | 验收观测与条款 |
| --- | --- | --- |
| B1-01 旧契约与版本 | 用 E1 `demo/topcoat` 和 E3 原冻结件记录原结果，移除现配后重放；各写入口分别用合法 1.0、注入 2.0 字段的 1.0、缺版本、数字 `1.0`、`null`、未知字符串版本。另变更合法冻结结构内的解析键、诊断或排序、排除项，保留 E3 原冻结件独立调阅与下载回归 | 读入和重放的解析键、诊断及顺序、排除、未归属、原四态图和下载字节一致。保存、确认、恢复、发布分别返回：合法 1.0 为 `MODEL_READ_ONLY`；注入字段、缺版本或非字符串为 `FORMAT_INVALID`；未知字符串为 `VERSION_UNSUPPORTED`。合法结构的冻结误差报 `RELEASE_INCONSISTENT`。依据 §2.1、§5、E1 §5–7、E3 §3 |
| B1-02 升级差异 | 各选 1.0 草稿和冻结件升级，覆盖平行边、反向边、四态、停喷、条件清单和两类底图根，另用不可比草稿及不可重放发行试预检 | 两个新 ID 各首修订 1，可重开，`migration.source_revision` 与原件对账，仅继承旧硬限制时首稿和重开的本模型基准来源均为 `null`。原物理方向、稳定 ID、差异定位及证据可对账。新 `pre_start_ids=[]`，历史仍可查，`spray_ids` 与待核能力相等。旧禁行和停喷入 `baseline_boundary`，独立待核维持原态。范围及许可空，旧平行缺证待核。验证底图副本及缺失提示。不可比报 `BASELINE_MISSING`，不可重放报 `RELEASE_INCONSISTENT`，无可应用目标和新源锁、计数或诊断文件。源、设备和底图前后字节不变。依据 §6、架构 §5.1、§9.1 |
| B1-03 升级竞争与失败 | 并发不同升级及普通新建争同目标；同请求重发、升级前重启、暂存失败、提交后丢回执；目标另存至 N 后移除源再重发；随后破坏目标稿。替换预览的源／底图／设备，构造同 ID、越界和别名 | 至多一个完整提交。升级获胜时首修订 1，重试保留原 `target_model_id`、`initial_revision=1` 和首稿摘要，源移除后仍回 `current_revision=N`；现稿损坏返空当前修订及 `TARGET_DRAFT_INVALID`。其他目标碰撞 `TARGET_EXISTS`，源或底图变化 `REVISION_CONFLICT`，设备变化 `CONFIG_CHANGED`，同 ID `FORMAT_INVALID`，非法路径／别名 `PATH_INVALID`，暂存故障 `IO_FAILED`。提交前中断可用原有效预览重试，无半包及源资产改写。依据 §6 |
| B1-04 有效证据及依赖 | 同时验证最小 JSON 的 Schema 和 Python 加载；试未知嵌套字段、草稿注入冻结字段、适用性错挂、漏反向引用、失配版本、对象未核／责任人及证据不足、未来生效或工况不同、必要适用性未登、必需依赖漏选、同条件明细矛盾。用映射交付、正式站点证据免绑定交付及仅免绑定三支，确认局部出路用不同规则，并提交伪造的基准来源字段 | 封闭结构和反向失配 `FORMAT_INVALID`；精确版本不存在 `REF_MISSING`；入选无有效核对或缺必查资料 `REVIEW_REQUIRED` 及对应原因；漏选 `SCOPE_OPEN`，明细矛盾 `BASELINE_CONFLICT`，准入失败四视图全空，补齐重核及重选后恢复。未选用途的独有规则不强求入范围。实物暂存 `pending/not_required` 拒核。合法出路规则只作用于指定路径，本体和其他出路不继承。两种有证交付可核，只有免绑无站点／事件依据返回 `REVIEW_REQUIRED`。客户端来源字段不影响服务端核证结果。依据 §2、§3.1、§4.3、E3 C09 |
| B1-05 仅准暂存与盘点 | 停喷三线受限边只选已核暂存，比较通过未选、无配置、强选未核。分别给已核出路、无出路、反向出路和断链出路。生产明禁子项不选和选中分别验证，同样对照无独立硬禁的未选明禁子项 | 确认重开见生产因停喷禁止、暂存静态可用、通过待核、通用排除。无／反向／断链出路均仍可发行盘点，`storage_exit_status=review_required`，记录各原因且新增调入不能取得下游资格，此项自身无 `SCOPE_OPEN`。强选未核返回 `REVIEW_REQUIRED`。没有独立硬禁的未选子项待核，选中且有效则按明禁；停喷生产未选明禁子项仍因独立硬禁判禁止。候选空许可，带范围候选 `SCOPE_OPEN`。依据 §3.2–3.4 |
| B1-06 整边、独立待核与并行诊断 | 父边范围外或 `blocked/unknown/conditional` 留历史允许；明确禁止叠加待核；未拟授权而目标停喷；各测暂存拟授权遇整边待核、通用态遇对级待核、缺上游范围同时命中停喷、强选未核通用父边及正常喷房缺已核入口。再测停喷单独强选未核 `production=allowed` 子项及另加可独立判明错接；仅输送节点给通用 `allowed` | 检查排除、禁止、待核优先序和并存原因。已拟授权撞硬限制或缺入口报 `BASELINE_CONFLICT`，缺依赖仍并报 `SCOPE_OPEN`，强选未核通用父边遇硬禁并报 `REVIEW_REQUIRED`。未核受限子项不提出拟授权，单独强选报 `REVIEW_REQUIRED`，独立可判错接才另报 `BASELINE_CONFLICT`，仍保留停喷硬禁见证。缺暂存能力的通用边报 `REVIEW_REQUIRED`，不能输出暂存许可。准入失败四视图全空并拒发。依据 §3、架构 §9.2–9.4 |
| B1-07 起点闭合及逐边同线 | 用一线打磨、调序、无线别中间节点、同线喷房和第二个必要起点及环；漏选必要起点、截断选中路径、异线直连和经空线别错接、漏范围并存在异线；三线上游调序路径与停喷末段分别校验，将历史明禁跨线边留在图中 | 合格路径闭合并终止，生产许可非空。缺已登记范围依赖 `SCOPE_OPEN`。错接或漏登必要锚点、关系报 `BASELINE_CONFLICT` 且保留有序见证，双问题并报，失败时四视图节点和边全空。三线合格上游段可有生产许可，末段保持禁止，不能据此准入单车。历史明禁边不参与生产许可路径。依据 §3.3、架构 §6.1 |
| B1-08 分段、Bypass 41 与全图覆盖 | 主车间同线分段与 Bypass 41 独立路径。删同一已核设施能力和角色、漏登范围外喷房、加无喷涂能力节点、停喷集合越界、起点与喷房重叠、漏独立线别／本地锚点、跨工段直连和经中间节点；无上游锚点时从已核喷涂节点经无线别节点转入异线分段；PVC 涂胶本地缺起点或入口 | 同线与独立本地的合格生产许可非空；全图覆盖、线别、跨接、起点及入口声明错误报 `BASELINE_CONFLICT`，漏选已登依赖 `SCOPE_OPEN`，失败四视图全空。局部异线仍有出发喷涂节点及有序边见证。PVC 涂胶与喷涂共用一项能力，缺本地起点或入口拒发，已核不适用的面漆规则免查。依据 §3.3、架构 §6.3、§11.4 |
| B1-09 正常保存及退核 | 一、二线已核共存，分别撤回一线打磨节点、撤回起点角色、改关系；仅改通过用途自身证据、仅同步索引，再改共享资源参与集或计量；更改整边／对级或角色登记清单，单独退范围。核对纯确认同批依赖闭合、缺一且有无关合格项、零通过和明禁子项无入口。试 1.0 传 `confirm_keys`、2.0 传 `confirm`、同时传两种字段、分用途键缺 `purpose` 及普通编辑同次确认其影响对象。另测空白新建后重开，改名或布局后对比磁盘、回执、重开，并对照确认预览和首次成功提交确立的边界 | 一线受影响用途多跳退核，二线无关许可保留；真改清单清范围；仅退出范围保已核。用途中独有变化不退无关暂存，资源实变追到真实依赖。重复索引整理不退核。明禁子项可核，无允许授予。部分成功只确认合格项并推进一个修订，零通过原修订及边界不变。空白新建并重开的来源为 `null`；新边界由本次确认建立时来源为实际成功提交修订，预览无拟分配来源；只改名或布局时保持来源，设备、历史与诊断一致时磁盘、回执、重开边界相等。假报已核无权生效。跨版本、两种字段混传及分用途缺鉴别键返回 422 `FORMAT_INVALID`，缺用途定位到相应 `confirm_keys` 元素内。普通编辑同次确认受影响目标时，该确认请求项报 `REVIEW_REQUIRED` 且不被确认。回执区分退出、退核、拒绝确认及前后许可。影响未知清范围。依据 §3.1、§4、§5 |
| B1-10 PVC C/D 与 D3 | 合格 C 只具暂存及通过和相应出路；D 有独立在位证据的出路；C 用通用或生产入许可，D 给任一新入用途。缺／未核配置、正常配置漏选、已核且选入正常配置并具备烘干能力和独立入车许可、非 PVC 或无烘干能力。尝试同工况删停喷项、把 C/D 改正常、删旧禁行边或设施后换 ID／拆边／加平行边。再测仅改日期、基准 A→B 扩暂存时无出路与有出路、有出路成功发行后做布局编辑并重开，另从同一发行点独立设置当前稿损坏、最高修订由该确认发行证明，再恢复 B 工况的可比已核备份、缺 D 在位证据、同基准合法补证和独立通道 | 合格 C/D 可重放且保留限制。非法拟授权与已证实替代绕过报 `BASELINE_CONFLICT`，替代身份不明 `REVIEW_REQUIRED`。同工况或仅改日期不扩权。切基准重核后仍缺出路报 `BASELINE_CONFLICT` 且保留原边界。B 工况出路已核时确认发行，只核销 `storage`；布局编辑并重开与独立恢复支仍可按已核范围取得暂存许可，生产与通过仍受原限制，布局编辑及恢复只沿用有据来源。D 缺在位证据的出路为 `review_required`，见证含 `REVIEW_REQUIRED`，不授移出可用。缺／未核配置 `REVIEW_REQUIRED`，已核但未选 `SCOPE_OPEN`，目标不合格式 `FORMAT_INVALID`。正常工况正例只给实际获准生产用途，配置、烘干能力、进入许可和其余依赖均有效且闭合时生产视图可用。运行模式、实际占位和单车准入留第 4、5 批。依据 §3.4、§4.3 |
| B1-11 2.0 冻结和刷新 | 有共享计量、精确规则和外部提示的确认发行；草稿清单增版、删除已引用代码、只改名；换／去现配重放。分别改依赖、键、决策、诊断、出路、顺序和摘要。对合法结构内的出路等篡改另外重算 SHA-256。测试通用无条件对照限制性规则、全用途受限边、2.0 向 1.0 转换；模拟无关字节待登记、目标字节已登记或待登记、同一标记在读取检查期间转入账本、账本损坏或不可读 | 合法原件照旧重放。无关字节待登记且账本可读时，目标调阅、下载原字节及重放通过；目标命中报 `BASELINE_MISSING`，并发登记过程亦不得漏判；坏账本或不可读报 `IO_FAILED`。保留 `BACKGROUND_MISSING/DUPLICATE_SOURCE_ROW` 发行历史提示。草稿只改名不退核，原版本规则域未扩。复算不符即使摘要匹配仍报 `RELEASE_INCONSISTENT` 且不输出许可。挂 `allow_list/deny_list/condition` 的通用边及各用途均获准的受限边在兼容视图排除，逐用途保留条件。无法证明等价或更严的转换拒绝交付。依据 §3.2、§4.2、§5 |
| B1-12 设备隔离、恢复与并发 | 同摘要异索引及源文件角色互换，模拟账本损坏／登记失败、坏计数器、过期修订、设备抢换和发布并发。用修订 5 允许的备份、修订 6 明禁的可重放例和损坏当前稿；另将 6 发行破坏，或 6 未发行，分别使当前稿损坏或丢失，计数器为 6。对照仅计数器跳号而当前稿可信，以及失信修订 3 仅有可信备份 2、另有可信发行 3、无任何可信来源三支 | 不可比继续 `BASELINE_MISSING`，坏记录或无法登记封闭写入及许可。显式重建或合法恢复建立新修订，设备原字节不变，至多一份发布。恢复 5 时继承可证明的 6 限制，受影响边退出许可，同工况再准入时报 `BASELINE_CONFLICT`；基准未能证明时范围清空且可能扩权待核，无许可。仅跳号且已有可信稿不判为遗失已存基准，不推进边界来源。三支来源分别为 2、3、`null`，核对新的文档修订没有污染来源。诊断登记失败时仍封闭依赖可信历史的写入和许可，即使无关冻结件可独立调阅。依据 §5、E3 §2–3 |

## 8. 追溯与待现场核实

- 已确认业务口径见 [P1 总体规格 V0.2](psis-P1-spec_V0.2.md) §2–5、[工艺架构 V1.1](../psis-工艺模型领域概念与架构-扩展_V1.1.md) D1–D4 和 [E3 规格](PSIS_Process_Model_Editor_E3_Spec.md) §2–3，以及 PSIS 方案主线的两项边界与 PVC C/D 决策。升级前后、两级待核、基准切换、范围同线和设备完整性分别用 B1-01–03、05–06、10、07–09、11–12 追溯。
- 第三轮基准来源与冻结调阅的已确认裁决见 PSIS 方案主线「P1 第一批第三轮整改裁决（2026-12-26）」。验收由 B1-01、02、04、09–12 覆盖，回归保留 E3 A08 原字节断言。
- 工程约定包括字段与版本引用形状、诊断键、升级幂等回执、文件提交边界、冻结摘要和稳定排序。2.0 并行诊断和多跳退核是有意变化；1.0 保持[当前静态入口](../../src/psis/topology/validation.py#L291)及[范围收缩逻辑](../../src/psis/topology/review.py#L90)所对应的原行为。旧回归从 [底层测试](../../tests/test_topology.py)及 [本机服务测试](../../tests/test_topology_editor.py)抽取适用场景。
- 现场待核事项沿用总体规格 §6。第一批需要后续取得的具体事实包括正式拓扑与源文件、旧平行边实体路径、主车间及 Bypass 41 的起点、入口和订单分流、三线暂存与已核出路、PVC 具体炉体 C/D 与独立移出证据、作业及适配表、计量位置、基准切换证据责任，以及 E3 C09 各正式下线 RFID 站的站点和事件证据及映射取法。缺项保留待核并限制对应正式范围或执行资格，隔离样例使用明确的合成取证完成验收。

修订追溯见 [agy 独立复审 F01–F12](psis-P1-模型格式与升级-复审_agy_20261222.md) 及 [V0.1](psis-P1-模型格式与升级-spec_V0.1.md)。F01–F02 对应 §2、§3.1、§3.4–3.5、§5–6 和 B1-04/11；F03–F04、F10 对应 §3.1、§4.1、§5 和 B1-09；F05 对应 §3.2、§3.4 和 B1-05/06/10/11，其中未核受限子项沿用架构 §9.4；F06 对应 §4.3、§5 和 B1-10/12；F07、F11 对应 §6 和 B1-01–03；F08、F09、F12 分别由 B1-04、B1-07/08、B1-10 取证。

## 版本记录

| 版本 | 日期 | 内容 |
| --- | --- | --- |
| V0.3 | 2026-12-26 | 明确基准来源、提交与重开契约，明确诊断登记故障下冻结件按原字节独立调阅，补充第一批验收 |
| V0.2 | 2026-12-22 | 修订严格结构、按用途准入、确认回执、边界恢复、隔离升级与 B1 断言 |
| V0.1 | 2026-12-21 | 第一批详细设计初稿 |
