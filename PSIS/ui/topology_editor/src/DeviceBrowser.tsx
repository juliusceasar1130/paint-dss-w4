import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'
import { Modal } from 'antd'
import { api, ApiError } from './api'
import { plcLabel, plcName } from './plc'
import type { PlcNameMap } from './plc'
import type { Label, Page, Point } from './api'
import type { DeviceChange } from './contracts.generated'
import { applyBinding, bindingConflicts, mappingKeys } from './binding'
import type { BindingPlan } from './binding'
import { Choice } from './Fields'
import { keyId, keyText, nodeKinds, reviewFields } from './model'
import type { DeviceKey, DraftDocument, LocationKey, Node } from './model'
import { useSession } from './session'
import { deviceRows } from './VersionViews'

type ComparedDeviceTarget = { change: DeviceChange; digest: string; generation: number }
export type DeviceTarget = { area: string; key?: DeviceKey } | ComparedDeviceTarget
export type DeviceLocation = DeviceTarget & { sequence: number }
type ComparedDevice = ComparedDeviceTarget & { sequence: number }
type Dialog = 'bind' | 'new' | 'split' | 'exclude' | null
type Assignment = BindingPlan['assignments'][number]

export function DeviceBrowser({ draft, editable, selected, onSelect, location, collapseControl, onModalOpen }: {
  draft: DraftDocument | null; editable: boolean; selected: LocationKey; onSelect: (ref: LocationKey) => void;
  location: DeviceLocation | null; collapseControl: ReactNode; onModalOpen: (open: boolean) => void
}) {
  const { digest, revision, token, validation, edit, observeDevice, observeDeviceFailure } = useSession()
  const [labelQuery, setLabelQuery] = useState('')
  const [labelPage, setLabelPage] = useState(0)
  const [pointQuery, setPointQuery] = useState('')
  const [pageSize, setPageSize] = useState(25)
  const [pointPage, setPointPage] = useState(0)
  const [plc, setPlc] = useState('')
  const [plcNames, setPlcNames] = useState<PlcNameMap>(null)
  const [labels, setLabels] = useState<Page<Label> | null>(null)
  const [pointResult, setPointResult] = useState<Page<Point> | null>(null)
  const [area, setArea] = useState<string | null>(null)
  const [choices, setChoices] = useState<DeviceKey[]>([])
  const [focusKey, setFocusKey] = useState('')
  const [compared, setCompared] = useState<ComparedDevice | null>(null)
  const [labelError, setLabelError] = useState('')
  const [pointError, setPointError] = useState('')
  const [dialog, setDialog] = useState<Dialog>(null)
  useEffect(() => {
    onModalOpen(dialog !== null)
    return () => onModalOpen(false)
  }, [dialog, onModalOpen])
  const [target, setTarget] = useState('')
  const [mode, setMode] = useState<'all' | 'selected'>('all')
  const [replace, setReplace] = useState('')
  const [assignments, setAssignments] = useState<Assignment[]>([])
  const [evidence, setEvidence] = useState('')
  const [name, setName] = useState('')
  const [kind, setKind] = useState<Node['kind']>('buffer')
  const [exclusionKey, setExclusionKey] = useState<DeviceKey | null>(null)
  const modelId = draft?.model_id
  const labelLimit = 12
  const summary = validation?.mapping_summary

  useEffect(() => {
    let live = true
    api.plcNames().then(result => { if (live) setPlcNames(result.names) },
      () => { if (live) setPlcNames(null) })
    return () => { live = false }
  }, [token])

  useEffect(() => {
    if (compared) return
    let active = true
    const load = setTimeout(() => {
      const stillCurrent = deviceContext(token, modelId, revision, digest)
      const current = () => active && stillCurrent()
      api.labels(labelQuery, plc, labelPage * labelLimit, labelLimit).then(result => {
        if (!current()) return
        setLabels(result)
        setLabelError(result.issues.map(issue => issue.message).join(' · '))
        observeDevice(result.device_sha256)
      }, (error: ApiError) => {
        if (!current()) return
        setLabels(null)
        setLabelError(error.message)
        observeDeviceFailure(error)
      })
    }, 130)
    return () => { active = false; clearTimeout(load) }
  }, [compared, labelQuery, plc, labelPage, token, modelId, revision, digest, draft, observeDevice, observeDeviceFailure])

  useEffect(() => {
    let active = true
    if (compared || area === null || !digest) return
    const load = setTimeout(() => {
      const stillCurrent = deviceContext(token, modelId, revision, digest)
      const current = () => active && stillCurrent()
      api.points(area, digest, pointQuery, plc, pointPage * pageSize, pageSize).then(result => {
        if (!current() || result.process_area !== area) return
        if (result.device_sha256 !== digest) {
          setPointResult(null)
          observeDevice(result.device_sha256)
          return
        }
        setPointResult(result)
        setPointError(result.issues.map(issue => issue.message).join(' · '))
      }, (error: ApiError) => {
        if (!current()) return
        setPointResult(null)
        setPointError(error.status === 404 ? '此标签已不在当前设备配置中' : error.message)
        observeDeviceFailure(error)
      })
    }, 130)
    return () => { active = false; clearTimeout(load) }
  }, [compared, area, digest, pointQuery, plc, pointPage, pageSize, token, modelId, revision, draft, observeDevice, observeDeviceFailure])

  useEffect(() => {
    if (!location) return
    if ('change' in location) {
      setCompared(location)
      setDialog(null)
      return
    }
    setCompared(null)
    setArea(location.area)
    setLabelQuery(location.area)
    setLabelPage(0)
    setPlc(location.key?.plc ?? '')
    setChoices([])
    setPointPage(0)
    setPointQuery(location.key?.tag ?? '')
    setFocusKey(location.key ? keyId(location.key) : '')
    setPointResult(null)
  }, [location])

  function selectLabel(value: string) {
    if (value === area) { setArea(null); return }
    setArea(value)
    setPointQuery('')
    setPointPage(0)
    setChoices([])
    setFocusKey('')
    setPointResult(null)
    setPointError('')
  }

  function open(action: Dialog) {
    setMode(choices.length ? 'selected' : 'all')
    setTarget(selected.type === 'node' ? selected.id : '')
    setReplace(draft?.mappings.find(row => row.process_area === area && row.mode === 'all')?.mapping_id ?? '')
    setAssignments([])
    setEvidence('')
    setName(area ?? '')
    setKind('buffer')
    setDialog(action)
  }

  const label = labels?.items.find(item => item.process_area === area)
  const priorMapping = draft?.mappings.find(row => row.mapping_id === replace)
  const nodeChoices = draft?.nodes.map(node => ({ value: node.node_id, label: `${node.name} · ${node.node_id}` })) ?? []
  const plannedKeys = new Set(assignments.flatMap(assignment => assignment.keys.map(keyId)))
  const openChoices = choices.filter(key => !plannedKeys.has(keyId(key)))
  const bindingItems = dialog === 'split' ? assignments : [{ nodeId: target, keys: choices }]
  const plan: BindingPlan = { label: area ?? '', mode: dialog === 'split' ? 'selected' : mode,
    assignments: bindingItems, replace: dialog === 'split' && replace ? [replace] : [] }
  const conflicts = draft && dialog && dialog !== 'exclude' ? bindingConflicts(draft, plan) : []
  const allKeys = draft && area ? mappingKeys(draft, { mode: 'all', process_area: area, selected_keys: [] }) : []
  const aliases = allKeys.filter(key => (plan.mode === 'all' || bindingItems.some(item => item.keys.some(p => keyId(p) === keyId(key)))) &&
    draft?.device_index.some(row => keyId(row) === keyId(key) && row.process_area !== area))
  const splitKeys = new Set(bindingItems.flatMap(item => item.keys.map(keyId)))
  const missingSplitKeys = draft && priorMapping ? mappingKeys(draft, priorMapping).filter(key => !splitKeys.has(keyId(key))) : []
  const bindingReady = editable && Boolean(area) && (dialog === 'new' ? Boolean(name.trim()) :
    dialog === 'split' ? !!replace && assignments.length >= 2 && !missingSplitKeys.length : Boolean(target)) &&
    (plan.mode === 'all' ? Boolean(allKeys.length) : bindingItems.every(item => item.keys.length)) &&
    !conflicts.length && (!aliases.length || Boolean(evidence.trim()))

  function submit() {
    if (!bindingReady || !draft) return
    const ids = plan.assignments.map(() => crypto.randomUUID())
    const createdNode = dialog === 'new' ? crypto.randomUUID() : null
    edit(dialog === 'split' ? '拆分标签映射' : '绑定设备标签', draft => {
      if (createdNode) {
        draft.nodes.push({ ...reviewFields(), node_id: createdNode, name, kind, line: null,
          group_id: null, process_section_id: null, binding_status: 'mapped', note: '' })
      }
      applyBinding(draft, createdNode ? { ...plan, assignments: [{ ...plan.assignments[0], nodeId: createdNode }] } : plan, ids, evidence)
    })
    setChoices([])
    setDialog(null)
    onSelect(createdNode ? { type: 'node', id: createdNode } : { type: 'mapping', id: ids[0] })
  }

  function setExcluded(row: DeviceKey, reason: string | null) {
    if (!editable) return
    edit(reason ? '标记设备排除' : '撤销设备排除', draft => {
      draft.excluded_keys = draft.excluded_keys.filter(key => keyId(key) !== keyId(row))
      if (reason) draft.excluded_keys.push({ plc: row.plc, tag: row.tag, reason })
    })
    setDialog(null)
  }

  const plcs = [...new Set([...(draft?.device_index.map(row => row.plc) ?? []),
    ...(labels?.items.flatMap(row => row.plc_counts.map(entry => entry.plc)) ?? [])])].sort()
  const currentPoints = pointResult?.device_sha256 === digest ? pointResult : null
  const activeLabels = !draft || labels?.device_sha256 === digest ? labels : null

  if (compared) return <ComparedPoint key={compared.sequence} location={compared} close={() => setCompared(null)}
    collapseControl={collapseControl} />

  return <section className="device-browser" aria-label="设备标签">
    <div className="panel-title"><div><span className="panel-kicker">配置索引</span><h2>设备标签</h2></div>
      <div className="device-panel-tools"><span className="count-token">{activeLabels?.total ?? '—'}</span>{collapseControl}</div></div>
    <div className="catalog-filters">
      <label className="search-input"><span className="sr-only">搜索设备标签</span><span aria-hidden="true">⌕</span>
        <input placeholder="搜索设备标签" value={labelQuery} onChange={event => { setLabelQuery(event.target.value); setLabelPage(0) }} /></label>
      <Choice label="PLC 筛选" value={plc} empty="全部 PLC" options={plcs.map(value => ({ value, label: plcLabel(value, plcNames) }))}
        commit={value => { setPlc(value); setLabelPage(0); setPointPage(0) }} />
    </div>
    {labelError && <p className="inline-alert" role="status">{labelError}</p>}
    <div className={`label-results ${area === null ? '' : 'with-details'}`}>
      {activeLabels?.items.map(item => {
        const counts = summary?.label_counts.find(row => row.process_area === item.process_area)
        const coverage = counts ? counts.bound_count === 0 ? '未绑定' : counts.total_count === counts.bound_count ? '全部' : '部分' : '待核'
        return <button key={item.process_area} className={`label-row ${area === item.process_area ? 'active' : ''}`}
          aria-expanded={area === item.process_area} onClick={() => selectLabel(item.process_area)}>
          <span className="label-name">{item.process_area}</span>
          <span className="label-meta"><span>{item.point_count} 点</span><span className="label-coverage">{coverage}{counts && ` ${counts.bound_count}/${counts.total_count}`}</span></span>
        </button>
      })}
      {activeLabels?.total === 0 && <p className="muted empty-inset">当前筛选没有匹配标签</p>}
      {!activeLabels && !labelError && <p className="muted empty-inset">读取设备标签…</p>}
    </div>
    <Pager name="标签" page={labelPage} size={labelLimit} total={activeLabels?.total ?? 0} jump={setLabelPage} />
    {area !== null && <div className="label-details">
      <div className="device-detail-title"><strong>{area}</strong><span>已选 {choices.length} 键</span></div>
      {label && <div className="plc-counts">{label.plc_counts.map(entry =>
        <span key={entry.plc} title={plcName(entry.plc, plcNames)}>{entry.plc} · {entry.point_count}</span>)}</div>}
      <div className="point-filters">
        <label><span className="sr-only">搜索滚床</span><input placeholder="搜索滚床" value={pointQuery}
          onChange={event => { setPointQuery(event.target.value); setPointPage(0) }} /></label>
        <select aria-label="滚床每页条数" value={pageSize} onChange={event => { setPageSize(Number(event.target.value)); setPointPage(0) }}>
          {[1, 10, 25, 50, 100, 200].map(size => <option key={size} value={size}>{size} / 页</option>)}
        </select>
      </div>
      {pointError && <p className="inline-alert" role="status">{pointError}</p>}
      {currentPoints?.total === 0 && <p className="muted">当前筛选没有滚床</p>}
      {!digest && <p className="muted">打开能读取设备配置的草稿后可核对滚床键。</p>}
      <div className="point-list">
        {currentPoints?.items.map(row => {
          const id = keyId(row)
          const owner = summary?.owners.find(item => keyId(item.key) === id)
          const excluded = draft?.excluded_keys.find(item => keyId(item) === id)
          const unassigned = summary?.unassigned_keys.some(item => keyId(item) === id)
          const active = choices.some(item => keyId(item) === id)
          return <div className={`point-row ${focusKey === id ? 'highlight' : ''}`} data-device-key={id} key={id}>
            <label><input type="checkbox" checked={active} aria-label={`选中滚床 ${keyText(row)}`}
              onChange={() => setChoices(list => active ? list.filter(key => keyId(key) !== id) : [...list, { plc: row.plc, tag: row.tag }])} />
              <span><strong>{keyText(row)}</strong>{row.rb_index && <small>展示号 {row.rb_index}</small>}</span>
            </label>
            {owner ? <div className="point-status">{owner.mapping_ids.length > 1 ? '归属冲突' : '已归属'} {owner.mapping_ids.map(mapping =>
              <button className="text-button" key={mapping} onClick={() => onSelect({ type: 'mapping', id: mapping })}>{mapping}</button>)}</div> :
              excluded ? <div className="point-status">已排除 · {excluded.reason} <button className="text-button" disabled={!editable}
                onClick={() => setExcluded(row, null)}>撤销排除</button></div> :
              unassigned ? <div className="point-status">未归属 <button className="text-button" disabled={!editable}
                onClick={() => { setExclusionKey(row); open('exclude') }}>标记排除</button></div> : <div className="point-status">归属待核</div>}
          </div>
        })}
      </div>
      <Pager name="滚床" page={pointPage} size={pageSize} total={currentPoints?.total ?? 0} jump={setPointPage} />
      <div className="device-actions">
        <button className="small-button" disabled={!editable || !draft?.nodes.length} onClick={() => open('bind')}>绑定到节点</button>
        <button className="small-button" disabled={!editable} onClick={() => open('new')}>新建绑定节点</button>
        <button className="small-button full" disabled={!editable || !draft?.mappings.some(row => row.process_area === area && row.mode === 'all')}
          onClick={() => open('split')}>拆分标签映射{choices.length ? `（${choices.length} 键）` : ''}</button>
      </div>
    </div>}
    <Modal title={dialog === 'split' ? '拆分标签映射' : dialog === 'new' ? '新建绑定节点' : dialog === 'exclude' ? '标记设备排除' : '绑定设备标签'}
      open={dialog !== null} onCancel={() => setDialog(null)} okText={dialog === 'split' ? '应用拆分' : '应用'}
      cancelText="取消" width={590} okButtonProps={{ disabled: dialog === 'exclude' ? !editable || !evidence.trim() : !bindingReady }}
      onOk={() => dialog === 'exclude' && exclusionKey ? setExcluded(exclusionKey, evidence) : submit()}>
      {dialog === 'exclude' ? <><p>{exclusionKey && keyText(exclusionKey)}</p>
        <label className="field"><span>排除理由</span><textarea value={evidence} onChange={event => setEvidence(event.target.value)} /></label></> :
        <div className="modal-fields">
          <p className="modal-context">{area} · {allKeys.length} 个配置键 · 已勾选 {choices.length} 键</p>
          {dialog === 'new' && <><label className="field"><span>节点名称</span><input value={name} onChange={event => setName(event.target.value)} /></label>
            <Choice label="节点主类型" value={kind} options={nodeKinds} commit={value => { if (value) setKind(value) }} /></>}
          {dialog === 'split' && <Choice label="替换的整组映射" value={replace} empty="选择整组映射"
            options={draft?.mappings.filter(row => row.process_area === area && row.mode === 'all').map(row => ({
              value: row.mapping_id, label: `${row.mapping_id} → ${row.node_id}`,
            })) ?? []} commit={setReplace} />}
          {dialog !== 'new' && <Choice label="目标节点" value={target} empty="选择目标节点" options={nodeChoices} commit={setTarget} />}
          {dialog === 'split' ? <>
            <fieldset className="split-keys"><legend>选择本组的滚床键</legend>
              {allKeys.filter(key => !plannedKeys.has(keyId(key))).map(key => <label key={keyId(key)}>
                <input type="checkbox" checked={choices.some(row => keyId(row) === keyId(key))}
                  onChange={event => setChoices(items => event.target.checked ? [...items, key] : items.filter(item => keyId(item) !== keyId(key)))} />
                {keyText(key)}
              </label>)}
            </fieldset>
            <button className="small-button" disabled={!target || !openChoices.length}
              onClick={() => { setAssignments(rows => [...rows, { nodeId: target, keys: openChoices }]); setChoices([]) }}>加入拆分方案</button>
            {assignments.map((entry, index) => <div key={index} className="split-preview">
              <strong>{entry.nodeId}</strong> ← {entry.keys.map(keyText).join('、')}
              <button className="text-button" onClick={() => setAssignments(items => items.filter((_, i) => i !== index))}>移除该批</button>
            </div>)}
            {!!missingSplitKeys.length && <p className="muted">还有 {missingSplitKeys.length} 个原整组键待分配。</p>}
          </> : <Choice label="绑定方式" value={mode} options={{ all: '整组', selected: '部分（已勾选键）' }}
            commit={value => { if (value) setMode(value) }} />}
          {!!aliases.length && <label className="field"><span>混合标签或别名取舍证据</span>
            <textarea value={evidence} onChange={event => setEvidence(event.target.value)} /></label>}
          {!!conflicts.length && <div className="inline-alert" role="alert">归属冲突
            <ul>{conflicts.map((conflict, index) => <li key={index}>{keyText(conflict.key)} · {area}
              {conflict.duplicate && ' · 在拆分方案中重复'}
              {conflict.exclusion && ` · 排除项 ${conflict.exclusion}`}
              {conflict.overlaps.map(row => ` · ${row.process_area} / 映射 ${row.mapping_id} → 节点 ${row.node_id}`).join('')}
            </li>)}</ul>
          </div>}
        </div>}
    </Modal>
  </section>
}

