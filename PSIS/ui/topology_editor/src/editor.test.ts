import { afterEach, describe, expect, it, vi } from 'vitest'
import demoJSON from '../../../tests/fixtures/topology/demo_draft.json'
import topcoatJSON from '../../../tests/fixtures/topology/topcoat_draft.json'
import batch3Release from '../../../tests/fixtures/topology/b3-legacy-complete_release.json'
import { api, ApiError, editPayload } from './api'
import type { DraftResponse, Permission, Validation } from './api'
import type { DraftV2, ExportPreview, IssueV2, ObjectKey, PermitView, RecoveryState, ReleaseState, ReviewResult, UpgradePreviewResponse } from './contracts.generated'
import releaseJSON from '../../../tests/fixtures/topology/demo_release.json'
import { applyBinding, bindingConflicts, mappingKeys } from './binding'
import { addEdge, deleteObject, existingGroup, moveItem, positions, project, reparent, resizeGroup } from './graph'
import { actionFor, dirty, reconcileHistory, replay } from './history'
import { keyId } from './model'
import type { Draft, Issue } from './model'
import { comparisonTargets, frozenView, isDirty, useSession } from './session'
import { clearScopeV2, expandScopeDependencies, publicationObjectsV2, scopeKeysV2, selectScopeV2 } from './scopeSelection'
import { addEdge as addPhysicalEdge, channelsIndistinguishable, deleteObjectV2, GraphEditError, setCapabilityV2,
  setEdgeV2, setPvcOvenModeV2 } from './graph'
import { identityIssues, objectKeyId, objectKeyOrder } from './objectKey'
import { applyReviewValuesV2, buildReviewCandidateV2, buildReviewPlanV2, partitionReviewV2, permissionChangesV2 } from './reviewPlan'

const demo = () => structuredClone(demoJSON) as Draft
const topcoat = () => structuredClone(topcoatJSON) as Draft
const editState = () => useSession.getState()
const v2 = (draft = demo()): DraftV2 => ({
  ...structuredClone(draft), schema_version: '2.0',
  nodes: draft.nodes.map(item => ({ ...item, process_section_id: null })),
  edges: draft.edges.map(item => ({ ...item, channel_identity: null, rule_applicability_ids: [], resource_refs: [],
    production_capability_ids: [], storage_capability_ids: [], transit_capability_ids: [] })),
  process_sections: [], capabilities: [], purpose_permissions: [], production_sections: [], baseline_roles: [],
  production_relations: [], pvc_oven_modes: [], rule_applicability: [], rules: [], catalogs: [], resources: [],
  baseline: { ...draft.baseline, conditional_purposes: [] },
  scope: { ...draft.scope, purpose_keys: [], capability_ids: [], production_section_ids: [], baseline_role_ids: [],
    production_relation_ids: [], pvc_oven_node_ids: [], rule_applicability_ids: [], rule_refs: [], catalog_refs: [], resource_refs: [] },
  migration: null, baseline_boundary: { context: draft.scope.context, as_of: draft.scope.as_of,
    source_revision: draft.revision, verification: 'verified', entries: [] },
})
const emptyPermits = (): PermitView[] => (['permitted', 'production', 'storage', 'transit'] as const)
  .map(view => ({ view, node_ids: [], edge_ids: [], decisions: [], storage_exits: [] }))
const review = (change: Partial<ReviewResult> = {}): ReviewResult => ({
  confirmed_keys: [], rejected_confirm_keys: [], demoted_keys: [], removed_scope_only_keys: [],
  permit_before: emptyPermits(), permit_after: emptyPermits(), issues: [], ...change,
})
const response = (working_copy: Draft | DraftV2, review_result: ReviewResult | null = null): DraftResponse => ({
  api_version: 1, working_copy, device_sha256: working_copy.device_sha256,
  revision: working_copy.revision, comparison: null, issues: [], needs_reconcile: false, resolved_issues: [],
  read_only: working_copy.schema_version === '1.0', permits: review_result?.permit_after ?? null, review_result,
})
const permission: Permission = { state: 'valid', node_ids: ['b', 't'], edge_ids: ['e1'], exclusions: [] }
const valid = (draft: Draft | DraftV2, rr = review(), effective: ObjectKey[] = []): Validation => ({
  api_version: 1, model_id: draft.model_id, revision: draft.revision, device_sha256: draft.device_sha256,
  validated_draft: draft, checklist: { issues: [], unassigned_keys: [], excluded: [] },
  can_save: draft.schema_version === '2.0', mapping_summary: null, permission,
  read_only: draft.schema_version === '1.0', review_result: draft.schema_version === '2.0' ? rr : null,
  permits: draft.schema_version === '2.0' ? rr.permit_after : null,
  effective_review_keys: draft.schema_version === '2.0' ? effective : null,
})
const frozenV2 = (draft: DraftV2): ReleaseState => {
  const permits = emptyPermits()
  return {
    api_version: 1, permission, permits, effective_review_keys: [],
    release_view: { ...draft, document_type: 'release', published_at: draft.updated_at,
      mappings: draft.mappings.map(row => ({ ...row, resolved_keys: row.selected_keys })),
      checklist: { issues: [], excluded: [], unassigned_keys: [] },
      freeze: { permits, content_sha256: 'a'.repeat(64), validation_version: '2.0', dependency_keys: [] } },
  }
}
const projection = (draft: Draft, permission?: Permission) =>
  project(draft, { localGroup: null, expanded: new Set(), permission })
const problem = (code: string): Issue => ({
  severity: 'error', code, object_type: 'model', object_id: null, message: code, path: '', suggestion: '', source_paths: [], related_ids: [], keys: [],
})

const problemV2 = (code: string): IssueV2 => ({ ...problem(code), purpose: null, version: null,
  related_objects: [], witness_edge_ids: [], reason: null })
const edgeKey = { type: 'edge', id: 'e1' } as const
const mappingKey = { type: 'mapping', id: 'm' } as const

function deferred<T>() {
  let resolve!: (value: T) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<T>((complete, fail) => { resolve = complete; reject = fail })
  return { promise, resolve, reject }
}

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  useSession.setState(useSession.getInitialState(), true)
})

describe('controlled graph and history', () => {
  it('projects independently keyed parallel and reciprocal links, then changes one exact link', () => {
    const draft = demo()
    addEdge(draft, 'b', 't', 'another')
    addEdge(draft, 't', 'b', 'return')
    const { items, links } = projection(draft)
    expect(items.map(item => item.id)).toEqual(['group:b', 'node:b', 'node:t'])
    expect(new Set(links.map(row => row.offset)).size).toBe(4)
    expect(links.find(row => row.id === 'edge:return')).toMatchObject({ source: 'node:t', target: 'node:b' })
    const edited = structuredClone(draft)
    deleteObject(edited, { type: 'edge', id: 'e2' })
    const action = actionFor('delete edge', draft, edited)
    expect(edited.edges.map(edge => edge.edge_id)).toEqual(['e1', 'another', 'return'])
    expect(edited.scope.edge_ids).toEqual(['e1'])
    expect(replay(edited, action, 'before').edges.map(({ edge_id }) => edge_id)).toEqual(['e1', 'e2', 'another', 'return'])
  })

  it('moves nested absolute coordinates, preserves them when reparenting and collapses projected edges only', () => {
    const draft = demo()
    draft.groups.push({ group_id: 'parent', parent_group_id: null, name: 'parent' })
    draft.layout.groups.parent = { x: 50, y: 50, height: 400, width: 400, collapsed: false }
    reparent(draft, { type: 'group', id: 'b' }, 'parent')
    expect(positions(draft).nodes.get('b')).toEqual({ x: 10, y: 20 })
    expect(projection(draft).items[1]).toMatchObject({ id: 'group:b', relative: { x: -50, y: -50 } })
    moveItem(draft, { type: 'group', id: 'parent' }, { x: 100, y: 150 })
    expect(draft.layout.nodes.b).toEqual({ x: 60, y: 120 })
    expect(draft.layout.groups.b).toMatchObject({ x: 50, y: 100 })
    draft.layout.groups.parent.collapsed = true
    const collapsed = projection(draft)
    expect(collapsed.items.map(item => item.id)).toEqual(['group:parent', 'node:t'])
    expect(collapsed.links).toHaveLength(1)
    expect(collapsed.links[0]).toMatchObject({ source: 'group:parent', target: 'node:t', proxy: true })
    expect(collapsed.links[0].originals.map(edge => edge.edge_id)).toEqual(['e1', 'e2'])
    const permitted = projection(draft, permission)
    expect(permitted.links[0].originals.map(edge => edge.edge_id)).toEqual(['e1'])
    deleteObject(draft, { type: 'group', id: 'parent' })
    expect(draft.layout.nodes.b).toEqual({ x: 60, y: 120 })
    expect(draft.groups[0].parent_group_id).toBeNull()
    expect(draft.edges).toHaveLength(2)
  })

  it('resizes a nested frame from its top-left while preserving explicit and fallback member positions', () => {
    const draft = demo()
    draft.layout.groups = { parent: { x: 50, y: 80, width: 520, height: 440, collapsed: false } }
    draft.groups.push(
      { group_id: 'parent', parent_group_id: null, name: 'Parent' },
      { group_id: 'child', parent_group_id: 'b', name: 'Child' },
    )
    draft.groups[0].parent_group_id = 'parent'
    draft.nodes.push({ ...draft.nodes[0], node_id: 'implicit', group_id: 'child' })
    delete draft.layout.nodes.b
    const before = positions(draft)
    resizeGroup(draft, 'b', { x: 13, y: 30, width: 311, height: 330 })
    const after = positions(draft)
    expect(after.groups.get('b')).toEqual({ x: 63, y: 110, width: 311, height: 330, collapsed: false })
    expect(after.groups.get('child')).toEqual(before.groups.get('child'))
    expect(after.nodes).toEqual(before.nodes)
    expect(Object.hasOwn(draft.layout.groups, 'child')).toBe(true)
    expect(Object.hasOwn(draft.layout.nodes, 'implicit')).toBe(true)
  })

  it('splits a full label atomically and preserves the other label at the destination', () => {
    const draft = topcoat()
    const one = { plc: 'DEMO', tag: 'buf-1' }
    const two = { plc: 'DEMO', tag: 'buf-1-extra' }
    draft.device_index.push({ ...two, process_area: 'synthetic-buffer-1', rb_index: '' })
    const before = structuredClone(draft)
    const plan = {
      label: 'synthetic-buffer-1', mode: 'selected' as const, replace: ['m1'],
      assignments: [{ nodeId: 'buffer1', keys: [one] }, { nodeId: 'buffer2', keys: [two] }],
    }
    expect(bindingConflicts(draft, plan)).toEqual([])
    expect(bindingConflicts(draft, { ...plan, replace: [] }).map(row => row.key)).toEqual([one, two])
    expect(bindingConflicts(draft, { ...plan, assignments: [...plan.assignments, { nodeId: 'buffer3', keys: [one] }] })[0].duplicate).toBe(true)
    applyBinding(draft, plan, ['one', 'two'])
    expect(draft.mappings.filter(row => row.node_id === 'buffer2').map(row => row.mapping_id)).toEqual(['m2', 'two'])
    expect(new Set(draft.mappings.flatMap(mapping => mappingKeys(draft, mapping).map(keyId))).size).toBe(4)
    const action = actionFor('split', before, draft)
    const undo = replay(draft, action, 'before')
    expect(undo.mappings.find(row => row.mapping_id === 'm1')?.review_status).toBe('draft')
    expect(replay(undo, action, 'after').mappings.map(row => row.mapping_id)).toEqual(draft.mappings.map(row => row.mapping_id))
    expect(undo.device_index).toEqual(before.device_index)
  })

  it('keeps fallback positions of both sibling sets when moving members or removing an enclosing group', () => {
    const draft = demo()
    draft.layout.nodes = {}
    draft.layout.groups = {}
    draft.groups.push(
      { group_id: 'sibling', parent_group_id: null, name: 'sibling' },
      { group_id: 'one', parent_group_id: 'b', name: 'one' },
      { group_id: 'two', parent_group_id: 'b', name: 'two' },
    )
    draft.nodes.push(
      { ...draft.nodes[0], node_id: 'after-b' },
      { ...draft.nodes[0], node_id: 'before-t', group_id: null },
      { ...draft.nodes[0], node_id: 'nested', group_id: 'two' },
    )
    // 'b' precedes siblings in both the original group and the destination array.
    const before = positions(draft)
    reparent(draft, { type: 'node', id: 'b' }, null)
    expect(positions(draft).nodes).toEqual(before.nodes)
    reparent(draft, { type: 'group', id: 'one' }, 'sibling')
    expect(positions(draft).groups).toEqual(before.groups)
    expect(positions(draft).nodes).toEqual(before.nodes)
    deleteObject(draft, { type: 'group', id: 'b' })
    before.groups.delete('b')
    expect(positions(draft).groups).toEqual(before.groups)
    expect(positions(draft).nodes).toEqual(before.nodes)
    expect(existingGroup(draft, 'b')).toBeNull()
    expect(project(draft, { localGroup: 'b', expanded: new Set() }).items).toEqual(projection(draft).items)
  })
})

