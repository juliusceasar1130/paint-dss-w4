import { useState } from 'react'
import { api } from './api'
import type { Catalog, CatalogPreviewRequest, CatalogPreviewResponse, DraftV2 } from './contracts.generated'
import { useEditImpact } from './EditImpact'
import { IssueRow } from './VersionViews'
import { canEdit, useSession } from './session'
import { same } from './model'

const kinds = ['body_type', 'color'] as const
const labels = { body_type: '车型', color: '颜色', carrier_type: '载具' }
const categories = {
  added: '新增', renamed: '名称变更', source_missing: '来源缺失', source_restored: '来源恢复',
  converted_to_manual: '转为手工', manual_conflict: '保留手工项', source_changed: '来源证据变化', source_replaced: '替换来源',
}

export async function readCatalogCsv(file: File) {
  if (file.size > 2 * 1024 * 1024) throw new Error('CSV 文件不得超过 2 MiB。')
  try {
    return new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
  } catch {
    throw new Error('CSV 必须使用 UTF-8 编码。')
  }
}

export function CatalogVersion({ catalog }: { catalog: Catalog }) {
  return <div className="batch3-fields">
    <p>{labels[catalog.kind]} v{catalog.version} {catalog.source?.source}</p>
    <ul>{catalog.items.map(item => <li key={item.code}>{item.code} · {item.label}
      {item.source_missing ? ' · 来源缺失' : item.source_kind === 'manual' ? ' · 手工' : ''}</li>)}</ul>
  </div>
}