function ComparedPoint({ location, close, collapseControl }: {
  location: ComparedDevice; close: () => void; collapseControl: ReactNode
}) {
  const { change: { key, before, after }, digest } = location
  const area = Object.keys(after)[0]
  const stale = useSession(state => state.generation !== location.generation)
  const [point, setPoint] = useState<Point | null>(null)
  const [message, setMessage] = useState('')
  useEffect(() => {
    if (area === undefined || stale) return
    let active = true
    const current = () => active && useSession.getState().generation === location.generation
    async function locate(area: string) {
      try {
        // Search results include partial matches. Walk their pages to find the exact pair.
        const limit = 200
        let offset = 0
        while (current()) {
          const result = await api.points(area, digest, key.tag, key.plc, offset, limit)
          if (!current()) return
          if (result.device_sha256 !== digest || result.process_area !== area) throw new ApiError(502, [])
          const match = result.items.find(row => row.plc === key.plc && row.tag === key.tag)
          if (match) { setPoint(match); return }
          offset += limit
          if (offset >= result.total) break
        }
        setMessage('当前设备对账未找到此精确键，请重新查看设备差异。')
      } catch (error) {
        if (!current()) return
        setMessage(error instanceof ApiError && error.status === 409 ?
          '设备配置已再次变化，请重新核对差异。' : error instanceof Error ? error.message : '读取滚床失败')
      }
    }
    void locate(area)
    return () => { active = false }
  }, [area, digest, key, location.generation, stale])

  return <section className="device-browser" aria-label="设备标签">
    <div className="panel-title"><h2>设备对账定位</h2>
      <div className="device-panel-tools"><button className="small-button" onClick={close}>返回设备目录</button>
        {collapseControl}</div></div>
    <div className="label-details">
      <p>现配只读 · <code className="break-text">{digest}</code></p>
      <p>变更前 {deviceRows(before)}</p>
      <p>变更后 {deviceRows(after)}</p>
      {stale ? <p role="status">工作状态已变化，请重新定位设备差异。</p> :
        area === undefined ? <p role="status">当前设备配置已删除此键 · <code>{keyText(key)}</code></p> : <>
        <div className="device-detail-title"><strong>{area}</strong></div>
        <div className="point-filters">
          <label><span className="sr-only">搜索滚床</span><input readOnly value={key.tag} /></label>
        </div>
        {point ? <div className="point-row highlight" data-device-key={keyId(point)}>
          <strong>{keyText(point)}</strong>{point.rb_index && <small>展示号 {point.rb_index}</small>}
        </div> : <p role="status">{message || '正在读取当前滚床…'}</p>}
      </>}
    </div>
  </section>
}

function deviceContext(token: number, modelId: string | undefined, revision: number | null, digest: string | null) {
  const generation = useSession.getState().generation
  return () => {
    const state = useSession.getState()
    return state.token === token && state.draft?.model_id === modelId && state.revision === revision &&
      state.digest === digest && state.generation === generation
  }
}

function Pager({ name, page, size, total, jump }: { name: string; page: number; size: number; total: number; jump: (page: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size))
  if (pages === 1 && page === 0) return null
  return <div className="pager">
    <button className="icon-button" aria-label={`${name}上一页`} disabled={!page} onClick={() => jump(page - 1)}>‹</button>
    <span>{page + 1} / {pages}</span>
    <button className="icon-button" aria-label={`${name}下一页`} disabled={page + 1 >= pages} onClick={() => jump(page + 1)}>›</button>
  </div>
}
