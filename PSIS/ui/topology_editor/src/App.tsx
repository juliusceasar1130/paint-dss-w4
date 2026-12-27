import { EditImpactProvider, useEditImpact } from './EditImpact'
import { ConfirmationGroups } from './ConfirmationGroups'
import type { CompletedPlan } from './ConfirmationGroups'
import { SaveReconciliation } from './SaveReconciliation'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ConfigProvider, Modal } from 'antd'
import { ReactFlowProvider } from '@xyflow/react'
import { api } from './api'
import type { ModelSummary } from './api'
import { Canvas, setCollapsed } from './Canvas'
import type { ViewMode } from './Canvas'
import { DeviceBrowser } from './DeviceBrowser'
import type { DeviceLocation, DeviceTarget } from './DeviceBrowser'
import type { ChannelIdentity, DeviceChange, ObjectKey, PermitView } from './contracts.generated'
import { Choice, NumericField } from './Fields'
import { addEdge, existingGroup, positions } from './graph'
import { Inspector } from './Inspector'
import { LeftPanel, useLeftPanel } from './LeftPanel'
import { ancestors, keyId, keyText, nodeKinds, indexV2, reviewFields } from './model'
import type { DeviceKey, DraftDocument, LocationKey, Node } from './model'
import { PublicationScope } from './PublicationScope'
import { createReviewPanelState, panelHasInputs, ReviewBatch } from './ReviewBatch'
import type { ReviewPanelState } from './ReviewBatch'
import { isObjectKey, locationKeyId } from './objectKey'
import { issueLocation, KeyList, PermitDetails, routeLabels } from './ModelViews'
import type { Diagnostic } from './ModelViews'
import { UpgradeModal } from './UpgradeModal'
import type { UpgradeSource } from './UpgradeModal'
import { ChannelFields } from './v2Inspector'
import { canEdit, isDirty, useSession } from './session'
import type { CreateFields } from './session'
import { BoundaryView, ChecklistView, Comparisons, FrozenView, IssueRow, PermitPicker, PermissionView, PreviewGraph, purposeName,
  saveFile, ScopeView } from './VersionViews'

type ActionDialog = 'open' | 'model' | 'node' | 'group' | 'edge' | 'bottom' | 'conflict' | null
type ModelAction = { id: string; create?: CreateFields }
const shanghaiDate = () => new Intl.DateTimeFormat('en-CA', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
}).format(new Date())
const theme = { token: { colorPrimary: '#197260', colorText: '#1c302e', borderRadius: 8, fontFamily: 'inherit' } }

function exportLocal(draft: DraftDocument) {
  const blob = new Blob([JSON.stringify(draft, null, 2) + '\n'], { type: 'application/json' })
  saveFile(blob, 'PSIS-local-draft.json')
}

export function App() {
  return <ConfigProvider theme={theme}><EditImpactProvider><Workspace /></EditImpactProvider></ConfigProvider>
}

