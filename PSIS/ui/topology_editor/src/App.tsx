import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ConfigProvider, Modal } from 'antd'
import { ReactFlowProvider } from '@xyflow/react'
import { api } from './api'
import type { Comparison, ModelSummary } from './api'
import { Canvas, setCollapsed } from './Canvas'
import type { ViewMode } from './Canvas'
import { DeviceBrowser } from './DeviceBrowser'
import type { DeviceLocation } from './DeviceBrowser'
import { Choice, NumericField } from './Fields'
import { addEdge, existingGroup } from './graph'
import { Inspector } from './Inspector'
import { ancestors, keyId, keyText, nodeKinds, objectKinds, reviewFields } from './model'
import type { Draft, Issue, Node, ObjectRef } from './model'
import { canEdit, isDirty, useSession } from './session'
import type { CreateFields } from './session'

type ActionDialog = 'open' | 'model' | 'node' | 'group' | 'edge' | 'bottom' | 'conflict' | null
type ModelAction = { id: string; create?: CreateFields }
const shanghaiDate = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date())
const theme = { token: { colorPrimary: '#197260', colorText: '#1c302e', borderRadius: 8, fontFamily: 'inherit' } }

function exportLocal(draft: Draft) {
  const blob = new Blob([JSON.stringify(draft, null, 2) + '\n'], { type: 'application/json' })
  const objectUrl = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = objectUrl
  link.download = 'PSIS-local-draft.json'
  link.click()
  setTimeout(() => URL.revokeObjectURL(objectUrl), 1000)
}

export function App() {
  return <ConfigProvider theme={theme}><Workspace /></ConfigProvider>
}

