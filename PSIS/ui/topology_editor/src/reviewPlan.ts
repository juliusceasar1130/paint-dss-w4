import type { DraftV2, ObjectKey, PermitView, ReviewResult, ExportRequest, ValidationState } from './contracts.generated'
import { canonicalKeys, cloneDocument, objectKeyId, validKeyList } from './objectKey'
import { indexV2, editableReviewValues, protectedFieldsMatch } from './model'
import { publicationObjectsV2, scopeKeysV2 } from './scopeSelection'
import type { MappingSummary, Validation } from './api'
import type { Evidence } from './contracts.generated'
import { actionFor } from './history'
import { ancestors, objectKinds, reviewed, same } from './model'
import type { Confirm, Draft, Issue, ObjectRef, Reviewed, ReviewKind, Scope } from './model'

export const UNGROUPED_REGION = '__ungrouped__'

export type ReviewRef = { type: ReviewKind; id: string }
export type ReviewObject = ReviewRef & {
  label: string
  groups: string[]
  areas: string[]
  dependencies: ReviewRef[]
  bindingProblem?: string
  current: Reviewed
}
export type ReviewValues = Omit<Reviewed, 'review_status'>
export type SharedReview = Pick<ReviewValues, 'owner' | 'effective_from'> & { evidence: Evidence }

export type FieldOverride<T> =
  | { kind: 'set'; value: T }
  | { kind: 'clear' }

export type EvidenceRowDraft = {
  id: string
  originIndex: number | null
  evidence: Evidence
  removed?: boolean
}

export type ObjectOverride = {
  owner?: FieldOverride<string>
  effective_from?: FieldOverride<string>
  context?: FieldOverride<string>
  locatorOverride?: string
  evidenceChoice?: Evidence
  evidenceRows?: EvidenceRowDraft[]
  useSharedEvidence?: boolean
}

export type ValueSource = 'existing' | 'shared' | 'override' | 'empty'

export type EvidenceFieldError<Ref = ReviewRef> = {
  ref: Ref
  rowId: string
  originIndex: number | null
  missingFields: (keyof Evidence)[]
  source: 'shared' | 'override' | 'row'
  message: string
}

export type PlannedObject = {
  ref: ReviewObject
  values: ReviewValues
  fields: (keyof ReviewValues)[]
  sources: Record<keyof ReviewValues, ValueSource>
  preservedConflicts: (keyof ReviewValues)[]
  evidenceErrors: EvidenceFieldError[]
}

export type DependencyStatus = 'satisfied' | 'batch_ready' | 'missing' | 'binding_problem'
export type DependencyEntry = {
  ref: ReviewRef
  label: string
  status: DependencyStatus
  reason: string
  children: DependencyEntry[]
}

export type ImpactItem = {
  ref: ReviewRef
  label: string
  unselected: boolean
  stillConfirmed?: boolean
}

export type PermissionDelta =
  | {
    status: 'known'
    lostEdges: { id: string; label: string }[]
    beforeCount: number
    afterCount: number
  }
  | { status: 'unknown'; reason: string }

export type ImpactSummary = {
  willReset: ImpactItem[]
  willDropScope: ImpactItem[]
  scopePurposeDropped: boolean
  permissionDelta: PermissionDelta
  hasAnyImpact: boolean
}

export type ConfirmationPlanResult = {
  confirm: Required<Confirm>
  confirmKeys: Set<string>
  alreadyConfirmed: { ref: ReviewObject; dependencyWarnings: string[] }[]
  pending: { ref: ReviewObject; reasons: string[] }[]
  problems: Map<string, string[]>
  readyKeys: Set<string>
  byKey: Map<string, ReviewObject>
}

export type ActionPlan = {
  blockingReason: string | null
  progressText: string | null
  primaryAction: {
    kind: 'save_and_confirm' | 'confirm' | 'none'
    label: string
    disabled: boolean
    reason: string | null
    confirmCount: number
  }
  saveOnlyAction: {
    visible: boolean
    label: '仅保存'
    disabled: boolean
    reason: string | null
  }
  summaryText: string
  canSaveOnly: boolean
  canPrimary: boolean
}

export type CommitSnapshot = {
  token: number
  modelId: string
  generation: number
  revision: number
  digest: string
  selection: string[]
  confirm: Required<Confirm>
  confirmTargets: ReviewRef[]
  plannedValues: Record<string, ReviewValues>
  dependencies: Record<string, { key: string; status: DependencyStatus }[]>
  resetKeys: string[]
  droppedScopeKeys: string[]
  scopePurposeAfter: Scope['purpose']
  scopeAfter: {
    purpose: Scope['purpose']
    context: string
    as_of: string
    node_ids: string[]
    edge_ids: string[]
    mapping_ids: string[]
  }
  pendingTargets: { ref: ReviewRef; reasons: string[] }[]
  alreadyConfirmedKeys: string[]
  mappingSummary: MappingSummary | null
  selectedErrorIssueKeys: string[]
}

export type ReceiptPartition = {
  revision: number
  confirmed: ReviewRef[]
  skipped: { ref: ReviewRef; reasons: string[] }[]
  failed: { ref: ReviewRef; issues: Issue[] }[]
  attemptedCount: number
}

export type ReviewIssueTarget = {
  ref: ReviewRef
  field?: keyof ReviewValues
  evidenceIndex?: number
  evidenceField?: keyof Evidence
  rowId?: string
}

export const evidenceFieldLabels: Record<keyof Evidence, string> = {
  source: '来源',
  version_or_date: '版本或日期',
  locator: '定位',
}

export const reviewKey = (ref: ObjectRef) => JSON.stringify([ref.type, ref.id])
export const evidenceKey = ({ source, version_or_date, locator }: Evidence) =>
  JSON.stringify([source.trim(), version_or_date.trim(), locator.trim()])
export const evidenceLabel = ({ source, version_or_date, locator }: Evidence) => `${source} · ${version_or_date} · ${locator}`
export const emptyEvidence = (): Evidence => ({ source: '', version_or_date: '', locator: '' })
export const evidenceBlank = ({ source, version_or_date, locator }: Evidence) =>
  !source.trim() && !version_or_date.trim() && !locator.trim()
export const evidenceComplete = ({ source, version_or_date, locator }: Evidence) =>
  Boolean(source.trim() && version_or_date.trim() && locator.trim())
export const evidencePartial = (evidence: Evidence) => !evidenceBlank(evidence) && !evidenceComplete(evidence)
export const trimEvidence = ({ source, version_or_date, locator }: Evidence): Evidence => ({
  source: source.trim(),
  version_or_date: version_or_date.trim(),
  locator: locator.trim(),
})

export function missingEvidenceFields(evidence: Evidence): (keyof Evidence)[] {
  return (['source', 'version_or_date', 'locator'] as const).filter(field => !evidence[field].trim())
}

export function formatMissingEvidence(missing: (keyof Evidence)[]): string {
  return `缺少${missing.map(field => evidenceFieldLabels[field]).join('、')}`
}

export function dedupeNewEvidence(base: Evidence[], incoming: Evidence[]): Evidence[] {
  const result = base.map(item => ({ ...item }))
  const seen = new Set(base.map(evidenceKey))
  for (const item of incoming) {
    const normalized = trimEvidence(item)
    const key = evidenceKey(normalized)
    if (!seen.has(key)) {
      seen.add(key)
      result.push(normalized)
    }
  }
  return result
}

const BINDING_ERROR_CODES = new Set([
  'LABEL_MISSING', 'KEY_MISSING', 'DEVICE_CONFLICT', 'MAPPING_EMPTY', 'NODE_BINDING_INVALID',
])

