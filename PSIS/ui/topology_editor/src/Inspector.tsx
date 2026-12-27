import { useEditImpact } from './EditImpact'
import { useEffect, useMemo, useState } from 'react'
import { Modal } from 'antd'
import { bindingConflicts, mappingKeys } from './binding'
import type { ViewMode } from './Canvas'
import { Choice, MultiChoice, NumericField, Section, TextField } from './Fields'
import { deleteObject, GraphEditError, moveItem, positions, project, reparent, setEdgeV2 } from './graph'
import { ancestors, bindingStatuses, edgeKinds, keyId, keyText, nodeKinds, indexV2, same } from './model'
import type { Baseline, DraftDocument, Mapping, Node, ReviewKind, Reviewed, LocationKey } from './model'
import { evidenceLabel } from './reviewPlan'
import type { DraftV2, EdgeV2, ObjectKey, PermitView } from './contracts.generated'
import { isObjectKey, locationKeyId } from './objectKey'
import { keyLabel, KeyList, locationLabels, routeLabels } from './ModelViews'
import { NodeV2Fields, EdgeV2Fields } from './v2Inspector'
import { ModelV2Fields } from './ModelInspector'
import { IssueRow, ScopeView } from './VersionViews'
import { scopeFieldsV2, scopeKeysV2 } from './scopeSelection'
import { useSession } from './session'
import { WithdrawModal } from './WithdrawModal'

type Picker = (ref: LocationKey, locate?: boolean) => void
type Focus = { path: string; sequence: number }
const roles: Record<keyof Baseline, string> = {
  pre_start_ids: '喷前启动节点', spray_ids: '喷涂节点',
  stopped_spray_ids: '停喷节点', conditional_edge_ids: '整边独立待核',
}

function choices(draft: DraftDocument, kind: ReviewKind) {
  if (kind === 'node') return draft.nodes.map(row => ({ value: row.node_id, label: `${row.name} · ${row.node_id}` }))
  if (kind === 'mapping') return draft.mappings.map(row => ({ value: row.mapping_id, label: `${row.process_area} · ${row.mapping_id}` }))
  return draft.edges.map(edge => ({ value: edge.edge_id, label: `${edge.edge_id} · ${edge.from_id} → ${edge.to_id}` }))
}

function reviewRow(draft: DraftDocument | null, key: ObjectKey) {
  if (draft?.schema_version === '2.0') return indexV2(draft).get(locationKeyId(key))?.row
  if (key.type === 'node') return draft?.nodes.find(row => row.node_id === key.id)
  if (key.type === 'mapping') return draft?.mappings.find(row => row.mapping_id === key.id)
  if (key.type === 'edge') return draft?.edges.find(row => row.edge_id === key.id)
}

function ReviewSummary({ item }: { item: Reviewed }) {
  return <Section label="核对资料" initiallyOpen>
    <div className="review-summary-block">
      <div className="detail-fact"><span>责任人</span><strong>{item.owner || '未填写'}</strong></div>
      <div className="detail-fact"><span>对象适用工况</span><strong>{item.context || '未填写'}</strong></div>
      <div className="detail-fact"><span>生效日期</span><strong>{item.effective_from || '未填写'}</strong></div>
      <div className="detail-fact"><span>证据条数</span><strong>{item.evidence.length} 条</strong></div>
      {item.evidence.length > 0 ? <ul className="review-summary-evidence">
        {item.evidence.map((entry, index) => <li key={index}>{evidenceLabel(entry)}</li>)}
      </ul> : <p className="muted">暂无核对证据</p>}
    </div>
  </Section>
}