describe('request ordering and commit rules', () => {
  it('starts undo and redo at the saved revision', async () => {
    const original = v2()
    const demoted = review({ demoted_keys: [edgeKey] })
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'save').mockImplementation(async input => {
      const canonical = structuredClone(input.working_copy as DraftV2)
      canonical.revision += 1
      canonical.updated_at = '2026-12-12T09:01:00+08:00'
      canonical.edges[0].review_status = 'draft'
      return response(canonical, demoted)
    })
    vi.spyOn(api, 'validate').mockImplementation(async body => {
      const projected = structuredClone(body.working_copy as DraftV2)
      projected.edges[0].review_status = 'draft'
      return valid(projected, demoted)
    })
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = 'edited' })
    editState().edit('change direction', draft => { draft.edges[0].from_id = 't' })
    expect(editState().past.length).toBe(2)
    expect(await editState().save()).toBe(true)
    expect(isDirty(editState())).toBe(false)
    expect(editState().past).toHaveLength(2)
    expect(editState().future).toEqual([])
    editState().undo()
    expect(editState().draft).toMatchObject({ revision: 5, updated_at: '2026-12-12T09:01:00+08:00' })
    expect(editState().draft?.edges[0]).toMatchObject({ from_id: original.edges[0].from_id, review_status: 'draft' })
    editState().undo()
    expect(editState().draft?.name).toBe(original.name)
    expect(isDirty(editState())).toBe(true)
    editState().redo()
    editState().redo()
    expect(editState().draft?.edges[0]).toMatchObject({ from_id: 't', review_status: 'draft' })
    expect(isDirty(editState())).toBe(false)
    editState().edit('new branch', draft => { draft.name = 'other' })
    editState().undo()
    expect(editState().draft?.name).toBe('edited')
    expect(isDirty(editState())).toBe(false)
    editState().edit('new branch again', draft => { draft.name = 'another' })
    expect(editState().future).toEqual([])
    await editState().open(original.model_id)
    expect(editState().past).toEqual([])
  })

  it('reads back a receipt that advances the boundary source revision on a rename', async () => {
    const original = { ...v2(), revision: 1 }
    original.baseline_boundary.source_revision = 1
    const stored = { ...original, name: 'edited', revision: 2 }
    const receipt = { ...stored, baseline_boundary: { ...stored.baseline_boundary, source_revision: 2 } }
    const open = vi.spyOn(api, 'open').mockResolvedValueOnce(response(original)).mockResolvedValueOnce(response(stored))
    const validate = vi.spyOn(api, 'validate').mockImplementation(async body =>
      valid((body.working_copy as DraftV2 | undefined) ?? stored))
    vi.spyOn(api, 'save').mockResolvedValue(response(receipt, review()))
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = stored.name })

    expect(await editState().save()).toBe(false)
    expect(validate.mock.calls.map(([body]) => body)).toEqual([
      { ...envelope(original), working_copy: { ...original, name: stored.name } },
      envelope(stored),
    ])
    expect(editState().unknownSave).toBe(true)
    expect(editState().revision).toBe(1)
    await editState().verifySave()
    expect(open).toHaveBeenCalledTimes(2)
    expect(editState().checkedSave?.working_copy).toEqual(stored)
  })

  it.each([
    ['purpose capability_ids', (draft: DraftV2) => { draft.purpose_permissions[0].capability_ids = [] }],
    ['purpose route_status', (draft: DraftV2) => { draft.purpose_permissions[0].route_status = 'conditional' }],
    ['production relation edge_id', (draft: DraftV2) => { draft.production_relations[0].edge_id = 'e3' }],
    ['all 49 scope keys', (draft: DraftV2) => {
      expect(scopeKeysV2(draft.scope)).toHaveLength(49)
      draft.scope = clearScopeV2(draft.scope)
    }],
    ['device index', (draft: DraftV2) => { draft.device_index = [] }],
    ['confirmed resource status', (draft: DraftV2) => { draft.resources[0].review_status = 'draft' }],
    ['boundary entries', (draft: DraftV2) => { draft.baseline_boundary.entries = [] }],
    ['passed view edges', (_draft: DraftV2, permits: PermitView[]) => {
      const production = permits.find(view => view.view === 'production')!
      expect(production.edge_ids.length).toBeGreaterThan(0)
      production.edge_ids = []
    }],
  ] as const)('stops writes and reads back when the save receipt rewrites %s', async (_field, corrupt) => {
    const { freeze: _freeze, published_at: _published, checklist: _checklist, ...source } = structuredClone(batch3Release)
    const original = { ...source, document_type: 'draft',
      mappings: source.mappings.map(({ resolved_keys: _resolved, ...row }) => row) } as DraftV2
    const checked = { ...original, name: 'edited', revision: original.revision + 1 }
    const rewritten = structuredClone(checked)
    const permits = structuredClone(batch3Release.freeze.permits) as PermitView[]
    const rewrittenPermits = structuredClone(permits)
    corrupt(rewritten, rewrittenPermits)
    expect([rewritten, rewrittenPermits]).not.toEqual([checked, permits])
    const verifiedReview = review({ permit_after: permits })
    const open = vi.spyOn(api, 'open').mockResolvedValueOnce(response(original)).mockResolvedValueOnce(response(checked, verifiedReview))
    vi.spyOn(api, 'validate').mockImplementation(async body => valid(body.working_copy as DraftV2 ?? checked, verifiedReview))
    const save = vi.spyOn(api, 'save').mockResolvedValue(response(rewritten, review({ permit_after: rewrittenPermits })))
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = checked.name })
    expect(await editState().save()).toBe(false)
    expect(editState().unknownSave).toBe(true)
    expect(editState().revision).toBe(original.revision)
    expect(editState().edit('blocked', draft => { draft.name = 'blocked' })).toBe(false)
    expect(await editState().save()).toBe(false)
    expect(save).toHaveBeenCalledTimes(1)
    await editState().verifySave()
    expect(open).toHaveBeenCalledTimes(2)
    expect(editState().checkedSave?.working_copy).toEqual(checked)
    expect(editState().unknownSave).toBe(true)
    editState().resumeAfterCheck()
    expect(editState().draft).toEqual(checked)
    expect(editState().unknownSave).toBe(false)
  })

  it('discards late permission and uploads after reopening A → B → A', async () => {
    const original = v2()
    const other = v2(topcoat())
    vi.spyOn(api, 'open').mockImplementation(async id => response(id === original.model_id ? original : other))
    const lateValidation = deferred<Validation>()
    const lateUpload = deferred<Awaited<ReturnType<typeof api.upload>>>()
    vi.spyOn(api, 'validate').mockReturnValue(lateValidation.promise)
    vi.spyOn(api, 'upload').mockReturnValue(lateUpload.promise)
    await editState().open(original.model_id)
    const pendingValidation = editState().validate()
    const pendingUpload = editState().upload(new File(['image'], 'topcoat.png', { type: 'image/png' }))
    await editState().open(other.model_id)
    await editState().open(original.model_id)
    lateValidation.resolve(valid(original))
    lateUpload.resolve({ api_version: 1, path: 'uploads/rejected.png', width: 10, height: 10 })
    expect(await pendingValidation).toBe(false)
    await pendingUpload
    expect(editState().draft?.layout.background).toBeNull()
    expect(editState().validation).toBeNull()
  })

  it('recomputes changed-device preview after a local edit and accepts the current observed digest explicitly', async () => {
    const original = v2()
    const currentDigest = 'e'.repeat(64)
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const validate = vi.spyOn(api, 'validate').mockImplementation(async input => {
      const work = { ...input.working_copy as DraftV2, device_sha256: currentDigest }
      if (input.expected_device_sha256 !== currentDigest) {
        work.baseline_boundary = { ...work.baseline_boundary, source_revision: 99 }
      }
      if (input.expected_device_sha256 === currentDigest) return valid(work)
      throw new ApiError(409, [problem('CONFIG_CHANGED')], { working_copy: work, current_device_sha256: currentDigest })
    })
    await editState().open(original.model_id)
    await editState().validate()
    editState().edit('rename while viewing conflict', work => { work.name = 'retained' })
    await editState().acceptConflict()
    expect(editState().digest).toBe(original.device_sha256)
    expect(validate).toHaveBeenCalledTimes(2)
    await editState().acceptConflict()
    expect(editState().digest).toBe(currentDigest)
    expect(editState().draft).toMatchObject({ baseline_boundary: original.baseline_boundary, migration: original.migration })
    expect(validate.mock.lastCall?.[0].working_copy).toMatchObject({ baseline_boundary: original.baseline_boundary, migration: original.migration })
    expect(editState().draft?.name).toBe('retained')
    expect(editState().draft?.revision).toBe(original.revision)
    expect(editState().needsReconcile).toBe(true)
    expect(editState().validation?.device_sha256).toBe(currentDigest)
  })

  it('checks saved state after a lost response before allowing another save', async () => {
    const original = v2()
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const save = vi.spyOn(api, 'save').mockRejectedValue(new ApiError(0, []))
    vi.spyOn(api, 'validate').mockImplementation(async body => valid(body.working_copy as DraftV2))
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = 'local' })
    expect(await editState().save()).toBe(false)
    expect(open).toHaveBeenCalledTimes(1)
    expect(editState().unknownSave).toBe(true)
    expect(await editState().save()).toBe(false)
    expect(save).toHaveBeenCalledTimes(1)
    await editState().verifySave()
    expect(open).toHaveBeenCalledTimes(2)
    editState().resumeAfterCheck()
    expect(editState().unknownSave).toBe(false)
    expect(dirty(editState().draft, original)).toBe(true)
  })

  it.each([
    { status: 503, observed: null },
    { status: 0, observed: null },
    { status: 502, observed: null },
    { status: 409, observed: 'a'.repeat(64) },
  ])('invalidates an in-flight permission after a catalog error ($status)', async ({ status, observed }) => {
    const original = v2()
    const late = deferred<Validation>()
    const fresh = deferred<Validation>()
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const validate = vi.spyOn(api, 'validate').mockReturnValueOnce(late.promise).mockReturnValueOnce(fresh.promise)
    await editState().open(original.model_id)
    const pending = editState().validate()
    const error = observed === null ? new ApiError(status, [problem('IO_FAILED')]) :
      new ApiError(status, [problem('CONFIG_CHANGED')], { current_device_sha256: observed })
    editState().observeDeviceFailure(error)
    expect(validate).toHaveBeenCalledTimes(2)
    expect(editState().validation).toBeNull()
    expect(editState().inputBlocked).toBe(observed === null)
    late.resolve(valid(original))
    expect(await pending).toBe(false)
    expect(editState().validation).toBeNull()
    fresh.reject(observed === null ? new ApiError(503, [problem('IO_FAILED')]) :
      new ApiError(409, [problem('CONFIG_CHANGED')], { current_device_sha256: observed }))
    await vi.waitFor(() => expect(editState().validating).toBe(false))
    expect(editState().validation).toBeNull()
    expect(editState().inputBlocked).toBe(observed === null)
  })

  it('distinguishes an undecodable catalog reply from an interrupted request', async () => {
    const fetch = vi.fn().mockResolvedValueOnce(new Response('partial reply')).mockRejectedValueOnce(new TypeError('disconnected'))
    vi.stubGlobal('fetch', fetch)
    await expect(api.labels()).rejects.toMatchObject({ status: 502 })
    await expect(api.points('DEMO 缓存区', demo().device_sha256, '', '', 0, 1)).rejects.toMatchObject({ status: 0 })
  })

  it('clears an obsolete device conflict after a successful recheck of the restored digest', async () => {
    const original = v2()
    const competing = 'a'.repeat(64)
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'validate').mockRejectedValueOnce(new ApiError(409, [problem('CONFIG_CHANGED')], {
      current_device_sha256: competing, working_copy: { ...original, device_sha256: competing },
    })).mockImplementationOnce(async body => valid(body.working_copy as DraftV2))
    vi.spyOn(api, 'save').mockImplementation(async input => response({ ...input.working_copy as DraftV2, revision: original.revision + 1 }, review()))
    await editState().open(original.model_id)
    await editState().validate()
    expect(editState().conflict?.error.status).toBe(409)
    editState().edit('continue local edit', work => { work.name = 'kept' })
    await editState().acceptConflict()
    expect(editState().conflict).toBeNull()
    expect(editState().notice).toBe('')
    expect(editState().validation?.permission).toEqual(permission)
    expect(await editState().save()).toBe(true)
    expect(editState().draft?.name).toBe('kept')
  })

  it('cancels a pending create preflight before it can submit or replace the current work', async () => {
    const original = v2()
    const labels = deferred<Awaited<ReturnType<typeof api.labels>>>()
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'labels').mockReturnValue(labels.promise)
    const create = vi.spyOn(api, 'create')
    await editState().open(original.model_id)
    editState().edit('unsaved rename', draft => { draft.name = 'retained' })
    const token = editState().token
    const cancelled = editState().open('new-model', { name: 'new', context: 'demo', as_of: '2026-12-12' })
    expect(editState().busy).toBe('preparing')
    editState().cancelPreparation()
    editState().edit('second unsaved rename', draft => { draft.name = 'retained again' })
    labels.resolve({ api_version: 1, device_sha256: original.device_sha256, total: 0, items: [], issues: [] })
    expect(await cancelled).toBe(false)
    expect(create).not.toHaveBeenCalled()
    expect(editState().busy).toBeNull()
    expect(editState().token).toBe(token)
    expect(editState().draft?.name).toBe('retained again')
    expect(isDirty(editState())).toBe(true)
  })

  it('retains rejected complete keys alongside confirmations at the actual new revision', async () => {
    const original = readyForReview(v2())
    const next = structuredClone(original)
    next.nodes[0].review_status = 'confirmed'
    next.mappings[0].review_status = 'confirmed'
    const actual = structuredClone(next)
    actual.mappings[0].review_status = 'draft'
    const key = { type: 'node', id: actual.nodes[0].node_id } as const
    const issue = { ...problemV2('REVIEW_REQUIRED'), object_type: 'mapping', object_id: 'm',
      path: '/mappings/0/evidence', related_objects: [mappingKey] }
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const persisted = { ...actual, revision: original.revision + 1 }
    const save = vi.spyOn(api, 'save').mockResolvedValue(response(persisted,
      review({ confirmed_keys: [key], rejected_confirm_keys: [mappingKey], issues: [issue] })))
    vi.spyOn(api, 'validate').mockImplementation(async body => {
      if (body.expected_revision === persisted.revision) return valid(persisted)
      return body.confirm_keys
        ? valid(next, review({ confirmed_keys: [mappingKey, key] }), [mappingKey, key]) : valid(original)
    })
    await editState().open(original.model_id)
    expect((await editState().previewReviewSelection(original, [key, mappingKey], 'both'))?.count).toBe(2)
    expect((await editState().confirmSelection(original, [key, mappingKey], 'both')).confirmed).toBe(true)
    expect(save.mock.calls[0][0]).not.toHaveProperty('working_copy')
    expect(editState().revision).toBe(original.revision + 1)
    expect(editState().confirmationReceipt).toEqual({
      revision: original.revision + 1, accepted: [key], rejected: [mappingKey], skipped: [], issues: [issue],
    })
  })
})

