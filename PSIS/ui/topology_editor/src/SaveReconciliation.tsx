import { Modal } from 'antd'
import { indexV2, same } from './model'
import { KeyList, keyLabel } from './ModelViews'
import { objectKeyId } from './objectKey'
import { useSession } from './session'
import { IssueRow, ScopeView } from './VersionViews'

export function SaveReconciliation({ close, onResolved }: { close: () => void; onResolved: () => void }) {
  const { pendingSave: pending, checkedSave: checked, saved, resumeAfterCheck } = useSession()
  if (!pending || !checked || checked.working_copy.schema_version !== '2.0') return null
  const actual = checked.working_copy
  const baseline = saved?.schema_version === '2.0' ? saved : null
  const local = indexV2(pending.local)
  const remote = indexV2(actual)
  const previous = baseline && indexV2(baseline)
  const requested = [...(pending.body.confirm_keys ?? []), ...(pending.body.withdraw_keys ?? [])]
  const requestedIds = new Set(requested.map(objectKeyId))
  const ids = [...new Set([...(previous?.keys() ?? []), ...local.keys(), ...remote.keys(), ...requestedIds])]
  const changed = ids.filter(id => {
    const before = previous?.get(id)?.row
    const ours = local.get(id)?.row
    const theirs = remote.get(id)?.row
    return requestedIds.has(id) || !same(ours, theirs) || (baseline !== null && (!same(ours, before) || !same(theirs, before)))
  })
  const action = { save: '保存工作稿', confirm: '确认所选对象', withdraw: '撤回所选对象' }[pending.step]
  const sameStored = checked.revision === pending.body.expected_revision && same(actual, baseline) &&
    checked.device_sha256 === pending.body.expected_device_sha256 && !checked.needs_reconcile &&
    !checked.issues.some(issue => issue.code === 'BASELINE_MISSING')
  const baseFields: [string, unknown, unknown][] = [
    ['模型名称', pending.local.name, actual.name],
    ['基准工况', pending.local.scope.context, actual.scope.context],
    ['基准日期', pending.local.scope.as_of, actual.scope.as_of],
    ['工段', pending.local.process_sections, actual.process_sections],
    ['分组实体', pending.local.groups, actual.groups],
    ['喷前启动节点', pending.local.baseline.pre_start_ids, actual.baseline.pre_start_ids],
    ['喷涂节点', pending.local.baseline.spray_ids, actual.baseline.spray_ids],
    ['停喷节点', pending.local.baseline.stopped_spray_ids, actual.baseline.stopped_spray_ids],
    ['整边独立待核', pending.local.baseline.conditional_edge_ids, actual.baseline.conditional_edge_ids],
    ['用途独立待核', pending.local.baseline.conditional_purposes, actual.baseline.conditional_purposes],
    ['底图', pending.local.layout.background, actual.layout.background],
    ['节点布局', pending.local.layout.nodes, actual.layout.nodes],
    ['分组布局', pending.local.layout.groups, actual.layout.groups],
    ['画布视口', pending.local.layout.viewport, actual.layout.viewport],
  ]
  return <Modal title="核对落盘结果" open width={860} onCancel={close} footer={null} className="version-modal">
    <div className="modal-fields">
      <p>本次原意图为{action} · 提交基于修订 {pending.body.expected_revision}</p>
      <p role="status">回执未取得，无法证明现存变化是否由本次请求或其他写者造成。</p>
      <KeyList keys={requested} />
      <p>服务端实际修订 {checked.revision} · {checked.needs_reconcile ? '设备待对账' : '已读回工作稿'}</p>
      <div className="field-grid">
        <div><strong>原意图的范围</strong><ScopeView scope={pending.local.scope} /></div>
        <div><strong>服务端范围</strong><ScopeView scope={actual.scope} /></div>
      </div>
      <h3>设备摘要</h3>
      <dl className="binding-summary">
        <dt>提交时预期摘要</dt><dd><code>{pending.body.expected_device_sha256}</code></dd>
        <dt>提交稿内摘要</dt><dd><code>{pending.local.device_sha256}</code></dd>
        <dt>服务端已存基线摘要</dt><dd><code>{checked.needs_reconcile ?
          checked.comparison?.previous_sha256 ?? '未取得可信已存摘要' : actual.device_sha256}</code></dd>
        {checked.needs_reconcile && <>
          <dt>读回投影摘要</dt><dd><code>{actual.device_sha256}</code></dd>
        </>}
        <dt>服务端现配观察摘要</dt><dd><code>{checked.device_sha256 ?? '未取得'}</code></dd>
      </dl>
      <h3>模型字段逐项对照</h3>
      {baseFields.map(([label, intended, actualValue]) => <details className="difference-row" key={label} open={!same(intended, actualValue)}>
        <summary>{label} · {same(intended, actualValue) ? '一致' : '有差异'}</summary>
        <div className="field-grid">
          <div><strong>提交时拟用值</strong><pre>{JSON.stringify(intended, null, 2)}</pre></div>
          <div><strong>服务端读回值</strong><pre>{JSON.stringify(actualValue, null, 2)}</pre></div>
        </div>
      </details>)}
      <h3>受影响对象的业务值和核对状态</h3>
      {!changed.length && <p>对象业务值及核对状态相同。</p>}
      {changed.map(id => {
        const before = previous?.get(id)
        const ours = local.get(id)
        const theirs = remote.get(id)
        const key = (ours ?? theirs ?? before)?.key ?? requested.find(item => objectKeyId(item) === id)!
        const show = (row: typeof ours) => row ? row.row.review_status === 'confirmed' ? '已核' : '待核' : '无对象'
        return <details className="difference-row" key={id}>
          <summary>{keyLabel(key)} · 本地 {show(ours)} · 服务端 {show(theirs)}</summary>
          <div className="field-grid">
            <div><strong>提交时业务值</strong><pre>{ours ? JSON.stringify(ours.row, null, 2) : '无对象'}</pre></div>
            <div><strong>服务端实际值</strong><pre>{theirs ? JSON.stringify(theirs.row, null, 2) : '无对象'}</pre></div>
          </div>
        </details>
      })}
      {checked.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
      {!sameStored && <p>采用服务端工作稿时会保留提交前的本地副本，供后续核对。</p>}
      <div className="modal-actions">
        <button onClick={close}>稍后核对</button>
        <button className="primary-button" disabled={checked.revision < pending.body.expected_revision} onClick={() => {
          resumeAfterCheck()
          onResolved()
        }}>{sameStored ? '已核对，继续编辑' : '重新打开实际修订'}</button>
      </div>
    </div>
  </Modal>
}
