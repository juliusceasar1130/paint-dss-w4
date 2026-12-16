import { afterEach, describe, expect, it, vi } from 'vitest'
import fixture from '../../../tests/fixtures/topology/demo_draft.json'
import { api, ApiError } from './api'
import type { DraftResponse, Permission, Validation } from './api'
import type { Draft, Issue } from './model'
import { reviewFields } from './model'
import {
  buildActionPlan, buildCandidateDraft, buildCommitSnapshot, buildWithdrawDraft,
  comparePreConfirmSnapshot, computeImpact, confirmationPlan, dedupeNewEvidence,
  describeDependencies, emptyEvidence, evidenceKey, hasPanelUnappliedInputs,
  initEvidenceRows, matchesRegion, missingDependenciesToAdd, parseReviewIssueTarget,
  partitionReceipt, planObjectReview, reusableEvidence, reviewKey, reviewObjects,
  selectPendingInRegion, subtractImpact, UNGROUPED_REGION,
} from './reviewPlan'
import { useSession } from './session'

const demo = () => structuredClone(fixture) as Draft
const evidence = { source: '核对记录', version_or_date: 'V1', locator: '缓存区' }
const shared = { owner: '核对人', effective_from: '2026-12-01', evidence }
const permAll: Permission = { state: 'valid', node_ids: ['b', 't'], edge_ids: ['e1'], exclusions: [] }
const permEmpty: Permission = { state: 'candidate', node_ids: [], edge_ids: [], exclusions: [] }

const makeValidation = (draft: Draft, permission: Permission = permAll, can_save = true): Validation => ({
  api_version: 1,
  model_id: draft.model_id,
  revision: draft.revision,
  device_sha256: draft.device_sha256,
  validated_draft: draft,
  checklist: { issues: [], unassigned_keys: [], excluded: [] },
  can_save,
  mapping_summary: null,
  permission,
})

const makeDraftResp = (working_copy: Draft, issues: Issue[] = []): DraftResponse => ({
  api_version: 1,
  working_copy,
  device_sha256: working_copy.device_sha256,
  revision: working_copy.revision,
  comparison: null,
  issues,
  needs_reconcile: false,
  resolved_issues: [],
})

afterEach(() => {
  vi.restoreAllMocks()
  useSession.setState(useSession.getInitialState(), true)
})