describe('version workflows', () => {
  const preview = (draft: DraftV2): ExportPreview => ({
    api_version: 1, model_id: draft.model_id, revision: draft.revision, scope: draft.scope,
    device_sha256: draft.device_sha256, checklist: { issues: [], excluded: [], unassigned_keys: [] },
    permission, can_publish: true, permits: emptyPermits(),
  })
  const recovery = (draft: DraftV2): RecoveryState => ({
    api_version: 1, model_id: draft.model_id, action: 'restore_backup',
    backup: response(draft), rebuild_preview: null, issues: [], restore_token: 'opaque', read_only: false,
  })

  it('cancels pending recovery and rejects preflight after a local edit', async () => {
    const draft = v2()
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    const pending = deferred<RecoveryState>()
    vi.spyOn(api, 'recovery').mockReturnValue(pending.promise)
    vi.spyOn(api, 'exportPreview').mockResolvedValue(preview(draft))
    const publish = vi.spyOn(api, 'publish')
    await editState().open(draft.model_id)
    const read = editState().previewRecovery(draft.model_id)
    editState().cancelWorkflow()
    pending.resolve(recovery(draft))
    expect(await read).toBe(false)
    expect(editState().recovery).toBeNull()
    await editState().previewExport()
    editState().edit('unsaved rename', work => { work.name = 'new local name' })
    expect(await editState().publish()).toBe(false)
    expect(editState().exportPreview).toBeNull()
    expect(publish).not.toHaveBeenCalled()
  })

  it('excludes competing writes during recovery and opens the committed result in a new session', async () => {
    const draft = v2()
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    vi.spyOn(api, 'recovery').mockResolvedValue(recovery(draft))
    const applied = deferred<DraftResponse>()
    const send = vi.spyOn(api, 'restore').mockReturnValue(applied.promise)
    await editState().open(draft.model_id)
    editState().edit('rename', work => { work.name = 'local edit' })
    const prior = editState().token
    await editState().previewRecovery(draft.model_id)
    expect(await editState().applyRecovery()).toBe(false)
    const applying = editState().applyRecovery(true)
    expect(await editState().open(draft.model_id)).toBe(false)
    expect(await editState().applyRecovery()).toBe(false)
    expect(await editState().save()).toBe(false)
    expect(open).toHaveBeenCalledTimes(1)
    expect(send).toHaveBeenCalledExactlyOnceWith({ model_id: draft.model_id, restore_token: 'opaque' })
    applied.resolve({ ...response({ ...draft, revision: 7 }), resolved_issues: [problem('BASELINE_MISSING')] })
    expect(await applying).toBe(true)
    expect(editState().revision).toBe(7)
    expect(editState().token).toBeGreaterThan(prior)
    expect(editState().past).toEqual([])
    expect(editState().recoveryLocal?.name).toBe('local edit')
    expect(editState().inputBlocked).toBe(false)
    expect(editState().resolvedIssues.map(issue => issue.code)).toEqual(['BASELINE_MISSING'])
  })

  it('rejects late frozen data for a cancelled model and checks the original release after a lost write', async () => {
    const draft = v2()
    const frozen = frozenV2(draft)
    const version = { model_id: frozen.release_view.model_id, revision: frozen.release_view.revision }
    const late = deferred<ReleaseState>()
    const loadRelease = vi.spyOn(api, 'release').mockReturnValueOnce(late.promise).mockResolvedValueOnce(frozen)
    vi.spyOn(api, 'open').mockResolvedValue(response({ ...draft, revision: version.revision }))
    vi.spyOn(api, 'exportPreview').mockImplementation(async body => preview({ ...draft, revision: body.expected_revision }))
    vi.spyOn(api, 'publish').mockRejectedValue(new ApiError(502, []))
    await editState().open(draft.model_id)
    const stale = editState().readRelease(version)
    await editState().open(draft.model_id)
    late.resolve(frozen)
    expect(await stale).toBe(false)
    expect(editState().release).toBeNull()
    await editState().previewExport()
    expect(await editState().publish()).toBe(false)
    expect(editState().unknownWrite?.kind).toBe('publish')
    expect(editState().validation).toBeNull()
    expect(await editState().save()).toBe(false)
    expect(await editState().verifyWrite()).toBe('release')
    expect(loadRelease).toHaveBeenLastCalledWith(version.model_id, version.revision)
    expect(editState().release?.result).toEqual(frozen)
    expect(editState().revision).toBe(version.revision)
    expect(editState().digest).toBe(draft.device_sha256)
  })

  it('drops superseded frozen reads and downloads when the user switches revision or closes the view', async () => {
    const frozen = { api_version: 1, release_view: releaseJSON, permission, permits: null, effective_review_keys: null } as ReleaseState
    const first = { model_id: frozen.release_view.model_id, revision: frozen.release_view.revision }
    const second = { ...first, revision: first.revision + 1 }
    const later: ReleaseState = { ...frozen, release_view: { ...frozen.release_view, revision: second.revision } }
    const read = deferred<ReleaseState>()
    vi.spyOn(api, 'release').mockReturnValueOnce(read.promise).mockResolvedValueOnce(later)
    const firstRead = editState().readRelease(first)
    expect(await editState().readRelease(second)).toBe(true)
    read.resolve(frozen)
    expect(await firstRead).toBe(false)
    expect(editState().release?.result.release_view.revision).toBe(second.revision)

    const downloaded = deferred<{ name: string; blob: Blob }>()
    vi.spyOn(api, 'downloadRelease').mockReturnValueOnce(downloaded.promise)
    const pendingDownload = editState().downloadRelease()
    editState().cancelWorkflow()
    downloaded.resolve({ name: 'frozen.json', blob: new Blob() })
    expect(await pendingDownload).toBeNull()
    expect(editState().downloadNotice).toBe('')
  })

  it('keeps a published result pending when the draft check returns an unrelated conflict', async () => {
    const draft = v2()
    const open = vi.spyOn(api, 'open').mockResolvedValueOnce(response(draft))
      .mockRejectedValueOnce(new ApiError(409, [problem('REVISION_CONFLICT')]))
    vi.spyOn(api, 'exportPreview').mockResolvedValue(preview(draft))
    vi.spyOn(api, 'publish').mockRejectedValue(new ApiError(502, []))
    vi.spyOn(api, 'release').mockRejectedValue(new ApiError(404, [problem('NOT_FOUND')]))
    const recover = vi.spyOn(api, 'recovery')
    await editState().open(draft.model_id)
    expect(await editState().previewExport()).toBe(true)
    expect(await editState().publish()).toBe(false)
    expect(await editState().verifyWrite()).toBeNull()
    expect(open).toHaveBeenLastCalledWith(draft.model_id)
    expect(editState().workflowError?.issues[0].code).toBe('REVISION_CONFLICT')
    expect(editState().unknownWrite?.kind).toBe('publish')
    expect(editState().openFailure).toBeNull()
    expect(await editState().previewRecovery(draft.model_id)).toBe(false)
    expect(recover).not.toHaveBeenCalled()
  })
})

