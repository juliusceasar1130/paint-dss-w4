import { useState } from 'react'
import { ReactFlowProvider } from '@xyflow/react'
import { positions } from './graph'
import { Canvas, edgePermitSummary } from './Canvas'
import type { ViewMode } from './Canvas'
import type { Comparison, Permission } from './api'
import type { Checklist, ChecklistV2, DeviceChange, ObjectKey, PermitView, ReleaseState, Scope, ScopeV2 } from './contracts.generated'
import { ancestors, keyId, keyText, rowsV2 } from './model'
import type { DeviceKey, ModelDocument } from './model'
import type { LocationKey } from './objectKey'
import { locationKeyId, objectKeyId } from './objectKey'
import { frozenView } from './session'
import { issueLocation, KeyList, keyLabel, locationLabels, PermitDetails, permitLabels, Witness } from './ModelViews'
import type { Diagnostic } from './ModelViews'
import { scopeFieldsV2, scopeKeysV2 } from './scopeSelection'

export function saveFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function IssueRow({ issue, jump, locate }: { issue: Diagnostic; jump?: (issue: Diagnostic) => void; locate?: (key: ObjectKey) => void }) {
  const paths = [...new Set([issue.path, ...(issue.source_paths ?? [])].filter(Boolean))]
  const config = paths.some(path => path.startsWith('/config/'))
  const details = <>
    <span className={`issue-level ${issue.severity}`}>{({ error: '错误', review: '待核', warning: '提示' })[issue.severity]}</span>
    <code>{issue.code}</code><span>{issue.message}{issue.object_id ? ` · ${issue.object_id}` : ''}</span>
    {!!issue.keys?.length && <code>{issue.keys.map(keyText).join('、')}</code>}
    <small>{issue.suggestion}</small>
    {!!paths.length && <span className="issue-path">{config ? '按设备 JSON 路径核对 ' : ''}<code>{paths.join(' · ')}</code></span>}
  </>
  return <div>
    {jump ? <button className="issue-row" onClick={() => jump(issue)}>{details}</button> : <div className="issue-row">{details}</div>}
    {'related_objects' in issue && <>
      <KeyList keys={issue.related_objects} locate={locate} />
      <Witness ids={issue.witness_edge_ids} locate={locate} />
    </>}
  </div>
}

type DeviceJump = (key: DeviceKey) => void
const kinds: Record<string, string> = { added: '新增键', removed: '删除键', source_labels: '源标签变化', display: '展示号变化' }
export const deviceRows = (rows: Record<string, string>) =>
  Object.entries(rows).map(([area, number]) => `${area} · 展示号 ${number || '空'}`).join('、') || '无'

