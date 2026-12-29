import { useState } from 'react'
import { CatalogEditor, CatalogVersion } from './CatalogEditor'
import { ApplicabilityEditor, RuleEditor } from './RuleEditor'
import { ResourceEditor } from './ResourceEditor'
import { Choice, MultiChoice, Section, TextField } from './Fields'
import { setBaselineRoleV2, setBaselineV2, setProcessSectionV2, setProductionRelationV2, setProductionSectionV2 } from './graph'
import type { BaselineRole, DraftV2, ProcessSection, ProductionRelation, ProductionSection } from './contracts.generated'
import { reviewFields, rowsV2, thirdBatchCollections } from './model'
import { keyLabel, KeyList, purposeLabels } from './ModelViews'
import { locationKeyId, objectKeyId, purposes } from './objectKey'
import type { LocationKey } from './objectKey'
import { clearScopeV2, scopeKeysV2 } from './scopeSelection'
import { useSession } from './session'
import { BoundaryView } from './VersionViews'
import { operationLabels, operationSteps, Remove, ReviewLink, stepLabels } from './v2Inspector'
import type { V2Props } from './v2Inspector'

const sectionKinds = { pretreatment_e_coat: '前处理电泳', pvc: 'PVC', topcoat_main: '主车间面漆', topcoat_bypass_41: 'Bypass 41', other: '其他' }
const roleKinds = { delivery_point: '交付计次点', production_start: '生产起点', spray_production_entry: '喷涂生产入口' }
const relationKinds = { forward: '前进', sequencing: '排序', same_round: '同轮', return_or_transfer: '回流或串线' }
const sameLine = (draft: DraftV2, section: string) => ['topcoat_main', 'topcoat_bypass_41']
  .includes(draft.process_sections.find(row => row.section_id === section)?.kind ?? '')

