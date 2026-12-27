import { useState } from 'react'
import type { DraftV2, ObjectKey, ScopeV2 } from './contracts.generated'
import { Choice } from './Fields'
import { ancestors } from './model'
import { KeyList, keyLabel, locationLabels, PermitDetails } from './ModelViews'
import { objectKeyId } from './objectKey'
import { clearScopeV2, expandScopeDependencies, publicationObjectsV2, removeScopeKeysV2,
  scopeFieldsV2, scopeKeysV2, scopeProblemsV2, selectScopeV2 } from './scopeSelection'
import { useSession } from './session'
import { IssueRow } from './VersionViews'
import './publicationScope.css'

const problemLabels = {
  candidate_has_scope: '候选发布须清空范围', no_nodes: '确认范围至少需要一个节点',
  missing: '引用不存在', inactive: '历史用途记录', binding: '设备绑定待核',
  unverified: '待校验', review_required: '未有效确认', out_of_scope: '依赖未入选',
}

export function PublicationScope({ draft, disabled, apply, cancel, locate, review }: {
  draft: DraftV2; disabled: boolean; apply: (scope: ScopeV2) => void; cancel: () => void
  locate: (key: ObjectKey) => void; review: (key: ObjectKey) => void
}) {
  const session = useSession()
  const [scope, setScope] = useState(draft.scope)
  const [group, setGroup] = useState('')
  const [running, setRunning] = useState(false)
  const signature = JSON.stringify(scope)
  const preview = session.scopePreview?.signature === signature ? session.scopePreview.result : null
  const rows = publicationObjectsV2(draft)
  const visible = rows.filter(({ row }) => {
    if (!group) return true
    const edge = 'edge_id' in row ? draft.edges.find(item => item.edge_id === row.edge_id) : undefined
    const ids = 'node_id' in row ? [row.node_id] : edge ? [edge.from_id, edge.to_id] : []
    return ids.some(id => ancestors(draft.groups, draft.nodes.find(node => node.node_id === id)?.group_id ?? null).includes(group))
  })
  const selected = new Set(scopeKeysV2(scope).map(objectKeyId))
  const effective = session.validation?.effective_review_keys ?? null
  const effectiveIds = new Set(effective?.map(objectKeyId) ?? [])
  const problems = scopeProblemsV2(scope, rows, effective)
  const locked = disabled || running
  function change(next: ScopeV2) {
    session.cancelPreview('scope')
    setScope(next)
  }
  return <div className="publication-scope modal-fields">
    <Choice label="发布用途" value={scope.purpose} options={{ candidate: '候选发布', confirmed: '确认范围发布' }}
      disabled={locked} commit={purpose => {
        if (purpose === 'candidate') change(clearScopeV2({ ...scope, purpose }))
        if (purpose === 'confirmed') change({ ...scope, purpose })
      }} />
    {scope.purpose === 'candidate' && selected.size > 0 && <button disabled={locked}
      onClick={() => change(clearScopeV2(scope))}>清空全部范围</button>}
    <Choice label="按分组浏览" value={group} empty="全部分组及模型级对象"
      options={draft.groups.map(row => ({ value: row.group_id, label: row.name }))} commit={setGroup} />
    {Object.keys(scopeFieldsV2).map(type => {
      const items = visible.filter(item => item.key.type === type)
      return <details className="scope-category" key={type}>
        <summary>{locationLabels[type as ObjectKey['type']]} · {items.filter(item => selected.has(objectKeyId(item.key))).length} / {items.length}</summary>
        {items.map(({ key, row, dependencies, selectable }) => {
          const id = objectKeyId(key)
          const included = selected.has(id)
          const expanded = expandScopeDependencies(rows, [key])
          const missing = expanded.dependencies.filter(key => !selected.has(objectKeyId(key)))
          const eligible = !effective || effectiveIds.has(id)
          return <div key={id} className="scope-v2-row">
            <label><input type="checkbox" checked={included} disabled={locked || (!included && (scope.purpose === 'candidate' || !selectable || !eligible))}
              onChange={event => change(event.target.checked ? selectScopeV2(scope, [...scopeKeysV2(scope), key]) : removeScopeKeysV2(scope, [key]))} />
              {keyLabel(key)}{'name' in row ? ` · ${row.name}` : ''}
              <small> · {!selectable ? '历史用途记录' : effective ? eligible ? '已核' : '待核' : '待校验'}</small>
            </label>
            <button className="text-button" onClick={() => locate(key)}>定位</button>
            {!eligible && <button className="text-button" onClick={() => review(key)}>核对</button>}
            {dependencies.length > 0 && <details><summary>依赖 {dependencies.length}</summary>
              <KeyList keys={expanded.dependencies} locate={locate} />
              {expanded.missing.length > 0 && <div>失效引用<KeyList keys={expanded.missing} /></div>}
              <button disabled={locked || scope.purpose === 'candidate' || !missing.length || expanded.missing.length > 0 ||
                missing.some(dep => !rows.find(item => objectKeyId(item.key) === objectKeyId(dep))?.selectable ||
                  (effective !== null && !effectiveIds.has(objectKeyId(dep))))}
                onClick={() => change(selectScopeV2(scope, [...scopeKeysV2(scope), ...missing]))}>显式选入所缺依赖</button>
            </details>}
          </div>
        })}
      </details>
    })}
    {problems.map((problem, i) => <p className="muted" key={i}>
      {problem.key && `${keyLabel(problem.key)} · `}{problemLabels[problem.reason]}{problem.dependency && ` · ${keyLabel(problem.dependency)}`}
    </p>)}
    {preview && <>
      {preview.checklist.issues.map((issue, i) => <IssueRow key={i} issue={issue} locate={locate} />)}
      <PermitDetails permits={preview.permits} failed={scope.purpose === 'confirmed' && preview.permission.state === 'invalid'} locate={locate} />
    </>}
    {session.workflowError && <p role="alert">{session.workflowError.message}</p>}
    <div className="modal-actions">
      <button disabled={running} onClick={() => { session.cancelPreview('scope'); cancel() }}>取消范围选择</button>
      <button disabled={locked} onClick={async () => {
        setRunning(true)
        try { await session.previewEdit('scope', { working_copy: { ...draft, scope } }, signature) } finally { setRunning(false) }
      }}>预览范围</button>
      <button className="primary-button" disabled={locked || !preview?.can_save || !preview.validated_draft ||
        problems.some(problem => problem.reason !== 'unverified') ||
        (scope.purpose === 'confirmed' && preview.permission.state === 'invalid')}
        onClick={() => apply(scope)}>应用范围到草稿</button>
    </div>
  </div>
}
