import type { DraftV2, ScopeV2, ObjectKey, ReleaseV2 } from './contracts.generated'
import { canonicalKeys, isObjectKey, objectKeyId, record, validKeyList } from './objectKey'
import { rowsV2 } from './model'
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

export const scopeFieldsV2 = {
  node: 'node_ids', edge: 'edge_ids', mapping: 'mapping_ids', purpose_permission: 'purpose_keys',
  capability: 'capability_ids', production_section: 'production_section_ids', baseline_role: 'baseline_role_ids',
  production_relation: 'production_relation_ids', pvc_oven_mode: 'pvc_oven_node_ids',
  rule_applicability: 'rule_applicability_ids', rule: 'rule_refs', catalog: 'catalog_refs', resource: 'resource_refs',
} as const satisfies Record<ObjectKey['type'], keyof ScopeV2>

export function scopeKeysV2(scope: ScopeV2): ObjectKey[] {
  return (Object.keys(scopeFieldsV2) as ObjectKey['type'][]).flatMap<ObjectKey>(type => {
    if (type === 'purpose_permission') return scope.purpose_keys.map(({ edge_id, purpose }) =>
      ({ type, id: edge_id, purpose }))
    if (type === 'rule' || type === 'catalog' || type === 'resource') {
      return scope[scopeFieldsV2[type]].map(ref => ({ type, ...ref }))
    }
    return scope[scopeFieldsV2[type]].map(id => ({ type, id }))
  })
}

export function validScopeV2(value: unknown): value is ScopeV2 {
  if (!record(value) || (value.purpose !== 'candidate' && value.purpose !== 'confirmed') ||
      typeof value.context !== 'string' || typeof value.as_of !== 'string' ||
      !Object.values(scopeFieldsV2).every(field => Array.isArray(value[field]))) return false
  const scope = value as ScopeV2
  if (!scope.purpose_keys.every(ref => record(ref) && Object.keys(ref).length === 2) ||
      ![scope.rule_refs, scope.catalog_refs, scope.resource_refs].every(refs =>
        refs.every(ref => record(ref) && Object.keys(ref).length === 2))) return false
  return validKeyList(scopeKeysV2(scope))
}

export function clearScopeV2(scope: ScopeV2): ScopeV2 {
  return {
    ...scope, purpose: 'candidate', node_ids: [], edge_ids: [], mapping_ids: [], purpose_keys: [],
    capability_ids: [], production_section_ids: [], baseline_role_ids: [], production_relation_ids: [],
    pvc_oven_node_ids: [], rule_applicability_ids: [], rule_refs: [], catalog_refs: [], resource_refs: [],
  }
}

export function selectScopeV2(scope: ScopeV2, keys: readonly ObjectKey[]): ScopeV2 {
  const next = { ...clearScopeV2(scope), purpose: scope.purpose }
  for (const key of canonicalKeys(keys)) {
    if ('purpose' in key) next.purpose_keys.push({ edge_id: key.id, purpose: key.purpose })
    else if ('version' in key) next[scopeFieldsV2[key.type]].push({ id: key.id, version: key.version })
    else next[scopeFieldsV2[key.type]].push(key.id)
  }
  return next
}

export function removeScopeKeysV2(scope: ScopeV2, keys: readonly ObjectKey[]): ScopeV2 {
  const removed = new Set(keys.map(objectKeyId))
  const next = { ...scope }
  for (const field of Object.values(scopeFieldsV2)) {
    // Each identity representation has one dedicated array. Keep survivors in their stored order.
    if (field === 'purpose_keys') {
      next[field] = scope[field].filter(ref => !removed.has(objectKeyId({
        type: 'purpose_permission', id: ref.edge_id, purpose: ref.purpose,
      })))
    } else if (field === 'rule_refs' || field === 'catalog_refs' || field === 'resource_refs') {
      const type = field === 'rule_refs' ? 'rule' : field === 'catalog_refs' ? 'catalog' : 'resource'
      next[field] = scope[field].filter(ref => !removed.has(objectKeyId({ type, ...ref })))
    } else {
      const type = plainScopeKinds[field]
      next[field] = scope[field].filter(id => !removed.has(objectKeyId({ type, id })))
    }
  }
  return next
}

const plainScopeKinds = {
  node_ids: 'node', edge_ids: 'edge', mapping_ids: 'mapping', capability_ids: 'capability',
  production_section_ids: 'production_section', baseline_role_ids: 'baseline_role',
  production_relation_ids: 'production_relation', pvc_oven_node_ids: 'pvc_oven_mode',
  rule_applicability_ids: 'rule_applicability',
} as const

