import type { DeviceKey, Mapping } from './model'
import { keyId, reviewFields } from './model'
import type { DraftDocument, ModelDocument } from './objectKey'
import { atomicGraphEdit, deleteObjectV2, GraphEditError } from './graph'

export type BindingPlan = {
  label: string
  mode: Mapping['mode']
  assignments: { nodeId: string; keys: DeviceKey[] }[]
  replace: string[]
}

export function mappingKeys(draft: ModelDocument, mapping: Pick<Mapping, 'mode' | 'process_area' | 'selected_keys'> &
  { resolved_keys?: DeviceKey[] }): DeviceKey[] {
  if (mapping.resolved_keys) return mapping.resolved_keys
  return mapping.mode === 'selected' ? mapping.selected_keys : [...new Map(draft.device_index
    .filter(row => row.process_area === mapping.process_area)
    .map(row => [keyId(row), { plc: row.plc, tag: row.tag }])).values()]
}

export function bindingConflicts(draft: DraftDocument, plan: BindingPlan) {
  const owners = new Map<string, Mapping[]>()
  for (const mapping of draft.mappings.filter(row => !plan.replace.includes(row.mapping_id))) {
    for (const key of mappingKeys(draft, mapping)) {
      const id = keyId(key)
      owners.set(id, [...(owners.get(id) ?? []), mapping])
    }
  }
  const excluded = new Map(draft.excluded_keys.map(key => [keyId(key), key.reason]))
  const seen = new Set<string>()
  return plan.assignments.flatMap(assignment =>
    mappingKeys(draft, { mode: plan.mode, process_area: plan.label, selected_keys: assignment.keys })
      .flatMap(key => {
        const id = keyId(key)
        const overlaps = owners.get(id) ?? []
        const duplicate = seen.has(id)
        seen.add(id)
        return overlaps.length || duplicate || excluded.has(id) ?
          [{ key, overlaps, duplicate, exclusion: excluded.get(id) }] : []
      }))
}

export function applyBinding(draft: DraftDocument, plan: BindingPlan, ids: string[], evidence?: string) {
  if (draft.schema_version === '2.0') {
    atomicGraphEdit(draft, copy => {
      if (ids.length !== plan.assignments.length || new Set(ids).size !== ids.length ||
          ids.some(id => !id || copy.mappings.some(row => row.mapping_id === id)) ||
          plan.assignments.some(row => !copy.nodes.some(node => node.node_id === row.nodeId))) {
        throw new GraphEditError('绑定计划包含无效的节点或映射键。')
      }
      for (const id of plan.replace) deleteObjectV2(copy, { type: 'mapping', id })
      const assignments = plan.assignments.map(assignment => ({
        ...assignment, keys: [...new Map(assignment.keys.map(key => [keyId(key), key])).values()],
      }))
      applyBindingRows(copy, { ...plan, assignments }, ids, evidence)
    })
    return
  }
  applyBindingRows(draft, plan, ids, evidence)
}

function applyBindingRows(draft: DraftDocument, plan: BindingPlan, ids: string[], evidence?: string) {
  const formerlyMapped = new Set(draft.mappings.filter(row => plan.replace.includes(row.mapping_id)).map(row => row.node_id))
  draft.mappings = draft.mappings.filter(row => !plan.replace.includes(row.mapping_id))
  draft.scope.mapping_ids = draft.scope.mapping_ids.filter(id => !plan.replace.includes(id))
  plan.assignments.forEach((assignment, index) => {
    const node = draft.nodes.find(row => row.node_id === assignment.nodeId)
    if (!node) return
    node.binding_status = 'mapped'
    draft.mappings.push({
      ...reviewFields(), mapping_id: ids[index], node_id: node.node_id, process_area: plan.label,
      mode: plan.mode, selected_keys: plan.mode === 'all' ? [] : assignment.keys.map(({ plc, tag }) => ({ plc, tag })),
      evidence: evidence?.trim() ? [{ source: '设备配置', version_or_date: draft.device_sha256, locator: evidence }] : [],
    })
  })
  for (const node of draft.nodes) {
    if (formerlyMapped.has(node.node_id) && !draft.mappings.some(row => row.node_id === node.node_id)) {
      node.binding_status = 'pending'
    }
  }
}
