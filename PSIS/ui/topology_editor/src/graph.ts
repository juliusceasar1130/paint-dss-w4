import type { Edge, GroupPosition, Node, ObjectRef, Position } from './model'
import { ancestors, codeOrder, hasOwn, reviewFields } from './model'
import type { Permission } from './api'
import type { BaselineV2, Capability, ChannelIdentity, DraftV2, EdgeV2, ExitPath, NodeV2, ObjectKey,
  PermitView, ProcessSection, ProductionSection, PvcOvenMode, PurposePermission, BaselineRole, ProductionRelation,
  Resource, RuleApplicability } from './contracts.generated'
import { canonicalKeys, cloneDocument, objectKeyId, purposes } from './objectKey'
import type { DraftDocument, ModelDocument } from './objectKey'
import { indexV2, localEditAllowed, same } from './model'
import { removeScopeKeysV2 } from './scopeSelection'

export function putApplicability(draft: DraftV2, id: string, value: RuleApplicability | null) {
  const prior = draft.rule_applicability.find(ra => ra.applicability_id === id)
  const key = { type: 'rule_applicability', id } as const
  if (value === null && prior?.review_status === 'confirmed') throw new GraphEditError('请先撤回已核挂接。', [key])
  const index = indexV2(draft)
  const holder = value && index.get(objectKeyId(value.target))?.row
  if (value && !holder) throw new GraphEditError('挂接目标不存在。', [value.target])
  const changingTarget = !prior || !value || !same(prior.target, value.target)
  if (changingTarget && prior) {
    const old = index.get(objectKeyId(prior.target))?.row
    if (old && 'rule_applicability_ids' in old) old.rule_applicability_ids = old.rule_applicability_ids.filter(item => item !== id)
    if (old && 'exit_paths' in old) for (const path of old.exit_paths) {
      path.rule_applicability_ids = path.rule_applicability_ids.filter(item => item !== id)
    }
  }
  if (changingTarget && holder && 'rule_applicability_ids' in holder) holder.rule_applicability_ids.push(id)
  const oldIndex = draft.rule_applicability.findIndex(ra => ra.applicability_id === id)
  if (oldIndex < 0) {
    if (value) draft.rule_applicability.push(value)
  } else {
    draft.rule_applicability.splice(oldIndex, 1, ...(value ? [value] : []))
  }
  if (!value) draft.scope = removeScopeKeysV2(draft.scope, [key])
}

export function replaceResource(draft: DraftV2, prior: Resource | undefined, next: Resource | null, displayOnly = false) {
  const old = prior && { type: 'resource', id: prior.resource_id, version: prior.version } as const
  const index = indexV2(draft)
  const refs = (target: Resource['targets'][number]) => {
    const row = index.get(objectKeyId(target))?.row
    if (!row) throw new GraphEditError('资源引用目标不存在。', [target])
    return row && 'resource_refs' in row ? row : null
  }
  if (next && prior && displayOnly) {
    const current = draft.resources.find(row => row.resource_id === prior.resource_id && row.version === prior.version)
    if (current) current.name = next.name
    return
  }
  if (!next && prior && (prior.review_status === 'confirmed' || prior.targets.length || prior.rule_applicability_ids.length)) {
    throw new GraphEditError('仅可删除无引用的待核资源。', old ? [old] : [])
  }
  if (old && prior) {
    for (const target of prior.targets) {
      const row = refs(target)
      if (row) row.resource_refs = row.resource_refs.filter(ref => ref.id !== old.id || ref.version !== old.version)
    }
    draft.resources = draft.resources.filter(row => row.resource_id !== old.id || row.version !== old.version)
    draft.scope = removeScopeKeysV2(draft.scope, [old])
  }
  if (!next) return
  draft.resources.push(next)
  for (const target of next.targets) refs(target)?.resource_refs.push({ id: next.resource_id, version: next.version })
  if (old) for (const ra of draft.rule_applicability) {
    if (same(ra.target, old)) ra.target = { type: 'resource', id: next.resource_id, version: next.version }
  }
}

export const graphKey = (type: 'node' | 'edge' | 'group', id: string) => `${type}:${id}`

export function positions(draft: ModelDocument) {
  const nodes = new Map<string, Position>()
  const groups = new Map<string, GroupPosition>()
  const groupOrder = [...draft.groups].sort((a, b) =>
    ancestors(draft.groups, a.parent_group_id).length - ancestors(draft.groups, b.parent_group_id).length)
  groupOrder.forEach((group, index) => {
    const parent = group.parent_group_id ? groups.get(group.parent_group_id) : undefined
    const sibling = draft.groups.filter(item => item.parent_group_id === group.parent_group_id).indexOf(group)
    groups.set(group.group_id, hasOwn(draft.layout.groups, group.group_id) ?? {
      x: parent ? parent.x + 36 + sibling * 250 : 40 + (index % 3) * 340,
      y: parent ? parent.y + 70 : 80 + Math.floor(index / 3) * 380,
      width: 288, height: 290, collapsed: false,
    })
  })
  const lines = [...new Set(draft.nodes.filter(node => !node.group_id).map(node => node.line))]
    .sort((a, b) => a === null ? 1 : b === null ? -1 : codeOrder(a, b))
  draft.nodes.forEach(node => {
    const parent = node.group_id ? groups.get(node.group_id) : undefined
    const sibling = draft.nodes.filter(item => item.group_id === node.group_id).indexOf(node)
    const linePosition = draft.nodes.filter(item => !item.group_id && item.line === node.line).indexOf(node)
    nodes.set(node.node_id, hasOwn(draft.layout.nodes, node.node_id) ?? {
      x: parent ? parent.x + 22 + (sibling % 2) * 198 : 80 + (linePosition % 6) * 246,
      y: parent ? parent.y + 56 + Math.floor(sibling / 2) * 105 :
        100 + (lines.indexOf(node.line) + Math.floor(linePosition / 6)) * 176,
    })
  })
  return { nodes, groups, groupOrder }
}