export function publicationObjectsV2(draft: DraftV2 | ReleaseV2) {
  const rows = rowsV2(draft)
  return rows.map(entry => {
    const { key, row } = entry
    const dependencies: ObjectKey[] = []
    const add = (type: typeof plainScopeKinds[keyof typeof plainScopeKinds], id: string | null) => {
      if (id !== null) dependencies.push({ type, id })
    }
    const addMany = (type: Parameters<typeof add>[0], ids: string[]) => ids.forEach(id => add(type, id))
    if ('rule_applicability_ids' in row) addMany('rule_applicability', row.rule_applicability_ids)
    if ('resource_refs' in row) dependencies.push(...row.resource_refs.map(ref => ({ type: 'resource' as const, ...ref })))
    if ('node_id' in row && key.type !== 'node') add('node', row.node_id)
    if ('edge_id' in row && key.type !== 'edge') add('edge', row.edge_id)
    if ('production_section_id' in row && key.type !== 'production_section') {
      add('production_section', row.production_section_id)
    }
    if ('mapping_ids' in row) addMany('mapping', row.mapping_ids)
    if ('position_mapping_ids' in row) addMany('mapping', row.position_mapping_ids)
    if ('binding_status' in row && row.binding_status === 'mapped') {
      addMany('mapping', draft.mappings.filter(mapping => mapping.node_id === row.node_id).map(mapping => mapping.mapping_id))
    }
    if ('from_id' in row) {
      add('node', row.from_id)
      add('node', row.to_id)
      if (row.route_status === 'allowed') addMany('capability', [
        ...row.production_capability_ids, ...row.storage_capability_ids, ...row.transit_capability_ids,
      ])
    }
    if ('purpose' in row && row.route_status === 'allowed') addMany('capability', row.capability_ids)
    if (('from_id' in row || 'purpose' in row) && row.route_status === 'allowed') {
      const target = 'to_id' in row ? row.to_id : draft.edges.find(edge => edge.edge_id === row.edge_id)?.to_id
      if (target && draft.pvc_oven_modes.some(oven => oven.node_id === target)) add('pvc_oven_mode', target)
    }
    if ('configuration' in row) {
      addMany('capability', draft.capabilities.filter(cap => cap.node_id === row.node_id && cap.operation === 'dry')
        .map(cap => cap.capability_id))
    }
    if ('capability_id' in row && row.operation === 'dry' && draft.pvc_oven_modes.some(oven => oven.node_id === row.node_id)) {
      add('pvc_oven_mode', row.node_id)
    }
    if ('target' in row) {
      dependencies.push(row.target)
      if (row.status === 'applicable' && row.rule_ref) dependencies.push({ type: 'rule', ...row.rule_ref })
    }
    if ('rule_id' in row && row.kind === 'set' && row.definition.coverage) {
      dependencies.push(...row.definition.coverage.catalog_refs.map(ref => ({ type: 'catalog' as const, ...ref })))
    }
    if ('metering' in row && row.metering) {
      add('node', row.metering.node_id)
      addMany('edge', row.metering.edge_ids)
    }
    const token = objectKeyId(key)
    if (key.type === 'node' || key.type === 'baseline_role') {
      addMany('rule_applicability', draft.rule_applicability.filter(item =>
        objectKeyId(item.target) === token).map(item => item.applicability_id))
      dependencies.push(...draft.resources.filter(item => item.targets.some(target =>
        objectKeyId(target) === token)).map(item =>
        ({ type: 'resource' as const, id: item.resource_id, version: item.version })))
    }
    const parent = 'purpose' in row ? draft.edges.find(edge => edge.edge_id === row.edge_id) : null
    const selectable = parent ? parent.route_status === 'purpose_restricted' : key.type !== 'purpose_permission'
    return { ...entry, selectable, dependencies: canonicalKeys(dependencies) }
  })
}

export function expandScopeDependencies(rows: ReturnType<typeof publicationObjectsV2>, roots: readonly ObjectKey[]) {
  const index = new Map(rows.map(entry => [objectKeyId(entry.key), entry]))
  const visited = new Set<string>()
  const found: ObjectKey[] = []
  const missing: ObjectKey[] = []
  const queue = [...canonicalKeys(roots)]
  for (let i = 0; i < queue.length; i++) {
    const key = queue[i]
    if (!isObjectKey(key)) continue
    const id = objectKeyId(key)
    if (visited.has(id)) continue
    visited.add(id)
    const row = index.get(id)
    if (!row) missing.push(key)
    else {
      found.push(key)
      queue.push(...row.dependencies)
    }
  }
  const rootIds = new Set(roots.map(objectKeyId))
  return { dependencies: canonicalKeys(found.filter(key => !rootIds.has(objectKeyId(key)))), missing: canonicalKeys(missing) }
}

export function scopeIncludesV2(scope: ScopeV2, key: ObjectKey): boolean {
  const identity = objectKeyId(key)
  return scopeKeysV2(scope).some(selected => objectKeyId(selected) === identity)
}

export function scopeProblemsV2(scope: ScopeV2, rows: ReturnType<typeof publicationObjectsV2>,
  effectiveKeys: readonly ObjectKey[] | null) {
  const all = new Map(rows.map(row => [objectKeyId(row.key), row]))
  const keys = scopeKeysV2(scope)
  const selected = new Set(keys.map(objectKeyId))
  const effective = effectiveKeys === null ? null : new Set(effectiveKeys.map(objectKeyId))
  const issues: { reason: 'candidate_has_scope' | 'no_nodes' | 'missing' | 'inactive' | 'binding' |
    'unverified' | 'review_required' | 'out_of_scope'; key: ObjectKey | null; dependency?: ObjectKey }[] = []
  if (scope.purpose === 'candidate' && keys.length) issues.push({ key: null, reason: 'candidate_has_scope' })
  if (scope.purpose === 'confirmed' && !scope.node_ids.length) issues.push({ key: null, reason: 'no_nodes' })
  for (const key of keys) {
    const id = objectKeyId(key)
    const entry = all.get(id)
    if (!entry) {
      issues.push({ key, reason: 'missing' })
      continue
    }
    if (!entry.selectable) issues.push({ key, reason: 'inactive' })
    const row = entry.row
    if ('binding_status' in row && (row.binding_status === 'pending' || row.binding_status === 'mapped' &&
        !entry.dependencies.some(dependency => dependency.type === 'mapping'))) issues.push({ key, reason: 'binding' })
    if (effective === null) issues.push({ key, reason: 'unverified' })
    else if (!effective.has(id)) issues.push({ key, reason: 'review_required' })
    for (const dependency of entry.dependencies) {
      const ref = objectKeyId(dependency)
      if (!all.has(ref)) issues.push({ key, reason: 'missing', dependency })
      else if (!selected.has(ref)) issues.push({ key, reason: 'out_of_scope', dependency })
    }
  }
  return issues
}
