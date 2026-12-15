import { afterEach, describe, expect, it, vi } from 'vitest'
import demoJSON from '../../../tests/fixtures/topology/demo_draft.json'
import topcoatJSON from '../../../tests/fixtures/topology/topcoat_draft.json'
import { api, ApiError } from './api'
import type { DraftResponse, Permission, Validation } from './api'
import type { ExportPreview, RecoveryState, ReleaseState } from './contracts.generated'
import releaseJSON from '../../../tests/fixtures/topology/demo_release.json'
import { applyBinding, bindingConflicts, mappingKeys } from './binding'
import { addEdge, deleteObject, existingGroup, moveItem, positions, project, reparent, resizeGroup } from './graph'
import { actionFor, dirty, replay } from './history'
import { keyId } from './model'
import type { Draft, Issue } from './model'
import { isDirty, useSession } from './session'

const demo = () => structuredClone(demoJSON) as Draft
const topcoat = () => structuredClone(topcoatJSON) as Draft
const editState = () => useSession.getState()
const response = (working_copy: Draft): DraftResponse => ({
  api_version: 1, working_copy, device_sha256: working_copy.device_sha256,
  revision: working_copy.revision, comparison: null, issues: [], needs_reconcile: false, resolved_issues: [],
})
const permission: Permission = { state: 'valid', node_ids: ['b', 't'], edge_ids: ['e1'], exclusions: [] }
const valid = (draft: Draft): Validation => ({
  api_version: 1, model_id: draft.model_id, revision: draft.revision, device_sha256: draft.device_sha256,
  validated_draft: draft, checklist: { issues: [], unassigned_keys: [], excluded: [] },
  can_save: true, mapping_summary: null, permission,
})
const projection = (draft: Draft, permission?: Permission) =>
  project(draft, { localGroup: null, expanded: new Set(), permission })
const problem = (code: string): Issue => ({
  severity: 'error', code, object_type: 'model', object_id: null, message: code, path: '', suggestion: '',
})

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
  it('keeps ordinary saved edits undoable using the new revision and excludes systems fields from replay', async () => {
    const original = demo()
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'save').mockImplementation(async input => {
      const canonical = structuredClone(input.working_copy)
      canonical.revision += 1
      canonical.updated_at = '2026-12-12T09:01:00+08:00'
      canonical.edges[0].review_status = 'draft'
      return response(canonical)
    })
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = 'edited' })
    editState().edit('change direction', draft => { draft.edges[0].from_id = 't' })
    expect(editState().past.length).toBe(2)
    expect(await editState().save()).toBe(true)
    expect(isDirty(editState())).toBe(false)
    editState().undo()
    expect(editState().draft).toMatchObject({ revision: 5, updated_at: '2026-12-12T09:01:00+08:00' })
    expect(editState().draft?.edges[0]).toMatchObject({ from_id: 'b', review_status: 'draft' })
    expect(isDirty(editState())).toBe(true)
    editState().undo()
    expect(editState().draft?.name).toBe(original.name)
    editState().edit('new branch', draft => { draft.name = 'other' })
    expect(editState().future).toEqual([])
    await editState().open(original.model_id)
    expect(editState().past).toEqual([])
  })

  it('discards late permission and uploads after reopening A → B → A', async () => {
    const original = demo()
    const other = topcoat()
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
    const original = demo()
    const currentDigest = 'e'.repeat(64)
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const validate = vi.spyOn(api, 'validate').mockImplementation(async input => {
      const work = { ...input.working_copy, device_sha256: currentDigest }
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
    expect(editState().draft?.name).toBe('retained')
    expect(editState().draft?.revision).toBe(original.revision)
    expect(editState().needsReconcile).toBe(true)
    expect(editState().validation?.device_sha256).toBe(currentDigest)
  })

  it('checks saved state after a lost response before allowing another save', async () => {
    const original = demo()
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(original))
    const save = vi.spyOn(api, 'save').mockRejectedValue(new ApiError(0, []))
    await editState().open(original.model_id)
    editState().edit('rename', draft => { draft.name = 'local' })
    expect(await editState().save()).toBe(false)
    expect(open).toHaveBeenCalledTimes(2)
    expect(editState().unknownSave).toBe(true)
    expect(await editState().save()).toBe(false)
    expect(save).toHaveBeenCalledTimes(1)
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
    const original = demo()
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
    const original = demo()
    const competing = 'a'.repeat(64)
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'validate').mockRejectedValueOnce(new ApiError(409, [problem('CONFIG_CHANGED')], {
      current_device_sha256: competing, working_copy: { ...original, device_sha256: competing },
    })).mockResolvedValueOnce(valid(original))
    vi.spyOn(api, 'save').mockImplementation(async input => response({ ...input.working_copy, revision: original.revision + 1 }))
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
    const original = demo()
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

  it('retains failed confirmation reasons at the actual saved revision after preview succeeds', async () => {
    const original = demo()
    original.mappings[0].review_status = 'draft'
    const later = { ...original, revision: original.revision + 1 }
    const issue = { ...problem('REVIEW_REQUIRED'), object_type: 'mapping', object_id: 'm',
      path: '/mappings/0/evidence', message: 'Evidence is required' }
    vi.spyOn(api, 'open').mockResolvedValue(response(original))
    vi.spyOn(api, 'save').mockResolvedValue({ ...response(later), issues: [issue] })
    vi.spyOn(api, 'validate').mockResolvedValue(valid(later))
    await editState().open(original.model_id)
    expect(await editState().save({ mapping: ['m'] })).toBe(true)
    expect(editState().revision).toBe(later.revision)
    expect(await editState().validate()).toBe(true)
    expect(editState().issues).toEqual([])
    expect(editState().confirmationReceipt).toEqual({
      revision: later.revision, failed: [{ type: 'mapping', id: 'm', issues: [issue] }],
    })
  })
})