function readyForReview(draft: DraftV2) {
  for (const row of [...draft.nodes, ...draft.mappings, ...draft.edges]) {
    row.owner = '核对人'
    row.context = draft.scope.context
    row.effective_from = draft.scope.as_of
    row.evidence = [{ source: '样例', version_or_date: '1', locator: '页 1' }]
    row.review_status = 'draft'
  }
  return draft
}

const purposeKey = (purpose: 'production' | 'storage' | 'transit'): ObjectKey =>
  ({ type: 'purpose_permission', id: 'e1', purpose })
const catalogKey = (version: number): ObjectKey => ({ type: 'catalog', id: 'same', version })
const comparison = (previous_sha256: string, current_sha256: string) => ({
  previous_sha256, current_sha256, device_changes: [], index_order_changed: false,
  summary_only: true, scope_changed: false, affected_ids: {}, affected_exclusions: [],
  affected_keys: [], object_changes: [], issues: [],
})
const envelope = (draft: DraftV2) => ({
  model_id: draft.model_id, expected_revision: draft.revision, expected_device_sha256: draft.device_sha256,
})

describe('2.0 keys, HTTP and work copies', () => {
  it('preserves distinct purposes, Unicode identities and exact versions', () => {
    const keys = [purposeKey('production'), purposeKey('storage'), catalogKey(12), catalogKey(2),
      { type: 'node', id: '\u{10000}' }, { type: 'node', id: '\uffff' }] satisfies ObjectKey[]
    expect(new Set(keys.map(objectKeyId)).size).toBe(keys.length)
    expect(keys.sort(objectKeyOrder).slice(0, 2)).toEqual([catalogKey(2), catalogKey(12)])
    expect(keys[2].id).toBe('\uffff')
    expect(() => objectKeyId(catalogKey(Number.MAX_SAFE_INTEGER + 1))).toThrow()
    expect(identityIssues({ scope: { catalog_refs: [{ id: 'same', version: Number.MAX_SAFE_INTEGER + 1 }] } }))
      .toMatchObject([{ path: '/scope/catalog_refs/0/version', code: 'FORMAT_INVALID' }])
  })

  it('keeps incomplete comparison rows grouped while retaining both purpose keys', () => {
    const diff = comparison('a'.repeat(64), 'b'.repeat(64))
    const first = purposeKey('production')
    const second = purposeKey('storage')
    const result = comparisonTargets({
      ...diff, affected_keys: [first],
      object_changes: [
        { object_id: 'e1', object_type: 'purpose_permission', key: first, before: null, after: {} },
        { object_id: 'e1', object_type: 'purpose_permission', key: null, before: {}, after: {} },
      ],
    }, review({ demoted_keys: [second] }))
    expect(result.keys).toEqual([first, second])
    expect(result.grouped).toHaveLength(1)
    expect(result.ambiguous).toBe(true)
  })

  it.each([403, 404, 409, 413, 415, 422, 503])('parses structured errors and never retries %s', async status => {
    const issue = problemV2(status === 409 ? 'CONFIG_CHANGED' : 'IO_FAILED')
    const conflict = { current_revision: 8, current_device_sha256: 'f'.repeat(64) }
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ api_version: 1, issues: [issue], conflict }), { status }))
    vi.stubGlobal('fetch', fetch)
    await expect(api.open('original')).rejects.toMatchObject({ status, issues: [issue], conflict, retryable: false })
    expect(fetch).toHaveBeenCalledTimes(1)
  })

  it('serializes clean operations without placeholders and enforces version-specific keys', async () => {
    const draft = v2()
    expect(editPayload({ ...envelope(draft), working_copy: null, confirm_keys: [], withdraw_keys: null })).toEqual(envelope(draft))
    expect(editPayload({ ...envelope(draft), confirm_keys: [mappingKey] })).toEqual({
      ...envelope(draft), confirm_keys: [mappingKey],
    })
    expect(() => editPayload({ ...envelope(draft), confirm_keys: [mappingKey], withdraw_keys: [mappingKey] })).toThrow()
    expect(editPayload({ ...envelope(draft), confirm_keys: [mappingKey], withdraw_keys: [edgeKey] })).toEqual({
      ...envelope(draft), confirm_keys: [mappingKey], withdraw_keys: [edgeKey],
    })
    expect(() => editPayload({ ...envelope(draft), working_copy: demo(), confirm_keys: null })).toThrow()
    expect(() => editPayload({ ...envelope(draft), working_copy: draft }, { edge: ['e1'] })).toThrow()
    const fetch = vi.fn().mockResolvedValueOnce(new Response(JSON.stringify(response(draft)), { status: 201 }))
      .mockResolvedValueOnce(new Response('{ "frozen": true }', { headers: {
        'Content-Type': 'application/json', 'Content-Disposition': 'attachment; filename="model-r4.json"',
      } }))
    vi.stubGlobal('fetch', fetch)
    await api.create({ model_id: draft.model_id, name: draft.name, context: draft.scope.context,
      as_of: draft.scope.as_of, expected_device_sha256: draft.device_sha256 })
    expect(JSON.parse(fetch.mock.calls[0][1].body).schema_version).toBe('2.0')
    const downloaded = await api.downloadRelease(draft.model_id, draft.revision)
    expect(fetch.mock.calls[1][0]).toContain('download=true')
    expect(downloaded.name).toBe('model-r4.json')
    expect(await downloaded.blob.text()).toBe('{ "frozen": true }')
  })

  it('rejects unsafe identity integers before allowing draft edits', async () => {
    const draft = v2()
    draft.revision = Number.MAX_SAFE_INTEGER + 1
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    expect(await editState().open(draft.model_id)).toBe(false)
    expect(editState().issues.some(issue => issue.path === '/working_copy/revision')).toBe(true)
    expect(editState().draft).toBeNull()
  })

  it('retains the original release discriminator and frozen mappings for graph projection', () => {
    const frozen = frozenV2(v2())
    const adapter = frozenView(frozen)
    expect(adapter.document).toBe(frozen.release_view)
    expect(adapter.document.document_type).toBe('release')
    expect(adapter.document.mappings[0]).toHaveProperty('resolved_keys')
    expect(project(adapter.document, { localGroup: null, expanded: new Set() }).items.length).toBeGreaterThan(0)
  })
})