export function reviewObjects(draft: Draft, mappingSummary?: MappingSummary | null, issues?: Issue[]): ReviewObject[] {
  const nodes = new Map(draft.nodes.map(node => [node.node_id, node]))
  const groups = new Map(draft.nodes.map(node => [node.node_id, ancestors(draft.groups, node.group_id)]))
  const areasForNode = (nodeId: string) => {
    const chain = groups.get(nodeId) ?? []
    return chain.length ? chain : [UNGROUPED_REGION]
  }
  const mappings = new Map<string, ReviewRef[]>()
  for (const row of draft.mappings) {
    const refs = mappings.get(row.node_id) ?? []
    refs.push({ type: 'mapping', id: row.mapping_id })
    mappings.set(row.node_id, refs)
  }
  const invalidMappings = new Set(
    (mappingSummary?.mappings ?? []).filter(row => !row.valid).map(row => row.mapping_id),
  )
  const invalidNodesFromIssues = new Set<string>()
  for (const item of issues ?? []) {
    if (item.severity !== 'error' || !item.object_id) continue
    if (BINDING_ERROR_CODES.has(item.code)) {
      if (item.object_type === 'mapping') invalidMappings.add(item.object_id)
      if (item.object_type === 'node') invalidNodesFromIssues.add(item.object_id)
    }
  }
  const nodeCounts = new Map((mappingSummary?.nodes ?? []).map(row => [row.node_id, row.point_count]))
  return [
    ...draft.mappings.map((current): ReviewObject => {
      const target = nodes.get(current.node_id)
      const problem = invalidMappings.has(current.mapping_id) ? '映射绑定异常'
        : target?.binding_status !== 'mapped' ? '映射目标节点待绑定'
        : undefined
      return {
        type: 'mapping',
        id: current.mapping_id,
        label: current.process_area,
        current,
        groups: groups.get(current.node_id) ?? [],
        areas: areasForNode(current.node_id),
        dependencies: [],
        bindingProblem: problem,
      }
    }),
    ...draft.nodes.map((current): ReviewObject => {
      const nodeMappings = mappings.get(current.node_id) ?? []
      const hasInvalidMapping = nodeMappings.some(ref => invalidMappings.has(ref.id))
      const count = nodeCounts.get(current.node_id)
      const problem = current.binding_status === 'pending' ? '节点待绑定'
        : current.binding_status === 'mapped' && (hasInvalidMapping || invalidNodesFromIssues.has(current.node_id))
          ? '节点关联映射存在绑定异常'
        : current.binding_status === 'mapped' && (nodeMappings.length === 0 || count === 0) ? '节点无有效设备映射'
        : undefined
      return {
        type: 'node',
        id: current.node_id,
        label: current.name,
        current,
        groups: groups.get(current.node_id) ?? [],
        areas: areasForNode(current.node_id),
        dependencies: nodeMappings,
        bindingProblem: problem,
      }
    }),
    ...draft.edges.map((current): ReviewObject => {
      const fromGroups = groups.get(current.from_id) ?? []
      const toGroups = groups.get(current.to_id) ?? []
      const fromAreas = areasForNode(current.from_id)
      const toAreas = areasForNode(current.to_id)
      return {
        type: 'edge',
        id: current.edge_id,
        label: `${nodes.get(current.from_id)?.name ?? current.from_id} → ${nodes.get(current.to_id)?.name ?? current.to_id}`,
        current,
        groups: [...new Set([...fromGroups, ...toGroups])],
        areas: [...new Set([...fromAreas, ...toAreas])],
        dependencies: [...new Set([current.from_id, current.to_id])].map(id => ({ type: 'node', id })),
      }
    }),
  ]
}

export function matchesRegion(row: ReviewObject, region: string): boolean {
  if (!region) return true
  return row.areas.includes(region)
}

export function selectPendingInRegion(
  rows: ReviewObject[],
  selection: Set<string>,
  region: string,
  previewDraft?: Draft | null,
) {
  const nextSelection = new Set(selection)
  const added: ReviewObject[] = []
  for (const row of rows) {
    if (!matchesRegion(row, region)) continue
    const effective = previewDraft ? reviewed(previewDraft, row.type, row.id) : row.current
    if (!effective || effective.review_status === 'confirmed') continue
    const key = reviewKey(row)
    if (!nextSelection.has(key)) {
      nextSelection.add(key)
      added.push(row)
    }
  }
  return { nextSelection, added, totalSelected: nextSelection.size }
}

export function reusableEvidence(saved: Draft | null) {
  const entries = new Map<string, { evidence: Evidence; references: string[] }>()
  for (const object of saved ? reviewObjects(saved) : []) {
    for (const evidence of object.current.evidence.filter(evidenceComplete)) {
      const key = evidenceKey(evidence)
      const entry = entries.get(key) ?? { evidence, references: [] }
      const reference = `${objectKinds[object.type]} ${object.label} · ${object.id}`
      if (!entry.references.includes(reference)) entry.references.push(reference)
      entries.set(key, entry)
    }
  }
  return entries
}

export function reviewValues({ owner, effective_from, context, evidence }: Reviewed): ReviewValues {
  return { owner, effective_from, context, evidence: evidence.map(item => ({ ...item })) }
}

export function hasActiveEvidenceRows(current: Reviewed, rows?: EvidenceRowDraft[]): boolean {
  if (!rows) return false
  return rows.some(row => {
    if (row.originIndex === null) return !evidenceBlank(row.evidence)
    if (row.removed) return true
    const original = current.evidence[row.originIndex]
    return !original || !same(original, row.evidence)
  })
}

export function hasObjectOverrideInput(current: Reviewed, override?: ObjectOverride): boolean {
  if (!override) return false
  if (override.owner !== undefined || override.effective_from !== undefined || override.context !== undefined) return true
  if (override.locatorOverride !== undefined && override.locatorOverride.trim() !== '') return true
  if (override.evidenceChoice !== undefined && !evidenceBlank(override.evidenceChoice)) return true
  if (override.useSharedEvidence) return true
  return hasActiveEvidenceRows(current, override.evidenceRows)
}

export function hasPanelUnappliedInputs(
  draft: Draft,
  shared: SharedReview,
  overrides: Record<string, ObjectOverride>,
  selection?: Set<string>,
): boolean {
  if (shared.owner?.trim() || shared.effective_from || !evidenceBlank(shared.evidence)) return true
  const byKey = new Map(reviewObjects(draft).map(row => [reviewKey(row), row]))
  for (const [key, override] of Object.entries(overrides)) {
    if (selection && !selection.has(key)) continue
    const row = byKey.get(key)
    if (row && hasObjectOverrideInput(row.current, override)) return true
  }
  return false
}

export function initEvidenceRows(current: Reviewed): EvidenceRowDraft[] {
  return current.evidence.map((evidence, index) => ({
    id: `orig-${index}`,
    originIndex: index,
    evidence: { ...evidence },
    removed: false,
  }))
}

export function planObjectReview(
  object: ReviewObject, scope: Scope, shared: SharedReview, override?: ObjectOverride,
): PlannedObject {
  const ref: ReviewRef = { type: object.type, id: object.id }
  return { ref: object, ...planReviewMetadata(object.current, ref, scope.context, shared, override, scope.context) }
}