type GraphItem = {
  id: string
  ref: { type: 'group' | 'node'; id: string }
  relative: Position
  parentId?: string
  name: string
  group?: GroupPosition
  node?: Node | NodeV2
}
export type GraphLink = {
  id: string
  source: string
  target: string
  originals: (Edge | EdgeV2)[]
  offset: number
  proxy: boolean
}

type ProjectionOptions = {
  localGroup: string | null
  expanded: Set<string>
  permission?: Permission | PermitView
}

export function existingGroup(draft: ModelDocument | null, id: string | null) {
  return draft?.groups.some(group => group.group_id === id) ? id : null
}

export function project(draft: ModelDocument, { localGroup: requestedGroup, expanded, permission }: ProjectionOptions) {
  const localGroup = existingGroup(draft, requestedGroup)
  const { nodes, groups, groupOrder } = positions(draft)
  const allowedNodes = permission ? new Set(permission.node_ids) : null
  const allowedEdges = permission ? new Set(permission.edge_ids) : null
  const groupParents = (id: string | null) => ancestors(draft.groups, id)
  const collapsed = (id: string) => groups.get(id)?.collapsed && !expanded.has(id) && id !== localGroup
  const visibleAncestor = (ids: string[]) => ids.findLast(collapsed)
  const inside = (ids: string[]) => !localGroup || ids.includes(localGroup)
  const visibleNodes = draft.nodes.filter(node =>
    (!allowedNodes || allowedNodes.has(node.node_id)) && inside(groupParents(node.group_id)))
  const groupsForNodes = new Set(visibleNodes.flatMap(node => groupParents(node.group_id)))
  const items: GraphItem[] = []
  for (const group of groupOrder) {
    const identity = group.group_id
    const chain = groupParents(group.parent_group_id)
    const scopeAncestors = groupParents(localGroup)
    if (!inside([identity, ...chain]) && !scopeAncestors.includes(identity)) continue
    if (allowedNodes && !groupsForNodes.has(identity)) continue
    if (visibleAncestor(chain)) continue
    const absolute = groups.get(identity)!
    const parent = group.parent_group_id ? groups.get(group.parent_group_id) : undefined
    items.push({
      id: graphKey('group', identity), ref: { type: 'group', id: identity }, name: group.name,
      group: { ...absolute, collapsed: Boolean(collapsed(identity)) },
      relative: relativeTo(absolute, parent),
      parentId: group.parent_group_id ? graphKey('group', group.parent_group_id) : undefined,
    })
  }
  const endpoints = new Map<string, string>()
  for (const node of visibleNodes) {
    const proxy = visibleAncestor(groupParents(node.group_id))
    if (proxy) {
      endpoints.set(node.node_id, graphKey('group', proxy))
      continue
    }
    const identity = node.node_id
    const absolute = nodes.get(identity)!
    const parent = node.group_id ? groups.get(node.group_id) : undefined
    const id = graphKey('node', identity)
    endpoints.set(node.node_id, id)
    items.push({
      id, ref: { type: 'node', id: identity }, name: node.name, node,
      relative: relativeTo(absolute, parent),
      parentId: node.group_id ? graphKey('group', node.group_id) : undefined,
    })
  }
  const links: GraphLink[] = []
  const proxies = new Map<string, GraphLink>()
  for (const edge of [...draft.edges].sort((a, b) => codeOrder(a.edge_id, b.edge_id))) {
    if (allowedEdges && !allowedEdges.has(edge.edge_id)) continue
    const source = endpoints.get(edge.from_id)
    const target = endpoints.get(edge.to_id)
    if (!source || !target) continue
    const proxy = source.startsWith('group:') || target.startsWith('group:')
    if (!proxy) {
      links.push({ id: graphKey('edge', edge.edge_id), source, target, originals: [edge], offset: 0, proxy })
    } else if (source !== target) {
      const id = 'proxy:' + JSON.stringify([source, target])
      const link = proxies.get(id) ?? { id, source, target, originals: [], offset: 0, proxy }
      link.originals.push(edge)
      proxies.set(id, link)
    }
  }
  links.push(...proxies.values())
  const lanes = new Map<string, GraphLink[]>()
  links.forEach(link => {
    const key = JSON.stringify([link.source, link.target].sort(codeOrder))
    const lane = lanes.get(key) ?? []
    lane.push(link)
    lanes.set(key, lane)
  })
  for (const lane of lanes.values()) {
    lane.sort((a, b) => codeOrder(a.source, b.source) || codeOrder(a.id, b.id))
    lane.forEach((link, index) => {
      link.offset = (index - (lane.length - 1) / 2) * 32
      if (link.source === link.target) link.offset = index * 24
    })
  }
  return { items, links }
}

function relativeTo(absolute: Position, parent: Position | undefined): Position {
  return { x: absolute.x - (parent?.x ?? 0), y: absolute.y - (parent?.y ?? 0) }
}

