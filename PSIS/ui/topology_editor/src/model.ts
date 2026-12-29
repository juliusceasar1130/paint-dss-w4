import type { DraftV2, ReleaseV2, ObjectKey } from './contracts.generated'
import { isObjectKey, objectKeyId, record } from './objectKey'
import type { DeviceKey, Draft, Group, Node } from './contracts.generated'
export type {
  Background, Baseline, Confirm, DeviceKey, Draft, Edge, GroupPosition, Issue, Mapping, Node, Position, Scope,
} from './contracts.generated'

export type Reviewed = Pick<Node, 'review_status' | 'evidence' | 'owner' | 'effective_from' | 'context'>
export type ReviewKind = 'mapping' | 'node' | 'edge'
export type ObjectRef = { type: ReviewKind | 'group' | 'model' | 'proxy'; id: string }

export const nodeKinds = { buffer: '缓存', process: '工序', transfer: '转挂', boundary: '边界' }
export const edgeKinds = { forward: '常规', cross_line: '跨线', sequencing: '排序', rework: '返工', bypass: '旁路' }
export const routeStatuses = { allowed: '允许', conditional: '条件', blocked: '禁行', unknown: '未知' }
export const bindingStatuses = { mapped: '已映射', not_required: '无需绑定', pending: '待绑定' }
export const objectKinds = { mapping: '映射', node: '节点', edge: '连线', group: '分组', model: '模型', proxy: '汇总连线' }
export const keyId = ({ plc, tag }: DeviceKey) => JSON.stringify([plc, tag])
export const keyText = ({ plc, tag }: DeviceKey) => `${plc} / ${tag}`
export const codeOrder = (a: string, b: string) => a < b ? -1 : Number(a > b)
export const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b)
export const reviewFields = (): Reviewed => ({
  review_status: 'draft', evidence: [], owner: null, effective_from: null, context: null,
})

export function reviewed(draft: Draft | null, type: ReviewKind, id: string) {
  if (type === 'node') return draft?.nodes.find(item => item.node_id === id)
  if (type === 'edge') return draft?.edges.find(item => item.edge_id === id)
  return draft?.mappings.find(item => item.mapping_id === id)
}

export function ancestors(groups: Group[], groupId: string | null): string[] {
  const chain: string[] = []
  let parent = groupId
  while (parent !== null && !chain.includes(parent)) {
    const group = groups.find(item => item.group_id === parent)
    if (!group) break
    chain.push(parent)
    parent = group.parent_group_id
  }
  return chain
}

export const hasOwn = <T>(record: Record<string, T>, id: string): T | undefined =>
  Object.prototype.hasOwnProperty.call(record, id) ? record[id] : undefined

export { isDraftV1, isDraftV2, isReleaseV1, isReleaseV2, cloneDocument } from './objectKey'
export type { DraftDocument, ReleaseDocument, ModelDocument, LocationKey } from './objectKey'
export type { DraftV2, ReleaseV2, ObjectKey, ScopeV2, IssueV2 } from './contracts.generated'

export const thirdBatchCollections = ['rules', 'rule_applicability', 'catalogs', 'resources'] as const
export const v2Collections = {
  nodes: 'node_id', edges: 'edge_id', mappings: 'mapping_id',
  capabilities: 'capability_id', purpose_permissions: 'edge_id',
  production_sections: 'production_section_id', baseline_roles: 'role_id',
  production_relations: 'relation_id', pvc_oven_modes: 'node_id',
  rule_applicability: 'applicability_id', rules: 'rule_id', catalogs: 'catalog_id', resources: 'resource_id',
} as const

export type CollectionV2 = keyof typeof v2Collections
export type RowV2 = DraftV2[CollectionV2][number]
const collectionTypes = {
  nodes: 'node', edges: 'edge', mappings: 'mapping', capabilities: 'capability',
  purpose_permissions: 'purpose_permission', production_sections: 'production_section',
  baseline_roles: 'baseline_role', production_relations: 'production_relation',
  pvc_oven_modes: 'pvc_oven_mode', rule_applicability: 'rule_applicability',
  rules: 'rule', catalogs: 'catalog', resources: 'resource',
} as const satisfies Record<CollectionV2, ObjectKey['type']>

export function rowKey(collection: CollectionV2, row: unknown): ObjectKey | null {
  if (!record(row)) return null
  const type = collectionTypes[collection]
  const identity = { type, id: row[v2Collections[collection]] }
  const key = type === 'purpose_permission' ? { ...identity, purpose: row.purpose } :
    type === 'rule' || type === 'catalog' || type === 'resource' ? { ...identity, version: row.version } : identity
  return isObjectKey(key) ? key : null
}

export function rowsV2(model: DraftV2 | ReleaseV2) {
  return (Object.keys(v2Collections) as CollectionV2[]).flatMap(collection =>
    model[collection].map((row, index) => {
      const key = rowKey(collection, row)
      if (!key) throw new Error(`FORMAT_INVALID: /${collection}/${index}`)
      return { collection, row, key, path: `/${collection}/${index}` }
    }))
}

export function indexV2(model: DraftV2 | ReleaseV2) {
  return new Map(rowsV2(model).map(entry => [objectKeyId(entry.key), entry]))
}

export const editableReviewValues = ({ owner, effective_from, context, evidence }: Reviewed) =>
  ({ owner, effective_from, context, evidence })

export function protectedFieldsMatch(before: DraftV2, after: DraftV2, compareBaseline = true) {
  if (compareBaseline && (!same(before.baseline_boundary, after.baseline_boundary) ||
      !same(before.migration, after.migration))) return false
  // Preserve identity, sequence and all business fields. A server receipt owns status.
  const business = ({ owner: _owner, effective_from: _date, context: _context,
    evidence: _evidence, review_status: _status, ...fields }: RowV2) => fields
  return thirdBatchCollections.every(collection => same(before[collection].map(business), after[collection].map(business)))
}

export function localEditAllowed(before: DraftV2, after: DraftV2, batch3 = false) {
  if (before.schema_version !== after.schema_version || before.document_type !== after.document_type ||
      before.model_id !== after.model_id || before.revision !== after.revision ||
      before.device_sha256 !== after.device_sha256 || before.updated_at !== after.updated_at ||
      !same(before.device_index, after.device_index) ||
      !same(before.baseline_boundary, after.baseline_boundary) || !same(before.migration, after.migration) ||
      (!batch3 && !protectedFieldsMatch(before, after, false))) return false
  const index = indexV2(before)
  return rowsV2(after).every(({ row, key }) =>
    row.review_status === (index.get(objectKeyId(key))?.row.review_status ?? 'draft'))
}