function planReviewMetadata<Ref>(current: Reviewed, ref: Ref, baselineContext: string, shared: SharedReview,
  override: ObjectOverride | undefined, adoptedContext: string | null) {
  const values = reviewValues(current)
  const sources: Record<keyof ReviewValues, ValueSource> = {
    owner: current.owner?.trim() ? 'existing' : 'empty',
    effective_from: current.effective_from ? 'existing' : 'empty',
    context: current.context?.trim() ? 'existing' : 'empty',
    evidence: current.evidence.length ? 'existing' : 'empty',
  }
  const preservedConflicts: (keyof ReviewValues)[] = []
  const evidenceErrors: EvidenceFieldError<Ref>[] = []

  // 1. owner
  if (override?.owner) {
    if (override.owner.kind === 'clear') {
      values.owner = null
      sources.owner = 'override'
    } else {
      const trimmed = override.owner.value.trim()
      values.owner = trimmed || null
      sources.owner = trimmed ? 'override' : 'empty'
    }
  } else if (current.owner?.trim()) {
    values.owner = current.owner
    sources.owner = 'existing'
    if (shared.owner?.trim() && shared.owner.trim() !== current.owner.trim()) {
      preservedConflicts.push('owner')
    }
  } else if (shared.owner?.trim()) {
    values.owner = shared.owner.trim()
    sources.owner = 'shared'
  } else {
    values.owner = null
    sources.owner = 'empty'
  }

  // 2. effective_from
  if (override?.effective_from) {
    if (override.effective_from.kind === 'clear') {
      values.effective_from = null
      sources.effective_from = 'override'
    } else {
      const value = override.effective_from.value.trim()
      values.effective_from = value || null
      sources.effective_from = value ? 'override' : 'empty'
    }
  } else if (current.effective_from) {
    values.effective_from = current.effective_from
    sources.effective_from = 'existing'
    if (shared.effective_from && shared.effective_from !== current.effective_from) {
      preservedConflicts.push('effective_from')
    }
  } else if (shared.effective_from) {
    values.effective_from = shared.effective_from
    sources.effective_from = 'shared'
  } else {
    values.effective_from = null
    sources.effective_from = 'empty'
  }

  // 3. evidence
  const activeRows = hasActiveEvidenceRows(current, override?.evidenceRows)
  let applyingEvidence = false
  if (activeRows && override?.evidenceRows) {
    const built: Evidence[] = []
    // Pass 1: collect triples of untouched existing rows so edited/new rows placed before or after them deduplicate symmetrically,
    // while untouched historical records remain verbatim in original order.
    const untouchedKeys = new Set<string>()
    for (const row of override.evidenceRows) {
      if (row.removed) continue
      if (row.originIndex !== null && current.evidence[row.originIndex] && same(current.evidence[row.originIndex], row.evidence)) {
        if (!missingEvidenceFields(row.evidence).length) untouchedKeys.add(evidenceKey(row.evidence))
      }
    }
    const seenApplied = new Set<string>()
    for (const row of override.evidenceRows) {
      if (row.removed) continue
      if (row.originIndex === null && evidenceBlank(row.evidence)) continue
      const missing = missingEvidenceFields(row.evidence)
      if (missing.length) {
        evidenceErrors.push({
          ref,
          rowId: row.id,
          originIndex: row.originIndex,
          missingFields: missing,
          source: 'row',
          message: `${formatMissingEvidence(missing)}`,
        })
        continue
      }
      if (row.originIndex !== null && current.evidence[row.originIndex] && same(current.evidence[row.originIndex], row.evidence)) {
        built.push({ ...row.evidence })
      } else {
        const normalized = trimEvidence(row.evidence)
        const key = evidenceKey(normalized)
        if (!untouchedKeys.has(key) && !seenApplied.has(key)) {
          seenApplied.add(key)
          built.push(normalized)
        }
      }
    }
    if (override.useSharedEvidence && !evidenceBlank(shared.evidence)) {
      const candidate: Evidence = {
        ...shared.evidence,
        locator: override.locatorOverride?.trim() ? override.locatorOverride : shared.evidence.locator,
      }
      const missing = missingEvidenceFields(candidate)
      if (missing.length) {
        evidenceErrors.push({
          ref,
          rowId: 'shared',
          originIndex: null,
          missingFields: missing,
          source: 'shared',
          message: `共用证据${formatMissingEvidence(missing)}`,
        })
      } else {
        const normalized = trimEvidence(candidate)
        const key = evidenceKey(normalized)
        if (!untouchedKeys.has(key) && !seenApplied.has(key)) {
          seenApplied.add(key)
          built.push(normalized)
        }
      }
    }
    values.evidence = built
    sources.evidence = built.length ? 'override' : 'empty'
    applyingEvidence = built.length > 0
  } else if (current.evidence.length > 0) {
    const explicitAdd = Boolean(
      override?.useSharedEvidence ||
      (override?.evidenceChoice && !evidenceBlank(override.evidenceChoice)) ||
      override?.locatorOverride?.trim(),
    )
    if (!explicitAdd) {
      values.evidence = current.evidence.map(item => ({ ...item }))
      sources.evidence = 'existing'
      if (evidenceComplete(shared.evidence)) {
        const sharedTriple = evidenceKey(shared.evidence)
        if (!current.evidence.some(item => evidenceKey(item) === sharedTriple)) {
          preservedConflicts.push('evidence')
        }
      }
    } else {
      const base = override?.evidenceChoice ?? shared.evidence
      const candidate: Evidence = {
        ...base,
        locator: override?.locatorOverride?.trim() ? override.locatorOverride : base.locator,
      }
      if (evidencePartial(candidate)) {
        const missing = missingEvidenceFields(candidate)
        evidenceErrors.push({
          ref,
          rowId: override?.evidenceChoice || override?.locatorOverride?.trim() ? 'override' : 'shared',
          originIndex: null,
          missingFields: missing,
          source: override?.evidenceChoice || override?.locatorOverride?.trim() ? 'override' : 'shared',
          message: `证据${formatMissingEvidence(missing)}`,
        })
        values.evidence = current.evidence.map(item => ({ ...item }))
        sources.evidence = 'existing'
      } else if (evidenceComplete(candidate)) {
        values.evidence = dedupeNewEvidence(current.evidence, [candidate])
        sources.evidence = 'override'
        applyingEvidence = true
      }
    }
  } else {
    // No existing evidence on current object
    const hasCustomChoice = Boolean(override?.evidenceChoice && !evidenceBlank(override.evidenceChoice))
    const hasLocatorOverride = Boolean(override?.locatorOverride?.trim())
    const base = hasCustomChoice ? override!.evidenceChoice! : shared.evidence
    const candidate: Evidence = {
      source: base.source,
      version_or_date: base.version_or_date,
      locator: hasLocatorOverride ? override!.locatorOverride! : base.locator,
    }
    if (evidenceBlank(candidate)) {
      values.evidence = []
      sources.evidence = 'empty'
    } else if (evidencePartial(candidate)) {
      const missing = missingEvidenceFields(candidate)
      evidenceErrors.push({
        ref,
        rowId: hasCustomChoice || hasLocatorOverride ? 'override' : 'shared',
        originIndex: null,
        missingFields: missing,
        source: hasCustomChoice || hasLocatorOverride ? 'override' : 'shared',
        message: `${hasCustomChoice || hasLocatorOverride ? '对象证据' : '共用证据'}${formatMissingEvidence(missing)}`,
      })
      values.evidence = []
      sources.evidence = 'empty'
    } else {
      values.evidence = [trimEvidence(candidate)]
      sources.evidence = hasCustomChoice || hasLocatorOverride ? 'override' : 'shared'
      applyingEvidence = true
    }
  }

  // 4. context
  if (override?.context) {
    if (override.context.kind === 'clear') {
      values.context = null
      sources.context = 'override'
    } else {
      const trimmed = override.context.value.trim()
      values.context = trimmed || null
      sources.context = trimmed ? 'override' : 'empty'
    }
  } else if (current.context?.trim()) {
    values.context = current.context
    sources.context = 'existing'
    if (current.context !== baselineContext) {
      preservedConflicts.push('context')
    }
  } else {
    const applyingDetails = Boolean(
      sources.owner === 'shared' || sources.owner === 'override' ||
      sources.effective_from === 'shared' || sources.effective_from === 'override' ||
      applyingEvidence,
    )
    if (adoptedContext && applyingDetails && (values.owner || values.effective_from || values.evidence.length)) {
      values.context = adoptedContext
      sources.context = 'shared'
    } else {
      values.context = null
      sources.context = 'empty'
    }
  }

  return {
    values,
    fields: reviewChanges(current, values),
    sources,
    preservedConflicts,
    evidenceErrors,
  }
}

export function reviewChanges(current: Reviewed, values: ReviewValues) {
  const before = reviewValues(current)
  return (Object.keys(before) as (keyof ReviewValues)[]).filter(field => !same(before[field], values[field]))
}

export function applyReviewValues(draft: Draft, changes: { ref: ReviewRef; values: ReviewValues }[]) {
  for (const { ref, values } of changes) {
    const object = reviewed(draft, ref.type, ref.id)
    if (object) Object.assign(object, structuredClone(values))
  }
}

export function buildCandidateDraft(draft: Draft, planned: PlannedObject[]): Draft {
  const copy = structuredClone(draft)
  const diffs = planned.filter(item => item.fields.length > 0)
  applyReviewValues(copy, diffs)
  return copy
}

export function reviewProblems(object: ReviewObject, values: ReviewValues, scope: Scope): string[] {
  const problems: string[] = []
  if (!values.owner?.trim()) problems.push('缺责任人')
  if (!values.effective_from) problems.push('缺生效日期')
  else if (values.effective_from > scope.as_of) problems.push('生效日期晚于基准日期')
  if (!values.context?.trim() || values.context !== scope.context) problems.push('工况不匹配')
  if (!values.evidence.length || !values.evidence.every(evidenceComplete)) problems.push('缺完整证据')
  if (object.bindingProblem) problems.push(object.bindingProblem)
  return problems
}

export function confirmationPlan(
  objects: ReviewObject[],
  selection: Set<string>,
  scope: Scope,
  localErrorsByKey?: Map<string, EvidenceFieldError[]>,
): ConfirmationPlanResult {
  const readyKeys = new Set<string>()
  const problems = new Map<string, string[]>()
  const confirm: Required<Confirm> = { mapping: [], node: [], edge: [] }
  const confirmKeys = new Set<string>()
  const alreadyConfirmed: { ref: ReviewObject; dependencyWarnings: string[] }[] = []
  const pending: { ref: ReviewObject; reasons: string[] }[] = []
  const byKey = new Map(objects.map(object => [reviewKey(object), object]))

  // Server evaluates mapping -> node -> edge.
  for (const object of objects) {
    const key = reviewKey(object)
    const missing = reviewProblems(object, reviewValues(object.current), scope)
    const localErrors = localErrorsByKey?.get(key) ?? []
    for (const err of localErrors) {
      if (!missing.includes(err.message)) missing.push(err.message)
    }
    const depWarnings: string[] = []
    for (const dependency of object.dependencies) {
      const dependencyKey = reviewKey(dependency)
      const depObj = byKey.get(dependencyKey)
      if (!readyKeys.has(dependencyKey)) {
        const msg = depObj?.bindingProblem
          ? `依赖绑定异常 · ${objectKinds[dependency.type]} ${depObj.label}`
          : `依赖未核 · ${objectKinds[dependency.type]} ${depObj?.label ?? dependency.id}`
        missing.push(msg)
        depWarnings.push(msg)
      }
    }
    const isConfirmed = object.current.review_status === 'confirmed'
    if (!missing.length && (isConfirmed || selection.has(key))) {
      readyKeys.add(key)
    }
    if (!selection.has(key)) continue
    if (isConfirmed) {
      alreadyConfirmed.push({ ref: object, dependencyWarnings: depWarnings })
    } else if (!missing.length) {
      confirm[object.type].push(object.id)
      confirmKeys.add(key)
    } else {
      problems.set(key, missing)
      pending.push({ ref: object, reasons: missing })
    }
  }
  return { confirm, confirmKeys, alreadyConfirmed, pending, problems, readyKeys, byKey }
}

