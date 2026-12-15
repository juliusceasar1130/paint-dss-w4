import { useMemo, useState } from 'react'
import { Modal } from 'antd'
import type { ChangeEvent } from 'react'
import type { Evidence } from './contracts.generated'
import { objectKinds } from './model'
import type { Draft, Issue } from './model'
import {
  applyReviewValues, confirmationPlan, emptyEvidence, evidenceComplete, evidenceKey, evidenceLabel,
  pendingReviewSave, planReview, reusableEvidence, reviewChanges, reviewKey, reviewObjects, reviewValues,
} from './reviewPlan'
import type { ReviewOverrides, ReviewRef, ReviewValues, SharedReview } from './reviewPlan'
import { canEdit, isDirty, useSession } from './session'
import './reviewBatch.css'

const labels: Record<keyof ReviewValues, string> = {
  owner: '责任人', effective_from: '生效日期', context: '适用工况', evidence: '证据',
}
const evidenceFields = { source: '来源', version_or_date: '版本或日期', locator: '定位' } as const
const newShared = (): SharedReview => ({ owner: null, effective_from: null, evidence: emptyEvidence() })
type Session = ReturnType<typeof useSession.getState>
const stamp = ({ token, generation, revision, digest }: Session) => JSON.stringify([token, generation, revision, digest])

function valueLabel(value: ReviewValues[keyof ReviewValues]): string {
  return (Array.isArray(value) ? value.map(evidenceLabel).join('；') : value) || '未填写'
}

function EvidenceChoice({ records, value, change }: {
  records: ReturnType<typeof reusableEvidence>
  value: Evidence | undefined
  change: (evidence: Evidence | undefined) => void
}) {
  const [query, setQuery] = useState('')
  const key = value ? evidenceKey(value) : ''
  const filtered = [...records].filter(([id, record]) => id === key ||
    [evidenceLabel(record.evidence), ...record.references].some(text => text.toLowerCase().includes(query.trim().toLowerCase())))
  return <div className="review-evidence-choice">
    <label className="field"><span>搜索本模型已存证据</span>
      <input value={query} onChange={event => setQuery(event.target.value)} />
    </label>
    <label className="field"><span>选用已存证据</span>
      <select value={records.has(key) ? key : ''} onChange={event => change(records.get(event.target.value)?.evidence)}>
        <option value="">{filtered.length ? '选择证据' : '无匹配证据'}</option>
        {filtered.map(([id, record]) => <option key={id} value={id}>
          {evidenceLabel(record.evidence)} · 引用 {record.references.join('、')}
        </option>)}
      </select>
    </label>
  </div>
}