export function moveItem(draft: DraftDocument, ref: GraphItem['ref'], relative: Position) {
  const { nodes, groups } = positions(draft)
  const group = draft.groups.find(item => item.group_id === ref.id)
  const node = draft.nodes.find(item => item.node_id === ref.id)
  const parentId = ref.type === 'group' ? group?.parent_group_id : node?.group_id
  const parent = parentId ? groups.get(parentId) : undefined
  const absolute = { x: relative.x + (parent?.x ?? 0), y: relative.y + (parent?.y ?? 0) }
  if (ref.type === 'node') {
    draft.layout.nodes = { ...draft.layout.nodes, [ref.id]: absolute }
    return
  }
  const prior = groups.get(ref.id)
  if (!prior) return
  const dx = absolute.x - prior.x
  const dy = absolute.y - prior.y
  for (const descendant of draft.groups) {
    const id = descendant.group_id
    if (id !== ref.id && !ancestors(draft.groups, descendant.parent_group_id).includes(ref.id)) continue
    const position = groups.get(id)!
    draft.layout.groups = { ...draft.layout.groups, [id]: { ...position, x: position.x + dx, y: position.y + dy } }
  }
  for (const member of draft.nodes) {
    if (!ancestors(draft.groups, member.group_id).includes(ref.id)) continue
    const position = nodes.get(member.node_id)!
    draft.layout.nodes = { ...draft.layout.nodes, [member.node_id]: { x: position.x + dx, y: position.y + dy } }
  }
}

export function resizeGroup(draft: DraftDocument, id: string, relative: Omit<GroupPosition, 'collapsed'>) {
  const before = positions(draft)
  const prior = before.groups.get(id)
  if (!prior) return
  const parentId = draft.groups.find(group => group.group_id === id)?.parent_group_id
  const parent = parentId ? before.groups.get(parentId) : undefined
  draft.layout.groups = { ...draft.layout.groups, [id]: {
    ...relative, x: relative.x + (parent?.x ?? 0), y: relative.y + (parent?.y ?? 0), collapsed: prior.collapsed,
  } }
  // Moving the frame's top or left edge must preserve even implicit member positions.
  before.groups.delete(id)
  preservePositions(draft, before)
}

export function reparent(draft: DraftDocument, ref: GraphItem['ref'], parentId: string | null) {
  if (parentId !== null && !existingGroup(draft, parentId)) return
  const absolute = positions(draft)
  if (ref.type === 'node') {
    const row = draft.nodes.find(item => item.node_id === ref.id)
    if (!row || row.group_id === parentId) return
    row.group_id = parentId
  } else {
    const row = draft.groups.find(item => item.group_id === ref.id)
    if (!row || row.parent_group_id === parentId || [parentId, ...ancestors(draft.groups, parentId)].includes(ref.id)) return
    row.parent_group_id = parentId
  }
  preservePositions(draft, absolute)
}

function preservePositions(draft: DraftDocument, before: ReturnType<typeof positions>) {
  const after = positions(draft)
  const moved = (prior: Position, next: Position) => prior.x !== next.x || prior.y !== next.y
  // Fallback placement depends on sibling order. Materialize every shifted survivor from the same snapshot.
  const restore = <T extends Position>(old: Map<string, T>, current: Map<string, T>) =>
    Object.fromEntries([...current].flatMap(([id, next]) => {
      const prior = old.get(id)
      return prior && moved(prior, next) ? [[id, prior] as const] : []
    }))
  draft.layout.nodes = { ...draft.layout.nodes, ...restore(before.nodes, after.nodes) }
  draft.layout.groups = { ...draft.layout.groups, ...restore(before.groups, after.groups) }
}

export function addEdge(draft: DraftDocument, from: string, to: string, id: string = crypto.randomUUID(),
  channel: ChannelIdentity | null = null) {
  if (draft.schema_version === '2.0') {
    if (draft.edges.some(edge => edge.edge_id === id)) throw new GraphEditError('连线 ID 已存在。', [{ type: 'edge', id }])
    const edge: EdgeV2 = {
      ...reviewFields(), edge_id: id, from_id: from, to_id: to, kind: 'forward', route_status: 'unknown',
      note: '', channel_identity: cloneDocument(channel), rule_applicability_ids: [], resource_refs: [],
      production_capability_ids: [], storage_capability_ids: [], transit_capability_ids: [],
    }
    setEdgeV2(draft, edge)
    return id
  }
  draft.edges.push({
    ...reviewFields(), edge_id: id, from_id: from, to_id: to,
    kind: 'forward', route_status: 'unknown', note: '',
  })
  return id
}

