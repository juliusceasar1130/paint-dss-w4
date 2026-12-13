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