describe('reviewPlan: preservation, overrides, and evidence boundaries (RC10/RC11)', () => {
  it('preserves existing values by default, flags conflicts, and distinguishes clear vs reset', () => {
    const draft = demo()
    const nodeRow = reviewObjects(draft).find(r => r.type === 'node' && r.id === 'b')!
    const preserved = planObjectReview(nodeRow, draft.scope, shared)
    expect(preserved.fields).toEqual([])
    expect(preserved.values.owner).toBe('示例核对人')
    expect(preserved.sources.owner).toBe('existing')
    expect(preserved.preservedConflicts).toContain('owner')
    expect(preserved.preservedConflicts).toContain('evidence')

    const explicitSet = planObjectReview(nodeRow, draft.scope, shared, {
      owner: { kind: 'set', value: '新核对人' },
    })
    expect(explicitSet.fields).toEqual(['owner'])
    expect(explicitSet.values.owner).toBe('新核对人')
    expect(explicitSet.sources.owner).toBe('override')

    const explicitClear = planObjectReview(nodeRow, draft.scope, shared, {
      owner: { kind: 'clear' },
    })
    expect(explicitClear.fields).toEqual(['owner'])
    expect(explicitClear.values.owner).toBeNull()

    // Preserved shared input must NOT spuriously fill empty context when nothing applied
    const emptyCtxDraft = demo()
    emptyCtxDraft.nodes[0].context = null
    const emptyCtxRow = reviewObjects(emptyCtxDraft).find(r => r.type === 'node' && r.id === 'b')!
    const blocked = planObjectReview(emptyCtxRow, emptyCtxDraft.scope, {
      owner: 'B', effective_from: null, evidence: emptyEvidence(),
    })
    expect(blocked.fields).toEqual([])
    expect(blocked.values.context).toBeNull()
  })

  it('handles empty placeholder rows, cleared locators, partial rows, same-source different locators, and multi-evidence', () => {
    const draft = demo()
    Object.assign(draft.edges[0], reviewFields())
    Object.assign(draft.edges[1], reviewFields())
    const rows = reviewObjects(draft)
    const e1 = rows.find(r => r.type === 'edge' && r.id === 'e1')!
    const e2 = rows.find(r => r.type === 'edge' && r.id === 'e2')!
    const existingNode = rows.find(r => r.type === 'node' && r.id === 'b')!

    // 1. Blank placeholder row + complete shared evidence -> placeholder ignored, inherits shared
    const withBlankPlaceholder = planObjectReview(e1, draft.scope, shared, {
      evidenceRows: [{ id: 'new-1', originIndex: null, evidence: emptyEvidence() }],
    })
    expect(withBlankPlaceholder.evidenceErrors).toEqual([])
    expect(withBlankPlaceholder.values.evidence).toEqual([evidence])
    expect(hasPanelUnappliedInputs(draft, { owner: null, effective_from: null, evidence: emptyEvidence() }, {
      [reviewKey(e1)]: { evidenceRows: [{ id: 'new-1', originIndex: null, evidence: emptyEvidence() }] },
    }, new Set([reviewKey(e1)]))).toBe(false)

    // 2. Locator input then cleared -> reverts to inherited shared or empty
    const withLocator = planObjectReview(e1, draft.scope, shared, { locatorOverride: '出车入口' })
    expect(withLocator.values.evidence).toEqual([{ ...evidence, locator: '出车入口' }])
    const clearedLocator = planObjectReview(e1, draft.scope, shared, { locatorOverride: '' })
    expect(clearedLocator.values.evidence).toEqual([evidence])
    const clearedNoShared = planObjectReview(e1, draft.scope, { owner: null, effective_from: null, evidence: emptyEvidence() }, { locatorOverride: '' })
    expect(clearedNoShared.values.evidence).toEqual([])
    expect(clearedNoShared.evidenceErrors).toEqual([])

    // 3. Same source, different locator (shared locator blank, per-object locator filled) -> valid!
    const sharedNoLocator = { owner: '核对人', effective_from: '2026-12-01', evidence: { source: '总图', version_or_date: 'V2', locator: '' } }
    const planE1 = planObjectReview(e1, draft.scope, sharedNoLocator, { locatorOverride: '入口A' })
    const planE2 = planObjectReview(e2, draft.scope, sharedNoLocator, { locatorOverride: '入口B' })
    expect(planE1.evidenceErrors).toEqual([])
    expect(planE2.evidenceErrors).toEqual([])
    expect(planE1.values.evidence).toEqual([{ source: '总图', version_or_date: 'V2', locator: '入口A' }])
    expect(planE2.values.evidence).toEqual([{ source: '总图', version_or_date: 'V2', locator: '入口B' }])

    // 4. Half-filled shared blocks target that would write it, does NOT block target preserving existing evidence
    const halfShared = { owner: null, effective_from: null, evidence: { source: '总图', version_or_date: '', locator: '' } }
    expect(planObjectReview(e1, draft.scope, halfShared).evidenceErrors).toHaveLength(1)
    expect(planObjectReview(e1, draft.scope, halfShared).evidenceErrors[0].missingFields).toEqual(['version_or_date', 'locator'])
    expect(planObjectReview(existingNode, draft.scope, halfShared).evidenceErrors).toEqual([])

    // 5. Multi-evidence preservation, edit in place, append with dedup, explicit remove
    draft.nodes[0].evidence = [
      { source: '图纸A', version_or_date: 'v1', locator: 'P1' },
      { source: '图纸B', version_or_date: 'v2', locator: 'P2' },
    ]
    const multiNode = reviewObjects(draft).find(r => r.type === 'node' && r.id === 'b')!
    const initRows = initEvidenceRows(multiNode.current)
    // Edit second record in place, append duplicate of first + new third
    const editedRows = [
      initRows[0],
      { ...initRows[1], evidence: { ...initRows[1].evidence, locator: 'P2-改' } },
      { id: 'dup', originIndex: null, evidence: { source: '图纸A', version_or_date: 'v1', locator: 'P1' } },
      { id: 'add', originIndex: null, evidence: { source: '图纸C', version_or_date: 'v3', locator: 'P3' } },
    ]
    const multiPlan = planObjectReview(multiNode, draft.scope, shared, { evidenceRows: editedRows })
    expect(multiPlan.evidenceErrors).toEqual([])
    expect(multiPlan.values.evidence).toEqual([
      { source: '图纸A', version_or_date: 'v1', locator: 'P1' },
      { source: '图纸B', version_or_date: 'v2', locator: 'P2-改' },
      { source: '图纸C', version_or_date: 'v3', locator: 'P3' },
    ])

    // Finding #4: editing first evidence of [A, B] to equal second evidence B deduplicates symmetrically to [B]
    const editFirstToSecond = [
      { ...initRows[0], evidence: { ...initRows[1].evidence } },
      initRows[1],
    ]
    expect(planObjectReview(multiNode, draft.scope, shared, { evidenceRows: editFirstToSecond }).values.evidence)
      .toEqual([{ source: '图纸B', version_or_date: 'v2', locator: 'P2' }])
    const editSecondToFirst = [
      initRows[0],
      { ...initRows[1], evidence: { ...initRows[0].evidence } },
    ]
    expect(planObjectReview(multiNode, draft.scope, shared, { evidenceRows: editSecondToFirst }).values.evidence)
      .toEqual([{ source: '图纸A', version_or_date: 'v1', locator: 'P1' }])
    const editBothSame = [
      { ...initRows[0], evidence: { source: '图纸D', version_or_date: 'v4', locator: 'P4' } },
      { ...initRows[1], evidence: { source: '图纸D', version_or_date: 'v4', locator: 'P4' } },
    ]
    expect(planObjectReview(multiNode, draft.scope, shared, { evidenceRows: editBothSame }).values.evidence)
      .toEqual([{ source: '图纸D', version_or_date: 'v4', locator: 'P4' }])

    // Finding #2: hasPanelUnappliedInputs without selection detects stashed overrides of unchecked objects
    const emptyShared = { owner: null, effective_from: null, evidence: emptyEvidence() }
    const stashedOverrides = { [reviewKey(e1)]: { owner: { kind: 'set' as const, value: '暂填A' } } }
    expect(hasPanelUnappliedInputs(draft, emptyShared, stashedOverrides)).toBe(true)
    expect(hasPanelUnappliedInputs(draft, emptyShared, stashedOverrides, new Set([reviewKey(e2)]))).toBe(false)

    // Explicit remove all existing evidence -> leaves [] without resurrecting shared
    const allRemoved = initRows.map(row => ({ ...row, removed: true }))
    const removedPlan = planObjectReview(multiNode, draft.scope, shared, { evidenceRows: allRemoved })
    expect(removedPlan.values.evidence).toEqual([])

    // Historical duplicates preserved untouched when unrelated field changes
    draft.nodes[0].evidence = [evidence, evidence]
    const dupNode = reviewObjects(draft).find(r => r.type === 'node' && r.id === 'b')!
    expect(planObjectReview(dupNode, draft.scope, shared, { owner: { kind: 'set', value: '改人' } }).values.evidence)
      .toEqual([evidence, evidence])
    expect(dedupeNewEvidence([evidence, evidence], [evidence, { ...evidence, locator: '新' }]))
      .toEqual([evidence, evidence, { ...evidence, locator: '新' }])
    expect(reusableEvidence(draft).get(evidenceKey(evidence))?.references).toHaveLength(1)
  })
})

