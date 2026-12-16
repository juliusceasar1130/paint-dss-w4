import { useEffect, useMemo, useRef, useState } from 'react'
import { Modal } from 'antd'
import type { ChangeEvent } from 'react'
import { api, ApiError } from './api'
import type { Validation } from './api'
import type { Evidence } from './contracts.generated'
import { objectKinds, reviewed } from './model'
import type { Draft, Issue } from './model'
import {
  buildActionPlan, buildCandidateDraft, buildCommitSnapshot, comparePreConfirmSnapshot,
  computeImpact, confirmationPlan, describeDependencies, emptyEvidence, evidenceBlank,
  evidenceComplete, evidenceFieldLabels, evidenceLabel, evidencePartial,
  formatMissingEvidence, hasObjectOverrideInput, hasPanelUnappliedInputs, initEvidenceRows,
  matchesRegion, missingDependenciesToAdd, missingEvidenceFields, partitionReceipt,
  pendingReviewSave, planObjectReview, reusableEvidence, reviewKey, reviewObjects,
  selectPendingInRegion, subtractImpact, UNGROUPED_REGION,
} from './reviewPlan'
import type {
  DependencyEntry, EvidenceRowDraft, ObjectOverride, PlannedObject, ReceiptPartition,
  ReviewIssueTarget, ReviewObject, ReviewRef, ReviewValues, SharedReview, ValueSource,
} from './reviewPlan'
import { canEdit, isDirty, useSession } from './session'
import { ImpactList, WithdrawModal } from './WithdrawModal'
import './reviewBatch.css'

export type ReviewPanelState = {
  token: number
  mode: 'single' | 'batch'
  anchorRef: ReviewRef | null
  minimized: boolean
  selection: string[]
  region: string
  shared: SharedReview
  overrides: Record<string, ObjectOverride>
  expandedKeys: string[]
  scrollTop: number
  focusTarget?: ReviewIssueTarget & { seq: number }
  lastBatchAddNotice?: string
  sessionChangeNotice?: string
  minimizedSnapshot?: { revision: number | null; items: Record<string, string> }
}

export const newSharedReview = (): SharedReview => ({
  owner: null,
  effective_from: null,
  evidence: emptyEvidence(),
})

export function createReviewPanelState(
  token: number,
  initial: ReviewRef | null,
  focusTarget?: ReviewIssueTarget,
): ReviewPanelState {
  const initialKey = initial ? reviewKey(initial) : null
  return {
    token,
    mode: initial ? 'single' : 'batch',
    anchorRef: initial,
    minimized: false,
    selection: initialKey ? [initialKey] : [],
    region: '',
    shared: newSharedReview(),
    overrides: {},
    expandedKeys: initialKey ? [initialKey] : [],
    scrollTop: 0,
    focusTarget: focusTarget ? { ...focusTarget, seq: 1 } : undefined,
  }
}

type PanelOutcome =
  | { kind: 'none' }
  | { kind: 'saved'; revision: number; selectionKey: string }
  | { kind: 'saved_confirm_aborted'; revision: number; diffs: string[]; selectionKey: string }
  | { kind: 'saved_confirm_failed'; revision: number; unknown: boolean; message: string; selectionKey: string }
  | { kind: 'confirmed'; revision: number; receipt: ReceiptPartition; selectionKey: string }

const fieldLabels: Record<keyof ReviewValues, string> = {
  owner: '责任人',
  effective_from: '生效日期',
  context: '适用工况',
  evidence: '证据',
}
const sourceLabels: Record<ValueSource, string> = {
  existing: '沿用已有',
  shared: '共用资料',
  override: '单独修改',
  empty: '未填写',
}

function valueText(value: ReviewValues[keyof ReviewValues]): string {
  return (Array.isArray(value) ? value.map(evidenceLabel).join('；') : value) || '未填写'
}

function EvidencePicker({ records, onPick, label = '选用已有证据' }: {
  records: ReturnType<typeof reusableEvidence>
  onPick: (evidence: Evidence) => void
  label?: string
}) {
  const [query, setQuery] = useState('')
  const filtered = [...records].filter(([, record]) => {
    const q = query.trim().toLowerCase()
    if (!q) return true
    return [evidenceLabel(record.evidence), ...record.references].some(text => text.toLowerCase().includes(q))
  })
  return <div className="review-evidence-choice">
    <label className="field"><span>搜索本模型已存证据</span>
      <input value={query} placeholder="按来源、版本、定位或引用对象筛选"
        onChange={event => setQuery(event.target.value)} />
    </label>
    <label className="field"><span>{label}</span>
      <select value="" onChange={event => {
        const picked = records.get(event.target.value)?.evidence
        if (picked) onPick({ ...picked })
      }}>
        <option value="">{filtered.length ? '选择已存证据' : '无匹配证据'}</option>
        {filtered.map(([id, record]) => <option key={id} value={id}>
          {evidenceLabel(record.evidence)} · 引用 {record.references.join('、')}
        </option>)}
      </select>
    </label>
  </div>
}

function DependencyTree({ entries, selection, readOnly, disabled, onAddOne }: {
  entries: DependencyEntry[]
  selection: Set<string>
  readOnly: boolean
  disabled: boolean
  onAddOne: (ref: ReviewRef) => void
}) {
  if (!entries.length) return null
  const badgeText = (status: DependencyEntry['status']) =>
    status === 'satisfied' ? '已满足'
      : status === 'batch_ready' ? '本批可满足'
      : status === 'binding_problem' ? '绑定异常'
      : '缺失'
  return <ul className="review-dep-tree">
    {entries.map(entry => {
      const key = reviewKey(entry.ref)
      const canAdd = !readOnly && !disabled && !selection.has(key) &&
        (entry.status === 'missing' || entry.status === 'binding_problem')
      return <li key={key}>
        <div className="review-dep-row">
          <span>
            {objectKinds[entry.ref.type]} <strong>{entry.label}</strong> <code>{entry.ref.id}</code>
          </span>
          <span className={`review-tag ${entry.status}`}>{badgeText(entry.status)}</span>
          <span className="muted">{entry.reason}</span>
          {canAdd && <button type="button" className="text-button" onClick={() => onAddOne(entry.ref)}>
            加入本次核对
          </button>}
        </div>
        {entry.children.length > 0 && <DependencyTree
          entries={entry.children} selection={selection} readOnly={readOnly}
          disabled={disabled} onAddOne={onAddOne}
        />}
      </li>
    })}
  </ul>
}