export function describeDependencies(
  ref: ReviewRef,
  rows: ReviewObject[],
  selection: Set<string>,
  readyKeys: Set<string>,
  scope: Scope,
): DependencyEntry[] {
  const byKey = new Map(rows.map(row => [reviewKey(row), row]))
  const target = byKey.get(reviewKey(ref))
  if (!target) return []

  const build = (depRef: ReviewRef, seen: Set<string>): DependencyEntry => {
    const depKey = reviewKey(depRef)
    const row = byKey.get(depKey)
    const label = row ? `${row.label}` : depRef.id
    const children = row && !seen.has(depKey)
      ? row.dependencies.map(child => build(child, new Set([...seen, depKey])))
      : []
    if (!row) {
      return { ref: depRef, label, status: 'missing', reason: '对象不存在', children: [] }
    }
    if (row.bindingProblem) {
      return { ref: depRef, label, status: 'binding_problem', reason: row.bindingProblem, children }
    }
    const selfProblems = reviewProblems(row, reviewValues(row.current), scope)
    if (row.current.review_status === 'confirmed' && readyKeys.has(depKey)) {
      return { ref: depRef, label, status: 'satisfied', reason: '已满足（已核）', children }
    }
    if (selection.has(depKey) && readyKeys.has(depKey)) {
      return { ref: depRef, label, status: 'batch_ready', reason: '本批可满足', children }
    }
    if (children.some(child => child.status === 'binding_problem')) {
      return { ref: depRef, label, status: 'binding_problem', reason: '关联映射绑定异常', children }
    }
    const reason = selfProblems.length
      ? `${selection.has(depKey) ? '已选但' : ''}${selfProblems.join('、')}`
      : selection.has(depKey) ? '依赖未满足' : '待核，尚未加入本次核对'
    return { ref: depRef, label, status: 'missing', reason, children }
  }

  return target.dependencies.map(dep => build(dep, new Set([reviewKey(ref)])))
}

export function missingDependenciesToAdd(
  entries: DependencyEntry[],
  selection: Set<string>,
): { ref: ReviewRef; label: string }[] {
  const collected: { ref: ReviewRef; label: string }[] = []
  const seen = new Set<string>()
  const visit = (list: DependencyEntry[]) => {
    for (const entry of list) {
      // Visit mappings before nodes (server order)
      visit(entry.children)
      const key = reviewKey(entry.ref)
      if ((entry.status === 'missing' || entry.status === 'binding_problem') && !selection.has(key) && !seen.has(key)) {
        seen.add(key)
        collected.push({ ref: entry.ref, label: entry.label })
      }
    }
  }
  visit(entries)
  return collected
}

export function pendingReviewSave(saved: Draft | null, draft: Draft) {
  if (!saved) return []
  const types = new Map<string, string>([['nodes', '节点'], ['mappings', '映射'], ['edges', '连线'], ['groups', '分组']])
  const fieldLabels = new Map<string, string>([
    ['evidence', '证据'], ['owner', '责任人'], ['context', '工况'], ['effective_from', '生效日期'],
    ['binding_status', '设备绑定'], ['selected_keys', '滚床选择'], ['process_area', '映射标签'],
    ['from_id', '起点'], ['to_id', '终点'], ['route_status', '物理边放行状态'], ['name', '名称'], ['note', '备注'],
  ])
  const sections = new Map<string, string>([
    ['name', '模型名称'], ['scope', '工况与确认范围'], ['baseline', '静态基准角色'],
    ['layout', '画布、底图或对象布局'], ['exclusions', '设备排除项'],
  ])
  const pending = new Map<string, Set<string>>()
  function add(label: string, reason: string) {
    const reasons = pending.get(label) ?? new Set<string>()
    reasons.add(reason)
    pending.set(label, reasons)
  }
  for (const change of actionFor('', saved, draft).changes) {
    const [collection, section, id, field] = change.path
    const type = types.get(collection)
    if (type) {
      if (section === 'order') continue
      const reason = change.before === undefined ? '新增' : change.after === undefined ? '删除' : fieldLabels.get(field) ?? '属性'
      add(`${type} ${id}`, reason)
    } else add(sections.get(collection) ?? collection, '修改')
  }
  for (const row of reviewObjects(draft)) {
    const before = reviewed(saved, row.type, row.id)
    if (before && before.review_status !== row.current.review_status) add(`${objectKinds[row.type]} ${row.id}`, '确认状态')
  }
  return [...pending].map(([label, reasons]) => ({ label, reasons: [...reasons] }))
}

export function computeImpact(
  baselineDraft: Draft | null,
  previewValidation: Validation | null,
  baselineValidation: Validation | null,
  selection: Set<string>,
): ImpactSummary {
  const afterDraft = previewValidation?.validated_draft ?? null
  if (!baselineDraft || afterDraft?.schema_version !== '1.0') {
    return {
      willReset: [],
      willDropScope: [],
      scopePurposeDropped: false,
      permissionDelta: { status: 'unknown', reason: '缺少有效的服务端校验预览，无法计算许可变化。' },
      hasAnyImpact: false,
    }
  }
  const beforeRows = reviewObjects(baselineDraft)
  const afterByKey = new Map(reviewObjects(afterDraft).map(row => [reviewKey(row), row]))
  const willReset: ImpactItem[] = []
  const willDropScope: ImpactItem[] = []

  const beforeScope = {
    mapping: new Set(baselineDraft.scope.mapping_ids),
    node: new Set(baselineDraft.scope.node_ids),
    edge: new Set(baselineDraft.scope.edge_ids),
  }
  const afterScope = {
    mapping: new Set(afterDraft.scope.mapping_ids),
    node: new Set(afterDraft.scope.node_ids),
    edge: new Set(afterDraft.scope.edge_ids),
  }

  for (const row of beforeRows) {
    const key = reviewKey(row)
    const afterRow = afterByKey.get(key)
    const ref: ReviewRef = { type: row.type, id: row.id }
    const unselected = !selection.has(key)
    if (row.current.review_status === 'confirmed' && afterRow?.current.review_status !== 'confirmed') {
      willReset.push({ ref, label: row.label, unselected })
    }
    if (beforeScope[row.type].has(row.id) && !afterScope[row.type].has(row.id)) {
      willDropScope.push({
        ref,
        label: row.label,
        unselected,
        stillConfirmed: afterRow?.current.review_status === 'confirmed',
      })
    }
  }
  const scopePurposeDropped = baselineDraft.scope.purpose === 'confirmed' && afterDraft.scope.purpose !== 'confirmed'

  let permissionDelta: PermissionDelta
  if (!baselineValidation || !baselineValidation.validated_draft) {
    permissionDelta = { status: 'unknown', reason: '基准草稿缺少有效服务端许可结果，无法计算许可变化。' }
  } else if (baselineValidation.device_sha256 !== previewValidation?.device_sha256) {
    permissionDelta = { status: 'unknown', reason: '设备基线摘要不一致，无法计算许可变化。' }
  } else {
    const afterPermitted = new Set(previewValidation.permission.edge_ids)
    const edgeLabels = new Map(beforeRows.filter(row => row.type === 'edge').map(row => [row.id, row.label]))
    const lostEdges = baselineValidation.permission.edge_ids
      .filter(id => !afterPermitted.has(id))
      .map(id => ({ id, label: edgeLabels.get(id) ?? id }))
    permissionDelta = {
      status: 'known',
      lostEdges,
      beforeCount: baselineValidation.permission.edge_ids.length,
      afterCount: previewValidation.permission.edge_ids.length,
    }
  }

  const hasAnyImpact = Boolean(
    willReset.length ||
    willDropScope.length ||
    scopePurposeDropped ||
    (permissionDelta.status === 'known' && permissionDelta.lostEdges.length > 0),
  )

  return { willReset, willDropScope, scopePurposeDropped, permissionDelta, hasAnyImpact }
}

