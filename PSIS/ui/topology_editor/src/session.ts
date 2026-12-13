import { create } from 'zustand'
import { api, ApiError } from './api'
import type { Comparison, Conflict, CreateRequest, DraftResponse, EditRequest, Validation } from './api'
import { actionFor, dirty, reconcileHistory, replay } from './history'
import type { Action } from './history'
import { reviewed } from './model'
import type { Confirm, Draft, Issue, ReviewKind } from './model'

type Channel = 'open' | 'validate' | 'save' | 'upload' | 'verify'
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
type State = {
  token: number
  generation: number
  draft: Draft | null
  saved: Draft | null
  revision: number | null
  digest: string | null
  needsReconcile: boolean
  inputBlocked: boolean
  busy: 'preparing' | 'opening' | 'saving' | null
  validation: Validation | null
  validating: boolean
  issues: Issue[]
  confirmationReceipt: ConfirmationReceipt | null
  comparison: Comparison | null
  conflict: PendingConflict | null
  unknownSave: boolean
  checkedSave: DraftResponse | null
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
  acceptConflict: () => Promise<void>
  dismissConflict: () => void
  verifySave: () => Promise<void>
  resumeAfterCheck: () => void
  upload: (file: File) => Promise<void>
  observeDevice: (digest: string | null, issues?: Issue[]) => void
  observeDeviceFailure: (error: ApiError) => void
  setNotice: (notice: string) => void
}

export const isDirty = (state: Pick<State, 'draft' | 'saved'>) => dirty(state.draft, state.saved)
export const canEdit = (state: Pick<State, 'draft' | 'digest' | 'busy' | 'inputBlocked' | 'unknownSave'>) =>
  Boolean(state.draft && state.digest && !state.busy && !state.inputBlocked && !state.unknownSave)
const baselineMissing = (issues: Issue[]) => issues.some(issue => issue.code === 'BASELINE_MISSING')
const revisionConflict = (error: ApiError) => error.issues.some(issue => issue.code === 'REVISION_CONFLICT')
function deviceDigest(conflict: Conflict | undefined) {
  return conflict?.current_device_sha256 ?? conflict?.comparison?.current_sha256
}
const failure = (err: unknown) => err instanceof ApiError ? err : new ApiError(0, [])

function confirmationResult(confirm: Confirm, result: DraftResponse): ConfirmationReceipt {
  const failed = (['mapping', 'node', 'edge'] as const).flatMap(type =>
    (confirm[type] ?? []).filter(id => reviewed(result.working_copy, type, id)?.review_status !== 'confirmed')
      .map(id => ({ type, id, issues: result.issues.filter(issue => issue.object_type === type && issue.object_id === id) })))
  return { revision: result.revision, failed }
}