function ObjectReviewEditor({
  planned,
  previewRow,
  scopeContext,
  shared,
  override,
  reusable,
  dependencies,
  selection,
  isSingle,
  readOnly,
  disabled,
  focusField,
  onChangeOverride,
  onResetOverride,
  onAddDependency,
  onAddMissingDependencies,
  onLocateCanvas,
}: {
  planned: PlannedObject
  previewRow: ReviewObject | undefined
  scopeContext: string
  shared: SharedReview
  override: ObjectOverride | undefined
  reusable: ReturnType<typeof reusableEvidence>
  dependencies: DependencyEntry[]
  selection: Set<string>
  isSingle: boolean
  readOnly: boolean
  disabled: boolean
  focusField?: ReviewIssueTarget & { seq: number }
  onChangeOverride: (updater: (prev: ObjectOverride | undefined) => ObjectOverride | undefined) => void
  onResetOverride: () => void
  onAddDependency: (ref: ReviewRef) => void
  onAddMissingDependencies: (refs: ReviewRef[]) => void
  onLocateCanvas: (ref: ReviewRef) => void
}) {
  const { ref, values, fields, sources, preservedConflicts, evidenceErrors } = planned
  const current = ref.current
  const containerRef = useRef<HTMLDivElement | null>(null)
  const lastFocusedSeqRef = useRef(0)
  const [editingRowIds, setEditingRowIds] = useState<Set<string>>(() => new Set())
  const [showPicker, setShowPicker] = useState(false)
  const [confirmBatchDeps, setConfirmBatchDeps] = useState(false)
  const nextRowSeq = useRef(1)

  const rows: EvidenceRowDraft[] = useMemo(() => {
    if (override?.evidenceRows) return override.evidenceRows
    return initEvidenceRows(current)
  }, [override?.evidenceRows, current])
  const rowsRef = useRef(rows)
  rowsRef.current = rows
  const valuesRef = useRef(values)
  valuesRef.current = values

  const visibleRows = rows.filter(row => !row.removed)
  const missingDeps = useMemo(() => missingDependenciesToAdd(dependencies, selection), [dependencies, selection])
  const hasOverride = hasObjectOverrideInput(current, override)

  useEffect(() => {
    if (!focusField || focusField.ref.type !== ref.type || focusField.ref.id !== ref.id) return
    if (focusField.seq === lastFocusedSeqRef.current) return
    lastFocusedSeqRef.current = focusField.seq

    if (focusField.field === 'evidence') {
      const targetRow = rowsRef.current.find(row =>
        !row.removed && (
          (focusField.rowId && row.id === focusField.rowId) ||
          (focusField.evidenceIndex !== undefined && row.originIndex === focusField.evidenceIndex)
        ),
      )
      if (targetRow) {
        setEditingRowIds(prev => new Set(prev).add(targetRow.id))
      }
    }
    const timer = setTimeout(() => {
      const root = containerRef.current
      if (!root) return
      let target: HTMLElement | null = null
      if (focusField.field === 'evidence' && (focusField.rowId || focusField.evidenceIndex !== undefined)) {
        const rowEl = (focusField.rowId
          ? root.querySelector<HTMLElement>(`[data-evidence-row-id="${focusField.rowId}"]`)
          : null) ?? (focusField.evidenceIndex !== undefined
          ? root.querySelector<HTMLElement>(`[data-evidence-index="${focusField.evidenceIndex}"]`)
          : null)
        if (rowEl) {
          target = focusField.evidenceField
            ? rowEl.querySelector<HTMLElement>(`[data-evidence-field="${focusField.evidenceField}"]`)
            : rowEl.querySelector<HTMLElement>('input, select, textarea')
        }
      } else if (focusField.field) {
        target = root.querySelector<HTMLElement>(`[data-review-field="${focusField.field}"]`)
      } else {
        const curVals = valuesRef.current
        const firstMissing: keyof ReviewValues = !curVals.owner?.trim() ? 'owner'
          : !curVals.effective_from ? 'effective_from'
          : curVals.context !== scopeContext ? 'context'
          : !curVals.evidence.length ? 'evidence'
          : 'owner'
        target = root.querySelector<HTMLElement>(`[data-review-field="${firstMissing}"]`)
      }
      if (target) {
        target.focus()
        target.scrollIntoView({ block: 'nearest' })
      }
    }, 30)
    return () => clearTimeout(timer)
  }, [focusField, ref.type, ref.id, scopeContext])

  function ensureRows(prev: ObjectOverride | undefined): EvidenceRowDraft[] {
    return prev?.evidenceRows ? prev.evidenceRows.map(row => ({ ...row, evidence: { ...row.evidence } })) : initEvidenceRows(current)
  }

  function editRow(rowId: string, field: keyof Evidence, value: string) {
    onChangeOverride(prev => {
      const nextRows = ensureRows(prev)
      const target = nextRows.find(row => row.id === rowId)
      if (target) target.evidence = { ...target.evidence, [field]: value }
      return { ...prev, evidenceRows: nextRows }
    })
  }

  function removeRow(rowId: string) {
    onChangeOverride(prev => {
      const nextRows = ensureRows(prev)
      const index = nextRows.findIndex(row => row.id === rowId)
      if (index < 0) return prev
      if (nextRows[index].originIndex === null) nextRows.splice(index, 1)
      else nextRows[index] = { ...nextRows[index], removed: true }
      return { ...prev, evidenceRows: nextRows }
    })
    setEditingRowIds(prev => {
      const next = new Set(prev)
      next.delete(rowId)
      return next
    })
  }

  function restoreRow(rowId: string) {
    onChangeOverride(prev => {
      const nextRows = ensureRows(prev)
      const target = nextRows.find(row => row.id === rowId)
      if (target && target.originIndex !== null && current.evidence[target.originIndex]) {
        target.evidence = { ...current.evidence[target.originIndex] }
        target.removed = false
      }
      return { ...prev, evidenceRows: nextRows }
    })
  }

  function addBlankRow() {
    const id = `new-${nextRowSeq.current++}`
    onChangeOverride(prev => {
      const nextRows = ensureRows(prev)
      nextRows.push({ id, originIndex: null, evidence: emptyEvidence() })
      return { ...prev, evidenceRows: nextRows }
    })
    setEditingRowIds(prev => new Set(prev).add(id))
  }

  function appendPickedEvidence(picked: Evidence) {
    const id = `new-${nextRowSeq.current++}`
    onChangeOverride(prev => {
      const nextRows = ensureRows(prev)
      const blankIndex = nextRows.findIndex(row => row.originIndex === null && !row.removed && evidenceBlank(row.evidence))
      if (blankIndex >= 0) {
        nextRows[blankIndex] = { ...nextRows[blankIndex], evidence: { ...picked } }
      } else {
        nextRows.push({ id, originIndex: null, evidence: { ...picked } })
      }
      return { ...prev, evidenceRows: nextRows }
    })
    setShowPicker(false)
  }

  const ownerInputValue = override?.owner
    ? (override.owner.kind === 'clear' ? '' : override.owner.value)
    : (values.owner ?? '')
  const effectiveFromInputValue = override?.effective_from
    ? (override.effective_from.kind === 'clear' ? '' : override.effective_from.value)
    : (values.effective_from ?? '')
  const showQuickLocator = !isSingle && current.evidence.length === 0 && !override?.evidenceRows?.some(row => !row.removed && !evidenceBlank(row.evidence))

  return <div className="review-object-editor" ref={containerRef}
    aria-label={`${objectKinds[ref.type]} ${ref.id} 核对编辑`}>
    <div className="review-editor-head">
      <div className="review-editor-meta">
        <span>草稿状态：<strong>{current.review_status === 'confirmed' ? '已核' : '待核'}</strong></span>
        {previewRow && previewRow.current.review_status !== current.review_status && (
          <span className="review-tag warn">
            保存后将变为 {previewRow.current.review_status === 'confirmed' ? '已核' : '待核'}
          </span>
        )}
        {ref.bindingProblem && <span className="review-tag binding_problem">{ref.bindingProblem}</span>}
      </div>
      <div className="review-editor-head-actions">
        <button type="button" className="text-button" onClick={() => onLocateCanvas(ref)}>
          {ref.bindingProblem ? '去画布/设备目录处理' : '在画布查看'}
        </button>
        {!readOnly && hasOverride && <button type="button" className="text-button" disabled={disabled}
          onClick={onResetOverride}>恢复默认</button>}
      </div>
    </div>

    {dependencies.length > 0 && <div className="review-dep-section">
      <div className="review-dep-header">
        <strong>依赖对象（映射 → 节点 → 连线）</strong>
        {!readOnly && !disabled && missingDeps.length > 0 && !confirmBatchDeps && (
          <button type="button" className="text-button" onClick={() => setConfirmBatchDeps(true)}>
            {isSingle ? '加入本次核对' : `查看可加入的 ${missingDeps.length} 项缺失依赖`}
          </button>
        )}
      </div>
      <DependencyTree entries={dependencies} selection={selection} readOnly={readOnly}
        disabled={disabled} onAddOne={onAddDependency} />
      {confirmBatchDeps && missingDeps.length > 0 && <div className="review-dep-confirm" role="region" aria-label="确认加入缺失依赖">
        <p>将把以下 {missingDeps.length} 项依赖加入本次核对（仅选中，不自动写入或确认）：</p>
        <ul>
          {missingDeps.map(dep => <li key={reviewKey(dep.ref)}>
            {objectKinds[dep.ref.type]} <strong>{dep.label}</strong> <code>{dep.ref.id}</code>
          </li>)}
        </ul>
        <div className="modal-actions">
          <button type="button" className="small-button" onClick={() => setConfirmBatchDeps(false)}>取消</button>
          <button type="button" className="small-button" onClick={() => {
            onAddMissingDependencies(missingDeps.map(item => item.ref))
            setConfirmBatchDeps(false)
          }}>确认加入本次核对</button>
        </div>
      </div>}
    </div>}

    <dl className="review-diff-list">
      {(['owner', 'effective_from', 'context', 'evidence'] as const).map(field => <div key={field}>
        <dt>{fieldLabels[field]}</dt>
        <dd>
          {fields.includes(field) && !readOnly && (
            <span className="review-batch-previous">{valueText(current[field])} → </span>
          )}
          <span>{valueText(readOnly ? current[field] : values[field])}</span>
          <span className={`review-source-tag ${sources[field]}`}>{sourceLabels[sources[field]]}</span>
          {!readOnly && preservedConflicts.includes(field) && (
            <span className="review-tag warn">已有值已保留</span>
          )}
        </dd>
      </div>)}
    </dl>

    {!readOnly && <fieldset className="review-editor-fields" disabled={disabled}>
      <div className="two-fields">
        <div className="field">
          <div className="field-label-row">
            <label htmlFor={`owner-${ref.type}-${ref.id}`}>责任人</label>
            <span className="field-inline-actions">
              {!isSingle && preservedConflicts.includes('owner') && shared.owner?.trim() && (
                <button type="button" className="text-button" onClick={() => onChangeOverride(prev => ({
                  ...prev, owner: { kind: 'set', value: shared.owner!.trim() },
                }))}>使用共用值</button>
              )}
              {current.owner?.trim() && override?.owner?.kind !== 'clear' && (
                <button type="button" className="text-button" onClick={() => onChangeOverride(prev => ({
                  ...prev, owner: { kind: 'clear' },
                }))}>清空</button>
              )}
              {override?.owner && <button type="button" className="text-button" onClick={() => onChangeOverride(prev => {
                if (!prev) return prev
                const { owner: _, ...rest } = prev
                return rest
              })}>恢复</button>}
            </span>
          </div>
          <input
            id={`owner-${ref.type}-${ref.id}`}
            data-review-field="owner"
            aria-label="责任人"
            value={ownerInputValue}
            onChange={event => {
              const nextVal = event.target.value
              onChangeOverride(prev => {
                if (!nextVal.trim()) {
                  if (current.owner?.trim()) return { ...prev, owner: { kind: 'clear' } }
                  if (!prev) return prev
                  const { owner: _, ...rest } = prev
                  return rest
                }
                return { ...prev, owner: { kind: 'set', value: nextVal } }
              })
            }}
          />
        </div>

        <div className="field">
          <div className="field-label-row">
            <label htmlFor={`eff-${ref.type}-${ref.id}`}>生效日期</label>
            <span className="field-inline-actions">
              {!isSingle && preservedConflicts.includes('effective_from') && shared.effective_from && (
                <button type="button" className="text-button" onClick={() => onChangeOverride(prev => ({
                  ...prev, effective_from: { kind: 'set', value: shared.effective_from! },
                }))}>使用共用值</button>
              )}
              {current.effective_from && override?.effective_from?.kind !== 'clear' && (
                <button type="button" className="text-button" onClick={() => onChangeOverride(prev => ({
                  ...prev, effective_from: { kind: 'clear' },
                }))}>清空</button>
              )}
              {override?.effective_from && <button type="button" className="text-button" onClick={() => onChangeOverride(prev => {
                if (!prev) return prev
                const { effective_from: _, ...rest } = prev
                return rest
              })}>恢复</button>}
            </span>
          </div>
          <input
            id={`eff-${ref.type}-${ref.id}`}
            data-review-field="effective_from"
            aria-label="生效日期"
            type="date"
            value={effectiveFromInputValue}
            onChange={event => {
              const nextVal = event.target.value
              onChangeOverride(prev => {
                if (!nextVal) {
                  if (current.effective_from) return { ...prev, effective_from: { kind: 'clear' } }
                  if (!prev) return prev
                  const { effective_from: _, ...rest } = prev
                  return rest
                }
                return { ...prev, effective_from: { kind: 'set', value: nextVal } }
              })
            }}
          />
        </div>
      </div>

      <div className="review-context-row">
        <span>
          适用工况：<strong>{values.context || '未填写'}</strong>
          {current.context && current.context !== values.context && (
            <span className="muted">（原值：{current.context}）</span>
          )}
        </span>
        <span className="field-inline-actions">
          {values.context !== scopeContext && (
            <button type="button" className="small-button" data-review-field="context"
              onClick={() => onChangeOverride(prev => ({
                ...prev, context: { kind: 'set', value: scopeContext },
              }))}>使用本次工况</button>
          )}
          {override?.context && <button type="button" className="text-button" onClick={() => onChangeOverride(prev => {
            if (!prev) return prev
            const { context: _, ...rest } = prev
            return rest
          })}>恢复原工况</button>}
        </span>
      </div>

      <div className="review-evidence-section">
        <div className="field-label-row">
          <strong>证据（{values.evidence.length} 条有效）</strong>
          <span className="field-inline-actions">
            {!isSingle && preservedConflicts.includes('evidence') && evidenceComplete(shared.evidence) && (
              <button type="button" className="text-button" onClick={() => appendPickedEvidence(shared.evidence)}>
                追加共用证据
              </button>
            )}
            {reusable.size > 0 && <button type="button" className="text-button"
              onClick={() => setShowPicker(open => !open)}>选用已有证据</button>}
            <button type="button" className="text-button" data-review-field="evidence" onClick={addBlankRow}>添加证据</button>
          </span>
        </div>

        {showQuickLocator && <label className="field">
          <span>此对象证据定位（清空后回到继承状态）</span>
          <input
            aria-label="此对象证据定位"
            value={override?.locatorOverride ?? ''}
            placeholder={shared.evidence.locator ? `默认继承共用定位：${shared.evidence.locator}` : '输入单独定位'}
            onChange={event => {
              const nextLoc = event.target.value
              onChangeOverride(prev => {
                if (!nextLoc.trim()) {
                  if (!prev) return prev
                  const { locatorOverride: _, ...rest } = prev
                  return rest
                }
                return { ...prev, locatorOverride: nextLoc }
              })
            }}
          />
        </label>}

        {showPicker && reusable.size > 0 && (
          <EvidencePicker records={reusable} onPick={appendPickedEvidence} />
        )}

        {visibleRows.map((row, idx) => {
          const missing = (row.originIndex !== null || !evidenceBlank(row.evidence))
            ? missingEvidenceFields(row.evidence)
            : []
          const isEditing = editingRowIds.has(row.id) || row.originIndex === null || missing.length > 0
          const isModified = row.originIndex !== null && Boolean(current.evidence[row.originIndex]) &&
            JSON.stringify(current.evidence[row.originIndex]) !== JSON.stringify(row.evidence)
          return <div key={row.id} className="review-evidence-card"
            data-evidence-row-id={row.id}
            data-evidence-index={row.originIndex ?? idx}>
            <div className="review-evidence-card-head">
              <span>证据 {idx + 1}{row.originIndex === null ? '（新增）' : isModified ? '（已修改）' : ''}</span>
              <span className="field-inline-actions">
                {!isEditing && <button type="button" className="text-button" onClick={() => {
                  setEditingRowIds(prev => new Set(prev).add(row.id))
                }}>修改</button>}
                {isEditing && row.originIndex !== null && missing.length === 0 && <button type="button" className="text-button"
                  onClick={() => setEditingRowIds(prev => {
                    const next = new Set(prev)
                    next.delete(row.id)
                    return next
                  })}>收起</button>}
                {row.originIndex !== null && isModified && <button type="button" className="text-button"
                  onClick={() => restoreRow(row.id)}>恢复原值</button>}
                <button type="button" className="text-button danger" onClick={() => removeRow(row.id)}>
                  {row.originIndex === null ? '清除此条' : '移除'}
                </button>
              </span>
            </div>
            {!isEditing ? (
              <p className="review-evidence-summary">{evidenceLabel(row.evidence)}</p>
            ) : (
              <div className="review-evidence-fields">
                {(['source', 'version_or_date', 'locator'] as const).map(field => <label className="field" key={field}>
                  <span>{evidenceFieldLabels[field]}</span>
                  <input
                    data-evidence-field={field}
                    aria-label={`证据 ${idx + 1} ${evidenceFieldLabels[field]}`}
                    value={row.evidence[field]}
                    onChange={event => editRow(row.id, field, event.target.value)}
                  />
                </label>)}
              </div>
            )}
            {missing.length > 0 && <p className="inline-alert" role="alert">
              {formatMissingEvidence(missing)}。请补齐或点击「{row.originIndex === null ? '清除此条' : '恢复原值'}」{row.originIndex !== null ? '／「移除」' : ''}。
            </p>}
          </div>
        })}

        {visibleRows.length === 0 && !values.evidence.length && (
          <p className="muted">当前无有效证据（可保存为待核，确认前须补齐至少一条完整证据）。</p>
        )}

        {evidenceErrors.filter(err => err.source !== 'row').map((err, i) => (
          <p key={i} className="inline-alert" role="alert">{err.message}</p>
        ))}
      </div>
    </fieldset>}
  </div>
}

