import { create } from 'zustand'
import { api, ApiError } from './api'
import type { Comparison, Conflict, CreateRequest, DraftResponse, EditRequest, Validation } from './api'
import type { ExportPreview, ExportReceipt, ExportRequest, RecoveryState, ReleaseState, DraftV2, ObjectKey, PermitView, ReviewResult,
  UpgradePreviewRequest, UpgradePreviewResponse, UpgradeApplyRequest, UpgradeApplyResponse } from './contracts.generated'
import { actionFor, dirty, receiptBusinessMatches, reconcileHistory, replay } from './history'
import { GraphEditError } from './graph'
import type { Action } from './history'
import { editableReviewValues, indexV2, localEditAllowed, protectedFieldsMatch, rowKey, same, v2Collections } from './model'
import type { CollectionV2, Issue } from './model'
import { canonicalKeys, cloneDocument, identityIssues, isObjectKey, objectKeyId, positiveIdentity, validKeyList } from './objectKey'
import type { DraftDocument } from './objectKey'
import { scopeKeysV2, validScopeV2 } from './scopeSelection'
import { buildReviewPlanV2, compareAfterSaveV2, compareReviewPlansV2, confirmPreviewPlanV2,
  partitionReviewV2, withdrawRequestV2, withdrawalPlanV2 } from './reviewPlan'
import type { ReviewPartitionV2 } from './reviewPlan'

type Channel = 'open' | 'validate' | 'save' | 'upload' | 'verify' | 'recovery' | 'restore' |
  'preview' | 'publish' | 'release' | 'download' | 'panel' | 'scope' | 'upgrade' | 'applyUpgrade' | 'verifyCreate'
type Ticket = {
  token: number
  serial: number
  channel: Channel
  modelId: string | null
  revision: number | null
  digest: string | null
  generation: number
  schemaVersion: DraftDocument['schema_version'] | null
  observed: string | null | undefined
}
type PendingConflict = { error: ApiError; generation: number }
export type CreateFields = Omit<CreateRequest, 'model_id' | 'expected_device_sha256' | 'schema_version'>
type ConfirmationReceipt = ReviewPartitionV2 & { revision: number; issues: Issue[] }
type Read<T> = { request: Ticket; result: T }
type UnknownWrite = { kind: 'recovery'; modelId: string; restoreToken: string } |
  { kind: 'publish'; body: ExportRequest; scope: ExportPreview['scope'] } |
  { kind: 'upgrade'; body: UpgradeApplyRequest }
type CreateCheck = 'missing_directory' | 'missing_draft' | 'invalid_draft' | 'existing_history' | 'matched' | 'unavailable'
type PendingSave = { step: SaveStep; body: EditRequest; local: DraftV2; request: Ticket }
type PreviewRead = Read<Validation> & { signature: string; body: EditRequest }
type ReviewOffer = {
  preview: PreviewRead
  candidate: DraftV2
  plan: ReturnType<typeof buildReviewPlanV2>
  exact: ReturnType<typeof confirmPreviewPlanV2>
  effective: ObjectKey[]
  dirty: boolean
  count: number
}
type ReviewOutcome = { saved: boolean; confirmed: boolean; plan: ReturnType<typeof confirmPreviewPlanV2>; stale?: boolean }
type Version = { model_id: string; revision: number }
export type CommitResult =
  | { ok: true; result: DraftResponse }
  | { ok: false; unknown: boolean; stale?: boolean; error?: ApiError }