export function deleteObject(draft: DraftDocument, ref: ObjectRef, migrateTo = '') {
  if (draft.schema_version === '2.0' && ref.type !== 'group') {
    if (ref.type === 'node' || ref.type === 'edge' || ref.type === 'mapping') {
      if (migrateTo && ref.type === 'node') migrateNodeV2(draft, ref.id, migrateTo)
      else deleteObjectV2(draft, { type: ref.type, id: ref.id })
    }
    return
  }
  if (draft.schema_version === '1.0' && ref.type === 'edge') {
    draft.edges = draft.edges.filter(edge => edge.edge_id !== ref.id)
    draft.scope.edge_ids = draft.scope.edge_ids.filter(id => id !== ref.id)
    draft.baseline.conditional_edge_ids = draft.baseline.conditional_edge_ids.filter(id => id !== ref.id)
  }
  if (ref.type === 'mapping') {
    const nodeId = draft.mappings.find(mapping => mapping.mapping_id === ref.id)?.node_id
    draft.mappings = draft.mappings.filter(mapping => mapping.mapping_id !== ref.id)
    draft.scope.mapping_ids = draft.scope.mapping_ids.filter(id => id !== ref.id)
    const node = draft.nodes.find(item => item.node_id === nodeId)
    if (node?.binding_status === 'mapped' && !draft.mappings.some(mapping => mapping.node_id === nodeId)) {
      node.binding_status = 'pending'
    }
  }
  if (ref.type === 'node') {
    const target = draft.nodes.find(node => node.node_id === migrateTo && node.node_id !== ref.id)
    for (const edge of draft.edges.filter(edge => edge.from_id === ref.id || edge.to_id === ref.id)) {
      if (!target) deleteObject(draft, { type: 'edge', id: edge.edge_id })
      else {
        if (edge.from_id === ref.id) edge.from_id = target.node_id
        if (edge.to_id === ref.id) edge.to_id = target.node_id
        draft.scope.edge_ids = draft.scope.edge_ids.filter(id => id !== edge.edge_id)
      }
    }
    for (const mapping of draft.mappings.filter(item => item.node_id === ref.id)) {
      if (!target) deleteObject(draft, { type: 'mapping', id: mapping.mapping_id })
      else {
        mapping.node_id = target.node_id
        target.binding_status = 'mapped'
        draft.scope.mapping_ids = draft.scope.mapping_ids.filter(id => id !== mapping.mapping_id)
      }
    }
    draft.nodes = draft.nodes.filter(node => node.node_id !== ref.id)
    draft.scope.node_ids = draft.scope.node_ids.filter(id => id !== ref.id)
    draft.baseline.pre_start_ids = draft.baseline.pre_start_ids.filter(id => id !== ref.id)
    draft.baseline.spray_ids = draft.baseline.spray_ids.filter(id => id !== ref.id)
    draft.baseline.stopped_spray_ids = draft.baseline.stopped_spray_ids.filter(id => id !== ref.id)
    delete draft.layout.nodes[ref.id]
  }
  if (ref.type === 'group') {
    const parent = draft.groups.find(group => group.group_id === ref.id)?.parent_group_id ?? null
    const absolute = positions(draft)
    for (const group of draft.groups) if (group.parent_group_id === ref.id) group.parent_group_id = parent
    for (const node of draft.nodes) if (node.group_id === ref.id) node.group_id = parent
    draft.groups = draft.groups.filter(group => group.group_id !== ref.id)
    delete draft.layout.groups[ref.id]
    preservePositions(draft, absolute)
  }
  if (draft.schema_version === '1.0' && draft.scope.purpose === 'confirmed' && !draft.scope.node_ids.length) {
    draft.scope = { ...draft.scope, purpose: 'candidate', mapping_ids: [], edge_ids: [] }
  }
}

export class GraphEditError extends Error {
  constructor(message: string, readonly blockingKeys: ObjectKey[] = []) { super(message) }
}

export function atomicGraphEdit(draft: DraftV2, edit: (copy: DraftV2) => void) {
  const copy = cloneDocument(draft)
  edit(copy)
  if (!localEditAllowed(draft, copy)) throw new GraphEditError('编辑涉及只读字段或无效对象身份。')
  const previous = new Set(referenceMismatches(draft).map(objectKeyId))
  const blocking = referenceMismatches(copy).filter(key => !previous.has(objectKeyId(key)))
  if (blocking.length) throw new GraphEditError('结构操作会破坏第三批引用。', blocking)
  Object.assign(draft, copy)
}

function referenceMismatches(draft: DraftV2) {
  const index = indexV2(draft)
  const blockers: ObjectKey[] = []
  const applicability = new Map(draft.rule_applicability.map(row => [row.applicability_id, objectKeyId(row.target)]))
  const resources = new Map(draft.resources.map(row => [
    objectKeyId({ type: 'resource', id: row.resource_id, version: row.version }),
    new Set(row.targets.map(objectKeyId)),
  ]))
  for (const [id, { row }] of index) {
    if ('rule_applicability_ids' in row) {
      const refs = new Set([...row.rule_applicability_ids,
        ...('exit_paths' in row ? row.exit_paths.flatMap(path => path.rule_applicability_ids) : [])])
      for (const ref of refs) {
        if (applicability.get(ref) !== id) blockers.push({ type: 'rule_applicability', id: ref })
      }
      for (const [ref, target] of applicability) {
        if (target === id && !refs.has(ref)) blockers.push({ type: 'rule_applicability', id: ref })
      }
    }
    if ('resource_refs' in row) {
      const refs = new Set(row.resource_refs.map(ref => objectKeyId({ type: 'resource', ...ref })))
      for (const resource of draft.resources) {
        const key = { type: 'resource', id: resource.resource_id, version: resource.version } as const
        const ref = objectKeyId(key)
        if (refs.has(ref) !== resources.get(ref)!.has(id)) blockers.push(key)
        refs.delete(ref)
      }
      for (const ref of row.resource_refs) {
        const key = { type: 'resource', ...ref } as const
        if (refs.has(objectKeyId(key))) blockers.push(key)
      }
    }
  }
  return canonicalKeys(blockers)
}

