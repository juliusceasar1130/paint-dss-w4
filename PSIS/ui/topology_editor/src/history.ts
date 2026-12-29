import type { Draft, DraftV2, ObjectKey, Reviewed } from './model'
import { hasOwn, indexV2, localEditAllowed, rowKey, same, thirdBatchCollections, v2Collections } from './model'
import type { CollectionV2 } from './model'
import { cloneDocument, objectKeyId } from './objectKey'
import type { DraftDocument } from './objectKey'
import { removeScopeKeysV2, scopeFieldsV2, scopeKeysV2 } from './scopeSelection'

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
type RestoredReview = { key: string; status: Reviewed['review_status'] }
export type Action = { label: string; changes: Change[]; restoredReview?: Record<'before' | 'after', RestoredReview[]> }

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

function editableV2(draft: DraftV2) {
  const base = { name: draft.name, groups: keyed(draft.groups, 'group_id'), exclusions: draft.excluded_keys,
    process_sections: keyed(draft.process_sections, 'section_id'), baseline: draft.baseline, scope: draft.scope,
    layout: draft.layout }
  return {
    ...base,
    collections: Object.fromEntries((Object.keys(v2Collections) as CollectionV2[]).map(collection => {
      const rows = draft[collection].map(row => {
        const key = rowKey(collection, row)
        if (!key) throw new Error('FORMAT_INVALID: 无效历史对象键')
        return { id: objectKeyId(key), value: withoutReview(row) }
      })
      return [collection, { order: rows.map(row => row.id), records: Object.fromEntries(rows.map(row => [row.id, row.value])) }]
    })),
  }
}

export function actionFor(label: string, before: DraftDocument, after: DraftDocument): Action {
  if (before.schema_version === '2.0' && after.schema_version === '2.0') {
    const changes = cloneDocument(diff(editableV2(before), editableV2(after)))
    const replaced = changes.filter(({ path }) => path.length === 4 && path[0] === 'collections' &&
      path[2] === 'records' && thirdBatchCollections.some(collection => collection === path[1]))
    if (!replaced.length) return { label, changes }
    const captures = (draft: DraftV2, direction: 'before' | 'after') => {
      const index = indexV2(draft)
      return replaced.flatMap(change => {
        const key = change.path[3]
        const row = change[direction] === undefined ? undefined : index.get(key)?.row
        return row ? [{ key, status: row.review_status }] : []
      })
    }
    return { label, changes, restoredReview: { before: captures(before, 'before'), after: captures(after, 'after') } }
  }
  if (before.schema_version === '1.0' && after.schema_version === '1.0') {
    return { label, changes: cloneDocument(diff(editable(before), editable(after))) }
  }
  throw new Error('History cannot cross model versions')
}

export function receiptBusinessMatches(expected: DraftV2, received: DraftV2, contractions: readonly ObjectKey[] = []) {
  const projection = (draft: DraftV2) => {
    const { scope: { context, as_of }, ...business } = editableV2(draft)
    return { ...business, scope: { context, as_of }, migration: draft.migration }
  }
  const expectedKeys = new Set(scopeKeysV2(expected.scope).map(objectKeyId))
  const receivedKeys = new Set(scopeKeysV2(received.scope).map(objectKeyId))
  const explained = new Set(contractions.map(objectKeyId))
  // The lock may discover newer boundary evidence and contract the previewed scope.
  const validScopeChange = received.scope.purpose === expected.scope.purpose ||
    (received.scope.purpose === 'candidate' && receivedKeys.size === 0 && expectedKeys.size > 0)
  return validScopeChange && [...receivedKeys].every(key => expectedKeys.has(key)) &&
    [...expectedKeys].every(key => receivedKeys.has(key) || explained.has(key)) &&
    same(projection(expected), projection(received))
}

