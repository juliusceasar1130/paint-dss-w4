import { useState } from 'react'
import { ReactFlowProvider } from '@xyflow/react'
import { Canvas, setCollapsed } from './Canvas'
import type { ViewMode } from './Canvas'
import type { Comparison, Permission } from './api'
import type { Checklist, DeviceChange, ReleaseState, Scope } from './contracts.generated'
import { keyId, keyText, objectKinds, routeStatuses } from './model'
import type { DeviceKey, Draft, Issue, ObjectRef } from './model'

export function saveFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function IssueRow({ issue, jump }: { issue: Issue; jump?: (issue: Issue) => void }) {
  const paths = [...new Set([issue.path, ...(issue.source_paths ?? [])].filter(Boolean))]
  const config = paths.some(path => path.startsWith('/config/'))
  const details = <>
    <span className={`issue-level ${issue.severity}`}>{({ error: '错误', review: '待核', warning: '提示' })[issue.severity]}</span>
    <code>{issue.code}</code><span>{issue.message}{issue.object_id ? ` · ${issue.object_id}` : ''}</span>
    {!!issue.keys?.length && <code>{issue.keys.map(keyText).join('、')}</code>}
    <small>{issue.suggestion}</small>
    {!!paths.length && <span className="issue-path">{config ? '按设备 JSON 路径核对 ' : ''}<code>{paths.join(' · ')}</code></span>}
  </>
  return jump ? <button className="issue-row" onClick={() => jump(issue)}>{details}</button> :
    <div className="issue-row">{details}</div>
}

type DeviceJump = (key: DeviceKey) => void
const kinds: Record<string, string> = { added: '新增键', removed: '删除键', source_labels: '源标签变化', display: '展示号变化' }
export const deviceRows = (rows: Record<string, string>) =>
  Object.entries(rows).map(([area, number]) => `${area} · 展示号 ${number || '空'}`).join('、') || '无'