export function Inspector({ draft, selected, select, disabled, viewMode, localGroup, setLocalGroup, expanded, focus, openReview, permitView, onFocusHandled, onModalOpen,
  hasUnappliedReviewInputs = false, onDiscardUnappliedReviewInputs, onReturnToReview }: {
  draft: DraftDocument | null; selected: LocationKey; select: Picker; disabled: boolean;
  viewMode: ViewMode;
  localGroup: string | null; setLocalGroup: (group: string | null) => void; expanded: Set<string>; focus: Focus | null
  openReview: (initial: ObjectKey | null, focusPath?: string) => void
  permitView: PermitView['view']
  onFocusHandled: (focus: null) => void
  onModalOpen: (open: boolean) => void
  hasUnappliedReviewInputs?: boolean
  onDiscardUnappliedReviewInputs?: () => void
  onReturnToReview?: () => void
}) {
  const { propose } = useEditImpact()
  const { edit, validation, saved, conflict, needsReconcile, permits, previewEdit, cancelPreview, scopePreview, workflowError } = useSession()
  const [modal, setModal] = useState<'delete' | 'binding' | null>(null)
  const [withdrawOpen, setWithdrawOpen] = useState(false)
  const [withdrawPendingPanel, setWithdrawPendingPanel] = useState(false)
  const [destination, setDestination] = useState('')
  const [binding, setBinding] = useState<Node['binding_status']>('pending')
  const [reason, setReason] = useState('')
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const selectedId = 'id' in selected ? selected.id : ''
  const exact = isObjectKey(selected) ? selected : null
  const selectedEntry = draft?.schema_version === '2.0' && exact ? indexV2(draft).get(locationKeyId(exact)) : undefined
  const anchorNode = selectedEntry && (exact?.type === 'capability' || exact?.type === 'pvc_oven_mode') &&
    'node_id' in selectedEntry.row ? selectedEntry.row.node_id : null
  const nodeId = anchorNode ?? selectedId
  const kind = selected.type
  const node = draft?.nodes.find(row => (kind === 'node' || anchorNode !== null) && row.node_id === nodeId)
  const edge = draft?.edges.find(row => (kind === 'edge' || kind === 'purpose_permission') && row.edge_id === selectedId)
  const mapping = draft?.mappings.find(row => kind === 'mapping' && row.mapping_id === selectedId)
  const group = draft?.groups.find(row => kind === 'group' && row.group_id === selectedId)
  const review = exact ? reviewRow(draft, exact) : undefined
  const mapped = draft?.mappings.filter(row => row.node_id === node?.node_id) ?? []
  const checked = exact ? reviewRow(validation?.validated_draft ?? null, exact) : undefined
  const savedReview = exact ? reviewRow(saved, exact) : undefined
  const newReview = !savedReview
  const summary = validation?.mapping_summary
  const scopeChanged = Boolean(draft && saved && (draft.scope.context !== saved.scope.context || draft.scope.as_of !== saved.scope.as_of))

  const deletion = useMemo(() => {
    if (modal !== 'delete' || draft?.schema_version !== '2.0' || (kind !== 'node' && kind !== 'edge')) return null
    try {
      const candidate = structuredClone(draft)
      deleteObject(candidate, { type: kind, id: selectedId }, destination)
      return { candidate, error: null, signature: JSON.stringify(['delete', kind, selectedId, destination]) }
    } catch (error) {
      if (!(error instanceof GraphEditError)) throw error
      return { candidate: null, error, signature: '' }
    }
  }, [draft, modal, kind, selectedId, destination])
  useEffect(() => {
    if (!deletion?.candidate || disabled) return
    void previewEdit('scope', { working_copy: deletion.candidate }, deletion.signature)
    return () => cancelPreview('scope')
  }, [deletion, disabled, previewEdit, cancelPreview])
  const deletePreview = deletion?.candidate && scopePreview?.signature === deletion.signature &&
    same(scopePreview.body.working_copy, deletion.candidate) ? scopePreview.result : null
  const deleteBlocked = !!deletion && (!deletePreview?.can_save || deletePreview.validated_draft?.schema_version !== '2.0')
  useEffect(() => {
    onModalOpen(modal !== null || withdrawPendingPanel || (withdrawOpen && viewMode === 'physical'))
    return () => onModalOpen(false)
  }, [modal, withdrawPendingPanel, withdrawOpen, viewMode, onModalOpen])
  useEffect(() => { setModal(null); setWithdrawOpen(false) }, [selectedId, kind])
  useEffect(() => {
    if (!root || !focus) return
    const parts = focus.path.split('/').filter(Boolean).map(part => part.replaceAll('~1', '/').replaceAll('~0', '~'))
    const evidence = parts.indexOf('evidence')
    const evidenceIndex = evidence >= 0 ? parts[evidence + 1] : undefined
    const evidenceRow = evidenceIndex !== undefined ? [...root.querySelectorAll<HTMLElement>('[data-evidence-index]')]
      .find(item => item.dataset.evidenceIndex === evidenceIndex) : undefined
    const field = parts.findLast(part => !/^\d+$/.test(part))
    const object = exact ? [...root.querySelectorAll<HTMLElement>('[data-object]')]
      .find(item => item.dataset.object === locationKeyId(exact)) : undefined
    const container = evidenceIndex !== undefined ? evidenceRow ?? object : object ?? root
    const target = container && (container.dataset.field === field ? container :
      [...container.querySelectorAll<HTMLElement>('[data-field]')].find(item => item.dataset.field === field))
    if (!target) { root.scrollTo({ top: 0 }); onFocusHandled(null); return }
    for (let parent = target.parentElement; parent && parent !== root; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) parent.open = true
    }
    const input = target.matches('input, select, textarea') ? target : target.querySelector<HTMLElement>('input, select, textarea')
    input?.focus({ preventScroll: true })
    const scrollTarget = input ?? target
    scrollTarget.scrollIntoView({ block: 'nearest' })
    onFocusHandled(null)
  }, [root, focus, selected, onFocusHandled])

  if (!draft) return <aside className="inspector"><div className="panel-title"><div><span className="panel-kicker">属性</span>
    <h2>模型检查器</h2></div></div><p className="empty-inset muted">打开草稿后查看工艺与模型属性。</p></aside>

  const changeNode = (label: string, update: (row: Node) => void) => edit(label, draft => {
    const row = draft.nodes.find(row => row.node_id === nodeId)
    if (row) update(row)
  })
  const changeEdge = (label: string, update: (row: EdgeV2) => void, preview = false) => (preview ? propose : edit)(label, draft => {
    const row = draft.edges.find(row => row.edge_id === selectedId)
    if (row) { const next = { ...row }; update(next); setEdgeV2(draft, next) }
  })
  const connected = node ? draft.edges.filter(edge => edge.from_id === selectedId || edge.to_id === selectedId) : []
  const matchingEdges = edge ? draft.edges.filter(row => row.from_id === edge.from_id && row.to_id === edge.to_id) : []
  const relatedScope = node ? draft.scope.node_ids.includes(selectedId) : edge ? draft.scope.edge_ids.includes(selectedId) :
    mapping ? draft.scope.mapping_ids.includes(selectedId) : false
  const affectedScopeIds = node ? [
    ...draft.scope.node_ids.filter(id => id === selectedId),
    ...draft.scope.edge_ids.filter(id => connected.some(row => row.edge_id === id)),
    ...draft.scope.mapping_ids.filter(id => mapped.some(row => row.mapping_id === id)),
  ] : relatedScope ? [selectedId] : []
  const relatedBaseline = (Object.keys(roles) as (keyof Baseline)[]).filter(key =>
    node ? key !== 'conditional_edge_ids' && draft.baseline[key].includes(nodeId) :
      edge ? key === 'conditional_edge_ids' && draft.baseline[key].includes(selectedId) : false).map(key => roles[key])
  const proxy = selected.type === 'proxy' ? project(draft, { localGroup, expanded, permission: viewMode === 'permission' ?
    draft.schema_version === '2.0' ? permits?.find(view => view.view === permitView) : validation?.permission : undefined })
    .links.find(link => link.source === selected.source && link.target === selected.target) : null
  const groupOptions = draft.groups.filter(row => !group || (row.group_id !== group.group_id &&
    !ancestors(draft.groups, row.parent_group_id).includes(group.group_id))).map(row => ({ value: row.group_id, label: row.name }))
  const groupPosition = group ? positions(draft).groups.get(selectedId) : undefined
  const title = (exact && !['node', 'edge', 'mapping'].includes(exact.type) ? keyLabel(exact) : undefined) ?? node?.name ?? group?.name ?? mapping?.process_area ?? (edge ? `连线 ${edge.edge_id}` : proxy ? '汇总连线' : draft.name)

  function beginBinding(next: Node['binding_status']) {
    if (!node || next === node.binding_status) return
    if (next === 'mapped' && !mapped.length) {
      useSession.getState().setNotice('在设备标签面板添加至少一条有效映射。')
      return
    }
    if (next === 'mapped') {
      changeNode('切换设备绑定状态', row => { row.binding_status = next })
      return
    }
    setBinding(next); setDestination(''); setReason(next === 'not_required' ? node.note : ''); setModal('binding')
  }
  function changeMapping(patch: Partial<Pick<Mapping, 'node_id' | 'mode' | 'process_area' | 'selected_keys'>>) {
    if (!draft || !mapping) return
    const next = { ...mapping, ...patch }
    const conflicts = bindingConflicts(draft, {
      label: next.process_area, mode: next.mode, replace: [mapping.mapping_id],
      assignments: [{ nodeId: next.node_id, keys: next.selected_keys }],
    })
    if (conflicts.length) {
      useSession.getState().setNotice(conflicts.map(row => `${keyText(row.key)} · ${next.process_area} · ${row.overlaps.map(
        owner => `${owner.process_area} / 映射 ${owner.mapping_id} → ${owner.node_id}`).join('、') || row.exclusion || '归属冲突'}`).join('。'))
      return
    }
    edit('编辑设备映射', draft => {
      const current = draft.mappings.find(row => row.mapping_id === selectedId)
      const previous = draft.nodes.find(node => node.node_id === mapping.node_id)
      const target = draft.nodes.find(node => node.node_id === next.node_id)
      if (!current || !target) return
      Object.assign(current, patch)
      target.binding_status = 'mapped'
      if (previous && previous.node_id !== target.node_id &&
          !draft.mappings.some(item => item.node_id === previous.node_id)) previous.binding_status = 'pending'
    })
  }
  function applyStatus() {
    edit('切换设备绑定状态', draft => {
      const row = draft.nodes.find(row => row.node_id === nodeId)
      if (!row) return
      const target = draft.nodes.find(item => item.node_id === destination)
      for (const mapping of draft.mappings.filter(mapping => mapping.node_id === selectedId)) {
        if (!target) deleteObject(draft, { type: 'mapping', id: mapping.mapping_id })
        else {
          mapping.node_id = target.node_id
          target.binding_status = 'mapped'
          draft.scope.mapping_ids = draft.scope.mapping_ids.filter(id => id !== mapping.mapping_id)
        }
      }
      row.binding_status = binding
      if (binding === 'not_required') row.note = reason
    })
  }
  function modalOk() {
    if (modal === 'delete') {
      if (deleteBlocked || !edit('删除对象及处理依赖', draft => {
        if (kind === 'node' || kind === 'edge' || kind === 'mapping' || kind === 'group') {
          deleteObject(draft, { type: kind, id: selectedId }, destination)
        }
      })) return
      if (group && localGroup === selectedId) setLocalGroup(null)
      if (draft) select({ type: 'model', id: draft.model_id })
    } else if (modal === 'binding') applyStatus()
    setModal(null)
  }

  return <aside className="inspector" aria-label="模型检查器">
    <div className="panel-title"><div><span className="panel-kicker">{locationLabels[kind]}属性</span><h2 title={title}>{title}</h2></div>
      {kind !== 'model' && <button className="icon-button" aria-label="返回模型属性" onClick={() => select({ type: 'model', id: draft.model_id })}>↩</button>}</div>
    <div className="inspector-body" ref={setRoot}>
      {review && <div className="review-strip"><span>{newReview ? '未保存' : checked ? checked.review_status === 'confirmed' ? '已核' : '待核' : '待校验'}</span>
        <code title={selectedId}>{selectedId}</code></div>}
      {node && kind === 'node' && <Section label="工艺节点">
        <TextField label="节点名称" field="name" value={node.name} disabled={disabled}
          commit={value => changeNode('修改节点名称', row => { row.name = value })} />
        <Choice label="节点主类型" field="kind" value={node.kind} options={nodeKinds} disabled={disabled}
          commit={value => { if (value) changeNode('修改节点主类型', row => { row.kind = value }) }} />
        <TextField label="线别" field="line" value={node.line ?? ''} disabled={disabled}
          commit={value => changeNode('修改线别', row => { row.line = value || null })} />
        <Choice label="所属分组" field="group_id" value={node.group_id ?? ''} options={groupOptions} empty="顶层"
          disabled={disabled} commit={value => edit('移动节点至分组', draft => reparent(draft, { type: 'node', id: selectedId }, value || null))} />
        <Choice label="设备绑定状态" field="binding_status" value={node.binding_status} options={bindingStatuses} disabled={disabled}
          commit={value => { if (value) beginBinding(value) }} />
        <div className="detail-fact"><span>配置点数</span><strong>{node.binding_status === 'not_required' ? '不适用' :
          node.binding_status === 'pending' ? '未知' : summary?.nodes.find(row => row.node_id === nodeId)?.point_count ?? '待核'}</strong></div>
        {mapped.map(row => <button className="related-object" key={row.mapping_id} onClick={() => select({ type: 'mapping', id: row.mapping_id })}>
          {row.process_area}<small>{row.mapping_id}</small></button>)}
        <TextField label={node.binding_status === 'not_required' ? '无需绑定理由' : '备注'} field="note"
          value={node.note} disabled={disabled} multiline commit={value => changeNode('编辑节点备注', row => { row.note = value })} />
      </Section>}
      {draft.schema_version === '2.0' && draft.nodes.find(row => row.node_id === nodeId) && node && <NodeV2Fields key={nodeId}
        draft={draft} node={draft.nodes.find(row => row.node_id === nodeId)!} disabled={disabled} locate={ref => select(ref, true)} review={openReview} />}
      {edge && <Section label="方向与通行">
        <Choice label="起点" field="from_id" value={edge.from_id} options={choices(draft, 'node')} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线起点', row => { row.from_id = value }, true) }} />
        <Choice label="终点" field="to_id" value={edge.to_id} options={choices(draft, 'node')} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线终点', row => { row.to_id = value }, true) }} />
        <button className="small-button" disabled={disabled} onClick={() => changeEdge('反转连线方向', row => {
          [row.from_id, row.to_id] = [row.to_id, row.from_id]
        }, true)}>反转方向</button>
        <Choice label="连线分类" field="kind" value={edge.kind} options={edgeKinds} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线分类', row => { row.kind = value }) }} />
        <Choice label="整边拟填状态" field="route_status" value={edge.route_status} options={routeLabels} disabled={disabled}
          commit={value => {
            if (!value) return
            const clearsCaps = draft.schema_version === '2.0' && 'production_capability_ids' in edge &&
              edge.route_status === 'allowed' && value !== 'allowed' &&
              (edge.production_capability_ids.length > 0 || edge.storage_capability_ids.length > 0 || edge.transit_capability_ids.length > 0)
            changeEdge(clearsCaps ? '切换整边状态（将清空已绑定的能力引用）' : '修改放行状态', row => { row.route_status = value }, clearsCaps)
          }} />
        {draft.schema_version === '1.0' && <div className="inline-note">{validation ? validation.permission.edge_ids.includes(edge.edge_id) ? '本次基准校验：许可通行' :
          validation.permission.exclusions.find(item => item.edge_id === selectedId)?.reason ?? '本次基准校验：未列入许可' : '基准许可待校验'}</div>}
        <TextField label="连线备注" field="note" value={edge.note} disabled={disabled}
          commit={value => changeEdge('编辑连线备注', row => { row.note = value })} />
        {matchingEdges.length > 1 && <div className="related-list"><strong>同向原边</strong>{matchingEdges.map(row =>
          <button key={row.edge_id} className="related-object" onClick={() => select({ type: 'edge', id: row.edge_id }, true)}>
            {row.edge_id} · {edgeKinds[row.kind]}</button>)}</div>}
      </Section>}
      {edge && draft.schema_version === '2.0' && 'channel_identity' in edge && <EdgeV2Fields key={edge.edge_id}
        draft={draft} edge={edge} selected={selected} disabled={disabled} locate={ref => select(ref, true)} review={openReview} />}
      {mapping && <Section label="设备映射">
        <button className="related-object" onClick={() => select({ type: 'node', id: mapping.node_id }, true)}>
          节点 · {draft.nodes.find(node => node.node_id === mapping.node_id)?.name ?? mapping.node_id}</button>
        <Choice label="映射目标节点" field="node_id" value={mapping.node_id} options={choices(draft, 'node')} disabled={disabled}
          commit={value => { if (value) changeMapping({ node_id: value }) }} />
        <Choice label="来源标签" field="process_area" value={mapping.process_area}
          options={[...new Set([mapping.process_area, ...draft.device_index.map(row => row.process_area)])].sort().map(value => ({ value, label: value }))}
          disabled={disabled} commit={value => {
            if (!value || value === mapping.process_area) return
            const keys = mappingKeys(draft, { process_area: value, mode: 'all', selected_keys: [] })
            changeMapping({ process_area: value, selected_keys: mapping.mode === 'selected' ? keys : [] })
          }} />
        <Choice label="选择方式" field="mode" value={mapping.mode} options={{ all: '整组', selected: '部分' }} disabled={disabled}
          commit={value => {
            if (!value) return
            const keys = mappingKeys(draft, mapping)
            if (value === 'selected' && !keys.length) return
            changeMapping({ mode: value, selected_keys: value === 'selected' ? keys : [] })
          }} />
        {summary?.mappings.find(row => row.mapping_id === selectedId)?.valid === false && <div className="inline-alert">映射待核，保留原始键供核对。</div>}
        {mapping.mode === 'all' ? <ul className="mapping-keys" data-field="selected_keys">
          {mappingKeys(draft, mapping).map(key => <li key={keyId(key)}>{keyText(key)}</li>)}</ul> :
          <MultiChoice field="selected_keys" label="所选滚床" disabled={disabled}
            options={[...new Map([...mapping.selected_keys, ...mappingKeys(draft, { ...mapping, mode: 'all' })]
              .map(key => [keyId(key), { value: keyId(key), label: keyText(key) }])).values()]}
            value={mapping.selected_keys.map(keyId)} commit={ids => {
              if (ids.length) changeMapping({ selected_keys: ids.map(id => {
                const [plc, tag] = JSON.parse(id) as [string, string]
                return { plc, tag }
              }) })
            }} />}
      </Section>}
      {group && <Section label="分组与布局">
        <TextField label="分组名称" field="name" value={group.name} disabled={disabled}
          commit={value => edit('修改分组名称', model => { model.groups.find(row => row.group_id === selectedId)!.name = value })} />
        <Choice label="父分组" field="parent_group_id" value={group.parent_group_id ?? ''} options={groupOptions} empty="顶层"
          disabled={disabled} commit={value => edit('修改父分组', model => reparent(model, { type: 'group', id: selectedId }, value || null))} />
        {groupPosition && <div className="two-fields">{(['width', 'height'] as const).map(key =>
          <NumericField key={key} label={key === 'width' ? '分组宽度' : '分组高度'} value={groupPosition[key]} positive
            field={key} disabled={disabled} commit={value => edit('调整分组大小', draft => {
              draft.layout.groups = { ...draft.layout.groups, [selectedId]: { ...groupPosition, [key]: value } }
            })} />)}</div>}
        {groupPosition && <div className="two-fields">{(['x', 'y'] as const).map(axis =>
          <NumericField key={axis} label={`分组 ${axis.toUpperCase()}`} value={groupPosition[axis]} field={axis}
            disabled={disabled} commit={value => edit('移动分组', model => {
              const parent = group.parent_group_id ? positions(model).groups.get(group.parent_group_id) : undefined
              const absolute = { ...groupPosition, [axis]: value }
              moveItem(model, { type: 'group', id: selectedId }, { x: absolute.x - (parent?.x ?? 0), y: absolute.y - (parent?.y ?? 0) })
            })} />)}</div>}
        <button className="small-button" onClick={() => setLocalGroup(localGroup === selectedId ? null : selectedId)}>
          {localGroup === selectedId ? '退出局部查看' : '局部查看分组'}</button>
      </Section>}
      {proxy && <Section label="汇总的原始连线">{proxy.originals.map(edge => <button className="related-object" key={edge.edge_id}
        onClick={() => select({ type: 'edge', id: edge.edge_id }, true)}>{edge.edge_id} · {edge.from_id} → {edge.to_id}</button>)}</Section>}
      {!node && !edge && !mapping && !group && !proxy && (draft.schema_version === '2.0' ?
        <ModelV2Fields key={draft.model_id} draft={draft} selected={selected} disabled={disabled} locate={ref => select(ref, true)} review={openReview} /> :
        <><ScopeView scope={draft.scope} locate={ref => select(ref, true)} />
          <Section label="基准清单"><pre>{JSON.stringify(draft.baseline, null, 2)}</pre></Section></>)}
      {review && <ReviewSummary item={review} />}
      <div className="inspector-actions">
        {viewMode === 'physical' && savedReview?.review_status === 'confirmed' && exact && draft.schema_version === '2.0' && (
          <button className="small-button"
            disabled={disabled || !!conflict || needsReconcile || scopeChanged}
            onClick={() => {
              if (hasUnappliedReviewInputs) setWithdrawPendingPanel(true)
              else setWithdrawOpen(true)
            }}>撤回确认</button>
        )}
        {draft.schema_version === '2.0' && (review || kind === 'model') && <button className="small-button" disabled={disabled && viewMode !== 'permission'} onClick={() => openReview(exact)}>{viewMode === 'permission' ? (review ? '查看核对资料' : '查看批量核对') : (review ? '核对对象' : '批量核对')}</button>}
        {viewMode === 'physical' && (['node', 'edge', 'mapping', 'group'].includes(kind)) && <button className="small-button danger" disabled={disabled}
          onClick={() => { setDestination(''); setModal('delete') }}>删除{locationLabels[kind]}</button>}
      </div>
    </div>
    {withdrawOpen && viewMode === 'physical' && exact && <WithdrawModal
      target={exact}
      close={() => setWithdrawOpen(false)}
      locate={ref => select(ref, true)}
    />}
    <Modal open={withdrawPendingPanel} title="撤回前处理暂收核对输入" width={460}
      onCancel={() => setWithdrawPendingPanel(false)}
      footer={<div className="modal-actions">
        <button type="button" className="small-button" onClick={() => setWithdrawPendingPanel(false)}>取消</button>
        {onReturnToReview && <button type="button" className="small-button" onClick={() => {
          setWithdrawPendingPanel(false)
          onReturnToReview()
        }}>返回本次核对</button>}
        <button type="button" className="primary-button" onClick={() => {
          setWithdrawPendingPanel(false)
          onDiscardUnappliedReviewInputs?.()
          setWithdrawOpen(true)
        }}>放弃面板输入并预览撤回</button>
      </div>}>
      <p>暂收的核对面板仍有未应用的暂填输入。请返回面板处理，或放弃面板输入后再预览撤回。</p>
    </Modal>
    <Modal open={modal !== null} title={modal === 'binding' ? '变更设备绑定状态' : `删除${locationLabels[kind]}`}
      onCancel={() => setModal(null)} onOk={modalOk} width={540} cancelText="取消"
      okText={modal === 'delete' ? '确认删除' : '应用'}
      okButtonProps={{ disabled: disabled || (modal === 'delete' && deleteBlocked) ||
        (modal === 'binding' && binding === 'not_required' && !reason.trim()), danger: modal === 'delete' }}>
      {modal === 'delete' && <div className="modal-fields">
        <p>{title}</p>
        {node && <>
          <div className="dependency-list"><strong>关联连线</strong><span>{connected.map(row => row.edge_id).join('、') || '无'}</span>
            <strong>关联映射</strong><span>{mapped.map(row => row.mapping_id).join('、') || '无'}</span></div>
          {(!!connected.length || !!mapped.length) && <Choice label="处理关联连线和映射" value={destination} empty="删除关联连线和映射"
            options={choices(draft, 'node').filter(row => row.value !== selectedId).map(row => ({ ...row, label: `迁移到 ${row.label}` }))}
            commit={setDestination} />}
        </>}
        {group && <p>直接成员和子组移到父组，保留绝对位置：<br />
          {[...draft.nodes.filter(row => row.group_id === selectedId).map(row => row.name),
            ...draft.groups.filter(row => row.parent_group_id === selectedId).map(row => row.name)].join('、') || '无成员'}</p>}
        {deletion?.error && <div role="alert">
          <p>{deletion.error.message}</p><KeyList keys={deletion.error.blockingKeys} locate={ref => select(ref, true)} />
        </div>}
        {deletion?.candidate && draft.schema_version === '2.0' && <DeleteImpact before={draft}
          after={deletePreview?.validated_draft?.schema_version === '2.0' ? deletePreview.validated_draft : deletion.candidate}
          demoted={deletePreview?.review_result?.demoted_keys ?? []} />}
        {deletion?.candidate && !deletePreview && <p role="status">{workflowError?.message ?? '正在核对删除影响…'}</p>}
        {deletePreview?.checklist.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
        {!deletion && <p>清除范围引用 {affectedScopeIds.join('、') || '无'} · 基准清单 {relatedBaseline.join('、') || '无'}</p>}
        <p>布局记录 {node || group ? selectedId : '无'}</p>
      </div>}
      {modal === 'binding' && <div className="modal-fields">
        <p>把 {node?.name} 改为 {bindingStatuses[binding]}。</p>
        {!!mapped.length && <><p>受影响映射：{mapped.map(row => row.mapping_id).join('、')}</p>
          <Choice label="处理现有映射" value={destination} empty="移除现有映射"
            options={choices(draft, 'node').filter(row => row.value !== selectedId).map(row => ({ ...row, label: `迁移到 ${row.label}` }))}
            commit={setDestination} /></>}
        {binding === 'not_required' && <label className="field"><span>无需绑定理由</span>
          <textarea value={reason} onChange={event => setReason(event.target.value)} /></label>}
      </div>}
    </Modal>
  </aside>
}