export const useSession = create<State>((set, get) => {
  let serial = 0
  const latest = new Map<Channel, number>()

  function ticket(channel: Channel): Ticket {
    const state = get()
    latest.set(channel, ++serial)
    return {
      channel, serial, token: state.token, modelId: state.draft?.model_id ?? null,
      revision: state.revision, digest: state.digest, generation: state.generation,
    }
  }

  function current(request: Ticket) {
    const s = get()
    return latest.get(request.channel) === request.serial && s.token === request.token &&
      (s.draft?.model_id ?? null) === request.modelId && s.revision === request.revision &&
      s.digest === request.digest && s.generation === request.generation
  }

  function payload(): EditRequest | null {
    const { draft, revision, digest } = get()
    return draft && revision !== null && digest ? {
      model_id: draft.model_id, working_copy: draft, expected_revision: revision,
      expected_device_sha256: digest,
    } : null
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
    token: 0, generation: 0, draft: null, saved: null, revision: null, digest: null, needsReconcile: false,
    inputBlocked: false, busy: null, validating: false, validation: null, issues: [], comparison: null, conflict: null,
    confirmationReceipt: null, observedDevice: undefined,
    unknownSave: false, checkedSave: null, notice: '', past: [], future: [],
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
      if (get().busy === 'saving' || get().busy === 'preparing') return false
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
        conflict: null, notice: '',
      })
      const request = ticket('open')
      try {
        const result = await (create ? api.create(create) : api.open(id))
        if (!current(request)) return false
        if (result.working_copy.model_id !== id) throw new ApiError(502, [])
        set({
          draft: result.working_copy, saved: result.working_copy, revision: result.revision,
          digest: result.device_sha256, needsReconcile: result.needs_reconcile, issues: result.issues,
          comparison: result.comparison,
          inputBlocked: baselineMissing(result.issues), busy: null, conflict: null,
          past: [], future: [], unknownSave: false, checkedSave: null, confirmationReceipt: null,
          observedDevice: result.device_sha256,
        })
        return true
      } catch (err) {
        if (current(request)) {
          set({ busy: null })
          const error = failure(err)
          if (create) set({ notice: error.message, issues: error.issues })
          else handleFailure(error)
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
      if (!body || !get().digest || get().busy || get().unknownSave) return false
      const request = ticket('validate')
      set({ validating: true, validation: null })
      try {
        const result = await api.validate(body)
        if (!current(request)) return false
        if (result.model_id !== request.modelId || result.revision !== request.revision ||
            result.device_sha256 !== request.digest) {
          handleFailure(new ApiError(503, []))
          return false
        }
        set({
          validation: result, validating: false, issues: result.checklist.issues, inputBlocked: false,
          observedDevice: result.device_sha256, conflict: null,
          ...(get().conflict ? { notice: '' } : {}),
        })
        return true
      } catch (err) {
        if (current(request)) handleFailure(failure(err))
        return false
      }
    },
    async save(confirm) {
      const state = get()
      const body = payload()
      if (!body || !canEdit(state) || state.conflict || (confirm && (isDirty(state) || state.needsReconcile))) return false
      set({
        busy: 'saving', generation: state.generation + 1, validation: null, validating: false,
        checkedSave: null, notice: '',
      })
      const request = ticket('save')
      try {
        const result = await api.save(body, confirm)
        if (!current(request)) return false
        if (result.working_copy.model_id !== request.modelId || result.device_sha256 !== request.digest) {
          throw new ApiError(0, [])
        }
        const stacks = reconcileHistory(state.past, state.future, body.working_copy, result.working_copy)
        const historyChanged = stacks.past.length !== state.past.length || stacks.future.length !== state.future.length
        const receipt = confirm ? confirmationResult(confirm, result) : state.confirmationReceipt
        const failed = confirm ? receipt?.failed.length : 0
        set({
          ...stacks, draft: result.working_copy, saved: result.working_copy, revision: result.revision,
          digest: result.device_sha256, needsReconcile: result.needs_reconcile, issues: result.issues,
          comparison: result.comparison,
          confirmationReceipt: receipt, observedDevice: result.device_sha256,
          busy: null, generation: request.generation + 1, inputBlocked: baselineMissing(result.issues),
          notice: `已保存修订 ${result.revision}${failed ? `，${failed} 个对象未通过确认` : ''}${historyChanged ? '。已更新受重审影响的撤销记录' : ''}`,
        })
        return true
      } catch (err) {
        if (current(request)) {
          const error = failure(err)
          handleFailure(error)
          set({ busy: null, unknownSave: error.status === 0 || error.status === 502 })
          if (get().unknownSave) void get().verifySave()
        }
        return false
      }
    },
    async acceptConflict() {
      const state = get()
      const conflict = state.conflict
      if (!conflict || !state.draft || revisionConflict(conflict.error)) return
      if (conflict.generation !== state.generation) {
        await get().validate()
        return
      }
      const update = conflict.error.conflict
      const draft = update?.working_copy
      const digest = deviceDigest(update)
      if (!draft || !digest || draft.model_id !== state.draft.model_id || draft.revision !== state.revision) return
      const stacks = reconcileHistory(state.past, state.future, state.draft, draft, update?.comparison?.affected_ids)
      const historyChanged = stacks.past.length !== state.past.length || stacks.future.length !== state.future.length
      set({
        ...stacks, draft, digest, needsReconcile: true, conflict: null, inputBlocked: false, observedDevice: digest,
        comparison: update?.comparison ?? null,
        generation: state.generation + 1, validating: false, validation: null,
        issues: update?.comparison?.issues ?? state.issues,
        notice: `已接纳待核副本，请保存新修订${historyChanged ? '。已更新受重审影响的撤销记录' : ''}`,
      })
      await get().validate()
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
        if (current(request) && result.working_copy.model_id === body.model_id) {
          set({ checkedSave: result, notice: `服务端现存修订 ${result.revision}，请与本地修订 ${body.expected_revision} 核对` })
        }
      } catch (err) {
        if (current(request)) set({ notice: failure(err).message })
      }
    },
    resumeAfterCheck() {
      const state = get()
      if (!state.unknownSave || !state.checkedSave || state.checkedSave.revision !== state.revision ||
          state.checkedSave.device_sha256 !== state.digest || baselineMissing(state.checkedSave.issues)) return
      set({ unknownSave: false, checkedSave: null, inputBlocked: false, notice: '已核对已存修订，可继续编辑。' })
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
      if (!state.draft || !state.digest || state.busy || state.unknownSave) return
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