export function channelsIndistinguishable(a: ChannelIdentity, b: ChannelIdentity) {
  if (a.channel_id === b.channel_id) return true
  if (a.station_sequence.length && b.station_sequence.length) {
    return a.station_sequence.some(station => b.station_sequence.includes(station))
  }
  return a.evidence.source === b.evidence.source && a.evidence.version_or_date === b.evidence.version_or_date &&
    a.evidence.locator === b.evidence.locator
}

const completeChannel = (channel: ChannelIdentity | null): channel is ChannelIdentity => !!channel &&
  !!channel.channel_id.trim() && [channel.evidence.source, channel.evidence.version_or_date, channel.evidence.locator]
    .every(field => field.trim())

function replaceRow<T>(rows: T[], value: T, matches: (item: T) => boolean) {
  const index = rows.findIndex(matches)
  if (index < 0) rows.push(value)
  else rows[index] = value
}

export function setEdgeV2(draft: DraftV2, edge: EdgeV2) {
  atomicGraphEdit(draft, copy => updateEdges(copy, [edge]))
}

function updateEdges(copy: DraftV2, edges: EdgeV2[]) {
  const existing = new Map(copy.edges.map(edge => [edge.edge_id, edge]))
  const nextEdges = cloneDocument(edges)
  const changed: string[] = []
  for (const edge of nextEdges) replaceRow(copy.edges, edge, item => item.edge_id === edge.edge_id)
  for (const edge of nextEdges) {
    if (![edge.from_id, edge.to_id].every(id => copy.nodes.some(node => node.node_id === id))) {
      throw new GraphEditError('连线端点不存在。')
    }
    const prior = existing.get(edge.edge_id)
    const reconnected = prior && (prior.from_id !== edge.from_id || prior.to_id !== edge.to_id)
    const needsDistinctChannel = !prior || reconnected
    if (needsDistinctChannel || !same(prior.channel_identity, edge.channel_identity)) {
      const blockers = copy.edges.filter(item => {
        if (item.edge_id === edge.edge_id || item.from_id !== edge.from_id || item.to_id !== edge.to_id) return false
        if (!completeChannel(edge.channel_identity) || !completeChannel(item.channel_identity)) return needsDistinctChannel
        return channelsIndistinguishable(edge.channel_identity, item.channel_identity)
      })
      if (blockers.length) throw new GraphEditError('同向通道须提供可区分的实体路径。',
        blockers.map(item => ({ type: 'edge', id: item.edge_id })))
    }
    if (edge.route_status !== 'allowed') {
      edge.production_capability_ids = []
      edge.storage_capability_ids = []
      edge.transit_capability_ids = []
    }
    if (reconnected) {
      const resources = copy.resources.filter(item => {
        const meter = item.metering
        return meter?.edge_ids.includes(edge.edge_id) &&
          (meter.kind === 'in_edges' && meter.node_id !== edge.to_id ||
            meter.kind === 'out_edges' && meter.node_id !== edge.from_id)
      })
      if (resources.length) throw new GraphEditError('重连会破坏共享资源的计量边引用。', resources.map(item =>
        ({ type: 'resource', id: item.resource_id, version: item.version })))
      const retained = retainTargetCapabilities(copy, edge.to_id)
      edge.production_capability_ids = edge.production_capability_ids.filter(retained)
      edge.storage_capability_ids = edge.storage_capability_ids.filter(retained)
      edge.transit_capability_ids = edge.transit_capability_ids.filter(retained)
      for (const permission of copy.purpose_permissions.filter(item => item.edge_id === edge.edge_id)) {
        permission.capability_ids = permission.capability_ids.filter(retained)
      }
      const roles = copy.baseline_roles.filter(role => role.edge_id === edge.edge_id && role.node_id !== edge.to_id)
      deleteClosure(copy, roles.map(role => ({ type: 'baseline_role', id: role.role_id })))
      changed.push(edge.edge_id)
      copy.scope = removeScopeKeysV2(copy.scope, [{ type: 'edge', id: edge.edge_id }])
    }
    if (reconnected || edge.route_status !== 'purpose_restricted') {
      copy.scope = removeScopeKeysV2(copy.scope, purposes.map(purpose =>
        ({ type: 'purpose_permission', id: edge.edge_id, purpose })))
    }
  }
  for (const id of changed) removeBrokenPaths(copy, id)
}

const retainTargetCapabilities = (draft: DraftV2, target: string) => (id: string) =>
  draft.capabilities.some(item => item.capability_id === id && item.node_id === target)

export function setPurposeV2(draft: DraftV2, permission: PurposePermission) {
  atomicGraphEdit(draft, copy => {
    const edge = copy.edges.find(item => item.edge_id === permission.edge_id)
    if (edge?.route_status !== 'purpose_restricted') throw new GraphEditError('先启用按用途许可。')
    if (!permission.capability_ids.every(retainTargetCapabilities(copy, edge.to_id))) {
      throw new GraphEditError('用途许可引用须归目标节点。')
    }
    replaceRow(copy.purpose_permissions, cloneDocument(permission), item =>
      item.edge_id === permission.edge_id && item.purpose === permission.purpose)
  })
}

const stepsFor = {
  electrocoat: ['electrocoat'], dry: ['dry'], sand: ['sand'], spray: ['pvc_seal', 'main_color', 'blacktop', 'respray'],
} satisfies Record<NonNullable<Capability['operation']>, Capability['step_codes']>