export function CatalogEditor({ draft, disabled }: { draft: DraftV2; disabled: boolean }) {
  const { propose } = useEditImpact()
  const [source, setSource] = useState<CatalogPreviewRequest['input']['kind']>('pg')
  const [manualKind, setManualKind] = useState<typeof kinds[number]>('body_type')
  const [targets, setTargets] = useState<Record<string, string>>({})
  const [identities, setIdentities] = useState<Record<string, string>>({})
  const [file, setFile] = useState<File>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [preview, setPreview] = useState<{ result: CatalogPreviewResponse; current: () => boolean }>()
  const [code, setCode] = useState('')
  const [label, setLabel] = useState('')
  const [intent, setIntent] = useState<'add' | 'rename' | 'convert_to_manual'>('add')
  const [evidence, setEvidence] = useState({ source: '', version_or_date: '', locator: '' })
  const selected = source === 'manual' ? [manualKind] : [...kinds]
  const valid = preview?.current()
  const reset = () => { setPreview(undefined); setError('') }

  async function check() {
    const state = useSession.getState()
    if (!canEdit(state) || state.draft !== draft || !state.digest || state.revision === null) return
    const current = () => {
      const live = useSession.getState()
      return live.token === state.token && live.generation === state.generation &&
        live.draft === draft && live.digest === state.digest && live.revision === state.revision && canEdit(live) && !live.conflict
    }
    reset()
    setBusy(true)
    try {
      const input: CatalogPreviewRequest['input'] = source === 'pg' ? { kind: 'pg' } :
        source === 'csv' && file ? { kind: 'csv', text: await readCatalogCsv(file) } :
        { kind: 'manual', catalog_kind: manualKind, code: code.trim(), label: label.trim(), intent, evidence }
      if (!current()) return
      const choices: CatalogPreviewRequest['targets'] = {}
      for (const kind of selected) {
        const id = targets[kind]
        if (!id && source === 'csv') continue
        if (!id || (id === '+new' && !identities[kind]?.trim())) throw new Error('请选择清单或填写新清单 ID。')
        choices[kind] = id === '+new' ? { mode: 'new', catalog_id: identities[kind].trim() } :
          { mode: 'existing', catalog_id: id }
      }
      const result = await api.previewCatalogs({
        edit: { model_id: draft.model_id, expected_revision: state.revision, expected_device_sha256: state.digest, working_copy: draft },
        targets: choices, input,
      })
      if (current() && result.candidate.model_id === draft.model_id && result.candidate.revision === state.revision &&
          result.candidate.device_sha256 === draft.device_sha256) setPreview({ result, current })
    } catch (err) {
      if (current()) setError(err instanceof Error ? err.message : '清单预览失败。')
    } finally {
      setBusy(false)
    }
  }

  return <div className="batch3-fields">
    <fieldset disabled={disabled || busy} onChange={reset}>
      <label>清单来源<select value={source} onChange={e => setSource(e.target.value as typeof source)}>
        <option value="pg">从数据库更新</option><option value="csv">导入 CSV</option><option value="manual">手工补充</option>
      </select></label>
      {source === 'csv' && <label>清单 CSV<input type="file" accept=".csv,text/csv" onChange={e => setFile(e.target.files?.[0])} /></label>}
      {source === 'manual' && <>
        <label>手工清单种类<select value={manualKind} onChange={e => setManualKind(e.target.value as typeof manualKind)}>
          {kinds.map(kind => <option key={kind} value={kind}>{labels[kind]}</option>)}</select></label>
        <label>手工操作<select value={intent} onChange={e => setIntent(e.target.value as typeof intent)}>
          <option value="add">补充</option><option value="rename">改名</option><option value="convert_to_manual">缺失项转手工</option>
        </select></label>
        <label>代码<input value={code} onChange={e => setCode(e.target.value)} /></label>
        <label>显示名<input value={label} onChange={e => setLabel(e.target.value)} /></label>
        {(['source', 'version_or_date', 'locator'] as const).map(field => <label key={field}>
          {{ source: '证据来源', version_or_date: '证据版本或日期', locator: '证据定位' }[field]}
          <input value={evidence[field]} onChange={e => setEvidence({ ...evidence, [field]: e.target.value })} />
        </label>)}
      </>}
      {selected.map(kind => <div key={kind}>
        <label>{labels[kind]}清单<select value={targets[kind] ?? ''}
          onChange={e => setTargets({ ...targets, [kind]: e.target.value })}>
          <option value="">{source === 'csv' ? '不导入' : '请选择'}</option>
          <option value="+new">新建清单</option>
          {[...new Set(draft.catalogs.filter(row => row.kind === kind).map(row => row.catalog_id))]
            .map(id => <option key={id}>{id}</option>)}
        </select></label>
        {targets[kind] === '+new' && <label>新{labels[kind]}清单 ID<input value={identities[kind] ?? ''}
          onChange={e => setIdentities({ ...identities, [kind]: e.target.value })} /></label>}
      </div>)}
      <button disabled={source === 'csv' && !file} onClick={() => void check()}>预览清单更新</button>
    </fieldset>
    {busy && <p role="status">正在读取清单候选…</p>}
    {error && <p role="alert">{error}</p>}
    {preview && !valid && <p role="status">清单预览已失效，请重新比较。</p>}
    {preview && valid && <>
      {preview.result.collected_at && <p>采集时间 {preview.result.collected_at}</p>}
      <ul>{preview.result.changes.map((change, i) => <li key={i}>{labels[change.kind]} {change.code} · {categories[change.category]}
        {' · '}{change.catalog_key.id} v{change.catalog_key.version}
        {change.before && 'label' in change.before && <> · {change.before.label}</>}
        {change.after && 'label' in change.after && <> → {change.after.label}</>}
      </li>)}</ul>
      {preview.result.validation.checklist.issues.map((issue, i) => <IssueRow key={i} issue={issue} />)}
      {same(draft.catalogs, preview.result.candidate.catalogs) ? <p role="status">清单没有变化。</p> :
        <button disabled={disabled || !preview.result.validation.can_save} onClick={() => {
          if (preview.current()) propose('更新清单', model => {
            model.catalogs = structuredClone(preview.result.candidate.catalogs)
          }, reset, true)
        }}>查看清单更新影响</button>}
      <button onClick={reset}>取消清单预览</button>
    </>}
  </div>
}
