import type { Draft, Reviewed } from './model'
import { hasOwn, same } from './model'

const collections = { nodes: 'node_id', edges: 'edge_id', mappings: 'mapping_id', groups: 'group_id' } as const

function keyed<T extends object, K extends keyof T>(rows: T[], field: K) {
  return {
    order: rows.map(row => String(row[field])),
    records: Object.fromEntries(rows.map(row => [String(row[field]), row])),
  }
}

function withoutReview<T extends Reviewed>({ review_status: _status, ...editable }: T) {
  return editable
}

function editable(draft: Draft) {
  return {
    nodes: keyed(draft.nodes.map(withoutReview), 'node_id'),
    edges: keyed(draft.edges.map(withoutReview), 'edge_id'),
    mappings: keyed(draft.mappings.map(withoutReview), 'mapping_id'),
    groups: keyed(draft.groups, 'group_id'),
    exclusions: draft.excluded_keys,
    name: draft.name,
    baseline: draft.baseline,
    scope: draft.scope,
    layout: draft.layout,
  }
}

type Editable = ReturnType<typeof editable>
type Change = { path: string[]; before: unknown; after: unknown }
export type Action = { label: string; changes: Change[] }

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function diff(before: unknown, after: unknown, path: string[] = []): Change[] {
  if (same(before, after)) return []
  if (record(before) && record(after)) {
    return [...new Set([...Object.keys(before), ...Object.keys(after)])].flatMap(key =>
      diff(hasOwn(before, key), hasOwn(after, key), [...path, key]))
  }
  return [{ path, before, after }]
}

export const actionFor = (label: string, before: Draft, after: Draft): Action =>
  ({ label, changes: diff(editable(before), editable(after)) })

export function dirty(draft: Draft | null, saved: Draft | null) {
  if (!draft || !saved) return false
  if (actionFor('', saved, draft).changes.length) return true
  return (['nodes', 'edges', 'mappings'] as const).some(collection =>
    draft[collection].some((row, index) => row.review_status !== saved[collection][index]?.review_status))
}

function apply(target: unknown, path: string[], value: unknown) {
  const [head, ...rest] = path
  if (!record(target)) throw new Error('History refers to an unavailable object')
  if (rest.length) {
    apply(hasOwn(target, head), rest, value)
    return
  }
  if (value === undefined) delete target[head]
  else Object.defineProperty(target, head, { value, enumerable: true, writable: true, configurable: true })
}

function ordered<T>(source: { order: string[]; records: Record<string, T> }): T[] {
  return source.order.map(id => source.records[id])
}

function reviewedRows<T, S extends { review_status: Reviewed['review_status'] }>(
  source: { order: string[]; records: Record<string, T> }, existing: S[], id: (row: S) => string,
) {
  const statuses = new Map(existing.map(row => [id(row), row.review_status]))
  return source.order.map(key => ({
    ...source.records[key], review_status: statuses.get(key) ?? 'draft',
  }))
}

export function replay(draft: Draft, action: Action, direction: 'before' | 'after'): Draft {
  const tree: Editable = structuredClone(editable(draft))
  for (const change of action.changes) apply(tree, change.path, change[direction])
  return {
    ...draft,
    nodes: reviewedRows(tree.nodes, draft.nodes, item => item.node_id),
    edges: reviewedRows(tree.edges, draft.edges, item => item.edge_id),
    mappings: reviewedRows(tree.mappings, draft.mappings, item => item.mapping_id),
    groups: ordered(tree.groups),
    excluded_keys: tree.exclusions,
    name: tree.name,
    baseline: tree.baseline,
    scope: tree.scope,
    layout: tree.layout,
  }
}

const overlaps = (a: string[], b: string[]) =>
  a.slice(0, Math.min(a.length, b.length)).every((part, index) => part === b[index])

export function reconcileHistory(past: Action[], future: Action[], before: Draft, after: Draft,
  affected: Record<string, string[]> = {}) {
  const serverChanges = actionFor('', before, after).changes
  const affectedPaths = Object.entries(collections).flatMap(([collection, field]) =>
    (affected[field.slice(0, -3)] ?? []).map(id => [collection, 'records', id]))
  const unsafe = (action: Action) => action.changes.some(change =>
    serverChanges.some(server => overlaps(change.path, server.path)) ||
    affectedPaths.some(path => overlaps(change.path, path)))
  // Keep replay order intact across the first action that can no longer be reversed safely.
  const keep = (stack: Action[]) => stack.slice(stack.findLastIndex(unsafe) + 1)
  return { past: keep(past), future: keep(future) }
}