export function setNodeV2(draft: DraftV2, node: NodeV2) {
  atomicGraphEdit(draft, copy => {
    if ((node.group_id !== null && !existingGroup(copy, node.group_id)) ||
        (node.process_section_id !== null && !copy.process_sections.some(item => item.section_id === node.process_section_id))) {
      throw new GraphEditError('节点分组或工段引用无效。')
    }
    if (copy.pvc_oven_modes.some(item => item.node_id === node.node_id) &&
        !copy.process_sections.some(item => item.section_id === node.process_section_id && item.kind === 'pvc')) {
      throw new GraphEditError('先核对并处理该节点的烘房配置。', [{ type: 'pvc_oven_mode', id: node.node_id }])
    }
    replaceRow(copy.nodes, cloneDocument(node), item => item.node_id === node.node_id)
  })
}

export function setCapabilityV2(draft: DraftV2, capability: Capability) {
  atomicGraphEdit(draft, copy => {
    const node = copy.nodes.find(item => item.node_id === capability.node_id)
    if (!node) throw new GraphEditError('能力所属节点不存在。')
    if (capability.kind === 'operation'
      ? !capability.operation || !capability.step_codes.length ||
        !capability.step_codes.every(step => (stepsFor[capability.operation!] as readonly string[]).includes(step))
      : capability.operation !== null || capability.step_codes.length > 0) {
      throw new GraphEditError('能力类别、具体作业与工序码不匹配。')
    }
    if (copy.capabilities.some(item => item.capability_id !== capability.capability_id &&
        item.node_id === node.node_id && item.kind === capability.kind && item.operation === capability.operation)) {
      throw new GraphEditError('节点已登记该项能力。')
    }
    if (capability.exit_paths.length && capability.kind !== 'storage') throw new GraphEditError('仅暂存能力登记出路。')
    validatePaths(copy, node.node_id, capability.exit_paths)
    const current = copy.capabilities.find(item => item.capability_id === capability.capability_id)
    if (current && current.node_id !== capability.node_id) throw new GraphEditError('能力须保留所属节点。')
    replaceRow(copy.capabilities, cloneDocument(capability), item => item.capability_id === capability.capability_id)
  })
}

export function setPvcOvenModeV2(draft: DraftV2, mode: PvcOvenMode) {
  atomicGraphEdit(draft, copy => {
    const node = copy.nodes.find(item => item.node_id === mode.node_id)
    if (!copy.process_sections.some(section => section.section_id === node?.process_section_id && section.kind === 'pvc') ||
        !copy.capabilities.some(cap => cap.node_id === mode.node_id && cap.operation === 'dry')) {
      throw new GraphEditError('烘房配置须关联 PVC 工段内的烘干能力。')
    }
    validatePaths(copy, mode.node_id, mode.exit_paths)
    replaceRow(copy.pvc_oven_modes, cloneDocument(mode), item => item.node_id === mode.node_id)
  })
}

function validatePaths(draft: DraftV2, nodeId: string, paths: ExitPath[]) {
  for (const path of paths) {
    if (!path.edge_ids.length || new Set(path.edge_ids).size !== path.edge_ids.length) {
      throw new GraphEditError('出路须包含非重复的有序边。')
    }
    let here = nodeId
    for (const id of path.edge_ids) {
      const edge = draft.edges.find(item => item.edge_id === id)
      if (!edge || edge.from_id !== here) throw new GraphEditError('出路存在断链或方向不符。', [{ type: 'edge', id }])
      here = edge.to_id
    }
  }
}

export function setProcessSectionV2(draft: DraftV2, section: ProcessSection) {
  atomicGraphEdit(draft, copy => replaceRow(copy.process_sections, cloneDocument(section), item => item.section_id === section.section_id))
}

export function setProductionSectionV2(draft: DraftV2, section: ProductionSection) {
  atomicGraphEdit(draft, copy => {
    const parent = copy.process_sections.find(item => item.section_id === section.process_section_id)
    if (!parent || ((parent.kind === 'topcoat_main' || parent.kind === 'topcoat_bypass_41') &&
        section.line_policy !== 'same_line')) throw new GraphEditError('区间工段或线别策略不符。')
    replaceRow(copy.production_sections, cloneDocument(section), item => item.production_section_id === section.production_section_id)
  })
}

export function setProductionRelationV2(draft: DraftV2, relation: ProductionRelation) {
  atomicGraphEdit(draft, copy => {
    if (!copy.edges.some(item => item.edge_id === relation.edge_id) ||
        !copy.production_sections.some(item => item.production_section_id === relation.production_section_id)) {
      throw new GraphEditError('生产关系须引用现存连线及生产区间。')
    }
    replaceRow(copy.production_relations, cloneDocument(relation), item => item.relation_id === relation.relation_id)
  })
}

export function setBaselineRoleV2(draft: DraftV2, role: BaselineRole) {
  atomicGraphEdit(draft, copy => {
    const validSection = copy.production_sections.some(item => item.production_section_id === role.production_section_id)
    const edge = copy.edges.find(item => item.edge_id === role.edge_id)
    if (!copy.nodes.some(item => item.node_id === role.node_id) ||
        !role.mapping_ids.every(id => copy.mappings.some(item => item.mapping_id === id && item.node_id === role.node_id)) ||
        (role.kind === 'delivery_point' ? role.edge_id !== null || role.production_section_id !== null : !validSection) ||
        (role.kind === 'spray_production_entry' ? edge?.to_id !== role.node_id : role.edge_id !== null)) {
      throw new GraphEditError('基准角色的节点、边、区间或映射不符。')
    }
    replaceRow(copy.baseline_roles, cloneDocument(role), item => item.role_id === role.role_id)
  })
}