describe('2.0 graph, scope and history', () => {
  const details = { source: '通道记录', version_or_date: '1', locator: '图 1' }
  const channel = (id: string, station_sequence: string[], locator = '图 1') =>
    ({ channel_id: id, station_sequence, evidence: { ...details, locator } })
  const reviewed = { review_status: 'draft', owner: null, context: null, effective_from: null, evidence: [] } as const
  const fields = () => ({ ...reviewed, evidence: [] })

  it('proves physical independence with channel ID, stations and evidence before adding parallel edges', () => {
    const draft = v2()
    const first = draft.edges[0]
    draft.edges = draft.edges.filter(edge => edge === first || edge.from_id !== first.from_id || edge.to_id !== first.to_id)
    first.channel_identity = channel('main', ['RB1', 'RB2'])
    expect(channelsIndistinguishable(channel('main', ['RB9']), channel('main', ['RB2']))).toBe(true)
    expect(channelsIndistinguishable(channel('a', ['RB1', 'RB2']), channel('b', ['RB2', 'RB3']))).toBe(true)
    expect(channelsIndistinguishable(channel('a', []), channel('b', ['RB9']))).toBe(true)
    const { from_id, to_id } = draft.edges[0]
    expect(() => addPhysicalEdge(draft, from_id, to_id, 'bad', channel('other', ['RB2']))).toThrow(GraphEditError)
    expect(draft.edges.find(edge => edge.edge_id === 'bad')).toBeUndefined()
    expect(addPhysicalEdge(draft, from_id, to_id, 'separate', channel('other', ['RB9']))).toBe('separate')
  })

  it('allows existing parallel edges to gain evidence one at a time before adding another', () => {
    const draft = v2()
    const first = draft.edges[0]
    const second = { ...first, edge_id: 'old-parallel', channel_identity: null }
    draft.edges = [first, second]
    setEdgeV2(draft, { ...first, channel_identity: channel('a', ['A']) })
    expect(() => addPhysicalEdge(draft, first.from_id, first.to_id, 'new', channel('c', ['C']))).toThrow()
    setEdgeV2(draft, { ...second, channel_identity: channel('b', ['B']) })
    expect(addPhysicalEdge(draft, first.from_id, first.to_id, 'new', channel('c', ['C']))).toBe('new')
  })

  it('drops inactive purpose scope on an atomic edge transition without deleting history', () => {
    const draft = v2()
    draft.edges[0].route_status = 'purpose_restricted'
    draft.purpose_permissions = [{ ...fields(), edge_id: 'e1', purpose: 'storage', route_status: 'allowed',
      capability_ids: [], rule_applicability_ids: [], resource_refs: [] }]
    draft.scope = selectScopeV2(draft.scope, [edgeKey, purposeKey('storage')])
    setEdgeV2(draft, { ...draft.edges[0], route_status: 'unknown', storage_capability_ids: ['c'] })
    expect(draft.scope.purpose_keys).toEqual([])
    expect(draft.edges[0].storage_capability_ids).toEqual([])
    expect(draft.purpose_permissions).toHaveLength(1)
    setEdgeV2(draft, { ...draft.edges[0], route_status: 'purpose_restricted' })
    expect(draft.scope.purpose_keys).toEqual([])
  })

  it('creates PVC spray and dry abilities, checks oven membership and removes PVC configuration with dry ability', () => {
    const draft = v2()
    const node = draft.nodes[0]
    draft.process_sections = [{ section_id: 'pvc', name: 'PVC', kind: 'pvc' }]
    node.process_section_id = 'pvc'
    const capability = { ...fields(), capability_id: 'spray', node_id: node.node_id, kind: 'operation' as const,
      operation: 'spray' as const, step_codes: ['pvc_seal' as const], exit_paths: [],
      resource_refs: [], rule_applicability_ids: [] }
    setCapabilityV2(draft, capability)
    const oven = { ...fields(), node_id: node.node_id, configuration: 'D' as const, exit_paths: [], rule_applicability_ids: [] }
    expect(() => setPvcOvenModeV2(draft, oven)).toThrow()
    setCapabilityV2(draft, { ...capability, capability_id: 'dry', operation: 'dry', step_codes: ['dry'] })
    setPvcOvenModeV2(draft, oven)
    expect(draft.pvc_oven_modes).toHaveLength(1)
    deleteObjectV2(draft, { type: 'capability', id: 'dry' })
    expect(draft.pvc_oven_modes).toEqual([])
    expect(draft.capabilities.map(row => row.step_codes)).toEqual([['pvc_seal']])
  })

  it('deletes the node closure in one history entry and restores business references pending review', () => {
    const draft = v2()
    const edge = draft.edges[0]
    draft.purpose_permissions = [{ ...fields(), edge_id: edge.edge_id, purpose: 'storage', route_status: 'unknown',
      capability_ids: [], rule_applicability_ids: [], resource_refs: [] }]
    draft.capabilities = [{ ...fields(), kind: 'storage', capability_id: 'storage', node_id: edge.from_id,
      operation: null, step_codes: [], resource_refs: [], rule_applicability_ids: [], exit_paths: [
        { edge_ids: [edge.edge_id], purpose: 'transit', existing_stock_evidence: null, rule_applicability_ids: [] },
      ] }]
    const before = structuredClone(draft)
    deleteObjectV2(draft, { type: 'node', id: edge.to_id })
    expect(draft.purpose_permissions).toEqual([])
    expect(draft.capabilities[0].exit_paths).toEqual([])
    const action = actionFor('删除闭包', before, draft)
    const restored = replay({ ...draft, revision: 12 }, action, 'before')
    expect(restored.revision).toBe(12)
    expect(restored.edges.find(item => item.edge_id === edge.edge_id)?.review_status).toBe('draft')
    expect(restored.capabilities[0].exit_paths).toEqual(before.capabilities[0].exit_paths)
    expect(restored.scope.edge_ids).not.toContain(edge.edge_id)
    expect(replay(restored, action, 'after').purpose_permissions).toEqual([])
  })

  it('blocks deletion of a target used by a third-batch resource without touching the graph', () => {
    const draft = v2()
    draft.resources = [{ ...fields(), resource_id: 'meter', version: 3, name: 'meter', kind: 'positions',
      metering: null, targets: [edgeKey], rule_applicability_ids: [], position_mapping_ids: [] }]
    const before = structuredClone(draft)
    try {
      deleteObjectV2(draft, edgeKey)
      expect.unreachable()
    } catch (err) {
      expect(err).toMatchObject({ blockingKeys: [{ type: 'resource', id: 'meter', version: 3 }] })
    }
    expect(draft).toEqual(before)
  })

  it('clears all 13 scope groups and expands cycles by complete key without selecting child purposes', () => {
    const draft = v2()
    const keys = [
      { type: 'node', id: draft.mappings[0].node_id }, edgeKey, mappingKey, purposeKey('storage'),
      { type: 'capability', id: 'a' }, { type: 'production_section', id: 'a' }, { type: 'baseline_role', id: 'a' },
      { type: 'production_relation', id: 'a' }, { type: 'pvc_oven_mode', id: 'a' },
      { type: 'rule_applicability', id: 'a' }, { type: 'rule', id: 'a', version: 1 }, catalogKey(1),
      { type: 'resource', id: 'a', version: 1 },
    ] satisfies ObjectKey[]
    draft.scope = selectScopeV2(draft.scope, keys)
    expect(scopeKeysV2(draft.scope)).toHaveLength(13)
    expect(scopeKeysV2(clearScopeV2(draft.scope))).toEqual([])
    expect(clearScopeV2(draft.scope).purpose).toBe('candidate')
    const siblings = [draft.mappings[0], { ...draft.mappings[0], mapping_id: 'second' }]
    draft.mappings = siblings
    const tree = expandScopeDependencies(publicationObjectsV2(draft), [edgeKey])
    expect(tree.dependencies).toContainEqual(mappingKey)
    expect(tree.dependencies).toContainEqual({ type: 'mapping', id: 'second' })
    expect(tree.dependencies).not.toContainEqual(purposeKey('storage'))
    expect(tree.missing).toEqual([])
  })

  it('retains exact third-batch versions, business fields and service metadata across undo', async () => {
    const draft = v2()
    draft.catalogs = [1, 2].map(version => ({
      ...fields(), catalog_id: 'same', version, source: null, kind: 'color',
      items: [{ code: 'X', label: String(version), source_kind: 'manual', source_missing: false }],
    }))
    const candidate = applyReviewValuesV2(draft, [{ key: catalogKey(2), values: {
      owner: '新责任人', context: draft.scope.context, effective_from: draft.scope.as_of, evidence: [details],
    } }])
    const action = actionFor('资料修改', draft, candidate)
    const updatedBoundary = { ...draft.baseline_boundary, source_revision: 10 }
    const undone = replay({ ...candidate, revision: 10, baseline_boundary: updatedBoundary }, action, 'before')
    expect(undone.catalogs).toEqual(draft.catalogs)
    expect(undone.baseline_boundary).toEqual(updatedBoundary)
    expect(undone.revision).toBe(10)
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    await editState().open(draft.model_id)
    editState().edit('逆序', model => { model.catalogs.reverse() })
    editState().edit('越权变更', model => { model.baseline_boundary.source_revision = 1 })
    expect(editState().draft).toEqual(draft)
    expect(editState().past).toEqual([])
  })
})

