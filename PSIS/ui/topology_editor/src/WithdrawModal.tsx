import { useEffect, useMemo, useRef, useState } from 'react'
import { Modal } from 'antd'
import { api, ApiError } from './api'
import type { Validation } from './api'
import { objectKinds, reviewed } from './model'
import type { Draft } from './model'
import {
  buildWithdrawDraft, computeImpact, pendingReviewSave, reviewKey, reviewObjects, subtractImpact,
} from './reviewPlan'
import type { ImpactSummary, ReviewRef } from './reviewPlan'
import { canEdit, isDirty, useSession } from './session'

function ImpactList({ title, impact, showPermission = true }: {
  title?: string
  impact: ImpactSummary
  showPermission?: boolean
}) {
  return <div className="review-impact-block">
    {title && <h4>{title}</h4>}
    <div className="review-impact-group">
      <strong>将退回待核</strong>
      {impact.willReset.length ? <ul>
        {impact.willReset.map(item => <li key={reviewKey(item.ref)}>
          {objectKinds[item.ref.type]} {item.label} <code>{item.ref.id}</code>
          {item.unselected && <span className="review-tag warn">未选但受影响</span>}
        </li>)}
      </ul> : <span className="muted">无</span>}
    </div>
    <div className="review-impact-group">
      <strong>将移出确认范围</strong>
      {impact.willDropScope.length || impact.scopePurposeDropped ? <>
        {impact.scopePurposeDropped && <p className="muted">确认范围将清空并退为候选草稿。</p>}
        {impact.willDropScope.length > 0 && <ul>
          {impact.willDropScope.map(item => <li key={reviewKey(item.ref)}>
            {objectKinds[item.ref.type]} {item.label} <code>{item.ref.id}</code>
            {item.stillConfirmed && <span className="review-tag">仍为已核</span>}
            {item.unselected && <span className="review-tag warn">未选但受影响</span>}
          </li>)}
        </ul>}
      </> : <span className="muted">无</span>}
    </div>
    {showPermission && <div className="review-impact-group">
      <strong>将失去许可的连线</strong>
      {impact.permissionDelta.status === 'unknown' ? (
        <p className="inline-alert">{impact.permissionDelta.reason}</p>
      ) : impact.permissionDelta.lostEdges.length ? (
        <ul>
          {impact.permissionDelta.lostEdges.map(edge => <li key={edge.id}>
            连线 {edge.label} <code>{edge.id}</code>
          </li>)}
        </ul>
      ) : <span className="muted">无（许可边数：{impact.permissionDelta.beforeCount} → {impact.permissionDelta.afterCount}）</span>}
    </div>}
  </div>
}

export { ImpactList }

