import { useState } from 'react'
import { Modal } from 'antd'
import type { UpgradePreviewRequest } from './contracts.generated'
import { positiveIdentity } from './objectKey'
import { keyLabel } from './ModelViews'
import { useSession } from './session'
import { IssueRow } from './VersionViews'

export type UpgradeSource = Pick<UpgradePreviewRequest, 'source_model_id' | 'source_kind' | 'source_revision'>
const categories = { carried: '已转入', review_required: '待核', mismatch: '失配', added: '新增' } as const

export function UpgradeModal({ source, current, close, opened, recover, exportLocal }: {
  source: UpgradeSource; current: UpgradeSource | null; close: () => void
  opened: (id: string) => void; recover: (id: string) => void; exportLocal?: () => void
}) {
  const session = useSession()
  const [kind, setKind] = useState(source.source_kind)
  const [model, setModel] = useState(source.source_model_id)
  const [revision, setRevision] = useState(String(source.source_revision))
  const [target, setTarget] = useState('')
  const [previewing, setPreviewing] = useState(false)
  const [leaveDraft, setLeaveDraft] = useState(false)
  const pending = session.unknownWrite?.kind === 'upgrade' ? session.unknownWrite.body : null
  const busy = session.busy === 'upgrading' || session.busy === 'opening'
  const preview = session.upgradePreview?.result
  const receipt = session.upgradeReceipt
  const input = kind === 'draft' ? current : { source_kind: kind, source_model_id: model, source_revision: Number(revision) }
  function dismiss() {
    if (busy) return
    if (!pending) session.cancelWorkflow()
    close()
  }
  function invalidate() { session.cancelPreview('upgrade') }
  const binding = preview?.binding ?? pending?.binding ?? session.upgradeBinding
  return <Modal title="升级为 2.0" open width={820} onCancel={dismiss} footer={null} closable={!busy} maskClosable={false}>
    <div className="modal-fields">
      {!receipt && <fieldset disabled={busy || !!pending} className="modal-fields">
        <label className="field"><span>升级来源</span><select value={kind} onChange={event => {
          invalidate(); setKind(event.target.value === 'draft' ? 'draft' : 'release')
        }}>
          <option value="draft" disabled={!current}>当前 1.0 草稿修订</option>
          <option value="release">指定 1.0 冻结修订</option>
        </select></label>
        {kind === 'draft' ? <p>{current?.source_model_id} · 修订 {current?.source_revision}</p> : <>
          <label className="field"><span>来源模型 ID</span><input value={model} onChange={event => { invalidate(); setModel(event.target.value) }} /></label>
          <label className="field"><span>来源冻结修订</span><input value={revision} inputMode="numeric"
            onChange={event => { invalidate(); setRevision(event.target.value) }} /></label>
        </>}
        <label className="field"><span>目标模型 ID</span><input value={target} onChange={event => { invalidate(); setTarget(event.target.value) }} /></label>
      </fieldset>}
      {binding && <details open><summary>升级绑定</summary>
        <dl className="binding-summary">
          <dt>来源</dt><dd>{binding.source_model_id} · {binding.source_kind === 'draft' ? '草稿' : '冻结'} · 修订 {binding.source_revision}</dd>
          <dt>目标模型</dt><dd>{binding.target_model_id}</dd>
          <dt>请求 ID</dt><dd>{binding.request_id}</dd>
          <dt>源原字节摘要</dt><dd>{binding.source_sha256}</dd>
          <dt>现配观察摘要</dt><dd>{binding.observed_device_sha256 ?? '现配未观察或不可用'}</dd>
          <dt>底图字节摘要</dt><dd>{binding.background_sha256 ?? '无可用底图'}</dd>
          <dt>差异摘要</dt><dd>{binding.differences_sha256}</dd>
        </dl>
      </details>}
      {preview && Object.entries(categories).map(([category, label]) => {
        const rows = preview.differences.filter(row => row.category === category)
        return <details key={category}><summary>{label} {rows.length}</summary>
          {rows.map((row, i) => <div className="difference-row" key={i}>
            <strong>{row.key ? keyLabel(row.key) : '模型级差异'}</strong><p>{row.reason}</p>
            <p>原路径 <code>{row.source_path ?? '无旧路径'}</code> · 新路径 <code>{row.target_path ?? '无新路径'}</code></p>
            <pre>{row.before ?? '无旧值'} → {row.after ?? '无新值'}</pre>
            {row.evidence.map((evidence, j) => <p key={j}>{evidence.source} · {evidence.version_or_date} · {evidence.locator}</p>)}
          </div>)}
        </details>
      })}
      {[...(preview?.issues ?? []), ...(receipt?.issues ?? []), ...(session.workflowError?.issues ?? [])]
        .map((issue, i) => <IssueRow key={i} issue={issue} />)}
      {session.workflowError && <p role="alert">{session.workflowError.message}</p>}
      {pending && <p role="status">升级结果待核 · 目标 {pending.binding.target_model_id}</p>}
      {receipt && <div role="status">
        <p>目标 {receipt.target_model_id} 首稿已创建 · 修订 {receipt.initial_revision}</p>
        <p className="break-text">首稿字节摘要 <code>{receipt.initial_draft_sha256}</code></p>
        <p>{receipt.current_revision === null ? '现存草稿需恢复核验' : `实际现存修订 ${receipt.current_revision}`}</p>
      </div>}
      {receipt && exportLocal && <div className="inline-alert">
        <p>当前工作稿仍有未保存编辑。</p>
        <button onClick={exportLocal}>下载当前工作稿副本</button>
        <label><input type="checkbox" checked={leaveDraft} onChange={event => setLeaveDraft(event.target.checked)} />
          放弃当前未保存编辑并打开目标</label>
      </div>}
      <div className="modal-actions">
        <button disabled={busy} onClick={dismiss}>关闭</button>
        {pending ? <button className="primary-button" disabled={busy} onClick={() => void session.verifyUpgrade()}>核实升级结果</button> :
          receipt ? receipt.current_revision === null ?
            <button className="primary-button" disabled={busy} onClick={() => recover(receipt.target_model_id)}>查看目标恢复预览</button> :
            <button className="primary-button" disabled={busy || (!!exportLocal && !leaveDraft)} onClick={async () => {
              if (await session.openUpgradeTarget()) opened(receipt.target_model_id)
              else if (useSession.getState().openFailure === receipt.target_model_id) recover(receipt.target_model_id)
            }}>打开目标</button> :
            <>
              <button disabled={busy || previewing || !input?.source_model_id.trim() || !positiveIdentity(input.source_revision) ||
                !target.trim() || target.trim() === input.source_model_id}
                onClick={async () => {
                  if (!input) return
                  setPreviewing(true)
                  try { await session.previewUpgrade({ ...input, target_model_id: target.trim() }) } finally { setPreviewing(false) }
                }}>{previewing ? '正在预览…' : '预览升级'}</button>
              <button className="primary-button" disabled={busy || previewing || !preview?.can_apply}
                onClick={() => void session.applyUpgrade()}>应用升级</button>
            </>}
      </div>
    </div>
  </Modal>
}