export function Comparisons({ comparison, jumpObject, jumpDevice, jumpExistingDevice }: {
  comparison: Comparison
  jumpObject?: (ref: ObjectRef) => void
  jumpDevice?: (change: DeviceChange, digest: string) => void
  jumpExistingDevice?: DeviceJump
}) {
  const records = new Map(comparison.object_changes.map(row => [JSON.stringify([row.object_type, row.object_id]), row]))
  const changes = new Map(comparison.device_changes.map(row => [keyId(row.key), row]))
  return <div className="comparison">
    <p>已存设备摘要 <code>{comparison.previous_sha256}</code></p>
    <p>现配摘要 <code>{comparison.current_sha256}</code></p>
    {comparison.index_order_changed && <p>索引顺序变化</p>}
    {comparison.summary_only && <p>仅原字节摘要变化，已有核对及范围保留。</p>}
    {comparison.scope_changed && <p>确认范围已收缩，请检查现有范围及许可。</p>}
    {comparison.device_changes.map(row => <div key={keyId(row.key)} className="difference-row">
      <strong>{kinds[row.kind] ?? row.kind}</strong>{' '}
      {jumpDevice ? <button className="text-button" onClick={() => jumpDevice(row, comparison.current_sha256)}>
        {keyText(row.key)}</button> : <code>{keyText(row.key)}</code>}
      <p>变更前 {deviceRows(row.before)}</p>
      <p>变更后 {deviceRows(row.after)}</p>
    </div>)}
    {Object.entries(comparison.affected_ids).flatMap(([kind, ids]) => ids.map(id => {
      const key = JSON.stringify([kind, id])
      const record = records.get(key)
      const type = record?.object_type ?? (kind === 'mapping' || kind === 'node' || kind === 'edge' ? kind : null)
      return <div className="difference-row" key={key}>
        {jumpObject && type && record?.after !== null ?
          <button className="text-button" onClick={() => jumpObject({ type, id })}>定位{objectKinds[type]} {id}</button> :
          <strong>待重审 {type ? objectKinds[type] : kind} {id}</strong>}
        {record && <details><summary>变更前后记录</summary>
          <pre>变更前 {JSON.stringify(record.before, null, 2)}</pre>
          <pre>变更后 {JSON.stringify(record.after, null, 2)}</pre>
        </details>}
      </div>
    }))}
    {comparison.affected_exclusions.map(key => {
      const change = changes.get(keyId(key))
      const locate = change && jumpDevice ? () => jumpDevice(change, comparison.current_sha256) :
        jumpExistingDevice ? () => jumpExistingDevice(key) : undefined
      return <p key={keyId(key)}>待重审排除项 · {locate ?
        <button className="text-button" onClick={locate}>{keyText(key)}</button> : <code>{keyText(key)}</code>}</p>
    })}
    {comparison.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
  </div>
}

export const purposeName = (scope: Scope) => scope.purpose === 'candidate' ? '候选发布' : '确认范围发布'

export function ScopeView({ scope, locate }: { scope: Scope; locate?: (ref: ObjectRef) => void }) {
  const sets = [['node', scope.node_ids], ['edge', scope.edge_ids], ['mapping', scope.mapping_ids]] as const
  return <div className="version-scope">
    <strong>{purposeName(scope)}</strong> · 工况 <code>{scope.context}</code> · 基准日期 {scope.as_of}
    {scope.purpose === 'candidate' ? <p>保留物理图、冻结映射和清单。候选许可为空。</p> :
      sets.map(([type, ids]) => <p key={type}>{objectKinds[type]} {ids.length} · {ids.map(id => locate ?
        <button className="text-button" key={id} onClick={() => locate({ type, id })}>{id}</button> :
        <code key={id}> {id}</code>)}</p>)}
  </div>
}

export function ChecklistView({ checklist, jump, locate, jumpDevice }: {
  checklist: Checklist
  jump?: (issue: Issue) => void
  locate?: (ref: ObjectRef) => void
  jumpDevice?: DeviceJump
}) {
  return <div className="version-checklist">
    <h3>核对清单</h3>
    {checklist.issues.map((issue, index) => <IssueRow key={index} issue={issue} jump={jump} />)}
    <details><summary>范围外对象 {checklist.excluded.length}</summary>
      {checklist.excluded.map(row => <p key={JSON.stringify([row.object_type, row.object_id])}>
        {locate ? <button className="text-button" onClick={() => locate({ type: row.object_type, id: row.object_id })}>
          {objectKinds[row.object_type]} {row.object_id}</button> : <code>{row.object_id}</code>} · {row.reason}
      </p>)}
    </details>
    <details><summary>未归属设备 {checklist.unassigned_keys.length}</summary>
      {checklist.unassigned_keys.map(key => <p key={keyId(key)}>{jumpDevice ?
        <button className="text-button" onClick={() => jumpDevice(key)}>{keyText(key)}</button> : keyText(key)}</p>)}
    </details>
  </div>
}

export function PermissionView({ permission }: { permission: Permission }) {
  return <details>
    <summary>基准许可 {permission.edge_ids.length} 条连线</summary>
    {!!permission.edge_ids.length && <p><code>{permission.edge_ids.join('、')}</code></p>}
    {permission.exclusions.map(row => <p key={row.edge_id}><code>{row.edge_id}</code> · {row.reason}</p>)}
  </details>
}

export function PreviewGraph({ draft: source, permission }: { draft: Draft; permission?: Permission }) {
  const [viewMode, setViewMode] = useState<ViewMode>('physical')
  const [draft, setDraft] = useState(() => {
    const draft = structuredClone(source)
    for (const group of Object.values(draft.layout.groups)) group.collapsed = false
    return draft
  })
  const [selected, setSelected] = useState<ObjectRef>({ type: 'model', id: source.model_id })
  const [fitSignal, setFitSignal] = useState(0)
  const edge = selected.type === 'edge' ? draft.edges.find(row => row.edge_id === selected.id) : undefined
  return <>
    <div className="preview-toolbar">
      <strong>物理图 {draft.nodes.length} 节点 · {draft.edges.length} 条连线</strong>
      {permission && <div className="view-switch">
        <button aria-pressed={viewMode === 'physical'} onClick={() => setViewMode('physical')}>冻结物理图</button>
        <button aria-pressed={viewMode === 'permission'} onClick={() => setViewMode('permission')}>冻结许可图</button>
      </div>}
      <button className="small-button" onClick={() => setFitSignal(number => number + 1)}>适应预览</button>
    </div>
    <div className="preview-graph">
      <ReactFlowProvider>
        <Canvas draft={draft} editable={false} preview viewMode={viewMode} validation={null} selected={selected}
          select={setSelected} localGroup={null} expanded={new Set()} toggleGroup={id => setDraft(draft => {
            const next = { ...draft }
            next.layout = { ...draft.layout }
            setCollapsed(next, id)
            return next
          })} fitSignal={fitSignal} locateSignal={0} movingBackground={false} frozenPermission={permission} />
      </ReactFlowProvider>
    </div>
    {edge && <p><code>{edge.edge_id}</code> · {edge.from_id} → {edge.to_id} · {routeStatuses[edge.route_status]}</p>}
  </>
}

export function FrozenView({ state }: { state: ReleaseState }) {
  const { release_view: release, permission } = state
  // The frozen document shares the editable topology fields, with frozen mappings.
  const draft: Draft = { ...release, document_type: 'draft' }
  return <section className="modal-fields" aria-label="冻结发布详情">
    <p><strong>{release.name}</strong> · {release.model_id} · 修订 {release.revision} · {release.published_at}</p>
    <p className="break-text">冻结设备摘要 <code>{release.device_sha256}</code></p>
    <ScopeView scope={release.scope} />
    <PreviewGraph draft={draft} permission={permission} />
    <PermissionView permission={permission} />
    <ChecklistView checklist={release.checklist} />
    <details><summary>冻结设备映射 {release.mappings.length}</summary>
      {release.mappings.map(mapping => <div className="difference-row" key={mapping.mapping_id}>
        <strong>{mapping.mapping_id}</strong> · {mapping.node_id} · {mapping.process_area}
        <p>{mapping.resolved_keys.map(keyText).join('、') || '无冻结键'}</p>
      </div>)}
    </details>
    <details><summary>显式排除设备 {release.excluded_keys.length}</summary>
      {release.excluded_keys.map(row => <p key={keyId(row)}><code>{keyText(row)}</code> · {row.reason}</p>)}
    </details>
    <details><summary>对象证据与核对状态</summary>
      {([
        ...release.nodes.map(row => ({ ...row, id: row.node_id, label: '节点' })),
        ...release.edges.map(row => ({ ...row, id: row.edge_id, label: '连线' })),
        ...release.mappings.map(row => ({ ...row, id: row.mapping_id, label: '映射' })),
      ]).map(row => <div className="difference-row" key={JSON.stringify([row.label, row.id])}>
        <strong>{row.label} {row.id}</strong> · {row.review_status === 'confirmed' ? '已核' : '待核'}
        <p>责任人 {row.owner || '待核'} · 生效日 {row.effective_from || '待核'} · 工况 {row.context || '待核'}</p>
        {row.evidence.map((evidence, index) => <p key={index}>{evidence.source} · {evidence.version_or_date} · {evidence.locator}</p>)}
      </div>)}
    </details>
  </section>
}