describe('reviewPlan: regions, dependencies, confirmation invariant, and impact (RC09/RC12/RC13)', () => {
  it('filters all/ungrouped/group regions and selects only pending objects in region', () => {
    const draft = demo()
    draft.nodes[1].review_status = 'draft' // ungrouped node t
    draft.edges[0].review_status = 'draft' // cross-area edge b -> t
    const rows = reviewObjects(draft)
    expect(rows.filter(r => matchesRegion(r, UNGROUPED_REGION)).map(r => r.id)).toEqual(['t', 'e1', 'e2'])
    expect(rows.filter(r => matchesRegion(r, 'b')).map(r => r.id)).toEqual(['m', 'b', 'e1', 'e2'])

    const picked = selectPendingInRegion(rows, new Set(), UNGROUPED_REGION)
    expect(picked.added.map(r => r.id)).toEqual(['t', 'e1'])
    expect(picked.totalSelected).toBe(2)
  })

  it('maintains exact selection partition invariant and expands edge dependency trees', () => {
    const draft = demo()
    draft.mappings[0].review_status = 'draft'
    draft.nodes[0].review_status = 'draft'
    draft.edges[0].review_status = 'draft'
    draft.edges[1].review_status = 'draft'
    draft.edges[1].effective_from = '2026-12-31'

    const rows = reviewObjects(draft)
    const allSel = new Set(rows.map(reviewKey))
    const plan = confirmationPlan(rows, allSel, draft.scope)
    expect(plan.confirm).toEqual({ mapping: ['m'], node: ['b'], edge: ['e1'] })
    expect(plan.alreadyConfirmed.map(x => x.ref.id)).toEqual(['t'])
    expect(plan.pending.map(x => x.ref.id)).toEqual(['e2'])
    // Invariant: selected = alreadyConfirmed + confirmable + pending
    expect(plan.alreadyConfirmed.length + plan.confirmKeys.size + plan.pending.length).toBe(allSel.size)

    // Edge dependency tree expands nodes AND their mappings
    const onlyEdge = new Set([reviewKey({ type: 'edge', id: 'e1' })])
    const edgePlan = confirmationPlan(rows, onlyEdge, draft.scope)
    const tree = describeDependencies({ type: 'edge', id: 'e1' }, rows, onlyEdge, edgePlan.readyKeys, draft.scope)
    expect(tree.map(d => `${d.ref.type}:${d.ref.id}:${d.status}`)).toEqual(['node:b:missing', 'node:t:satisfied'])
    expect(tree[0].children.map(d => `${d.ref.type}:${d.ref.id}:${d.status}`)).toEqual(['mapping:m:missing'])
    expect(missingDependenciesToAdd(tree, onlyEdge)).toEqual([
      { ref: { type: 'mapping', id: 'm' }, label: 'DEMO 缓存区' },
      { ref: { type: 'node', id: 'b' }, label: '样例缓存' },
    ])
  })

  it('computes cascading re-review impact, unknown permission protection, and incremental diff', () => {
    const saved = demo()
    // Simulate server preview after withdrawing mapping m: m & b reset, scope shrinks to [t], permitted edges = []
    const afterWithdraw = demo()
    afterWithdraw.mappings[0].review_status = 'draft'
    afterWithdraw.nodes[0].review_status = 'draft'
    afterWithdraw.scope = { ...afterWithdraw.scope, node_ids: ['t'], mapping_ids: [], edge_ids: [] }

    const savedVal = makeValidation(saved, permAll)
    const previewVal = makeValidation(afterWithdraw, permEmpty)
    const sel = new Set([reviewKey({ type: 'mapping', id: 'm' })])
    const impact = computeImpact(saved, previewVal, savedVal, sel)

    expect(impact.willReset.map(i => `${i.ref.id}:${i.unselected}`)).toEqual(['m:false', 'b:true'])
    expect(impact.willDropScope.map(i => `${i.ref.id}:${i.stillConfirmed}`)).toEqual(['m:false', 'b:false', 'e1:true', 'e2:true'])
    expect(impact.permissionDelta).toEqual({
      status: 'known',
      lostEdges: [{ id: 'e1', label: '样例缓存 → 样例交接' }],
      beforeCount: 1,
      afterCount: 0,
    })

    // Unknown permission when baseline missing or digest differs -> NEVER 0
    const missingBaseline = computeImpact(saved, previewVal, null, sel)
    expect(missingBaseline.permissionDelta.status).toBe('unknown')
    const diffDigestVal = { ...savedVal, device_sha256: '0'.repeat(64) }
    expect(computeImpact(saved, previewVal, diffDigestVal, sel).permissionDelta.status).toBe('unknown')

    // Incremental subtractImpact separates existing unsaved impact from newly added withdraw impact
    const existingOnly = demo()
    existingOnly.edges[0].review_status = 'draft'
    existingOnly.scope = { ...existingOnly.scope, edge_ids: ['e2'] }
    const existingImpact = computeImpact(saved, makeValidation(existingOnly, permEmpty), savedVal, new Set())
    const added = subtractImpact(impact, existingImpact)
    expect(added.willReset.map(i => i.ref.id)).toEqual(['m', 'b'])
    expect(added.willDropScope.map(i => i.ref.id)).toEqual(['m', 'b', 'e2'])
    expect(added.permissionDelta).toEqual({ status: 'known', lostEdges: [], beforeCount: 0, afterCount: 0 })
  })
})