export function WithdrawModal({ draft, target, close, onCompleted }: {
  draft: Draft
  target: ReviewRef
  close: () => void
  onCompleted?: () => void
}) {
  const session = useSession()
  const dirty = isDirty(session)
  const [preview, setPreview] = useState<Validation | null>(null)
  const [savedValidation, setSavedValidation] = useState<Validation | null>(null)
  const [currentValidation, setCurrentValidation] = useState<Validation | null>(null)
  const [loading, setLoading] = useState(true)
  const [previewError, setPreviewError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [retryCount, setRetryCount] = useState(0)
  const seqRef = useRef(0)
  const inFlightRef = useRef(false)

  const targetRow = useMemo(
    () => reviewObjects(draft).find(row => row.type === target.type && row.id === target.id) ?? null,
    [draft, target],
  )
  const savedTarget = useMemo(
    () => reviewed(session.saved, target.type, target.id),
    [session.saved, target],
  )
  const pendingUnsaved = useMemo(
    () => pendingReviewSave(session.saved, draft),
    [session.saved, draft],
  )

  const withdrawDraft = useMemo(() => buildWithdrawDraft(draft, target), [draft, target])
  const token = session.token
  const generation = session.generation
  const revision = session.revision
  const digest = session.digest

  useEffect(() => {
    if (!session.saved || revision === null || !digest) {
      setLoading(false)
      setPreviewError('缺少已存修订或设备摘要，无法计算撤回影响。')
      return
    }
    const seq = ++seqRef.current
    const savedSnapshot = session.saved
    setLoading(true)
    setPreviewError('')
    setPreview(null)
    setSavedValidation(null)
    setCurrentValidation(null)

    const validResponse = (res: Validation) =>
      res.model_id === draft.model_id &&
      res.revision === revision &&
      res.device_sha256 === digest &&
      res.validated_draft !== null

    const run = async () => {
      try {
        const withdrawReq = api.validate({
          model_id: draft.model_id,
          working_copy: withdrawDraft,
          expected_revision: revision,
          expected_device_sha256: digest,
        })
        const savedReq = !dirty && session.validation && validResponse(session.validation)
          ? Promise.resolve(session.validation)
          : api.validate({
            model_id: draft.model_id,
            working_copy: savedSnapshot,
            expected_revision: revision,
            expected_device_sha256: digest,
          }).catch(() => null)
        const currentReq = dirty
          ? (session.validation && validResponse(session.validation)
            ? Promise.resolve(session.validation)
            : api.validate({
              model_id: draft.model_id,
              working_copy: draft,
              expected_revision: revision,
              expected_device_sha256: digest,
            }))
          : savedReq

        const [withdrawRes, savedRes, currentRes] = await Promise.all([withdrawReq, savedReq, currentReq])
        const live = useSession.getState()
        if (seq !== seqRef.current || live.token !== token || live.generation !== generation ||
            live.revision !== revision || live.digest !== digest) return
        if (!validResponse(withdrawRes)) {
          setPreviewError('服务端返回的撤回预览无效或修订不一致，已禁止写入，请重试。')
          setLoading(false)
          return
        }
        if (dirty && (!currentRes || !validResponse(currentRes))) {
          setPreviewError('当前未存草稿的服务端对照预览无效，无法区分已有修改与本次撤回影响，请重试。')
          setLoading(false)
          return
        }
        setPreview(withdrawRes)
        setSavedValidation(savedRes && validResponse(savedRes) ? savedRes : null)
        setCurrentValidation(currentRes && validResponse(currentRes) ? currentRes : null)
        setLoading(false)
      } catch (err) {
        const live = useSession.getState()
        if (seq !== seqRef.current || live.token !== token || live.generation !== generation) return
        const message = err instanceof ApiError ? err.message : '无法获取服务端撤回预览，请稍后重试。'
        setPreviewError(message)
        setLoading(false)
      }
    }
    void run()
  }, [draft, withdrawDraft, session.saved, session.validation, dirty, token, generation, revision, digest, retryCount])

  const alreadyResetByDraft = useMemo(() => {
    if (!dirty || !currentValidation?.validated_draft) return false
    const projected = reviewed(currentValidation.validated_draft, target.type, target.id)
    return projected?.review_status !== 'confirmed'
  }, [dirty, currentValidation, target])

  const targetSelection = useMemo(() => new Set([reviewKey(target)]), [target])
  const totalImpact = useMemo(
    () => computeImpact(session.saved, preview, savedValidation, targetSelection),
    [session.saved, preview, savedValidation, targetSelection],
  )
  const existingImpact = useMemo(
    () => dirty ? computeImpact(session.saved, currentValidation, savedValidation, new Set()) : null,
    [dirty, session.saved, currentValidation, savedValidation],
  )
  const addedImpact = useMemo(
    () => existingImpact ? subtractImpact(totalImpact, existingImpact) : totalImpact,
    [totalImpact, existingImpact],
  )

  const writeProblem = session.unknownSave || session.unknownWrite
    ? '存在待核对的写入结果，请先核对已存状态。'
    : session.conflict ? '存在修订或设备对账冲突，请先处理冲突。'
    : session.needsReconcile ? '设备待对账，请先接纳待核副本并保存。'
    : !canEdit(session) && !submitting ? '当前草稿暂不可写，请查看模型诊断。'
    : savedTarget?.review_status !== 'confirmed' ? '该对象在已存修订中并非已核状态，无需撤回。'
    : ''

  const canConfirmWithdraw = Boolean(
    !loading && !previewError && !writeProblem && !submitting && !alreadyResetByDraft &&
    preview?.validated_draft && preview.can_save,
  )

  async function executeWithdraw() {
    if (!canConfirmWithdraw || inFlightRef.current) return
    inFlightRef.current = true
    setSubmitting(true)
    setSubmitError('')
    try {
      const outcome = await session.commitWorkingCopy('撤回确认', withdrawDraft, {
        history: false,
        step: 'withdraw',
      })
      if (outcome.ok) {
        onCompleted?.()
        close()
      } else if (!outcome.stale) {
        setSubmitError(
          outcome.unknown
            ? '撤回结果待核，请查询已存状态确认是否已落盘。'
            : (outcome.error?.message || useSession.getState().notice || '撤回保存未完成，请查看模型诊断。'),
        )
      }
    } finally {
      inFlightRef.current = false
      setSubmitting(false)
    }
  }

  return <Modal
    open
    title={`撤回确认 · ${objectKinds[target.type]} ${targetRow?.label ?? target.id}`}
    width={600}
    closable={!submitting}
    maskClosable={!submitting}
    onCancel={() => { if (!submitting) close() }}
    footer={<div className="modal-actions">
      <button type="button" className="small-button" disabled={submitting} onClick={close}>取消</button>
      {previewError && !submitting && <button type="button" className="small-button"
        onClick={() => setRetryCount(c => c + 1)}>重新校验</button>}
      {!alreadyResetByDraft && <button type="button" className="primary-button"
        disabled={!canConfirmWithdraw} onClick={() => { void executeWithdraw() }}>
        {submitting ? '正在撤回并保存…' : '撤回并保存'}
      </button>}
    </div>}
  >
    <div className="withdraw-modal" aria-live="polite">
      <p>对象：{objectKinds[target.type]} <strong>{targetRow?.label ?? target.id}</strong> <code>{target.id}</code></p>
      {writeProblem && <p className="inline-alert" role="alert">{writeProblem}</p>}
      {loading && <p role="status">正在向服务端校验撤回影响…</p>}
      {previewError && <p className="inline-alert" role="alert">{previewError}</p>}
      {!loading && !previewError && alreadyResetByDraft && <>
        <p className="inline-alert" role="alert">
          当前草稿的未存修改已导致此对象在保存后退回待核，无需重复撤回。请直接保存当前修改或检查以下影响。
        </p>
        {existingImpact && <ImpactList title="当前未存修改的保存影响" impact={existingImpact} />}
      </>}
      {!loading && !previewError && !alreadyResetByDraft && preview && <>
        {!preview.can_save && <p className="inline-alert" role="alert">整稿存在阻断保存的问题，暂不能撤回并保存。</p>}
        {dirty && pendingUnsaved.length > 0 && <div className="review-impact-block">
          <h4>将一并保存的未存修改（{pendingUnsaved.length} 项）</h4>
          <ul>
            {pendingUnsaved.map(item => <li key={item.label}>{item.label} · {item.reasons.join('、')}</li>)}
          </ul>
          {existingImpact?.hasAnyImpact && <ImpactList title="已有未存修改的影响" impact={existingImpact} />}
        </div>}
        <ImpactList title={dirty ? '此次撤回的附加影响' : '撤回并保存后的影响'} impact={addedImpact} />
        <p className="inline-note">
          本次操作将保留该对象的核对资料（责任人、生效日期、适用工况及证据），仅将确认状态退回待核并保存。<strong>重新确认后，需另行选择发布范围。</strong>
        </p>
      </>}
      {submitError && <div className="inline-alert" role="alert">
        <p>{submitError}</p>
        {session.unknownSave && <button type="button" className="text-button" onClick={() => { void session.verifySave() }}>
          查询已存状态
        </button>}
      </div>}
    </div>
  </Modal>
}
