import { useEffect, useState } from 'react'
import { Modal } from 'antd'
import type { Validation } from './api'
import { bindingConflicts, mappingKeys } from './binding'
import type { ViewMode } from './Canvas'
import { Choice, NumericField, Section, TextField } from './Fields'
import { deleteObject, moveItem, positions, project, reparent } from './graph'
import { ancestors, bindingStatuses, edgeKinds, keyId, keyText, nodeKinds, objectKinds, reviewed, routeStatuses } from './model'
import type { Baseline, Confirm, Draft, Mapping, Node, ObjectRef, ReviewKind, Reviewed, Scope } from './model'
import { isDirty, useSession } from './session'

type Change = (label: string, update: (draft: Draft) => void, history?: boolean) => void
type Picker = (ref: ObjectRef, locate?: boolean) => void
type Focus = { path: string; sequence: number }
const reviewOrder: ReviewKind[] = ['mapping', 'node', 'edge']
const scopeKeys = { node: 'node_ids', edge: 'edge_ids', mapping: 'mapping_ids' } as const
const roles: Record<keyof Baseline, string> = {
  pre_start_ids: '喷前启动节点', spray_ids: '喷涂节点',
  stopped_spray_ids: '停喷节点', conditional_edge_ids: '条件连线',
}

function choices(draft: Draft, kind: ReviewKind) {
  if (kind === 'node') return draft.nodes.map(row => ({ value: row.node_id, label: `${row.name} · ${row.node_id}` }))
  if (kind === 'mapping') return draft.mappings.map(row => ({ value: row.mapping_id, label: `${row.process_area} · ${row.mapping_id}` }))
  return draft.edges.map(edge => ({ value: edge.edge_id, label: `${edge.edge_id} · ${edge.from_id} → ${edge.to_id}` }))
}

function ListField({ title, items, value, commit, disabled, field }: {
  title: string; items: ReturnType<typeof choices>; value: string[]; commit: (ids: string[]) => void; disabled: boolean; field: string
}) {
  return <fieldset className="member-list" data-field={field}>
    <legend>{title} <span>{value.length} / {items.length}</span></legend>
    {!items.length && <span className="muted">暂无对象</span>}
    {items.map(item => <label key={item.value}><input type="checkbox" checked={value.includes(item.value)}
      disabled={disabled} onChange={event => commit(event.target.checked ? [...value, item.value] : value.filter(id => id !== item.value))} />
      <span>{item.label}</span></label>)}
  </fieldset>
}

function ModelFields({ draft, validation, disabled, change }: {
  draft: Draft; validation: Validation | null; disabled: boolean; change: Change
}) {
  function scope<K extends keyof Scope>(key: K, value: Scope[K]) {
    change('编辑确认范围', model => { model.scope[key] = value })
  }
  const active = validation?.validated_draft?.scope
  return <>
    <Section label="基本信息">
      <TextField label="模型名称" value={draft.name} disabled={disabled} field="name"
        commit={name => change('修改模型名称', model => { model.name = name })} />
      <div className="detail-fact"><span>模型 ID</span><code>{draft.model_id}</code></div>
    </Section>
    <Section label="工况与确认范围">
      <div className="inline-note">{active ? `当前核验范围 · ${active.purpose === 'confirmed' ? '确认范围' : '候选范围'} · ${active.node_ids.length} 节点 / ${active.edge_ids.length} 连线 / ${active.mapping_ids.length} 映射` : '当前范围待验证'}</div>
      <Choice label="范围用途" field="purpose" value={draft.scope.purpose} commit={value => {
        if (!value) return
        change('切换范围用途', model => {
          model.scope.purpose = value
          if (value === 'candidate') Object.assign(model.scope, { node_ids: [], edge_ids: [], mapping_ids: [] })
        })
      }} disabled={disabled} options={{ candidate: '候选工况', confirmed: '确认范围' }} />
      <TextField label="工况标识" field="context" value={draft.scope.context}
        commit={value => scope('context', value)} disabled={disabled} />
      <TextField label="基准日期" field="as_of" type="date" value={draft.scope.as_of}
        commit={value => scope('as_of', value)} disabled={disabled} />
      {(['node', 'mapping', 'edge'] as const).map(kind => {
        const key = scopeKeys[kind]
        return <ListField key={kind} field={key} title={`范围${objectKinds[kind]}`} items={choices(draft, kind)}
          value={draft.scope[key]} commit={value => scope(key, value)} disabled={disabled || draft.scope.purpose === 'candidate'} />
      })}
    </Section>
    <Section label="静态基准角色" initiallyOpen={false}>
      {(Object.keys(roles) as (keyof Baseline)[]).map(key => <ListField key={key} field={key} title={roles[key]}
        items={choices(draft, key === 'conditional_edge_ids' ? 'edge' : 'node')} value={draft.baseline[key]} disabled={disabled}
        commit={value => change('编辑静态基准角色', model => { model.baseline[key] = value })} />)}
    </Section>
  </>
}