function DeleteImpact({ before, after, demoted }: { before: DraftV2; after: DraftV2; demoted: ObjectKey[] }) {
  const next = indexV2(after)
  const entries = [...indexV2(before).entries()]
  const deleted = entries.filter(([id]) => !next.has(id)).map(([, entry]) => entry.key)
  const updated = entries.filter(([id, entry]) => next.has(id) && !same(entry.row, next.get(id)?.row))
  const exits = entries.filter(([id, { row }]) => {
    if (!('exit_paths' in row) || !row.exit_paths.length) return false
    const later = next.get(id)?.row
    return !later || ('exit_paths' in later && !same(row.exit_paths, later.exit_paths))
  })
  const selected = new Set(scopeKeysV2(after.scope).map(locationKeyId))
  const removed = scopeKeysV2(before.scope).filter(key => !selected.has(locationKeyId(key)))
  return <section>
    <strong>联动删除</strong><KeyList keys={deleted} />
    <strong>联动退核</strong><KeyList keys={demoted} />
    <details open><summary>13 组范围变化 · 移出 {removed.length} 项</summary>
      {(Object.keys(scopeFieldsV2) as ObjectKey['type'][]).map(type => <div key={type}>
        <strong>{locationLabels[type]}</strong><KeyList keys={removed.filter(key => key.type === type)} />
      </div>)}
    </details>
    {before.scope.purpose !== after.scope.purpose && <p>发布用途转为候选发布。</p>}
    <strong>出路变化</strong>
    {exits.map(([id, entry]) => {
      const later = next.get(id)?.row
      return <details key={id}><summary>{keyLabel(entry.key)}</summary>
        <pre>{JSON.stringify('exit_paths' in entry.row ? entry.row.exit_paths : [], null, 2)}</pre>
        <strong>变更后</strong><pre>{JSON.stringify(later && 'exit_paths' in later ? later.exit_paths : [], null, 2)}</pre>
      </details>
    })}
    <strong>其余联动修改</strong>
    {updated.map(([id, entry]) => <details key={id}><summary>{keyLabel(entry.key)}</summary>
      <div className="field-grid">
        <div><strong>变更前</strong><pre>{JSON.stringify(entry.row, null, 2)}</pre></div>
        <div><strong>变更后</strong><pre>{JSON.stringify(next.get(id)?.row, null, 2)}</pre></div>
      </div>
    </details>)}
    {!same(before.baseline, after.baseline) && <details open><summary>基准清单变化</summary>
      {([...Object.keys(roles), 'conditional_purposes'] as (keyof DraftV2['baseline'])[])
        .filter(key => !same(before.baseline[key], after.baseline[key]))
        .map(key => <p key={key}>{key === 'conditional_purposes' ? '用途独立待核' : roles[key]} ·
          {JSON.stringify(before.baseline[key])} → {JSON.stringify(after.baseline[key])}</p>)}
    </details>}
  </section>
}
