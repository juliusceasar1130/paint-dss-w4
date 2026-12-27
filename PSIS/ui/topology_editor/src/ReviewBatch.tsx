import { ConfirmationGroups } from './ConfirmationGroups'
import type { CompletedPlan } from './ConfirmationGroups'
import { useMemo, useState } from 'react'
import { Modal } from 'antd'
import type { DraftV2, ObjectKey } from './contracts.generated'
import { EvidenceFields } from './Fields'
import { ancestors, indexV2, same } from './model'
import { KeyList, keyLabel, permitLabels } from './ModelViews'
import { objectKeyId } from './objectKey'
import { buildReviewCandidateV2, emptyEvidence, evidenceBlank, evidenceComplete, evidenceKey, evidenceLabel,
  hasObjectOverrideInput, permissionChangesV2, initEvidenceRows,
  reviewObjectsV2 } from './reviewPlan'
import type { ObjectOverride, SharedReviewV2 } from './reviewPlan'
import { canEdit, useSession } from './session'
import { IssueRow } from './VersionViews'
import './reviewBatch.css'

export type ReviewPanelState = {
  token: number
  selection: ObjectKey[]
  shared: SharedReviewV2
  overrides: Record<string, ObjectOverride>
  minimized: boolean
  focusPath?: string
}

export function createReviewPanelState(token: number, initial: ObjectKey | null, focusPath?: string): ReviewPanelState {
  return { token, selection: initial ? [initial] : [], minimized: false, focusPath,
    shared: { owner: null, effective_from: null, context: null, evidence: emptyEvidence() }, overrides: {} }
}

export function panelHasInputs(draft: DraftV2, panel: ReviewPanelState) {
  const { shared, overrides } = panel
  const index = indexV2(draft)
  return Boolean(shared.owner || shared.effective_from || shared.context || !evidenceBlank(shared.evidence) ||
    Object.entries(overrides).some(([id, override]) => {
      const row = index.get(id)?.row
      return row && hasObjectOverrideInput(row, override)
    }))
}

const fields = { owner: '责任人', effective_from: '生效日期', context: '对象适用工况' } as const
const metadataFields = Object.keys(fields) as (keyof typeof fields)[]