export function dirty(draft: DraftDocument | null, saved: DraftDocument | null) {
  if (!draft || !saved) return false
  if (draft.schema_version !== saved.schema_version) return true
  if (actionFor('', saved, draft).changes.length) return true
  if (draft.schema_version === '2.0' && saved.schema_version === '2.0') return !localEditAllowed(saved, draft)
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
  else Object.defineProperty(target, head, { value: cloneDocument(value), enumerable: true, writable: true, configurable: true })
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

export function replay<D extends DraftDocument>(draft: D, action: Action, direction: 'before' | 'after'): D
export function replay(draft: DraftDocument, action: Action, direction: 'before' | 'after'): DraftDocument {
  if (draft.schema_version === '2.0') {
    const tree = cloneDocument(editableV2(draft))
    const current = indexV2(draft)
    const restored = new Map(action.restoredReview?.[direction].map(({ key, status }) => [key, status]))
    for (const change of action.changes) apply(tree, change.path, change[direction])
    const rows = Object.fromEntries(Object.entries(tree.collections).map(([collection, items]) =>
      [collection, items.order.map(id => {
        const row = current.get(id)?.row
        return { ...items.records[id], review_status: row?.review_status ?? restored.get(id) ?? 'draft' }
      })]))
    const next = {
      ...draft, ...rows, name: tree.name, groups: ordered(tree.groups), excluded_keys: tree.exclusions,
      process_sections: ordered(tree.process_sections), baseline: tree.baseline, scope: tree.scope, layout: tree.layout,
    }
    const priorScope = new Set(scopeKeysV2(draft.scope).map(objectKeyId))
    next.scope = removeScopeKeysV2(next.scope, scopeKeysV2(next.scope).filter(key => {
      const id = objectKeyId(key)
      // A replaced third-batch row and its scope membership come from the same local edit.
      return !priorScope.has(id) && !restored.has(id) && current.get(id)?.row.review_status !== 'confirmed'
    }))
    return next
  }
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

export function reconcileHistory(past: Action[], future: Action[], before: DraftDocument, after: DraftDocument,
  affected: Record<string, string[]> | ObjectKey[] = {}) {
  const serverChanges = actionFor('', before, after).changes
  if (Array.isArray(affected) && after.schema_version === '2.0') {
    const retained = new Set(scopeKeysV2(after.scope).map(objectKeyId))
    const expired = affected.filter(key => !retained.has(objectKeyId(key)))
    const overlapsServer = (change: Change) => serverChanges.some(server => overlaps(change.path, server.path))
    const invalid = new Set(affected.map(objectKeyId))
    const restoresExpired = (change: Change) => expired.some(key => {
      const field = scopeFieldsV2[key.type]
      if (change.path[1] !== field) return false
      return [change.before, change.after].some(value => Array.isArray(value) &&
        scopeKeysV2({ ...after.scope, [field]: value }).some(item => objectKeyId(item) === objectKeyId(key)))
    })
    const keep = (stack: Action[]) => {
      const boundary = stack.findLastIndex(action =>
        action.changes.some(change => change.path[0] !== 'scope' && overlapsServer(change)))
      return stack.slice(boundary + 1).flatMap(action => {
        const changes = action.changes.filter(change =>
          change.path[0] !== 'scope' || !(overlapsServer(change) || restoresExpired(change)))
        const restoredReview = action.restoredReview && {
          before: action.restoredReview.before.filter(row => !invalid.has(row.key)),
          after: action.restoredReview.after.filter(row => !invalid.has(row.key)),
        }
        return changes.length ? [{ ...action, changes, ...(restoredReview ? { restoredReview } : {}) }] : []
      })
    }
    return { past: keep(past), future: keep(future) }
  }
  const affectedPaths = Array.isArray(affected) ? [] :
    Object.entries(collections).flatMap(([collection, field]) =>
      (affected[field.slice(0, -3)] ?? []).map(id => [collection, 'records', id]))
  const unsafe = (action: Action) => action.changes.some(change =>
    serverChanges.some(server => overlaps(change.path, server.path)) ||
    affectedPaths.some(path => overlaps(change.path, path)))
  const keep = (stack: Action[]) => stack.slice(stack.findLastIndex(unsafe) + 1)
  return { past: keep(past), future: keep(future) }
}
