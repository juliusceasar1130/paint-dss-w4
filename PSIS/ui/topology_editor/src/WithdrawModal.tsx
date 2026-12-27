import { useState } from 'react'
import { Modal } from 'antd'
import type { ObjectKey } from './contracts.generated'
import { KeyList, keyLabel, permitLabels, resultLabels, StorageExits } from './ModelViews'
import { objectKeyId } from './objectKey'
import type { withdrawalPlanV2 } from './reviewPlan'
import { canEdit, useSession } from './session'
import { IssueRow } from './VersionViews'

function Impact({ title, impact, locate }: {
  title: string; impact: NonNullable<NonNullable<ReturnType<typeof withdrawalPlanV2>>['existing']>
  locate?: (key: ObjectKey) => void
}) {
  return <section className="withdraw-impact"><h3>{title}</h3>
    <strong>将退回待核</strong><KeyList keys={impact.demoted} locate={locate} />
    <strong>仅移出确认范围</strong><KeyList keys={impact.removed} locate={locate} />
    <strong>删除对象</strong><KeyList keys={impact.deleted} locate={locate} />
    <strong>全部范围收缩</strong><KeyList keys={impact.scopeRemoved} locate={locate} />
    {impact.issues.map((issue, index) => <IssueRow key={index} issue={issue} locate={locate} />)}
    {impact.permits.map(change => <details key={change.view}>
      <summary>{permitLabels[change.view]} · 节点 +{change.nodes.added.length}/−{change.nodes.removed.length} · 连线 +{change.edges.added.length}/−{change.edges.removed.length}</summary>
      <p>加入节点</p><KeyList keys={change.nodes.added.map(id => ({ type: 'node', id }))} locate={locate} />
      <p>移出节点</p><KeyList keys={change.nodes.removed.map(id => ({ type: 'node', id }))} locate={locate} />
      <p>加入连线</p><KeyList keys={change.edges.added.map(id => ({ type: 'edge', id }))} locate={locate} />
      <p>移出连线</p><KeyList keys={change.edges.removed.map(id => ({ type: 'edge', id }))} locate={locate} />
      {change.decisions.map(({ before, after }, i) => <div key={i}>
        {keyLabel((after ?? before)!.key)} · {before ? resultLabels[before.result] : '无'} → {after ? resultLabels[after.result] : '无'}
        {before?.reasons.map((issue, j) => <div key={j}><small>变更前</small><IssueRow issue={issue} locate={locate} /></div>)}
        {after?.reasons.map((issue, j) => <div key={j}><small>变更后</small><IssueRow issue={issue} locate={locate} /></div>)}
      </div>)}
      {change.exits.map(({ before, after }, i) => <div className="difference-row" key={i}>
        {before && <><strong>变更前</strong><StorageExits exits={[before]} locate={locate} /></>}
        {after && <><strong>变更后</strong><StorageExits exits={[after]} locate={locate} /></>}
      </div>)}
    </details>)}
  </section>
}

export function WithdrawModal({ target, close, locate }: { target: ObjectKey; close: () => void; locate: (key: ObjectKey) => void }) {
  const session = useSession()
  const signature = `withdraw:${objectKeyId(target)}`
  const [running, setRunning] = useState(false)
  const offer = session.withdrawalOffer?.preview.signature === signature ? session.withdrawalOffer.plan : null
  const blocked = running || !canEdit(session) || session.needsReconcile || !!session.conflict
  function dismiss() {
    if (!running) { session.cancelPreview('panel'); close() }
  }
  const jump = running ? undefined : (key: ObjectKey) => { dismiss(); locate(key) }
  return <Modal open title={`撤回确认 · ${keyLabel(target)}`} width={720} onCancel={dismiss} footer={null} maskClosable={false} closable={!running}>
    <div className="withdraw-modal modal-fields">
      <p>{keyLabel(target)} · 撤回并保存</p>
      {offer?.existing && <Impact title="已有未存修改的保存影响" impact={offer.existing} locate={jump} />}
      {offer && <Impact title={offer.existing ? '此次撤回的附加影响' : '撤回并保存后的影响'} impact={offer.withdrawal} locate={jump} />}
      {!offer && session.panelPreview?.result.checklist.issues.map((issue, i) => <IssueRow key={i} issue={issue} locate={jump} />)}
      {!offer && session.validation?.review_result?.demoted_keys.some(key => objectKeyId(key) === objectKeyId(target)) &&
        <p role="status">当前编辑已使此对象退核。请查看当前校验并普通保存。</p>}
      {session.notice && <p role="status">{session.notice}</p>}
      <div className="modal-actions">
        <button disabled={running} onClick={dismiss}>取消</button>
        <button disabled={blocked} onClick={async () => {
          setRunning(true)
          try { await session.previewWithdrawal(target, signature) } finally { setRunning(false) }
        }}>预览撤回</button>
        <button className="primary-button" disabled={blocked || !offer} onClick={async () => {
          setRunning(true)
          try {
            if ((await session.applyWithdrawal(target, signature)).ok) close()
          } finally { setRunning(false) }
        }}>撤回并保存</button>
      </div>
    </div>
  </Modal>
}