export function setBaselineV2(draft: DraftV2, baseline: BaselineV2) {
  atomicGraphEdit(draft, copy => {
    if (!baseline.stopped_spray_ids.every(id => baseline.spray_ids.includes(id)) ||
        baseline.pre_start_ids.some(id => baseline.spray_ids.includes(id)) ||
        ![...baseline.pre_start_ids, ...baseline.spray_ids].every(id => copy.nodes.some(node => node.node_id === id)) ||
        ![...baseline.conditional_edge_ids, ...baseline.conditional_purposes.map(key => key.edge_id)]
          .every(id => copy.edges.some(edge => edge.edge_id === id))) {
      throw new GraphEditError('基准清单包含无效引用或不相容的登记。')
    }
    copy.baseline = cloneDocument(baseline)
  })
}

function removeBrokenPaths(draft: DraftV2, edgeId: string) {
  for (const item of [...draft.capabilities, ...draft.pvc_oven_modes]) {
    item.exit_paths = item.exit_paths.filter(path => {
      if (!path.edge_ids.includes(edgeId)) return true
      try {
        validatePaths(draft, item.node_id, [path])
        return true
      } catch (error) {
        if (!(error instanceof GraphEditError)) throw error
        return false
      }
    })
  }
}

export function deleteObjectV2(draft: DraftV2, key: ObjectKey | { type: 'process_section'; id: string }) {
  return atomicGraphEdit(draft, copy => {
    if (key.type !== 'process_section') {
      deleteClosure(copy, [key])
      return
    }
    const blockers: ObjectKey[] = copy.rule_applicability.filter(item => item.process_section_id === key.id)
      .map(item => ({ type: 'rule_applicability', id: item.applicability_id }))
    if (blockers.length) throw new GraphEditError('工段受既有适用性引用。', canonicalKeys(blockers))
    deleteClosure(copy, [
      ...copy.production_sections.filter(item => item.process_section_id === key.id)
        .map(item => ({ type: 'production_section' as const, id: item.production_section_id })),
      ...copy.pvc_oven_modes.filter(mode => copy.nodes.some(node => node.node_id === mode.node_id &&
        node.process_section_id === key.id)).map(mode => ({ type: 'pvc_oven_mode' as const, id: mode.node_id })),
    ])
    copy.process_sections = copy.process_sections.filter(item => item.section_id !== key.id)
    for (const node of copy.nodes.filter(item => item.process_section_id === key.id)) node.process_section_id = null
  })
}