function Workspace() {
  const { open: editImpactOpen } = useEditImpact()
  const session = useSession()
  const { draft, revision, digest, token, needsReconcile, busy, validation, validating, issues, unknownSave, confirmationReceipt,
    conflict, inputBlocked, notice, edit, open, save, validate, undo, redo, upload } = session
  const [selected, setSelected] = useState<LocationKey>({ type: 'model', id: '' })
  const [viewMode, setViewMode] = useState<ViewMode>('physical')
  const [permitView, setPermitView] = useState<PermitView['view']>('permitted')
  const [upgrade, setUpgrade] = useState<UpgradeSource | null>(null)
  const [channel, setChannel] = useState<ChannelIdentity | null>(null)
  const [fitSignal, setFitSignal] = useState(0)
  const [locateSignal, setLocateSignal] = useState(0)
  const [collapsed, setTemporaryCollapsed] = useState(new Set<string>())
  const [expanded, setExpanded] = useState(new Set<string>())
  const [groupFilter, setLocalGroup] = useState<string | null>(null)
  const localGroup = existingGroup(draft, groupFilter)
  const leftPanel = useLeftPanel(token)
  const [deviceLocation, setDeviceLocation] = useState<{ token: number; location: DeviceLocation } | null>(null)
  const [completedPlan, setCompletedPlan] = useState<{ token: number; value: CompletedPlan } | null>(null)
  const [saveCheck, setSaveCheck] = useState(false)
  const [inspectorModal, setInspectorModal] = useState(false)
  const [deviceModal, setDeviceModal] = useState(false)
  const [fieldFocus, setFieldFocus] = useState<{ path: string; sequence: number } | null>(null)
  const [dragMode, setDragMode] = useState<'edit' | 'pan' | 'background'>('edit')
  const [models, setModels] = useState<ModelSummary[]>([])
  const [modelListIssues, setModelListIssues] = useState<Diagnostic[]>([])
  const [modelListError, setModelListError] = useState('')
  const [dialog, setDialog] = useState<ActionDialog>(null)
  const [reviewPanel, setReviewPanel] = useState<ReviewPanelState | null>(null)
  const [workflow, setWorkflow] = useState<'recovery' | 'export' | 'scope' | 'release' | 'checked' | null>(null)
  const [recoveryId, setRecoveryId] = useState('')
  const [downloadDigest, setDownloadDigest] = useState<{ state: NonNullable<typeof session.release>['result']; digest: string } | null>(null)
  const [releaseId, setReleaseId] = useState('')
  const [releaseRevision, setReleaseRevision] = useState('')
  const [exportUnsaved, setExportUnsaved] = useState(false)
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
  const baselineChange = draft?.schema_version === '2.0' && session.saved &&
    (draft.scope.context !== session.saved.scope.context || draft.scope.as_of !== session.saved.scope.as_of) ?
    '基准工况或基准日期已修改。请核对保存后的退核与范围变化。' : null
  const currentSource = draft?.schema_version === '1.0' ? {
    source_model_id: draft.model_id, source_kind: 'draft' as const, source_revision: draft.revision,
  } : null
  const readOnly = session.readOnly || draft?.schema_version === '1.0'
  const blocked = !!busy || !!session.unknownWrite || !!session.unknownCreate
  const editable = isPhysical && canEdit(session)
  const permission = validation?.permission
  const selectedRef = useMemo<LocationKey>(() => {
    if (!draft) return { type: 'model', id: '' }
    if (selected.type === 'proxy') return selected
    if (selected.type === 'group' && draft.groups.some(row => row.group_id === selected.id)) return selected
    if (draft.schema_version === '2.0') {
      if (selected.type === 'process_section' && draft.process_sections.some(row => row.section_id === selected.id)) return selected
      if (isObjectKey(selected) && indexV2(draft).has(locationKeyId(selected))) return selected
    } else if (selected.type === 'node' && draft.nodes.some(row => row.node_id === selected.id) ||
      selected.type === 'edge' && draft.edges.some(row => row.edge_id === selected.id) ||
      selected.type === 'mapping' && draft.mappings.some(row => row.mapping_id === selected.id)) return selected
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
    if ((confirmationReceipt?.rejected.length ?? 0)) {
      setDiagnosticTab('confirmation')
      setDiagnosticsOpen(true)
    } else if (confirmationReceipt) {
      setDiagnosticTab(current => current === 'confirmation' ? 'issues' : current)
    }
  }, [confirmationReceipt])
  useEffect(() => {
    if (!draft || !digest || busy || conflict || inputBlocked || unknownSave || session.unknownWrite) return
    const timer = setTimeout(() => { void validate() }, 380)
    return () => clearTimeout(timer)
  }, [draft, digest, revision, busy, token, conflict, inputBlocked, unknownSave, session.unknownWrite, validate])
  useEffect(() => {
    const focused = () => { if (document.visibilityState === 'visible' && !useSession.getState().conflict) void validate() }
    window.addEventListener('focus', focused)
    document.addEventListener('visibilitychange', focused)
    return () => { window.removeEventListener('focus', focused); document.removeEventListener('visibilitychange', focused) }
  }, [validate])
  useEffect(() => {
    function beforeUnload(event: BeforeUnloadEvent) {
      const current = useSession.getState()
      if (isDirty(current) || current.needsReconcile || current.unknownSave || current.unknownWrite || current.unknownCreate ||
          ['saving', 'restoring', 'publishing', 'upgrading'].includes(current.busy ?? '')) {
        event.preventDefault()
        event.returnValue = ''
      }
    }
    function keydown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.defaultPrevented) return
      const element = event.target
      const key = event.key.toLowerCase()
      const modalOpen = Boolean(
        workflow || dialog || upgrade || pendingModel || exportUnsaved ||
        saveCheck || editImpactOpen || inspectorModal || deviceModal ||
        (reviewPanel && reviewPanel.token === token && !reviewPanel.minimized),
      )
      if (key === 's') {
        event.preventDefault()
        if (editable && !modalOpen && !(element instanceof HTMLInputElement && element.type === 'file')) {
          if (element instanceof HTMLInputElement || element instanceof HTMLTextAreaElement) element.blur()
          void save()
        }
      }
      if (modalOpen || !editable ||
          (element instanceof HTMLElement && element.closest('input, textarea, select, [contenteditable]'))) return
      if (key === 'z' || key === 'y') {
        event.preventDefault()
        if (key === 'y' || event.shiftKey) redo()
        else undo()
      }
    }
    window.addEventListener('beforeunload', beforeUnload)
    window.addEventListener('keydown', keydown)
    return () => { window.removeEventListener('beforeunload', beforeUnload); window.removeEventListener('keydown', keydown) }
  }, [editable, save, undo, redo, workflow, dialog, upgrade, pendingModel, exportUnsaved, reviewPanel, token, saveCheck, editImpactOpen, inspectorModal, deviceModal])

  const select = useCallback((ref: LocationKey, locate = false) => {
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
    if (ref.type === 'edge' || ref.type === 'purpose_permission') {
      const edge = draft.edges.find(row => row.edge_id === ref.id)
      if (edge) { nodeIds.add(edge.from_id); nodeIds.add(edge.to_id) }
    }
    if (draft.schema_version === '2.0' && (ref.type === 'capability' || ref.type === 'pvc_oven_mode')) {
      const row = indexV2(draft).get(locationKeyId(ref))?.row
      if (row && 'node_id' in row) nodeIds.add(row.node_id)
    }
    for (const id of nodeIds) {
      const node = draft.nodes.find(row => row.node_id === id)
      ancestors(draft.groups, node?.group_id ?? null).forEach(group => groupIds.add(group))
    }
    if (ref.type === 'group') {
      const group = draft.groups.find(row => row.group_id === ref.id)
      ancestors(draft.groups, group?.parent_group_id ?? null).forEach(group => groupIds.add(group))
    }
    if (viewMode === 'permission') setViewMode('physical')
    setExpanded(groupIds)
    setTemporaryCollapsed(new Set())
    setLocalGroup(null)
    setLocateSignal(signal => signal + 1)
  }, [draft, viewMode])

  const toggleGroup = useCallback((id: string) => {
    if (editable && !expanded.has(id) && !collapsed.has(id)) {
      edit('折叠或展开分组', draft => setCollapsed(draft, id))
      return
    }
    const stored = draft && positions(draft).groups.get(id)?.collapsed
    const isCollapsed = (stored || collapsed.has(id)) && !expanded.has(id)
    if (isCollapsed) {
      setExpanded(new Set([...expanded, id]))
      setTemporaryCollapsed(new Set([...collapsed].filter(item => item !== id)))
    } else {
      setExpanded(new Set([...expanded].filter(item => item !== id)))
      setTemporaryCollapsed(new Set([...collapsed, id]))
    }
  }, [collapsed, draft, edit, editable, expanded])

  function locateDevice(target: DeviceTarget) {
    leftPanel.reveal()
    setDeviceLocation(previous => ({ token, location: { ...target, sequence: (previous?.location.sequence ?? 0) + 1 } }))
  }

  function openReviewPanel(initial: ObjectKey | null, focusPath?: string) {
    if (draft?.schema_version !== '2.0' || readOnly || blocked) return
    if (reviewPanel && reviewPanel.token === token) {
      if (initial && !reviewPanel.selection.some(key => locationKeyId(key) === locationKeyId(initial))) {
        session.cancelPreview('panel')
        setReviewPanel({ ...reviewPanel, selection: [...reviewPanel.selection, initial], minimized: false, focusPath })
      } else setReviewPanel({ ...reviewPanel, minimized: false, focusPath })
      return
    }
    setReviewPanel(createReviewPanelState(token, initial, focusPath))
  }

  async function verifySave() {
    await session.verifySave()
    if (useSession.getState().checkedSave) setSaveCheck(true)
  }

  function restoreReviewPanel() {
    if (!reviewPanel || reviewPanel.token !== token) return
    setReviewPanel({ ...reviewPanel, minimized: false })
  }

  function jumpIssue(issue: Diagnostic) {
    if (!draft) return
    if ((issue.object_type === 'device' || issue.code === 'UNASSIGNED_KEY') && issue.keys?.length) {
      jumpDevice(issue.keys[0])
      return
    }
    const target = issueLocation(draft, issue)
    select(target, true)
    if (issue.path) {
      setFieldFocus(previous => ({ path: issue.path, sequence: (previous?.sequence ?? 0) + 1 }))
      if (draft.schema_version === '2.0' && isObjectKey(target) && /\/(owner|effective_from|context|evidence)(\/|$)/.test(issue.path)) {
        openReviewPanel(target, issue.path)
      }
    }
    const key = issue.keys?.[0]
    const viaMapping = target.type === 'mapping' && draft.mappings.find(row => row.mapping_id === target.id)
    const row = key ? draft.device_index.find(row => keyId(row) === keyId(key)) : undefined
    const area = viaMapping ? viaMapping.process_area : row?.process_area
    if (area) locateDevice({ area, key })
  }

  function jumpDevice(key: DeviceKey) {
    const area = draft?.device_index.find(row => keyId(row) === keyId(key))?.process_area
    if (area) locateDevice({ area, key })
  }

  function jumpChangedDevice(change: DeviceChange, digest: string) {
    const { generation } = useSession.getState()
    locateDevice({ change, digest, generation })
  }

  function showReconcile() {
    setDiagnosticTab('reconcile')
    setDiagnosticsOpen(true)
  }

  function cancelWorkflow() {
    if (busy === 'restoring' || busy === 'publishing' || busy === 'upgrading') return
    session.cancelWorkflow()
    setWorkflow(null)
  }

  function resetWorkspace(id: string) {
    setSelected({ type: 'model', id }); setViewMode('physical'); setExpanded(new Set()); setTemporaryCollapsed(new Set())
    setLocalGroup(null); setDeviceLocation(null); setFieldFocus(null); setDragMode('edit')
    setDialog(null); setWorkflow(null); setUpgrade(null); setPermitView('permitted'); setReviewPanel(null); setDiagnosticTab('issues')
  }

  function showRecovery(id: string) {
    setDialog(null)
    session.cancelWorkflow()
    setRecoveryId(id)
    setWorkflow('recovery')
    void session.previewRecovery(id)
  }

  function showRelease(id: string, version?: number) {
    session.cancelWorkflow()
    setReleaseId(id)
    setReleaseRevision(version === undefined ? '' : String(version))
    setWorkflow('release')
    if (version !== undefined) void session.readRelease({ model_id: id, revision: version })
  }

  function showExportPreview() {
    setExportUnsaved(false)
    setWorkflow('export')
    void session.previewExport()
  }

  async function prepareExport(action: 'save' | 'discard') {
    if (!draft) return
    const proceed = action === 'save' ? await save() : await open(draft.model_id)
    if (proceed) showExportPreview()
  }

  async function verifyWrite() {
    const pending = useSession.getState().unknownWrite
    const next = await session.verifyWrite()
    if (next === 'release' && pending?.kind === 'publish') {
      setReleaseId(pending.body.model_id)
      setReleaseRevision(String(pending.body.expected_revision))
      setWorkflow('release')
    } else if (next === 'draft') setWorkflow('checked')
    else if (next === 'recovery' && pending) {
      showRecovery(pending.kind === 'recovery' ? pending.modelId : pending.kind === 'publish' ? pending.body.model_id : pending.body.binding.target_model_id)
    }
    else if (next === 'retry') showExportPreview()
  }

  function launch(kind: ActionDialog) {
    modelFlow.current += 1
    setDialogError('')
    setModelId(draft?.model_id ?? '')
    setName('')
    setContext(''); setAsOf(shanghaiDate()); setNodeKind('process')
    setFrom(selectedRef.type === 'node' ? selectedRef.id : '')
    setTo(''); setChannel(null)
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
      resetWorkspace(action.id)
      refreshList()
    } else if (useSession.getState().unknownCreate) {
      setDialog(null)
    } else setDialogError(useSession.getState().notice)
  }

  function hasUnappliedPanel() {
    return Boolean(
      draft?.schema_version === '2.0' && reviewPanel && reviewPanel.token === token && panelHasInputs(draft, reviewPanel),
    )
  }

  function requestModel(action: ModelAction) {
    const current = useSession.getState()
    if (current.busy || current.unknownWrite || current.unknownCreate) return
    if (isDirty(current) || current.needsReconcile || current.unknownSave || hasUnappliedPanel()) setPendingModel(action)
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
        group_id: localGroup, process_section_id: null, binding_status: 'pending', note: '',
      }))
      select({ type: 'node', id })
    } else if (dialog === 'group') {
      edit('新增分组', model => {
        model.groups.push({ group_id: id, name, parent_group_id: localGroup })
      })
      select({ type: 'group', id })
    } else if (dialog === 'edge') {
      if (!edit('新增连线', model => addEdge(model, from, to, id, channel))) return
      select({ type: 'edge', id })
    }
    setDialog(null)
  }

  function switchView(mode: ViewMode) {
    setViewMode(mode)
    setDragMode(current => current === 'background' ? 'edit' : current)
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
  const readLabel = busy === 'restoring' ? '正在应用恢复预览' : busy === 'publishing' ? '正在发布' :
    busy === 'saving' ? '正在保存' : busy === 'opening' ? '正在打开' : busy === 'preparing' ? '正在读取设备配置' :
    dirty ? '未保存' : '已保存'
  const status = digest && !inputBlocked ? needsReconcile ? '设备待对账' : '设备配置已读取' :
    digest ? '设备基线待核' : '设备配置不可用'
  const baselineMissing = issues.some(issue => issue.code === 'BASELINE_MISSING')
  const recovery = session.recovery?.result
  const recoveryPreview = recovery?.backup ?? recovery?.rebuild_preview
  const exportPreview = session.exportPreview?.result
  const release = session.release?.result
  const inputsAtRisk = dirty || needsReconcile || unknownSave
  const writing = busy === 'restoring' || busy === 'publishing' || busy === 'upgrading'
  const currentPermit = session.permits?.find(view => view.view === permitView)
  const permitFailed = permission?.state === 'invalid' ||
    (draft?.scope.purpose === 'confirmed' && Boolean(session.permits?.every(view => !view.edge_ids.length && !view.node_ids.length)))
  const parallel = draft?.edges.some(row => row.from_id === from && row.to_id === to)
  function showUpgrade(source: UpgradeSource) {
    if (!session.unknownWrite) session.cancelWorkflow()
    setWorkflow(null)
    setUpgrade(source)
  }
  const releaseNumber = /^[1-9][0-9]*$/.test(releaseRevision) ? Number(releaseRevision) : NaN

  return <div className="editor-shell">
    <header className="app-header">
      <div className="app-brand"><div className="brand-mark" aria-hidden="true"><i></i><i></i><i></i></div>
        <div><div className="brand-name">PSIS</div><div className="brand-title">工艺模型编辑器</div></div></div>
      {draft && <div className="header-model"><strong title={draft.name}>{draft.name}</strong><span>格式 {draft.schema_version} · 修订 {revision}{readOnly ? ' · 只读' : ''}</span>
        <span>{draft.scope.purpose === 'candidate' ? '候选草稿' : '确认范围草稿'}</span>
        <span className={dirty ? 'state-badge dirty' : 'state-badge'}>{readOnly ? '只读' : readLabel}</span></div>}
      <div className="server-state"><span className={digest ? 'live-dot' : 'live-dot idle'}></span>
        <span>本机工作区</span>{draft && <span className="device-state" title={digest ?? status}>{status}</span>}</div>
    </header>
    <nav className="main-toolbar" aria-label="主工具栏">
      <div className="toolbar-group">
        <button onClick={() => launch('model')} disabled={blocked}>新建</button>
        <button onClick={() => launch('open')} disabled={blocked}>打开</button>
        <button className="primary-button" onClick={() => { void save() }}
          disabled={!editable || !!conflict || (!dirty && !needsReconcile) ||
            (needsReconcile && !session.reconcileAccepted)}>保存</button>
      </div>
      <div className="toolbar-group">
        <button aria-label="撤销" title={session.past.at(-1)?.label ?? '撤销'} disabled={!editable || !session.past.length} onClick={undo}>
          <span aria-hidden="true">↶</span> 撤销</button>
        <button aria-label="重做" title={session.future.at(-1)?.label ?? '重做'} disabled={!editable || !session.future.length} onClick={redo}>
          <span aria-hidden="true">↷</span> 重做</button>
        <button disabled={!draft} onClick={() => setFitSignal(number => number + 1)}>适应画布</button>
        <button type="button" className="pan-toggle" aria-pressed={dragMode === 'pan'} disabled={!draft}
          onClick={() => setDragMode(current => current === 'pan' ? 'edit' : 'pan')}>
          <span aria-hidden="true">✋</span>平移画布
        </button>
      </div>
      <div className="toolbar-group toolbar-end">
        <button disabled={!draft || readOnly || !digest || blocked || unknownSave} onClick={() =>
          dirty ? setExportUnsaved(true) : showExportPreview()}>发布预检</button>
        {currentSource && <button disabled={blocked} onClick={() => showUpgrade(currentSource)}>升级为 2.0</button>}
        <button disabled={writing} onClick={() => showRelease(draft?.model_id ?? '')}>查看冻结版</button>
        <button onClick={() => { void validate() }} disabled={!draft || !!busy || !digest || unknownSave || !!session.unknownWrite}>
          {validating ? '校验中…' : '校验'}</button>
        <div className="view-switch" aria-label="图视图">
          <button aria-pressed={isPhysical} onClick={() => switchView('physical')}>物理图</button>
          <button aria-pressed={!isPhysical} disabled={!draft} onClick={() => switchView('permission')}>基准许可图</button>
        </div>
      </div>
    </nav>
    <main className="workspace" {...leftPanel.workspaceProps}>
      <LeftPanel {...leftPanel.panelProps}>
        <DeviceBrowser key={`devices-${token}`} draft={draft} editable={editable} selected={selectedRef}
          onSelect={select} onModalOpen={setDeviceModal} location={deviceLocation?.token === token ? deviceLocation.location : null}
          collapseControl={leftPanel.collapseControl} />
      </LeftPanel>
      <section className="graph-workspace" aria-label="工艺画布">
        <div className="canvas-header">
          <div><h1>{isPhysical ? '工艺画布' : '基准许可图'}</h1>
            {draft && <span className="canvas-subtext">{isPhysical ? `${draft.nodes.length} 节点 · ${draft.edges.length} 条连线` :
              draft.schema_version === '2.0' && !session.permits ? '待校验／不可核验' : permitFailed ? '本次范围未通过' :
              validation ? `修订 ${validation.revision} · ${validation.device_sha256?.slice(0, 12)} · ${(draft.schema_version === '2.0' ? currentPermit : permission)?.edge_ids.length ?? 0} 条许可连线` : '待校验／不可核验'}</span>}</div>
          <div className="canvas-tools">
            {!isPhysical && draft?.schema_version === '2.0' && <PermitPicker value={permitView} change={setPermitView} />}
            {localGroup && <button className="small-button teal" onClick={() => { setLocalGroup(null); setExpanded(new Set()) }}>退出局部查看</button>}
            {isPhysical && <>
              <button className="small-button" disabled={!editable} onClick={() => launch('node')}>＋ 节点</button>
              <button className="small-button" disabled={!editable || !draft?.nodes.length} onClick={() => launch('edge')}>＋ 连线</button>
              <button className="small-button" disabled={!editable} onClick={() => launch('group')}>＋ 分组</button>
              <button className="small-button" disabled={!draft} onClick={() => launch('bottom')}>底图</button>
            </>}
          </div>
        </div>
        {baselineChange && <div className="status-strip" role="alert">{baselineChange}</div>}
        {draft && reviewPanel && reviewPanel.token === token && reviewPanel.minimized && (
          <div className="status-strip" role="status">
            <span>核对面板已暂收（已选 {reviewPanel.selection.length} 项）</span>
            <button type="button" className="primary-button" onClick={restoreReviewPanel}>返回本次核对</button>
          </div>
        )}
        {(notice || conflict || unknownSave || session.unknownCreate || session.unknownWrite || session.editError || session.recoveryLocal || session.recoveryChanged || baselineMissing || (draft && needsReconcile)) && <div className="status-strip" role="status">
          <span>{notice || (needsReconcile ? '设备配置已有变化，请查看差异并接纳待核副本。' : '')}</span>
          {conflict && <button className="text-button" disabled={!!busy} onClick={() => launch('conflict')}>查看冲突</button>}
          {session.openFailure && <button className="text-button" disabled={!!busy} onClick={() => showRecovery(session.openFailure!)}>预览上一有效稿</button>}
          {draft && !readOnly && baselineMissing && <button className="text-button" disabled={blocked}
            onClick={() => showRecovery(draft.model_id)}>重建为待核草稿</button>}
          {draft && needsReconcile && <button className="text-button" onClick={showReconcile}>查看设备差异</button>}
          {session.published && <button className="text-button" onClick={() => showRelease(session.published!.model_id, session.published!.revision)}>
            查看已发布的修订 {session.published.revision}</button>}
          {session.unknownWrite && session.unknownWrite.kind !== 'upgrade' && <button className="text-button" disabled={session.workflowLoading}
            onClick={() => { void verifyWrite() }}>{session.unknownWrite.kind === 'publish' ? '核对原修订发布' : '查询现存草稿'}</button>}
          {session.unknownWrite && session.workflowError && <span>{session.workflowError.message}</span>}
          {session.unknownCreate && <>
            <strong>创建结果待核 · {session.unknownCreate.model_id}</strong>
            <button className="text-button" disabled={!!busy} onClick={async () => {
              const id = session.unknownCreate!.model_id
              if (await session.verifyCreate() === 'matched') resetWorkspace(id)
            }}>核实创建结果</button>
            {(session.createCheck === 'missing_directory' || session.createCheck === 'missing_draft') &&
              <button className="text-button" disabled={!!busy} onClick={async () => {
                const id = session.unknownCreate!.model_id
                if (await session.retryCreate()) resetWorkspace(id)
              }}>按原模型 ID 重试创建</button>}
            {session.checkedRecovery && <button className="text-button" onClick={() => setWorkflow('checked')}>核对现存草稿</button>}
            <button className="text-button" disabled={!!busy} onClick={session.abandonCreate}>结束本次创建核实</button>
            {session.workflowError && <span role="status">{session.workflowError.message}</span>}
          </>}
          {session.unknownWrite?.kind === 'upgrade' && <>
            <strong>升级结果待核</strong>
            <button className="text-button" onClick={() => {
              const binding = session.unknownWrite?.kind === 'upgrade' && session.unknownWrite.body.binding
              if (binding) showUpgrade(binding)
            }}>核实升级结果</button>
          </>}
          {session.editError && <KeyList keys={session.editError.blockingKeys} locate={ref => select(ref, true)} />}
          {session.recoveryLocal && <button className="text-button" onClick={() => exportLocal(session.recoveryLocal!)}>下载恢复前保留的本地副本</button>}
          {session.recoveryChanged && <span>实际恢复结果已有变化，请核对新修订与基准边界。</span>}
          {unknownSave && <>
            <strong>{session.unknownSaveStep === 'confirm' ? '确认结果待核' : session.unknownSaveStep === 'withdraw' ? '撤回结果待核' : '保存结果待核'}</strong>
            <button className="text-button" onClick={() => void verifySave()}>查询已存状态</button>
            {draft && <button className="text-button" onClick={() => exportLocal(draft)}>保留本地副本</button>}
            {session.checkedSave && <button className="text-button" onClick={() => setSaveCheck(true)}>查看落盘对照</button>}
          </>}
        </div>}
        {draft ? <ReactFlowProvider key={token}>
          <Canvas draft={draft} viewMode={viewMode} editable={editable} validation={validation}
            permitView={permitView} permits={session.permits} selected={selectedRef} select={select} localGroup={localGroup} expanded={expanded} collapsed={collapsed} toggleGroup={toggleGroup}
            fitSignal={fitSignal} locateSignal={locateSignal} panning={dragMode === 'pan'} movingBackground={dragMode === 'background'} />
        </ReactFlowProvider> : <div className="start-screen">
          <div className="start-panel">
            <span className="start-mark" aria-hidden="true">⇢</span><h1>工艺模型工作区</h1>
            <p>打开已有草稿，或新建模型开始布置节点与连线。</p>
            <div className="start-actions"><button className="primary-button" disabled={blocked} onClick={() => launch('open')}>打开草稿</button>
              <button className="small-button" disabled={blocked} onClick={() => launch('model')}>新建工艺模型</button></div>
            {!!models.length && <div className="recent-models">
              {models.map(model => <button className="model-row" key={model.model_id} disabled={blocked}
                onClick={() => requestModel({ id: model.model_id })}><strong>{model.name}</strong><span>格式 {model.schema_version} · 修订 {model.revision}{model.read_only ? ' · 只读' : ''}</span></button>)}
            </div>}
            {modelListError && <p className="inline-alert">{modelListError}</p>}
          </div>
        </div>}
        {draft && <div className="legend">
          <span><i className="legend-line allowed"></i>校验通过</span>
          <span><i className="legend-line blocked"></i>{routeLabels.blocked}</span>
          <span><i className="legend-line conditional"></i>{routeLabels.unknown}</span>
          <span><i className="legend-line unknown"></i>待校验／排除</span>
          <span>分类含 {routeLabels.purpose_restricted}，各用途以核验结果为准</span>
          {dragMode === 'background' && <span className="teal">拖动底图模式 <button className="text-button" onClick={() => setDragMode('edit')}>结束</button></span>}</div>}
      </section>
      <Inspector draft={draft} selected={selectedRef} select={select} disabled={!editable}
        viewMode={viewMode} permitView={permitView}
        localGroup={localGroup} setLocalGroup={group => {
          setLocalGroup(group)
          setExpanded(new Set(group && draft ? ancestors(draft.groups, group) : []))
        }} expanded={expanded} focus={fieldFocus} onFocusHandled={setFieldFocus} openReview={openReviewPanel} onModalOpen={setInspectorModal}
        hasUnappliedReviewInputs={hasUnappliedPanel()}
        onDiscardUnappliedReviewInputs={() => setReviewPanel(null)}
        onReturnToReview={restoreReviewPanel} />
    </main>
    {draft?.schema_version === '2.0' && reviewPanel && reviewPanel.token === token && (
      <ReviewBatch
        draft={draft}
        panelState={reviewPanel}
        setPanelState={setReviewPanel}
        readOnly={viewMode === 'permission'}
        completedPlan={completedPlan?.token === token ? completedPlan.value : null}
        onCompletedPlan={value => setCompletedPlan({ token, value })}
        verifySave={() => void verifySave()}
        close={() => setReviewPanel(null)}
        minimizeAndLocate={ref => {
          select(ref, true)
          if (ref.type === 'node') {
            const node = draft.nodes.find(row => row.node_id === ref.id)
            if (node?.binding_status === 'pending') leftPanel.reveal()
          }
        }}
      />
    )}
    <section className={`diagnostics ${diagnosticsOpen ? '' : 'closed'}`} aria-label="校验与对账">
      <div className="diagnostic-header"><button className="diagnostic-toggle" aria-expanded={diagnosticsOpen}
        onClick={() => setDiagnosticsOpen(visible => !visible)}>{diagnosticsOpen ? '⌄' : '›'} 校验与对账</button>
        <div className="diagnostic-tabs">
          <button aria-pressed={diagnosticTab === 'issues'} onClick={() => { setDiagnosticTab('issues'); setDiagnosticsOpen(true) }}>问题 {(draft ? issues : modelListIssues).length}</button>
          <button aria-pressed={diagnosticTab === 'unassigned'} onClick={() => { setDiagnosticTab('unassigned'); setDiagnosticsOpen(true) }}>未归属 {validation?.mapping_summary?.unassigned_keys.length ?? '—'}</button>
          <button aria-pressed={diagnosticTab === 'reconcile'} onClick={() => { setDiagnosticTab('reconcile'); setDiagnosticsOpen(true) }}>设备对账</button>
          <button aria-pressed={diagnosticTab === 'permission'} onClick={() => { setDiagnosticTab('permission'); setDiagnosticsOpen(true) }}>许可核验</button>
          {confirmationReceipt && <button aria-pressed={diagnosticTab === 'confirmation'}
            onClick={() => { setDiagnosticTab('confirmation'); setDiagnosticsOpen(true) }}>确认回执 {confirmationReceipt?.rejected.length}</button>}
        </div>
      </div>
      {diagnosticsOpen && <div className="diagnostic-body">
        {diagnosticTab === 'issues' && <>
          {draft?.schema_version === '2.0' && dirty && validation?.review_result && <details>
            <summary>当前修改的保存影响</summary>
            <strong>将退回待核</strong><KeyList keys={validation.review_result.demoted_keys} locate={ref => select(ref, true)} />
            <strong>仅移出确认范围</strong><KeyList keys={validation.review_result.removed_scope_only_keys} locate={ref => select(ref, true)} />
            {validation.review_result.issues.map((issue, index) => <IssueRow key={index} issue={issue} jump={jumpIssue}
              locate={ref => select(ref, true)} />)}
          </details>}
          {(draft || session.openFailure ? issues : modelListIssues).map((issue, index) => <IssueRow key={index} issue={issue} jump={draft ? jumpIssue : undefined} locate={ref => select(ref, true)} />)}
          {!!session.resolvedIssues.length && <details><summary>已解决的历史诊断 {session.resolvedIssues.length}</summary>
            {session.resolvedIssues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
          </details>}
          {!(draft || session.openFailure ? issues : modelListIssues).length && <p className="muted">{validating ? '正在校验当前工作稿…' : validation ? '本次校验无诊断' : '暂无诊断'}</p>}
        </>}
        {diagnosticTab === 'unassigned' && <>
          {(validation?.mapping_summary?.unassigned_keys ?? []).map(key => <button className="issue-row" key={keyId(key)}
            onClick={() => jumpDevice(key)}>
            <span className="issue-level review">未归属</span><code>{keyText(key)}</code></button>)}
          {!validation?.mapping_summary?.unassigned_keys.length && <p className="muted">{validation ? '无未归属键' : '归属待核验'}</p>}
        </>}
        {diagnosticTab === 'reconcile' && <>
          {needsReconcile && !session.reconcileAccepted && !conflict && <button className="small-button"
            disabled={!canEdit(session) || validating} onClick={() => { void session.acceptReconcile() }}>接纳待核副本</button>}
          {comparison ? <Comparisons comparison={comparison} jumpObject={ref => select(ref, true)}
            jumpDevice={jumpChangedDevice} jumpExistingDevice={jumpDevice} /> :
            <p className="muted">{needsReconcile ? '当前设备配置待同步。保存后将记录本次对账。' :
              digest ? `当前设备摘要 ${digest}` : '设备配置尚未读取'}</p>}
        </>}
        {diagnosticTab === 'permission' && (draft?.schema_version === '2.0' ?
          <PermitDetails permits={session.permits} failed={permitFailed} locate={ref => select(ref, true)} /> :
          permission ? <PermissionView permission={permission} /> : <p className="muted">待校验／不可核验</p>)}
        {diagnosticTab === 'confirmation' && confirmationReceipt && <ConfirmationGroups receipt={confirmationReceipt}
          plan={completedPlan?.token === token ? completedPlan.value : null} locate={ref => select(ref, true)} jump={jumpIssue} />}
      </div>}
    </section>
    <Modal title={dialog ? dialogNames[dialog] : ''} open={dialog !== null} width={dialog === 'conflict' ? 650 : 480}
      onCancel={cancelDialog} onOk={onDialogOk} okText="应用" cancelText="取消"
      footer={dialog === 'bottom' || dialog === 'conflict' ? null : undefined}
      confirmLoading={busy === 'opening'} closable={busy !== 'opening'}
      cancelButtonProps={{ disabled: busy === 'opening' }}
      okButtonProps={{ loading: busy === 'preparing', disabled: dialog === 'open' ? !!busy || !modelId.trim() : dialog === 'model' ? !!busy || !name.trim() || !context.trim() || !asOf :
        dialog === 'edge' ? !editable || !from || !to || (!!parallel && !channel) : !editable || !name.trim() }}>
      {dialog === 'open' && <div className="modal-fields">
        {models.map(model => <button className="model-row" key={model.model_id} disabled={!!busy} onClick={() => setModelId(model.model_id)}>
          <strong>{model.name}</strong><span>{model.model_id} · 格式 {model.schema_version} · 修订 {model.revision}{model.read_only ? ' · 只读' : ''}</span></button>)}
        <label className="field"><span>模型 ID</span><input value={modelId} onChange={event => setModelId(event.target.value)} /></label>
        {modelListIssues.map((issue, index) => <p key={index} className="inline-alert">{issue.message}</p>)}
        {session.openFailure === modelId && <button className="small-button" onClick={() => showRecovery(modelId)}>预览上一有效稿</button>}
      </div>}
      {(dialog === 'model' || dialog === 'node' || dialog === 'group') && <div className="modal-fields">
        <label className="field"><span>{dialog === 'model' ? '模型名称' : dialog === 'node' ? '节点名称' : '分组名称'}</span>
          <input value={name} onChange={event => setName(event.target.value)} /></label>
        {dialog === 'node' && <Choice label="节点主类型" value={nodeKind} options={nodeKinds}
          commit={value => { if (value) setNodeKind(value) }} />}
        {dialog === 'model' && <>
          <label className="field"><span>基准工况</span><input value={context} onChange={event => setContext(event.target.value)} /></label>
          <label className="field"><span>基准日期</span><input type="date" value={asOf} onChange={event => setAsOf(event.target.value)} /></label>
        </>}
      </div>}
      {dialog === 'edge' && <div className="modal-fields">{(['起点', '终点'] as const).map((label, index) =>
        <Choice key={label} label={label} value={index ? to : from} empty="选择节点"
          options={draft?.nodes.map(node => ({ value: node.node_id, label: `${node.name} · ${node.node_id}` })) ?? []}
          commit={id => { setChannel(null); if (index) setTo(id); else setFrom(id) }} />)}</div>}
      {dialog === 'edge' && parallel && <details open><summary>同向通道身份</summary>
        <ChannelFields key={JSON.stringify([from, to])} value={channel} commit={setChannel} disabled={!editable} />
        {channel && <p>已登记通道 {channel.channel_id}</p>}
        {draft?.edges.filter(row => row.from_id === from && row.to_id === to).map(row =>
          <button className="text-button" key={row.edge_id} onClick={() => { setDialog(null); select({ type: 'edge', id: row.edge_id }, true) }}>
            查看已有连线 {row.edge_id}
          </button>)}
      </details>}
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
            setDragMode('background'); setDialog(null)
          }}>在画布拖动底图</button>
        </>}
      </div>}
      {dialog === 'conflict' && <div className="modal-fields">
        {remoteRevision !== undefined && remoteRevision !== null && <p>本地修订 {revision} · 服务端修订 {remoteRevision}</p>}
        {conflict?.error.issues.map((issue, index) => <p key={index} className="inline-alert">{issue.message}</p>)}
        {comparison && <Comparisons comparison={comparison} jumpObject={ref => {
          select(ref, true); setDialog(null); showReconcile()
        }} jumpDevice={(change, digest) => { jumpChangedDevice(change, digest); setDialog(null); showReconcile() }}
          jumpExistingDevice={key => { jumpDevice(key); setDialog(null); showReconcile() }} />}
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
        {(dirty || needsReconcile) && <button className="primary-button" disabled={!canEdit(session) || !!conflict}
          onClick={async () => {
            const flow = ++modelFlow.current
            if (pendingModel && await save() && flow === modelFlow.current) {
              setPendingModel(null)
              void performModel(pendingModel)
            }
          }}>保存并继续</button>}
      </div>}>
      <p>切换模型或重新打开会结束当前编辑会话。选择如何处理当前工作稿。</p>
      {hasUnappliedPanel() && <p className="inline-alert" role="status">当前核对面板存在未应用的暂填输入，切换模型将清空面板暂存。</p>}
      {baselineChange && <p className="inline-alert" role="alert">{baselineChange}</p>}
    </Modal>
    <Modal title="处理尚未保存的编辑" open={exportUnsaved} onCancel={() => { if (!busy) setExportUnsaved(false) }}
      closable={!busy} footer={<div className="modal-actions">
        <button className="small-button" disabled={!!busy} onClick={() => setExportUnsaved(false)}>取消</button>
        <button className="small-button" disabled={!!busy} onClick={() => { void prepareExport('discard') }}>放弃并预检</button>
        <button className="primary-button" disabled={!canEdit(session) || !!conflict}
          onClick={() => { void prepareExport('save') }}>保存并预检</button>
      </div>}>
      <p>发布预检使用已存修订。请选择如何处理当前编辑。</p>
      {baselineChange && <p className="inline-alert" role="alert">{baselineChange}</p>}
      {notice && <p role="status">{notice}</p>}
    </Modal>
    <Modal open={workflow !== null} title={workflow === 'release' ? '查看冻结版' : workflow === 'export' ? '发布预检' :
      workflow === 'scope' ? '选择发布范围' : workflow === 'checked' ? '核对现存草稿' :
      recovery?.action === 'rebuild_baseline' ? '重建为待核草稿' : '预览上一有效稿'}
      className="version-modal" width={820} footer={null} onCancel={cancelWorkflow} closable={!writing}>
      <div className="modal-fields">
        {session.workflowLoading && <p role="status">正在读取…</p>}
        {session.workflowError && <div role="alert">
          {session.workflowError.issues.length ? session.workflowError.issues.map((issue, index) =>
            <IssueRow key={index} issue={issue} />) : session.workflowError.message}
        </div>}
        {workflow === 'recovery' && <>
          <p>模型 <code>{recoveryId}</code></p>
          {recovery?.read_only && <>
            <p>格式 1.0 · 只读</p>
            {recovery.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
          </>}
          {recovery && recoveryPreview && <>
            <p>{recovery.backup ? '备份' : '已存原稿'}修订 {recoveryPreview.revision}。应用后将生成更高修订。</p>
            <PreviewGraph key={`${recoveryId}:${recoveryPreview.revision}:${recoveryPreview.device_sha256}`}
              draft={recoveryPreview.working_copy} permits={recoveryPreview.permits} />
            {recoveryPreview.working_copy.schema_version === '2.0' && <BoundaryView model={recoveryPreview.working_copy} />}
            <ScopeView scope={recoveryPreview.working_copy.scope} />
            {[...recovery.issues, ...recoveryPreview.issues]
              .filter((issue, index, all) => all.findIndex(row => JSON.stringify(row) === JSON.stringify(issue)) === index)
              .map((issue, index) => <IssueRow key={index} issue={issue} />)}
            {recoveryPreview.comparison && <Comparisons comparison={recoveryPreview.comparison} />}
            {inputsAtRisk && <p>当前编辑会结束。恢复后可下载独立本地副本核对未存编辑。</p>}
          </>}
          <div className="modal-actions">
            <button className="small-button" disabled={writing} onClick={cancelWorkflow}>取消预览</button>
            {draft && inputsAtRisk && <button className="small-button" disabled={writing} onClick={() => exportLocal(draft)}>保留本地副本</button>}
            <button className="small-button" disabled={writing || session.workflowLoading}
              onClick={() => { void session.previewRecovery(recoveryId) }}>重新预览</button>
            <button className="primary-button" disabled={recovery?.read_only || !recovery?.restore_token || writing || session.workflowLoading}
              onClick={async () => {
                const pending = useSession.getState().unknownWrite
                if (await session.applyRecovery(Boolean(inputsAtRisk))) resetWorkspace(recoveryId)
                else if (useSession.getState().unknownWrite !== pending) setWorkflow(null)
              }}>{writing ? '正在应用…' : inputsAtRisk ? '保留副本并应用恢复' : '应用恢复预览'}</button>
          </div>
        </>}
        {workflow === 'export' && <>
          {exportPreview && <>
            <p>已存草稿 <code>{exportPreview.model_id}</code> · 修订 {exportPreview.revision}</p>
            <p className="break-text">已核对设备摘要 <code>{exportPreview.device_sha256}</code></p>
            <ScopeView scope={exportPreview.scope} locate={ref => { select(ref, true); cancelWorkflow() }} />
            <ChecklistView checklist={exportPreview.checklist} locate={ref => { select(ref, true); cancelWorkflow() }}
              jump={issue => { jumpIssue(issue); cancelWorkflow() }}
              jumpDevice={key => { jumpDevice(key); cancelWorkflow() }} />
            <PermitDetails permits={exportPreview.permits} failed={exportPreview.permission.state === 'invalid'} locate={ref => { select(ref, true); cancelWorkflow() }} />
            <p>{exportPreview.can_publish ? '本修订可发布。发布后可按版本查看并下载。' : '请按核对清单处理后重新预检。'}</p>
          </>}
          {session.workflowError && comparison && <Comparisons comparison={comparison} />}
          <div className="modal-actions">
            <button className="small-button" disabled={writing} onClick={cancelWorkflow}>取消预检</button>
            <button className="small-button" disabled={!editable || !session.saved || dirty || !!conflict || needsReconcile ||
              session.workflowLoading} onClick={() => setWorkflow('scope')}>选择发布范围</button>
            <button className="small-button" disabled={writing || session.workflowLoading}
              onClick={() => { void session.previewExport() }}>重新预检</button>
            <button className="primary-button" disabled={!exportPreview?.can_publish || writing}
              onClick={async () => {
                if (await session.publish()) {
                  const published = useSession.getState().published!
                  showRelease(published.model_id, published.revision)
                } else if (useSession.getState().unknownWrite) setWorkflow(null)
              }}>{writing ? '正在发布…' : exportPreview ? purposeName(exportPreview.scope) : '发布'}</button>
          </div>
        </>}
        {workflow === 'scope' && draft?.schema_version === '2.0' && session.saved && <PublicationScope key={`${token}:${revision}`} draft={draft}
          locate={ref => { cancelWorkflow(); select(ref, true) }} review={ref => { cancelWorkflow(); openReviewPanel(ref) }} disabled={!editable || dirty || !!conflict || needsReconcile}
          cancel={() => setWorkflow('export')}
          apply={scope => {
            const current = useSession.getState()
            if (current.draft !== draft || !canEdit(current) || isDirty(current) || current.conflict || current.needsReconcile) return
            current.edit('应用发布范围', working => { working.scope = scope })
            cancelWorkflow()
            setExportUnsaved(true)
          }} />}
        {workflow === 'release' && <>
          <form className="version-fields" onSubmit={event => {
            event.preventDefault()
            if (releaseId && Number.isSafeInteger(releaseNumber)) void session.readRelease({ model_id: releaseId, revision: releaseNumber })
          }}>
            <label className="field"><span>发布模型 ID</span><input value={releaseId} onChange={event => {
              setReleaseId(event.target.value); session.cancelWorkflow()
            }} /></label>
            <label className="field"><span>发布修订</span><input inputMode="numeric" value={releaseRevision} onChange={event => {
              setReleaseRevision(event.target.value); session.cancelWorkflow()
            }} /></label>
            <button type="submit" className="small-button" disabled={!releaseId.trim() || !Number.isSafeInteger(releaseNumber)}>读取冻结版</button>
          </form>
          {release && <>
            {release.release_view.schema_version === '1.0' && <button disabled={blocked} onClick={() => showUpgrade({
              source_model_id: release.release_view.model_id, source_kind: 'release', source_revision: release.release_view.revision,
            })}>升级为 2.0</button>}
            <button className="primary-button" onClick={async () => {
              const file = await session.downloadRelease()
              if (file) {
                saveFile(file.blob, file.name)
                if (globalThis.crypto.subtle) {
                  const digest = await crypto.subtle.digest('SHA-256', await file.blob.arrayBuffer())
                    .then(buffer => Array.from(new Uint8Array(buffer), byte => byte.toString(16).padStart(2, '0')).join(''), () => '')
                  if (digest) setDownloadDigest({ state: release, digest })
                }
              }
            }}>下载冻结 JSON</button>
            {session.downloadNotice && <p role="status">{session.downloadNotice}</p>}
            {downloadDigest?.state === release && <p className="break-text">下载原字节摘要 <code>{downloadDigest.digest}</code></p>}
            <FrozenView key={`${release.release_view.model_id}:${release.release_view.revision}`} state={release} />
          </>}
        </>}
        {workflow === 'checked' && session.checkedRecovery && <>
          <p>现存修订 {session.checkedRecovery.revision} · <code>{session.checkedRecovery.device_sha256}</code></p>
          <PreviewGraph draft={session.checkedRecovery.working_copy} />
          <div className="modal-actions">
            <button className="small-button" onClick={cancelWorkflow}>取消</button>
            {draft && inputsAtRisk && <button className="small-button" onClick={() => exportLocal(draft)}>保留本地副本</button>}
            <button className="primary-button" onClick={() => {
              const id = session.checkedRecovery!.working_copy.model_id
              if (session.adoptCheckedRecovery()) resetWorkspace(id)
            }}>重新打开已存稿</button>
          </div>
        </>}
      </div>
    </Modal>
    {saveCheck && <SaveReconciliation close={() => setSaveCheck(false)} onResolved={() => {
      setSaveCheck(false)
      const current = useSession.getState()
      if (current.token !== token && current.draft) resetWorkspace(current.draft.model_id)
    }} />}
    {upgrade && <UpgradeModal key={JSON.stringify(upgrade)} source={upgrade} current={currentSource}
      exportLocal={draft && dirty ? () => exportLocal(draft) : undefined}
      close={() => setUpgrade(null)} opened={resetWorkspace} recover={id => { setUpgrade(null); showRecovery(id) }} />}
  </div>
}
