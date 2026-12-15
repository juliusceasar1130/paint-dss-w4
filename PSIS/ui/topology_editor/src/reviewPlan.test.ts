import { expect, it } from 'vitest'
import fixture from '../../../tests/fixtures/topology/demo_draft.json'
import type { Draft } from './model'
import { reviewFields } from './model'
import {
  applyReviewValues, confirmationPlan, evidenceKey, planReview, reusableEvidence, reviewChanges, reviewKey, reviewObjects,
} from './reviewPlan'

const demo = () => structuredClone(fixture) as Draft
const evidence = { source: '核对记录', version_or_date: 'V1', locator: '缓存区' }
const shared = { owner: '核对人', effective_from: '2026-12-01', evidence }

it('applies shared values only to selected drafts and preserves existing metadata until explicitly overridden', () => {
  const draft = demo()
  const original = draft.nodes[0]
  const protectedValues = planReview(original, draft.scope, shared, {})
  expect(reviewChanges(original, protectedValues)).toEqual([])
  const explicitlyChanged = planReview(original, draft.scope, shared, { owner: true, evidence: true, locator: '入口' })
  expect(reviewChanges(original, explicitlyChanged)).toEqual(['owner', 'evidence'])
  expect(explicitlyChanged.evidence).toEqual([{ ...evidence, locator: '入口' }])
  expect(original.evidence).not.toEqual(explicitlyChanged.evidence)

  const fresh = { ...draft.edges[0], ...reviewFields() }
  const untouched = structuredClone(draft.edges[1])
  draft.edges[0] = fresh
  const values = planReview(fresh, draft.scope, shared, { locator: '输送线入口' })
  applyReviewValues(draft, [{ ref: { type: 'edge', id: fresh.edge_id }, values }])
  expect(draft.edges[0]).toMatchObject({
    owner: shared.owner, effective_from: shared.effective_from, context: draft.scope.context,
    evidence: [{ ...evidence, locator: '输送线入口' }], review_status: 'draft',
  })
  expect(draft.edges[1]).toEqual(untouched)
})

it('retains existing evidence bytes and lists a shared source once with all referencing objects', () => {
  const draft = demo()
  draft.nodes[0].evidence = [evidence, evidence]
  draft.nodes[1].evidence = [evidence]
  expect(planReview(draft.nodes[0], draft.scope, shared, {}).evidence).toEqual([evidence, evidence])
  expect(reusableEvidence(draft).get(evidenceKey(evidence))?.references).toHaveLength(2)
})

it('checks selected dependencies in server order and keeps other valid objects eligible', () => {
  const draft = demo()
  draft.mappings[0].review_status = 'draft'
  draft.nodes[0].review_status = 'draft'
  draft.edges[0].review_status = 'draft'
  draft.edges[1].review_status = 'draft'
  draft.edges[1].effective_from = '2026-12-31'
  const rows = reviewObjects(draft)
  const full = confirmationPlan(rows, new Set(rows.map(reviewKey)), draft.scope)
  expect(full.confirm).toEqual({ mapping: ['m'], node: ['b'], edge: ['e1'] })
  expect(full.problems.get(reviewKey({ type: 'edge', id: 'e2' }))).toEqual(['生效日期晚于基准日期'])
  const edge = { type: 'edge', id: 'e1' } as const
  const later = confirmationPlan(rows, new Set([reviewKey(edge)]), draft.scope)
  expect(later.confirm.edge).toEqual([])
  expect(later.problems.get(reviewKey(edge))).toContain('依赖未核 · 节点 样例缓存')
})