function deleteClosure(draft: DraftV2, roots: ObjectKey[]) {
  const pending = [...roots]
  const deleted = new Map<string, ObjectKey>()
  const has = (type: Exclude<ObjectKey['type'], 'purpose_permission' | 'rule' | 'catalog' | 'resource'>, id: string | null) =>
    id !== null && deleted.has(objectKeyId({ type, id }))
  for (let i = 0; i < pending.length; i++) {
    const key = pending[i]
    const token = objectKeyId(key)
    if (deleted.has(token)) continue
    deleted.set(token, key)
    const enqueue = (type: 'edge' | 'mapping' | 'capability' | 'production_relation' | 'baseline_role' | 'pvc_oven_mode', ids: string[]) =>
      pending.push(...ids.map(id => ({ type, id })))
    if (key.type === 'node') {
      enqueue('edge', draft.edges.filter(item => item.from_id === key.id || item.to_id === key.id).map(item => item.edge_id))
      enqueue('mapping', draft.mappings.filter(item => item.node_id === key.id).map(item => item.mapping_id))
      enqueue('capability', draft.capabilities.filter(item => item.node_id === key.id).map(item => item.capability_id))
      enqueue('baseline_role', draft.baseline_roles.filter(item => item.node_id === key.id).map(item => item.role_id))
      if (draft.pvc_oven_modes.some(item => item.node_id === key.id)) enqueue('pvc_oven_mode', [key.id])
    }
    if (key.type === 'edge') {
      pending.push(...draft.purpose_permissions.filter(item => item.edge_id === key.id)
        .map(item => ({ type: 'purpose_permission' as const, id: key.id, purpose: item.purpose })))
    }
    if (key.type === 'edge' || key.type === 'production_section') {
      const uses = (item: BaselineRole | ProductionRelation) =>
        key.type === 'edge' ? item.edge_id === key.id : item.production_section_id === key.id
      enqueue('production_relation', draft.production_relations.filter(uses).map(item => item.relation_id))
      enqueue('baseline_role', draft.baseline_roles.filter(uses).map(item => item.role_id))
    }
    if (key.type === 'capability') {
      const cap = draft.capabilities.find(item => item.capability_id === key.id)
      if (cap?.operation === 'dry' && draft.pvc_oven_modes.some(item => item.node_id === cap.node_id) &&
          !draft.capabilities.some(item => item.capability_id !== key.id && item.node_id === cap.node_id && item.operation === 'dry')) {
        enqueue('pvc_oven_mode', [cap.node_id])
      }
    }
  }
  const changedPaths = [...draft.capabilities, ...draft.pvc_oven_modes].flatMap(item => item.exit_paths)
    .filter(path => path.edge_ids.some(id => has('edge', id)) ||
      path.edge_ids.some(id => deleted.has(objectKeyId({ type: 'purpose_permission', id, purpose: path.purpose }))))
  const blocked: ObjectKey[] = [...deleted.values()].filter(key =>
    key.type === 'rule' || key.type === 'rule_applicability' || key.type === 'catalog' || key.type === 'resource')
  blocked.push(...draft.rule_applicability.filter(item => deleted.has(objectKeyId(item.target)) ||
    has('production_section', item.production_section_id))
    .map(item => ({ type: 'rule_applicability' as const, id: item.applicability_id })))
  blocked.push(...draft.resources.filter(item => item.targets.some(target => deleted.has(objectKeyId(target))) ||
    item.position_mapping_ids.some(id => has('mapping', id)) ||
    (item.metering && (has('node', item.metering.node_id) || item.metering.edge_ids.some(id => has('edge', id)))))
    .map(item => ({ type: 'resource' as const, id: item.resource_id, version: item.version })))
  if (blocked.length) throw new GraphEditError('结构操作受第三批对象引用阻挡。', canonicalKeys(blocked))
  const mapped = new Set(draft.mappings.filter(item => has('mapping', item.mapping_id)).map(item => item.node_id))
  draft.nodes = draft.nodes.filter(item => !has('node', item.node_id))
  draft.edges = draft.edges.filter(item => !has('edge', item.edge_id))
  draft.mappings = draft.mappings.filter(item => !has('mapping', item.mapping_id))
  draft.capabilities = draft.capabilities.filter(item => !has('capability', item.capability_id))
  draft.purpose_permissions = draft.purpose_permissions.filter(item =>
    !deleted.has(objectKeyId({ type: 'purpose_permission', id: item.edge_id, purpose: item.purpose })))
  draft.production_sections = draft.production_sections.filter(item => !has('production_section', item.production_section_id))
  draft.production_relations = draft.production_relations.filter(item => !has('production_relation', item.relation_id))
  draft.baseline_roles = draft.baseline_roles.filter(item => !has('baseline_role', item.role_id))
  draft.pvc_oven_modes = draft.pvc_oven_modes.filter(item => !has('pvc_oven_mode', item.node_id))
  draft.scope = removeScopeKeysV2(draft.scope, [...deleted.values()])
  for (const id of ['pre_start_ids', 'spray_ids', 'stopped_spray_ids'] as const) {
    draft.baseline[id] = draft.baseline[id].filter(node => !has('node', node))
  }
  draft.baseline.conditional_edge_ids = draft.baseline.conditional_edge_ids.filter(id => !has('edge', id))
  draft.baseline.conditional_purposes = draft.baseline.conditional_purposes.filter(item => !has('edge', item.edge_id) &&
    !deleted.has(objectKeyId({ type: 'purpose_permission', id: item.edge_id, purpose: item.purpose })))
  for (const node of draft.nodes) {
    if (mapped.has(node.node_id) && !draft.mappings.some(item => item.node_id === node.node_id)) node.binding_status = 'pending'
  }
  for (const edge of draft.edges) for (const field of ['production_capability_ids', 'storage_capability_ids', 'transit_capability_ids'] as const) {
    edge[field] = edge[field].filter(id => !has('capability', id))
  }
  for (const purpose of draft.purpose_permissions) purpose.capability_ids = purpose.capability_ids.filter(id => !has('capability', id))
  for (const role of draft.baseline_roles) role.mapping_ids = role.mapping_ids.filter(id => !has('mapping', id))
  for (const owner of [...draft.capabilities, ...draft.pvc_oven_modes]) {
    owner.exit_paths = owner.exit_paths.filter(path => !changedPaths.includes(path))
  }
  const nodes = { ...draft.layout.nodes }
  for (const key of deleted.values()) if (key.type === 'node') delete nodes[key.id]
  draft.layout.nodes = nodes
}

export function migrateNodeV2(draft: DraftV2, from: string, to: string) {
  if (from === to || !draft.nodes.some(node => node.node_id === to)) throw new GraphEditError('迁移目标无效。')
  atomicGraphEdit(draft, copy => {
    // Check exit paths against all new endpoints together before removing broken paths.
    updateEdges(copy, copy.edges.filter(item => item.from_id === from || item.to_id === from).map(edge => ({
      ...edge, from_id: edge.from_id === from ? to : edge.from_id, to_id: edge.to_id === from ? to : edge.to_id,
    })))
    const mappings = copy.mappings.filter(item => item.node_id === from)
    const moved = new Set(mappings.map(item => item.mapping_id))
    const resourceBlockers: ObjectKey[] = copy.resources.filter(item =>
      item.position_mapping_ids.some(id => moved.has(id)))
      .map(item => ({ type: 'resource', id: item.resource_id, version: item.version }))
    if (resourceBlockers.length) throw new GraphEditError('映射迁移受共享资源引用阻挡。', canonicalKeys(resourceBlockers))
    for (const mapping of mappings) mapping.node_id = to
    for (const role of copy.baseline_roles.filter(item => item.node_id === from)) {
      role.mapping_ids = role.mapping_ids.filter(id => !moved.has(id))
    }
    if (mappings.length) copy.nodes.find(node => node.node_id === to)!.binding_status = 'mapped'
    copy.scope = removeScopeKeysV2(copy.scope, mappings.map(item => ({ type: 'mapping', id: item.mapping_id })))
    deleteClosure(copy, [{ type: 'node', id: from }])
  })
}
