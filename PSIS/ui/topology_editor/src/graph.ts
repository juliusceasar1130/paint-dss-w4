import type { Draft, Edge, GroupPosition, Node, ObjectRef, Position } from './model'
import { ancestors, codeOrder, hasOwn, reviewFields } from './model'
import type { Permission } from './api'

export const graphKey = (type: 'node' | 'edge' | 'group', id: string) => `${type}:${id}`

export function positions(draft: Draft) {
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
  node?: Node
}
export type GraphLink = {
  id: string
  source: string
  target: string
  originals: Edge[]
  offset: number
  proxy: boolean
}

type ProjectionOptions = {
  localGroup: string | null
  expanded: Set<string>
  permission?: Permission
}

export function existingGroup(draft: Draft | null, id: string | null) {
  return draft?.groups.some(group => group.group_id === id) ? id : null
}

export function project(draft: Draft, { localGroup: requestedGroup, expanded, permission }: ProjectionOptions) {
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

export function moveItem(draft: Draft, ref: GraphItem['ref'], relative: Position) {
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

export function resizeGroup(draft: Draft, id: string, relative: Omit<GroupPosition, 'collapsed'>) {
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

export function reparent(draft: Draft, ref: GraphItem['ref'], parentId: string | null) {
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

function preservePositions(draft: Draft, before: ReturnType<typeof positions>) {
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

export function addEdge(draft: Draft, from: string, to: string, id: string = crypto.randomUUID()) {
  draft.edges.push({
    ...reviewFields(), edge_id: id, from_id: from, to_id: to,
    kind: 'forward', route_status: 'unknown', note: '',
  })
  return id
}

export function deleteObject(draft: Draft, ref: ObjectRef, migrateTo = '') {
  if (ref.type === 'edge') {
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
  if (draft.scope.purpose === 'confirmed' && !draft.scope.node_ids.length) {
    draft.scope = { ...draft.scope, purpose: 'candidate', mapping_ids: [], edge_ids: [] }
  }
}