describe('version workflows', () => {
  const preview = (draft: Draft): ExportPreview => ({
    api_version: 1, model_id: draft.model_id, revision: draft.revision, scope: draft.scope,
    device_sha256: draft.device_sha256, checklist: { issues: [], excluded: [], unassigned_keys: [] },
    permission, can_publish: true,
  })
  const recovery = (draft: Draft): RecoveryState => ({
    api_version: 1, model_id: draft.model_id, action: 'restore_backup',
    backup: response(draft), rebuild_preview: null, issues: [], restore_token: 'opaque',
  })

  it('cancels pending recovery and rejects preflight after a local edit', async () => {
    const draft = demo()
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
    expect(editState().workflowError?.issues[0].code).toBe('REVISION_CONFLICT')
    expect(publish).not.toHaveBeenCalled()
  })

  it('excludes competing writes during recovery and opens the committed result in a new session', async () => {
    const draft = demo()
    const open = vi.spyOn(api, 'open').mockResolvedValue(response(draft))
    vi.spyOn(api, 'recovery').mockResolvedValue(recovery(draft))
    const applied = deferred<DraftResponse>()
    const send = vi.spyOn(api, 'restore').mockReturnValue(applied.promise)
    await editState().open(draft.model_id)
    editState().edit('rename', work => { work.name = 'local edit' })
    const prior = editState().token
    await editState().previewRecovery(draft.model_id)
    const applying = editState().applyRecovery()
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
    expect(editState().inputBlocked).toBe(false)
    expect(editState().resolvedIssues.map(issue => issue.code)).toEqual(['BASELINE_MISSING'])
  })

  it('rejects late frozen data for a cancelled model and checks the original release after a lost write', async () => {
    const draft = demo()
    const frozen = { api_version: 1, release_view: releaseJSON, permission } as ReleaseState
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
    const frozen = { api_version: 1, release_view: releaseJSON, permission } as ReleaseState
    const first = { model_id: frozen.release_view.model_id, revision: frozen.release_view.revision }
    const second = { ...first, revision: first.revision + 1 }
    const later = { ...frozen, release_view: { ...frozen.release_view, revision: second.revision } }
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
    const draft = demo()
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