function ReviewFields({ item, disabled, change }: {
  item: Reviewed; disabled: boolean; change: (label: string, update: (row: Reviewed) => void, history?: boolean) => void
}) {
  return <Section label="核对与证据">
    <TextField label="责任人" field="owner" value={item.owner ?? ''} disabled={disabled}
      commit={value => change('编辑责任人', row => { row.owner = value || null })} />
    <TextField label="适用工况" field="context" value={item.context ?? ''} disabled={disabled}
      commit={value => change('编辑适用工况', row => { row.context = value || null })} />
    <TextField label="生效日期" field="effective_from" type="date" value={item.effective_from ?? ''} disabled={disabled}
      commit={value => change('编辑生效日期', row => { row.effective_from = value || null })} />
    {item.evidence.map((entry, index) => <fieldset className="evidence" key={index} data-field="evidence" data-evidence-index={index}>
      <legend>证据 {index + 1}</legend>
      {(['source', 'version_or_date', 'locator'] as const).map(key =>
        <TextField key={key} label={{ source: '来源', version_or_date: '版本或日期', locator: '定位' }[key]}
          field={key} value={entry[key]} disabled={disabled}
          commit={value => change('编辑证据', row => { row.evidence[index][key] = value })} />)}
      <button className="text-button danger" disabled={disabled} onClick={() => change('删除证据', row => { row.evidence.splice(index, 1) })}>删除证据</button>
    </fieldset>)}
    <button className="small-button" disabled={disabled} onClick={() => change('添加证据', row => {
      row.evidence.push({ source: '', version_or_date: '', locator: '' })
    })}>添加证据</button>
  </Section>
}

