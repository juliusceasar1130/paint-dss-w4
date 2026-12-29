import { useState } from 'react'
import type { DraftV2, Resource, ResourceMetering } from './contracts.generated'
import { useEditImpact } from './EditImpact'
import { replaceResource } from './graph'
import { reviewFields, same } from './model'
import { objectKeyId } from './objectKey'
import { useSession } from './session'

type Target = Resource['targets'][number]
const kinds = { equipment: '设备', positions: '库位', throughput: '吞吐' }
const meterKinds = { node: '节点', in_edges: '入边集合', out_edges: '出边集合' }
const targetName = (target: Target) => [target.type, target.id, 'purpose' in target ? target.purpose : ''].filter(Boolean).join(' · ')
const resourceKey = (resource: Resource) => objectKeyId({ type: 'resource', id: resource.resource_id, version: resource.version })

export function ResourceEditor({ draft, disabled, resource, target }: {
  draft: DraftV2; disabled: boolean; resource?: Resource; target?: Target
}) {
  const { propose } = useEditImpact()
  const [selected, setSelected] = useState('')
  const existing = !resource && target && draft.resources.find(row => resourceKey(row) === selected)
  if (existing) return <div className="batch3-fields">
    <button onClick={() => setSelected('')}>返回新建资源</button>
    <ResourceForm key={resourceKey(existing)} draft={draft} disabled={disabled} resource={existing} target={target} />
  </div>
  const latest = new Map<string, Resource>()
  for (const row of draft.resources) {
    if ((latest.get(row.resource_id)?.version ?? 0) < row.version) latest.set(row.resource_id, row)
  }
  const available = [...latest.values()]
  return <div className="batch3-fields">
    {!resource && target && available.length > 0 && <label>关联已有资源<select disabled={disabled}
      value={selected} onChange={e => setSelected(e.target.value)}><option value="">新建资源</option>
      {available.map(row => <option key={resourceKey(row)} value={resourceKey(row)}>{row.name} v{row.version}</option>)}
    </select></label>}
    <ResourceForm draft={draft} disabled={disabled} resource={resource} target={target} />
    {resource && resource.review_status === 'draft' && !resource.targets.length && !resource.rule_applicability_ids.length &&
      <button disabled={disabled} onClick={() => propose('删除待核资源', model =>
        replaceResource(model, resource, null), undefined, true)}>删除待核资源</button>}
  </div>
}

function ResourceForm({ draft, disabled, resource, target }: {
  draft: DraftV2; disabled: boolean; resource?: Resource; target?: Target
}) {
  const { propose } = useEditImpact()
  const saved = useSession(state => state.saved)
  const [id, setId] = useState(resource?.resource_id ?? '')
  const [name, setName] = useState(resource?.name ?? '')
  const [kind, setKind] = useState<Resource['kind']>(resource?.kind ?? 'throughput')
  const [meterKind, setMeterKind] = useState<ResourceMetering['kind']>(resource?.metering?.kind ?? 'node')
  const [node, setNode] = useState(resource?.metering?.node_id ?? (target?.type === 'node' ? target.id : ''))
  const [edges, setEdges] = useState(resource?.metering?.edge_ids ?? [])
  const prior = resource?.targets ?? []
  const [targets, setTargets] = useState([...new Set([...prior, ...(target ? [target] : [])].map(objectKeyId))])
  const [mappings, setMappings] = useState(resource?.position_mapping_ids ?? [])
  const available: Target[] = [
    ...draft.nodes.map(row => ({ type: 'node' as const, id: row.node_id })),
    ...draft.edges.map(row => ({ type: 'edge' as const, id: row.edge_id })),
    ...draft.capabilities.map(row => ({ type: 'capability' as const, id: row.capability_id })),
    ...draft.purpose_permissions.map(row => ({ type: 'purpose_permission' as const, id: row.edge_id, purpose: row.purpose })),
  ]
  const nextTargets = targets.flatMap(id => available.filter(item => objectKeyId(item) === id))
  const edgeOptions = draft.edges.filter(row => meterKind === 'in_edges' ? row.to_id === node : row.from_id === node)
  const versions = draft.resources.filter(row => row.resource_id === id.trim())
  const version = Math.max(0, ...versions.map(row => row.version))
  const storedVersion = saved?.schema_version === '2.0'
    ? Math.max(0, ...saved.resources.filter(row => row.resource_id === id.trim()).map(row => row.version)) : 0
  const metering = node ? { kind: meterKind, node_id: node, edge_ids: meterKind === 'node' ? [] : edges } : null
  const displayOnly = !!resource && same(metering, resource.metering) && same(nextTargets, prior) &&
    same(mappings, resource.position_mapping_ids) && kind === resource.kind
  const canSubmit = !!id.trim() && !!name.trim() && !!nextTargets.length && !!node &&
    (meterKind === 'node' || edges.length > 0) && (resource ? version === resource.version : !version)
  return <fieldset disabled={disabled} className="batch3-fields">
    <legend>{resource ? '维护共享资源' : '新建共享资源'}</legend>
    <label>资源 ID<input disabled={!!resource} value={id} onChange={e => setId(e.target.value)} /></label>
    <label>资源名称<input value={name} onChange={e => setName(e.target.value)} /></label>
    <label>资源类型<select value={kind} onChange={e => setKind(e.target.value as typeof kind)}>
      {Object.entries(kinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    <label>适用目标<select multiple value={targets} onChange={e => setTargets(Array.from(e.target.selectedOptions, opt => opt.value))}>
      {available.map(item => <option key={objectKeyId(item)} value={objectKeyId(item)}>{targetName(item)}</option>)}
    </select></label>
    <label>关联位置映射<select multiple value={mappings} onChange={e => setMappings(Array.from(e.target.selectedOptions, opt => opt.value))}>
      {draft.mappings.map(row => <option key={row.mapping_id} value={row.mapping_id}>{row.node_id} · {row.mapping_id}</option>)}
    </select></label>
    <label>计量节点<select value={node} onChange={e => { setNode(e.target.value); setEdges([]) }}><option value="">选择节点</option>
      {draft.nodes.map(row => <option key={row.node_id} value={row.node_id}>{row.name} · {row.node_id}</option>)}
    </select></label>
    <label>计量类型<select value={meterKind} onChange={e => { setMeterKind(e.target.value as typeof meterKind); setEdges([]) }}>
      {Object.entries(meterKinds).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
    </select></label>
    {meterKind !== 'node' && <label>计量边<select multiple value={edges} onChange={e => setEdges(Array.from(e.target.selectedOptions, opt => opt.value))}>
      {edgeOptions.map(row => <option key={row.edge_id}>{row.edge_id}</option>)}
    </select></label>}
    <button disabled={!canSubmit} onClick={() => propose(resource ? '维护共享资源' : '新建共享资源', model =>
      replaceResource(model, resource, { ...(displayOnly ? resource! : reviewFields()), resource_id: id.trim(), name: name.trim(),
        version: displayOnly ? version : Math.max(version, storedVersion + 1), kind, targets: nextTargets, metering,
        position_mapping_ids: mappings, rule_applicability_ids: resource?.rule_applicability_ids ?? [] }, displayOnly), undefined, true)}>
      预览资源影响
    </button>
  </fieldset>
}