describe('2.0 review receipt, scope and request isolation', () => {
  it('partitions by complete keys and refuses an unproven skip or a duplicate across receipt groups', () => {
    const saved = readyForReview(v2())
    saved.mappings[0].review_status = 'confirmed'
    const plan = buildReviewPlanV2({ selected: [mappingKey, edgeKey, mappingKey], candidate: saved, saved, effectiveKeys: null })
    expect(plan.C).toEqual([])
    expect(plan.P).toEqual([edgeKey, mappingKey])
    expect(partitionReviewV2([mappingKey], review(), saved, [])).toBeNull()
    expect(partitionReviewV2([mappingKey], review(), saved, [mappingKey], saved)?.skipped).toEqual([mappingKey])
    expect(partitionReviewV2([mappingKey], review({ confirmed_keys: [mappingKey], rejected_confirm_keys: [mappingKey] }),
      saved, [])).toBeNull()
  })

  it('keeps the two permission views separate even for the same edge ID', () => {
    const before = emptyPermits()
    before[1].edge_ids = ['e1']
    before[1].decisions = [{ key: purposeKey('production'), result: 'passed', reasons: [] }]
    const after = emptyPermits()
    after[2].edge_ids = ['e1']
    after[2].decisions = [{ key: purposeKey('storage'), result: 'passed', reasons: [] }]
    const delta = permissionChangesV2(before, after)
    expect(delta[1].edges.removed).toEqual(['e1'])
    expect(delta[2].edges.added).toEqual(['e1'])
    expect(delta[2].decisions[0].after?.key).toEqual(purposeKey('storage'))
  })

  it('discards out-of-order panel replies, maintains independent scope preview, and rejects reordered views', async () => {
    const draft = v2()
    const old = deferred<Validation>()
    const latest = deferred<Validation>()
    const scope = deferred<Validation>()
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    vi.spyOn(api, 'validate').mockReturnValueOnce(old.promise).mockReturnValueOnce(scope.promise)
      .mockReturnValueOnce(latest.promise)
    await editState().open(draft.model_id)
    const first = editState().previewEdit('panel', {}, 'old')
    const scopeRead = editState().previewEdit('scope', {}, 'scope')
    const second = editState().previewEdit('panel', {}, 'latest')
    old.resolve(valid(draft))
    expect(await first).toBeNull()
    scope.resolve(valid(draft))
    expect(await scopeRead).not.toBeNull()
    const invalid = valid(draft)
    invalid.permits = emptyPermits().reverse()
    latest.resolve(invalid)
    expect(await second).toBeNull()
    expect(editState().scopePreview?.signature).toBe('scope')
  })

  it('saves the dirty working copy and only then sends a separate pure confirmation', async () => {
    const original = readyForReview(v2())
    const candidate = { ...original, name: '已改名' }
    let stored = original
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'validate').mockImplementation(async input => {
      if (input.confirm_keys?.length) {
        const confirmed = structuredClone(stored)
        confirmed.mappings[0].review_status = 'confirmed'
        return valid(confirmed, review({ confirmed_keys: [mappingKey] }), [mappingKey])
      }
      return valid(input.working_copy as DraftV2 ?? stored)
    })
    const save = vi.spyOn(api, 'save').mockImplementation(async body => {
      if (body.working_copy?.schema_version === '2.0') {
        stored = { ...body.working_copy, revision: body.expected_revision + 2 }
        return response(stored, review())
      }
      const next = structuredClone(stored)
      next.mappings[0].review_status = 'confirmed'
      return response({ ...next, revision: stored.revision + 1 }, review({ confirmed_keys: [mappingKey] }))
    })
    await editState().open(original.model_id)
    expect((await editState().previewReviewSelection(candidate, [mappingKey], 'dirty'))?.count).toBe(1)
    expect(await editState().confirmSelection(candidate, [mappingKey], 'dirty')).toMatchObject({ saved: true, confirmed: true })
    expect(save).toHaveBeenCalledTimes(2)
    expect(save.mock.calls[0][0]).toEqual({ ...envelope(original), working_copy: candidate })
    expect(save.mock.calls[1][0]).toEqual({ ...envelope(stored), confirm_keys: [mappingKey] })
  })

  it('stops the second write when a lock-time demotion changes eligible keys even at the same count', async () => {
    const original = readyForReview(v2())
    original.edges[0].review_status = 'confirmed'
    const candidate = { ...original, name: '拟稿' }
    const saved = structuredClone(candidate)
    saved.revision++
    saved.edges[0].review_status = 'draft'
    saved.scope.edge_ids = saved.scope.edge_ids.filter(id => id !== edgeKey.id)
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'validate').mockImplementation(async input => {
      if (input.expected_revision === original.revision) return valid(input.working_copy as DraftV2 ?? original, review(), [edgeKey])
      if (!input.confirm_keys?.length) return valid(input.working_copy as DraftV2 ?? saved)
      const next = structuredClone(saved)
      next.edges[0].review_status = 'confirmed'
      return valid(next, review({ confirmed_keys: [edgeKey], rejected_confirm_keys: [mappingKey] }))
    })
    const save = vi.spyOn(api, 'save').mockResolvedValue(response(saved, review({ demoted_keys: [edgeKey] })))
    await editState().open(original.model_id)
    expect((await editState().previewReviewSelection(candidate, [edgeKey, mappingKey], 'swap'))?.plan.P).toEqual([mappingKey])
    const outcome = await editState().confirmSelection(candidate, [edgeKey, mappingKey], 'swap')
    expect(outcome).toMatchObject({ saved: true, confirmed: false, stale: true })
    expect(outcome.plan?.A).toEqual([edgeKey])
    expect(editState().unknownSave).toBe(false)
    expect(save).toHaveBeenCalledTimes(1)
  })

  it('withdraws from a dirty draft with two previews and one PUT, preserving review materials', async () => {
    const original = readyForReview(v2())
    original.mappings[0].review_status = 'confirmed'
    const normal = { ...original, name: '未存改名' }
    const withdrawn = structuredClone(normal)
    withdrawn.mappings[0].review_status = 'draft'
    withdrawn.scope.mapping_ids = withdrawn.scope.mapping_ids.filter(id => id !== mappingKey.id)
    const demoted = review({ demoted_keys: [mappingKey] })
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const validate = vi.spyOn(api, 'validate').mockImplementation(async body => body.withdraw_keys ?
      valid(withdrawn, demoted) : valid(normal))
    const save = vi.spyOn(api, 'save').mockResolvedValue(response({ ...withdrawn, revision: original.revision + 1 }, demoted))
    await editState().open(original.model_id)
    editState().edit('未存改名', work => { work.name = normal.name })
    expect((await editState().previewWithdrawal(mappingKey, 'withdraw'))?.withdrawal.demoted).toEqual([mappingKey])
    expect(validate.mock.calls.map(call => call[0])).toEqual([
      { ...envelope(original), working_copy: normal },
      { ...envelope(original), working_copy: normal, withdraw_keys: [mappingKey] },
    ])
    expect((await editState().applyWithdrawal(mappingKey, 'withdraw')).ok).toBe(true)
    expect(save).toHaveBeenCalledExactlyOnceWith({ ...envelope(original), working_copy: normal, withdraw_keys: [mappingKey] })
    expect(editState().draft?.mappings[0].evidence).toEqual(original.mappings[0].evidence)
    editState().undo()
    expect(editState().draft?.mappings[0].review_status).toBe('draft')
  })
})

describe('result verification and recovery', () => {
  function confirmMocks(original: DraftV2) {
    const confirming = structuredClone(original)
    confirming.mappings[0].review_status = 'confirmed'
    vi.spyOn(api, 'validate').mockImplementation(async body => body.confirm_keys?.length ?
      valid(confirming, review({ confirmed_keys: [mappingKey] }), [mappingKey]) : valid(original))
  }

  it('handles a same-revision zero-success PUT as unwritten and retains its rejection', async () => {
    const original = readyForReview(v2())
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(original))
    confirmMocks(original)
    const zero = review({ rejected_confirm_keys: [mappingKey] })
    const projected = { ...original, name: '投影', baseline_boundary: { ...original.baseline_boundary, source_revision: 8 } }
    vi.spyOn(api, 'save').mockResolvedValue({
      ...response(projected, zero), comparison: comparison(original.device_sha256, original.device_sha256),
    })
    await editState().open(original.model_id)
    await editState().previewReviewSelection(original, [mappingKey], 'zero')
    expect((await editState().confirmSelection(original, [mappingKey], 'zero')).confirmed).toBe(false)
    expect(open).toHaveBeenCalledTimes(1)
    expect(editState().saved).toEqual(original)
    expect(editState().draft).toEqual(original)
    expect(editState().confirmationReceipt?.rejected).toEqual([mappingKey])
  })

  it('reopens the original after zero-success digest drift and preserves the reconciliation gate', async () => {
    const original = readyForReview(v2())
    const projected = { ...original, name: '设备工作投影' }
    const drift = comparison('f'.repeat(64), original.device_sha256)
    const open = vi.spyOn(api, 'open').mockResolvedValueOnce(response(original))
      .mockResolvedValueOnce({ ...response(projected, review()), comparison: drift, needs_reconcile: true })
    confirmMocks(original)
    vi.spyOn(api, 'save').mockResolvedValue({
      ...response(projected, review({ rejected_confirm_keys: [mappingKey] })), comparison: drift, needs_reconcile: false,
    })
    await editState().open(original.model_id)
    await editState().previewReviewSelection(original, [mappingKey], 'drift')
    expect((await editState().confirmSelection(original, [mappingKey], 'drift')).confirmed).toBe(false)
    expect(open).toHaveBeenCalledTimes(2)
    expect(editState().storedProjection).toBe(true)
    expect(editState().needsReconcile).toBe(true)
    expect(editState().reconcileAccepted).toBe(false)
    expect(editState().saved).toBeNull()
    expect(await editState().previewExport()).toBe(false)
  })

  it('treats malformed normalization as unknown confirmation and handles CONFIG_CHANGED separately', async () => {
    const original = readyForReview(v2())
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(original))
    confirmMocks(original)
    const send = vi.spyOn(api, 'save').mockRejectedValueOnce(new ApiError(409, [problemV2('CONFIG_CHANGED')]))
      .mockResolvedValueOnce(response(original, review({
        rejected_confirm_keys: [mappingKey], removed_scope_only_keys: [edgeKey],
      })))
    await editState().open(original.model_id)
    await editState().previewReviewSelection(original, [mappingKey], 'config')
    await editState().confirmSelection(original, [mappingKey], 'config')
    expect(editState().unknownSave).toBe(false)
    expect(editState().conflict?.error.issues[0].code).toBe('CONFIG_CHANGED')
    editState().dismissConflict()
    await editState().previewReviewSelection(original, [mappingKey], 'malformed')
    await editState().confirmSelection(original, [mappingKey], 'malformed')
    expect(send).toHaveBeenCalledTimes(2)
    expect(open).toHaveBeenCalledTimes(1)
    expect(editState().pendingSave).toMatchObject({ step: 'confirm', body: { confirm_keys: [mappingKey] } })
  })

  it.each([
    [404, 'Model directory is unavailable', '', 'missing_directory'],
    [409, 'Draft file is missing', '', 'missing_draft'],
    [422, 'Damaged model', '/nodes', 'invalid_draft'],
    [409, 'Stored device baseline cannot be compared', '/device_index', 'existing_history'],
    [409, 'Unspecified', '', 'unavailable'],
  ] as const)('distinguishes unknown-create readback %s %s', async (status, message, path, check) => {
    const draft = v2()
    const seed = { ...draft, name: 'New', revision: 10, scope: clearScopeV2(draft.scope) }
    const labels = vi.spyOn(api, 'labels').mockResolvedValue({
      api_version: 1, device_sha256: draft.device_sha256, items: [], total: 0, issues: [],
    })
    const create = vi.spyOn(api, 'create').mockRejectedValueOnce(new ApiError(503, []))
      .mockResolvedValueOnce(response(seed))
    vi.spyOn(api, 'open').mockRejectedValue(new ApiError(status, [{
      ...problemV2(status === 422 ? 'FORMAT_INVALID' : 'BASELINE_MISSING'), message, path,
    }]))
    expect(await editState().open(draft.model_id, { name: seed.name, context: seed.scope.context, as_of: seed.scope.as_of })).toBe(false)
    expect(await editState().verifyCreate()).toBe(check)
    expect(create).toHaveBeenCalledTimes(1)
    const allowed = check === 'missing_directory' || check === 'missing_draft'
    expect(await editState().retryCreate()).toBe(allowed)
    expect(labels).toHaveBeenCalledTimes(allowed ? 2 : 1)
    if (allowed) {
      expect(create.mock.calls[0][0].model_id).toBe(create.mock.calls[1][0].model_id)
      expect(editState().revision).toBe(10)
    } else expect(editState().unknownCreate?.name).toBe(seed.name)
  })

  it('recognizes read-only recovery and a 2.0 incomparable backup without a token', async () => {
    const legacy = demo()
    const draft = v2()
    vi.spyOn(api, 'recovery').mockResolvedValueOnce({
      api_version: 1, model_id: legacy.model_id, action: 'rebuild_baseline', read_only: true,
      backup: null, rebuild_preview: null, restore_token: null, issues: [problem('MODEL_READ_ONLY')],
    }).mockResolvedValueOnce({
      api_version: 1, model_id: draft.model_id, action: 'restore_backup', read_only: false,
      backup: response(draft), rebuild_preview: null, restore_token: null, issues: [problemV2('BASELINE_MISSING')],
    })
    const restore = vi.spyOn(api, 'restore')
    expect(await editState().previewRecovery(legacy.model_id)).toBe(true)
    expect(await editState().applyRecovery()).toBe(false)
    expect(await editState().previewRecovery(draft.model_id)).toBe(true)
    expect(editState().recovery?.result.backup?.working_copy).toEqual(draft)
    expect(await editState().applyRecovery()).toBe(false)
    expect(restore).not.toHaveBeenCalled()
  })

  it('displays actual rebuilt boundary and issues when locked history differs from the preview', async () => {
    const draft = v2()
    const blocked = problemV2('BASELINE_MISSING')
    const impact = { ...draft, baseline_boundary: { ...draft.baseline_boundary, verification: 'review_required' as const },
      scope: clearScopeV2(draft.scope) }
    vi.spyOn(api, 'open').mockResolvedValue({ ...response(draft), issues: [blocked] })
    vi.spyOn(api, 'recovery').mockResolvedValue({
      api_version: 1, model_id: draft.model_id, action: 'rebuild_baseline', read_only: false,
      backup: null, rebuild_preview: response(impact), restore_token: 'token', issues: [blocked],
    })
    const after = { ...draft, revision: draft.revision + 1, baseline_boundary: { ...draft.baseline_boundary, source_revision: 2 } }
    vi.spyOn(api, 'restore').mockResolvedValue({ ...response(after, review()), resolved_issues: [blocked],
      issues: [problemV2('REVIEW_REQUIRED')] })
    await editState().open(draft.model_id)
    expect(await editState().previewRecovery(draft.model_id)).toBe(true)
    expect(await editState().applyRecovery()).toBe(true)
    expect(editState().draft).toEqual(after)
    expect(editState().recoveryChanged).toBe(true)
    expect(editState().resolvedIssues).toEqual([blocked])
    expect(editState().issues.map(issue => issue.code)).toEqual(['REVIEW_REQUIRED'])
  })

  it.each([6, null])('reuses the exact upgrade request after loss and verifies current target revision %s', async current => {
    const source = demo()
    const target = { ...v2(source), model_id: 'upgraded', revision: current ?? 1 }
    const binding = {
      source_model_id: source.model_id, source_kind: 'release' as const, source_revision: source.revision,
      target_model_id: target.model_id, request_id: '00000000-0000-4000-8000-000000000001',
      source_sha256: 'a'.repeat(64), differences_sha256: 'b'.repeat(64),
      background_sha256: null, observed_device_sha256: null,
    }
    target.migration = { source_model_id: binding.source_model_id, source_kind: binding.source_kind,
      source_revision: binding.source_revision, source_sha256: binding.source_sha256, request_id: binding.request_id,
      differences: [] }
    const preview: UpgradePreviewResponse = { api_version: 1, binding, preview_sha256: 'c'.repeat(64),
      can_apply: true, differences: [], issues: [] }
    vi.spyOn(api, 'upgradePreview').mockResolvedValue(preview)
    const upgrade = vi.spyOn(api, 'upgrade').mockRejectedValueOnce(new ApiError(0, []))
      .mockResolvedValueOnce({
        api_version: 1, target_model_id: target.model_id, initial_revision: 1, initial_draft_sha256: 'd'.repeat(64),
        current_revision: current, issues: current === null ? [problemV2('TARGET_DRAFT_INVALID')] : [],
      })
    vi.spyOn(api, 'open').mockResolvedValue(response(target))
    expect(await editState().previewUpgrade({
      source_model_id: binding.source_model_id, source_kind: binding.source_kind, source_revision: binding.source_revision,
      target_model_id: binding.target_model_id, request_id: binding.request_id,
    })).toBe(true)
    expect(await editState().applyUpgrade()).toBe(false)
    expect(editState().unknownWrite?.kind).toBe('upgrade')
    expect(await editState().verifyUpgrade()).toBe(true)
    expect(upgrade.mock.calls[0][0]).toEqual({ binding, preview_sha256: preview.preview_sha256 })
    expect(upgrade.mock.calls[1][0]).toEqual(upgrade.mock.calls[0][0])
    expect(editState().upgradeReceipt?.current_revision).toBe(current)
    expect(await editState().openUpgradeTarget()).toBe(current !== null)
    if (current !== null) expect(editState().revision).toBe(current)
    else expect(editState().openFailure).toBe(target.model_id)
  })
})