export function subtractImpact(total: ImpactSummary, existing: ImpactSummary): ImpactSummary {
  const existingReset = new Set(existing.willReset.map(item => reviewKey(item.ref)))
  const existingScope = new Set(existing.willDropScope.map(item => reviewKey(item.ref)))
  const willReset = total.willReset.filter(item => !existingReset.has(reviewKey(item.ref)))
  const willDropScope = total.willDropScope.filter(item => !existingScope.has(reviewKey(item.ref)))
  const scopePurposeDropped = total.scopePurposeDropped && !existing.scopePurposeDropped

  let permissionDelta: PermissionDelta
  if (total.permissionDelta.status === 'unknown') {
    permissionDelta = total.permissionDelta
  } else if (existing.permissionDelta.status === 'unknown') {
    permissionDelta = { status: 'unknown', reason: existing.permissionDelta.reason }
  } else {
    const existingLost = new Set(existing.permissionDelta.lostEdges.map(edge => edge.id))
    const lostEdges = total.permissionDelta.lostEdges.filter(edge => !existingLost.has(edge.id))
    permissionDelta = {
      status: 'known',
      lostEdges,
      beforeCount: existing.permissionDelta.afterCount,
      afterCount: total.permissionDelta.afterCount,
    }
  }
  const hasAnyImpact = Boolean(
    willReset.length ||
    willDropScope.length ||
    scopePurposeDropped ||
    (permissionDelta.status === 'known' && permissionDelta.lostEdges.length > 0),
  )
  return { willReset, willDropScope, scopePurposeDropped, permissionDelta, hasAnyImpact }
}

