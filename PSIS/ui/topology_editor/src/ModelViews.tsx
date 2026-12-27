import type { Issue, IssueV2, ObjectKey, PermitView, StorageExitStatus } from './contracts.generated'
import type { LocationKey, ModelDocument } from './objectKey'
import { isObjectKey, objectKeyId } from './objectKey'
import { rowsV2 } from './model'

export type Diagnostic = Issue | IssueV2
export const purposeLabels = { production: '加工', storage: '暂存', transit: '通过' } as const
export const permitLabels = { permitted: '通用', ...purposeLabels } as const
export const resultLabels = { excluded: '排除', blocked: '禁止', review_required: '待核', passed: '校验通过' } as const
export const routeLabels = { unknown: '待核', conditional: '条件', blocked: '禁止', allowed: '允许', purpose_restricted: '按用途许可' } as const
export const locationLabels: Record<LocationKey['type'], string> = {
  node: '节点', mapping: '映射', edge: '连线', purpose_permission: '按用途许可', capability: '能力',
  production_section: '生产区间', baseline_role: '基准角色', production_relation: '生产关系',
  pvc_oven_mode: '烘房基准配置', rule_applicability: '规则适用性', rule: '规则', catalog: '清单',
  resource: '共享资源', model: '模型', group: '分组', proxy: '汇总连线', process_section: '工段',
}

export function keyLabel(key: LocationKey) {
  return [locationLabels[key.type], key.type === 'proxy' ? `${key.source} → ${key.target}` : key.id, 'purpose' in key ? purposeLabels[key.purpose] : '',
    'version' in key ? `版本 ${key.version}` : ''].filter(Boolean).join(' · ')
}

export function issueLocation(model: ModelDocument, issue: Diagnostic): LocationKey {
  if ('related_objects' in issue) {
    const primary = issue.related_objects.filter(key => key.type === issue.object_type && key.id === issue.object_id &&
      (!('purpose' in key) || !issue.purpose || key.purpose === issue.purpose) &&
      (!('version' in key) || issue.version === null || key.version === issue.version))
    if (primary.length === 1) return primary[0]
    const hinted = issue.object_type === 'purpose_permission' && issue.purpose && issue.object_id ?
      { type: 'purpose_permission', id: issue.object_id, purpose: issue.purpose } : issue.version !== null && issue.object_id ?
        { type: issue.object_type, id: issue.object_id, version: issue.version } : null
    if (isObjectKey(hinted)) return hinted
  }
  if (model.schema_version === '2.0' && issue.path) {
    const path = issue.path.replace(/^\/(working_copy|validated_draft|release_view)(?=\/)/, '')
    const direct = rowsV2(model).find(row => path === row.path || path.startsWith(row.path + '/'))
    if (direct) return direct.key
    const section = /^\/process_sections\/(\d+)(?:\/|$)/.exec(path)
    const row = section && model.process_sections[Number(section[1])]
    if (row) return { type: 'process_section', id: row.section_id }
  }
  if ('related_objects' in issue && issue.related_objects.length === 1) return issue.related_objects[0]
  const kind = issue.object_type
  if (issue.object_id && (kind === 'node' || kind === 'mapping' || kind === 'edge' || kind === 'group')) {
    return { type: kind, id: issue.object_id }
  }
  return { type: 'model', id: model.model_id }
}

export function KeyList({ keys, locate }: { keys: readonly ObjectKey[]; locate?: (key: ObjectKey) => void }) {
  return <ul className="key-list">{keys.map((key, index) => <li key={`${objectKeyId(key)}:${index}`}>
    {locate ? <button className="text-button" onClick={() => locate(key)}>{keyLabel(key)}</button> : <code>{keyLabel(key)}</code>}
  </li>)}</ul>
}

export function Witness({ ids, locate }: { ids: string[]; locate?: (key: ObjectKey) => void }) {
  return ids.length > 0 && <div className="witness-path">见证路径 <KeyList keys={ids.map(id => ({ type: 'edge', id }))} locate={locate} /></div>
}

export function StorageExits({ exits, locate }: { exits: StorageExitStatus[]; locate?: (key: ObjectKey) => void }) {
  return <>{exits.map((row, index) => <div className="difference-row" key={index}>
    <strong>{row.storage_exit_status === 'confirmed' ? '出路已核' : '仅盘点可用 · 出路待核'}</strong>
    <KeyList keys={row.entry_key ? [row.owner_key, row.entry_key] : [row.owner_key]} locate={locate} />
    <Witness ids={row.witness_edge_ids} locate={locate} />
    {row.reasons.map((reason, i) => <div key={i}>{reason.message}<Witness ids={reason.witness_edge_ids} locate={locate} /></div>)}
  </div>)}</>
}

export function PermitDetails({ permits, failed, edge, owners, locate }: {
  permits: PermitView[] | null; failed?: boolean; edge?: string; owners?: ObjectKey[]; locate?: (key: ObjectKey) => void
}) {
  if (!permits) return <p className="muted">待校验／不可核验</p>
  return <>
    {failed && <p role="status">本次范围未通过</p>}
    {permits.map(view => {
      const decisions = view.decisions.filter(row => !edge || (row.key.id === edge &&
        (row.key.type === 'edge' || row.key.type === 'purpose_permission')))
      const exits = view.storage_exits.filter(row => edge ? row.entry_key?.id === edge :
        !owners || owners.some(owner => objectKeyId(owner) === objectKeyId(row.owner_key)))
      if (owners && view.view !== 'storage') return null
      return <details key={view.view} open={!!edge || !!owners}>
        <summary>{permitLabels[view.view]} · {view.node_ids.length} 节点 · {view.edge_ids.length} 条连线</summary>
        {edge && <p>{view.edge_ids.includes(edge) ? '已列入许可' : failed ? '本次范围未通过' : '未列入许可'}</p>}
        {!edge && !owners && <KeyList keys={view.edge_ids.map(id => ({ type: 'edge', id }))} locate={locate} />}
        {!owners && decisions.map(row => <div className="difference-row" key={objectKeyId(row.key)}>
          <strong>{keyLabel(row.key)} · {failed && row.result === 'passed' ? '局部校验通过（见证）' : resultLabels[row.result]}</strong>
          {row.reasons.map((issue, i) => <div key={i}><code>{issue.code}</code> {issue.message}
            <Witness ids={issue.witness_edge_ids} locate={locate} /></div>)}
        </div>)}
        <StorageExits exits={exits} locate={locate} />
      </details>
    })}
  </>
}

export function navigable(key: LocationKey): key is ObjectKey {
  return isObjectKey(key)
}