describe('remaining 2.0 write gates', () => {
  it('discards an invalidated recovery token and only applies a freshly previewed token after an explicit retry', async () => {
    const draft = v2()
    const recovery = (restore_token: string): RecoveryState => ({
      api_version: 1, model_id: draft.model_id, action: 'restore_backup', read_only: false,
      backup: response(draft), rebuild_preview: null, issues: [], restore_token,
    })
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    vi.spyOn(api, 'recovery').mockResolvedValueOnce(recovery('old-token')).mockResolvedValueOnce(recovery('new-token'))
    const restore = vi.spyOn(api, 'restore').mockRejectedValueOnce(new ApiError(409, [{
      ...problemV2('REVISION_CONFLICT'), path: '/restore_token',
    }])).mockResolvedValueOnce(response({ ...draft, revision: draft.revision + 2 }, review()))
    await editState().open(draft.model_id)
    expect(await editState().previewRecovery(draft.model_id)).toBe(true)
    expect(await editState().applyRecovery()).toBe(false)
    expect(editState().recovery).toBeNull()
    expect(await editState().applyRecovery()).toBe(false)
    expect(restore).toHaveBeenCalledTimes(1)
    expect(await editState().previewRecovery(draft.model_id)).toBe(true)
    expect(await editState().applyRecovery()).toBe(true)
    expect(restore.mock.calls.map(([body]) => body.restore_token)).toEqual(['old-token', 'new-token'])
  })

  it('reopens a zero-success response with no comparison and leaves writes gated when the readback fails', async () => {
    const draft = readyForReview(v2())
    const open = vi.spyOn(api, 'open').mockResolvedValueOnce(response(draft))
      .mockRejectedValueOnce(new ApiError(503, [problemV2('IO_FAILED')]))
    const prospective = structuredClone(draft)
    prospective.mappings[0].review_status = 'confirmed'
    vi.spyOn(api, 'validate').mockImplementation(async body => body.confirm_keys ?
      valid(prospective, review({ confirmed_keys: [mappingKey] })) : valid(draft))
    vi.spyOn(api, 'save').mockResolvedValue(response(draft, review({ rejected_confirm_keys: [mappingKey] })))
    await editState().open(draft.model_id)
    await editState().previewReviewSelection(draft, [mappingKey], 'missing-comparison')
    expect((await editState().confirmSelection(draft, [mappingKey], 'missing-comparison')).confirmed).toBe(false)
    expect(open).toHaveBeenCalledTimes(2)
    expect(editState().needsReconcile).toBe(true)
    expect(editState().inputBlocked).toBe(true)
    expect(editState().permits).toBeNull()
    expect(editState().confirmationReceipt?.rejected).toEqual([mappingKey])
    expect(await editState().save()).toBe(false)
  })

  it('applies clean withdrawal through the operation key without a submitted document', async () => {
    const draft = readyForReview(v2())
    draft.mappings[0].review_status = 'confirmed'
    const withdrawn = structuredClone(draft)
    withdrawn.mappings[0].review_status = 'draft'
    withdrawn.scope.mapping_ids = withdrawn.scope.mapping_ids.filter(id => id !== mappingKey.id)
    const rr = review({ demoted_keys: [mappingKey] })
    vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    const check = vi.spyOn(api, 'validate').mockResolvedValue(valid(withdrawn, rr))
    const send = vi.spyOn(api, 'save').mockResolvedValue(response({ ...withdrawn, revision: draft.revision + 1 }, rr))
    await editState().open(draft.model_id)
    expect(await editState().previewWithdrawal(mappingKey, 'clean')).not.toBeNull()
    expect((await editState().applyWithdrawal(mappingKey, 'clean')).ok).toBe(true)
    const request = { ...envelope(draft), withdraw_keys: [mappingKey] }
    expect(check).toHaveBeenCalledExactlyOnceWith(request)
    expect(send).toHaveBeenCalledExactlyOnceWith(request)
  })

  it('keys evidence overrides by the exact catalog version and requires explicit context adoption', () => {
    const draft = v2()
    draft.catalogs = [1, 2].map(version => ({
      review_status: 'draft', owner: null, effective_from: null, context: null, evidence: [],
      catalog_id: 'same', version, kind: 'color', source: null, items: [],
    }))
    const main = { source: 'A', version_or_date: '1', locator: 'A-1' }
    const shared = { owner: '核对人', effective_from: draft.scope.as_of, evidence: main }
    const invalid = buildReviewCandidateV2(draft, [catalogKey(2)], shared, new Map([[objectKeyId(catalogKey(2)), {
      evidenceChoice: { source: '新材料', version_or_date: '', locator: '' },
    }]]))
    expect(invalid.candidate).toBeNull()
    expect(invalid.errors[0].ref).toEqual(catalogKey(2))
    const unadopted = buildReviewCandidateV2(draft, [catalogKey(2)], shared, new Map())
    expect(unadopted.candidate?.catalogs[1].context).toBeNull()
    const adopted = buildReviewCandidateV2(draft, [catalogKey(2)], { ...shared, context: draft.scope.context }, new Map())
    expect(adopted.candidate?.catalogs[1]).toMatchObject({ context: draft.scope.context, evidence: [main] })
    expect(adopted.candidate?.catalogs[0]).toEqual(draft.catalogs[0])
  })
})