function Workspace() {
  const session = useSession()
  const { draft, revision, digest, token, needsReconcile, busy, validation, validating, issues, unknownSave, confirmationReceipt,
    conflict, inputBlocked, notice, edit, open, save, validate, undo, redo, upload } = session
  const [selected, setSelected] = useState<ObjectRef>({ type: 'model', id: '' })
  const [viewMode, setViewMode] = useState<ViewMode>('physical')
  const [fitSignal, setFitSignal] = useState(0)
  const [locateSignal, setLocateSignal] = useState(0)
  const [expanded, setExpanded] = useState(new Set<string>())
  const [groupFilter, setLocalGroup] = useState<string | null>(null)
  const localGroup = existingGroup(draft, groupFilter)
  const [deviceLocation, setDeviceLocation] = useState<DeviceLocation | null>(null)
  const [fieldFocus, setFieldFocus] = useState<{ path: string; sequence: number } | null>(null)
  const [movingBackground, setMovingBackground] = useState(false)
  const [models, setModels] = useState<ModelSummary[]>([])
  const [modelListIssues, setModelListIssues] = useState<Issue[]>([])
  const [modelListError, setModelListError] = useState('')
  const [dialog, setDialog] = useState<ActionDialog>(null)
  const modelFlow = useRef(0)
  const [pendingModel, setPendingModel] = useState<ModelAction | null>(null)
  const [modelId, setModelId] = useState('')
  const [name, setName] = useState('')
  const [context, setContext] = useState('')
  const [asOf, setAsOf] = useState(shanghaiDate)
  const [nodeKind, setNodeKind] = useState<Node['kind']>('process')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [dialogError, setDialogError] = useState('')
  const [diagnosticTab, setDiagnosticTab] = useState<'issues' | 'unassigned' | 'reconcile' | 'permission' | 'confirmation'>('issues')
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(true)
  const isPhysical = viewMode === 'physical'
  const dirty = isDirty(session)
  const editable = isPhysical && canEdit(session)
  const permission = validation?.permission
  const selectedRef = useMemo<ObjectRef>(() => {
    if (!draft) return { type: 'model', id: '' }
    const objects = { node: draft.nodes.map(row => row.node_id), edge: draft.edges.map(row => row.edge_id),
      mapping: draft.mappings.map(row => row.mapping_id), group: draft.groups.map(row => row.group_id) }
    if (selected.type !== 'model' && selected.type !== 'proxy' && objects[selected.type].includes(selected.id) ||
        selected.type === 'proxy') return selected
    return { type: 'model', id: draft.model_id }
  }, [draft, selected])

  const refreshList = useCallback(() => {
    let live = true
    api.models().then(response => {
      if (!live) return
      setModels(response.models); setModelListIssues(response.issues); setModelListError('')
    }, (error: Error) => { if (live) setModelListError(error.message) })
    return () => { live = false }
  }, [])
  useEffect(refreshList, [refreshList, token])
  useEffect(() => {
    if (groupFilter === null || localGroup !== null) return
    setLocalGroup(null)
    setExpanded(new Set())
  }, [groupFilter, localGroup])
  useEffect(() => {
    if (confirmationReceipt?.failed.length) {
      setDiagnosticTab('confirmation')
      setDiagnosticsOpen(true)
    } else if (confirmationReceipt) {
      setDiagnosticTab(current => current === 'confirmation' ? 'issues' : current)
    }
  }, [confirmationReceipt])
  useEffect(() => {
    if (!draft || !digest || busy || conflict || inputBlocked || unknownSave) return
    const timer = setTimeout(() => { void validate() }, 380)
    return () => clearTimeout(timer)
  }, [draft, digest, revision, busy, token, conflict, inputBlocked, unknownSave, validate])
  useEffect(() => {
    const focused = () => { if (document.visibilityState === 'visible' && !useSession.getState().conflict) void validate() }
    window.addEventListener('focus', focused)
    document.addEventListener('visibilitychange', focused)
    return () => { window.removeEventListener('focus', focused); document.removeEventListener('visibilitychange', focused) }
  }, [validate])
  useEffect(() => {
    function beforeUnload(event: BeforeUnloadEvent) {
      const current = useSession.getState()
      if (isDirty(current) || current.needsReconcile || current.unknownSave || current.busy === 'saving') {
        event.preventDefault()
        event.returnValue = ''
      }
    }
    function keydown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.defaultPrevented) return
      const element = event.target
      const key = event.key.toLowerCase()
      if (key === 's') {
        event.preventDefault()
        if (isPhysical && !(element instanceof HTMLInputElement && element.type === 'file')) {
          if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) element.blur()
          void save()
        }
      }
      if (!isPhysical || (element instanceof HTMLElement && element.closest('input, textarea, select, [contenteditable]'))) return
      if (key === 'z' || key === 'y') {
        event.preventDefault()
        if (key === 'y' || event.shiftKey) redo()
        else undo()
      }
    }
    window.addEventListener('beforeunload', beforeUnload)
    window.addEventListener('keydown', keydown)
    return () => { window.removeEventListener('beforeunload', beforeUnload); window.removeEventListener('keydown', keydown) }
  }, [isPhysical, save, undo, redo])

  const select = useCallback((ref: ObjectRef, locate = false) => {
    setSelected(ref)
    if (!locate || !draft) return
    const nodeIds = new Set<string>()
    const groupIds = new Set<string>()
    if (ref.type === 'node') nodeIds.add(ref.id)
    if (ref.type === 'group') groupIds.add(ref.id)
    if (ref.type === 'mapping') {
      const mapping = draft.mappings.find(row => row.mapping_id === ref.id)
      if (mapping) nodeIds.add(mapping.node_id)
    }
    if (ref.type === 'edge') {
      const edge = draft.edges.find(row => row.edge_id === ref.id)
      if (edge) { nodeIds.add(edge.from_id); nodeIds.add(edge.to_id) }
    }
    for (const id of nodeIds) {
      const node = draft.nodes.find(row => row.node_id === id)
      ancestors(draft.groups, node?.group_id ?? null).forEach(group => groupIds.add(group))
    }
    if (ref.type === 'group') {
      const group = draft.groups.find(row => row.group_id === ref.id)
      ancestors(draft.groups, group?.parent_group_id ?? null).forEach(group => groupIds.add(group))
    }
    if (viewMode === 'permission' && (!permission || [...nodeIds].some(id => !permission.node_ids.includes(id)) ||
        (ref.type === 'edge' && !permission.edge_ids.includes(ref.id)))) setViewMode('physical')
    setExpanded(groupIds)
    setLocalGroup(null)
    setLocateSignal(signal => signal + 1)
  }, [draft, permission, viewMode])

  const toggleGroup = useCallback((id: string) => {
    if (expanded.has(id)) {
      setExpanded(current => new Set([...current].filter(group => group !== id)))
    } else if (editable) {
      edit('折叠或展开分组', draft => setCollapsed(draft, id))
    } else {
      setExpanded(current => new Set(current).add(id))
    }
  }, [edit, editable, expanded])

  function jumpIssue(issue: Issue) {
    if (!draft) return
    const types = ['node', 'edge', 'group', 'mapping'] as const
    const type = types.find(type => type === issue.object_type)
    if (type && issue.object_id) select({ type, id: issue.object_id }, true)
    else select({ type: 'model', id: draft.model_id })
    if (issue.path) setFieldFocus(previous => ({ path: issue.path, sequence: (previous?.sequence ?? 0) + 1 }))
    const key = issue.keys?.[0]
    const viaMapping = issue.object_type === 'mapping' && draft.mappings.find(row => row.mapping_id === issue.object_id)
    const row = key ? draft.device_index.find(row => keyId(row) === keyId(key)) : undefined
    const area = viaMapping ? viaMapping.process_area : row?.process_area
    if (area) setDeviceLocation(previous => ({ sequence: (previous?.sequence ?? 0) + 1, area, key }))
  }

  function launch(kind: ActionDialog) {
    modelFlow.current += 1
    setDialogError('')
    setModelId(draft?.model_id ?? '')
    setName('')
    setContext(''); setAsOf(shanghaiDate()); setNodeKind('process')
    setFrom(selectedRef.type === 'node' ? selectedRef.id : '')
    setTo('')
    setDialog(kind)
  }

  function cancelDialog() {
    if (useSession.getState().busy === 'opening') return
    modelFlow.current += 1
    useSession.getState().cancelPreparation()
    setDialog(null)
  }

  function cancelPendingModel() {
    modelFlow.current += 1
    setPendingModel(null)
  }

  async function performModel(action: ModelAction) {
    const flow = ++modelFlow.current
    const opened = await open(action.id, action.create)
    if (flow !== modelFlow.current) return
    if (opened) {
      setSelected({ type: 'model', id: action.id }); setViewMode('physical'); setExpanded(new Set())
      setLocalGroup(null); setDeviceLocation(null); setFieldFocus(null); setMovingBackground(false)
      setDialog(null); setDiagnosticTab('issues')
      refreshList()
    } else setDialogError(useSession.getState().notice)
  }

  function requestModel(action: ModelAction) {
    const current = useSession.getState()
    if (current.busy) return
    if (isDirty(current) || current.needsReconcile || current.unknownSave) setPendingModel(action)
    else void performModel(action)
  }

  function onDialogOk() {
    if (dialog === 'open') { if (modelId.trim()) requestModel({ id: modelId }); return }
    if (dialog === 'model') {
      if (name.trim() && context.trim() && asOf) requestModel({ id: crypto.randomUUID(), create: { name, context, as_of: asOf } })
      return
    }
    if (!draft || !editable) return
    const id = crypto.randomUUID()
    if (dialog === 'node') {
      edit('新增节点', model => model.nodes.push({
        ...reviewFields(), node_id: id, name, kind: nodeKind, line: null,
        group_id: localGroup, binding_status: 'pending', note: '',
      }))
      select({ type: 'node', id })
    } else if (dialog === 'group') {
      edit('新增分组', model => {
        model.groups.push({ group_id: id, name, parent_group_id: localGroup })
      })
      select({ type: 'group', id })
    } else if (dialog === 'edge') {
      edit('新增连线', model => addEdge(model, from, to, id))
      select({ type: 'edge', id })
    }
    setDialog(null)
  }

  function switchView(mode: ViewMode) {
    setViewMode(mode)
    setMovingBackground(false)
    if (mode === 'permission') {
      setDiagnosticTab('permission')
      if (!conflict) void validate()
    } else if (diagnosticTab === 'permission') setDiagnosticTab('issues')
  }

  const dialogNames = { open: '打开草稿', model: '新建工艺模型', node: '新建节点', group: '新建分组',
    edge: '新增连线', bottom: '工艺底图', conflict: '保存冲突与设备对账' }
  const background = draft?.layout.background
  const comparison = conflict?.error.conflict?.comparison ?? session.comparison
  const remoteRevision = conflict?.error.conflict?.current_revision
  const readLabel = busy === 'saving' ? '正在保存' : busy === 'opening' ? '正在打开' : busy === 'preparing' ? '正在读取设备配置' :
    dirty ? '未保存' : '已保存'
  const status = digest && !inputBlocked ? needsReconcile ? '设备待对账' : '设备配置已读取' : '设备配置不可用'

  return <div className="editor-shell">
    <header className="app-header">
      <div className="app-brand"><div className="brand-mark" aria-hidden="true"><i></i><i></i><i></i></div>
        <div><div className="brand-name">PSIS</div><div className="brand-title">工艺模型编辑器</div></div></div>
      {draft && <div className="header-model"><strong title={draft.name}>{draft.name}</strong><span>修订 {revision}</span>
        <span className={dirty ? 'state-badge dirty' : 'state-badge'}>{readLabel}</span></div>}
      <div className="server-state"><span className={digest ? 'live-dot' : 'live-dot idle'}></span>
        <span>本机工作区</span>{draft && <span className="device-state" title={digest ?? status}>{status}</span>}</div>
    </header>
    <nav className="main-toolbar" aria-label="主工具栏">
      <div className="toolbar-group">
        <button onClick={() => launch('model')} disabled={!!busy}>新建</button>
        <button onClick={() => launch('open')} disabled={!!busy}>打开</button>
        <button className="primary-button" onClick={() => { void save() }}
          disabled={!editable || !!conflict || (!dirty && !needsReconcile)}>保存</button>
      </div>
      <div className="toolbar-group">
        <button aria-label="撤销" title={session.past.at(-1)?.label ?? '撤销'} disabled={!editable || !session.past.length} onClick={undo}>
          <span aria-hidden="true">↶</span> 撤销</button>
        <button aria-label="重做" title={session.future.at(-1)?.label ?? '重做'} disabled={!editable || !session.future.length} onClick={redo}>
          <span aria-hidden="true">↷</span> 重做</button>
        <button disabled={!draft} onClick={() => setFitSignal(number => number + 1)}>适应画布</button>
      </div>
      <div className="toolbar-group toolbar-end">
        <button onClick={() => { void validate() }} disabled={!draft || !!busy || !digest || unknownSave}>
          {validating ? '校验中…' : '校验'}</button>
        <div className="view-switch" aria-label="图视图">
          <button aria-pressed={isPhysical} onClick={() => switchView('physical')}>物理图</button>
          <button aria-pressed={!isPhysical} disabled={!draft} onClick={() => switchView('permission')}>基准许可图</button>
        </div>
      </div>
    </nav>
    <main className="workspace">
      <DeviceBrowser key={`devices-${token}`} draft={draft} editable={editable} selected={selectedRef}
        onSelect={select} location={deviceLocation} />
      <section className="graph-workspace" aria-label="工艺画布">
        <div className="canvas-header">
          <div><h1>{isPhysical ? '工艺画布' : '基准许可图'}</h1>
            {draft && <span className="canvas-subtext">{isPhysical ? `${draft.nodes.length} 节点 · ${draft.edges.length} 条连线` :
              validation ? `修订 ${validation.revision} · ${validation.device_sha256?.slice(0, 12)} · ${permission?.edge_ids.length ?? 0} 条许可连线` : '许可待验证'}</span>}</div>
          <div className="canvas-tools">
            {localGroup && <button className="small-button teal" onClick={() => { setLocalGroup(null); setExpanded(new Set()) }}>退出局部查看</button>}
            {isPhysical && <>
              <button className="small-button" disabled={!editable} onClick={() => launch('node')}>＋ 节点</button>
              <button className="small-button" disabled={!editable || !draft?.nodes.length} onClick={() => launch('edge')}>＋ 连线</button>
              <button className="small-button" disabled={!editable} onClick={() => launch('group')}>＋ 分组</button>
              <button className="small-button" disabled={!draft} onClick={() => launch('bottom')}>底图</button>
            </>}
          </div>
        </div>
        {(notice || conflict || unknownSave || (draft && needsReconcile)) && <div className="status-strip" role="status">
          <span>{notice || (needsReconcile ? '设备配置已有变化，保存本次对账以建立新修订。' : '')}</span>
          {conflict && <button className="text-button" onClick={() => launch('conflict')}>查看冲突</button>}
          {unknownSave && <>
            <button className="text-button" onClick={() => { void session.verifySave() }}>查询已存状态</button>
            {draft && <button className="text-button" onClick={() => exportLocal(draft)}>保留本地副本</button>}
            {session.checkedSave && <button className="text-button" onClick={() => requestModel({ id: draft!.model_id })}>重新打开</button>}
            {session.checkedSave?.revision === revision && session.checkedSave?.device_sha256 === digest &&
              <button className="text-button" onClick={session.resumeAfterCheck}>继续编辑</button>}
          </>}
        </div>}
        {draft ? <ReactFlowProvider key={token}>
          <Canvas draft={draft} viewMode={viewMode} editable={editable} validation={validation}
            selected={selectedRef} select={select} localGroup={localGroup} expanded={expanded} toggleGroup={toggleGroup}
            fitSignal={fitSignal} locateSignal={locateSignal} movingBackground={movingBackground} />
        </ReactFlowProvider> : <div className="start-screen">
          <div className="start-panel">
            <span className="start-mark" aria-hidden="true">⇢</span><h1>工艺模型工作区</h1>
            <p>打开已有草稿，或新建模型开始布置节点与连线。</p>
            <div className="start-actions"><button className="primary-button" onClick={() => launch('open')}>打开草稿</button>
              <button className="small-button" onClick={() => launch('model')}>新建工艺模型</button></div>
            {!!models.length && <div className="recent-models">
              {models.map(model => <button className="model-row" key={model.model_id} disabled={!!busy}
                onClick={() => requestModel({ id: model.model_id })}><strong>{model.name}</strong><span>修订 {model.revision}</span></button>)}
            </div>}
            {modelListError && <p className="inline-alert">{modelListError}</p>}
          </div>
        </div>}
        {draft && <div className="legend"><span><i className="legend-line allowed"></i>允许</span><span><i className="legend-line conditional"></i>条件</span>
          <span><i className="legend-line blocked"></i>禁行</span><span><i className="legend-line unknown"></i>未知</span>
          {movingBackground && <span className="teal">拖动底图模式 <button className="text-button" onClick={() => setMovingBackground(false)}>结束</button></span>}</div>}
      </section>
      <Inspector draft={draft} selected={selectedRef} select={select} disabled={!editable}
        viewMode={viewMode}
        localGroup={localGroup} setLocalGroup={group => {
          setLocalGroup(group)
          setExpanded(new Set(group && draft ? ancestors(draft.groups, group) : []))
        }} expanded={expanded} focus={fieldFocus} />
    </main>
    <section className={`diagnostics ${diagnosticsOpen ? '' : 'closed'}`} aria-label="校验与对账">
      <div className="diagnostic-header"><button className="diagnostic-toggle" aria-expanded={diagnosticsOpen}
        onClick={() => setDiagnosticsOpen(visible => !visible)}>{diagnosticsOpen ? '⌄' : '›'} 校验与对账</button>
        <div className="diagnostic-tabs">
          <button aria-pressed={diagnosticTab === 'issues'} onClick={() => { setDiagnosticTab('issues'); setDiagnosticsOpen(true) }}>问题 {(draft ? issues : modelListIssues).length}</button>
          <button aria-pressed={diagnosticTab === 'unassigned'} onClick={() => { setDiagnosticTab('unassigned'); setDiagnosticsOpen(true) }}>未归属 {validation?.mapping_summary?.unassigned_keys.length ?? '—'}</button>
          <button aria-pressed={diagnosticTab === 'reconcile'} onClick={() => { setDiagnosticTab('reconcile'); setDiagnosticsOpen(true) }}>设备对账</button>
          <button aria-pressed={diagnosticTab === 'permission'} onClick={() => { setDiagnosticTab('permission'); setDiagnosticsOpen(true) }}>许可核验</button>
          {!!confirmationReceipt?.failed.length && <button aria-pressed={diagnosticTab === 'confirmation'}
            onClick={() => { setDiagnosticTab('confirmation'); setDiagnosticsOpen(true) }}>确认回执 {confirmationReceipt.failed.length}</button>}
        </div>
      </div>
      {diagnosticsOpen && <div className="diagnostic-body">
        {diagnosticTab === 'issues' && <>
          {(draft ? issues : modelListIssues).map((issue, index) => <IssueRow key={index} issue={issue} jump={jumpIssue} />)}
          {!(draft ? issues : modelListIssues).length && <p className="muted">{validating ? '正在校验当前工作稿…' : validation ? '本次校验无诊断' : '暂无诊断'}</p>}
        </>}
        {diagnosticTab === 'unassigned' && <>
          {(validation?.mapping_summary?.unassigned_keys ?? []).map(key => <button className="issue-row" key={keyId(key)}
            onClick={() => jumpIssue({ severity: 'review', code: '', message: '', suggestion: '', object_type: 'device', object_id: null, keys: [key], path: '' })}>
            <span className="issue-level review">未归属</span><code>{keyText(key)}</code></button>)}
          {!validation?.mapping_summary?.unassigned_keys.length && <p className="muted">{validation ? '无未归属键' : '归属待核验'}</p>}
        </>}
        {diagnosticTab === 'reconcile' && (comparison ? <Comparisons comparison={comparison} /> : <p className="muted">
          {needsReconcile ? '当前设备配置待同步。保存后将记录本次对账。' : digest ? `当前设备摘要 ${digest}` : '设备配置尚未读取'}</p>)}
        {diagnosticTab === 'permission' && <>
          {permission && <p className="muted">修订 {validation?.revision} · 摘要 {validation?.device_sha256} ·
            {permission.state === 'valid' ? ' 许可范围已核' : permission.state === 'candidate' ? ' 候选工况' : ' 校验未通过'}</p>}
          {!permission && <p className="muted">许可结果待验证。</p>}
          {permission?.exclusions.map(row => <button className="issue-row" key={row.edge_id}
            onClick={() => select({ type: 'edge', id: row.edge_id }, true)}><code>{row.edge_id}</code>{row.reason}</button>)}
        </>}
        {diagnosticTab === 'confirmation' && confirmationReceipt && <>
          <p className="muted">修订 {confirmationReceipt.revision} 已保存。以下对象保留待核状态。</p>
          {confirmationReceipt.failed.map(({ type, id, issues }) => <div key={JSON.stringify([type, id])}>
            {issues.length ? issues.map((issue, index) => <IssueRow key={index} issue={issue} jump={jumpIssue} />) :
              <button className="issue-row" onClick={() => select({ type, id }, true)}>{objectKinds[type]} {id} · 服务端保留待核状态</button>}
          </div>)}
        </>}
      </div>}
    </section>
    <Modal title={dialog ? dialogNames[dialog] : ''} open={dialog !== null} width={dialog === 'conflict' ? 650 : 480}
      onCancel={cancelDialog} onOk={onDialogOk} okText="应用" cancelText="取消"
      footer={dialog === 'bottom' || dialog === 'conflict' ? null : undefined}
      confirmLoading={busy === 'opening'} closable={busy !== 'opening'}
      cancelButtonProps={{ disabled: busy === 'opening' }}
      okButtonProps={{ loading: busy === 'preparing', disabled: dialog === 'open' ? !!busy || !modelId.trim() : dialog === 'model' ? !!busy || !name.trim() || !context.trim() || !asOf :
        dialog === 'edge' ? !editable || !from || !to : !editable || !name.trim() }}>
      {dialog === 'open' && <div className="modal-fields">
        {models.map(model => <button className="model-row" key={model.model_id} disabled={!!busy} onClick={() => setModelId(model.model_id)}>
          <strong>{model.name}</strong><span>{model.model_id} · 修订 {model.revision}</span></button>)}
        <label className="field"><span>模型 ID</span><input value={modelId} onChange={event => setModelId(event.target.value)} /></label>
        {modelListIssues.map((issue, index) => <p key={index} className="inline-alert">{issue.message}</p>)}
      </div>}
      {(dialog === 'model' || dialog === 'node' || dialog === 'group') && <div className="modal-fields">
        <label className="field"><span>{dialog === 'model' ? '模型名称' : dialog === 'node' ? '节点名称' : '分组名称'}</span>
          <input value={name} onChange={event => setName(event.target.value)} /></label>
        {dialog === 'node' && <Choice label="节点类型" value={nodeKind} options={nodeKinds}
          commit={value => { if (value) setNodeKind(value) }} />}
        {dialog === 'model' && <>
          <label className="field"><span>工况标识</span><input value={context} onChange={event => setContext(event.target.value)} /></label>
          <label className="field"><span>基准日期</span><input type="date" value={asOf} onChange={event => setAsOf(event.target.value)} /></label>
        </>}
      </div>}
      {dialog === 'edge' && <div className="modal-fields">{(['起点', '终点'] as const).map((label, index) =>
        <Choice key={label} label={label} value={index ? to : from} empty="选择节点"
          options={draft?.nodes.map(node => ({ value: node.node_id, label: `${node.name} · ${node.node_id}` })) ?? []}
          commit={index ? setTo : setFrom} />)}</div>}
      {dialog === 'bottom' && <div className="modal-fields">
        <label className="field"><span>导入 PNG 或 JPEG</span><input type="file" accept="image/png,image/jpeg" disabled={!editable}
          onChange={event => { const file = event.target.files?.[0]; if (file) void upload(file); event.currentTarget.value = '' }} /></label>
        {background && <>
          <code className="break-text">{background.path}</code>
          <label className="simple-check"><input type="checkbox" checked={background.visible} disabled={!editable}
            onChange={event => edit('设置底图可见性', draft => { draft.layout.background!.visible = event.target.checked })} />显示底图</label>
          <div className="two-fields">{(['x', 'y'] as const).map(axis => <NumericField key={axis} label={`底图 ${axis.toUpperCase()}`}
            value={background[axis]} disabled={!editable} commit={value => edit('平移底图', draft => { draft.layout.background![axis] = value })} />)}</div>
          <NumericField label="底图缩放" value={background.scale} positive disabled={!editable}
            commit={value => edit('缩放底图', draft => { draft.layout.background!.scale = value })} />
          <button className="small-button" disabled={!editable || !background.visible} onClick={() => {
            setMovingBackground(true); setDialog(null)
          }}>在画布拖动底图</button>
        </>}
      </div>}
      {dialog === 'conflict' && <div className="modal-fields">
        {remoteRevision !== undefined && remoteRevision !== null && <p>本地修订 {revision} · 服务端修订 {remoteRevision}</p>}
        {conflict?.error.issues.map((issue, index) => <p key={index} className="inline-alert">{issue.message}</p>)}
        {comparison && <Comparisons comparison={comparison} />}
        {conflict?.error.conflict?.working_copy && <button className="primary-button" onClick={() => {
          void session.acceptConflict().then(() => { if (!useSession.getState().conflict) setDialog(null) })
        }}>{conflict.generation === session.generation ? '接纳待核副本' : '重新生成待核副本'}</button>}
        {draft && <div className="modal-actions"><button className="small-button" onClick={() => exportLocal(draft)}>保留本地副本</button>
          <button className="small-button" onClick={() => requestModel({ id: draft.model_id })}>重新打开草稿</button></div>}
      </div>}
      {dialogError && <p className="inline-alert" role="alert">{dialogError}</p>}
    </Modal>
    <Modal title="处理当前草稿" open={pendingModel !== null} onCancel={cancelPendingModel}
      footer={<div className="modal-actions">
        <button className="small-button" onClick={cancelPendingModel}>取消</button>
        <button className="small-button" disabled={!!busy} onClick={() => {
          if (pendingModel) { setPendingModel(null); void performModel(pendingModel) }
        }}>放弃并继续</button>
        <button className="primary-button" disabled={!canEdit(session) || !!conflict}
          onClick={async () => {
            const flow = ++modelFlow.current
            if (pendingModel && await save() && flow === modelFlow.current) {
              setPendingModel(null)
              void performModel(pendingModel)
            }
          }}>保存并继续</button>
      </div>}>
      <p>切换模型或重新打开会结束当前编辑会话。选择如何处理当前工作稿。</p>
    </Modal>
  </div>
}

