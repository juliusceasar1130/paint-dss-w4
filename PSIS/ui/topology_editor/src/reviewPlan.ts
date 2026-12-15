import type { Evidence } from './contracts.generated'
import { actionFor } from './history'
import { ancestors, objectKinds, reviewed, same } from './model'
import type { Confirm, Draft, ObjectRef, Reviewed, ReviewKind, Scope } from './model'

export type ReviewRef = { type: ReviewKind; id: string }
export type ReviewObject = ReviewRef & {
  label: string
  groups: string[]
  dependencies: ReviewRef[]
  bindingProblem?: string
  current: Reviewed
}
export type ReviewValues = Omit<Reviewed, 'review_status'>
export type SharedReview = Pick<ReviewValues, 'owner' | 'effective_from'> & { evidence: Evidence }
export type ReviewOverrides = Partial<Record<keyof ReviewValues, boolean>> & {
  ownerValue?: string
  effectiveFromValue?: string
  evidenceChoice?: Evidence
  locator?: string
}

export const reviewKey = (ref: ObjectRef) => JSON.stringify([ref.type, ref.id])
export const evidenceKey = ({ source, version_or_date, locator }: Evidence) => JSON.stringify([source, version_or_date, locator])
export const evidenceLabel = ({ source, version_or_date, locator }: Evidence) => `${source} · ${version_or_date} · ${locator}`
export const evidenceComplete = ({ source, version_or_date, locator }: Evidence) =>
  Boolean(source.trim() && version_or_date.trim() && locator.trim())
export const emptyEvidence = (): Evidence => ({ source: '', version_or_date: '', locator: '' })

export function reviewObjects(draft: Draft): ReviewObject[] {
  const nodes = new Map(draft.nodes.map(node => [node.node_id, node]))
  const groups = new Map(draft.nodes.map(node => [node.node_id, ancestors(draft.groups, node.group_id)]))
  const mappings = new Map<string, ReviewRef[]>()
  for (const row of draft.mappings) {
    const refs = mappings.get(row.node_id) ?? []
    refs.push({ type: 'mapping', id: row.mapping_id })
    mappings.set(row.node_id, refs)
  }
  return [
    ...draft.mappings.map((current): ReviewObject => ({
      type: 'mapping', id: current.mapping_id, label: current.process_area,
      current, groups: groups.get(current.node_id) ?? [], dependencies: [],
      bindingProblem: nodes.get(current.node_id)?.binding_status === 'mapped' ? undefined : '映射目标节点待绑定',
    })),
    ...draft.nodes.map((current): ReviewObject => ({
      type: 'node', id: current.node_id, label: current.name, current, groups: groups.get(current.node_id) ?? [],
      dependencies: mappings.get(current.node_id) ?? [],
      bindingProblem: current.binding_status === 'pending' ? '节点待绑定' : undefined,
    })),
    ...draft.edges.map((current): ReviewObject => ({
      type: 'edge', id: current.edge_id,
      label: `${nodes.get(current.from_id)?.name ?? current.from_id} → ${nodes.get(current.to_id)?.name ?? current.to_id}`,
      current, groups: [...new Set([...(groups.get(current.from_id) ?? []), ...(groups.get(current.to_id) ?? [])])],
      dependencies: [...new Set([current.from_id, current.to_id])].map(id => ({ type: 'node', id })),
    })),
  ]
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
  return { owner, effective_from, context, evidence }
}

export function planReview(current: Reviewed, scope: Scope, shared: SharedReview, overrides: ReviewOverrides): ReviewValues {
  const values = reviewValues(current)
  const owner = overrides.ownerValue ?? shared.owner
  const effectiveFrom = overrides.effectiveFromValue ?? shared.effective_from
  if (owner?.trim() && (!current.owner?.trim() || overrides.owner)) values.owner = owner.trim()
  if (effectiveFrom && (!current.effective_from || overrides.effective_from)) values.effective_from = effectiveFrom
  const evidence = overrides.evidenceChoice ?? shared.evidence
  const candidate = { ...evidence, locator: overrides.locator ?? evidence.locator }
  if ((!current.evidence.length || overrides.evidence) && evidenceComplete(candidate)) values.evidence = [candidate]
  const applyingDetails = Boolean(owner?.trim() || effectiveFrom || evidenceComplete(candidate))
  if (overrides.context || (applyingDetails && !current.context?.trim())) values.context = scope.context
  return values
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

export function confirmationPlan(objects: ReviewObject[], selection: Set<string>, scope: Scope) {
  const ready = new Set<string>()
  const problems = new Map<string, string[]>()
  const confirm: Required<Confirm> = { mapping: [], node: [], edge: [] }
  const byKey = new Map(objects.map(object => [reviewKey(object), object]))
  // The server resolves mapping → node → edge and accepts valid members of a batch independently.
  for (const object of objects) {
    const key = reviewKey(object)
    const missing = reviewProblems(object, reviewValues(object.current), scope)
    for (const dependency of object.dependencies) {
      const dependencyKey = reviewKey(dependency)
      if (!ready.has(dependencyKey)) {
        missing.push(`依赖未核 · ${objectKinds[dependency.type]} ${byKey.get(dependencyKey)?.label ?? dependency.id}`)
      }
    }
    if (!missing.length && (object.current.review_status === 'confirmed' || selection.has(key))) ready.add(key)
    if (!selection.has(key)) continue
    if (missing.length) problems.set(key, missing)
    else if (object.current.review_status !== 'confirmed') confirm[object.type].push(object.id)
  }
  return { confirm, problems, byKey }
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
