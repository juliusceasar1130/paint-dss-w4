import { create } from 'zustand'
import { api, ApiError } from './api'
import type { Comparison, Conflict, CreateRequest, DraftResponse, EditRequest, Validation } from './api'
import type { ExportPreview, ExportReceipt, ExportRequest, RecoveryState, ReleaseState } from './contracts.generated'
import { actionFor, dirty, reconcileHistory, replay } from './history'
import type { Action } from './history'
import { reviewed } from './model'
import type { Confirm, Draft, Issue, ReviewKind } from './model'

type Channel = 'open' | 'validate' | 'save' | 'upload' | 'verify' | 'recovery' | 'restore' |
  'preview' | 'publish' | 'release' | 'download'
type Ticket = {
  token: number
  serial: number
  channel: Channel
  modelId: string | null
  revision: number | null
  digest: string | null
  generation: number
}
type PendingConflict = { error: ApiError; generation: number }
export type CreateFields = Omit<CreateRequest, 'model_id' | 'expected_device_sha256'>
type ConfirmationReceipt = { revision: number; failed: { type: ReviewKind; id: string; issues: Issue[] }[] }
type Read<T> = { request: Ticket; result: T }
type UnknownWrite = { kind: 'recovery'; modelId: string } | { kind: 'publish'; body: ExportRequest }
type Version = { model_id: string; revision: number }
export type CommitResult =
  | { ok: true; result: DraftResponse }
  | { ok: false; unknown: boolean; stale?: boolean; error?: ApiError }
export type SaveStep = 'save' | 'confirm' | 'withdraw'
type State = {
  token: number
  generation: number
  draft: Draft | null
  saved: Draft | null
  revision: number | null
  digest: string | null
  needsReconcile: boolean
  reconcileAccepted: boolean
  inputBlocked: boolean
  busy: 'preparing' | 'opening' | 'saving' | 'restoring' | 'publishing' | null
  validation: Validation | null
  validating: boolean
  issues: Issue[]
  confirmationReceipt: ConfirmationReceipt | null
  comparison: Comparison | null
  conflict: PendingConflict | null
  unknownSave: boolean
  unknownSaveStep: SaveStep | null
  checkedSave: DraftResponse | null
  openFailure: string | null
  resolvedIssues: Issue[]
  recovery: Read<RecoveryState> | null
  exportPreview: Read<ExportPreview> | null
  published: ExportReceipt | null
  release: Read<ReleaseState> | null
  unknownWrite: UnknownWrite | null
  checkedRecovery: DraftResponse | null
  notice: string
  past: Action[]
  future: Action[]
  observedDevice: string | null | undefined
  edit: (label: string, update: (draft: Draft) => void, history?: boolean) => void
  undo: () => void
  redo: () => void
  open: (id: string, create?: CreateFields) => Promise<boolean>
  cancelPreparation: () => void
  validate: () => Promise<boolean>
  save: (confirm?: Confirm) => Promise<boolean>
  commitWorkingCopy: (
    label: string,
    workingCopy: Draft,
    options?: { confirm?: Confirm; history?: boolean; step?: SaveStep },
  ) => Promise<CommitResult>
  acceptConflict: () => Promise<void>
  acceptReconcile: () => Promise<void>
  dismissConflict: () => void
  verifySave: () => Promise<void>
  resumeAfterCheck: () => void
  previewRecovery: (id: string) => Promise<boolean>
  applyRecovery: () => Promise<boolean>
  previewExport: () => Promise<boolean>
  publish: () => Promise<boolean>
  readRelease: (version: Version) => Promise<boolean>
  downloadRelease: () => Promise<{ name: string; blob: Blob } | null>
  cancelWorkflow: () => void
  verifyWrite: () => Promise<'release' | 'recovery' | 'draft' | 'retry' | null>
  adoptCheckedRecovery: () => boolean
  workflowError: ApiError | null
  workflowLoading: boolean
  downloadNotice: string
  upload: (file: File) => Promise<void>
  observeDevice: (digest: string | null, issues?: Issue[]) => void
  observeDeviceFailure: (error: ApiError) => void
  setNotice: (notice: string) => void
}