export function ModelV2Fields({ draft, disabled, selected, locate, review }: V2Props & { selected: LocationKey }) {
  const edit = useSession(state => state.edit)
  const [newName, setNewName] = useState('')
  const [newKind, setNewKind] = useState<ProcessSection['kind']>('other')
  const [relation, setRelation] = useState<Pick<ProductionRelation, 'production_section_id' | 'edge_id' | 'kind'>>({
    production_section_id: '', edge_id: '', kind: 'forward',
  })
  const [role, setRole] = useState<Pick<BaselineRole, 'kind' | 'node_id' | 'edge_id' | 'production_section_id'>>({
    kind: 'delivery_point', node_id: '', edge_id: null, production_section_id: null,
  })
  const sections = draft.process_sections.map(row => ({ value: row.section_id, label: row.name }))
  const nodes = draft.nodes.map(row => ({ value: row.node_id, label: row.name }))
  const edges = draft.edges.map(row => ({ value: row.edge_id, label: `${row.edge_id} · ${row.from_id} → ${row.to_id}` }))
  const production = draft.production_sections.map(row => ({ value: row.production_section_id, label: row.production_section_id }))
  const rows = rowsV2(draft)
  const entry = rows.find(row => objectKeyId(row.key) === locationKeyId(selected))
  const saveSection = (value: ProcessSection) => edit('维护工段', model => setProcessSectionV2(model, value))
  const saveProduction = (value: ProductionSection) => edit('维护生产区间', model => setProductionSectionV2(model, {
    ...value, line_policy: sameLine(draft, value.process_section_id) ? 'same_line' : value.line_policy,
  }))
  if (selected.type === 'process_section') {
    const row = draft.process_sections.find(row => row.section_id === selected.id)
    return row && <Section label={row.name}>
      <TextField label="工段名称" field="name" value={row.name} disabled={disabled} commit={name => saveSection({ ...row, name })} />
      <Choice label="工段分类" field="kind" value={row.kind} options={sectionKinds} disabled={disabled}
        commit={kind => { if (kind) saveSection({ ...row, kind }) }} />
      <Remove key={locationKeyId(selected)} keyValue={{ type: 'process_section', id: selected.id }} disabled={disabled} />
    </Section>
  }
  if (selected.type !== 'model') {
    if (!entry) return null
    const key = entry.key
    const readOnly = thirdBatchCollections.some(collection => collection === entry.collection)
    const row = entry.row
    return <Section label={keyLabel(key)}>
      <div data-object={objectKeyId(key)}>
        {'catalog_id' in row ? <CatalogVersion catalog={row} /> :
          'rule_id' in row ? <>
            <RuleEditor key={JSON.stringify(row)} draft={draft} disabled={disabled} rule={row} />
            <KeyList keys={draft.rule_applicability.filter(ra => ra.rule_ref?.id === row.rule_id && ra.rule_ref.version === row.version)
              .flatMap(ra => [{ type: 'rule_applicability' as const, id: ra.applicability_id }, ra.target])} locate={locate} />
          </> :
          'applicability_id' in row ? <ApplicabilityEditor key={JSON.stringify(row)}
            draft={draft} disabled={disabled} target={row.target} initial={row} /> :
          'resource_id' in row ? <>
            <ResourceEditor key={JSON.stringify(row)} draft={draft} disabled={disabled} resource={row} />
            <KeyList keys={row.rule_applicability_ids.map(id => ({ type: 'rule_applicability', id }))} locate={locate} />
            <ApplicabilityEditor draft={draft} disabled={disabled} target={{ type: 'resource', id: row.resource_id, version: row.version }} />
          </> :
          'line_policy' in row ? <>
            <Choice label="所属工段" field="process_section_id" options={sections} value={row.process_section_id} disabled={disabled}
              commit={id => { if (id) saveProduction({ ...row, process_section_id: id }) }} />
            <Choice label="作业" field="operation" options={operationLabels} empty="无指定作业" value={row.operation ?? ''}
              disabled={disabled} commit={operation => saveProduction({ ...row, operation: operation || null,
                step_codes: operation ? [...operationSteps[operation]] : [] })} />
            {row.operation && <MultiChoice label="工序码" field="step_codes"
              options={operationSteps[row.operation].map(value => ({ value, label: stepLabels[value] }))}
              value={row.step_codes} disabled={disabled} commit={step_codes => saveProduction({ ...row, step_codes })} />}
            <Choice label="线别策略" field="line_policy" options={{ same_line: '同线锁定', local: '区间内' }} value={row.line_policy}
              disabled={disabled || sameLine(draft, row.process_section_id)}
              commit={line_policy => { if (line_policy) saveProduction({ ...row, line_policy }) }} />
          </> : 'relation_id' in row ? <>
            <Choice label="生产区间" field="production_section_id" options={production} value={row.production_section_id}
              disabled={disabled} commit={id => { if (id) edit('维护生产关系', model => setProductionRelationV2(model, { ...row, production_section_id: id })) }} />
            <Choice label="连线" field="edge_id" options={edges} value={row.edge_id} disabled={disabled}
              commit={edge_id => { if (edge_id) edit('维护生产关系', model => setProductionRelationV2(model, { ...row, edge_id })) }} />
            <Choice label="关系类型" field="kind" options={relationKinds} value={row.kind} disabled={disabled}
              commit={kind => { if (kind) edit('维护生产关系', model => setProductionRelationV2(model, { ...row, kind })) }} />
            <KeyList keys={row.rule_applicability_ids.map(id => ({ type: 'rule_applicability', id }))} locate={locate} />
            <ApplicabilityEditor draft={draft} disabled={disabled} target={{ type: 'production_relation', id: row.relation_id }} />
          </> : 'role_id' in row ? <>
            <p>{roleKinds[row.kind]}</p>
            {row.kind !== 'delivery_point' && <Choice label="生产区间" field="production_section_id" options={production}
              value={row.production_section_id ?? ''} disabled={disabled} commit={id => {
                if (id) edit('维护基准角色', model => setBaselineRoleV2(model, { ...row, production_section_id: id }))
              }} />}
            {row.kind === 'spray_production_entry' ? <Choice label="喷涂生产入口" field="edge_id" options={edges}
              value={row.edge_id ?? ''} disabled={disabled} commit={edge_id => {
                const edge = draft.edges.find(item => item.edge_id === edge_id)
                if (edge) edit('维护基准角色', model => setBaselineRoleV2(model, { ...row, edge_id,
                  node_id: edge.to_id, mapping_ids: row.node_id === edge.to_id ? row.mapping_ids : [] }))
              }} /> : <Choice label="节点" field="node_id" options={nodes} value={row.node_id} disabled={disabled} commit={node_id => {
                if (node_id) edit('维护基准角色', model => setBaselineRoleV2(model, { ...row, node_id, mapping_ids: [] }))
              }} />}
            <MultiChoice label="映射" field="mapping_ids" options={draft.mappings.filter(item => item.node_id === row.node_id)
              .map(item => ({ value: item.mapping_id, label: item.process_area }))} value={row.mapping_ids} disabled={disabled}
              commit={mapping_ids => edit('维护基准映射', model => setBaselineRoleV2(model, { ...row, mapping_ids }))} />
          </> : <pre>{JSON.stringify(row, null, 2)}</pre>}
        <ReviewLink value={key} row={row} review={review} disabled={disabled} />
        {!readOnly && <Remove key={locationKeyId(key)} keyValue={key} disabled={disabled} />}
      </div>
    </Section>
  }
  const baselineLists = {
    pre_start_ids: '喷前启动节点', spray_ids: '喷涂节点', stopped_spray_ids: '停喷节点', conditional_edge_ids: '整边独立待核',
  } as const
  const conditional = draft.edges.flatMap(edge => purposes.map(purpose => ({
    value: objectKeyId({ type: 'purpose_permission', id: edge.edge_id, purpose }),
    label: `${edge.edge_id} · ${purposeLabels[purpose]}`, edge_id: edge.edge_id, purpose,
  })))
  return <>
    <Section label="模型基准与发布">
      <TextField label="模型名称" field="name" value={draft.name} disabled={disabled}
        commit={name => edit('修改模型名称', model => { model.name = name })} />
      <TextField label="基准工况" field="context" value={draft.scope.context} disabled={disabled}
        commit={context => edit('修改基准工况', model => { model.scope.context = context })} />
      <TextField label="基准日期" field="as_of" type="date" value={draft.scope.as_of} disabled={disabled}
        commit={as_of => edit('修改基准日期', model => { model.scope.as_of = as_of })} />
      <Choice label="发布用途" field="purpose" value={draft.scope.purpose} options={{ candidate: '候选发布', confirmed: '确认范围发布' }}
        disabled={disabled} commit={purpose => {
          if (purpose) edit('切换发布用途', model => {
            model.scope = purpose === 'candidate' ? clearScopeV2({ ...model.scope, purpose }) : { ...model.scope, purpose }
          })
        }} />
      <p>已选范围 {scopeKeysV2(draft.scope).length} 项</p>
    </Section>
    <Section label="工段" initiallyOpen={false}>
      {sections.map(row => <button key={row.value} onClick={() => locate({ type: 'process_section', id: row.value })}>{row.label}</button>)}
      <label className="field"><span>新工段名称</span>
        <input value={newName} disabled={disabled} onChange={event => setNewName(event.target.value)} />
      </label>
      <Choice label="新工段分类" value={newKind} options={sectionKinds} disabled={disabled}
        commit={kind => { if (kind) setNewKind(kind) }} />
      <button disabled={disabled || !newName.trim()} onClick={() => {
        const id = crypto.randomUUID()
        if (saveSection({ name: newName.trim(), kind: newKind, section_id: id })) locate({ type: 'process_section', id })
      }}>新增工段</button>
    </Section>
    <Section label="生产区间" initiallyOpen={false}>
      <KeyList keys={rows.filter(row => row.key.type === 'production_section').map(row => row.key)} locate={locate} />
      <Choice label="选择工段并新增生产区间" value="" empty="选择工段" options={sections} disabled={disabled} commit={process_section_id => {
        if (!process_section_id) return
        const id = crypto.randomUUID()
        if (saveProduction({ ...reviewFields(), production_section_id: id, process_section_id,
          operation: null, step_codes: [], line_policy: 'local' })) locate({ type: 'production_section', id })
      }} />
    </Section>
    <Section label="生产关系" initiallyOpen={false}>
      <KeyList keys={rows.filter(row => row.key.type === 'production_relation').map(row => row.key)} locate={locate} />
      <Choice label="生产区间" value={relation.production_section_id} empty="选择" options={production} disabled={disabled}
        commit={production_section_id => setRelation({ ...relation, production_section_id })} />
      <Choice label="连线" value={relation.edge_id} empty="选择" options={edges} disabled={disabled}
        commit={edge_id => setRelation({ ...relation, edge_id })} />
      <Choice label="关系类型" value={relation.kind} options={relationKinds} disabled={disabled}
        commit={kind => { if (kind) setRelation({ ...relation, kind }) }} />
      <button disabled={disabled || !relation.edge_id || !relation.production_section_id} onClick={() => {
        const id = crypto.randomUUID()
        if (edit('新增生产关系', model => setProductionRelationV2(model, { ...reviewFields(), ...relation,
          relation_id: id, rule_applicability_ids: [] }))) locate({ type: 'production_relation', id })
      }}>新增生产关系</button>
    </Section>
    <Section label="基准角色" initiallyOpen={false}>
      <KeyList keys={rows.filter(row => row.key.type === 'baseline_role').map(row => row.key)} locate={locate} />
      <Choice label="基准角色" value={role.kind} options={roleKinds} disabled={disabled}
        commit={kind => { if (kind) setRole({ kind, node_id: '', edge_id: null, production_section_id: null }) }} />
      {role.kind !== 'delivery_point' && <Choice label="生产区间" value={role.production_section_id ?? ''} empty="选择"
        options={production} disabled={disabled} commit={id => setRole({ ...role, production_section_id: id || null })} />}
      {role.kind === 'spray_production_entry' ? <Choice label="喷涂生产入口" value={role.edge_id ?? ''} empty="选择"
        options={edges} disabled={disabled} commit={id => setRole({
          ...role, edge_id: id || null, node_id: draft.edges.find(row => row.edge_id === id)?.to_id ?? '',
        })} /> : <Choice label="节点" value={role.node_id} empty="选择" options={nodes} disabled={disabled}
        commit={node_id => setRole({ ...role, node_id })} />}
      <button disabled={disabled || !role.node_id || (role.kind !== 'delivery_point' && !role.production_section_id)} onClick={() => {
        const id = crypto.randomUUID()
        if (edit('新增基准角色', model => setBaselineRoleV2(model, { ...reviewFields(), ...role,
          role_id: id, mapping_ids: [] }))) locate({ type: 'baseline_role', id })
      }}>新增基准角色</button>
    </Section>
    <Section label="基准清单" initiallyOpen={false}>
      <p className="muted">修改清单后，请查看服务端退核与范围变化。停喷节点须属于喷涂节点，喷前启动与喷涂节点分开登记。</p>
      {(Object.keys(baselineLists) as (keyof typeof baselineLists)[]).map(field => <MultiChoice key={field} field={field}
        label={baselineLists[field]} options={field === 'conditional_edge_ids' ? edges :
          field === 'stopped_spray_ids' ? nodes.filter(node => draft.baseline.spray_ids.includes(node.value)) : nodes}
        value={draft.baseline[field]} disabled={disabled} commit={ids => edit('维护基准清单', model => {
          const baseline = { ...model.baseline, [field]: ids }
          if (field === 'spray_ids') baseline.stopped_spray_ids = baseline.stopped_spray_ids.filter(id => ids.includes(id))
          setBaselineV2(model, baseline)
        })} />)}
      <MultiChoice label="用途独立待核" field="conditional_purposes" options={conditional}
        value={draft.baseline.conditional_purposes.map(row => objectKeyId({ type: 'purpose_permission', id: row.edge_id, purpose: row.purpose }))}
        disabled={disabled} commit={values => edit('维护用途独立待核', model => setBaselineV2(model, {
          ...model.baseline, conditional_purposes: conditional.filter(row => values.includes(row.value))
            .map(({ edge_id, purpose }) => ({ edge_id, purpose })),
        }))} />
    </Section>
    <BoundaryView model={draft} />
    {thirdBatchCollections.map(collection => {
      const entries = rows.filter(row => row.collection === collection)
      const label = { rules: '规则', rule_applicability: '规则适用性', catalogs: '清单', resources: '共享资源' }[collection]
      return <Section label={label} key={collection} initiallyOpen={false}>
        <KeyList keys={entries.map(row => row.key)} locate={locate} />
        {collection === 'catalogs' && <CatalogEditor draft={draft} disabled={disabled} />}
        {collection === 'rules' && <RuleEditor draft={draft} disabled={disabled} />}
        {collection === 'resources' && <ResourceEditor draft={draft} disabled={disabled} />}
      </Section>
    })}
  </>
}