export function ReviewBatch({ draft, panelState: panel, setPanelState, readOnly, close, minimizeAndLocate, completedPlan, onCompletedPlan, verifySave }: {
  draft: DraftV2
  panelState: ReviewPanelState
  setPanelState: React.Dispatch<React.SetStateAction<ReviewPanelState | null>>
  readOnly: boolean
  completedPlan: CompletedPlan | null
  onCompletedPlan: (plan: CompletedPlan) => void
  verifySave: () => void
  close: () => void
  minimizeAndLocate: (key: ObjectKey) => void
}) {
  const session = useSession()
  const [region, setRegion] = useState('')
  const [running, setRunning] = useState(false)
  const [message, setMessage] = useState('')
  const [closePending, setClosePending] = useState(false)
  const rows = useMemo(() => reviewObjectsV2(draft), [draft])
  const index = useMemo(() => indexV2(draft), [draft])
  const saved = session.saved
  const reusable = useMemo(() => saved?.schema_version === '2.0' ? [...new Map(reviewObjectsV2(saved)
    .flatMap(({ row }) => row.evidence).filter(evidenceComplete).map(item => [evidenceKey(item), item])).values()] : [], [saved])
  const { selection, shared, overrides } = panel
  const plan = useMemo(() => buildReviewCandidateV2(draft, selection, shared, new Map(Object.entries(overrides))),
    [draft, selection, shared, overrides])
  const signature = JSON.stringify([selection.map(objectKeyId), shared, overrides])
  const offer = session.reviewOffer?.preview.signature === signature ? session.reviewOffer : null
  const usable = offer && plan.candidate && same(offer.candidate, plan.candidate)
  const selectedIds = new Set(selection.map(objectKeyId))
  const blocked = readOnly || running || !canEdit(session) || session.needsReconcile || !!session.conflict
  const issues = offer?.preview.result.review_result?.issues ?? session.panelPreview?.result.checklist.issues ?? []
  const visible = rows.filter(({ row, key }) => {
    if (!region) return true
    const edgeId = 'edge_id' in row ? row.edge_id : null
    const edge = edgeId && draft.edges.find(item => item.edge_id === edgeId)
    const ids = 'node_id' in row ? [row.node_id] : edge ? [edge.from_id, edge.to_id] : []
    return ids.some(id => {
      const node = draft.nodes.find(item => item.node_id === id)
      return region === 'ungrouped' ? !node?.group_id : ancestors(draft.groups, node?.group_id ?? null).includes(region)
    }) || (region === 'model' && !ids.length && key.type !== 'node')
  })

  function update(patch: Partial<ReviewPanelState>) {
    session.cancelPreview('panel')
    setMessage('')
    setPanelState(current => current ? { ...current, ...patch } : current)
  }

  function override(id: string, value: ObjectOverride) {
    update({ overrides: { ...overrides, [id]: { ...overrides[id], ...value } } })
  }

  function dismiss() {
    if (running) return
    if (session.unknownSave) { update({ minimized: true }); return }
    if (panelHasInputs(draft, panel)) setClosePending(true)
    else { session.cancelPreview('panel'); close() }
  }

  const locate = (key: ObjectKey) => {
    if (running) return
    update({ minimized: true })
    minimizeAndLocate(key)
  }

  async function preview() {
    if (blocked || !plan.candidate) return
    setRunning(true)
    try {
      const result = await session.previewReviewSelection(plan.candidate, selection, signature)
      setMessage(result ? '' : '预览未通过，请查看当前诊断。')
    } finally { setRunning(false) }
  }

  async function saveOnly() {
    if (blocked || !usable || !offer.dirty) return
    setRunning(true)
    try {
      const result = await session.commitWorkingCopy('保存核对资料', offer.candidate, { preview: offer.preview })
      if (result.ok) {
        const blank = createReviewPanelState(panel.token, null)
        setPanelState(previous => previous ? { ...previous, shared: blank.shared, overrides: {} } : previous)
        setMessage(`已保存 · 修订 ${result.result.revision}`)
      }
    } finally { setRunning(false) }
  }

  async function confirm() {
    if (blocked || !usable || !offer.count) return
    setRunning(true)
    let attempted = offer.exact
    const stop = useSession.subscribe(state => {
      const next = state.reviewOffer
      if (next?.preview.signature === signature && next.exact) attempted = next.exact
    })
    try {
      const result = await session.confirmSelection(offer.candidate, selection, signature)
      if (attempted && (result.confirmed || useSession.getState().confirmationReceipt !== session.confirmationReceipt ||
          useSession.getState().unknownSaveStep === 'confirm')) onCompletedPlan(attempted)
      if (result.saved) {
        const current = useSession.getState().reviewOffer
        setPanelState(previous => previous ? { ...previous, shared: createReviewPanelState(panel.token, null).shared, overrides: {} } : previous)
        if (result.stale && current) {
          const cleared = createReviewPanelState(panel.token, null)
          const nextSignature = JSON.stringify([selection.map(objectKeyId), cleared.shared, {}])
          await session.previewReviewSelection(current.candidate, selection, nextSignature)
        }
      }
      setMessage(result.stale ? result.saved ? '已保存，确认计划已变化。请复核新计划并再次点击确认。' :
        '确认预览已失效。请重新预览。' :
        result.confirmed ? '已确认' : '本次没有对象获得确认。')
    } finally { stop(); setRunning(false) }
  }

  const impact = usable && offer.dirty ? offer.preview.result.review_result : null
  const sourceLabels = { existing: '已有', shared: '共用', override: '明确覆盖', empty: '空' }
  return <Modal open={!panel.minimized} title={selection.length === 1 ? '核对对象' : '批量核对'} width={960}
    footer={null} onCancel={dismiss} closable={!running} keyboard={!running} maskClosable={false}>
    <div className="review-batch modal-fields">
      <div className="modal-actions">
        <label>区域 <select value={region} onChange={event => setRegion(event.target.value)}>
          <option value="">全部区域</option><option value="ungrouped">未分组</option><option value="model">模型级对象</option>
          {draft.groups.map(group => <option key={group.group_id} value={group.group_id}>{group.name}</option>)}
        </select></label>
        <button disabled={blocked} onClick={() => update({ selection: [...selection,
          ...visible.filter(row => row.status !== 'confirmed' && !selectedIds.has(objectKeyId(row.key))).map(row => row.key)] })}>选中本区待核</button>
        <button disabled={blocked} onClick={() => update({ selection: [] })}>清空选择</button>
        <span>已选 {selection.length} 项</span>
      </div>
      <div className="review-object-list">
        {visible.map(({ key, row }) => {
          const id = objectKeyId(key)
          return <div key={id} className="review-v2-row"><label><input type="checkbox" checked={selectedIds.has(id)} disabled={blocked}
            onChange={event => update({ selection: event.target.checked ? [...selection, key] : selection.filter(item => objectKeyId(item) !== id) })} />
            {keyLabel(key)}{'name' in row ? ` · ${row.name}` : ''}</label>
            <button className="text-button" disabled={running} onClick={() => locate(key)}>定位</button></div>
        })}
      </div>
      <details open><summary>共用资料（补空）</summary>
        <div className="field-grid">{metadataFields.map(field => <label key={field} className="field">
          <span>共用{fields[field]}</span><input type={field === 'effective_from' ? 'date' : 'text'} disabled={blocked}
            value={shared[field] ?? ''} onChange={event => update({ shared: { ...shared, [field]: event.target.value || null } })} />
        </label>)}</div>
        <button className="text-button" disabled={blocked} onClick={() =>
          update({ shared: { ...shared, context: draft.scope.context } })}>采用基准工况 {draft.scope.context}</button>
        {reusable.length > 0 && <label className="field"><span>复用已存证据</span>
          <select value="" disabled={blocked} onChange={event => {
            const evidence = reusable.find(item => evidenceKey(item) === event.target.value)
            if (evidence) update({ shared: { ...shared, evidence } })
          }}>
            <option value="">选择共用证据</option>
            {reusable.map(item => <option key={evidenceKey(item)} value={evidenceKey(item)}>{evidenceLabel(item)}</option>)}
          </select></label>}
        <EvidenceFields value={shared.evidence} change={evidence => update({ shared: { ...shared, evidence } })}
          prefix="共用" disabled={blocked} />
      </details>
      {selection.map(key => {
        const id = objectKeyId(key)
        const entry = index.get(id)
        if (!entry) return null
        const row = entry.row
        const custom = overrides[id] ?? {}
        const evidenceRows = custom.evidenceRows ?? initEvidenceRows(row)
        const anticipated = plan.rows.find(item => objectKeyId(item.key) === id)
        const targetField = panel.focusPath?.split('/').at(-1)
        return <details key={id} open={selection.length === 1} className="review-v2-item">
          <summary>{keyLabel(key)} · {row.review_status === 'confirmed' ? '已核' : '待核'}</summary>
          {metadataFields.map(field => <label key={field} className="field"><span>{fields[field]} · 显式覆盖</span>
            <span className="muted">现有 {row[field] ?? '空'} · 拟用 {anticipated?.values[field] ?? '空'}{anticipated ? `（${sourceLabels[anticipated.sources[field]]}）` : ''}</span>
            <input type={field === 'effective_from' ? 'date' : 'text'} disabled={blocked}
              autoFocus={selection.length === 1 && targetField === field} data-field={field}
              value={custom[field]?.kind === 'set' ? custom[field].value : ''}
              onChange={event => override(id, { [field]: { kind: event.target.value ? 'set' : 'clear', value: event.target.value } })} />
            <button type="button" className="text-button" disabled={blocked} onClick={() => override(id, { [field]: undefined })}>取消覆盖</button>
          </label>)}
          {evidenceRows.map((item, position) => <div key={item.id} data-evidence-index={position}>
            {!item.removed && <EvidenceFields value={item.evidence} disabled={blocked} change={evidence => override(id, {
              evidenceRows: evidenceRows.map(row => row.id === item.id ? { ...row, evidence } : row),
            })} />}
            <button disabled={blocked} className="text-button" onClick={() => override(id, {
              evidenceRows: evidenceRows.map(row => row.id === item.id ? { ...row, removed: !row.removed } : row),
            })}>{item.removed ? '恢复证据' : '移除证据'}</button>
          </div>)}
          <button disabled={blocked} onClick={() => override(id, { evidenceRows: [...evidenceRows,
            { id: crypto.randomUUID(), originIndex: null, evidence: emptyEvidence() }] })}>添加证据</button>
          {(row.evidence.length > 0 || custom.evidenceRows) &&
            <label><input type="checkbox" disabled={blocked} checked={custom.useSharedEvidence ?? false}
              onChange={event => override(id, { useSharedEvidence: event.target.checked })} />附加共用证据</label>}
          <label className="field"><span>对象证据定位覆盖</span>
            <input disabled={blocked} value={custom.locatorOverride ?? ''} onChange={event =>
              override(id, { locatorOverride: event.target.value })} /></label>
          {!!rows.find(item => objectKeyId(item.key) === id)?.dependencies.length &&
            <details><summary>核对依赖</summary>
              {rows.find(item => objectKeyId(item.key) === id)!.dependencies.map(dep => {
                const depId = objectKeyId(dep)
                const row = index.get(depId)?.row
                const effective = offer?.effective.some(key => objectKeyId(key) === depId)
                return <div key={depId}>
                  <button className="text-button" onClick={() => locate(dep)}>{keyLabel(dep)}</button>
                  <span> · {effective ? '已满足' : !row ? '缺失' :
                    'binding_status' in row && row.binding_status === 'pending' ? '待绑定' :
                    selectedIds.has(depId) ? '本批待核' : '未选待核'}</span>
                  {row && !selectedIds.has(depId) && <button disabled={blocked} className="text-button"
                    onClick={() => update({ selection: [...selection, dep] })}>加入核对</button>}
                </div>
              })}
            </details>}
        </details>
      })}
      {plan.errors.map((error, i) => <p role="alert" key={i}>{keyLabel(error.ref)} · {error.message}</p>)}
      {plan.missing.length > 0 && <div role="alert">对象已不存在<KeyList keys={plan.missing} /></div>}
      {usable && <div className="review-v2-results">
        <section><strong>原已核</strong><KeyList keys={offer.exact?.C ?? offer.plan.C} locate={locate} /></section>
        <section><strong>待处理</strong>{offer.plan.waiting.map(item =>
          <div key={objectKeyId(item.key)}>{keyLabel(item.key)} · {item.problems.join('、')}</div>)}</section>
        <section><strong>预览未通过</strong><KeyList keys={offer.exact?.pending ?? []} locate={locate} /></section>
        <section><strong>{offer.dirty ? '拟确认' : '可确认'}</strong><KeyList keys={offer.dirty ? offer.plan.P : offer.exact?.A ?? []} locate={locate} /></section>
      </div>}
      {impact && <details><summary>拟稿保存影响</summary>
        <strong>退核</strong><KeyList keys={impact.demoted_keys} locate={locate} />
        <strong>仅移出范围</strong><KeyList keys={impact.removed_scope_only_keys} locate={locate} />
        {permissionChangesV2(impact.permit_before, impact.permit_after).map(change => <p key={change.view}>
          {permitLabels[change.view]} · 节点 +{change.nodes.added.length}/−{change.nodes.removed.length} ·
          连线 +{change.edges.added.length}/−{change.edges.removed.length} · 出路变化 {change.exits.length}
        </p>)}
      </details>}
      {issues.map((issue, i) => <IssueRow key={i} issue={issue} locate={locate} />)}
      {session.confirmationReceipt && <ConfirmationGroups receipt={session.confirmationReceipt} plan={completedPlan} locate={locate} />}
      {session.needsReconcile && <p role="status">设备待对账，请接纳并保存后再确认。</p>}
      {session.unknownSave && <button disabled={running} onClick={verifySave}>查询已存状态</button>}
      {session.workflowError && <p role="alert">{session.workflowError.message}</p>}
      {message && <p role="status">{message}</p>}
      {usable && offer.count === 0 && <p role="status">本次无可确认对象。</p>}
      <div className="modal-actions">
        <button disabled={running} onClick={() => update({ minimized: true })}>暂收</button>
        <button onClick={dismiss} disabled={running}>关闭</button>
        <button onClick={() => void preview()} disabled={blocked || !selection.length || !plan.candidate}>预览核对</button>
        {usable && offer.dirty && <button disabled={blocked} onClick={() => void saveOnly()}>仅保存</button>}
        <button className="primary-button" onClick={() => void confirm()} disabled={blocked || !usable || !offer.count}>
          {offer?.dirty ? '保存并确认' : '确认'} {offer?.count ?? 0} 项</button>
      </div>
    </div>
    <Modal open={closePending} title="放弃暂填核对资料？" onCancel={() => setClosePending(false)}
      onOk={() => { session.cancelPreview('panel'); setClosePending(false); close() }} okText="放弃" cancelText="返回核对" />
  </Modal>
}