export const isDirty = (state: Pick<State, 'draft' | 'saved'>) => dirty(state.draft, state.saved)
export const canEdit = (state: Pick<State, 'draft' | 'digest' | 'busy' | 'inputBlocked' | 'unknownSave' | 'unknownWrite'>) =>
  Boolean(state.draft && state.digest && !state.busy && !state.inputBlocked && !state.unknownSave && !state.unknownWrite)
const baselineMissing = (issues: Issue[]) => issues.some(issue => issue.code === 'BASELINE_MISSING')
const revisionConflict = (error: ApiError) => error.issues.some(issue => issue.code === 'REVISION_CONFLICT')
const configConflict = (error: ApiError) => error.issues.some(issue => issue.code === 'CONFIG_CHANGED')
function deviceDigest(conflict: Conflict | undefined) {
  return conflict?.current_device_sha256 ?? conflict?.comparison?.current_sha256
}
const failure = (err: unknown) => err instanceof ApiError ? err : new ApiError(0, [])
const unknownResult = (error: ApiError) => error.status === 0 || error.status === 502
const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
const records = (value: unknown) => Array.isArray(value) && value.every(isRecord)
const strings = (value: unknown) => Array.isArray(value) && value.every(row => typeof row === 'string')
const sha256 = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const validScope = (scope: unknown) => isRecord(scope) &&
  (scope.purpose === 'candidate' || scope.purpose === 'confirmed') &&
  typeof scope.context === 'string' && typeof scope.as_of === 'string' &&
  strings(scope.node_ids) && strings(scope.edge_ids) && strings(scope.mapping_ids)
const validChecklist = (list: unknown) => isRecord(list) &&
  records(list.issues) && records(list.excluded) && records(list.unassigned_keys)
const validPermission = (permission: unknown) => isRecord(permission) &&
  strings(permission.node_ids) && strings(permission.edge_ids) && records(permission.exclusions)

function validGraph(draft: Draft | ReleaseState['release_view'] | undefined, id: string) {
  return draft?.model_id === id && draft.schema_version === '1.0' &&
    typeof draft.name === 'string' && sha256(draft.device_sha256) &&
    records(draft.nodes) && draft.nodes.every(row => records(row.evidence)) &&
    records(draft.edges) && draft.edges.every(row => records(row.evidence)) &&
    records(draft.groups) && records(draft.device_index) && records(draft.excluded_keys) &&
    records(draft.mappings) && draft.mappings.every(row => records(row.evidence) && records(row.selected_keys)) &&
    validScope(draft.scope) && isRecord(draft.baseline) &&
    strings(draft.baseline.pre_start_ids) && strings(draft.baseline.spray_ids) &&
    strings(draft.baseline.stopped_spray_ids) && strings(draft.baseline.conditional_edge_ids) &&
    isRecord(draft.layout) && isRecord(draft.layout.nodes) && isRecord(draft.layout.groups) &&
    isRecord(draft.layout.viewport) && (draft.layout.background === null || isRecord(draft.layout.background))
}

function validDraftReceipt(result: DraftResponse, id: string) {
  if (!validGraph(result?.working_copy, id) || result.working_copy.document_type !== 'draft' ||
      !Number.isSafeInteger(result.revision) || result.revision < 1 || result.working_copy.revision !== result.revision ||
      typeof result.needs_reconcile !== 'boolean' || !records(result.issues) || !records(result.resolved_issues) ||
      (result.device_sha256 !== null && !sha256(result.device_sha256))) return false
  const comparison = result.comparison
  return comparison === null || (isRecord(comparison) && records(comparison.device_changes) &&
    comparison.device_changes.every(row => isRecord(row.key) && isRecord(row.before) && isRecord(row.after)) &&
    isRecord(comparison.affected_ids) && Object.values(comparison.affected_ids).every(strings) &&
    records(comparison.affected_exclusions) && records(comparison.object_changes) && records(comparison.issues))
}

const validReleaseReceipt = (result: ReleaseState, version: Version) =>
  validGraph(result?.release_view, version.model_id) && result.release_view.document_type === 'release' &&
  result.release_view.revision === version.revision && validChecklist(result.release_view.checklist) &&
  result.release_view.mappings.every(row => records(row.resolved_keys)) && validPermission(result.permission)