describe('reviewPlan: unified action plan (RC11 / §2.3)', () => {
  const base = {
    readOnly: false,
    writeProblem: '',
    previewState: 'ready' as const,
    previewError: '',
    previewCanSave: true,
    busyStep: null as null | 'saving' | 'confirming' | 'withdrawing',
    selectionCount: 2,
    hasPendingWrite: false,
    blockingEvidenceCount: 0,
    confirmableCount: 2,
    pendingCount: 0,
    alreadyConfirmedCount: 0,
    sharedBlockedByPreservation: false,
  }

  it('covers all action bar states with consistent labels, visibility, and reasons', () => {
    // Clean confirmable -> omit saveOnly
    const clean = buildActionPlan(base)
    expect(clean.primaryAction).toMatchObject({ kind: 'confirm', label: '确认 2 项', disabled: false })
    expect(clean.saveOnlyAction.visible).toBe(false)

    // Dirty confirmable -> primary save_and_confirm + visible saveOnly
    const dirtyConfirm = buildActionPlan({ ...base, hasPendingWrite: true })
    expect(dirtyConfirm.primaryAction).toMatchObject({ kind: 'save_and_confirm', label: '保存并确认 2 项', disabled: false })
    expect(dirtyConfirm.saveOnlyAction).toMatchObject({ visible: true, disabled: false })

    // Empty selection even when dirty -> forbid save
    const emptyDirty = buildActionPlan({ ...base, selectionCount: 0, hasPendingWrite: true, confirmableCount: 0 })
    expect(emptyDirty.canSaveOnly).toBe(false)
    expect(emptyDirty.canPrimary).toBe(false)
    expect(emptyDirty.summaryText).toContain('请选择核对对象')

    // All confirmed -> never reference missing list
    const allDone = buildActionPlan({ ...base, confirmableCount: 0, alreadyConfirmedCount: 2 })
    expect(allDone.summaryText).toContain('所选对象均已核对')
    expect(allDone.primaryAction.reason).not.toContain('缺项列表')

    // Shared blocked by preservation -> explicit message, not "identical to saved"
    const preserved = buildActionPlan({
      ...base, confirmableCount: 0, alreadyConfirmedCount: 2, sharedBlockedByPreservation: true,
    })
    expect(preserved.primaryAction.reason).toContain('已有值已保留')
    expect(preserved.primaryAction.reason).toContain('修改此对象')

    // Pending only with saveable writes -> saveOnly enabled, primary disabled
    const pendingDirty = buildActionPlan({
      ...base, confirmableCount: 0, pendingCount: 2, hasPendingWrite: true,
    })
    expect(pendingDirty.canSaveOnly).toBe(true)
    expect(pendingDirty.canPrimary).toBe(false)

    // Blocking evidence -> both blocked
    const badEv = buildActionPlan({ ...base, blockingEvidenceCount: 1, hasPendingWrite: true })
    expect(badEv.canSaveOnly).toBe(false)
    expect(badEv.canPrimary).toBe(false)
    expect(badEv.blockingReason).toContain('证据')

    // Busy / preview error / writeProblem / readOnly
    expect(buildActionPlan({ ...base, busyStep: 'confirming' }).progressText).toContain('确认')
    expect(buildActionPlan({ ...base, previewState: 'error', previewError: '校验失败' }).canPrimary).toBe(false)
    expect(buildActionPlan({ ...base, writeProblem: '存在冲突' }).blockingReason).toBe('存在冲突')
    expect(buildActionPlan({ ...base, readOnly: true }).saveOnlyAction.visible).toBe(false)
  })
})

