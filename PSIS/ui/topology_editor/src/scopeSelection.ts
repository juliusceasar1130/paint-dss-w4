import { ancestors, objectKinds } from './model'
import type { Draft, Reviewed, ReviewKind, Scope } from './model'

export const publicationKinds = ['node', 'mapping', 'edge'] as const
export const scopeIds = { node: 'node_ids', mapping: 'mapping_ids', edge: 'edge_ids' } as const
export type PublicationRef = { type: ReviewKind; id: string }
export type PublicationObject = PublicationRef & {
  label: string
  areas: string[]
  crossArea: boolean
  dependencies: PublicationRef[]
  reviewProblems: string[]
}

export function scopeBaselineChange(saved: Draft | null, draft: Draft | null): string | null {
  if (!saved || !draft || saved.model_id !== draft.model_id) return null
  const changed = []
  if (saved.scope.context !== draft.scope.context) changed.push(`工况由 ${saved.scope.context} 改为 ${draft.scope.context || '空'}`)
  if (saved.scope.as_of !== draft.scope.as_of) changed.push(`基准日期由 ${saved.scope.as_of} 改为 ${draft.scope.as_of || '空'}`)
  return changed.length ? `${changed.join('，')}。保存后，对象退回待核，确认范围清空并退为候选。原证据保留。` : null
}

export function publicationObjects(draft: Draft): PublicationObject[] {
  const nodes = new Map(draft.nodes.map(node => [node.node_id, node]))
  const mappings = new Map<string, PublicationRef[]>()
  const areaPath = (nodeId: string) => {
    const path = ancestors(draft.groups, nodes.get(nodeId)?.group_id ?? null)
    return path.length ? path : ['']
  }
  function problems(row: Reviewed) {
    const causes = []
    if (row.review_status !== 'confirmed') causes.push('尚未确认')
    if (row.context !== draft.scope.context) causes.push('工况不符')
    if (row.effective_from && row.effective_from > draft.scope.as_of) causes.push('生效日晚于基准日期')
    if (!row.owner?.trim() || !row.effective_from || !row.evidence.length) causes.push('核对资料缺失')
    return causes
  }
  const mappingRows = draft.mappings.map((mapping): PublicationObject => {
    const ref = { type: 'mapping', id: mapping.mapping_id } as const
    const siblings = mappings.get(mapping.node_id) ?? []
    siblings.push(ref)
    mappings.set(mapping.node_id, siblings)
    return { ...ref, label: `${mapping.process_area} · ${mapping.mapping_id}`, areas: areaPath(mapping.node_id),
      crossArea: false, dependencies: [{ type: 'node', id: mapping.node_id }], reviewProblems: problems(mapping) }
  })
  const nodeRows = draft.nodes.map((node): PublicationObject => ({
    type: 'node', id: node.node_id, label: `${node.name} · ${node.node_id}`, areas: areaPath(node.node_id), crossArea: false,
    dependencies: mappings.get(node.node_id) ?? [],
    reviewProblems: [...problems(node), ...(node.binding_status === 'pending' ? ['设备待绑定'] : [])],
  }))
  const edgeRows = draft.edges.map((edge): PublicationObject => {
    const endpoints = [...new Set([edge.from_id, edge.to_id])]
    const areas = endpoints.map(areaPath)
    const names = endpoints.length === 1 ? [edge.from_id, edge.to_id] : endpoints
    return { type: 'edge', id: edge.edge_id,
      label: `${edge.edge_id} · ${names.map(id => nodes.get(id)?.name ?? id).join(' → ')}`,
      areas: [...new Set(areas.flat())], crossArea: areas.length > 1 && areas[0][0] !== areas[1][0],
      dependencies: endpoints.flatMap(id => [{ type: 'node', id }, ...(mappings.get(id) ?? [])]),
      reviewProblems: problems(edge) }
  })
  return [...nodeRows, ...mappingRows, ...edgeRows]
}

export function scopeIncludes(scope: Scope, ref: PublicationRef) {
  return scope[scopeIds[ref.type]].includes(ref.id)
}

export function scopeDependencies(scope: Scope, row: PublicationObject) {
  return row.dependencies.filter(ref => !scopeIncludes(scope, ref))
}

export function scopeProblems(scope: Scope, rows: PublicationObject[]) {
  if (scope.purpose === 'candidate') return []
  const problems = scope.node_ids.length ? [] : ['确认范围至少需要一个已核节点。']
  for (const ref of publicationKinds.flatMap(type => scope[scopeIds[type]].map(id => ({ type, id })))) {
    const row = rows.find(item => item.type === ref.type && item.id === ref.id)
    if (!row) problems.push(`${objectKinds[ref.type]} ${ref.id} 已不存在。`)
    else if (row.reviewProblems.length || scopeDependencies(scope, row).length) problems.push(`${row.label} 需要补齐核对或依赖。`)
  }
  return problems
}