function IssueRow({ issue, jump }: { issue: Issue; jump: (issue: Issue) => void }) {
  const paths = [...new Set([issue.path, ...(issue.source_paths ?? [])].filter(Boolean))]
  const config = paths.some(path => path.startsWith('/config/'))
  return <button className="issue-row" onClick={() => jump(issue)}>
    <span className={`issue-level ${issue.severity}`}>{({ error: '错误', review: '待核', warning: '提示' })[issue.severity]}</span>
    <code>{issue.code}</code><span>{issue.message}{issue.object_id ? ` · ${issue.object_id}` : ''}</span>
    <small>{issue.suggestion}</small>
    {!!paths.length && <span className="issue-path">{config ? '按设备 JSON 路径核对 ' : ''}<code>{paths.join(' · ')}</code></span>}
  </button>
}

function Comparisons({ comparison }: { comparison: Comparison }) {
  return <div className="comparison">
    <p>摘要 {comparison.previous_sha256.slice(0, 12)} → {comparison.current_sha256.slice(0, 12)}
      {comparison.index_order_changed && ' · 索引顺序变化'}</p>
    {comparison.device_changes.map(row => <p key={keyId(row.key)}><code>{keyText(row.key)}</code> ·
      {Object.entries(row.before).map(([area, number]) => `${area} ${number}`).join('、') || '无'} →{' '}
      {Object.entries(row.after).map(([area, number]) => `${area} ${number}`).join('、') || '无'}</p>)}
    {Object.entries(comparison.affected_ids).filter(([, ids]) => ids.length).map(([kind, ids]) =>
      <p key={kind}>待重审 {objectKinds[kind as keyof typeof objectKinds] ?? kind} · {ids.join('、')}</p>)}
    {comparison.affected_exclusions.map(key => <p key={keyId(key)}>待重审排除项 · {keyText(key)}</p>)}
  </div>
}