const recoverableDraftFailure = (error: ApiError) =>
  error.status === 404 ||
  (error.status === 422 && !error.issues.some(issue => ['VERSION_UNSUPPORTED', 'PATH_INVALID'].includes(issue.code))) ||
  (error.status === 409 && error.issues.length > 0 &&
    error.issues.every(issue => issue.code === 'BASELINE_MISSING' && issue.path === ''))

function confirmationResult(confirm: Confirm, result: DraftResponse): ConfirmationReceipt {
  const failed = (['mapping', 'node', 'edge'] as const).flatMap(type =>
    (confirm[type] ?? []).filter(id => reviewed(result.working_copy, type, id)?.review_status !== 'confirmed')
      .map(id => ({ type, id, issues: result.issues.filter(issue => issue.object_type === type && issue.object_id === id) })))
  return { revision: result.revision, failed }
}

export const useSession = create<State>((set, get) => {
  let serial = 0
  const latest = new Map<Channel, number>()
  let pendingValidate: { key: string; serial: number; promise: Promise<boolean> } | null = null

  function ticket(channel: Channel): Ticket {
    const state = get()
    latest.set(channel, ++serial)
    return {
      channel, serial, token: state.token, modelId: state.draft?.model_id ?? null,
      revision: state.revision, digest: state.digest, generation: state.generation,
    }
  }

  function latestInSession(request: Ticket) {
    return latest.get(request.channel) === request.serial && get().token === request.token
  }

  function current(request: Ticket) {
    const s = get()
    return latestInSession(request) &&
      (s.draft?.model_id ?? null) === request.modelId && s.revision === request.revision &&
      s.digest === request.digest && s.generation === request.generation
  }

  function currentRead(request: Ticket) {
    if (current(request)) return true
    if (latest.get(request.channel) === request.serial && get().token === request.token) {
      rejectStalePreview()
    }
    return false
  }

  function payload(): EditRequest | null {
    const { draft, revision, digest } = get()
    return draft && revision !== null && digest ? {
      model_id: draft.model_id, working_copy: draft, expected_revision: revision,
      expected_device_sha256: digest,
    } : null
  }

  function exportRequest(): ExportRequest | null {
    const { draft, revision, digest } = get()
    return draft && revision !== null && digest ?
      { model_id: draft.model_id, expected_revision: revision, expected_device_sha256: digest } : null
  }

  function establish(result: DraftResponse, notice = '') {
    set(state => ({
      token: state.token + 1, generation: 0, draft: result.working_copy, saved: result.working_copy,
      revision: result.revision, digest: result.device_sha256, needsReconcile: result.needs_reconcile, reconcileAccepted: false,
      issues: result.issues, comparison: result.comparison, inputBlocked: baselineMissing(result.issues),
      observedDevice: result.device_sha256, resolvedIssues: result.resolved_issues ?? [],
      busy: null, conflict: null, past: [], future: [], validation: null, validating: false, notice,
      confirmationReceipt: null, unknownSave: false, unknownSaveStep: null, checkedSave: null, openFailure: null,
      recovery: null, exportPreview: null, release: null, published: null, unknownWrite: null, checkedRecovery: null,
      workflowError: null, workflowLoading: false, downloadNotice: '',
    }))
  }

  function rejectStalePreview() {
    set({ recovery: null, exportPreview: null, workflowLoading: false, workflowError: new ApiError(409, [{
      severity: 'error', code: 'REVISION_CONFLICT', object_type: 'model', object_id: null,
      path: '', suggestion: '', message: '当前工作状态已变化，请重新预览。',
    }]) })
  }

  function handleFailure(error: ApiError) {
    const state = get()
    set({
      generation: state.generation + 1, validating: false, validation: null,
      issues: error.issues, notice: error.message,
      conflict: error.status === 409 ? { error, generation: state.generation + 1 } : null,
      inputBlocked: baselineMissing(error.issues) || error.status === 503,
      observedDevice: error.status === 503 ? null : deviceDigest(error.conflict) ?? state.observedDevice,
    })
  }

  function transition(step: 'undo' | 'redo') {
    const state = get()
    if (!state.draft || !canEdit(state)) return
    const stack = step === 'undo' ? state.past : state.future
    const action = stack.at(-1)
    if (!action) return
    set({
      draft: replay(state.draft, action, step === 'undo' ? 'before' : 'after'),
      past: step === 'undo' ? stack.slice(0, -1) : [...state.past, action],
      future: step === 'redo' ? stack.slice(0, -1) : [...state.future, action],
      generation: state.generation + 1, validation: null, validating: false, notice: '',
    })
  }

  return {
    token: 0, generation: 0, draft: null, saved: null, revision: null, digest: null, needsReconcile: false, reconcileAccepted: false,
    inputBlocked: false, busy: null, validating: false, validation: null, issues: [], comparison: null, conflict: null,
    confirmationReceipt: null, observedDevice: undefined,
    unknownSave: false, unknownSaveStep: null, checkedSave: null, notice: '', past: [], future: [],
    openFailure: null, resolvedIssues: [], recovery: null, exportPreview: null, release: null, published: null,
    unknownWrite: null, checkedRecovery: null, workflowError: null, workflowLoading: false, downloadNotice: '',
    setNotice: notice => set({ notice }),
    edit(label, update, history = true) {
      const state = get()
      if (!state.draft || !canEdit(state)) return
      const draft = structuredClone(state.draft)
      update(draft)
      if (!dirty(draft, state.draft)) return
      const action = actionFor(label, state.draft, draft)
      set({
        draft, generation: state.generation + 1, validating: false, validation: null, notice: '',
        past: history && action.changes.length ? [...state.past, action] : state.past,
        future: [],
      })
    },
    undo: () => transition('undo'),
    redo: () => transition('redo'),
    async open(id, fields) {
      if ((get().busy && get().busy !== 'opening') || get().unknownWrite) return false
      let create: CreateRequest | undefined
      if (fields) {
        const previous = get()
        set({ busy: 'preparing', generation: previous.generation + 1, validation: null, validating: false })
        const preparation = ticket('open')
        try {
          const devices = await api.labels()
          if (!current(preparation)) return false
          create = { ...fields, model_id: id, expected_device_sha256: devices.device_sha256 }
        } catch (err) {
          if (current(preparation)) set({ busy: null, notice: failure(err).message })
          return false
        }
      }
      const previous = get()
      set({
        token: previous.token + 1, generation: 0, busy: 'opening', validation: null, validating: false,
        conflict: null, notice: '', openFailure: null, recovery: null, exportPreview: null, release: null,
        workflowError: null, workflowLoading: false, downloadNotice: '',
      })
      const request = ticket('open')
      try {
        const result = await (create ? api.create(create) : api.open(id))
        if (!current(request)) return false
        if (!validDraftReceipt(result, id)) throw new ApiError(502, [])
        establish(result)
        return true
      } catch (err) {
        if (current(request)) {
          set({ busy: null })
          const error = failure(err)
          if (create) set({ notice: error.message, issues: error.issues })
          else {
            handleFailure(error)
            set({ openFailure: id })
          }
        }
        return false
      }
    },
    cancelPreparation() {
      if (get().busy !== 'preparing') return
      latest.delete('open')
      set({ busy: null })
    },
    async validate() {
      const body = payload()
      const state = get()
      if (!body || !state.digest || state.busy || state.unknownSave || state.unknownWrite) return false
      const key = `${state.token}:${body.model_id}:${state.revision}:${state.digest}:${state.generation}`
      if (pendingValidate && pendingValidate.key === key && state.validating) return pendingValidate.promise
      const request = ticket('validate')
      set({ validating: true, validation: null })
      const promise = (async () => {
        try {
          const result = await api.validate(body)
          if (!current(request)) return false
          if (result.model_id !== request.modelId || result.revision !== request.revision ||
              result.device_sha256 !== request.digest) {
            handleFailure(new ApiError(503, []))
            return false
          }
          set({
            validation: result, validating: false, issues: result.checklist.issues,
            inputBlocked: baselineMissing(result.checklist.issues),
            observedDevice: result.device_sha256, conflict: null,
            ...(get().conflict ? { notice: '' } : {}),
          })
          return true
        } catch (err) {
          if (current(request)) handleFailure(failure(err))
          return false
        } finally {
          if (pendingValidate?.serial === request.serial) pendingValidate = null
        }
      })()
      pendingValidate = { key, serial: request.serial, promise }
      return promise
    },
    async save(confirm) {
      const state = get()
      if (!state.draft) return false
      const result = await get().commitWorkingCopy('', state.draft, {
        confirm, history: false, step: confirm ? 'confirm' : 'save',
      })
      return result.ok
    },
    async commitWorkingCopy(label, workingCopy, options = {}) {
      const state = get()
      const { confirm, history = true, step = confirm ? 'confirm' : 'save' } = options
      if (!state.draft || state.revision === null || !state.digest || !canEdit(state) || state.conflict ||
          (state.needsReconcile && !state.reconcileAccepted) ||
          (confirm && (isDirty(state) || state.needsReconcile || dirty(workingCopy, state.saved)))) {
        return { ok: false, unknown: false }
      }
      const body: EditRequest = {
        model_id: state.draft.model_id,
        working_copy: workingCopy,
        expected_revision: state.revision,
        expected_device_sha256: state.digest,
      }
      const draftBefore = state.draft
      set({
        busy: 'saving', generation: state.generation + 1, validation: null, validating: false,
        checkedSave: null, notice: '',
      })
      const request = ticket('save')
      try {
        const result = await api.save(body, confirm)
        if (!current(request)) return { ok: false, unknown: false, stale: true }
        if (!validDraftReceipt(result, body.model_id) || result.revision <= body.expected_revision ||
            result.device_sha256 !== request.digest) {
          throw new ApiError(0, [])
        }
        const editAction = history && label ? actionFor(label, draftBefore, body.working_copy) : null
        const nextPast = editAction && editAction.changes.length ? [...state.past, editAction] : state.past
        const nextFuture = editAction && editAction.changes.length ? [] : state.future
        const stacks = reconcileHistory(nextPast, nextFuture, body.working_copy, result.working_copy)
        const historyChanged = stacks.past.length !== nextPast.length || stacks.future.length !== nextFuture.length
        const receipt = confirm ? confirmationResult(confirm, result) : state.confirmationReceipt
        const failed = confirm ? receipt?.failed.length : 0
        set({
          ...stacks, draft: result.working_copy, saved: result.working_copy, revision: result.revision,
          digest: result.device_sha256, needsReconcile: result.needs_reconcile, reconcileAccepted: false, issues: result.issues,
          comparison: result.comparison,
          confirmationReceipt: receipt, observedDevice: result.device_sha256,
          busy: null, unknownSaveStep: null, generation: request.generation + 1, inputBlocked: baselineMissing(result.issues),
          notice: `${step === 'withdraw' ? '已撤回并保存' : '已保存'}修订 ${result.revision}${failed ? `，${failed} 个对象未通过确认` : ''}${historyChanged ? '。已更新受重审影响的撤销记录' : ''}`,
        })
        return { ok: true, result }
      } catch (err) {
        if (current(request)) {
          const error = failure(err)
          handleFailure(error)
          const isUnknown = unknownResult(error)
          const stepNotice = step === 'confirm'
            ? '确认结果待核，请先查询已存状态。'
            : step === 'withdraw'
              ? '撤回结果待核，请先查询已存状态。'
              : '保存结果待核，请先查询已存状态。'
          set({
            busy: null,
            unknownSave: isUnknown,
            unknownSaveStep: isUnknown ? step : null,
            ...(isUnknown ? { notice: stepNotice } : {}),
          })
          if (get().unknownSave) void get().verifySave()
          return { ok: false, unknown: isUnknown, error }
        }
        return { ok: false, unknown: false, stale: true }
      }
    },
    async acceptConflict() {
      const before = get()
      if (!before.conflict || revisionConflict(before.conflict.error)) return
      const previewDigest = deviceDigest(before.conflict.error.conflict)
      await before.validate()
      const state = get()
      const conflict = state.conflict
      if (!conflict || !state.draft || revisionConflict(conflict.error) || state.token !== before.token ||
          before.conflict.generation !== before.generation || conflict.generation !== state.generation ||
          deviceDigest(conflict.error.conflict) !== previewDigest) return
      const update = conflict.error.conflict
      const draft = update?.working_copy
      const digest = deviceDigest(update)
      if (!draft || !digest || draft.model_id !== state.draft.model_id || draft.revision !== state.revision) return
      const stacks = reconcileHistory(state.past, state.future, state.draft, draft, update?.comparison?.affected_ids)
      const historyChanged = stacks.past.length !== state.past.length || stacks.future.length !== state.future.length
      set({
        ...stacks, draft, digest, needsReconcile: true, reconcileAccepted: true, conflict: null, inputBlocked: false, observedDevice: digest,
        comparison: update?.comparison ?? null,
        generation: state.generation + 1, validating: false, validation: null,
        issues: update?.comparison?.issues ?? state.issues,
        notice: `已接纳待核副本，请保存新修订${historyChanged ? '。已更新受重审影响的撤销记录' : ''}`,
      })
      await get().validate()
    },
    async acceptReconcile() {
      const state = get()
      if (!state.needsReconcile || state.conflict || !canEdit(state)) return
      const checked = await get().validate()
      if (checked && get().token === state.token && get().generation === state.generation) {
        set({ reconcileAccepted: true, notice: '已接纳待核副本，请保存新修订。' })
      }
    },
    dismissConflict() {
      set({ conflict: null })
    },
    async verifySave() {
      const body = payload()
      if (!body || !get().unknownSave) return
      const request = ticket('verify')
      try {
        const result = await api.open(body.model_id)
        if (current(request)) {
          if (!validDraftReceipt(result, body.model_id)) throw new ApiError(502, [])
          set({ checkedSave: result, notice: `服务端现存修订 ${result.revision}，请与本地修订 ${body.expected_revision} 核对` })
        }
      } catch (err) {
        if (current(request)) {
          const error = failure(err)
          set({ notice: error.message, ...(recoverableDraftFailure(error) ? { openFailure: body.model_id } : {}) })
        }
      }
    },
    resumeAfterCheck() {
      const state = get()
      if (!state.unknownSave || !state.checkedSave || state.checkedSave.revision !== state.revision ||
          state.checkedSave.device_sha256 !== state.digest || baselineMissing(state.checkedSave.issues)) return
      set({ unknownSave: false, unknownSaveStep: null, checkedSave: null, inputBlocked: false, notice: '已核对已存修订，可继续编辑。' })
    },
    async previewRecovery(id) {
      const { busy, unknownWrite, openFailure } = get()
      if (busy || (unknownWrite?.kind === 'publish' && (openFailure !== id || unknownWrite.body.model_id !== id)) ||
          (unknownWrite?.kind === 'recovery' && unknownWrite.modelId !== id)) return false
      const request = ticket('recovery')
      set({ recovery: null, workflowError: null, workflowLoading: true })
      try {
        const result = await api.recovery(id)
        if (!currentRead(request)) return false
        const preview = result.action === 'restore_backup' ? result.backup :
          result.action === 'rebuild_baseline' && unknownWrite?.kind !== 'publish' ? result.rebuild_preview : null
        if (result.model_id !== id || !preview || !validDraftReceipt(preview, id) || !records(result.issues) ||
            (result.restore_token !== null && typeof result.restore_token !== 'string')) throw new ApiError(502, [])
        set({ recovery: { request, result }, workflowLoading: false })
        return true
      } catch (err) {
        if (currentRead(request)) set({ workflowLoading: false, workflowError: failure(err) })
        return false
      }
    },
    async applyRecovery() {
      const { recovery, busy } = get()
      if (!recovery || busy || !recovery.result.restore_token) return false
      if (!current(recovery.request)) { rejectStalePreview(); return false }
      const { model_id, restore_token, backup, rebuild_preview } = recovery.result
      const preview = backup ?? rebuild_preview!
      set(state => ({ busy: 'restoring', validation: null, generation: state.generation + 1,
        validating: false, workflowError: null }))
      const request = ticket('restore')
      try {
        const result = await api.restore({ model_id, restore_token })
        if (!current(request)) return false
        const previousRevision = request.modelId === model_id ? request.revision ?? 0 : 0
        if (!validDraftReceipt(result, model_id) || result.revision <= Math.max(preview.revision, previousRevision) ||
            result.device_sha256 !== preview.device_sha256) throw new ApiError(502, [])
        establish(result, `已生成修订 ${result.revision}，正在重新校验。`)
        return true
      } catch (err) {
        if (!current(request)) return false
        const error = failure(err)
        set({
          busy: null, workflowError: error, recovery: null,
          ...(unknownResult(error) ? { unknownWrite: { kind: 'recovery', modelId: model_id },
            notice: '恢复结果待核，请先查询已存状态。' } : {}),
        })
        return false
      }
    },
    async previewExport() {
      const body = exportRequest()
      const state = get()
      if (!body || isDirty(state) || state.busy || state.unknownSave || state.unknownWrite) return false
      const request = ticket('preview')
      set({ exportPreview: null, workflowError: null, workflowLoading: true })
      try {
        const result = await api.exportPreview(body)
        if (!currentRead(request)) return false
        if (result.model_id !== body.model_id || result.revision !== body.expected_revision ||
            result.device_sha256 !== body.expected_device_sha256 ||
            !validScope(result.scope) || !validChecklist(result.checklist) || !validPermission(result.permission) ||
            typeof result.can_publish !== 'boolean') throw new ApiError(502, [])
        set({ exportPreview: { request, result }, workflowLoading: false,
          ...(baselineMissing(result.checklist.issues) ? { validation: null, inputBlocked: true, issues: result.checklist.issues } : {}) })
        return true
      } catch (err) {
        if (currentRead(request)) {
          const error = failure(err)
          set({ workflowError: error, workflowLoading: false })
          if (error.status === 409 || error.status === 503) handleFailure(error)
          if (configConflict(error)) await get().validate()
        }
        return false
      }
    },
    async publish() {
      const { exportPreview, busy } = get()
      const body = exportRequest()
      if (!body || !exportPreview?.result.can_publish || busy) return false
      if (!current(exportPreview.request)) { rejectStalePreview(); return false }
      set(state => ({ busy: 'publishing', generation: state.generation + 1, validating: false, workflowError: null }))
      const request = ticket('publish')
      try {
        const result = await api.publish(body)
        if (!current(request)) return false
        if (result.model_id !== body.model_id || result.revision !== body.expected_revision ||
            result.device_sha256 !== body.expected_device_sha256 || typeof result.published_at !== 'string' || !result.published_at ||
            !validScope(result.scope) || !validChecklist(result.checklist)) throw new ApiError(502, [])
        set({ published: result, busy: null, exportPreview: null,
          notice: `修订 ${result.revision} 已发布，可查看并下载冻结版。` })
        return true
      } catch (err) {
        if (!current(request)) return false
        const error = failure(err)
        set({ busy: null, workflowError: error, exportPreview: null })
        if (unknownResult(error)) {
          set({ unknownWrite: { kind: 'publish', body }, validation: null, notice: '发布结果待核，请按原修订核对冻结版。' })
        } else if (revisionConflict(error) || configConflict(error) || baselineMissing(error.issues) || error.status === 503) {
          handleFailure(error)
          if (configConflict(error)) await get().validate()
        }
        return false
      }
    },
    async readRelease(version) {
      const request = ticket('release')
      latest.delete('download')
      set({ release: null, workflowLoading: true, workflowError: null, downloadNotice: '' })
      try {
        const result = await api.release(version.model_id, version.revision)
        if (!latestInSession(request)) return false
        if (!validReleaseReceipt(result, version)) throw new ApiError(502, [])
        set({ release: { request, result }, workflowLoading: false })
        return true
      } catch (err) {
        if (latestInSession(request)) set({ workflowLoading: false, workflowError: failure(err) })
        return false
      }
    },
    async downloadRelease() {
      const release = get().release
      if (!release || !latestInSession(release.request)) return null
      const request = ticket('download')
      const { model_id, revision } = release.result.release_view
      set({ downloadNotice: '正在读取冻结文件…' })
      try {
        const download = await api.downloadRelease(model_id, revision)
        if (!latestInSession(request) || get().release !== release) return null
        set({ downloadNotice: `已取得修订 ${revision} 的冻结文件。` })
        return download
      } catch (err) {
        if (latestInSession(request) && get().release === release) {
          set({ downloadNotice: `下载失败。 ${failure(err).message}` })
        }
        return null
      }
    },
    cancelWorkflow() {
      if (get().busy === 'restoring' || get().busy === 'publishing') return
      for (const channel of ['recovery', 'preview', 'release', 'download', 'verify'] as const) latest.delete(channel)
      set({ recovery: null, exportPreview: null, release: null, workflowError: null, workflowLoading: false, downloadNotice: '' })
    },
    async verifyWrite() {
      const pending = get().unknownWrite
      if (!pending) return null
      const request = ticket('verify')
      set({ workflowError: null, workflowLoading: true, openFailure: null, checkedRecovery: null })
      let checkingDraft = pending.kind === 'recovery'
      const targetId = pending.kind === 'recovery' ? pending.modelId : pending.body.model_id
      try {
        if (pending.kind === 'recovery') {
          const result = await api.open(pending.modelId)
          if (!current(request)) return null
          if (!validDraftReceipt(result, pending.modelId)) throw new ApiError(502, [])
          set({ checkedRecovery: result, workflowLoading: false,
            notice: `现存修订 ${result.revision}，请核对落盘内容后重新打开。` })
          return 'draft'
        }
        const { model_id, expected_revision, expected_device_sha256 } = pending.body
        try {
          const result = await api.release(model_id, expected_revision)
          if (!current(request)) return null
          if (!validReleaseReceipt(result, { model_id, revision: expected_revision }) ||
              result.release_view.device_sha256 !== expected_device_sha256) throw new ApiError(502, [])
          latest.delete('download')
          set({ unknownWrite: null, release: { request: ticket('release'), result }, workflowLoading: false, downloadNotice: '',
            notice: `已核实修订 ${expected_revision} 发布成功。` })
          return 'release'
        } catch (err) {
          if (failure(err).status !== 404) throw err
        }
        if (!current(request)) return null
        checkingDraft = true
        const result = await api.open(model_id)
        if (!current(request)) return null
        if (!validDraftReceipt(result, model_id)) throw new ApiError(502, [])
        const unchanged = result.revision === expected_revision && result.device_sha256 === expected_device_sha256 &&
          result.working_copy.device_sha256 === expected_device_sha256 &&
          !result.needs_reconcile && !baselineMissing(result.issues)
        set({ ...(unchanged ? { unknownWrite: null } : { checkedRecovery: result }), workflowLoading: false,
          notice: unchanged ? '原修订尚无发布，已核对草稿与设备，可重新预检。' :
            `原修订尚无发布，现存修订为 ${result.revision}，请核对当前草稿和设备配置。` })
        return unchanged ? 'retry' : 'draft'
      } catch (err) {
        if (!current(request)) return null
        const error = failure(err)
        const recoverable = checkingDraft && recoverableDraftFailure(error)
        set({ workflowError: error, workflowLoading: false, ...(recoverable ? { openFailure: targetId } : {}) })
        return recoverable ? 'recovery' : null
      }
    },
    adoptCheckedRecovery() {
      const { checkedRecovery, unknownWrite } = get()
      if (!checkedRecovery || !unknownWrite) return false
      establish(checkedRecovery, `已重新打开现存修订 ${checkedRecovery.revision}。`)
      return true
    },
    async upload(file) {
      const state = get()
      if (!state.draft || !canEdit(state)) return
      const request = ticket('upload')
      try {
        const result = await api.upload(state.draft.model_id, file)
        if (!current(request)) return
        get().edit('导入底图', draft => {
          const prior = draft.layout.background
          draft.layout.background = { x: 0, y: 0, scale: 1, ...prior, visible: true, path: result.path }
        })
      } catch (err) {
        if (current(request)) set({ notice: failure(err).message })
      }
    },
    observeDevice(digest, issues = []) {
      const state = get()
      if (!state.draft || !state.digest || state.busy || state.unknownSave || state.unknownWrite) return
      if (state.observedDevice === digest && (digest === state.digest || !state.validating)) return
      if (digest === state.digest && state.observedDevice === undefined) {
        set({ observedDevice: digest })
        return
      }
      set({
        observedDevice: digest, generation: state.generation + 1, validation: null, validating: false,
        ...(digest === null ? { inputBlocked: true, issues } : {}),
      })
      void get().validate()
    },
    observeDeviceFailure(error) {
      if (error.status === 409) get().observeDevice(deviceDigest(error.conflict) ?? null, error.issues)
      else if (error.status === 0 || error.status === 502 || error.status === 503) get().observeDevice(null, error.issues)
    },
  }
})
