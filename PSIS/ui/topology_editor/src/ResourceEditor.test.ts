import { expect, it } from 'vitest'
import type { DraftV2 } from './contracts.generated'
import { replaceResource } from './graph'
import { actionFor, receiptBusinessMatches, replay } from './history'
import { reviewFields } from './model'
import { readFileSync } from 'node:fs'

it('undoes resource version, metering, and each reverse reference together', () => {
  const { freeze: _freeze, published_at: _date, checklist: _checklist, ...raw } =
    JSON.parse(readFileSync(new URL('../../../tests/fixtures/topology/b3-legacy-complete_release.json', import.meta.url), 'utf8'))
  const original: DraftV2 = { ...raw, document_type: 'draft', revision: 2 }
  const before = structuredClone(original)
  replaceResource(before, original.resources[0], { ...original.resources[0], name: '尚未保存的本地改名' }, true)
  const rename = actionFor('改名', original, before)
  const resource = before.resources[0]
  expect(resource).toMatchObject({ name: '尚未保存的本地改名', version: 1, review_status: 'confirmed' })
  expect(before.scope.resource_refs).toContainEqual({ id: resource.resource_id, version: 1 })
  const after = structuredClone(before)
  replaceResource(after, resource, { ...resource, ...reviewFields(), version: 2,
    metering: { kind: 'node', node_id: 'buf3', edge_ids: [] } })
  expect(after.scope.resource_refs).toEqual([])
  expect(after.purpose_permissions.filter(item => item.resource_refs.length).map(item => item.resource_refs[0].version)).toEqual([2, 2])
  const change = actionFor('换版', before, after)
  const undone = replay(after, change, 'before')
  expect(undone.resources).toEqual(before.resources)
  expect(undone.purpose_permissions).toEqual(before.purpose_permissions)
  expect(undone.scope).toEqual(before.scope)
  expect(replay(undone, rename, 'before')).toEqual(original)
  expect(replay(undone, change, 'after').resources).toEqual(after.resources)
  const drifted = structuredClone(after)
  drifted.purpose_permissions.find(row => row.edge_id === 'e3' && row.purpose === 'storage')!.resource_refs = []
  expect(receiptBusinessMatches(after, drifted)).toBe(false)

  const contracted = structuredClone(before)
  contracted.resources[0].review_status = 'draft'
  contracted.scope.resource_refs = []
  expect(receiptBusinessMatches(before, contracted)).toBe(false)
  expect(receiptBusinessMatches(before, contracted, [{ type: 'resource', id: resource.resource_id, version: 1 }])).toBe(true)
  expect(receiptBusinessMatches(contracted, before)).toBe(false)
})