export function ReviewBatch({ draft, initial, readOnly, close, locate }: {
  draft: Draft; initial: ReviewRef | null; readOnly: boolean; close: () => void; locate: (ref: ReviewRef) => void
}) {
  const session = useSession()
  const [anchor, setAnchor] = useState(() => stamp(useSession.getState()))
  const [selection, setSelection] = useState(() => new Set(initial ? [reviewKey(initial)] : []))
  const [region, setRegion] = useState('')
  const [shared, setShared] = useState<SharedReview>(newShared)
  const [overrides, setOverrides] = useState<Record<string, ReviewOverrides>>({})
  const [outcome, setOutcome] = useState<{
    saved?: boolean; confirmed?: string[];
    skipped?: { ref: ReviewRef; reasons: string[] }[];
    failed?: { ref: ReviewRef; issues: Issue[] }[]
  }>({})
  const [error, setError] = useState('')
  const rows = useMemo(() => reviewObjects(draft), [draft])
  const reusable = useMemo(() => reusableEvidence(session.saved), [session.saved])
  const pendingSave = useMemo(() => pendingReviewSave(session.saved, draft), [session.saved, draft])
  const actual = confirmationPlan(rows, selection, draft.scope)
  const chosen = rows.filter(row => selection.has(reviewKey(row)))
  const changes = chosen.map(ref => {
    const values = planReview(ref.current, draft.scope, shared, overrides[reviewKey(ref)] ?? {})
    return { ref, values, fields: reviewChanges(ref.current, values) }
  })
  const differences = changes.filter(change => change.fields.length)
  const changesByKey = new Map(differences.map(change => [reviewKey(change.ref), change]))
  const projected = confirmationPlan(rows.map(row => {
    const change = changesByKey.get(reviewKey(row))
    return change ? { ...row, current: { ...change.values, review_status: 'draft' } } : row
  }), selection, draft.scope)
  const dependencies = new Map<string, ReviewRef>()
  for (const row of chosen) {
    for (const ref of row.dependencies) dependencies.set(reviewKey(ref), ref)
  }
  const visible = rows.filter(row => {
    const key = reviewKey(row)
    if (selection.has(key) || dependencies.has(key)) return true
    if (initial && !region) return false
    return region === '' || row.groups.includes(region)
  })
  const stale = stamp(session) !== anchor
  const dirty = isDirty(session)
  const scopeChanged = session.saved && (draft.scope.context !== session.saved.scope.context || draft.scope.as_of !== session.saved.scope.as_of)
  const allConflicts = session.conflict?.error.issues ?? []
  const writeProblem = readOnly ? '许可视图只读' : session.unknownSave || session.unknownWrite ? '写入结果待核，请关闭面板核对已存状态。' :
    session.conflict ? `存在修订或设备对账冲突。${allConflicts.map(issue => `${issue.message} ${issue.suggestion}`).join(' ')}` :
    session.needsReconcile ? '设备待对账，请处理后重新打开核对面板。' : scopeChanged ? '工况或基准日期已修改，请先保存并重新核对。' :
    !canEdit(session) && !session.busy ? '当前草稿暂不可写，请查看模型诊断。' :
    stale && !session.busy ? '草稿状态已变化，请重新打开面板核对选择。' : ''
  const incompleteShared = Object.values(shared.evidence).some(value => value.trim()) && !evidenceComplete(shared.evidence)
  const incompleteOverride = changes.some(({ ref }) => {
    const override = overrides[reviewKey(ref)]
    if (!override || (ref.current.evidence.length && !override.evidence) || override.locator === undefined) return false
    const evidence = override.evidenceChoice ?? shared.evidence
    return !evidenceComplete({ ...evidence, locator: override.locator })
  })
  const canWrite = !writeProblem && !session.busy && !stale && canEdit(session)
  const eligible = Object.entries(actual.confirm).flatMap(([type, ids]) => ids.map(id => ({ type, id } as ReviewRef)))
  const displayedPlan = readOnly ? actual : projected
  const skipped = chosen.flatMap(ref => {
    const reasons = displayedPlan.problems.get(reviewKey(ref))
    return reasons ? [{ ref, reasons }] : []
  })
  const readyCount = Object.values(displayedPlan.confirm).reduce((sum, ids) => sum + ids.length, 0)
  const doneCount = chosen.length - readyCount - skipped.length
  const canSave = canWrite && !!selection.size && !incompleteShared && !incompleteOverride && (dirty || !!differences.length)
  const canConfirm = canWrite && !dirty && !differences.length && !incompleteShared && !incompleteOverride && !!eligible.length

  function updateOverride(key: string, patch: ReviewOverrides) {
    setOverrides(current => ({ ...current, [key]: { ...current[key], ...patch } }))
  }

  function choose(key: string, checked: boolean) {
    setSelection(previous => {
      const next = new Set(previous)
      if (checked) next.add(key)
      else next.delete(key)
      return next
    })
  }

  function currentWrite() {
    const state = useSession.getState()
    return stamp(state) === anchor && canEdit(state) && !state.conflict && !state.needsReconcile ? state : null
  }

  async function saveDetails() {
    if (!canSave || !currentWrite()) return
    setError('')
    setOutcome({})
    if (differences.length) session.edit('批量编辑核对资料', model => applyReviewValues(model, differences))
    const edited = useSession.getState()
    setAnchor(stamp(edited))
    const saved = await edited.save()
    const state = useSession.getState()
    if (state.token !== session.token) return
    if (!saved) {
      setError(state.notice || '保存未完成，请查看模型诊断。')
      if (state.generation === edited.generation + 1 && state.revision === edited.revision) setAnchor(stamp(state))
      return
    }
    setAnchor(stamp(state))
    setShared(newShared())
    setOverrides({})
    setOutcome({ saved: true })
  }

  async function submitConfirmation() {
    if (!canConfirm || !currentWrite()) return
    setError('')
    const submitted = useSession.getState()
    const confirmed = await submitted.save(actual.confirm)
    const state = useSession.getState()
    if (state.token !== submitted.token) return
    if (!confirmed || !state.confirmationReceipt) {
      setError(state.notice || '确认未完成，请查看模型诊断。')
      if (state.generation === submitted.generation + 1 && state.revision === submitted.revision) setAnchor(stamp(state))
      return
    }
    setAnchor(stamp(state))
    const failed = state.confirmationReceipt.failed.map(({ type, id, issues }) => ({ ref: { type, id }, issues }))
    const rejected = new Set(failed.map(result => reviewKey(result.ref)))
    setOutcome({ confirmed: eligible.filter(ref => !rejected.has(reviewKey(ref))).map(ref => reviewKey(ref)), failed, skipped })
  }

  function editEvidence(field: keyof Evidence, event: ChangeEvent<HTMLInputElement>) {
    const value = event.target.value
    setShared(current => ({ ...current, evidence: { ...current.evidence, [field]: value } }))
  }

  function locateObject(ref: ReviewRef) {
    close()
    locate(ref)
  }

  return <Modal open title={initial ? '核对对象' : '批量核对'} width={880} onCancel={close}
    footer={<>
      {!readOnly && <div className="review-batch-footer" aria-live="polite">
        {!chosen.length ? '请选择要核对的对象。' : doneCount === chosen.length ? '所选对象均已核对。' :
          `${dirty || differences.length ? '保存后预计可提交' : '可提交'} ${readyCount} 项 · 缺项暂不提交 ${skipped.length} 项${doneCount ? ` · 已核 ${doneCount} 项` : ''}`}
        {skipped.length > 0 && <ul className="review-batch-blockers">
          {skipped.map(({ ref, reasons }) => <li key={reviewKey(ref)}>
            <button type="button" className="text-button" onClick={() => locateObject(ref)}>
              {objectKinds[ref.type]} {ref.id}
            </button><span>{reasons.join('、')}</span>
          </li>)}
        </ul>}
        {writeProblem && <p className="inline-alert">{writeProblem}</p>}
        {dirty && pendingSave.length > 0 && <details>
          <summary>保存将一并写入 {pendingSave.length} 项未存修改</summary>
          <ul className="review-batch-blockers">{pendingSave.map(({ label, reasons }) =>
            <li key={label}>{label} · {reasons.join('、')}</li>)}</ul>
        </details>}
      </div>}
      <button type="button" className="small-button" onClick={close}>关闭</button>
      {!readOnly && <>
        <button type="button" className="small-button" disabled={!canSave} onClick={() => { void saveDetails() }}>应用到所选并保存</button>
        <button type="button" className="primary-button" disabled={!canConfirm} onClick={() => { void submitConfirmation() }}>提交确认</button>
      </>}
    </>}>
    <div className="review-batch">
      <div className="review-batch-baseline">
        <span>本次适用工况 <strong>{draft.scope.context}</strong></span>
        <span>基准日期 <strong>{draft.scope.as_of}</strong></span>
      </div>
      <div className="review-batch-list-header">
        <label className="field"><span>工艺区域</span><select value={region} onChange={event => setRegion(event.target.value)}>
          <option value="">{initial ? '当前对象及依赖' : '全部区域'}</option>
          {draft.groups.map(group => <option key={group.group_id} value={group.group_id}>{group.name} · {group.group_id}</option>)}
        </select></label>
        <span>已选 {chosen.length} 项</span>
      </div>
      <div className="review-batch-objects" aria-label="核对对象列表">
        {visible.map(row => {
          const key = reviewKey(row)
          const checked = selection.has(key)
          return <label key={key} className="review-batch-object">
            <input type="checkbox" checked={checked} disabled={!!session.busy} onChange={event => choose(key, event.target.checked)} />
            <span>{objectKinds[row.type]} {row.label} <small>{row.id}</small></span>
            <small>{row.current.review_status === 'confirmed' ? '已核' : '待核'}{dependencies.has(key) ? ' · 依赖' : ''}</small>
          </label>
        })}
        {!visible.length && <p className="muted">此区域暂无核对对象。</p>}
      </div>
      {!readOnly && <fieldset className="review-batch-shared" disabled={!!session.busy || stale}>
        <legend>共用核对资料</legend>
        <div className="two-fields">
          <label className="field"><span>共用责任人</span><input value={shared.owner ?? ''}
            onChange={event => setShared({ ...shared, owner: event.target.value })} /></label>
          <label className="field"><span>共用生效日期</span><input type="date" value={shared.effective_from ?? ''}
            onChange={event => setShared({ ...shared, effective_from: event.target.value })} /></label>
        </div>
        {reusable.size > 0 && <EvidenceChoice records={reusable} value={shared.evidence}
          change={evidence => setShared({ ...shared, evidence: evidence ?? emptyEvidence() })} />}
        <div className="review-evidence-fields">{(Object.keys(evidenceFields) as (keyof Evidence)[]).map(field =>
          <label className="field" key={field}><span>共用证据{evidenceFields[field]}</span>
            <input value={shared.evidence[field]} onChange={event => editEvidence(field, event)} />
          </label>)}</div>
      </fieldset>}
      {changes.map(({ ref, values, fields }) => {
        const key = reviewKey(ref)
        const current = reviewValues(ref.current)
        const options = overrides[key] ?? {}
        const overridesEvidence = !current.evidence.length || options.evidence
        const problems = displayedPlan.problems.get(key) ?? []
        return <div className="review-batch-preview" key={key} aria-label={`${objectKinds[ref.type]} ${ref.id} 核对预览`}>
          <strong>{objectKinds[ref.type]} {ref.label} · {ref.id}</strong>
          <dl>{(Object.keys(labels) as (keyof ReviewValues)[]).map(field => <div key={field}>
            <dt>{labels[field]}</dt>
            <dd>{fields.includes(field) && !readOnly && <span className="review-batch-previous">{valueLabel(current[field])} → </span>}
              {valueLabel(readOnly ? current[field] : values[field])}</dd>
          </div>)}</dl>
          {!readOnly && <details>
            <summary>调整此对象</summary>
            <fieldset className="review-batch-overrides" disabled={!!session.busy || stale}>
              {(Object.keys(labels) as (keyof ReviewValues)[]).filter(field => field === 'evidence' ? current.evidence.length > 0 : field === 'context' || !!current[field]).map(field =>
                <label key={field} className="simple-check"><input type="checkbox" checked={!!options[field]}
                  onChange={event => updateOverride(key, { [field]: event.target.checked })} />
                  {field === 'context' ? '填写本次适用工况' : `允许覆盖已有${labels[field]}`}</label>)}
              <div className="two-fields">
                {(!current.owner || options.owner) && <label className="field"><span>此对象责任人</span>
                  <input value={options.ownerValue ?? shared.owner ?? ''}
                    onChange={event => updateOverride(key, { ownerValue: event.target.value })} /></label>}
                {(!current.effective_from || options.effective_from) && <label className="field"><span>此对象生效日期</span>
                  <input type="date" value={options.effectiveFromValue ?? shared.effective_from ?? ''}
                    onChange={event => updateOverride(key, { effectiveFromValue: event.target.value })} /></label>}
              </div>
              {overridesEvidence && <>
                {reusable.size > 0 && <EvidenceChoice records={reusable} value={options.evidenceChoice}
                  change={evidenceChoice => updateOverride(key, { evidenceChoice, locator: undefined })} />}
                <label className="field"><span>此对象证据定位</span>
                  <input value={options.locator ?? options.evidenceChoice?.locator ?? shared.evidence.locator}
                    onChange={event => updateOverride(key, { locator: event.target.value })} /></label>
              </>}
            </fieldset>
          </details>}
          {problems.length > 0 && <div className="review-batch-problem"><span>{problems.join('、')}</span>
            <button type="button" className="text-button" onClick={() => locateObject(ref)}>定位对象</button></div>}
        </div>
      })}
      <div className="review-batch-status" aria-live="polite">
        {!!differences.length && <p>{differences.length} 项核对资料有变更，保存后可提交确认。</p>}
        {(incompleteShared || incompleteOverride) && <p className="inline-alert">请补齐所填证据的来源、版本或日期和定位，或清除该条输入。</p>}
        {error && <p className="inline-alert">{error}</p>}
        {outcome.saved && !stale && <p>已保存，待确认</p>}
        {outcome.confirmed && !stale && <>
          <p>已确认 {outcome.confirmed.length} 项，待处理 {(outcome.failed?.length ?? 0) + (outcome.skipped?.length ?? 0)} 项</p>
          {(outcome.skipped?.length || outcome.failed?.length) ? <p>缺项未提交 {outcome.skipped?.length ?? 0} 项，服务端未通过 {outcome.failed?.length ?? 0} 项</p> : null}
          {outcome.confirmed.map(key => {
            const row = actual.byKey.get(key)
            return row ? <p key={key}>已确认 · {objectKinds[row.type]} {row.label} · {row.id}</p> : null
          })}
          {outcome.failed?.map(({ ref, issues }) => <div key={reviewKey(ref)} className="review-batch-problem">
            <button type="button" className="text-button" onClick={() => locateObject(ref)}>
              待处理 · {objectKinds[ref.type]} {actual.byKey.get(reviewKey(ref))?.label ?? ref.id}
            </button>
            {issues.length ? issues.map((issue, index) => <p key={index}>{issue.code} · {issue.message} {issue.suggestion}</p>) : <p>服务端未确认此对象。</p>}
          </div>)}
          {outcome.skipped?.map(({ ref, reasons }) => <div key={reviewKey(ref)} className="review-batch-problem">
            <button type="button" className="text-button" onClick={() => locateObject(ref)}>
              未提交 · {objectKinds[ref.type]} {actual.byKey.get(reviewKey(ref))?.label ?? ref.id}
            </button><span>{reasons.join('、')}</span>
          </div>)}
        </>}
      </div>
    </div>
  </Modal>
}