export type SaveStep = 'save' | 'confirm' | 'withdraw'
type State = {
  token: number
  generation: number
  draft: DraftDocument | null
  saved: DraftDocument | null
  localBase: DraftDocument | null
  revision: number | null
  digest: string | null
  savedDigest: string | null
  storedProjection: boolean
  readOnly: boolean
  permits: PermitView[] | null
  panelPreview: PreviewRead | null
  reviewOffer: ReviewOffer | null
  withdrawalOffer: { preview: PreviewRead; key: ObjectKey; plan: NonNullable<ReturnType<typeof withdrawalPlanV2>> } | null
  scopePreview: PreviewRead | null
  upgradePreview: Read<UpgradePreviewResponse> | null
  upgradeReceipt: UpgradeApplyResponse | null
  upgradeBinding: UpgradeApplyRequest['binding'] | null
  unknownCreate: CreateRequest | null
  createCheck: CreateCheck | null
  pendingSave: PendingSave | null
  recoveryLocal: DraftV2 | null
  recoveryChanged: boolean
  editError: { message: string; blockingKeys: ObjectKey[]; issues: Issue[] } | null
  needsReconcile: boolean
  reconcileAccepted: boolean
  inputBlocked: boolean
  busy: 'preparing' | 'opening' | 'saving' | 'restoring' | 'publishing' | 'upgrading' | null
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
  edit: (label: string, update: (draft: DraftV2) => void, history?: boolean, batch3?: boolean) => boolean
  undo: () => void
  redo: () => void
  open: (id: string, create?: CreateFields) => Promise<boolean>
  cancelPreparation: () => void
  validate: () => Promise<boolean>
  save: () => Promise<boolean>
  previewEdit: (channel: 'panel' | 'scope', input: { working_copy?: DraftV2; confirm_keys?: ObjectKey[];
    withdraw_keys?: ObjectKey[] }, signature: string, batch3?: boolean) => Promise<Validation | null>
  cancelPreview: (channel: 'panel' | 'scope' | 'upgrade') => void
  previewReviewSelection: (candidate: DraftV2, selected: ObjectKey[], signature: string) => Promise<ReviewOffer | null>
  confirmSelection: (candidate: DraftV2, selected: ObjectKey[], signature: string) => Promise<ReviewOutcome>
  previewWithdrawal: (key: ObjectKey, signature: string) => Promise<ReturnType<typeof withdrawalPlanV2>>
  applyWithdrawal: (key: ObjectKey, signature: string) => Promise<CommitResult>
  verifyCreate: () => Promise<CreateCheck | null>
  retryCreate: () => Promise<boolean>
  abandonCreate: () => void
  previewUpgrade: (input: UpgradePreviewRequest) => Promise<boolean>
  applyUpgrade: () => Promise<boolean>
  clearRecoveryChange: () => void
  verifyUpgrade: () => Promise<boolean>
  openUpgradeTarget: () => Promise<boolean>
  commitWorkingCopy: (
    label: string,
    workingCopy: DraftV2,
    options?: { confirmKeys?: ObjectKey[]; withdrawKeys?: ObjectKey[]; history?: boolean; step?: SaveStep; preview?: PreviewRead },
  ) => Promise<CommitResult>
  acceptConflict: () => Promise<void>
  acceptReconcile: () => Promise<void>
  dismissConflict: () => void
  verifySave: () => Promise<void>
  resumeAfterCheck: () => void
  previewRecovery: (id: string) => Promise<boolean>
  applyRecovery: (preserveUnsaved?: boolean) => Promise<boolean>
  previewExport: () => Promise<boolean>
  publish: () => Promise<boolean>
  readRelease: (version: Version) => Promise<boolean>
  downloadRelease: (selected?: Version) => Promise<{ name: string; blob: Blob } | null>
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

export const isDirty = (state: Pick<State, 'draft' | 'saved'> & Partial<Pick<State, 'localBase'>>) => dirty(state.draft, state.localBase ?? state.saved)
export const canEdit = (state: Pick<State, 'draft' | 'digest' | 'busy' | 'inputBlocked' | 'unknownSave' | 'unknownWrite' | 'unknownCreate' | 'readOnly'>) =>
  Boolean(state.draft?.schema_version === '2.0' && state.digest && !state.readOnly && !state.busy &&
    !state.inputBlocked && !hasUnknownOutcome(state))
const hasUnknownOutcome = (state: Pick<State, 'unknownSave' | 'unknownWrite' | 'unknownCreate'>) =>
  Boolean(state.unknownSave || state.unknownWrite || state.unknownCreate)

function recoveryAllowed(state: State, id: string) {
  if (state.unknownSave && (state.pendingSave?.body.model_id !== id || state.openFailure !== id)) return false
  if (state.unknownCreate && (state.unknownCreate.model_id !== id || state.openFailure !== id ||
      state.createCheck !== 'invalid_draft' && state.createCheck !== 'existing_history')) return false
  const pending = state.unknownWrite
  if (pending?.kind === 'upgrade') return false
  if (pending?.kind === 'publish') return pending.body.model_id === id && state.openFailure === id
  if (pending?.kind === 'recovery') return pending.modelId === id
  return true
}

const baselineMissing = (issues: Issue[]) => issues.some(issue => issue.code === 'BASELINE_MISSING')
const revisionConflict = (error: ApiError) => error.issues.some(issue => issue.code === 'REVISION_CONFLICT')
const configConflict = (error: ApiError) => error.issues.some(issue => issue.code === 'CONFIG_CHANGED')
function deviceDigest(conflict: Conflict | undefined) {
  return conflict?.current_device_sha256 ?? conflict?.comparison?.current_sha256
}
const failure = (err: unknown) => err instanceof ApiError ? err : new ApiError(0, [])
const unknownResult = (error: ApiError) => error.status === 0 || error.status === 502 || error.status === 503
const isRecord = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
const records = (value: unknown): value is Record<string, unknown>[] => Array.isArray(value) && value.every(isRecord)
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(row => typeof row === 'string')
const sha256 = (value: unknown) => typeof value === 'string' && /^[a-f0-9]{64}$/.test(value)
const validScope = (scope: unknown) => isRecord(scope) &&
  (scope.purpose === 'candidate' || scope.purpose === 'confirmed') &&
  typeof scope.context === 'string' && typeof scope.as_of === 'string' &&
  strings(scope.node_ids) && strings(scope.edge_ids) && strings(scope.mapping_ids)
const validChecklist = (list: unknown) => isRecord(list) &&
  records(list.issues) && records(list.excluded) && records(list.unassigned_keys)
const validPermission = (permission: unknown) => isRecord(permission) &&
  strings(permission.node_ids) && strings(permission.edge_ids) && records(permission.exclusions)

function validGraph(draft: DraftDocument | ReleaseState['release_view'] | undefined, id: string) {
  return draft?.model_id === id && (draft.schema_version === '1.0' || draft.schema_version === '2.0') &&
    positiveIdentity(draft.revision) && typeof draft.updated_at === 'string' &&
    identityIssues(draft).length === 0 &&
    (draft.schema_version === '2.0' ? validV2Graph(draft) : !('migration' in draft) && !('capabilities' in draft)) &&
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

const permitNames = ['permitted', 'production', 'storage', 'transit'] as const
const validIssueV2 = (value: unknown) => isRecord(value) && typeof value.code === 'string' &&
  typeof value.message === 'string' && typeof value.path === 'string' && validKeyList(value.related_objects) &&
  strings(value.witness_edge_ids) && (value.version === null || positiveIdentity(value.version)) &&
  (value.purpose === null || permitNames.slice(1).some(purpose => purpose === value.purpose))

export function validPermits(value: unknown): value is PermitView[] {
  return records(value) && value.length === permitNames.length && value.every((view, index) =>
    view.view === permitNames[index] && strings(view.node_ids) && strings(view.edge_ids) &&
    new Set(view.node_ids).size === view.node_ids.length && new Set(view.edge_ids).size === view.edge_ids.length &&
    records(view.decisions) && validKeyList(view.decisions.map(item => item.key)) && view.decisions.every(item =>
      isObjectKey(item.key) && ['excluded', 'blocked', 'review_required', 'passed'].includes(String(item.result)) &&
      (index === 0 ? item.key.type === 'edge' :
        item.key.type === 'purpose_permission' && item.key.purpose === permitNames[index]) &&
      records(item.reasons) && item.reasons.every(validIssueV2)) &&
    records(view.storage_exits) && (index === 2 || !view.storage_exits.length) && view.storage_exits.every(item =>
      isObjectKey(item.owner_key) && ['capability', 'pvc_oven_mode'].includes(item.owner_key.type) &&
      (item.entry_key === null || (isObjectKey(item.entry_key) &&
        (item.entry_key.type === 'edge' || (item.entry_key.type === 'purpose_permission' && item.entry_key.purpose === 'storage')))) &&
      ['confirmed', 'review_required'].includes(String(item.storage_exit_status)) && strings(item.witness_edge_ids) &&
      records(item.reasons) && item.reasons.every(validIssueV2)))
}

export function normalizedPermits(views: PermitView[]) {
  const order = <T>(items: T[], key: (item: T) => string) => [...items].sort((a, b) => {
    const left = key(a)
    const right = key(b)
    return left < right ? -1 : Number(left > right)
  })
  return views.map(view => ({
    ...view, node_ids: [...view.node_ids].sort(), edge_ids: [...view.edge_ids].sort(),
    decisions: order(view.decisions, item => objectKeyId(item.key)),
    storage_exits: order(view.storage_exits, item =>
      JSON.stringify([objectKeyId(item.owner_key), item.entry_key && objectKeyId(item.entry_key)])),
  }))
}

function validReview(review: unknown): review is ReviewResult {
  return isRecord(review) && validKeyList(review.confirmed_keys) && validKeyList(review.rejected_confirm_keys) &&
    validKeyList(review.demoted_keys) && validKeyList(review.removed_scope_only_keys) &&
    validPermits(review.permit_before) && validPermits(review.permit_after) &&
    records(review.issues) && review.issues.every(validIssueV2)
}

function validV2Graph(draft: DraftV2 | Extract<ReleaseState['release_view'], { schema_version: '2.0' }>) {
  const boundary = draft.baseline_boundary
  return validScopeV2(draft.scope) && isRecord(draft.baseline) && records(draft.baseline.conditional_purposes) &&
    draft.baseline.conditional_purposes.every(ref => isObjectKey({ type: 'purpose_permission', id: ref.edge_id, purpose: ref.purpose })) &&
    isRecord(boundary) && records(boundary.entries) && boundary.entries.every(entry =>
      isObjectKey(entry.subject) && validKeyList(entry.successor_keys) && records(entry.replacements) &&
      entry.replacements.every(item => isObjectKey(item.key) && positiveIdentity(item.revision))) &&
    ['verified', 'review_required'].includes(boundary.verification) &&
    (boundary.source_revision === null || positiveIdentity(boundary.source_revision)) &&
    (draft.migration === null || (isRecord(draft.migration) && positiveIdentity(draft.migration.source_revision))) &&
    records(draft.process_sections) && (Object.keys(v2Collections) as CollectionV2[]).every(collection =>
      records(draft[collection]) && validKeyList(draft[collection].map(row => rowKey(collection, row))) &&
      draft[collection].every(row => records(row.evidence) && ['draft', 'confirmed'].includes(row.review_status))) &&
    [...draft.capabilities, ...draft.pvc_oven_modes].every(owner => records(owner.exit_paths) &&
      owner.exit_paths.every(path => strings(path.edge_ids) && path.edge_ids.length > 0 &&
        new Set(path.edge_ids).size === path.edge_ids.length && strings(path.rule_applicability_ids) &&
        ['production', 'storage', 'transit'].includes(path.purpose) &&
        (path.existing_stock_evidence === null || isRecord(path.existing_stock_evidence))))
}

function validDraftReceipt(result: DraftResponse, id: string) {
  if (!validGraph(result?.working_copy, id) || result.working_copy.document_type !== 'draft' ||
      !Number.isSafeInteger(result.revision) || result.revision < 1 || result.working_copy.revision !== result.revision ||
      typeof result.needs_reconcile !== 'boolean' || !records(result.issues) || !records(result.resolved_issues) ||
      (result.device_sha256 !== null && !sha256(result.device_sha256))) return false
  if (result.working_copy.schema_version === '2.0' && (result.read_only !== false ||
      ![...result.issues, ...result.resolved_issues].every(issue => !('related_objects' in issue) || validIssueV2(issue)) ||
      !(result.permits === null || validPermits(result.permits)) ||
      !(result.review_result === null || (validReview(result.review_result) &&
        same(result.permits, result.review_result.permit_after))))) return false
  const comparison = result.comparison
  return comparison === null || (isRecord(comparison) && records(comparison.device_changes) &&
    comparison.device_changes.every(row => isRecord(row.key) && isRecord(row.before) && isRecord(row.after)) &&
    isRecord(comparison.affected_ids) && Object.values(comparison.affected_ids).every(strings) &&
    records(comparison.affected_exclusions) && records(comparison.object_changes) && records(comparison.issues) &&
    (comparison.affected_keys === undefined || validKeyList(comparison.affected_keys)) &&
    comparison.object_changes.every(row => typeof row.object_id === 'string' && typeof row.object_type === 'string' &&
      (row.before === null || isRecord(row.before)) && (row.after === null || isRecord(row.after)) &&
      (row.key == null || isObjectKey(row.key))))
}

const validReleaseReceipt = (result: ReleaseState, version: Version) =>
  positiveIdentity(version.revision) && validGraph(result?.release_view, version.model_id) &&
  result.release_view.document_type === 'release' && result.release_view.revision === version.revision &&
  typeof result.release_view.published_at === 'string' && validChecklist(result.release_view.checklist) &&
  result.release_view.mappings.every(row => records(row.resolved_keys)) && validPermission(result.permission) &&
  (result.release_view.schema_version === '1.0' ? result.permits === null :
    validPermits(result.permits) && validKeyList(result.effective_review_keys) &&
    isRecord(result.release_view.freeze) && result.release_view.freeze.validation_version === '2.0' &&
    sha256(result.release_view.freeze.content_sha256) &&
    validKeyList(result.release_view.freeze.dependency_keys) && validPermits(result.release_view.freeze.permits) &&
    same(result.permits, result.release_view.freeze.permits))

export function frozenView(state: ReleaseState) {
  return {
    document: state.release_view, permission: state.permission, permits: state.permits,
    effectiveReviewKeys: state.effective_review_keys, readOnly: true as const,
  }
}

export function comparisonTargets(comparison: Comparison | null, review: ReviewResult | null) {
  const rows = comparison?.object_changes ?? []
  return {
    keys: canonicalKeys([...(review?.demoted_keys ?? []), ...(review?.removed_scope_only_keys ?? []),
      ...(comparison?.affected_keys ?? []), ...rows.flatMap(row => row.key ? [row.key] : [])]),
    grouped: rows.filter(row => !row.key),
    ambiguous: rows.some(row => !row.key) || !!comparison && comparison.affected_keys === undefined &&
      Object.values(comparison.affected_ids).some(ids => ids.length > 0),
  }
}

function receiptError(value: unknown) {
  return new ApiError(502, identityIssues(value))
}

function validValidation(result: Validation, body: EditRequest, version: DraftDocument['schema_version']) {
  if (result?.model_id !== body.model_id || result.revision !== body.expected_revision ||
      result.device_sha256 !== body.expected_device_sha256 || !validChecklist(result.checklist) ||
      !validPermission(result.permission) || typeof result.can_save !== 'boolean') return false
  const draft = result.validated_draft
  if (draft !== null && (!validGraph(draft, body.model_id) || draft.document_type !== 'draft' ||
      draft.schema_version !== version || draft.revision !== body.expected_revision ||
      draft.device_sha256 !== body.expected_device_sha256)) return false
  if (version === '1.0') return result.read_only && !result.can_save && result.permits === null
  return result.read_only === false && (result.permits === null || validPermits(result.permits)) &&
    (result.effective_review_keys == null || validKeyList(result.effective_review_keys)) &&
    (result.review_result === null || (validReview(result.review_result) &&
      same(result.review_result.permit_after, result.permits))) &&
    (!result.can_save || !!draft && !!result.review_result)
}

function reviewChangesMatch(expected: DraftV2, received: DraftV2, review?: ReviewResult) {
  const after = indexV2(received)
  const demoted = new Set(review?.demoted_keys.map(objectKeyId))
  const rejected = new Set(review?.rejected_confirm_keys.map(objectKeyId))
  return [...indexV2(expected)].every(([key, { row }]) => {
    const actual = after.get(key)?.row
    return actual?.review_status === row.review_status ||
      (row.review_status === 'confirmed' && actual?.review_status === 'draft' &&
        (demoted.has(key) || rejected.has(key)))
  })
}

const recoverableDraftFailure = (error: ApiError) =>
  error.status === 404 ||
  (error.status === 422 && !error.issues.some(issue => ['VERSION_UNSUPPORTED', 'PATH_INVALID'].includes(issue.code))) ||
  (error.status === 409 && error.issues.length > 0 &&
    error.issues.every(issue => issue.code === 'BASELINE_MISSING' && issue.path === ''))

function matchesCreation(result: DraftResponse, body: CreateRequest) {
  const draft = result.working_copy
  return draft.schema_version === '2.0' && draft.name === body.name && draft.scope.context === body.context &&
    draft.scope.as_of === body.as_of && draft.scope.purpose === 'candidate' && !scopeKeysV2(draft.scope).length &&
    draft.device_sha256 === body.expected_device_sha256 && draft.migration === null
}

function classifyCreateError(error: ApiError): CreateCheck {
  const missing = error.issues.length > 0 && error.issues.every(issue => issue.code === 'BASELINE_MISSING')
  if (missing && error.status === 404) return 'missing_directory'
  if (missing && error.status === 409 && error.issues.every(issue =>
    issue.path === '' && issue.message === 'Draft file is missing' &&
    issue.source_paths?.every(path => /(^|[/\\])draft\.json$/.test(path)))) return 'missing_draft'
  if (error.status === 422) return 'invalid_draft'
  if (error.status === 409 && error.issues.some(issue => issue.code === 'TARGET_EXISTS' ||
      issue.code === 'BASELINE_MISSING' && !!issue.path)) return 'existing_history'
  return 'unavailable'
}

const uuid = (value: unknown) => typeof value === 'string' &&
  /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(value)

function validUpgradePreview(result: UpgradePreviewResponse, input: UpgradePreviewRequest) {
  const binding = result?.binding
  return !!binding && binding.source_model_id === input.source_model_id &&
    binding.source_kind === input.source_kind && binding.source_revision === input.source_revision &&
    binding.target_model_id === input.target_model_id && binding.request_id === input.request_id &&
    sha256(binding.source_sha256) && sha256(binding.differences_sha256) && sha256(result.preview_sha256) &&
    (binding.observed_device_sha256 === null ? input.source_kind === 'release' : sha256(binding.observed_device_sha256)) &&
    (binding.background_sha256 === null || sha256(binding.background_sha256)) &&
    typeof result.can_apply === 'boolean' && records(result.issues) && result.issues.every(validIssueV2) &&
    records(result.differences) && result.differences.every(row =>
      ['carried', 'review_required', 'mismatch', 'added'].includes(row.category) &&
      (row.key === null || isObjectKey(row.key)) && records(row.evidence) && typeof row.reason === 'string' &&
      [row.source_path, row.target_path, row.before, row.after].every(value => value === null || typeof value === 'string'))
}

function validUpgradeReceipt(result: UpgradeApplyResponse, body: UpgradeApplyRequest) {
  return result?.target_model_id === body.binding.target_model_id && result.initial_revision === 1 &&
    sha256(result.initial_draft_sha256) && records(result.issues) && result.issues.every(validIssueV2) &&
    (result.current_revision === null
      ? result.issues.some(issue => issue.code === 'TARGET_DRAFT_INVALID')
      : positiveIdentity(result.current_revision))
}

export const useSession = create<State>((set, get) => {
  let serial = 0
  let reviewCancellation = 0
  let upgradeOpening: Ticket | null = null
  let checkedCreateRead: Read<DraftResponse> | null = null
  let checkedWriteRead: { request: Ticket; result: DraftResponse; write: UnknownWrite } | null = null
  const latest = new Map<Channel, number>()
  let pendingValidate: { key: string; serial: number; promise: Promise<boolean> } | null = null

  function ticket(channel: Channel): Ticket {
    const state = get()
    latest.set(channel, ++serial)
    return {
      channel, serial, token: state.token, modelId: state.draft?.model_id ?? null,
      revision: state.revision, digest: state.digest, generation: state.generation,
      schemaVersion: state.draft?.schema_version ?? null, observed: state.observedDevice,
    }
  }

  function latestInSession(request: Ticket) {
    return latest.get(request.channel) === request.serial && get().token === request.token
  }

  function current(request: Ticket) {
    const s = get()
    return latestInSession(request) &&
      (s.draft?.model_id ?? null) === request.modelId && s.revision === request.revision &&
      s.digest === request.digest && s.generation === request.generation &&
      (s.draft?.schema_version ?? null) === request.schemaVersion && s.observedDevice === request.observed
  }

  const invalidate = {
    validation: null, validating: false, permits: null, panelPreview: null, scopePreview: null, exportPreview: null,
    reviewOffer: null, withdrawalOffer: null,
  }

  function payload(): EditRequest | null {
    const { draft } = get()
    const base = exportRequest()
    return base && draft ? {
      ...base, ...(draft.schema_version === '2.0' ? { working_copy: cloneDocument(draft) } : {}),
    } : null
  }

  function exportRequest(): ExportRequest | null {
    const { draft, revision, digest } = get()
    return draft && revision !== null && digest ?
      { model_id: draft.model_id, expected_revision: revision, expected_device_sha256: digest } : null
  }

  function establish(result: DraftResponse, notice = '', forceReconcile = false) {
    const state = get()
    const draft = cloneDocument(result.working_copy)
    const needsReconcile = result.needs_reconcile || forceReconcile
    const savedDigest = needsReconcile ? result.comparison?.previous_sha256 ?? state.savedDigest : draft.device_sha256
    const projected = needsReconcile || baselineMissing(result.issues) || result.device_sha256 === null
    const saved = projected
      ? (state.saved?.model_id === draft.model_id && state.saved.revision === draft.revision &&
        state.saved.device_sha256 === savedDigest ? state.saved : null)
      : cloneDocument(draft)
    set({
      ...invalidate, token: state.token + 1, generation: 0, draft, saved, localBase: cloneDocument(draft),
      revision: result.revision, digest: result.device_sha256, needsReconcile, reconcileAccepted: false,
      savedDigest, storedProjection: projected, readOnly: draft.schema_version === '1.0' || result.read_only,
      issues: result.issues, comparison: result.comparison, inputBlocked: baselineMissing(result.issues),
      observedDevice: result.device_sha256, resolvedIssues: result.resolved_issues ?? [],
      busy: null, conflict: null, past: [], future: [], permits: projected ? null : result.permits, notice,
      confirmationReceipt: null, unknownSave: false, unknownSaveStep: null, pendingSave: null, checkedSave: null,
      unknownCreate: null, createCheck: null, openFailure: null, recovery: null, release: null, published: null,
      unknownWrite: null, checkedRecovery: null, workflowError: null, workflowLoading: false, downloadNotice: '',
      upgradePreview: null, upgradeReceipt: null, upgradeBinding: null, recoveryChanged: false, editError: null,
    })
  }

  function rejectWrite() {
    return { ok: false as const, unknown: false }
  }

  async function submitCreate(body: CreateRequest, request: Ticket) {
    try {
      const result = await api.create(body)
      if (!current(request)) return false
      if (!validDraftReceipt(result, body.model_id) || !matchesCreation(result, body) ||
          result.needs_reconcile || result.device_sha256 !== body.expected_device_sha256) throw receiptError(result)
      establish(result)
      return true
    } catch (err) {
      if (current(request)) {
        const error = failure(err)
        set({ busy: null, notice: error.message, issues: error.issues,
          ...(unknownResult(error) ? { unknownCreate: body, createCheck: null } :
            get().unknownCreate ? { createCheck: null, openFailure: body.model_id } : {}) })
      }
      return false
    }
  }

  function rejectStalePreview() {
    set({ recovery: null, exportPreview: null, workflowLoading: false, workflowError: new ApiError(409, [{
      severity: 'error', code: 'REVISION_CONFLICT', object_type: 'model', object_id: null,
      path: '', suggestion: '', message: '当前工作状态已变化，请重新预览。', source_paths: [], related_ids: [], keys: [],
    }]) })
  }

  function handleFailure(error: ApiError) {
    const state = get()
    set({
      ...invalidate, generation: state.generation + 1,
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
      ...invalidate, draft: replay(state.draft, action, step === 'undo' ? 'before' : 'after'),
      past: step === 'undo' ? stack.slice(0, -1) : [...state.past, action],
      future: step === 'redo' ? stack.slice(0, -1) : [...state.future, action],
      generation: state.generation + 1, validation: null, validating: false, notice: '',
    })
  }

  async function applyUpgradeRequest(body: UpgradeApplyRequest) {
    const verifying = get().unknownWrite?.kind === 'upgrade'
    set(state => ({ ...invalidate, busy: 'upgrading', upgradePreview: null,
      workflowError: null, generation: state.generation + 1 }))
    const request = ticket('applyUpgrade')
    try {
      const result = await api.upgrade(body)
      if (!current(request)) return false
      if (!validUpgradeReceipt(result, body)) throw receiptError(result)
      set({ busy: null, unknownWrite: null, upgradeReceipt: result, upgradeBinding: body.binding,
        openFailure: result.current_revision === null ? result.target_model_id : null,
        notice: result.current_revision === null ? '升级首稿已创建，目标稿需要恢复核验。' :
          `升级首稿已创建，现存目标修订 ${result.current_revision}。` })
      return true
    } catch (err) {
      if (current(request)) {
        const error = failure(err)
        set({ busy: null, workflowError: error,
          unknownWrite: unknownResult(error) || verifying ? { kind: 'upgrade', body } : null })
      }
      return false
    }
  }

  return {
    token: 0, generation: 0, draft: null, saved: null, localBase: null, revision: null, digest: null,
    savedDigest: null, storedProjection: false, readOnly: true, permits: null, panelPreview: null, scopePreview: null, reviewOffer: null, withdrawalOffer: null,
    unknownCreate: null, createCheck: null, pendingSave: null, upgradePreview: null, upgradeReceipt: null, upgradeBinding: null,
    recoveryLocal: null, recoveryChanged: false, editError: null, needsReconcile: false, reconcileAccepted: false,
    inputBlocked: false, busy: null, validating: false, validation: null, issues: [], comparison: null, conflict: null,
    confirmationReceipt: null, observedDevice: undefined,
    unknownSave: false, unknownSaveStep: null, checkedSave: null, notice: '', past: [], future: [],
    openFailure: null, resolvedIssues: [], recovery: null, exportPreview: null, release: null, published: null,
    unknownWrite: null, checkedRecovery: null, workflowError: null, workflowLoading: false, downloadNotice: '',
    setNotice: notice => set({ notice }),
    edit(label, update, history = true, batch3 = false) {
      const state = get()
      if (state.draft?.schema_version !== '2.0' || !canEdit(state)) return false
      const draft = cloneDocument(state.draft)
      try {
        update(draft)
        const issues = identityIssues(draft)
        if (issues.length) throw new ApiError(422, issues)
        if (!localEditAllowed(state.draft, draft, batch3)) throw new Error('编辑涉及只读字段。')
      } catch (error) {
        const message = error instanceof Error ? error.message : '编辑未应用。'
        const issues = error instanceof ApiError ? error.issues : []
        set({ notice: message, editError: { message, issues,
          blockingKeys: error instanceof GraphEditError ? error.blockingKeys : [] },
          ...(issues.length ? { issues } : {}) })
        return false
      }
      if (!dirty(draft, state.draft)) return false
      const action = actionFor(label, state.draft, draft)
      set({
        ...invalidate, draft, generation: state.generation + 1, notice: '', editError: null,
        past: history && action.changes.length ? [...state.past, action] : state.past,
        future: [],
      })
      return true
    },
    undo: () => transition('undo'),
    redo: () => transition('redo'),
    async open(id, fields) {
      const state = get()
      if ((state.busy && state.busy !== 'opening') || upgradeOpening !== null || hasUnknownOutcome(state)) return false
      let create: CreateRequest | undefined
      if (fields) {
        const previous = get()
        checkedCreateRead = null
        set({ checkedRecovery: null, busy: 'preparing', generation: previous.generation + 1, validation: null, validating: false })
        const preparation = ticket('open')
        try {
          const devices = await api.labels()
          if (!current(preparation)) return false
          if (!sha256(devices.device_sha256)) throw new ApiError(502, [])
          create = { ...fields, model_id: id, schema_version: '2.0', expected_device_sha256: devices.device_sha256 }
        } catch (err) {
          if (current(preparation)) set({ busy: null, notice: failure(err).message })
          return false
        }
      }
      const previous = get()
      set({
        ...invalidate, token: previous.token + 1, generation: 0, busy: 'opening',
        conflict: null, notice: '', openFailure: null, recovery: null, exportPreview: null, release: null,
        workflowError: null, workflowLoading: false, downloadNotice: '',
      })
      const request = ticket('open')
      if (create) return submitCreate(create, request)
      try {
        const result = await api.open(id)
        if (!current(request)) return false
        if (!validDraftReceipt(result, id)) throw receiptError(result)
        establish(result)
        return true
      } catch (err) {
        if (current(request)) {
          set({ busy: null })
          const error = failure(err)
          handleFailure(error)
          set({ openFailure: id, inputBlocked: true })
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
      if (!body || !state.digest || !state.draft || state.busy || hasUnknownOutcome(state)) return false
      const key = `${state.token}:${body.model_id}:${state.revision}:${state.digest}:${state.generation}`
      if (pendingValidate && pendingValidate.key === key && state.validating) return pendingValidate.promise
      const request = ticket('validate')
      set({ validating: true, validation: null })
      const promise = (async () => {
        try {
          const result = await api.validate(body)
          if (!current(request)) return false
          if (!validValidation(result, body, state.draft!.schema_version)) {
            handleFailure(receiptError(result))
            set({ inputBlocked: true })
            return false
          }
          set({
            validation: result, permits: result.permits, validating: false, issues: result.checklist.issues,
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
    async previewEdit(channel, input, signature, batch3 = false) {
      const state = get()
      const base = exportRequest()
      if (!base || state.draft?.schema_version !== '2.0' || !canEdit(state) || state.conflict ||
          (state.needsReconcile && (input.confirm_keys?.length || input.withdraw_keys?.length))) return null
      if (input.working_copy) {
        const issues = identityIssues(input.working_copy)
        if (issues.length || !localEditAllowed(state.draft, input.working_copy, batch3)) {
          set({ workflowError: new ApiError(422, issues) })
          return null
        }
      }
      const body = cloneDocument({ ...base, ...input })
      const field = channel === 'panel' ? 'panelPreview' : 'scopePreview'
      const request = ticket(channel)
      set({ [field]: null, workflowError: null,
        ...(channel === 'panel' ? { reviewOffer: null, withdrawalOffer: null } : {}) })
      try {
        const result = await api.validate(body)
        if (!current(request)) return null
        if (!validValidation(result, body, '2.0')) throw receiptError(result)
        set({ [field]: { request, result, body, signature } })
        return result
      } catch (err) {
        if (current(request)) {
          const error = failure(err)
          set({ workflowError: error })
          if (configConflict(error) || revisionConflict(error) || error.status === 503) handleFailure(error)
        }
        return null
      }
    },
    cancelPreview(channel) {
      latest.delete(channel)
      if (channel === 'panel') {
        reviewCancellation++
        set({ panelPreview: null, reviewOffer: null, withdrawalOffer: null })
      }
      if (channel === 'scope') set({ scopePreview: null })
      if (channel === 'upgrade') set({ upgradePreview: null })
    },
    async previewReviewSelection(candidate, selected, signature) {
      const state = get()
      if (!canEdit(state) || state.saved?.schema_version !== '2.0' || state.needsReconcile || state.conflict) return null
      if (!selected.every(isObjectKey)) {
        set({ workflowError: new ApiError(422, identityIssues({ selected })) })
        return null
      }
      const keys = canonicalKeys(selected)
      const saved = state.saved
      // Obtain the effective authorization set for the stored input independently of local edits.
      const basePreview = await get().previewEdit('panel', {}, signature)
      if (!basePreview || get().panelPreview?.result !== basePreview) return null
      const effective = basePreview.effective_review_keys ?? []
      const changed = dirty(candidate, saved)
      let editPreview: Validation | null = null
      if (changed) {
        editPreview = await get().previewEdit('panel', { working_copy: candidate }, signature)
        if (!editPreview?.can_save || get().panelPreview?.result !== editPreview) return null
      }
      const plan = buildReviewPlanV2({ selected: keys, saved, candidate, effectiveKeys: effective, editPreview })
      const pure = changed || !plan.P.length ? null :
        await get().previewEdit('panel', { confirm_keys: plan.P }, signature)
      if (!changed && plan.P.length && !pure) return null
      const preview = get().panelPreview
      if (!preview || !current(preview.request) || preview.signature !== signature || get().token !== state.token ||
          get().generation !== state.generation || preview.result !== (pure ?? editPreview ?? basePreview)) return null
      const exact = pure ? confirmPreviewPlanV2(plan, pure, saved, effective) : null
      if (pure && !exact) return null
      const offer = { preview, plan, exact, candidate: cloneDocument(candidate), effective,
        dirty: changed, count: changed ? plan.P.length : exact?.N ?? 0 }
      set({ reviewOffer: offer })
      return offer
    },
    async confirmSelection(candidate, selected, signature) {
      const offer = get().reviewOffer
      if (!selected.every(isObjectKey) || !offer || !current(offer.preview.request) || offer.preview.signature !== signature ||
          !same(offer.candidate, candidate) || !same(offer.plan.S.map(objectKeyId), canonicalKeys(selected).map(objectKeyId))) {
        return { saved: false, confirmed: false, plan: null, stale: true }
      }
      set({ reviewOffer: null })
      if (offer.dirty) {
        const cancellation = reviewCancellation
        const expected = offer.preview.result
        if (expected.validated_draft?.schema_version !== '2.0' || !expected.review_result) {
          return { saved: false, confirmed: false, plan: null }
        }
        const saved = await get().commitWorkingCopy('保存核对资料', offer.candidate, { preview: offer.preview })
        if (!saved.ok || saved.result.working_copy.schema_version !== '2.0' || !saved.result.review_result) {
          return { saved: false, confirmed: false, plan: null }
        }
        if (cancellation !== reviewCancellation) return { saved: true, confirmed: false, plan: null, stale: true }
        const matches = compareAfterSaveV2(expected.validated_draft, saved.result.working_copy, selected,
          expected.review_result, saved.result.review_result)
        const actual = await get().previewReviewSelection(saved.result.working_copy, selected, signature)
        if (cancellation !== reviewCancellation || !actual || !matches || !compareReviewPlansV2(offer.plan, actual.plan) || !actual.exact ||
            !same(actual.exact.A.map(objectKeyId), offer.plan.P.map(objectKeyId))) {
          return { saved: true, confirmed: false, plan: actual?.exact ?? null, stale: true }
        }
        const outcome = await get().confirmSelection(actual.candidate, selected, signature)
        return { ...outcome, saved: true }
      }
      const exact = offer.exact
      if (!exact?.T.length) return { saved: false, confirmed: false, plan: exact }
      const result = await get().commitWorkingCopy('', candidate, { confirmKeys: exact.T, preview: offer.preview })
      return { saved: false, confirmed: result.ok && !!result.result.review_result?.confirmed_keys.length, plan: exact }
    },
    async previewWithdrawal(key, signature) {
      const state = get()
      const base = exportRequest()
      if (!base || state.draft?.schema_version !== '2.0' || state.saved?.schema_version !== '2.0' ||
          !canEdit(state) || state.needsReconcile || state.conflict || !isObjectKey(key)) return null
      const work = isDirty(state) ? state.draft : undefined
      const normal = work ? await get().previewEdit('panel', { working_copy: work }, signature) : undefined
      if (work && (!normal?.can_save || get().panelPreview?.result !== normal)) return null
      const result = await get().previewEdit('panel', withdrawRequestV2(base, key, work), signature)
      const preview = get().panelPreview
      if (!result || !preview || !current(preview.request) || preview.signature !== signature ||
          get().token !== state.token || get().generation !== state.generation) return null
      const plan = withdrawalPlanV2(state.saved, result, key, normal ?? undefined)
      if (plan) set({ withdrawalOffer: { key, preview, plan } })
      return plan
    },
    async applyWithdrawal(key, signature) {
      const { withdrawalOffer, draft } = get()
      if (!isObjectKey(key) || !withdrawalOffer || !current(withdrawalOffer.preview.request) || withdrawalOffer.preview.signature !== signature ||
          objectKeyId(withdrawalOffer.key) !== objectKeyId(key) || draft?.schema_version !== '2.0') return rejectWrite()
      return get().commitWorkingCopy('', draft, { withdrawKeys: [key], preview: withdrawalOffer.preview })
    },
    async verifyCreate() {
      const body = get().unknownCreate
      if (!body || get().busy) return null
      const request = ticket('verifyCreate')
      checkedCreateRead = null
      set({ checkedRecovery: null, createCheck: null })
      try {
        const result = await api.open(body.model_id)
        if (!current(request) || get().unknownCreate !== body) return null
        if (!validDraftReceipt(result, body.model_id)) throw receiptError(result)
        if (!result.needs_reconcile && !baselineMissing(result.issues) && matchesCreation(result, body)) {
          establish(result, `已核对现存修订 ${result.revision}，创建回执未取得。`)
          set({ createCheck: 'matched' })
          return 'matched'
        }
        checkedCreateRead = { request, result }
        set({ createCheck: 'existing_history', checkedRecovery: result, openFailure: body.model_id,
          notice: `已查到现存修订 ${result.revision}，请核对目标的历史与业务状态。` })
        return 'existing_history'
      } catch (err) {
        if (!current(request) || get().unknownCreate !== body) return null
        const error = failure(err)
        const check = classifyCreateError(error)
        set({ createCheck: check, workflowError: error, openFailure: body.model_id })
        return check
      }
    },
    async retryCreate() {
      const { unknownCreate: intent, createCheck, busy } = get()
      if (!intent || busy || (createCheck !== 'missing_directory' && createCheck !== 'missing_draft')) return false
      set(state => ({ ...invalidate, busy: 'preparing', generation: state.generation + 1 }))
      const request = ticket('open')
      try {
        const labels = await api.labels()
        if (!current(request)) return false
        if (!sha256(labels.device_sha256)) throw receiptError(labels)
        const body = { ...intent, expected_device_sha256: labels.device_sha256 }
        set({ busy: 'opening', unknownCreate: body })
        return submitCreate(body, request)
      } catch (err) {
        if (current(request)) set({ busy: null, workflowError: failure(err) })
        return false
      }
    },
    abandonCreate() {
      if (get().busy) return
      latest.delete('verifyCreate')
      checkedCreateRead = null
      set({ unknownCreate: null, createCheck: null, checkedRecovery: null })
    },
    async previewUpgrade(input) {
      get().cancelPreview('upgrade')
      const state = get()
      if (state.busy || hasUnknownOutcome(state) ||
          !positiveIdentity(input.source_revision) || !input.target_model_id || input.target_model_id === input.source_model_id)
        return false
      if (input.source_kind === 'draft' && (state.draft?.schema_version !== '1.0' ||
          state.draft.model_id !== input.source_model_id || state.revision !== input.source_revision)) return false
      const body = { ...input, request_id: input.request_id ?? crypto.randomUUID() }
      if (!uuid(body.request_id)) return false
      const request = ticket('upgrade')
      set({ upgradePreview: null, upgradeReceipt: null, upgradeBinding: null, workflowError: null })
      try {
        const result = await api.upgradePreview(body)
        if (!current(request)) return false
        if (!validUpgradePreview(result, body)) throw receiptError(result)
        set({ upgradePreview: { request, result } })
        return true
      } catch (err) {
        if (current(request)) set({ workflowError: failure(err) })
        return false
      }
    },
    async applyUpgrade() {
      const state = get()
      const { upgradePreview } = state
      if (state.busy || hasUnknownOutcome(state) || !upgradePreview?.result.can_apply || !current(upgradePreview.request)) return false
      const { binding, preview_sha256 } = upgradePreview.result
      return applyUpgradeRequest(cloneDocument({ binding, preview_sha256 }))
    },
    async verifyUpgrade() {
      const { unknownWrite, busy } = get()
      return !busy && unknownWrite?.kind === 'upgrade' ? applyUpgradeRequest(unknownWrite.body) : false
    },
    async openUpgradeTarget() {
      const state = get()
      const { upgradeReceipt, upgradeBinding } = state
      if (state.busy || hasUnknownOutcome(state) || !upgradeReceipt || !upgradeBinding ||
          upgradeReceipt.current_revision === null) return false
      set({ ...invalidate, busy: 'opening', generation: state.generation + 1, workflowError: null })
      const request = ticket('open')
      upgradeOpening = request
      const id = upgradeReceipt.target_model_id
      try {
        const result = await api.open(id)
        if (!current(request)) return false
        const draft = result.working_copy
        if (!validDraftReceipt(result, id) || draft.schema_version !== '2.0' ||
            result.revision < upgradeReceipt.current_revision || !draft.migration ||
            draft.migration.source_model_id !== upgradeBinding.source_model_id ||
            draft.migration.source_kind !== upgradeBinding.source_kind ||
            draft.migration.source_revision !== upgradeBinding.source_revision ||
            draft.migration.source_sha256 !== upgradeBinding.source_sha256 ||
            draft.migration.request_id !== upgradeBinding.request_id ||
            (result.revision === 1 && (draft.scope.purpose !== 'candidate' || scopeKeysV2(draft.scope).length))) {
          throw receiptError(result)
        }
        establish(result)
        return true
      } catch (err) {
        if (current(request)) set({ workflowError: failure(err), openFailure: id, busy: null })
        return false
      } finally {
        if (upgradeOpening === request) upgradeOpening = null
      }
    },
    async save() {
      const state = get()
      if (state.draft?.schema_version !== '2.0' || !canEdit(state) || state.conflict ||
          (state.needsReconcile && !state.reconcileAccepted) || (!isDirty(state) && !state.needsReconcile)) return false
      const draft = state.draft
      if (!state.validation?.can_save && !await get().validate()) return false
      const checked = get()
      if (checked.token !== state.token || checked.generation !== state.generation || !checked.validation?.can_save) return false
      return (await checked.commitWorkingCopy('', draft, { history: false })).ok
    },
    async commitWorkingCopy(label, workingCopy, options = {}) {
      const state = get()
      const { confirmKeys, withdrawKeys, preview, history = true,
        step = confirmKeys?.length ? 'confirm' : withdrawKeys?.length ? 'withdraw' : 'save' } = options
      const base = exportRequest()
      if (!base || state.draft?.schema_version !== '2.0' || !canEdit(state) || state.conflict ||
          (state.needsReconcile && (!state.reconcileAccepted || step !== 'save')) ||
          (step === 'confirm' && (isDirty(state) || dirty(workingCopy, state.saved)))) return rejectWrite()
      const issues = identityIssues(workingCopy)
      if (issues.length) {
        set({ issues })
        return rejectWrite()
      }
      if (!localEditAllowed(state.draft, workingCopy) ||
          (step === 'confirm' && (!confirmKeys?.length || !validKeyList(confirmKeys))) ||
          (step === 'withdraw' && (!withdrawKeys?.length || !validKeyList(withdrawKeys)))) return rejectWrite()
      const body: EditRequest = {
        ...base,
        ...(step === 'confirm' || (step === 'withdraw' && !dirty(workingCopy, state.saved)) ? {} :
          { working_copy: cloneDocument(workingCopy) }),
        ...(step === 'confirm' ? { confirm_keys: canonicalKeys(confirmKeys!) } : {}),
        ...(step === 'withdraw' ? { withdraw_keys: canonicalKeys(withdrawKeys!) } : {}),
      }
      if (step === 'save' && !preview && (!state.validation?.can_save || !same(workingCopy, state.draft))) return rejectWrite()
      if (preview && (!current(preview.request) || !preview.result.can_save ||
          (step !== 'confirm' && !same(preview.body, body)))) return rejectWrite()
      if (step === 'confirm' && (!preview || !preview.result.review_result ||
          !same(canonicalKeys(preview.result.review_result.confirmed_keys).map(objectKeyId), body.confirm_keys!.map(objectKeyId)))) {
        return rejectWrite()
      }
      if (step === 'withdraw' && !preview) return rejectWrite()
      const draftBefore = state.draft
      const checked = preview?.result ?? state.validation
      const expectedBusiness = checked?.validated_draft
      if (expectedBusiness?.schema_version !== '2.0' || !checked?.permits) return rejectWrite()
      const effective = preview?.result.effective_review_keys?.filter(key =>
        !preview.result.review_result?.confirmed_keys.some(item => objectKeyId(item) === objectKeyId(key))) ??
        state.validation?.effective_review_keys ?? []
      set({ ...invalidate, busy: 'saving', generation: state.generation + 1, checkedSave: null, notice: '' })
      const request = ticket('save')
      try {
        const result = await api.save(body)
        if (!current(request)) return { ok: false, unknown: false, stale: true }
        if (!validDraftReceipt(result, body.model_id) || result.working_copy.schema_version !== '2.0' ||
            result.device_sha256 !== base.expected_device_sha256 || !result.review_result ||
            result.working_copy.device_sha256 !== base.expected_device_sha256) throw receiptError(result)
        const review = result.review_result
        const partition = step === 'confirm'
          ? partitionReviewV2(body.confirm_keys!, review, result.working_copy, effective, draftBefore) : null
        const zero = partition !== null && !partition.accepted.length
        const receipt = partition ? { ...partition, revision: result.revision, issues: review.issues } : state.confirmationReceipt
        if (step === 'confirm' && !partition) throw receiptError(result)
        if (step !== 'confirm' && (review.confirmed_keys.length || review.rejected_confirm_keys.length)) throw receiptError(result)
        if (step === 'withdraw') {
          const before = indexV2(workingCopy)
          const after = indexV2(result.working_copy)
          const demoted = new Set(review.demoted_keys.map(objectKeyId))
          const retainedScope = new Set(scopeKeysV2(result.working_copy.scope).map(objectKeyId))
          const validTarget = (key: ObjectKey) => {
            const id = objectKeyId(key)
            const prior = before.get(id)?.row
            const current = after.get(id)?.row
            return prior && current?.review_status === 'draft' && demoted.has(id) &&
              same(editableReviewValues(prior), editableReviewValues(current))
          }
          if (!body.withdraw_keys!.every(validTarget) ||
              [...review.demoted_keys, ...review.removed_scope_only_keys].some(key =>
                retainedScope.has(objectKeyId(key)))) throw receiptError(result)
        }
        if (zero) {
          if (result.revision !== base.expected_revision || result.needs_reconcile ||
              !protectedFieldsMatch(workingCopy, result.working_copy, false) ||
              review.demoted_keys.length || review.removed_scope_only_keys.length ||
              !same(normalizedPermits(review.permit_before), normalizedPermits(review.permit_after))) throw receiptError(result)
          const compare = result.comparison
          const needsReopen = state.needsReconcile || !sha256(compare?.previous_sha256) ||
            compare?.previous_sha256 !== state.savedDigest || compare.current_sha256 !== base.expected_device_sha256 ||
            compare.previous_sha256 !== compare.current_sha256
          if (!needsReopen) {
            set({ busy: null, confirmationReceipt: receipt, notice: '本次确认未写入。' })
          } else {
            set({ needsReconcile: true, reconcileAccepted: false, comparison: compare, confirmationReceipt: receipt,
              notice: '本次确认未写入，正在重开原模型核对设备基线。' })
            try {
              const opened = await api.open(body.model_id)
              if (!current(request)) return { ok: false, unknown: false, stale: true }
              if (!validDraftReceipt(opened, body.model_id)) throw receiptError(opened)
              const provesCurrentBaseline = opened.working_copy.schema_version === '2.0' &&
                !opened.needs_reconcile && !baselineMissing(opened.issues) &&
                opened.device_sha256 !== null && opened.device_sha256 === opened.working_copy.device_sha256 &&
                (opened.revision > base.expected_revision || opened.device_sha256 === state.savedDigest)
              establish(opened, '本次确认未写入，已重新核对原模型。', !provesCurrentBaseline)
              set({ confirmationReceipt: receipt })
            } catch (err) {
              if (current(request)) set({ busy: null, inputBlocked: true, workflowError: failure(err) })
            }
          }
          return { ok: true, result }
        }
        const actual = result.working_copy
        const contractions = [...review.demoted_keys, ...review.removed_scope_only_keys]
        if (result.revision <= base.expected_revision || result.needs_reconcile ||
            !same(expectedBusiness.device_index, actual.device_index) ||
            !receiptBusinessMatches(expectedBusiness, actual, contractions) ||
            !reviewChangesMatch(expectedBusiness, actual, review)) throw receiptError(result)
        const permits = normalizedPermits(review.permit_after)
        if (!receiptBusinessMatches(expectedBusiness, actual) || !reviewChangesMatch(expectedBusiness, actual) ||
            !same(expectedBusiness.baseline_boundary, actual.baseline_boundary) ||
            !same(normalizedPermits(checked.permits), permits)) {
          // Verify a changed lock-time projection against the newly stored revision.
          const input = { ...base, expected_revision: result.revision }
          const validation = await api.validate(input).catch(() => { throw receiptError(result) })
          if (!current(request)) return { ok: false, unknown: false, stale: true }
          const verified = validation.validated_draft
          if (!validValidation(validation, input, '2.0') || verified?.schema_version !== '2.0' ||
              !validation.permits || !same(normalizedPermits(validation.permits), permits) ||
              !same(verified.baseline_boundary, actual.baseline_boundary) || !same(verified.device_index, actual.device_index) ||
              !receiptBusinessMatches(verified, actual) ||
              !reviewChangesMatch(verified, actual)) {
            throw receiptError(result)
          }
        }
        const saved = cloneDocument(result.working_copy)
        const batch3Edit = state.saved?.schema_version === '2.0' &&
          !protectedFieldsMatch(state.saved, workingCopy, false)
        const editAction = history && label ? actionFor(label, draftBefore, workingCopy) : null
        const nextPast = editAction?.changes.length ? [...state.past, editAction] : state.past
        const nextFuture = editAction?.changes.length ? [] : state.future
        const targets = comparisonTargets(result.comparison, review)
        const stacks = batch3Edit || targets.ambiguous ? { past: [], future: [] } :
          reconcileHistory(nextPast, nextFuture, workingCopy, saved, targets.keys)
        set({
          ...stacks, draft: cloneDocument(saved), saved, localBase: cloneDocument(saved), savedDigest: saved.device_sha256,
          revision: result.revision, digest: result.device_sha256, needsReconcile: false, reconcileAccepted: false,
          storedProjection: false, permits: result.permits, issues: result.issues, resolvedIssues: result.resolved_issues,
          comparison: result.comparison, confirmationReceipt: receipt, observedDevice: result.device_sha256,
          busy: null, unknownSaveStep: null, pendingSave: null, generation: request.generation + 1,
          inputBlocked: baselineMissing(result.issues), notice: `已保存修订 ${result.revision}`,
        })
        return { ok: true, result }
      } catch (err) {
        if (!current(request)) return { ok: false, unknown: false, stale: true }
        const error = failure(err)
        handleFailure(error)
        const unknown = unknownResult(error)
        set({
          busy: null, unknownSave: unknown, unknownSaveStep: unknown ? step : null,
          pendingSave: unknown ? { step, body, local: cloneDocument(workingCopy), request } : null,
          ...(unknown ? { notice: '写入结果待核，请先查询已存状态。' } : {}),
        })
        return { ok: false, unknown, error }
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
      const projected = update?.working_copy
      const baseline = state.saved
      if (baseline?.schema_version !== '2.0' || projected?.schema_version !== '2.0') return
      const draft = { ...projected, migration: cloneDocument(baseline.migration),
        baseline_boundary: cloneDocument(baseline.baseline_boundary) }
      const digest = deviceDigest(update)
      if (draft?.schema_version !== '2.0' || state.draft.schema_version !== '2.0' || !validGraph(draft, state.draft.model_id) ||
          !digest || draft.revision !== state.revision || !protectedFieldsMatch(state.draft, draft, false)) return
      const targets = comparisonTargets(update?.comparison ?? null, null)
      const stacks = targets.ambiguous ? { past: [], future: [] } :
        reconcileHistory(state.past, state.future, state.draft, draft, targets.keys)
      const historyChanged = stacks.past.length !== state.past.length || stacks.future.length !== state.future.length
      set({
        ...invalidate, ...stacks, draft, digest, needsReconcile: true, storedProjection: true, reconcileAccepted: true, conflict: null, inputBlocked: false, observedDevice: digest,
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
        set({ reconcileAccepted: get().validation?.can_save === true, notice: '已接纳待核副本，请保存新修订。' })
      }
    },
    dismissConflict() {
      set({ conflict: null })
    },
    async verifySave() {
      const body = get().pendingSave?.body
      if (!body || !get().unknownSave) return
      const request = ticket('verify')
      try {
        const result = await api.open(body.model_id)
        if (current(request)) {
          if (!validDraftReceipt(result, body.model_id) || result.working_copy.schema_version !== '2.0') throw receiptError(result)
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
      if (!state.unknownSave || !state.checkedSave) return
      const checked = state.checkedSave
      if (checked.revision > (state.revision ?? 0)) {
        set({ recoveryLocal: cloneDocument(state.pendingSave?.local ?? null) })
        establish(checked, '已重新打开实际修订，原写入回执未取得。')
        return
      }
      if (checked.revision !== state.revision) return
      const deviceDrift = checked.device_sha256 !== state.digest || checked.needs_reconcile ||
        checked.working_copy.device_sha256 !== state.savedDigest || baselineMissing(checked.issues)
      if (deviceDrift || !state.saved || !same(checked.working_copy, state.saved)) {
        set({ recoveryLocal: cloneDocument(state.pendingSave?.local ?? null) })
        establish(checked, deviceDrift
          ? '已重新打开实际修订（设备已变化，原写入回执未取得，请先对账）。'
          : '已重新打开实际修订，原写入回执未取得，请核对当前基线。', deviceDrift)
        return
      }
      set({ unknownSave: false, unknownSaveStep: null, pendingSave: null, checkedSave: null, inputBlocked: false,
        notice: '已核对已存修订，原写入回执未取得。请重新预览。' })
    },
    async previewRecovery(id) {
      const state = get()
      if (state.busy || !recoveryAllowed(state, id)) return false
      const request = ticket('recovery')
      set({ recovery: null, workflowError: null, workflowLoading: true })
      try {
        const result = await api.recovery(id)
        if (!current(request)) return false
        const preview = result.action === 'restore_backup' ? result.backup : result.rebuild_preview
        const validReadOnly = result.read_only === true && result.backup === null && result.rebuild_preview === null &&
          result.restore_token === null
        const token = typeof result.restore_token === 'string' && !!result.restore_token
        const validRestore = result.action === 'restore_backup' && result.read_only === false &&
          result.rebuild_preview === null && (token || result.restore_token === null && baselineMissing(result.issues))
        const validRebuild = result.action === 'rebuild_baseline' && result.read_only === false &&
          result.backup === null && token
        if (result.model_id !== id || !records(result.issues) || !(validReadOnly ||
            (validRestore || validRebuild) && preview && validDraftReceipt(preview, id) &&
            preview.working_copy.schema_version === '2.0')) throw receiptError(result)
        set({
          recovery: { request, result }, workflowLoading: false,
          ...(get().unknownCreate?.model_id === id ? { createCheck: 'existing_history' } : {}),
        })
        return true
      } catch (err) {
        if (current(request)) set({ workflowLoading: false, workflowError: failure(err) })
        return false
      }
    },
    async applyRecovery(preserveUnsaved = false) {
      const state = get()
      const { recovery, busy } = state
      if (!recovery || busy || recovery.result.read_only || !recovery.result.restore_token ||
          !recoveryAllowed(state, recovery.result.model_id)) return false
      if (isDirty(state)) {
        if (!preserveUnsaved || state.draft?.schema_version !== '2.0') return false
        set({ recoveryLocal: cloneDocument(state.draft) })
      }
      if (!current(recovery.request)) { rejectStalePreview(); return false }
      if (state.unknownSave && state.pendingSave) set({ recoveryLocal: cloneDocument(state.pendingSave.local) })
      const { model_id, restore_token, backup, rebuild_preview } = recovery.result
      const preview = backup ?? rebuild_preview!
      checkedWriteRead = null
      set(state => ({ ...invalidate, busy: 'restoring', generation: state.generation + 1,
        validating: false, workflowError: null, checkedRecovery: null }))
      const request = ticket('restore')
      try {
        const result = await api.restore({ model_id, restore_token })
        if (!current(request)) return false
        const previousRevision = request.modelId === model_id ? request.revision ?? 0 : 0
        if (!validDraftReceipt(result, model_id) || result.working_copy.schema_version !== '2.0' ||
            result.revision <= Math.max(preview.revision, previousRevision) ||
            result.device_sha256 !== preview.device_sha256) throw receiptError(result)
        const changed = recovery.result.action === 'rebuild_baseline' && preview.working_copy.schema_version === '2.0' &&
          (!same(result.working_copy.baseline_boundary, preview.working_copy.baseline_boundary) ||
            !same(result.working_copy.scope, preview.working_copy.scope) ||
            !same(result.permits && normalizedPermits(result.permits), preview.permits && normalizedPermits(preview.permits)))
        establish(result, changed ? `已生成修订 ${result.revision}。锁内重算改变了基准边界或范围，请按实际回执重新核对。` :
          `已生成修订 ${result.revision}。`)
        if (changed) set({ recoveryChanged: true })
        return true
      } catch (err) {
        if (!current(request)) return false
        const error = failure(err)
        set({
          busy: null, workflowError: error, recovery: null,
          ...(unknownResult(error) ? { unknownWrite: { kind: 'recovery', modelId: model_id, restoreToken: restore_token },
            notice: '恢复结果待核，请先查询已存状态。' } : {}),
        })
        return false
      }
    },
    clearRecoveryChange() { set({ recoveryChanged: false }) },
    async previewExport() {
      const body = exportRequest()
      const state = get()
      if (!body || !canEdit(state) || isDirty(state) || state.needsReconcile || state.conflict) return false
      const request = ticket('preview')
      set({ exportPreview: null, workflowError: null, workflowLoading: true })
      try {
        const result = await api.exportPreview(body)
        if (!current(request)) return false
        if (result.model_id !== body.model_id || result.revision !== body.expected_revision ||
            result.device_sha256 !== body.expected_device_sha256 ||
            !validScopeV2(result.scope) || !same(result.scope, state.saved?.scope) ||
            !validChecklist(result.checklist) || !validPermission(result.permission) ||
            !(result.permits === null || validPermits(result.permits)) || typeof result.can_publish !== 'boolean' ||
            (result.can_publish && !validPermits(result.permits))) throw new ApiError(502, [])
        set({ exportPreview: { request, result }, workflowLoading: false,
          ...(baselineMissing(result.checklist.issues) ? { validation: null, inputBlocked: true, issues: result.checklist.issues } : {}) })
        return true
      } catch (err) {
        if (current(request)) {
          const error = failure(err)
          set({ workflowError: error, workflowLoading: false })
          if (error.status === 409 || error.status === 503) handleFailure(error)
          if (configConflict(error)) await get().validate()
        }
        return false
      }
    },
    async publish() {
      const state = get()
      const { exportPreview } = state
      const body = exportRequest()
      if (!body || !exportPreview?.result.can_publish || !canEdit(state) || isDirty(state) || state.needsReconcile) return false
      if (!current(exportPreview.request)) { rejectStalePreview(); return false }
      set(state => ({ busy: 'publishing', generation: state.generation + 1, validating: false, workflowError: null }))
      const request = ticket('publish')
      try {
        const result = await api.publish(body)
        if (!current(request)) return false
        if (result.model_id !== body.model_id || result.revision !== body.expected_revision ||
            result.device_sha256 !== body.expected_device_sha256 || typeof result.published_at !== 'string' || !result.published_at ||
            !validScopeV2(result.scope) || !same(result.scope, exportPreview.result.scope) || !validChecklist(result.checklist)) throw new ApiError(502, [])
        set({ published: result, busy: null, exportPreview: null,
          notice: `修订 ${result.revision} 已发布，可查看并下载冻结版。` })
        return true
      } catch (err) {
        if (!current(request)) return false
        const error = failure(err)
        set({ busy: null, workflowError: error, exportPreview: null })
        if (unknownResult(error)) {
          set({ unknownWrite: { kind: 'publish', body, scope: exportPreview.result.scope }, ...invalidate, notice: '发布结果待核，请按原修订核对冻结版。' })
        } else if (revisionConflict(error) || configConflict(error) || baselineMissing(error.issues) || error.status === 503) {
          handleFailure(error)
          if (configConflict(error)) await get().validate()
        }
        return false
      }
    },
    async readRelease(selected) {
      const version = { ...selected }
      if (!positiveIdentity(version.revision)) return false
      const request = ticket('release')
      latest.delete('download')
      set({ release: null, workflowLoading: true, workflowError: null, downloadNotice: '' })
      try {
        const result = await api.release(version.model_id, version.revision)
        if (!latestInSession(request)) return false
        if (!validReleaseReceipt(result, version)) throw receiptError(result)
        set({ release: { request, result }, workflowLoading: false })
        return true
      } catch (err) {
        if (latestInSession(request)) set({ workflowLoading: false, workflowError: failure(err) })
        return false
      }
    },
    async downloadRelease(selected) {
      const opened = get().release
      const version = selected ?? (opened && latestInSession(opened.request) ? opened.result.release_view : null)
      if (!version || !positiveIdentity(version.revision)) return null
      const request = ticket('download')
      const { model_id, revision } = version
      set({ downloadNotice: '正在读取冻结文件…' })
      try {
        const download = await api.downloadRelease(model_id, revision)
        if (!latestInSession(request) || (!selected && get().release !== opened)) return null
        set({ downloadNotice: `已取得修订 ${revision} 的冻结文件。` })
        return download
      } catch (err) {
        if (latestInSession(request) && (selected || get().release === opened)) {
          set({ downloadNotice: `下载失败。 ${failure(err).message}` })
        }
        return null
      }
    },
    cancelWorkflow() {
      if (get().busy === 'restoring' || get().busy === 'publishing' || get().busy === 'upgrading') return
      reviewCancellation++
      for (const channel of ['recovery', 'preview', 'release', 'download', 'verify', 'upgrade', 'panel', 'scope'] as const) latest.delete(channel)
      set({ recovery: null, exportPreview: null, release: null, upgradePreview: null, panelPreview: null, scopePreview: null,
        reviewOffer: null, withdrawalOffer: null, workflowError: null, workflowLoading: false, downloadNotice: '' })
    },
    async verifyWrite() {
      const pending = get().unknownWrite
      if (!pending || pending.kind === 'upgrade') return null
      const request = ticket('verify')
      set({ workflowError: null, workflowLoading: true, openFailure: null, checkedRecovery: null })
      let checkingDraft = pending.kind === 'recovery'
      const targetId = pending.kind === 'recovery' ? pending.modelId : pending.body.model_id
      try {
        if (pending.kind === 'recovery') {
          const result = await api.open(pending.modelId)
          if (!current(request)) return null
          if (!validDraftReceipt(result, pending.modelId)) throw new ApiError(502, [])
          checkedWriteRead = { request, result, write: pending }
          set({ checkedRecovery: result, workflowLoading: false,
            notice: `现存修订 ${result.revision}，请核对落盘内容后重新打开。` })
          return 'draft'
        }
        const { model_id, expected_revision, expected_device_sha256 } = pending.body
        try {
          const result = await api.release(model_id, expected_revision)
          if (!current(request)) return null
          if (!validReleaseReceipt(result, { model_id, revision: expected_revision }) ||
              result.release_view.device_sha256 !== expected_device_sha256 || !same(result.release_view.scope, pending.scope)) throw new ApiError(502, [])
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
        if (!unchanged) checkedWriteRead = { request, result, write: pending }
        else checkedWriteRead = null
        set({ ...(unchanged ? { unknownWrite: null, checkedRecovery: null } : { checkedRecovery: result }), workflowLoading: false,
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
      const { checkedRecovery, unknownWrite, unknownCreate, createCheck, busy } = get()
      if (!checkedRecovery || busy) return false
      if (unknownWrite?.kind === 'recovery' || unknownWrite?.kind === 'publish') {
        const expectedId = unknownWrite.kind === 'recovery' ? unknownWrite.modelId : unknownWrite.body.model_id
        if (checkedRecovery.working_copy.model_id !== expectedId ||
            checkedWriteRead?.result !== checkedRecovery || checkedWriteRead.write !== unknownWrite ||
            !current(checkedWriteRead.request)) return false
      } else if (unknownCreate) {
        if (createCheck !== 'existing_history' || checkedRecovery.working_copy.model_id !== unknownCreate.model_id ||
            checkedCreateRead?.result !== checkedRecovery || !current(checkedCreateRead.request)) return false
      } else return false
      checkedWriteRead = null
      checkedCreateRead = null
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
      if (!state.draft || !state.digest || state.busy || hasUnknownOutcome(state)) return
      if (state.observedDevice === digest && (digest === state.digest || !state.validating)) return
      if (digest === state.digest && state.observedDevice === undefined) {
        set({ observedDevice: digest })
        return
      }
      set({
        ...invalidate, observedDevice: digest, generation: state.generation + 1,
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