export function buildActionPlan(input: {
  readOnly: boolean
  writeProblem: string
  previewState: 'idle' | 'loading' | 'ready' | 'error'
  previewError: string
  previewCanSave: boolean
  busyStep: null | 'saving' | 'confirming' | 'withdrawing'
  selectionCount: number
  hasPendingWrite: boolean
  blockingEvidenceCount: number
  confirmableCount: number
  pendingCount: number
  alreadyConfirmedCount: number
  sharedBlockedByPreservation: boolean
}): ActionPlan {
  if (input.readOnly) {
    return {
      blockingReason: '许可视图只读，仅支持查看、筛选和定位。',
      progressText: null,
      primaryAction: { kind: 'none', label: '确认', disabled: true, reason: '许可视图只读。', confirmCount: 0 },
      saveOnlyAction: { visible: false, label: '仅保存', disabled: true, reason: '许可视图只读。' },
      summaryText: input.selectionCount ? `已选 ${input.selectionCount} 项（只读查看）` : '请选择对象查看核对资料。',
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.busyStep) {
    const progressText = input.busyStep === 'saving' ? '正在保存核对资料…'
      : input.busyStep === 'confirming' ? '正在提交服务端确认…'
      : '正在撤回确认并保存…'
    return {
      blockingReason: null,
      progressText,
      primaryAction: { kind: 'none', label: progressText, disabled: true, reason: progressText, confirmCount: 0 },
      saveOnlyAction: { visible: input.hasPendingWrite, label: '仅保存', disabled: true, reason: progressText },
      summaryText: progressText,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.writeProblem) {
    return {
      blockingReason: input.writeProblem,
      progressText: null,
      primaryAction: { kind: 'none', label: '确认', disabled: true, reason: input.writeProblem, confirmCount: 0 },
      saveOnlyAction: { visible: input.hasPendingWrite, label: '仅保存', disabled: true, reason: input.writeProblem },
      summaryText: input.writeProblem,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.selectionCount === 0) {
    const reason = '请选择核对对象。'
    return {
      blockingReason: null,
      progressText: null,
      primaryAction: { kind: 'none', label: '确认', disabled: true, reason, confirmCount: 0 },
      saveOnlyAction: { visible: false, label: '仅保存', disabled: true, reason },
      summaryText: reason,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.blockingEvidenceCount > 0) {
    const reason = '存在未补齐的证据字段，请先补齐、清除此条或恢复原值。'
    return {
      blockingReason: reason,
      progressText: null,
      primaryAction: {
        kind: input.hasPendingWrite ? 'save_and_confirm' : 'confirm',
        label: input.hasPendingWrite ? '保存并确认' : '确认',
        disabled: true,
        reason,
        confirmCount: 0,
      },
      saveOnlyAction: { visible: true, label: '仅保存', disabled: true, reason },
      summaryText: reason,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.previewState === 'loading' || input.previewState === 'idle') {
    const progressText = '正在校验待保存稿与影响范围…'
    return {
      blockingReason: null,
      progressText,
      primaryAction: { kind: 'none', label: '校验中…', disabled: true, reason: progressText, confirmCount: 0 },
      saveOnlyAction: { visible: input.hasPendingWrite, label: '仅保存', disabled: true, reason: progressText },
      summaryText: progressText,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (input.previewState === 'error') {
    const reason = input.previewError || '服务端校验预览失败，请重试校验后再写入。'
    return {
      blockingReason: reason,
      progressText: null,
      primaryAction: { kind: 'none', label: '确认', disabled: true, reason, confirmCount: 0 },
      saveOnlyAction: { visible: input.hasPendingWrite, label: '仅保存', disabled: true, reason },
      summaryText: reason,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  if (!input.previewCanSave) {
    const reason = '整稿存在阻断保存的校验问题，请先处理诊断项。'
    return {
      blockingReason: reason,
      progressText: null,
      primaryAction: { kind: 'none', label: '确认', disabled: true, reason, confirmCount: 0 },
      saveOnlyAction: { visible: input.hasPendingWrite, label: '仅保存', disabled: true, reason },
      summaryText: reason,
      canSaveOnly: false,
      canPrimary: false,
    }
  }

  // Preview is ready and canSave is true.
  const canSaveOnly = input.hasPendingWrite
  if (input.confirmableCount > 0) {
    const summaryParts = [`可确认 ${input.confirmableCount} 项`]
    if (input.pendingCount > 0) summaryParts.push(`待处理 ${input.pendingCount} 项`)
    if (input.alreadyConfirmedCount > 0) summaryParts.push(`已核 ${input.alreadyConfirmedCount} 项`)
    if (input.hasPendingWrite) {
      return {
        blockingReason: null,
        progressText: null,
        primaryAction: {
          kind: 'save_and_confirm',
          label: `保存并确认 ${input.confirmableCount} 项`,
          disabled: false,
          reason: null,
          confirmCount: input.confirmableCount,
        },
        saveOnlyAction: { visible: true, label: '仅保存', disabled: false, reason: null },
        summaryText: summaryParts.join(' · '),
        canSaveOnly: true,
        canPrimary: true,
      }
    }
    return {
      blockingReason: null,
      progressText: null,
      primaryAction: {
        kind: 'confirm',
        label: `确认 ${input.confirmableCount} 项`,
        disabled: false,
        reason: null,
        confirmCount: input.confirmableCount,
      },
      saveOnlyAction: { visible: false, label: '仅保存', disabled: true, reason: null },
      summaryText: summaryParts.join(' · '),
      canSaveOnly: false,
      canPrimary: true,
    }
  }

  // confirmableCount === 0
  const allConfirmed = input.alreadyConfirmedCount === input.selectionCount && input.pendingCount === 0
  if (allConfirmed) {
    const preservationNote = input.sharedBlockedByPreservation && !input.hasPendingWrite
      ? '已有值已保留；如需替换请点击「修改此对象」。'
      : null
    const saveReason = input.hasPendingWrite
      ? null
      : preservationNote ?? '所选对象均已核对且无待保存变更。'
    return {
      blockingReason: null,
      progressText: null,
      primaryAction: {
        kind: 'none',
        label: '已核对',
        disabled: true,
        reason: preservationNote ?? '所选对象均已核对。',
        confirmCount: 0,
      },
      saveOnlyAction: {
        visible: input.hasPendingWrite,
        label: '仅保存',
        disabled: !input.hasPendingWrite,
        reason: saveReason,
      },
      summaryText: preservationNote ? `所选对象均已核对 · ${preservationNote}` : '所选对象均已核对。',
      canSaveOnly,
      canPrimary: false,
    }
  }

  // Has pending items, zero confirmable items
  const primaryReason = input.sharedBlockedByPreservation && !input.hasPendingWrite
    ? '已有值已保留，未覆盖对象原有字段；请点击「修改此对象」补充或调整后再确认。'
    : `尚无可确认对象（待处理 ${input.pendingCount} 项，请先处理缺项或依赖）。`
  const summaryParts = [`待处理 ${input.pendingCount} 项`]
  if (input.alreadyConfirmedCount > 0) summaryParts.push(`已核 ${input.alreadyConfirmedCount} 项`)
  if (input.sharedBlockedByPreservation && !input.hasPendingWrite) summaryParts.push('已有值已保留')

  return {
    blockingReason: null,
    progressText: null,
    primaryAction: {
      kind: input.hasPendingWrite ? 'save_and_confirm' : 'confirm',
      label: input.hasPendingWrite ? '保存并确认' : '确认',
      disabled: true,
      reason: primaryReason,
      confirmCount: 0,
    },
    saveOnlyAction: {
      visible: input.hasPendingWrite,
      label: '仅保存',
      disabled: !input.hasPendingWrite,
      reason: input.hasPendingWrite ? null : (input.sharedBlockedByPreservation
        ? '已有值已保留，当前无待保存差异；请点击「修改此对象」。'
        : '当前无待保存变更。'),
    },
    summaryText: summaryParts.join(' · '),
    canSaveOnly,
    canPrimary: false,
  }
}

export function buildCommitSnapshot(input: {
  token: number
  modelId: string
  generation: number
  revision: number
  digest: string
  selection: Set<string>
  previewDraft: Draft
  plan: ConfirmationPlanResult
  impact: ImpactSummary
  scope: Scope
  mappingSummary?: MappingSummary | null
  previewIssues?: Issue[]
}): CommitSnapshot {
  const mappingSummary = input.mappingSummary ?? null
  const rows = reviewObjects(input.previewDraft, mappingSummary, input.previewIssues)
  const byKey = new Map(rows.map(row => [reviewKey(row), row]))
  const selection = [...input.selection].filter(key => byKey.has(key)).sort()
  const confirm: Required<Confirm> = {
    mapping: [...input.plan.confirm.mapping].sort(),
    node: [...input.plan.confirm.node].sort(),
    edge: [...input.plan.confirm.edge].sort(),
  }
  const confirmTargets: ReviewRef[] = [
    ...confirm.mapping.map(id => ({ type: 'mapping' as const, id })),
    ...confirm.node.map(id => ({ type: 'node' as const, id })),
    ...confirm.edge.map(id => ({ type: 'edge' as const, id })),
  ]
  const plannedValues: Record<string, ReviewValues> = {}
  const dependencies: Record<string, { key: string; status: DependencyStatus }[]> = {}
  for (const key of selection) {
    const row = byKey.get(key)
    if (!row) continue
    plannedValues[key] = reviewValues(row.current)
    const deps = describeDependencies(row, rows, input.selection, input.plan.readyKeys, input.scope)
    dependencies[key] = flattenDependencies(deps)
  }
  const selectedErrorIssueKeys = (input.previewIssues ?? [])
    .filter(item => item.severity === 'error' && item.object_id &&
      (item.object_type === 'mapping' || item.object_type === 'node' || item.object_type === 'edge') &&
      input.selection.has(reviewKey({ type: item.object_type, id: item.object_id })))
    .map(item => `${item.object_type}:${item.object_id}:${item.code}`)
    .sort()
  return {
    token: input.token,
    modelId: input.modelId,
    generation: input.generation,
    revision: input.revision,
    digest: input.digest,
    selection,
    confirm,
    confirmTargets,
    plannedValues,
    dependencies,
    resetKeys: input.impact.willReset.map(item => reviewKey(item.ref)).sort(),
    droppedScopeKeys: input.impact.willDropScope.map(item => reviewKey(item.ref)).sort(),
    scopePurposeAfter: input.previewDraft.scope.purpose,
    scopeAfter: {
      purpose: input.previewDraft.scope.purpose,
      context: input.previewDraft.scope.context,
      as_of: input.previewDraft.scope.as_of,
      node_ids: [...input.previewDraft.scope.node_ids].sort(),
      edge_ids: [...input.previewDraft.scope.edge_ids].sort(),
      mapping_ids: [...input.previewDraft.scope.mapping_ids].sort(),
    },
    pendingTargets: input.plan.pending.map(item => ({ ref: { type: item.ref.type, id: item.ref.id }, reasons: [...item.reasons] })),
    alreadyConfirmedKeys: input.plan.alreadyConfirmed.map(item => reviewKey(item.ref)).sort(),
    mappingSummary,
    selectedErrorIssueKeys,
  }
}

function flattenDependencies(entries: DependencyEntry[]): { key: string; status: DependencyStatus }[] {
  const flat: { key: string; status: DependencyStatus }[] = []
  for (const entry of entries) {
    flat.push({ key: reviewKey(entry.ref), status: entry.status })
    flat.push(...flattenDependencies(entry.children))
  }
  return flat
}

export function comparePreConfirmSnapshot(
  snapshot: CommitSnapshot,
  savedBefore: Draft,
  step1Result: {
    working_copy: Draft
    revision: number
    device_sha256: string | null
    needs_reconcile: boolean
    issues: Issue[]
  },
): { ok: true } | { ok: false; diffs: string[] } {
  const diffs: string[] = []
  const after = step1Result.working_copy
  if (after.model_id !== snapshot.modelId) {
    diffs.push(`模型标识变化：预期 ${snapshot.modelId}，实际 ${after.model_id}`)
  }
  if (step1Result.device_sha256 !== snapshot.digest) {
    diffs.push('设备配置摘要在保存后发生变化，需重新对账。')
  }
  if (step1Result.needs_reconcile || step1Result.issues.some(issue => issue.code === 'BASELINE_MISSING')) {
    diffs.push('服务端要求设备对账或基线重建，已停止自动确认。')
  }
  if (step1Result.revision <= snapshot.revision) {
    diffs.push(`修订号未按预期递增：保存前 ${snapshot.revision}，保存后 ${step1Result.revision}`)
  }

  const selectionSet = new Set(snapshot.selection)
  const effectiveSummary = step1Result.device_sha256 === snapshot.digest ? snapshot.mappingSummary : null
  const afterRows = reviewObjects(after, effectiveSummary, step1Result.issues)
  const afterPlan = confirmationPlan(afterRows, selectionSet, after.scope)
  const afterErrorIssueKeys = step1Result.issues
    .filter(item => item.severity === 'error' && item.object_id &&
      (item.object_type === 'mapping' || item.object_type === 'node' || item.object_type === 'edge') &&
      selectionSet.has(reviewKey({ type: item.object_type, id: item.object_id })))
    .map(item => `${item.object_type}:${item.object_id}:${item.code}`)
    .sort()
  if (afterErrorIssueKeys.some(code => !snapshot.selectedErrorIssueKeys.includes(code))) {
    diffs.push('保存后回执新增阻断级错误或绑定异常，已停止自动确认。')
  }
  const afterConfirm: Required<Confirm> = {
    mapping: [...afterPlan.confirm.mapping].sort(),
    node: [...afterPlan.confirm.node].sort(),
    edge: [...afterPlan.confirm.edge].sort(),
  }
  for (const kind of ['mapping', 'node', 'edge'] as const) {
    if (!same(snapshot.confirm[kind], afterConfirm[kind])) {
      diffs.push(
        `可确认${objectKinds[kind]}集合变化：预期 [${snapshot.confirm[kind].join('、') || '无'}]，实际 [${afterConfirm[kind].join('、') || '无'}]`,
      )
    }
  }

  const afterByKey = new Map(afterRows.map(row => [reviewKey(row), row]))
  for (const key of snapshot.selection) {
    const afterRow = afterByKey.get(key)
    if (!afterRow) {
      diffs.push(`对象 ${key} 在保存后已不存在。`)
      continue
    }
    const actualValues = reviewValues(afterRow.current)
    if (!same(snapshot.plannedValues[key], actualValues)) {
      diffs.push(`${objectKinds[afterRow.type]} ${afterRow.label} (${afterRow.id}) 的核对资料与预览不一致。`)
    }
    const afterDeps = flattenDependencies(describeDependencies(afterRow, afterRows, selectionSet, afterPlan.readyKeys, after.scope))
    if (!same(snapshot.dependencies[key], afterDeps)) {
      diffs.push(`${objectKinds[afterRow.type]} ${afterRow.label} (${afterRow.id}) 的依赖状态与预览不一致。`)
    }
  }

  // Compare actual reset & scope contraction vs previewed impact
  const actualReset: string[] = []
  const actualDroppedScope: string[] = []
  const beforeScope = {
    mapping: new Set(savedBefore.scope.mapping_ids),
    node: new Set(savedBefore.scope.node_ids),
    edge: new Set(savedBefore.scope.edge_ids),
  }
  const afterScope = {
    mapping: new Set(after.scope.mapping_ids),
    node: new Set(after.scope.node_ids),
    edge: new Set(after.scope.edge_ids),
  }
  for (const row of reviewObjects(savedBefore)) {
    const key = reviewKey(row)
    const afterRow = afterByKey.get(key)
    if (row.current.review_status === 'confirmed' && afterRow?.current.review_status !== 'confirmed') {
      actualReset.push(key)
    }
    if (beforeScope[row.type].has(row.id) && !afterScope[row.type].has(row.id)) {
      actualDroppedScope.push(key)
    }
  }
  actualReset.sort()
  actualDroppedScope.sort()
  if (!same(snapshot.resetKeys, actualReset)) {
    diffs.push('保存后退回待核的对象集合与预览不一致。')
  }
  const actualScopeAfter = {
    purpose: after.scope.purpose,
    context: after.scope.context,
    as_of: after.scope.as_of,
    node_ids: [...after.scope.node_ids].sort(),
    edge_ids: [...after.scope.edge_ids].sort(),
    mapping_ids: [...after.scope.mapping_ids].sort(),
  }
  if (!same(snapshot.droppedScopeKeys, actualDroppedScope) ||
      snapshot.scopePurposeAfter !== after.scope.purpose ||
      !same(snapshot.scopeAfter, actualScopeAfter)) {
    const scopeParts: string[] = []
    if (snapshot.scopeAfter.purpose !== actualScopeAfter.purpose) {
      scopeParts.push(`用途 ${snapshot.scopeAfter.purpose} → ${actualScopeAfter.purpose}`)
    }
    if (snapshot.scopeAfter.context !== actualScopeAfter.context) {
      scopeParts.push(`工况 ${snapshot.scopeAfter.context} → ${actualScopeAfter.context}`)
    }
    if (snapshot.scopeAfter.as_of !== actualScopeAfter.as_of) {
      scopeParts.push(`基准日期 ${snapshot.scopeAfter.as_of} → ${actualScopeAfter.as_of}`)
    }
    if (!same(snapshot.scopeAfter.node_ids, actualScopeAfter.node_ids) ||
        !same(snapshot.scopeAfter.mapping_ids, actualScopeAfter.mapping_ids) ||
        !same(snapshot.scopeAfter.edge_ids, actualScopeAfter.edge_ids)) {
      scopeParts.push('纳入对象集合与预览不一致')
    }
    diffs.push(`保存后确认范围变化与预览不一致${scopeParts.length ? `（${scopeParts.join('；')}）` : ''}。`)
  }

  return diffs.length ? { ok: false, diffs } : { ok: true }
}

export function partitionReceipt(
  snapshot: CommitSnapshot,
  result: { revision: number; working_copy: Draft; issues: Issue[] },
): ReceiptPartition {
  const confirmed: ReviewRef[] = []
  const failed: { ref: ReviewRef; issues: Issue[] }[] = []
  for (const ref of snapshot.confirmTargets) {
    const persisted = reviewed(result.working_copy, ref.type, ref.id)
    if (persisted?.review_status === 'confirmed') {
      confirmed.push(ref)
    } else {
      const issues = result.issues.filter(issue => issue.object_type === ref.type && issue.object_id === ref.id)
      failed.push({ ref, issues })
    }
  }
  const skipped = snapshot.pendingTargets.map(item => ({ ref: item.ref, reasons: [...item.reasons] }))
  const attemptedCount = snapshot.confirmTargets.length + skipped.length
  return { revision: result.revision, confirmed, skipped, failed, attemptedCount }
}

export function parseReviewIssueTarget(draft: Draft, issue: Issue): ReviewIssueTarget | null {
  const kind = issue.object_type === 'node' || issue.object_type === 'edge' || issue.object_type === 'mapping'
    ? issue.object_type
    : null
  if (!kind || !issue.object_id) return null
  if (!reviewed(draft, kind, issue.object_id)) return null

  const parts = (issue.path || '').split('/').filter(Boolean).map(part => part.replaceAll('~1', '/').replaceAll('~0', '~'))
  const evidencePos = parts.indexOf('evidence')
  if (evidencePos >= 0) {
    const rawIndex = parts[evidencePos + 1]
    const evidenceIndex = rawIndex !== undefined && /^\d+$/.test(rawIndex) ? Number(rawIndex) : undefined
    const rawField = parts[evidencePos + 2]
    const evidenceField = rawField === 'source' || rawField === 'version_or_date' || rawField === 'locator'
      ? rawField
      : undefined
    return { ref: { type: kind, id: issue.object_id }, field: 'evidence', evidenceIndex, evidenceField }
  }

  const lastField = parts.findLast(part => !/^\d+$/.test(part))
  if (lastField === 'owner' || lastField === 'effective_from' || lastField === 'context') {
    return { ref: { type: kind, id: issue.object_id }, field: lastField }
  }
  if (lastField === 'review_status' || issue.code === 'EVIDENCE_MISSING' || issue.code === 'CONTEXT_MISMATCH' || issue.code === 'REVIEW_REQUIRED') {
    return {
      ref: { type: kind, id: issue.object_id },
      field: issue.code === 'CONTEXT_MISMATCH' ? 'context' : issue.code === 'EVIDENCE_MISSING' ? 'evidence' : undefined,
    }
  }
  return null
}

export function buildWithdrawDraft(draft: Draft, ref: ReviewRef): Draft {
  const copy = structuredClone(draft)
  const target = reviewed(copy, ref.type, ref.id)
  if (target) target.review_status = 'draft'
  return copy
}

export type SharedReviewV2 = SharedReview & { context?: string | null }

export function buildReviewCandidateV2(draft: DraftV2, selected: readonly ObjectKey[],
  shared: SharedReviewV2, overrides: ReadonlyMap<string, ObjectOverride>) {
  const index = indexV2(draft)
  const missing: ObjectKey[] = []
  const rows = canonicalKeys(selected).flatMap(key => {
    const entry = index.get(objectKeyId(key))
    if (!entry) {
      missing.push(key)
      return []
    }
    const override = overrides.get(objectKeyId(key))
    const metadata = planReviewMetadata(entry.row, key, draft.scope.context, shared, override, shared.context?.trim() ?? null)
    if (!entry.row.context && !override?.context && shared.context?.trim()) {
      metadata.values.context = shared.context.trim()
      metadata.sources.context = 'shared'
      metadata.fields = reviewChanges(entry.row, metadata.values)
    }
    return [{ key, ...metadata }]
  })
  const errors = rows.flatMap(row => row.evidenceErrors)
  const candidate = missing.length || errors.length ? null : applyReviewValuesV2(draft, rows)
  return { candidate, rows, missing, errors }
}

export function applyReviewValuesV2(draft: DraftV2, changes: { key: ObjectKey; values: ReviewValues }[]): DraftV2 {
  const copy = cloneDocument(draft)
  const index = indexV2(copy)
  for (const { key, values } of changes) {
    const row = index.get(objectKeyId(key))?.row
    if (!row) throw new Error('核对对象已不存在。')
    Object.assign(row, cloneDocument(editableReviewValues({ ...values, review_status: row.review_status })))
  }
  return copy
}

export function reviewObjectsV2(draft: DraftV2) {
  return publicationObjectsV2(draft).map(entry => ({
    ...entry,
    values: editableReviewValues(entry.row),
    status: entry.row.review_status,
  }))
}

function staticReviewProblems(draft: DraftV2, entry: ReturnType<typeof reviewObjectsV2>[number] | undefined) {
  if (!entry) return ['对象已不存在']
  const { row, key } = entry
  const problems: string[] = []
  if (!row.owner?.trim()) problems.push('缺责任人')
  const date = row.effective_from
  if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date) || date > draft.scope.as_of ||
      Number.isNaN(Date.parse(date)) || new Date(date).toISOString().slice(0, 10) !== date) {
    problems.push('生效日缺失、无效或晚于基准日期')
  }
  if (!row.context || row.context !== draft.scope.context) problems.push('对象适用工况不符')
  if (!row.evidence.length || row.evidence.some(item => !evidenceComplete(item))) problems.push('证据不完整')
  if ('binding_status' in row && row.binding_status === 'pending') problems.push('节点待绑定')
  if (key.type === 'purpose_permission' && !entry.selectable) problems.push('父边未启用按用途许可')
  if ('binding_status' in row && row.binding_status === 'mapped' && !draft.mappings.some(map => map.node_id === row.node_id)) {
    problems.push('已映射节点缺设备映射')
  }
  return problems
}

const idsOf = (keys: readonly ObjectKey[]) => new Set(keys.map(objectKeyId))
const keysMatch = (a: readonly ObjectKey[], b: readonly ObjectKey[]) =>
  same(canonicalKeys(a).map(objectKeyId), canonicalKeys(b).map(objectKeyId))
const reviewValuesMatch = (a: DraftV2, b: DraftV2, keys: readonly ObjectKey[]) => {
  const left = indexV2(a)
  const right = indexV2(b)
  return keys.every(key => {
    const x = left.get(objectKeyId(key))
    const y = right.get(objectKeyId(key))
    return !!x && !!y && same(editableReviewValues(x.row), editableReviewValues(y.row))
  })
}

export function buildReviewPlanV2(input: {
  selected: readonly ObjectKey[]
  saved: DraftV2
  candidate: DraftV2
  effectiveKeys: ObjectKey[] | null | undefined
  editPreview?: ValidationState | null
}) {
  const { saved, candidate, effectiveKeys, editPreview } = input
  const S = canonicalKeys(input.selected)
  const rows = reviewObjectsV2(candidate)
  const index = new Map(rows.map(row => [objectKeyId(row.key), row]))
  const before = indexV2(saved)
  const proposed = editPreview?.validated_draft
  const preview = proposed?.schema_version === '2.0' ? indexV2(proposed) : null
  const effective = idsOf(effectiveKeys ?? [])
  const stillEffective = preview ? idsOf(editPreview?.effective_review_keys ?? []) : effective
  const C = S.filter(key => {
    const id = objectKeyId(key)
    return effective.has(id) && stillEffective.has(id) &&
      before.get(id)?.row.review_status === 'confirmed' &&
      (preview ?? index).get(id)?.row.review_status === 'confirmed' && index.has(id)
  })
  const confirmed = idsOf(C)
  const missing = S.filter(key => !confirmed.has(objectKeyId(key))).map(key => {
    const entry = index.get(objectKeyId(key))
    const problems = staticReviewProblems(candidate, entry)
    if (entry?.dependencies.some(dependency => !index.has(objectKeyId(dependency)))) problems.push('显式依赖缺失')
    return { key, problems }
  })
  return {
    S, C, P: missing.filter(row => !row.problems.length).map(row => row.key),
    waiting: missing.filter(row => row.problems.length),
    dependencies: S.map(key => ({
      key, dependencies: index.get(objectKeyId(key))?.dependencies ?? [],
    })),
  }
}

export type ReviewPlanV2 = ReturnType<typeof buildReviewPlanV2>
export type ReviewPartitionV2 = { accepted: ObjectKey[]; rejected: ObjectKey[]; skipped: ObjectKey[] }

export function partitionReviewV2(
  requested: readonly ObjectKey[], review: ReviewResult, result: DraftV2,
  previouslyEffective: readonly ObjectKey[], before?: DraftV2,
): ReviewPartitionV2 | null {
  if (!validKeyList(requested) || !validKeyList(review.confirmed_keys) || !validKeyList(review.rejected_confirm_keys)) return null
  const allowed = idsOf(requested)
  const accepted = idsOf(review.confirmed_keys)
  const rejected = idsOf(review.rejected_confirm_keys)
  const effective = idsOf(previouslyEffective)
  const index = indexV2(result)
  const prior = before && indexV2(before)
  for (const key of [...review.confirmed_keys, ...review.rejected_confirm_keys]) {
    const id = objectKeyId(key)
    if (!allowed.has(id) || !index.has(id) || (accepted.has(id) && rejected.has(id))) return null
    if (accepted.has(id) && (index.get(id)?.row.review_status !== 'confirmed' ||
        (effective.has(id) && prior?.get(id)?.row.review_status === 'confirmed'))) return null
  }
  const skipped = requested.filter(key => !accepted.has(objectKeyId(key)) && !rejected.has(objectKeyId(key)))
  if (skipped.some(key => {
    const id = objectKeyId(key)
    return !effective.has(id) || index.get(id)?.row.review_status !== 'confirmed' ||
      (prior && prior.get(id)?.row.review_status !== 'confirmed')
  })) return null
  return { accepted: canonicalKeys(review.confirmed_keys), rejected: canonicalKeys(review.rejected_confirm_keys),
    skipped: canonicalKeys(skipped) }
}

export function confirmPreviewPlanV2(plan: ReviewPlanV2, preview: ValidationState,
  saved: DraftV2, effective: readonly ObjectKey[]) {
  const { validated_draft: draft, review_result: review } = preview
  if (!preview.can_save || draft?.schema_version !== '2.0' || !review || draft.revision !== saved.revision) return null
  const partition = partitionReviewV2(plan.P, review, draft, effective, saved)
  if (!partition) return null
  const C = canonicalKeys([...plan.C, ...partition.skipped])
  const A = partition.accepted
  return {
    ...plan, C, P: canonicalKeys([...A, ...partition.rejected]), A, pending: partition.rejected,
    skipped: partition.skipped, N: A.length, T: A,
  }
}

export function compareReviewPlansV2(before: ReviewPlanV2, after: ReviewPlanV2) {
  return keysMatch(before.S, after.S) && keysMatch(before.C, after.C) && keysMatch(before.P, after.P) &&
    same(before.waiting, after.waiting) && same(before.dependencies, after.dependencies)
}

export function compareAfterSaveV2(expected: DraftV2, actual: DraftV2, selected: readonly ObjectKey[],
  expectedReview: ReviewResult, actualReview: ReviewResult) {
  const { revision: _er, updated_at: _et, ...expectedContent } = expected
  const { revision: _ar, updated_at: _at, ...actualContent } = actual
  return protectedFieldsMatch(expected, actual) && same(expectedContent, actualContent) &&
    reviewValuesMatch(expected, actual, selected) &&
    keysMatch(expectedReview.demoted_keys, actualReview.demoted_keys) &&
    keysMatch(expectedReview.removed_scope_only_keys, actualReview.removed_scope_only_keys) &&
    same(expectedReview.issues, actualReview.issues) &&
    same(expectedReview.permit_before, actualReview.permit_before) &&
    same(expectedReview.permit_after, actualReview.permit_after)
}

export function permissionChangesV2(before: PermitView[], after: PermitView[]) {
  return after.map(current => {
    const prior = before.find(view => view.view === current.view)
    const memberChanges = (left: string[], right: string[]) => ({
      added: right.filter(id => !left.includes(id)), removed: left.filter(id => !right.includes(id)),
    })
    function differences<T>(a: T[], b: T[], id: (row: T) => string) {
      const left = new Map(a.map(row => [id(row), row]))
      const right = new Map(b.map(row => [id(row), row]))
      return [...new Set([...left.keys(), ...right.keys()])].flatMap(key => {
        const before = left.get(key) ?? null
        const after = right.get(key) ?? null
        return same(before, after) ? [] : [{ before, after }]
      })
    }
    return {
      view: current.view,
      nodes: memberChanges(prior?.node_ids ?? [], current.node_ids),
      edges: memberChanges(prior?.edge_ids ?? [], current.edge_ids),
      decisions: differences(prior?.decisions ?? [], current.decisions, item => objectKeyId(item.key)),
      exits: differences(prior?.storage_exits ?? [], current.storage_exits,
        item => JSON.stringify([objectKeyId(item.owner_key), item.entry_key && objectKeyId(item.entry_key)])),
    }
  })
}

export function withdrawRequestV2(base: ExportRequest, key: ObjectKey, workingCopy?: DraftV2) {
  return { ...base, ...(workingCopy ? { working_copy: cloneDocument(workingCopy) } : {}), withdraw_keys: [key] }
}

export function withdrawalPlanV2(saved: DraftV2, withdrawal: ValidationState, key: ObjectKey, normal?: ValidationState) {
  const id = objectKeyId(key)
  const projected = withdrawal.validated_draft
  const review = withdrawal.review_result
  if (!withdrawal.can_save || projected?.schema_version !== '2.0' || !review ||
      indexV2(saved).get(id)?.row.review_status !== 'confirmed' || !idsOf(review.demoted_keys).has(id)) return null
  if (normal && (!normal.can_save || !normal.review_result || normal.validated_draft?.schema_version !== '2.0' ||
      normal.revision !== withdrawal.revision || normal.model_id !== withdrawal.model_id ||
      normal.device_sha256 !== withdrawal.device_sha256 || idsOf(normal.review_result.demoted_keys).has(id))) return null
  function impact(from: DraftV2, to: DraftV2, result: ReviewResult, permitsBefore: PermitView[],
    priorReview?: ReviewResult) {
    const right = indexV2(to)
    const remainingScope = idsOf(scopeKeysV2(to.scope))
    const priorScope = scopeKeysV2(from.scope)
    const oldDemoted = idsOf(priorReview?.demoted_keys ?? [])
    const oldRemoved = idsOf(priorReview?.removed_scope_only_keys ?? [])
    return {
      demoted: result.demoted_keys.filter(key => !oldDemoted.has(objectKeyId(key))),
      removed: result.removed_scope_only_keys.filter(key => !oldRemoved.has(objectKeyId(key))),
      deleted: [...indexV2(from).values()].filter(row => !right.has(objectKeyId(row.key))).map(row => row.key),
      scopeRemoved: priorScope.filter(key => !remainingScope.has(objectKeyId(key))),
      issues: result.issues,
      permits: permissionChangesV2(permitsBefore, result.permit_after),
    }
  }
  const ordinary = normal?.validated_draft?.schema_version === '2.0' ? normal.validated_draft : null
  return {
    key,
    existing: ordinary && normal?.review_result ?
      impact(saved, ordinary, normal.review_result, normal.review_result.permit_before) : null,
    withdrawal: impact(ordinary ?? saved, projected, review, normal?.review_result?.permit_after ?? review.permit_before,
      normal?.review_result ?? undefined),
  }
}
