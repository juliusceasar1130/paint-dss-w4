import { useMemo, useState } from 'react'
import { objectKinds, same } from './model'
import type { Draft, Scope } from './model'
import { publicationKinds, publicationObjects, scopeDependencies, scopeIds, scopeIncludes, scopeProblems } from './scopeSelection'
import type { PublicationObject, PublicationRef } from './scopeSelection'
import './publicationScope.css'

export function PublicationScope({ draft, savedScope, disabled, apply, cancel }: {
  draft: Draft; savedScope: Scope; disabled: boolean; apply: (scope: Scope) => void; cancel: () => void
}) {
  const [selection, setSelection] = useState(draft.scope)
  const [filter, setFilter] = useState('')
  const rows = useMemo(() => publicationObjects(draft), [draft])
  const rowByType = useMemo(() => Object.fromEntries(publicationKinds.map(type => [type,
    new Map(rows.filter(row => row.type === type).map(row => [row.id, row]))])), [rows])
  const { purpose, context, as_of: asOf } = selection
  const confirmed = purpose === 'confirmed'
  const scope: Scope = confirmed ? selection : { ...selection, node_ids: [], mapping_ids: [], edge_ids: [] }
  const visible = filter ? rows.filter(row => row.areas.includes(filter.slice(1))) : rows
  const selected = rows.filter(row => scopeIncludes(scope, row))
  const problems = scopeProblems(scope, rows)
  const added = selected.filter(row => !scopeIncludes(savedScope, row))
  const removed = publicationKinds.flatMap(type => savedScope[scopeIds[type]].filter(id => !scopeIncludes(scope, { type, id }))
    .map(id => rowByType[type].get(id)?.label ?? `${objectKinds[type]} ${id}`))

  function toggle(ref: PublicationRef, checked: boolean) {
    const key = scopeIds[ref.type]
    setSelection(previous => ({ ...previous, [key]: checked ? [...new Set([...previous[key], ref.id])] :
      previous[key].filter(id => id !== ref.id) }))
  }

  function rowLabel(row: PublicationRef) {
    return `${objectKinds[row.type]} ${rowByType[row.type].get(row.id)?.label ?? row.id}`
  }

  function line(row: PublicationObject) {
    const checked = scopeIncludes(scope, row)
    const dependencies = scopeDependencies(scope, row)
    return <div className="publication-scope-row" key={row.id}>
      <label>
        <input type="checkbox" checked={checked} disabled={disabled || (!checked && !!row.reviewProblems.length)}
          onChange={event => toggle(row, event.target.checked)} />
        <span>{row.label}</span>
      </label>
      {!!row.reviewProblems.length && <small>{row.reviewProblems.join('、')}</small>}
      {!!dependencies.length && <small>缺少依赖 {dependencies.map(rowLabel).join('、')}</small>}
      {checked && dependencies.map(ref => {
        const dependency = rowByType[ref.type].get(ref.id)
        if (!dependency) return null
        return <button key={JSON.stringify(ref)} className="text-button" disabled={disabled || !!dependency.reviewProblems.length}
          title={dependency.reviewProblems.join('、') || undefined}
          onClick={() => toggle(ref, true)}>加入{rowLabel(ref)}</button>
      })}
    </div>
  }

  const sections = [
    { label: '节点', items: visible.filter(row => row.type === 'node') },
    { label: '映射', items: visible.filter(row => row.type === 'mapping') },
    { label: '区域内连线', items: visible.filter(row => row.type === 'edge' && !row.crossArea) },
    { label: '跨区连线', items: visible.filter(row => row.crossArea) },
  ]

  return <div className="publication-scope">
    <p>工况 <code>{context}</code> · 基准日期 {asOf}</p>
    <div className="publication-scope-fields">
      <label className="field"><span>发布用途</span><select value={purpose} disabled={disabled}
        onChange={event => setSelection(current => ({ ...current, purpose: event.target.value === 'candidate' ? 'candidate' : 'confirmed' }))}>
        <option value="candidate">候选发布</option><option value="confirmed">确认范围发布</option>
      </select></label>
      {confirmed && <label className="field"><span>工艺区域</span><select value={filter} onChange={event => setFilter(event.target.value)}>
        <option value="">全部区域</option><option value="@">未分区对象</option>
        {draft.groups.map(group => <option key={group.group_id} value={`@${group.group_id}`}>{group.name} · {group.group_id}</option>)}
      </select></label>}
    </div>
    {confirmed && <div className="publication-scope-grid">{sections.map(({ label, items }) =>
      <fieldset className="member-list" key={label}>
        <legend>{label} {items.length}</legend>
        {items.length ? items.map(line) : <span className="muted">本区域暂无对象</span>}
      </fieldset>)}</div>}
    <section aria-label="范围变化" className="publication-scope-changes">
      <strong>拟纳入 {scope.node_ids.length} 节点 · {scope.mapping_ids.length} 映射 · {scope.edge_ids.length} 连线</strong>
      {!!selected.length && <details><summary>拟纳入对象明细</summary>
        {selected.map(row => <div key={JSON.stringify([row.type, row.id])}>{rowLabel(row)}</div>)}
      </details>}
      {scope.purpose !== savedScope.purpose && <p>用途改为{confirmed ? '确认范围发布' : '候选发布'}</p>}
      <p>新增 {added.length} · 移除 {removed.length}</p>
      {!!added.length && <p>新增 {added.map(rowLabel).join('、')}</p>}
      {!!removed.length && <p>移除 {removed.join('、')}</p>}
      {!!problems.length && <ul className="inline-alert" aria-label="范围待处理项">
        {problems.map(problem => <li key={problem}>{problem}</li>)}
      </ul>}
    </section>
    <div className="modal-actions">
      <button className="small-button" onClick={cancel}>返回发布预检</button>
      <button className="primary-button" disabled={disabled || !!problems.length || same(scope, draft.scope)}
        onClick={() => apply(scope)}>应用范围</button>
    </div>
  </div>
}
