import { createContext, useContext, useRef, useState } from 'react'
import type { ReactNode } from 'react'
import { Modal } from 'antd'
import type { DraftV2, ObjectKey } from './contracts.generated'
import { GraphEditError } from './graph'
import { indexV2, same } from './model'
import { KeyList, keyLabel, permitLabels, resultLabels, StorageExits } from './ModelViews'
import { canonicalKeys, objectKeyId } from './objectKey'
import { permissionChangesV2 } from './reviewPlan'
import { scopeKeysV2 } from './scopeSelection'
import { canEdit, useSession } from './session'
import { IssueRow } from './VersionViews'

type Propose = (label: string, update: (draft: DraftV2) => void, onApplied?: () => void, batch3?: boolean) => void
type Proposal = {
  label: string
  base: DraftV2
  candidate: DraftV2 | null
  signature: string
  token: number
  generation: number
  batch3?: boolean
  error?: GraphEditError
  onApplied?: () => void
}
const Context = createContext<{ propose: Propose; open: boolean }>({ propose: () => {}, open: false })
export const useEditImpact = () => useContext(Context)

export function EditImpactProvider({ children }: { children: ReactNode }) {
  const [proposal, setProposal] = useState<Proposal | null>(null)
  const [finished, setFinished] = useState<string | null>(null)
  const activeSignature = useRef<string | null>(null)
  const session = useSession()
  const response = session.scopePreview?.signature === proposal?.signature ? session.scopePreview?.result : null
  const current = proposal && session.token === proposal.token && session.generation === proposal.generation &&
    session.draft === proposal.base && canEdit(session) && !session.conflict
  const ready = !!(current && proposal.candidate && response?.can_save && response.validated_draft?.schema_version === '2.0' &&
    response.review_result)
  const propose: Propose = (label, update, onApplied, batch3) => {
    const state = useSession.getState()
    const base = state.draft
    if (!canEdit(state) || state.conflict || base?.schema_version !== '2.0') return
    const signature = 'edit-impact:' + crypto.randomUUID()
    const candidate = structuredClone(base)
    const identity = { label, base, signature, token: state.token, generation: state.generation, onApplied, batch3 }
    try {
      update(candidate)
    } catch (error) {
      if (!(error instanceof GraphEditError)) throw error
      setProposal({ ...identity, error, candidate: null })
      return
    }
    if (same(base, candidate)) return
    activeSignature.current = signature
    setProposal({ ...identity, candidate })
    void state.previewEdit('scope', { working_copy: candidate }, signature, batch3).finally(() => {
      if (activeSignature.current === signature) setFinished(signature)
    })
  }

  function cancel() {
    activeSignature.current = null
    session.cancelPreview('scope')
    setProposal(null)
  }

  function apply() {
    if (!ready || !proposal?.candidate) return
    const state = useSession.getState()
    if (state.draft !== proposal.base || state.scopePreview?.signature !== proposal.signature ||
        state.token !== proposal.token || state.generation !== proposal.generation || !canEdit(state) || state.conflict) return
    const candidate = proposal.candidate
    if (state.edit(proposal.label, draft => Object.assign(draft, structuredClone(candidate)), true, proposal.batch3)) {
      cancel()
      proposal.onApplied?.()
    }
  }

  const result = response?.review_result
  const after = response?.validated_draft
  const beforeBaseline = proposal?.base.baseline
  const baselineChanged = proposal?.candidate && !same(beforeBaseline, proposal.candidate.baseline)
  return <Context.Provider value={{ propose, open: proposal !== null }}>
    {children}
    {proposal && <Modal title={`${proposal.label} · 影响预览`} open width={820} className="version-modal"
      onCancel={cancel} footer={null} maskClosable={false}>
      <div className="modal-fields">
        {proposal.error && <div role="alert">{proposal.error.message}<KeyList keys={proposal.error.blockingKeys} /></div>}
        {!current && <p role="alert">草稿或会话已变化，请重新发起操作。</p>}
        {proposal.candidate && current && !response && <p role="status">{finished !== proposal.signature ? '正在读取服务端预览…' :
          session.workflowError?.message ?? '服务端预览未取得'}</p>}
        {baselineChanged && <p role="status">真实基准清单变化将清空确认范围。请核对服务端退核和范围变化。</p>}
        {result && after?.schema_version === '2.0' && proposal.candidate &&
          <ImpactDetails proposal={proposal} after={after} result={result} />}
        {response && !ready && <p role="status">当前预览不可应用。</p>}
        {response?.checklist.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
        {!response && finished === proposal.signature &&
          session.workflowError?.issues.map((issue, index) => <IssueRow key={index} issue={issue} />)}
        <div className="modal-actions">
          <button onClick={cancel}>取消</button>
          <button className="primary-button" disabled={!ready} onClick={apply}>确认应用</button>
        </div>
      </div>
    </Modal>}
  </Context.Provider>
}

function relatedDependencies(draft: DraftV2, changed: ObjectKey[]): ObjectKey[] {
  const edgeIds = new Set<string>()
  const nodeIds = new Set<string>()
  const capIds = new Set<string>()
  for (const key of changed) {
    if (key.type === 'edge' || key.type === 'purpose_permission') edgeIds.add(key.id)
    if (key.type === 'node' || key.type === 'pvc_oven_mode') nodeIds.add(key.id)
    if (key.type === 'capability') capIds.add(key.id)
  }
  const refs: ObjectKey[] = []
  for (const perm of draft.purpose_permissions) {
    if (edgeIds.has(perm.edge_id) || perm.capability_ids.some(id => capIds.has(id))) {
      refs.push({ type: 'purpose_permission', id: perm.edge_id, purpose: perm.purpose })
    }
  }
  for (const edge of draft.edges) {
    if (nodeIds.has(edge.from_id) || nodeIds.has(edge.to_id) ||
        [...edge.production_capability_ids, ...edge.storage_capability_ids, ...edge.transit_capability_ids].some(id => capIds.has(id))) {
      refs.push({ type: 'edge', id: edge.edge_id })
    }
  }
  for (const rel of draft.production_relations) {
    if (edgeIds.has(rel.edge_id)) refs.push({ type: 'production_relation', id: rel.relation_id })
  }
  for (const role of draft.baseline_roles) {
    if ((role.edge_id && edgeIds.has(role.edge_id)) || nodeIds.has(role.node_id)) {
      refs.push({ type: 'baseline_role', id: role.role_id })
    }
  }
  for (const cap of draft.capabilities) {
    if (nodeIds.has(cap.node_id) || cap.exit_paths.some(ep => ep.edge_ids.some(id => edgeIds.has(id)))) {
      refs.push({ type: 'capability', id: cap.capability_id })
    }
  }
  for (const oven of draft.pvc_oven_modes) {
    if (nodeIds.has(oven.node_id) || oven.exit_paths.some(ep => ep.edge_ids.some(id => edgeIds.has(id)))) {
      refs.push({ type: 'pvc_oven_mode', id: oven.node_id })
    }
  }
  for (const ra of draft.rule_applicability) {
    if ((ra.target.type === 'edge' && edgeIds.has(ra.target.id)) ||
        (ra.target.type === 'purpose_permission' && edgeIds.has(ra.target.id)) ||
        (ra.target.type === 'pvc_oven_mode' && nodeIds.has(ra.target.id)) ||
        (ra.target.type === 'capability' && capIds.has(ra.target.id))) {
      refs.push({ type: 'rule_applicability', id: ra.applicability_id })
    }
  }
  return refs
}

function ImpactDetails({ proposal, after, result }: {
  proposal: Proposal; after: DraftV2; result: NonNullable<NonNullable<ReturnType<typeof useSession.getState>['scopePreview']>['result']['review_result']>
}) {
  const before = indexV2(proposal.base)
  const current = indexV2(after)
  const ids = new Set([...before.keys(), ...current.keys()])
  const changed: ObjectKey[] = []
  for (const id of ids) {
    const left = before.get(id)
    const right = current.get(id)
    if (!same(left?.row, right?.row)) changed.push((right ?? left)!.key)
  }
  const linked = canonicalKeys([
    ...relatedDependencies(proposal.base, changed),
    ...relatedDependencies(after, changed),
  ])
  const remaining = new Set(scopeKeysV2(after.scope).map(objectKeyId))
  const removed = scopeKeysV2(proposal.base.scope).filter(key => !remaining.has(objectKeyId(key)))
  return <>
    <section><strong>受影响对象及跨用途依赖</strong><KeyList keys={canonicalKeys([
      ...changed, ...linked, ...result.demoted_keys, ...result.removed_scope_only_keys,
    ])} /></section>
    <section><strong>将退回待核</strong><KeyList keys={result.demoted_keys} /></section>
    <section><strong>仅移出确认范围</strong><KeyList keys={result.removed_scope_only_keys} /></section>
    <section><strong>确认范围合计移出</strong><KeyList keys={removed} /></section>
    {result.issues.map((issue, i) => <IssueRow key={i} issue={issue} />)}
    {permissionChangesV2(result.permit_before, result.permit_after).map(delta =>
      <details key={delta.view}>
        <summary>{permitLabels[delta.view]}许可变化 · 节点 +{delta.nodes.added.length}/−{delta.nodes.removed.length} ·
          连线 +{delta.edges.added.length}/−{delta.edges.removed.length}</summary>
        <strong>加入许可</strong><KeyList keys={[
          ...delta.nodes.added.map(id => ({ type: 'node' as const, id })), ...delta.edges.added.map(id => ({ type: 'edge' as const, id })),
        ]} />
        <strong>移出许可</strong><KeyList keys={[
          ...delta.nodes.removed.map(id => ({ type: 'node' as const, id })), ...delta.edges.removed.map(id => ({ type: 'edge' as const, id })),
        ]} />
        {delta.decisions.map(({ before, after }) => {
          const key = (after ?? before)!.key
          return <div key={objectKeyId(key)}>{keyLabel(key)} · {before ? resultLabels[before.result] : '无'} →
            {after ? resultLabels[after.result] : '无'}
            {after?.reasons.map((issue, index) => <IssueRow key={index} issue={issue} />)}</div>
        })}
        {delta.exits.map(({ before, after }, i) => <div key={i}>
          {before && <><strong>变更前出路</strong><StorageExits exits={[before]} /></>}
          {after && <><strong>变更后出路</strong><StorageExits exits={[after]} /></>}
        </div>)}
      </details>)}
  </>
}