describe('reviewPlan: commit snapshot comparison, receipt partition, diagnostics & withdraw (RC13/RC14/RC15)', () => {
  it('detects same-count-different-ID, device change, reconcile, and unexpected reset between Step 1 and Step 2', () => {
    const savedBefore = demo()
    savedBefore.edges[0].review_status = 'draft'
    savedBefore.edges[1].review_status = 'draft'
    savedBefore.scope = { ...savedBefore.scope, edge_ids: [] }

    const candidate = structuredClone(savedBefore)
    candidate.edges[0].owner = '新核对人'
    const sel = new Set([reviewKey({ type: 'edge', id: 'e1' }), reviewKey({ type: 'edge', id: 'e2' })])
    const rows = reviewObjects(candidate)
    const plan = confirmationPlan(rows, sel, candidate.scope)
    const impact = computeImpact(savedBefore, makeValidation(candidate), makeValidation(savedBefore), sel)
    const snapshot = buildCommitSnapshot({
      token: 1, modelId: candidate.model_id, generation: 0, revision: 4,
      digest: candidate.device_sha256, selection: sel, previewDraft: candidate, plan, impact, scope: candidate.scope,
    })

    // Exact match passes
    const okStep1 = { ...makeDraftResp({ ...candidate, revision: 5 }) }
    expect(comparePreConfirmSnapshot(snapshot, savedBefore, okStep1)).toEqual({ ok: true })

    // Same count (1 edge), DIFFERENT ID (e2 instead of e1) MUST FAIL!
    const singleSel = new Set([reviewKey({ type: 'edge', id: 'e1' }), reviewKey({ type: 'edge', id: 'e2' })])
    const previewOne = structuredClone(candidate)
    previewOne.edges[1].effective_from = '2026-12-31' // only e1 confirmable
    const planOne = confirmationPlan(reviewObjects(previewOne), singleSel, previewOne.scope)
    const snapOne = buildCommitSnapshot({
      token: 1, modelId: previewOne.model_id, generation: 0, revision: 4,
      digest: previewOne.device_sha256, selection: singleSel, previewDraft: previewOne, plan: planOne,
      impact: computeImpact(savedBefore, makeValidation(previewOne), makeValidation(savedBefore), singleSel),
      scope: previewOne.scope,
    })
    const swapped = structuredClone(previewOne)
    swapped.revision = 5
    swapped.edges[0].effective_from = '2026-12-31' // e1 now invalid
    swapped.edges[1].effective_from = '2026-12-01' // e2 now valid -> same count 1, different ID!
    const swapResult = comparePreConfirmSnapshot(snapOne, savedBefore, makeDraftResp(swapped))
    expect(swapResult.ok).toBe(false)
    if (!swapResult.ok) expect(swapResult.diffs.some(d => d.includes('可确认连线集合变化'))).toBe(true)

    // Device digest change fails
    const driftRes = comparePreConfirmSnapshot(snapshot, savedBefore, { ...okStep1, device_sha256: 'f'.repeat(64) })
    expect(driftRes.ok).toBe(false)

    // needs_reconcile fails
    const reconcileRes = comparePreConfirmSnapshot(snapshot, savedBefore, { ...okStep1, needs_reconcile: true })
    expect(reconcileRes.ok).toBe(false)

    // Unexpected extra reset fails
    const extraReset = structuredClone(candidate)
    extraReset.revision = 5
    extraReset.nodes[1].review_status = 'draft'
    const resetRes = comparePreConfirmSnapshot(snapshot, savedBefore, makeDraftResp(extraReset))
    expect(resetRes.ok).toBe(false)

    // Finding #3: extra edge added to scope, changed as_of, or changed context in Step 1 MUST abort Step 2!
    const extraScopeEdge = structuredClone(candidate)
    extraScopeEdge.revision = 5
    extraScopeEdge.scope.edge_ids = ['e1']
    const extraScopeRes = comparePreConfirmSnapshot(snapshot, savedBefore, makeDraftResp(extraScopeEdge))
    expect(extraScopeRes.ok).toBe(false)

    const changedAsOf = structuredClone(candidate)
    changedAsOf.revision = 5
    changedAsOf.scope.as_of = '2026-12-13'
    const asOfRes = comparePreConfirmSnapshot(snapshot, savedBefore, makeDraftResp(changedAsOf))
    expect(asOfRes.ok).toBe(false)

    const changedCtx = structuredClone(candidate)
    changedCtx.revision = 5
    changedCtx.scope.context = 'other-ctx'
    const ctxRes = comparePreConfirmSnapshot(snapshot, savedBefore, makeDraftResp(changedCtx))
    expect(ctxRes.ok).toBe(false)

    // P1-4: Mixed batch with a binding-problem mapping (via mappingSummary) and independent draft node t MUST pass Step-1 comparison,
    // while a newly surfaced Step-1 binding error MUST abort Step 2!
    const mixedBefore = demo()
    mixedBefore.mappings[0].review_status = 'draft'
    mixedBefore.nodes[1].review_status = 'draft'
    mixedBefore.scope = { ...mixedBefore.scope, mapping_ids: [], node_ids: ['b'], edge_ids: [] }
    const mixedSummary = {
      mappings: [{ mapping_id: 'm', keys: [], valid: false }],
      nodes: [{ node_id: 'b', point_count: 0 }],
      owners: [], unassigned_keys: [], excluded_keys: [], label_counts: [],
    }
    const mixedCandidate = structuredClone(mixedBefore)
    mixedCandidate.nodes[1].owner = '混合批人'
    const mixedSel = new Set([reviewKey({ type: 'mapping', id: 'm' }), reviewKey({ type: 'node', id: 't' })])
    const mixedRows = reviewObjects(mixedCandidate, mixedSummary)
    const mixedPlan = confirmationPlan(mixedRows, mixedSel, mixedCandidate.scope)
    expect(mixedPlan.confirm).toEqual({ mapping: [], node: ['t'], edge: [] })
    const mixedSnap = buildCommitSnapshot({
      token: 1, modelId: mixedCandidate.model_id, generation: 0, revision: 4,
      digest: mixedCandidate.device_sha256, selection: mixedSel, previewDraft: mixedCandidate,
      plan: mixedPlan, impact: computeImpact(mixedBefore, makeValidation(mixedCandidate), makeValidation(mixedBefore), mixedSel),
      scope: mixedCandidate.scope, mappingSummary: mixedSummary,
    })
    expect(comparePreConfirmSnapshot(mixedSnap, mixedBefore, makeDraftResp({ ...mixedCandidate, revision: 5 }))).toEqual({ ok: true })
    const newBindingError: Issue = {
      severity: 'error', code: 'DEVICE_CONFLICT', object_type: 'node', object_id: 't',
      path: '/nodes/1', message: '新出现阻断错误', suggestion: '',
    }
    expect(comparePreConfirmSnapshot(mixedSnap, mixedBefore, makeDraftResp({ ...mixedCandidate, revision: 5 }, [newBindingError])).ok).toBe(false)
  })

  it('partitions confirmation receipt into mutually exclusive confirmed, skipped, and failed based on actual working_copy', () => {
    const draft = demo()
    draft.edges[0].review_status = 'draft'
    draft.edges[1].review_status = 'draft'
    draft.nodes.push({ ...draft.nodes[1], ...reviewFields(), node_id: 'extra', name: '缺资料节点' })
    const sel = new Set([
      reviewKey({ type: 'node', id: 'b' }), // already confirmed
      reviewKey({ type: 'node', id: 'extra' }), // skipped (missing owner/date/evidence)
      reviewKey({ type: 'edge', id: 'e1' }), // confirmable -> confirmed
      reviewKey({ type: 'edge', id: 'e2' }), // confirmable -> server rejected
    ])
    const rows = reviewObjects(draft)
    const plan = confirmationPlan(rows, sel, draft.scope)
    const snapshot = buildCommitSnapshot({
      token: 1, modelId: draft.model_id, generation: 0, revision: 4,
      digest: draft.device_sha256, selection: sel, previewDraft: draft, plan,
      impact: computeImpact(draft, makeValidation(draft), makeValidation(draft), sel), scope: draft.scope,
    })

    const persisted = structuredClone(draft)
    persisted.revision = 5
    persisted.edges[0].review_status = 'confirmed'
    // e2 remains draft despite HTTP 200
    const issue: Issue = {
      severity: 'review', code: 'REVIEW_REQUIRED', object_type: 'edge', object_id: 'e2',
      path: '/edges/1', message: '服务端拒绝确认', suggestion: '核对证据',
    }
    const receipt = partitionReceipt(snapshot, { revision: 5, working_copy: persisted, issues: [issue] })
    expect(receipt.confirmed).toEqual([{ type: 'edge', id: 'e1' }])
    expect(receipt.skipped.map(s => s.ref)).toEqual([{ type: 'node', id: 'extra' }])
    expect(receipt.failed.map(f => f.ref)).toEqual([{ type: 'edge', id: 'e2' }])
    expect(receipt.confirmed.length + receipt.skipped.length + receipt.failed.length).toBe(receipt.attemptedCount)
    expect(receipt.attemptedCount).toBe(3) // excludes already confirmed node b
  })

  it('parses review diagnostic targets and builds non-mutating withdraw drafts', () => {
    const draft = demo()
    expect(parseReviewIssueTarget(draft, {
      severity: 'review', code: 'EVIDENCE_MISSING', object_type: 'node', object_id: 'b',
      path: '/nodes/0/evidence/0/locator', message: '', suggestion: '',
    })).toEqual({
      ref: { type: 'node', id: 'b' }, field: 'evidence', evidenceIndex: 0, evidenceField: 'locator',
    })
    expect(parseReviewIssueTarget(draft, {
      severity: 'error', code: 'FORMAT_INVALID', object_type: 'node', object_id: 'b',
      path: '/nodes/0/name', message: '', suggestion: '',
    })).toBeNull()

    const withdrawn = buildWithdrawDraft(draft, { type: 'mapping', id: 'm' })
    expect(withdrawn.mappings[0].review_status).toBe('draft')
    expect(withdrawn.mappings[0].owner).toBe(draft.mappings[0].owner)
    expect(draft.mappings[0].review_status).toBe('confirmed')
    expect(buildCandidateDraft(draft, []).mappings[0].review_status).toBe('confirmed')
  })

  it('keeps draft and undo history clean on explicit commitWorkingCopy failure and tracks step on unknown save', async () => {
    const initial = demo()
    vi.spyOn(api, 'open').mockResolvedValue(makeDraftResp(initial))
    await useSession.getState().open(initial.model_id)

    const candidate = structuredClone(initial)
    candidate.nodes[0].owner = '失败未落盘'
    vi.spyOn(api, 'save').mockRejectedValueOnce(new ApiError(409, [{
      severity: 'error', code: 'REVISION_CONFLICT', object_type: 'model', object_id: null,
      path: '/revision', message: 'conflict', suggestion: '',
    }]))

    const fail = await useSession.getState().commitWorkingCopy('编辑核对资料', candidate, { step: 'save' })
    expect(fail.ok).toBe(false)
    expect(useSession.getState().draft?.nodes[0].owner).toBe(initial.nodes[0].owner)
    expect(useSession.getState().past).toEqual([])

    // Clear conflict and test unknown confirm result
    useSession.getState().dismissConflict()
    vi.spyOn(api, 'save').mockRejectedValueOnce(new ApiError(0, []))
    const unknown = await useSession.getState().commitWorkingCopy('', initial, {
      confirm: { node: ['b'] }, history: false, step: 'confirm',
    })
    expect(unknown.ok).toBe(false)
    if (!unknown.ok) expect(unknown.unknown).toBe(true)
    expect(useSession.getState().unknownSave).toBe(true)
    expect(useSession.getState().unknownSaveStep).toBe('confirm')
  })
})