describe('B2-B review regressions', () => {
  it('keeps unknown create verification in flight during catalog polling and blocks unrelated recovery', async () => {
    const draft = v2()
    const intent = { name: 'new', context: draft.scope.context, as_of: draft.scope.as_of }
    const read = deferred<DraftResponse>()
    vi.spyOn(api, 'open').mockResolvedValueOnce(response(draft)).mockReturnValueOnce(read.promise)
    vi.spyOn(api, 'labels').mockResolvedValue({ api_version: 1, device_sha256: draft.device_sha256, items: [], total: 0, issues: [] })
    vi.spyOn(api, 'create').mockRejectedValue(new ApiError(503, []))
    const recovery = vi.spyOn(api, 'recovery')
    await editState().open(draft.model_id)
    await editState().open('new', intent)
    const verifying = editState().verifyCreate()
    const generation = editState().generation
    editState().observeDevice('e'.repeat(64), [problem('CONFIG_CHANGED')])
    expect(editState().generation).toBe(generation)
    expect(await editState().previewRecovery(draft.model_id)).toBe(false)
    expect(recovery).not.toHaveBeenCalled()
    read.reject(new ApiError(409, [{ ...problem('BASELINE_MISSING'), message: 'Draft file is missing' }]))
    expect(await verifying).toBe('missing_draft')
    expect(editState().unknownCreate?.model_id).toBe('new')
  })

  it('keeps complete scope when a 2.0 group is removed', () => {
    const draft = v2()
    draft.groups = [{ group_id: 'nested', name: 'Group', parent_group_id: null }]
    draft.scope = { ...clearScopeV2(draft.scope), purpose: 'confirmed', capability_ids: ['c'],
      rule_refs: [{ id: 'rule', version: 2 }], purpose_keys: [{ edge_id: 'e1', purpose: 'production' }] }
    const scope = structuredClone(draft.scope)
    deleteObject(draft, { type: 'group', id: 'nested' })
    expect(draft.groups).toEqual([])
    expect(draft.scope).toEqual(scope)
  })

  it('retains the first save and prevents automatic continuation after cancellation', async () => {
    const original = readyForReview(v2())
    const candidate = { ...original, name: '待保存' }
    const pending = deferred<DraftResponse>()
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const check = vi.spyOn(api, 'validate').mockImplementation(async body => valid(body.working_copy as DraftV2 ?? original))
    const send = vi.spyOn(api, 'save').mockReturnValue(pending.promise)
    await editState().open(original.model_id)
    expect(await editState().previewReviewSelection(candidate, [mappingKey], 'cancel')).not.toBeNull()
    const commit = editState().confirmSelection(candidate, [mappingKey], 'cancel')
    expect(send).toHaveBeenCalledTimes(1)
    editState().cancelPreview('panel')
    pending.resolve(response({ ...candidate, revision: candidate.revision + 1 }, review()))
    expect(await commit).toMatchObject({ saved: true, confirmed: false })
    expect(editState().saved?.name).toBe(candidate.name)
    expect(check).toHaveBeenCalledTimes(2)
    expect(send).toHaveBeenCalledTimes(1)
  })

  it('exits unknown save into reconciliation and preserves pending work on a same-revision device drift', async () => {
    const original = v2()
    const sha = 'b'.repeat(64)
    const changed = { ...original, device_sha256: sha }
    vi.spyOn(api, 'open').mockResolvedValueOnce(response(original)).mockResolvedValueOnce({
      ...response(changed), needs_reconcile: true, comparison: comparison(original.device_sha256, sha),
    })
    vi.spyOn(api, 'validate').mockImplementation(async body => valid(body.working_copy as DraftV2))
    vi.spyOn(api, 'save').mockRejectedValue(new ApiError(503, []))
    const recover = vi.spyOn(api, 'recovery')
    await editState().open(original.model_id)
    editState().edit('local', work => { work.name = 'unsaved' })
    expect(await editState().save()).toBe(false)
    expect(await editState().previewRecovery('other')).toBe(false)
    expect(await editState().previewRecovery(original.model_id)).toBe(false)
    expect(recover).not.toHaveBeenCalled()
    await editState().verifySave()
    editState().resumeAfterCheck()
    expect(editState()).toMatchObject({ unknownSave: false, needsReconcile: true, reconcileAccepted: false,
      digest: sha, recoveryLocal: { name: 'unsaved' } })
  })

  it.each(['still confirmed', 'missing target', 'lost evidence', 'scope retained'])(
    'rejects a contradictory withdrawal receipt when the target is %s', async fault => {
      const draft = readyForReview(v2())
      draft.mappings[0].review_status = 'confirmed'
      const next = structuredClone(draft)
      next.mappings[0].review_status = 'draft'
      next.scope.mapping_ids = []
      const result = structuredClone(next)
      if (fault === 'still confirmed') result.mappings[0].review_status = 'confirmed'
      if (fault === 'missing target') result.mappings = []
      if (fault === 'lost evidence') result.mappings[0].evidence = []
      if (fault === 'scope retained') result.scope.mapping_ids = [mappingKey.id]
      const rr = review({ demoted_keys: [mappingKey] })
      vi.spyOn(api, 'open').mockResolvedValue(response(draft))
      vi.spyOn(api, 'validate').mockResolvedValue(valid(next, rr))
      vi.spyOn(api, 'save').mockResolvedValue(response({ ...result, revision: draft.revision + 1 }, rr))
      await editState().open(draft.model_id)
      await editState().previewWithdrawal(mappingKey, fault)
      expect(await editState().applyWithdrawal(mappingKey, fault)).toMatchObject({ ok: false, unknown: true })
      expect(editState().draft).toEqual(draft)
    },
  )

  it('retains metadata history after a normal demotion without restoring status or scope', () => {
    const before = readyForReview(v2())
    before.mappings[0].review_status = 'confirmed'
    const edited = structuredClone(before)
    edited.mappings[0].owner = 'new owner'
    const after = structuredClone(edited)
    after.mappings[0].review_status = 'draft'
    after.scope.mapping_ids = []
    const action = actionFor('owner', before, edited)
    const { past } = reconcileHistory([action], [], edited, after, [mappingKey])
    expect(past).toEqual([action])
    const undone = replay(after, past[0], 'before')
    expect(undone.mappings[0]).toMatchObject({ owner: before.mappings[0].owner, review_status: 'draft' })
    expect(undone.scope.mapping_ids).toEqual([])
  })

  it('invalidates the previous upgrade preview even when the replacement input is invalid', async () => {
    const source = demo()
    const input = { source_kind: 'release' as const, source_model_id: source.model_id, source_revision: source.revision,
      target_model_id: 'new', request_id: '00000000-0000-4000-8000-000000000001' }
    vi.spyOn(api, 'upgradePreview').mockResolvedValue({ api_version: 1, can_apply: true, preview_sha256: 'a'.repeat(64),
      binding: { ...input, source_sha256: 'b'.repeat(64), differences_sha256: 'c'.repeat(64),
        observed_device_sha256: null, background_sha256: null }, issues: [], differences: [] })
    const apply = vi.spyOn(api, 'upgrade')
    expect(await editState().previewUpgrade(input)).toBe(true)
    expect(await editState().previewUpgrade({ ...input, target_model_id: '' })).toBe(false)
    expect(await editState().applyUpgrade()).toBe(false)
    expect(apply).not.toHaveBeenCalled()
  })

  it('accepts layout dictionary identities while checking real nested revisions and versions', () => {
    const position = { x: 1, y: 2 }
    const bad = Number.MAX_SAFE_INTEGER + 1
    expect(identityIssues({ working_copy: { layout: { nodes: { version: position, device_revision: position },
      groups: { source_revision: { ...position, width: 30, height: 30, collapsed: false } } },
      baseline_boundary: { source_revision: bad }, scope: { rule_refs: [{ id: 'rule', version: bad }] } } })
      .map(issue => issue.path)).toEqual(['/working_copy/baseline_boundary/source_revision', '/working_copy/scope/rule_refs/0/version'])
  })
})

describe('B2-B second review regressions', () => {
  it('blocks opening the upgrade target during any pending outcome and serializes target reads', async () => {
    const target = v2()
    const binding = { source_model_id: 'legacy', source_kind: 'draft' as const, source_revision: 1,
      target_model_id: target.model_id, request_id: '00000000-0000-4000-8000-000000000001',
      source_sha256: 'a'.repeat(64), differences_sha256: 'b'.repeat(64),
      observed_device_sha256: target.device_sha256, background_sha256: null }
    target.migration = { ...binding, differences: [] }
    useSession.setState({ upgradeBinding: binding, upgradeReceipt: { api_version: 1, target_model_id: target.model_id,
      initial_revision: 1, initial_draft_sha256: 'c'.repeat(64), current_revision: target.revision, issues: [] } })
    const read = deferred<DraftResponse>()
    const open = vi.spyOn(api, 'open').mockReturnValue(read.promise)
    useSession.setState({ unknownSave: true })
    expect(await editState().openUpgradeTarget()).toBe(false)
    const intent = { model_id: 'new', name: 'New', context: 'test', as_of: '2026-12-27',
      expected_device_sha256: target.device_sha256 }
    useSession.setState({ unknownSave: false, unknownCreate: intent })
    expect(await editState().openUpgradeTarget()).toBe(false)
    expect(editState().unknownCreate).toBe(intent)
    useSession.setState({ unknownCreate: null, unknownWrite: { kind: 'recovery', modelId: 'old', restoreToken: 'token' } })
    expect(await editState().openUpgradeTarget()).toBe(false)
    expect(open).not.toHaveBeenCalled()
    useSession.setState({ unknownWrite: null })
    const opening = editState().openUpgradeTarget()
    expect(editState().busy).toBe('opening')
    expect(await editState().openUpgradeTarget()).toBe(false)
    expect(await editState().open('other')).toBe(false)
    expect(open).toHaveBeenCalledExactlyOnceWith(target.model_id)
    read.resolve(response(target))
    expect(await opening).toBe(true)
    expect(editState().busy).toBeNull()
  })

  it('keeps a second unknown-create intent when the first target had a readable draft', async () => {
    const first = { ...v2(), model_id: 'first' }
    const second = 'second'
    const fields = { name: 'new', context: 'factory', as_of: '2026-12-27' }
    vi.spyOn(api, 'labels').mockResolvedValue({ api_version: 1, device_sha256: first.device_sha256,
      items: [], total: 0, issues: [] })
    vi.spyOn(api, 'create').mockRejectedValue(new ApiError(503, []))
    vi.spyOn(api, 'open').mockResolvedValueOnce(response(first)).mockRejectedValueOnce(new ApiError(409, [{
      ...problem('BASELINE_MISSING'), path: '/device_index',
    }]))
    await editState().open(first.model_id, fields)
    expect(await editState().verifyCreate()).toBe('existing_history')
    expect(editState().checkedRecovery?.working_copy.model_id).toBe(first.model_id)
    editState().abandonCreate()
    expect(editState().checkedRecovery).toBeNull()
    await editState().open(second, fields)
    expect(await editState().verifyCreate()).toBe('existing_history')
    expect(editState().checkedRecovery).toBeNull()
    useSession.setState({ checkedRecovery: response(first) })
    expect(editState().adoptCheckedRecovery()).toBe(false)
    expect(editState().unknownCreate?.model_id).toBe(second)
  })

  it('drops expired scope deltas without truncating independent metadata undo and redo', () => {
    const before = readyForReview(v2())
    before.mappings[0].review_status = 'confirmed'
    before.scope.mapping_ids = [mappingKey.id]
    const edited = structuredClone(before)
    edited.mappings[0].owner = 'new owner'
    const scoped = structuredClone(edited)
    scoped.scope.mapping_ids.push('unrelated')
    const after = structuredClone(scoped)
    after.mappings[0].review_status = 'draft'
    after.scope.mapping_ids = ['unrelated']
    const metadata = actionFor('metadata', before, edited)
    const scope = actionFor('scope', edited, scoped)
    const { past, future } = reconcileHistory([metadata, scope], [metadata, scope], scoped, after, [mappingKey])
    expect(past).toEqual([metadata])
    expect(future).toEqual([metadata])
    const undone = replay(after, past[0], 'before')
    expect(undone.mappings[0]).toMatchObject({ owner: before.mappings[0].owner, review_status: 'draft' })
    expect(undone.scope.mapping_ids).toEqual(['unrelated'])
    expect(replay(undone, future[0], 'after')).toEqual(after)
  })
})