export function ReviewBatch({
  draft,
  panelState,
  setPanelState,
  readOnly,
  close,
  minimizeAndLocate,
  onVerifyWrite,
}: {
  draft: Draft
  panelState: ReviewPanelState
  setPanelState: React.Dispatch<React.SetStateAction<ReviewPanelState | null>>
  readOnly: boolean
  close: () => void
  minimizeAndLocate: (ref: ReviewRef) => void
  onVerifyWrite?: () => void
}) {
  const session = useSession()
  const dirty = isDirty(session)
  const bodyRef = useRef<HTMLDivElement | null>(null)
  const mountedRef = useRef(true)
  const closedDuringCommitRef = useRef(false)
  const submittingRef = useRef(false)
  const previewSeqRef = useRef(0)
  const previewCacheRef = useRef(new Map<string, Validation>())
  const baselineCacheRef = useRef(new Map<string, Validation>())

  const [previewState, setPreviewState] = useState<'idle' | 'loading' | 'ready' | 'error'>('idle')
  const [previewValidation, setPreviewValidation] = useState<Validation | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [savedValidation, setSavedValidation] = useState<Validation | null>(null)
  const [currentDraftValidation, setCurrentDraftValidation] = useState<Validation | null>(null)
  const [previewRetry, setPreviewRetry] = useState(0)
  const [busyStep, setBusyStep] = useState<null | 'saving' | 'confirming' | 'withdrawing'>(null)
  const [outcome, setOutcome] = useState<PanelOutcome>({ kind: 'none' })
  const [submitError, setSubmitError] = useState('')
  const [showSharedPicker, setShowSharedPicker] = useState(false)
  const [discardPrompt, setDiscardPrompt] = useState(false)
  const [withdrawTarget, setWithdrawTarget] = useState<ReviewRef | null>(null)
  const [withdrawChoicePrompt, setWithdrawChoicePrompt] = useState<ReviewRef | null>(null)

  useEffect(() => {
    mountedRef.current = true
    closedDuringCommitRef.current = false
    return () => {
      mountedRef.current = false
      closedDuringCommitRef.current = true
    }
  }, [])

  // Restore scroll position when re-expanding from minimized state
  useEffect(() => {
    if (!panelState.minimized && bodyRef.current && panelState.scrollTop > 0) {
      bodyRef.current.scrollTop = panelState.scrollTop
    }
  }, [panelState.minimized, panelState.scrollTop])

  // Clear preview caches on revision / digest / token change
  useEffect(() => {
    previewCacheRef.current.clear()
    baselineCacheRef.current.clear()
  }, [session.token, session.revision, session.digest])

  const { mode, selection: selectionList, region, shared, overrides, expandedKeys, focusTarget } = panelState
  const selection = useMemo(() => new Set(selectionList), [selectionList])
  const expanded = useMemo(() => new Set(expandedKeys), [expandedKeys])
  const isSingle = mode === 'single'

  const rows = useMemo(
    () => reviewObjects(draft, session.validation?.mapping_summary),
    [draft, session.validation?.mapping_summary],
  )
  const rowsByKey = useMemo(() => new Map(rows.map(row => [reviewKey(row), row])), [rows])
  const reusable = useMemo(() => reusableEvidence(session.saved), [session.saved])
  const pendingSave = useMemo(() => pendingReviewSave(session.saved, draft), [session.saved, draft])

  // Chosen objects existing in current draft
  const chosen = useMemo(
    () => rows.filter(row => selection.has(reviewKey(row))),
    [rows, selection],
  )
  const plannedList = useMemo(
    () => chosen.map(row => planObjectReview(row, draft.scope, shared, overrides[reviewKey(row)])),
    [chosen, draft.scope, shared, overrides],
  )
  const plannedByKey = useMemo(
    () => new Map(plannedList.map(item => [reviewKey(item.ref), item])),
    [plannedList],
  )
  const differences = useMemo(
    () => plannedList.filter(item => item.fields.length > 0),
    [plannedList],
  )
  const blockingEvidenceErrors = useMemo(
    () => plannedList.flatMap(item => item.evidenceErrors),
    [plannedList],
  )
  const localErrorsByKey = useMemo(() => {
    const map = new Map<string, typeof blockingEvidenceErrors>()
    for (const err of blockingEvidenceErrors) {
      const key = reviewKey(err.ref)
      const list = map.get(key) ?? []
      list.push(err)
      map.set(key, list)
    }
    return map
  }, [blockingEvidenceErrors])
  const sharedBlockedByPreservation = useMemo(
    () => plannedList.some(item => item.preservedConflicts.length > 0),
    [plannedList],
  )

  const candidateDraft = useMemo(
    () => buildCandidateDraft(draft, plannedList),
    [draft, plannedList],
  )
  const hasPendingWrite = dirty || differences.length > 0
  const hasUnapplied = useMemo(
    () => hasPanelUnappliedInputs(draft, shared, overrides),
    [draft, shared, overrides],
  )
  const hasSelectedUnapplied = useMemo(
    () => hasPanelUnappliedInputs(draft, shared, overrides, selection),
    [draft, shared, overrides, selection],
  )

  const scopeChanged = Boolean(
    session.saved && (draft.scope.context !== session.saved.scope.context || draft.scope.as_of !== session.saved.scope.as_of),
  )
  const allConflicts = session.conflict?.error.issues ?? []
  const writeProblem = readOnly ? '' :
    session.unknownSave || session.unknownWrite
      ? `${session.unknownSaveStep === 'confirm' ? '确认' : session.unknownSaveStep === 'withdraw' ? '撤回' : '保存'}结果待核，请核对已存状态后再继续。`
      : session.conflict
        ? `存在修订或设备对账冲突。${allConflicts.map(issue => `${issue.message} ${issue.suggestion}`).join(' ')}`
      : session.needsReconcile
        ? '设备待对账，请先接纳待核副本并保存后重新核对。'
      : scopeChanged
        ? '工况或基准日期已修改，请先按原流程明确影响、保存并重新核对。'
      : !canEdit(session) && !session.busy
        ? '当前草稿暂不可写，请查看模型诊断。'
      : ''

  const inputSignature = useMemo(() => JSON.stringify([
    session.token, draft.model_id, session.generation, session.revision, session.digest,
    [...selection].sort(), candidateDraft,
  ]), [session.token, draft.model_id, session.generation, session.revision, session.digest, selection, candidateDraft])
  const inputSigRef = useRef(inputSignature)
  inputSigRef.current = inputSignature

  // Server preview effect (isolated from main canvas session.validation!)
  useEffect(() => {
    if (panelState.minimized || readOnly) return
    if (writeProblem || !chosen.length || blockingEvidenceErrors.length > 0 || session.revision === null || !session.digest) {
      setPreviewState('idle')
      setPreviewValidation(null)
      setPreviewError('')
      return
    }
    const token = session.token
    const generation = session.generation
    const revision = session.revision
    const digest = session.digest
    const savedSnapshot = session.saved

    const validResponse = (res: Validation) =>
      res.model_id === draft.model_id &&
      res.revision === revision &&
      res.device_sha256 === digest &&
      res.validated_draft !== null

    const cached = previewCacheRef.current.get(inputSignature)
    const savedCacheKey = `saved:${token}:${revision}:${digest}`
    const currentCacheKey = `current:${token}:${generation}:${revision}:${digest}`

    const seq = ++previewSeqRef.current
    if (cached) {
      setPreviewValidation(cached)
      setPreviewState('ready')
      setPreviewError('')
    } else {
      setPreviewValidation(null)
      setPreviewState('loading')
      setPreviewError('')
    }

    const fetchBaseline = async () => {
      let savedVal: Validation | null = baselineCacheRef.current.get(savedCacheKey) ?? null
      if (!savedVal && savedSnapshot) {
        if (!dirty && session.validation && validResponse(session.validation)) {
          savedVal = session.validation
        } else {
          savedVal = await api.validate({
            model_id: draft.model_id,
            working_copy: savedSnapshot,
            expected_revision: revision,
            expected_device_sha256: digest,
          }).then(res => validResponse(res) ? res : null).catch(() => null)
        }
        if (savedVal) baselineCacheRef.current.set(savedCacheKey, savedVal)
      }
      let currentVal: Validation | null = dirty
        ? (baselineCacheRef.current.get(currentCacheKey) ?? null)
        : savedVal
      if (dirty && !currentVal) {
        if (session.validation && validResponse(session.validation)) {
          currentVal = session.validation
        } else {
          currentVal = await api.validate({
            model_id: draft.model_id,
            working_copy: draft,
            expected_revision: revision,
            expected_device_sha256: digest,
          }).then(res => validResponse(res) ? res : null).catch(() => null)
        }
        if (currentVal) baselineCacheRef.current.set(currentCacheKey, currentVal)
      }
      return { savedVal, currentVal }
    }

    const run = async () => {
      try {
        const previewPromise = cached
          ? Promise.resolve(cached)
          : api.validate({
            model_id: draft.model_id,
            working_copy: candidateDraft,
            expected_revision: revision,
            expected_device_sha256: digest,
          })
        const [res, baselines] = await Promise.all([previewPromise, fetchBaseline()])
        const live = useSession.getState()
        if (seq !== previewSeqRef.current || inputSigRef.current !== inputSignature ||
            live.token !== token || live.generation !== generation ||
            live.revision !== revision || live.digest !== digest) {
          return
        }
        if (!validResponse(res)) {
          setPreviewValidation(null)
          setPreviewState('error')
          setPreviewError('服务端返回的校验稿为空或与当前修订／设备摘要不一致，已禁止写入，请重试校验。')
          return
        }
        if (!cached) {
          if (previewCacheRef.current.size > 20) previewCacheRef.current.clear()
          previewCacheRef.current.set(inputSignature, res)
        }
        setPreviewValidation(res)
        setSavedValidation(baselines.savedVal)
        setCurrentDraftValidation(baselines.currentVal)
        setPreviewState('ready')
        setPreviewError('')
      } catch (err) {
        const live = useSession.getState()
        if (seq !== previewSeqRef.current || inputSigRef.current !== inputSignature ||
            live.token !== token || live.generation !== generation) return
        setPreviewValidation(null)
        setPreviewState('error')
        const apiErr = err instanceof ApiError ? err : null
        setPreviewError(apiErr ? apiErr.message : '服务端校验预览失败，请重试。')
        if (apiErr?.status === 409) void live.validate()
      }
    }
    void run()
  }, [
    panelState.minimized, readOnly, writeProblem, chosen.length, blockingEvidenceErrors.length,
    inputSignature, candidateDraft, draft, dirty, session.token, session.generation,
    session.revision, session.digest, session.saved, session.validation, previewRetry,
  ])

  const effectiveDraft = readOnly
    ? draft
    : (previewState === 'ready' && previewValidation?.validated_draft ? previewValidation.validated_draft : candidateDraft)
  const effectiveSummary = readOnly
    ? session.validation?.mapping_summary
    : (previewState === 'ready' ? previewValidation?.mapping_summary : session.validation?.mapping_summary)
  const previewRows = useMemo(
    () => reviewObjects(effectiveDraft, effectiveSummary),
    [effectiveDraft, effectiveSummary],
  )
  const previewRowsByKey = useMemo(
    () => new Map(previewRows.map(row => [reviewKey(row), row])),
    [previewRows],
  )

  const plan = useMemo(
    () => confirmationPlan(previewRows, selection, effectiveDraft.scope, localErrorsByKey),
    [previewRows, selection, effectiveDraft.scope, localErrorsByKey],
  )

  const totalImpact = useMemo(
    () => computeImpact(session.saved, previewValidation, savedValidation, selection),
    [session.saved, previewValidation, savedValidation, selection],
  )
  const existingImpact = useMemo(
    () => dirty ? computeImpact(session.saved, currentDraftValidation, savedValidation, new Set()) : null,
    [dirty, session.saved, currentDraftValidation, savedValidation],
  )
  const addedImpact = useMemo(
    () => existingImpact ? subtractImpact(totalImpact, existingImpact) : totalImpact,
    [totalImpact, existingImpact],
  )

  const confirmableCount = plan.confirmKeys.size
  const pendingCount = plan.pending.length
  const alreadyConfirmedCount = plan.alreadyConfirmed.length

  const actionPlan = useMemo(() => buildActionPlan({
    readOnly,
    writeProblem,
    previewState,
    previewError,
    previewCanSave: previewValidation?.can_save ?? false,
    busyStep,
    selectionCount: chosen.length,
    hasPendingWrite,
    blockingEvidenceCount: blockingEvidenceErrors.length,
    confirmableCount,
    pendingCount,
    alreadyConfirmedCount,
    sharedBlockedByPreservation,
  }), [
    readOnly, writeProblem, previewState, previewError, previewValidation?.can_save, busyStep,
    chosen.length, hasPendingWrite, blockingEvidenceErrors.length, confirmableCount, pendingCount,
    alreadyConfirmedCount, sharedBlockedByPreservation,
  ])

  const locked = Boolean(busyStep || session.busy)

  function updatePanel(updater: (prev: ReviewPanelState) => ReviewPanelState) {
    setPanelState(prev => prev ? updater(prev) : prev)
  }

  function toggleSelection(key: string, checked: boolean) {
    if (locked) return
    updatePanel(prev => {
      const next = new Set(prev.selection)
      if (checked) next.add(key)
      else next.delete(key)
      return { ...prev, selection: [...next], lastBatchAddNotice: undefined }
    })
  }

  function handleSelectPendingInRegion() {
    if (locked) return
    const result = selectPendingInRegion(rows, selection, region, previewValidation?.validated_draft ?? null)
    updatePanel(prev => ({
      ...prev,
      selection: [...result.nextSelection],
      lastBatchAddNotice: result.added.length
        ? `本次新增 ${result.added.length} 项待核对象，共已选 ${result.totalSelected} 项。`
        : `当前区域没有可新增的待核对象（共已选 ${result.totalSelected} 项）。`,
    }))
  }

  function updateOverride(key: string, updater: (prev: ObjectOverride | undefined) => ObjectOverride | undefined) {
    if (locked) return
    updatePanel(prev => {
      const nextValue = updater(prev.overrides[key])
      const nextOverrides = { ...prev.overrides }
      if (!nextValue || Object.keys(nextValue).length === 0) delete nextOverrides[key]
      else nextOverrides[key] = nextValue
      return { ...prev, overrides: nextOverrides }
    })
  }

  function resetOverride(key: string) {
    if (locked) return
    updatePanel(prev => {
      const nextOverrides = { ...prev.overrides }
      delete nextOverrides[key]
      return { ...prev, overrides: nextOverrides }
    })
  }

  function toggleExpanded(key: string) {
    updatePanel(prev => {
      const next = new Set(prev.expandedKeys)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return { ...prev, expandedKeys: [...next] }
    })
  }

  function expandAndFocus(
    ref: ReviewRef,
    target?: keyof ReviewValues | Omit<ReviewIssueTarget, 'ref'>,
  ) {
    const key = reviewKey(ref)
    const normalized: Omit<ReviewIssueTarget, 'ref'> = typeof target === 'string'
      ? { field: target }
      : (target ?? {})
    updatePanel(prev => ({
      ...prev,
      expandedKeys: prev.expandedKeys.includes(key) ? prev.expandedKeys : [...prev.expandedKeys, key],
      focusTarget: { ref, ...normalized, seq: (prev.focusTarget?.seq ?? 0) + 1 },
    }))
  }

  function addDependenciesToBatch(refs: ReviewRef[]) {
    if (locked || !refs.length) return
    updatePanel(prev => {
      const nextSel = new Set(prev.selection)
      const nextExpanded = new Set(prev.expandedKeys)
      for (const ref of refs) {
        const key = reviewKey(ref)
        nextSel.add(key)
        nextExpanded.add(key)
      }
      return {
        ...prev,
        mode: 'batch',
        selection: [...nextSel],
        expandedKeys: [...nextExpanded],
        lastBatchAddNotice: `已将 ${refs.length} 项依赖加入本次核对，请核实后提交。`,
      }
    })
  }

  function requestClose() {
    if (locked) return
    if (!readOnly && hasUnapplied) {
      setDiscardPrompt(true)
      return
    }
    closedDuringCommitRef.current = true
    close()
  }

  function confirmDiscardAndClose() {
    setDiscardPrompt(false)
    closedDuringCommitRef.current = true
    close()
  }

  function handleMinimizeAndLocate(ref: ReviewRef) {
    const scrollTop = bodyRef.current?.scrollTop ?? 0
    const items: Record<string, string> = {}
    for (const key of panelState.selection) {
      const row = rowsByKey.get(key)
      if (row) items[key] = JSON.stringify(row.current)
    }
    updatePanel(prev => ({
      ...prev,
      minimized: true,
      scrollTop,
      minimizedSnapshot: { revision: session.revision, items },
    }))
    minimizeAndLocate(ref)
  }

  function requestWithdraw(ref: ReviewRef) {
    if (locked || readOnly) return
    if (hasUnapplied) {
      setWithdrawChoicePrompt(ref)
      return
    }
    setWithdrawTarget(ref)
  }

  async function executeSaveOnly(): Promise<{ ok: boolean; revision?: number }> {
    if (!actionPlan.canSaveOnly || submittingRef.current) return { ok: false }
    submittingRef.current = true
    setBusyStep('saving')
    setSubmitError('')
    try {
      const result = await session.commitWorkingCopy('编辑核对资料', candidateDraft, {
        history: true,
        step: 'save',
      })
      if (!mountedRef.current) return { ok: false }
      if (!result.ok) {
        if (result.stale) return { ok: false }
        setSubmitError(
          result.unknown
            ? '保存结果待核，请查询已存状态。'
            : (result.error?.message || useSession.getState().notice || '保存未完成，请查看模型诊断。'),
        )
        return { ok: false }
      }
      // Clear applied inputs for saved selection only; retain stashed overrides of unchecked objects
      const persistedKeys = new Set(reviewObjects(result.result.working_copy).map(reviewKey))
      const nextSelection = panelState.selection.filter(key => persistedKeys.has(key))
      updatePanel(prev => {
        const savedSel = new Set(prev.selection)
        const remainingOverrides = Object.fromEntries(
          Object.entries(prev.overrides).filter(([key]) => !savedSel.has(key) && persistedKeys.has(key)),
        )
        return {
          ...prev,
          shared: newSharedReview(),
          overrides: remainingOverrides,
          selection: prev.selection.filter(key => persistedKeys.has(key)),
          lastBatchAddNotice: undefined,
        }
      })
      setOutcome({
        kind: 'saved',
        revision: result.result.revision,
        selectionKey: JSON.stringify([...nextSelection].sort()),
      })
      return { ok: true, revision: result.result.revision }
    } finally {
      submittingRef.current = false
      if (mountedRef.current) setBusyStep(null)
    }
  }

  async function executePrimaryAction() {
    if (!actionPlan.canPrimary || submittingRef.current) return
    if (!previewValidation?.validated_draft || !session.saved || session.revision === null || !session.digest) return
    submittingRef.current = true
    setSubmitError('')

    const snapshot = buildCommitSnapshot({
      token: session.token,
      modelId: draft.model_id,
      generation: session.generation,
      revision: session.revision,
      digest: session.digest,
      selection,
      previewDraft: previewValidation.validated_draft,
      plan,
      impact: totalImpact,
      scope: previewValidation.validated_draft.scope,
      mappingSummary: previewValidation.mapping_summary,
      previewIssues: previewValidation.checklist.issues,
    })
    const savedBefore = session.saved
    const postSelectionKey = JSON.stringify([...selection].sort())

    try {
      if (actionPlan.primaryAction.kind === 'confirm') {
        // Clean draft -> single confirm PUT
        setBusyStep('confirming')
        const step = await session.commitWorkingCopy('', session.saved, {
          confirm: snapshot.confirm,
          history: false,
          step: 'confirm',
        })
        if (!mountedRef.current) return
        if (!step.ok) {
          if (step.stale) return
          setSubmitError(
            step.unknown
              ? '确认结果待核，请查询已存状态。'
              : (step.error?.message || useSession.getState().notice || '确认未通过，请查看模型诊断。'),
          )
          return
        }
        setOutcome({
          kind: 'confirmed',
          revision: step.result.revision,
          receipt: partitionReceipt(snapshot, step.result),
          selectionKey: postSelectionKey,
        })
        return
      }

      // Has pending writes -> Step 1 ordinary PUT, verify & compare, then Step 2 confirm PUT
      setBusyStep('saving')
      const expectedGenAfterStep1 = session.generation + 2
      const step1 = await session.commitWorkingCopy('编辑核对资料', candidateDraft, {
        history: true,
        step: 'save',
      })
      if (!mountedRef.current) return
      if (!step1.ok) {
        if (step1.stale) return
        setSubmitError(
          step1.unknown
            ? '保存结果待核，请查询已存状态（尚未发送确认请求）。'
            : (step1.error?.message || useSession.getState().notice || '保存未完成，已停止确认。'),
        )
        return
      }

      // Step 1 persisted -> clear applied inputs for saved selection only; retain stashed overrides of unchecked objects
      const persistedKeys = new Set(reviewObjects(step1.result.working_copy).map(reviewKey))
      const nextSelectionKey = JSON.stringify(panelState.selection.filter(key => persistedKeys.has(key)).sort())
      updatePanel(prev => {
        const savedSel = new Set(prev.selection)
        const remainingOverrides = Object.fromEntries(
          Object.entries(prev.overrides).filter(([key]) => !savedSel.has(key) && persistedKeys.has(key)),
        )
        return {
          ...prev,
          shared: newSharedReview(),
          overrides: remainingOverrides,
          selection: prev.selection.filter(key => persistedKeys.has(key)),
          lastBatchAddNotice: undefined,
        }
      })

      // Abort Step 2 if user closed panel or session shifted unexpectedly
      const liveAfterStep1 = useSession.getState()
      if (closedDuringCommitRef.current || !mountedRef.current ||
          liveAfterStep1.token !== snapshot.token ||
          liveAfterStep1.revision !== step1.result.revision ||
          liveAfterStep1.generation !== expectedGenAfterStep1) {
        return
      }

      // Mandatory pre-confirm comparison
      const check = comparePreConfirmSnapshot(snapshot, savedBefore, step1.result)
      if (!check.ok) {
        setOutcome({
          kind: 'saved_confirm_aborted',
          revision: step1.result.revision,
          diffs: check.diffs,
          selectionKey: nextSelectionKey,
        })
        return
      }

      // Step 2: confirm PUT using exact Step 1 working_copy, revision & device_sha256
      setBusyStep('confirming')
      const step2 = await liveAfterStep1.commitWorkingCopy('', step1.result.working_copy, {
        confirm: snapshot.confirm,
        history: false,
        step: 'confirm',
      })
      if (!mountedRef.current) return
      if (!step2.ok) {
        if (step2.stale) return
        setOutcome({
          kind: 'saved_confirm_failed',
          revision: step1.result.revision,
          unknown: step2.unknown,
          message: step2.unknown
            ? `已保存修订 ${step1.result.revision}，确认结果待核，请查询已存状态。`
            : (step2.error?.message || useSession.getState().notice || '确认未通过，请查看模型诊断。'),
          selectionKey: nextSelectionKey,
        })
        return
      }
      setOutcome({
        kind: 'confirmed',
        revision: step2.result.revision,
        receipt: partitionReceipt(snapshot, step2.result),
        selectionKey: nextSelectionKey,
      })
    } finally {
      submittingRef.current = false
      if (mountedRef.current) setBusyStep(null)
    }
  }

  function editSharedEvidence(field: keyof Evidence, event: ChangeEvent<HTMLInputElement>) {
    const value = event.target.value
    updatePanel(prev => ({
      ...prev,
      shared: { ...prev.shared, evidence: { ...prev.shared.evidence, [field]: value } },
    }))
  }

  // Visible rows in batch object selector: matching region + cross-region selected
  const visibleSelectorRows = useMemo(() => {
    return rows.filter(row => matchesRegion(row, region) || selection.has(reviewKey(row)))
  }, [rows, region, selection])

  const singleRow = isSingle && chosen[0] ? chosen[0] : null
  const singlePlanned = singleRow ? plannedByKey.get(reviewKey(singleRow)) ?? null : null
  const singlePreviewRow = singleRow ? previewRowsByKey.get(reviewKey(singleRow)) : undefined
  const singleSavedObj = singleRow ? reviewed(session.saved, singleRow.type, singleRow.id) : undefined
  const canWithdrawSingle = Boolean(
    !readOnly && singleRow && singleSavedObj?.review_status === 'confirmed' && canEdit(session) &&
    !session.conflict && !session.needsReconcile && !scopeChanged && !locked,
  )

  const modalTitle = isSingle && singleRow
    ? `核对对象 · ${objectKinds[singleRow.type]} ${singleRow.label} (${singleRow.id})`
    : '批量核对'

  const currentSelectionKey = JSON.stringify([...selection].sort())
  const staleOutcome = outcome.kind !== 'none' && (
    session.revision !== outcome.revision ||
    dirty ||
    hasSelectedUnapplied ||
    currentSelectionKey !== outcome.selectionKey
  )

  const alreadyConfirmedMap = useMemo(
    () => new Map(plan.alreadyConfirmed.map(entry => [reviewKey(entry.ref), entry])),
    [plan.alreadyConfirmed],
  )

  const rowStatusText = (item: PlannedObject): { label: string; kind: 'ok' | 'done' | 'warn' | 'err'; depWarnings?: string[] } => {
    const key = reviewKey(item.ref)
    const confirmedEntry = alreadyConfirmedMap.get(key)
    if (confirmedEntry) {
      if (confirmedEntry.dependencyWarnings.length > 0) {
        return { label: '已核对（依赖存在异常）', kind: 'warn', depWarnings: confirmedEntry.dependencyWarnings }
      }
      if (item.preservedConflicts.length > 0 && !item.fields.length) {
        return { label: '已核对 · 已有值已保留', kind: 'warn' }
      }
      return { label: '已核对', kind: 'done' }
    }
    const problems = plan.problems.get(key)
    if (problems?.length) {
      return { label: problems[0], kind: 'err' }
    }
    if (plan.confirmKeys.has(key)) {
      if (item.sources.evidence === 'override' || item.sources.owner === 'override' || item.sources.effective_from === 'override') {
        if (overrides[key]?.locatorOverride?.trim()) return { label: '可确认 · 单独定位', kind: 'ok' }
        return { label: '可确认 · 单独修改', kind: 'ok' }
      }
      if (item.fields.length > 0) return { label: '可确认 · 使用共用资料', kind: 'ok' }
      return { label: '可确认 · 沿用已有资料', kind: 'ok' }
    }
    return { label: '待校验', kind: 'warn' }
  }

  const footerPrimaryReason = !actionPlan.blockingReason && !readOnly && actionPlan.primaryAction.disabled &&
    actionPlan.primaryAction.reason && !actionPlan.summaryText.includes(actionPlan.primaryAction.reason)
    ? actionPlan.primaryAction.reason
    : null
  const footerSaveReason = !actionPlan.blockingReason && !readOnly && actionPlan.saveOnlyAction.visible &&
    actionPlan.saveOnlyAction.disabled && actionPlan.saveOnlyAction.reason &&
    actionPlan.saveOnlyAction.reason !== actionPlan.primaryAction.reason &&
    !actionPlan.summaryText.includes(actionPlan.saveOnlyAction.reason)
    ? actionPlan.saveOnlyAction.reason
    : null

  return <>
    <Modal
      open={!panelState.minimized}
      title={modalTitle}
      width={isSingle ? 720 : 920}
      closable={!locked}
      maskClosable={!locked}
      onCancel={requestClose}
      footer={<div className="review-batch-footer-wrap">
        <div className="review-batch-footer" aria-live="polite">
          {!actionPlan.blockingReason && <p className="review-footer-summary">
            <strong>{actionPlan.summaryText}</strong>
            {!readOnly && chosen.length > 0 && previewState === 'ready' && (
              <span className="muted">（已选 {chosen.length} = 已核 {alreadyConfirmedCount} + 预计提交 {confirmableCount} + 待处理 {pendingCount}）</span>
            )}
          </p>}

          {actionPlan.blockingReason && (
            <div className="inline-alert" role="alert">
              <span>{actionPlan.blockingReason}</span>
              {previewState === 'error' && !locked && (
                <button type="button" className="text-button" onClick={() => setPreviewRetry(c => c + 1)}>
                  重新校验
                </button>
              )}
              {session.unknownSave && (
                <button type="button" className="text-button" onClick={() => { void session.verifySave() }}>
                  查询已存状态
                </button>
              )}
              {!session.unknownSave && session.unknownWrite && onVerifyWrite && (
                <button type="button" className="text-button" onClick={onVerifyWrite}>
                  核对已存状态
                </button>
              )}
            </div>
          )}

          {(footerPrimaryReason || footerSaveReason) && (
            <p className="muted review-batch-reason">
              {footerPrimaryReason}
              {footerPrimaryReason && footerSaveReason ? ' · ' : ''}
              {footerSaveReason && <>「仅保存」不可用：{footerSaveReason}</>}
            </p>
          )}

          {!readOnly && blockingEvidenceErrors.length > 0 && <ul className="review-batch-blockers">
            {blockingEvidenceErrors.map((err, index) => <li key={index}>
              <button type="button" className="text-button" onClick={() => expandAndFocus(err.ref, {
                field: 'evidence',
                evidenceIndex: err.originIndex ?? undefined,
                rowId: err.source === 'row' ? err.rowId : undefined,
                evidenceField: err.missingFields[0],
              })}>
                {objectKinds[err.ref.type]} {rowsByKey.get(reviewKey(err.ref))?.label ?? err.ref.id}
              </button>
              <span>{err.message}</span>
              {err.source === 'shared' && <button type="button" className="text-button" onClick={() => {
                updatePanel(prev => ({ ...prev, shared: { ...prev.shared, evidence: emptyEvidence() } }))
              }}>清除此条</button>}
            </li>)}
          </ul>}

          {!readOnly && plan.pending.length > 0 && previewState === 'ready' && !blockingEvidenceErrors.length && (
            <ul className="review-batch-blockers">
              {plan.pending.map(({ ref, reasons }) => <li key={reviewKey(ref)}>
                <button type="button" className="text-button" onClick={() => {
                  if (ref.bindingProblem) handleMinimizeAndLocate(ref)
                  else expandAndFocus(ref)
                }}>
                  {objectKinds[ref.type]} {ref.label} ({ref.id})
                </button>
                <span>{reasons.join('、')}</span>
              </li>)}
            </ul>
          )}

          {!readOnly && (totalImpact.hasAnyImpact || (dirty && pendingSave.length > 0) || differences.length > 0) && (
            <details className="review-impact-details">
              <summary>
                本次修改与影响
                {differences.length > 0 && ` · 本次核对变更 ${differences.length} 项`}
                {dirty && pendingSave.length > 0 && ` · 一并保存其他未存修改 ${pendingSave.length} 项`}
                {totalImpact.willReset.length > 0 && ` · 将退核 ${totalImpact.willReset.length} 项`}
                {totalImpact.willDropScope.length > 0 && ` · 将移出范围 ${totalImpact.willDropScope.length} 项`}
                {totalImpact.permissionDelta.status === 'known' && totalImpact.permissionDelta.lostEdges.length > 0 &&
                  ` · 失去许可 ${totalImpact.permissionDelta.lostEdges.length} 条`}
                {totalImpact.permissionDelta.status === 'unknown' && ' · 许可变化未知'}
                <span>（查看明细）</span>
              </summary>
              <div className="review-impact-body">
                {dirty && pendingSave.length > 0 && <div className="review-impact-block">
                  <h4>已有未存修改（将随保存一并写入）</h4>
                  <ul>
                    {pendingSave.map(({ label, reasons }) => <li key={label}>{label} · {reasons.join('、')}</li>)}
                  </ul>
                  {existingImpact?.hasAnyImpact && <ImpactList title="已有未存修改的影响" impact={existingImpact} />}
                </div>}
                {previewState === 'ready' && (
                  <ImpactList
                    title={dirty ? '本操作新增影响' : '本次保存影响'}
                    impact={dirty ? addedImpact : totalImpact}
                  />
                )}
              </div>
            </details>
          )}
        </div>

        <div className="review-footer-actions">
          <button type="button" className="small-button" disabled={locked} onClick={requestClose}>取消</button>
          {!readOnly && isSingle && canWithdrawSingle && singleRow && (
            <button type="button" className="small-button" disabled={locked}
              onClick={() => requestWithdraw(singleRow)}>撤回确认</button>
          )}
          {!readOnly && actionPlan.saveOnlyAction.visible && (
            <button type="button" className="small-button"
              disabled={actionPlan.saveOnlyAction.disabled}
              onClick={() => { void executeSaveOnly() }}>
              {actionPlan.saveOnlyAction.label}
            </button>
          )}
          {!readOnly && (
            <button type="button" className="primary-button"
              disabled={actionPlan.primaryAction.disabled}
              onClick={() => { void executePrimaryAction() }}>
              {actionPlan.primaryAction.label}
            </button>
          )}
        </div>
      </div>}
    >
      <div className="review-batch" ref={bodyRef}>
        <div className="review-batch-baseline">
          <span>本次适用工况 <strong>{draft.scope.context}</strong></span>
          <span>基准日期 <strong>{draft.scope.as_of}</strong></span>
          {!isSingle && <span>已选 <strong>{chosen.length}</strong> 项</span>}
        </div>

        {panelState.sessionChangeNotice && (
          <div className="inline-alert" role="status">
            <span>{panelState.sessionChangeNotice}</span>
            <button type="button" className="text-button" onClick={() => updatePanel(prev => ({
              ...prev, sessionChangeNotice: undefined,
            }))}>知道了</button>
          </div>
        )}

        {!isSingle && <>
          <div className="review-batch-list-header">
            <label className="field">
              <span>工艺区域</span>
              <select value={region} disabled={locked} onChange={event => updatePanel(prev => ({
                ...prev, region: event.target.value, lastBatchAddNotice: undefined,
              }))}>
                <option value="">全部区域</option>
                <option value={UNGROUPED_REGION}>无分组</option>
                {draft.groups.map(group => <option key={group.group_id} value={group.group_id}>
                  {group.name} · {group.group_id}
                </option>)}
              </select>
            </label>
            <button type="button" className="small-button" disabled={locked}
              onClick={handleSelectPendingInRegion}>选择本区待核对象</button>
            {panelState.lastBatchAddNotice && (
              <span className="muted" role="status">{panelState.lastBatchAddNotice}</span>
            )}
          </div>

          <div className="review-batch-objects" aria-label="核对对象列表">
            {visibleSelectorRows.map(row => {
              const key = reviewKey(row)
              const checked = selection.has(key)
              const crossRegion = Boolean(region && !matchesRegion(row, region))
              return <label key={key} className="review-batch-object">
                <input type="checkbox" checked={checked} disabled={locked}
                  onChange={event => toggleSelection(key, event.target.checked)} />
                <span>{objectKinds[row.type]} {row.label} <small>{row.id}</small></span>
                <small>
                  {row.current.review_status === 'confirmed' ? '已核' : '待核'}
                  {crossRegion ? ' · 跨区已选' : ''}
                </small>
              </label>
            })}
            {!visibleSelectorRows.length && <p className="muted">此区域暂无核对对象。</p>}
          </div>

          {!readOnly && <fieldset className="review-batch-shared" disabled={locked}>
            <legend>共用核对资料（默认仅补空，保留已有值）</legend>
            <div className="two-fields">
              <label className="field">
                <span>共用责任人</span>
                <input value={shared.owner ?? ''} onChange={event => updatePanel(prev => ({
                  ...prev, shared: { ...prev.shared, owner: event.target.value || null },
                }))} />
              </label>
              <label className="field">
                <span>共用生效日期</span>
                <input type="date" value={shared.effective_from ?? ''} onChange={event => updatePanel(prev => ({
                  ...prev, shared: { ...prev.shared, effective_from: event.target.value || null },
                }))} />
              </label>
            </div>
            <div className="field-label-row">
              <strong>共用证据</strong>
              <span className="field-inline-actions">
                {reusable.size > 0 && <button type="button" className="text-button"
                  onClick={() => setShowSharedPicker(open => !open)}>选用证据</button>}
                {!evidenceBlank(shared.evidence) && <button type="button" className="text-button"
                  onClick={() => updatePanel(prev => ({
                    ...prev, shared: { ...prev.shared, evidence: emptyEvidence() },
                  }))}>清除共用证据</button>}
              </span>
            </div>
            {showSharedPicker && reusable.size > 0 && (
              <EvidencePicker records={reusable} label="选用已存证据" onPick={picked => {
                updatePanel(prev => ({ ...prev, shared: { ...prev.shared, evidence: picked } }))
                setShowSharedPicker(false)
              }} />
            )}
            <div className="review-evidence-fields">
              {(['source', 'version_or_date', 'locator'] as const).map(field => (
                <label className="field" key={field}>
                  <span>共用证据{evidenceFieldLabels[field]}</span>
                  <input value={shared.evidence[field]} onChange={event => editSharedEvidence(field, event)} />
                </label>
              ))}
            </div>
            {evidencePartial(shared.evidence) && (
              <p className="muted">
                共用证据{formatMissingEvidence(missingEvidenceFields(shared.evidence))}（若各对象单独填定位可保留定位为空）。
              </p>
            )}
          </fieldset>}
        </>}

        {/* Single Mode Editor */}
        {isSingle && singlePlanned && singleRow && <ObjectReviewEditor
          planned={singlePlanned}
          previewRow={singlePreviewRow}
          scopeContext={draft.scope.context}
          shared={shared}
          override={overrides[reviewKey(singleRow)]}
          reusable={reusable}
          dependencies={describeDependencies(singleRow, previewRows, selection, plan.readyKeys, effectiveDraft.scope)}
          selection={selection}
          isSingle
          readOnly={readOnly}
          disabled={locked}
          focusField={focusTarget}
          onChangeOverride={updater => updateOverride(reviewKey(singleRow), updater)}
          onResetOverride={() => resetOverride(reviewKey(singleRow))}
          onAddDependency={dep => addDependenciesToBatch([dep])}
          onAddMissingDependencies={deps => addDependenciesToBatch(deps)}
          onLocateCanvas={handleMinimizeAndLocate}
        />}

        {/* Batch Mode Selected Objects Compact List */}
        {!isSingle && plannedList.length > 0 && <div className="review-selected-table" aria-label="已选核对对象明细">
          <div className="review-selected-header">
            <span>对象</span>
            <span>本次处理</span>
            <span>操作</span>
          </div>
          {plannedList.map(item => {
            const key = reviewKey(item.ref)
            const isExpanded = expanded.has(key)
            const status = rowStatusText(item)
            const previewRow = previewRowsByKey.get(key)
            const deps = describeDependencies(item.ref, previewRows, selection, plan.readyKeys, effectiveDraft.scope)
            return <div key={key} className="review-selected-row-wrap"
              aria-label={`${objectKinds[item.ref.type]} ${item.ref.id} 核对行`}>
              <div className="review-selected-row">
                <div className="review-row-obj">
                  <strong>{objectKinds[item.ref.type]} {item.ref.label}</strong>
                  <code>{item.ref.id}</code>
                </div>
                <div className={`review-row-status ${status.kind}`}>
                  <span>{status.label}</span>
                  {status.depWarnings && status.depWarnings.length > 0 && (
                    <span className="review-tag warn" title={status.depWarnings.join('；')}>
                      {status.depWarnings[0]}
                    </span>
                  )}
                  {item.preservedConflicts.length > 0 && !item.fields.length && (
                    <span className="review-tag warn">已有值已保留</span>
                  )}
                </div>
                <div className="review-row-actions">
                  {!readOnly && item.preservedConflicts.length > 0 && !isExpanded && (
                    <button type="button" className="text-button" onClick={() => expandAndFocus(item.ref, item.preservedConflicts[0])}>
                      修改此对象
                    </button>
                  )}
                  {status.kind === 'err' && !isExpanded && (
                    <button type="button" className="text-button" onClick={() => {
                      if (item.ref.bindingProblem) handleMinimizeAndLocate(item.ref)
                      else expandAndFocus(item.ref)
                    }}>
                      {item.ref.bindingProblem ? '定位' : '补充'}
                    </button>
                  )}
                  <button type="button" className="text-button" aria-expanded={isExpanded}
                    onClick={() => toggleExpanded(key)}>
                    {isExpanded ? '收起' : readOnly ? '查看' : '修改'}
                  </button>
                  {!readOnly && <button type="button" className="text-button" disabled={locked}
                    onClick={() => toggleSelection(key, false)}>移除</button>}
                </div>
              </div>
              {isExpanded && <div className="review-selected-expanded">
                <ObjectReviewEditor
                  planned={item}
                  previewRow={previewRow}
                  scopeContext={draft.scope.context}
                  shared={shared}
                  override={overrides[key]}
                  reusable={reusable}
                  dependencies={deps}
                  selection={selection}
                  isSingle={false}
                  readOnly={readOnly}
                  disabled={locked}
                  focusField={focusTarget}
                  onChangeOverride={updater => updateOverride(key, updater)}
                  onResetOverride={() => resetOverride(key)}
                  onAddDependency={dep => addDependenciesToBatch([dep])}
                  onAddMissingDependencies={depsToAdd => addDependenciesToBatch(depsToAdd)}
                  onLocateCanvas={handleMinimizeAndLocate}
                />
              </div>}
            </div>
          })}
        </div>}

        {/* Status & Receipts */}
        <div className="review-batch-status" aria-live="polite">
          {submitError && <p className="inline-alert" role="alert">{submitError}</p>}

          {outcome.kind === 'saved' && (
            <div className="inline-note" role="status">
              {staleOutcome && <strong>[修订 {outcome.revision} 的历史回执] </strong>}
              已保存修订 {outcome.revision}，核对资料已更新。
            </div>
          )}

          {outcome.kind === 'saved_confirm_aborted' && (
            <div className="inline-alert" role="alert">
              <p>
                {staleOutcome && <strong>[修订 {outcome.revision} 的历史回执] </strong>}
                <strong>已保存修订 {outcome.revision}，确认尚未提交。</strong>
                保存后的服务端结果与预览存在以下差异，已停止自动确认，请核实后重新提交：
              </p>
              <ul>
                {outcome.diffs.map((diff, i) => <li key={i}>{diff}</li>)}
              </ul>
            </div>
          )}

          {outcome.kind === 'saved_confirm_failed' && (
            <div className="inline-alert" role="alert">
              <p>
                {staleOutcome && <strong>[修订 {outcome.revision} 的历史回执] </strong>}
                <strong>已保存修订 {outcome.revision}，{outcome.unknown ? '确认结果待核' : '确认未通过'}。</strong>
                {' '}{outcome.message}
              </p>
              {outcome.unknown && <button type="button" className="text-button" onClick={() => { void session.verifySave() }}>
                查询已存状态
              </button>}
            </div>
          )}

          {outcome.kind === 'confirmed' && (
            <div className="review-receipt" role="status" aria-label="确认回执">
              <p>
                {staleOutcome && <strong>[修订 {outcome.receipt.revision} 的历史回执] </strong>}
                <strong>修订 {outcome.receipt.revision} 核对结果：</strong>
                已确认 {outcome.receipt.confirmed.length} 项 · 缺项未提交 {outcome.receipt.skipped.length} 项 · 服务端未通过 {outcome.receipt.failed.length} 项
                （本次拟办理 {outcome.receipt.attemptedCount} 项）
              </p>
              {outcome.receipt.confirmed.length > 0 && <div className="review-receipt-group">
                <strong>已确认（{outcome.receipt.confirmed.length}）</strong>
                <ul>
                  {outcome.receipt.confirmed.map(ref => {
                    const row = rowsByKey.get(reviewKey(ref))
                    return <li key={reviewKey(ref)}>
                      已确认 · {objectKinds[ref.type]} {row?.label ?? ref.id} <code>{ref.id}</code>
                    </li>
                  })}
                </ul>
              </div>}
              {outcome.receipt.skipped.length > 0 && <div className="review-receipt-group">
                <strong>缺项未提交（{outcome.receipt.skipped.length}）</strong>
                <ul>
                  {outcome.receipt.skipped.map(({ ref, reasons }) => {
                    const row = rowsByKey.get(reviewKey(ref))
                    return <li key={reviewKey(ref)}>
                      <button type="button" className="text-button" onClick={() => expandAndFocus(ref)}>
                        未提交 · {objectKinds[ref.type]} {row?.label ?? ref.id} ({ref.id})
                      </button>
                      <span>{reasons.join('、')}</span>
                    </li>
                  })}
                </ul>
              </div>}
              {outcome.receipt.failed.length > 0 && <div className="review-receipt-group">
                <strong>服务端未通过（{outcome.receipt.failed.length}）</strong>
                <ul>
                  {outcome.receipt.failed.map(({ ref, issues }) => {
                    const row = rowsByKey.get(reviewKey(ref))
                    return <li key={reviewKey(ref)}>
                      <button type="button" className="text-button" onClick={() => handleMinimizeAndLocate(ref)}>
                        待处理 · {objectKinds[ref.type]} {row?.label ?? ref.id} ({ref.id})
                      </button>
                      {issues.length ? issues.map((issue: Issue, idx: number) => (
                        <span key={idx}> {issue.code} · {issue.message} {issue.suggestion}</span>
                      )) : <span> 服务端未确认此对象。</span>}
                    </li>
                  })}
                </ul>
              </div>}
            </div>
          )}
        </div>
      </div>
    </Modal>

    {/* Exit discard confirmation */}
    <Modal open={discardPrompt} title="放弃未应用的核对输入" width={440}
      onCancel={() => setDiscardPrompt(false)}
      footer={<div className="modal-actions">
        <button type="button" className="small-button" onClick={() => setDiscardPrompt(false)}>继续编辑</button>
        <button type="button" className="primary-button" onClick={confirmDiscardAndClose}>放弃输入</button>
      </div>}>
      <p>当前核对面板存在尚未保存的暂填资料。放弃后将清空本次面板输入，不会修改已存草稿或撤销历史。</p>
    </Modal>

    {/* Withdraw with unapplied inputs prompt */}
    <Modal open={withdrawChoicePrompt !== null} title="撤回前处理未应用输入" width={480}
      onCancel={() => setWithdrawChoicePrompt(null)}
      footer={<div className="modal-actions">
        <button type="button" className="small-button" onClick={() => setWithdrawChoicePrompt(null)}>返回编辑</button>
        <button type="button" className="small-button" onClick={() => {
          const target = withdrawChoicePrompt
          setWithdrawChoicePrompt(null)
          updatePanel(prev => ({ ...prev, shared: newSharedReview(), overrides: {} }))
          if (target) setWithdrawTarget(target)
        }}>放弃输入</button>
        <button type="button" className="primary-button" disabled={!actionPlan.canSaveOnly || locked} onClick={async () => {
          const target = withdrawChoicePrompt
          setWithdrawChoicePrompt(null)
          const saved = await executeSaveOnly()
          if (saved.ok && target) {
            const liveSaved = reviewed(useSession.getState().saved, target.type, target.id)
            if (liveSaved?.review_status === 'confirmed') setWithdrawTarget(target)
          }
        }}>仅保存</button>
      </div>}>
      <p>当前面板存在未应用的输入。请先选择「仅保存」后再核对撤回影响，或「放弃输入」直接预览撤回，或「返回编辑」。</p>
    </Modal>

    {withdrawTarget && <WithdrawModal
      draft={draft}
      target={withdrawTarget}
      close={() => setWithdrawTarget(null)}
      onCompleted={() => {
        setOutcome({ kind: 'none' })
      }}
    />}
  </>
}