export function Inspector({ draft, selected, select, disabled, viewMode, localGroup, setLocalGroup, expanded, focus }: {
  draft: Draft | null; selected: ObjectRef; select: Picker; disabled: boolean;
  viewMode: ViewMode;
  localGroup: string | null; setLocalGroup: (group: string | null) => void; expanded: Set<string>; focus: Focus | null
}) {
  const { edit, validation, save, saved, needsReconcile, conflict, busy, unknownSave } = useSession()
  const [modal, setModal] = useState<'delete' | 'binding' | 'confirm' | 'withdraw' | null>(null)
  const [destination, setDestination] = useState('')
  const [binding, setBinding] = useState<Node['binding_status']>('pending')
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState<Confirm>({})
  const [root, setRoot] = useState<HTMLElement | null>(null)
  const selectedId = selected.id
  const kind = selected.type
  const node = draft?.nodes.find(row => kind === 'node' && row.node_id === selectedId)
  const edge = draft?.edges.find(row => kind === 'edge' && row.edge_id === selectedId)
  const mapping = draft?.mappings.find(row => kind === 'mapping' && row.mapping_id === selectedId)
  const group = draft?.groups.find(row => kind === 'group' && row.group_id === selectedId)
  const review = node ?? edge ?? mapping
  const reviewKind = node ? 'node' : edge ? 'edge' : mapping ? 'mapping' : null
  const mapped = draft?.mappings.filter(row => row.node_id === node?.node_id) ?? []
  const checked = reviewKind ? reviewed(validation?.validated_draft ?? null, reviewKind, selectedId) : undefined
  const newReview = !reviewKind || !reviewed(saved, reviewKind, selectedId)
  const consumed = Boolean(draft && !isDirty({ draft, saved }) && !needsReconcile && !conflict && !busy && !unknownSave)
  const summary = validation?.mapping_summary

  useEffect(() => { setModal(null) }, [selectedId, kind])
  useEffect(() => {
    if (!root || !focus) return
    const parts = focus.path.split('/').filter(Boolean).map(part => part.replaceAll('~1', '/').replaceAll('~0', '~'))
    const evidence = parts.indexOf('evidence')
    const evidenceIndex = evidence >= 0 ? parts[evidence + 1] : undefined
    const evidenceRow = evidenceIndex !== undefined ? [...root.querySelectorAll<HTMLElement>('[data-evidence-index]')]
      .find(item => item.dataset.evidenceIndex === evidenceIndex) : undefined
    const field = parts.findLast(part => !/^\d+$/.test(part))
    const container = evidenceIndex !== undefined ? evidenceRow : root
    const target = container && (container.dataset.field === field ? container :
      [...container.querySelectorAll<HTMLElement>('[data-field]')].find(item => item.dataset.field === field))
    if (!target) { root.scrollTo({ top: 0 }); return }
    for (let parent = target.parentElement; parent && parent !== root; parent = parent.parentElement) {
      if (parent instanceof HTMLDetailsElement) parent.open = true
    }
    const input = target.matches('input, select, textarea') ? target : target.querySelector<HTMLElement>('input, select, textarea')
    input?.focus({ preventScroll: true })
    const scrollTarget = input ?? target
    scrollTarget.scrollIntoView({ block: 'nearest' })
  }, [root, focus, selectedId, kind])

  if (!draft) return <aside className="inspector"><div className="panel-title"><div><span className="panel-kicker">属性</span>
    <h2>模型检查器</h2></div></div><p className="empty-inset muted">打开草稿后查看工艺与模型属性。</p></aside>

  function changeReview(label: string, update: (row: Reviewed) => void, history?: boolean) {
    if (!reviewKind) return
    edit(label, draft => {
      const row = reviewed(draft, reviewKind, selectedId)
      if (row) update(row)
    }, history)
  }
  const changeNode = (label: string, update: (row: Node) => void) => edit(label, draft => {
    const row = draft.nodes.find(row => row.node_id === selectedId)
    if (row) update(row)
  })
  const changeEdge = (label: string, update: (row: NonNullable<typeof edge>) => void) => edit(label, draft => {
    const row = draft.edges.find(row => row.edge_id === selectedId)
    if (row) update(row)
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
  const relatedBaseline = Object.entries(draft.baseline).filter(([key, ids]) =>
    node ? key !== 'conditional_edge_ids' && ids.includes(selectedId) :
      edge ? key === 'conditional_edge_ids' && ids.includes(selectedId) : false).map(([key]) => roles[key as keyof Baseline])
  const proxy = kind === 'proxy' ? project(draft, { localGroup, expanded, permission: viewMode === 'permission' ? validation?.permission : undefined })
    .links.find(link => link.id === selectedId) : null
  const groupOptions = draft.groups.filter(row => !group || (row.group_id !== group.group_id &&
    !ancestors(draft.groups, row.parent_group_id).includes(group.group_id))).map(row => ({ value: row.group_id, label: row.name }))
  const groupPosition = group ? positions(draft).groups.get(selectedId) : undefined
  const title = node?.name ?? group?.name ?? mapping?.process_area ?? (edge ? `连线 ${edge.edge_id}` : proxy ? '汇总连线' : draft.name)
  const canConfirm = !disabled && consumed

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
      const row = draft.nodes.find(row => row.node_id === selectedId)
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
  function confirmModal() {
    setConfirm(reviewKind ? { [reviewKind]: [selectedId] } : {})
    setModal('confirm')
  }
  function modalOk() {
    if (modal === 'delete') {
      edit('删除对象及处理依赖', draft => deleteObject(draft, selected, destination))
      if (group && localGroup === selectedId) setLocalGroup(null)
      if (draft) select({ type: 'model', id: draft.model_id })
    } else if (modal === 'binding') applyStatus()
    else if (modal === 'withdraw') changeReview('撤回确认', row => { row.review_status = 'draft' }, false)
    else if (modal === 'confirm') void save(confirm)
    setModal(null)
  }

  return <aside className="inspector" aria-label="模型检查器">
    <div className="panel-title"><div><span className="panel-kicker">{objectKinds[kind]}属性</span><h2 title={title}>{title}</h2></div>
      {kind !== 'model' && <button className="icon-button" aria-label="返回模型属性" onClick={() => select({ type: 'model', id: draft.model_id })}>↩</button>}</div>
    <div className="inspector-body" ref={setRoot}>
      {review && <div className="review-strip"><span>{newReview ? '未保存' : checked ? checked.review_status === 'confirmed' ? '已核' : '待核' : '待验证'}</span>
        <code title={selectedId}>{selectedId}</code></div>}
      {node && <Section label="工艺节点">
        <TextField label="节点名称" field="name" value={node.name} disabled={disabled}
          commit={value => changeNode('修改节点名称', row => { row.name = value })} />
        <Choice label="节点类型" field="kind" value={node.kind} options={nodeKinds} disabled={disabled}
          commit={value => { if (value) changeNode('修改节点类型', row => { row.kind = value }) }} />
        <TextField label="线别" field="line" value={node.line ?? ''} disabled={disabled}
          commit={value => changeNode('修改线别', row => { row.line = value || null })} />
        <Choice label="所属分组" field="group_id" value={node.group_id ?? ''} options={groupOptions} empty="顶层"
          disabled={disabled} commit={value => edit('移动节点至分组', draft => reparent(draft, { type: 'node', id: selectedId }, value || null))} />
        <Choice label="设备绑定状态" field="binding_status" value={node.binding_status} options={bindingStatuses} disabled={disabled}
          commit={value => { if (value) beginBinding(value) }} />
        <div className="detail-fact"><span>配置点数</span><strong>{node.binding_status === 'not_required' ? '不适用' :
          node.binding_status === 'pending' ? '未知' : summary?.nodes.find(row => row.node_id === selectedId)?.point_count ?? '待核'}</strong></div>
        {mapped.map(row => <button className="related-object" key={row.mapping_id} onClick={() => select({ type: 'mapping', id: row.mapping_id })}>
          {row.process_area}<small>{row.mapping_id}</small></button>)}
        <TextField label={node.binding_status === 'not_required' ? '无需绑定理由' : '备注'} field="note"
          value={node.note} disabled={disabled} multiline commit={value => changeNode('编辑节点备注', row => { row.note = value })} />
      </Section>}
      {edge && <Section label="方向与通行">
        <Choice label="起点" field="from_id" value={edge.from_id} options={choices(draft, 'node')} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线起点', row => { row.from_id = value }) }} />
        <Choice label="终点" field="to_id" value={edge.to_id} options={choices(draft, 'node')} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线终点', row => { row.to_id = value }) }} />
        <button className="small-button" disabled={disabled} onClick={() => changeEdge('反转连线方向', row => {
          [row.from_id, row.to_id] = [row.to_id, row.from_id]
        })}>反转方向</button>
        <Choice label="连线用途" field="kind" value={edge.kind} options={edgeKinds} disabled={disabled}
          commit={value => { if (value) changeEdge('修改连线用途', row => { row.kind = value }) }} />
        <Choice label="物理边放行状态" field="route_status" value={edge.route_status} options={routeStatuses} disabled={disabled}
          commit={value => { if (value) changeEdge('修改放行状态', row => { row.route_status = value }) }} />
        <div className="inline-note">{validation ? validation.permission.edge_ids.includes(edge.edge_id) ? '本次基准校验：许可通行' :
          validation.permission.exclusions.find(item => item.edge_id === selectedId)?.reason ?? '本次基准校验：未列入许可' : '基准许可待验证'}</div>
        <TextField label="连线备注" field="note" value={edge.note} disabled={disabled}
          commit={value => changeEdge('编辑连线备注', row => { row.note = value })} />
        {matchingEdges.length > 1 && <div className="related-list"><strong>同向原边</strong>{matchingEdges.map(row =>
          <button key={row.edge_id} className="related-object" onClick={() => select({ type: 'edge', id: row.edge_id }, true)}>
            {row.edge_id} · {edgeKinds[row.kind]}</button>)}</div>}
      </Section>}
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
          <ListField field="selected_keys" title="所选滚床" disabled={disabled}
            items={[...new Map([...mapping.selected_keys, ...mappingKeys(draft, { ...mapping, mode: 'all' })]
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
      {!node && !edge && !mapping && !group && !proxy && <ModelFields draft={draft} validation={validation} disabled={disabled} change={edit} />}
      {review && <ReviewFields key={selectedId} item={review} disabled={disabled} change={changeReview} />}
      <div className="inspector-actions">
        {review?.review_status === 'confirmed' && <button className="small-button" disabled={disabled}
          onClick={() => setModal('withdraw')}>撤回确认</button>}
        {(review || kind === 'model') && <button className="small-button" disabled={!canConfirm}
          title={canConfirm ? undefined : '保存业务字段和设备对账后可确认'} onClick={confirmModal}>{review ? '显式确认' : '批量确认对象'}</button>}
        {(node || edge || mapping || group) && <button className="small-button danger" disabled={disabled}
          onClick={() => { setDestination(''); setModal('delete') }}>删除{objectKinds[kind]}</button>}
      </div>
      {review && !consumed && <p className="muted saved-first">保存属性和证据后，可提交显式确认。</p>}
    </div>
    <Modal open={modal !== null} title={modal === 'confirm' ? '确认已保存对象' : modal === 'binding' ? '变更设备绑定状态' :
      modal === 'withdraw' ? '撤回已存确认' : `删除${objectKinds[kind]}`}
      onCancel={() => setModal(null)} onOk={modalOk} width={540} cancelText="取消"
      okText={modal === 'confirm' ? '提交确认' : modal === 'delete' ? '确认删除' : '应用'}
      okButtonProps={{ disabled: disabled || (modal === 'confirm' && (!canConfirm || !Object.values(confirm).some(ids => ids?.length))) ||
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
        <p>清除范围引用 {affectedScopeIds.join('、') || '无'} · 静态角色 {relatedBaseline.join('、') || '无'} · 布局记录 {node || group ? selectedId : '无'}</p>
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
      {modal === 'withdraw' && <p>撤回 {title} 的确认。保存时由服务端重新核对依赖和确认范围。</p>}
      {modal === 'confirm' && <div className="modal-fields">
        <p>按映射、节点、连线顺序选择。已保存的相互依赖对象可以一起提交。</p>
        {reviewOrder.map(kind => <ListField key={kind} title={objectKinds[kind]} field={kind} items={choices(draft, kind)}
          value={confirm[kind] ?? []} commit={ids => setConfirm(current => ({ ...current, [kind]: ids }))} disabled={!canConfirm} />)}
      </div>}
    </Modal>
  </aside>
}