export function Comparisons({ comparison, jumpObject, jumpDevice, jumpExistingDevice }: {
  comparison: Comparison
  jumpObject?: (ref: LocationKey) => void
  jumpDevice?: (change: DeviceChange, digest: string) => void
  jumpExistingDevice?: DeviceJump
}) {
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
    {!!comparison.affected_keys?.length && <KeyList keys={comparison.affected_keys} locate={jumpObject} />}
    {comparison.object_changes.map((row, index) => <div className="difference-row"
      key={row.key ? objectKeyId(row.key) + ':' + index : index}>
      {row.key && jumpObject && row.after !== null ? <button className="text-button" onClick={() => jumpObject(row.key!)}>
        {keyLabel(row.key)}</button> : <strong>{row.object_type} {row.object_id}</strong>}
      <details><summary>变更前后记录</summary>
        <pre>变更前 {JSON.stringify(row.before, null, 2)}</pre>
        <pre>变更后 {JSON.stringify(row.after, null, 2)}</pre>
      </details>
    </div>)}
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

export const purposeName = (scope: Scope | ScopeV2) => scope.purpose === 'candidate' ? '候选发布' : '确认范围发布'

export function ScopeView({ scope, locate }: { scope: Scope | ScopeV2; locate?: (ref: LocationKey) => void }) {
  const keys = 'purpose_keys' in scope ? scopeKeysV2(scope) : (['node', 'edge', 'mapping'] as const).flatMap(type => {
    const ids = type === 'node' ? scope.node_ids : type === 'edge' ? scope.edge_ids : scope.mapping_ids
    return ids.map(id => ({ type, id }))
  })
  const groups = 'purpose_keys' in scope ? Object.keys(scopeFieldsV2) : ['node', 'edge', 'mapping']
  return <div className="version-scope">
    <strong>{purposeName(scope)}</strong> · 基准工况 <code>{scope.context}</code> · 基准日期 {scope.as_of}
    {groups.map(type => {
      const members = keys.filter(key => key.type === type)
      return <details key={type}><summary>{locationLabels[type as ObjectKey['type']]} {members.length}</summary>
        <KeyList keys={members} locate={locate} /></details>
    })}
  </div>
}

export function ChecklistView({ checklist, jump, locate, jumpDevice }: {
  checklist: Checklist | ChecklistV2
  jump?: (issue: Diagnostic) => void
  locate?: (ref: LocationKey) => void
  jumpDevice?: DeviceJump
}) {
  return <div className="version-checklist">
    <h3>核对清单</h3>
    {checklist.issues.map((issue, index) => <IssueRow key={index} issue={issue} jump={jump} locate={locate} />)}
    <details><summary>范围外对象 {checklist.excluded.length}</summary>
      {checklist.excluded.map((row, index) => {
        const ref = 'key' in row ? row.key : { type: row.object_type, id: row.object_id } as const
        return <p key={index}>{locate ? <button className="text-button" onClick={() => locate(ref)}>{keyLabel(ref)}</button> :
          <code>{keyLabel(ref)}</code>} · {row.reason}</p>
      })}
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

export function PreviewGraph({ draft: model, permission, permits = null, effectiveKeys = null, checklist, scope, dependencies }: {
  draft: ModelDocument; permission?: Permission; permits?: PermitView[] | null
  effectiveKeys?: ObjectKey[] | null; checklist?: Checklist | ChecklistV2
  scope?: Scope | ScopeV2; dependencies?: ObjectKey[]
}) {
  const [viewMode, setViewMode] = useState<ViewMode>('physical')
  const [permitView, setPermitView] = useState<PermitView['view']>('permitted')
  const [collapsed, setCollapsed] = useState(new Set<string>())
  const [expanded, setExpanded] = useState(new Set<string>())
  const [localGroup, setLocalGroup] = useState<string | null>(null)
  const [selected, setSelected] = useState<LocationKey>({ type: 'model', id: model.model_id })
  const [fitSignal, setFitSignal] = useState(0)
  const [locateSignal, setLocateSignal] = useState(0)
  const [path, setPath] = useState('')
  const edge = selected.type === 'edge' || selected.type === 'purpose_permission' ?
    model.edges.find(row => row.edge_id === selected.id) : undefined
  const record = model.schema_version === '2.0' ? rowsV2(model).find(row =>
    locationKeyId(row.key) === locationKeyId(selected))?.row : selected.type === 'node' ?
    model.nodes.find(row => row.node_id === selected.id) : selected.type === 'mapping' ?
      model.mappings.find(row => row.mapping_id === selected.id) : edge
  const group = selected.type === 'group' ? model.groups.find(row => row.group_id === selected.id) : undefined

  function locate(ref: LocationKey) {
    setPath('')
    setSelected(ref)
    setViewMode('physical')
    setLocalGroup(null)
    setCollapsed(new Set())
    const map = ref.type === 'mapping' ? model.mappings.find(row => row.mapping_id === ref.id) : undefined
    const link = ref.type === 'edge' || ref.type === 'purpose_permission' ? model.edges.find(row => row.edge_id === ref.id) : undefined
    const entry = model.schema_version === '2.0' ? rowsV2(model).find(row => locationKeyId(row.key) === locationKeyId(ref)) : undefined
    const ids = ref.type === 'node' ? [ref.id] : map ? [map.node_id] : link ? [link.from_id, link.to_id] :
      entry && 'node_id' in entry.row ? [entry.row.node_id] : []
    setExpanded(new Set([...ids.flatMap(id => ancestors(model.groups, model.nodes.find(row => row.node_id === id)?.group_id ?? null)),
      ...(ref.type === 'group' ? ancestors(model.groups, ref.id) : [])]))
    setLocateSignal(previous => previous + 1)
  }

  return <>
    {scope && <ScopeView scope={scope} locate={locate} />}
    {dependencies && <details><summary>冻结依赖 {dependencies.length}</summary><KeyList keys={dependencies} locate={locate} /></details>}
    <div className="preview-toolbar">
      <strong>物理图 {model.nodes.length} 节点 · {model.edges.length} 条连线</strong>
      <div className="view-switch">
        <button aria-pressed={viewMode === 'physical'} onClick={() => setViewMode('physical')}>物理图</button>
        {(permission || model.schema_version === '2.0') &&
          <button aria-pressed={viewMode === 'permission'} onClick={() => setViewMode('permission')}>基准许可图</button>}
      </div>
      {model.schema_version === '2.0' && viewMode === 'permission' && <PermitPicker value={permitView} change={setPermitView} />}
      <button className="small-button" onClick={() => setFitSignal(number => number + 1)}>适应预览</button>
    </div>
    {viewMode === 'permission' && model.schema_version === '2.0' && <p role="status">
      {!permits ? '待校验／不可核验' : permission?.state === 'invalid' ? '本次范围未通过' : ''}
    </p>}
    <div className="preview-graph">
      <ReactFlowProvider>
        <Canvas draft={model} editable={false} preview viewMode={viewMode} validation={null} selected={selected}
          select={setSelected} localGroup={localGroup} expanded={expanded} collapsed={collapsed} toggleGroup={id => {
            const stored = positions(model).groups.get(id)?.collapsed
            if ((stored || collapsed.has(id)) && !expanded.has(id)) {
              setExpanded(new Set([...expanded, id]))
              setCollapsed(new Set([...collapsed].filter(item => item !== id)))
            } else {
              setExpanded(new Set([...expanded].filter(item => item !== id)))
              setCollapsed(new Set([...collapsed, id]))
            }
          }} fitSignal={fitSignal} locateSignal={locateSignal} movingBackground={false}
          frozenPermission={permission} permits={permits} permitView={permitView} effectiveKeys={effectiveKeys} />
      </ReactFlowProvider>
    </div>
    <section className="difference-row" aria-label="只读属性">
      <strong>{keyLabel(selected)}</strong>
      {path && <p>字段 <code>{path}</code></p>}
      {record && <pre>{JSON.stringify(record, null, 2)}</pre>}
      {group && <button onClick={() => setLocalGroup(localGroup === group.group_id ? null : group.group_id)}>
        {localGroup ? '退出局部查看' : '局部查看分组'}</button>}
      {edge && <p>{edge.from_id} → {edge.to_id} · {edgePermitSummary(edge.edge_id, edge.kind, model, selected.type === 'purpose_permission' ? selected.purpose : permitView, permits, permission).summary}</p>}
      {edge && model.schema_version === '2.0' &&
        <PermitDetails permits={permits} failed={permission?.state === 'invalid'} edge={edge.edge_id} locate={locate} />}
    </section>
    {checklist && <ChecklistView checklist={checklist} locate={locate} jump={issue => {
      locate(issueLocation(model, issue))
      setPath(issue.path)
    }} />}
  </>
}

export function PermitPicker({ value, change }: { value: PermitView['view']; change: (view: PermitView['view']) => void }) {
  return <div className="view-switch" aria-label="许可用途">
    {(Object.keys(permitLabels) as PermitView['view'][]).map(view =>
      <button key={view} aria-pressed={view === value} onClick={() => change(view)}>{permitLabels[view]}</button>)}
  </div>
}

export function FrozenView({ state }: { state: ReleaseState }) {
  const { document: release, permission, permits, effectiveReviewKeys } = frozenView(state)
  return <section className="modal-fields" aria-label="冻结发布详情">
    <p><strong>{release.name}</strong> · {release.model_id} · 格式 {release.schema_version} · 修订 {release.revision} · 只读 · {release.published_at}</p>
    <p className="break-text">冻结设备摘要 <code>{release.device_sha256}</code></p>
    <PreviewGraph draft={release} permission={permission} permits={permits} effectiveKeys={effectiveReviewKeys}
      checklist={release.checklist} scope={release.scope} dependencies={release.schema_version === '2.0' ? release.freeze.dependency_keys : undefined} />
    {release.schema_version === '2.0' ? <>
      <PermitDetails permits={permits} failed={permission.state === 'invalid'} />
      <details><summary>冻结元数据</summary>
        <p>校验版本 {release.freeze.validation_version}</p><p className="break-text">冻结内容摘要 <code>{release.freeze.content_sha256}</code></p>
        <p>下载字节摘要对应原始 JSON 字节。冻结内容摘要对应校验定义的内容投影。</p>
      </details>
      <BoundaryView model={release} />
    </> : <PermissionView permission={permission} />}
    <details><summary>冻结设备映射 {release.mappings.length}</summary>
      {release.mappings.map(mapping => <div className="difference-row" key={mapping.mapping_id}>
        <strong>{mapping.mapping_id}</strong> · {mapping.node_id} · {mapping.process_area}
        {mapping.resolved_keys.map(key => {
          const device = release.device_index.find(row => keyId(row) === keyId(key))
          return <p key={keyId(key)}>{keyText(key)}{device ? ` · ${device.process_area} · ${device.rb_index}` : ''}</p>
        })}
      </div>)}
    </details>
    <details><summary>显式排除设备 {release.excluded_keys.length}</summary>
      {release.excluded_keys.map(row => <p key={keyId(row)}><code>{keyText(row)}</code> · {row.reason}</p>)}
    </details>
    <details><summary>对象证据与核对状态</summary>
      {(release.schema_version === '2.0' ? rowsV2(release).map(({ key, row }) => ({ label: keyLabel(key), row })) : [
        ...release.nodes.map(row => ({ label: `节点 · ${row.node_id}`, row })),
        ...release.edges.map(row => ({ label: `连线 · ${row.edge_id}`, row })),
        ...release.mappings.map(row => ({ label: `映射 · ${row.mapping_id}`, row })),
      ]).map(({ row, label }) => <details className="difference-row" key={label}>
        <summary>{label} · {row.review_status === 'confirmed' ? '已核' : '待核'}</summary>
        <p>责任人 {row.owner || '待核'} · 生效日 {row.effective_from || '待核'} · 对象适用工况 {row.context || '待核'}</p>
        <pre>{JSON.stringify(row, null, 2)}</pre>
      </details>)}
    </details>
  </section>
}

export function BoundaryView({ model }: { model: Extract<ModelDocument, { schema_version: '2.0' }> }) {
  const boundary = model.baseline_boundary
  return <>
    <details><summary>基准边界 · {boundary.verification === 'review_required' ? '基准待核 · ' : ''}
      {boundary.source_revision === null ? '无已证明来源修订' : `来源修订 ${boundary.source_revision}`}</summary>
      <pre>{JSON.stringify(boundary, null, 2)}</pre></details>
    <details><summary>迁移记录</summary><pre>{JSON.stringify(model.migration, null, 2)}</pre></details>
  </>
}
