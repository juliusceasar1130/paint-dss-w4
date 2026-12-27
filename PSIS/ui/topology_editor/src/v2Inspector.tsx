import { useEditImpact } from './EditImpact'
import { useEffect, useState } from 'react'
import type { Capability, ChannelIdentity, DraftV2, EdgeV2, NodeV2, ObjectKey, PurposePermission } from './contracts.generated'
import { Choice, EvidenceFields, MultiChoice, Section } from './Fields'
import { deleteObjectV2, setBaselineV2, setCapabilityV2, setEdgeV2, setNodeV2, setPurposeV2, setPvcOvenModeV2 } from './graph'
import { reviewFields } from './model'
import { KeyList, keyLabel, PermitDetails, purposeLabels, routeLabels } from './ModelViews'
import { locationKeyId, objectKeyId, purposes } from './objectKey'
import type { LocationKey } from './objectKey'
import { emptyEvidence } from './reviewPlan'
import { publicationObjectsV2, scopeIncludesV2 } from './scopeSelection'
import { useSession } from './session'

export type V2Props = { draft: DraftV2; disabled: boolean; locate: (ref: LocationKey) => void; review: (key: ObjectKey) => void }
export const operationLabels = { electrocoat: '电泳', spray: '喷涂／涂胶', dry: '烘干', sand: '打磨' }
export const operationSteps = {
  electrocoat: ['electrocoat'], spray: ['pvc_seal', 'main_color', 'blacktop', 'respray'], dry: ['dry'], sand: ['sand'],
} as const
export const stepLabels = { electrocoat: '电泳', pvc_seal: '涂胶', main_color: '主色', blacktop: '黑顶', respray: '返喷', dry: '烘干', sand: '打磨' }
const capLabels = { operation: '工艺作业', storage: '暂存', transport: '输送' } as const
const capabilityKinds = { production: 'operation', storage: 'storage', transit: 'transport' } as const
const purposeFields = { production: 'production_capability_ids', storage: 'storage_capability_ids', transit: 'transit_capability_ids' } as const
const { purpose_restricted: _restricted, ...individualRouteLabels } = routeLabels

export function Remove({ keyValue, disabled, sprayNode }: {
  keyValue: ObjectKey | { type: 'process_section'; id: string }; disabled: boolean; sprayNode?: string
}) {
  const { propose } = useEditImpact()
  const [ask, setAsk] = useState(false)
  const [sync, setSync] = useState(false)
  const identity = locationKeyId(keyValue)
  useEffect(() => { setAsk(false); setSync(false) }, [identity])
  const { edit, draft } = useSession()
  const related = draft?.schema_version === '2.0' && keyValue.type !== 'process_section' ?
    publicationObjectsV2(draft).filter(row => row.dependencies.some(key => objectKeyId(key) === objectKeyId(keyValue))) : []
  return ask ? <div className="modal-fields">
    {related.length > 0 && <div>关联引用<KeyList keys={related.map(row => row.key)} /></div>}
    {draft?.schema_version === '2.0' && keyValue.type !== 'process_section' && scopeIncludesV2(draft.scope, keyValue) &&
      <p>确认范围将移除 {keyLabel(keyValue)}。</p>}
    {sprayNode && <div>
      <p>删除喷涂作业后请核对基准喷涂节点登记。修改基准清单可能触发退核及确认范围收缩。</p>
      {draft?.schema_version === '2.0' && draft.baseline.spray_ids.includes(sprayNode) &&
        <label><input type="checkbox" disabled={disabled} checked={sync} onChange={event => setSync(event.target.checked)} />
          同时移出基准喷涂及停喷清单</label>}
    </div>}
    <button onClick={() => { setAsk(false); setSync(false) }}>取消</button>
    <button className="danger" disabled={disabled} onClick={() => {
      const update = (model: DraftV2) => {
        deleteObjectV2(model, keyValue)
        if (sync && sprayNode) setBaselineV2(model, {
          ...model.baseline, spray_ids: model.baseline.spray_ids.filter(id => id !== sprayNode),
          stopped_spray_ids: model.baseline.stopped_spray_ids.filter(id => id !== sprayNode),
        })
      }
      if (sync && sprayNode) propose('删除喷涂作业并调整基准清单', update, () => setAsk(false))
      else if (edit('删除对象及关联引用', update)) setAsk(false)
    }}>确认删除</button>
  </div> : <button className="text-button danger" disabled={disabled} onClick={() => setAsk(true)}>删除</button>
}

export function ReviewLink({ value, row, disabled, review }: Pick<V2Props, 'disabled' | 'review'> & {
  value: ObjectKey; row: Pick<Capability, 'review_status' | 'evidence'>
}) {
  return <div className="detail-fact"><span>{row.review_status === 'confirmed' ? '已核' : '待核'} · {row.evidence.length} 条证据</span>
    <button className="text-button" disabled={disabled} onClick={() => review(value)}>核对资料</button></div>
}

function References({ draft, disabled, target, row, update, locate }: Pick<V2Props, 'draft' | 'disabled' | 'locate'> & {
  target: ObjectKey; row: Pick<Capability, 'rule_applicability_ids'> & Partial<Pick<Capability, 'resource_refs'>>
  update: (patch: Partial<Pick<Capability, 'rule_applicability_ids' | 'resource_refs'>>) => void
}) {
  const identity = objectKeyId(target)
  const rules = draft.rule_applicability.filter(item => objectKeyId(item.target) === identity || row.rule_applicability_ids.includes(item.applicability_id))
  const resources = draft.resources.filter(item => item.targets.some(key => objectKeyId(key) === identity) ||
    row.resource_refs?.some(ref => ref.id === item.resource_id && ref.version === item.version))
  return <>
    <MultiChoice label="规则适用性引用" field="rule_applicability_ids" options={rules.map(item => ({
      value: item.applicability_id, label: `${item.applicability_id}${item.rule_ref ? ` · ${item.rule_ref.id} · 版本 ${item.rule_ref.version}` : ''}`,
    }))} value={row.rule_applicability_ids} disabled={disabled} commit={rule_applicability_ids => update({ rule_applicability_ids })} />
    {row.resource_refs && <MultiChoice label="共享资源版本引用" field="resource_refs" options={resources.map(item => ({
      value: objectKeyId({ type: 'resource', id: item.resource_id, version: item.version }),
      label: `${item.resource_id} · 版本 ${item.version}`,
    }))} value={row.resource_refs.map(ref => objectKeyId({ type: 'resource', ...ref }))} disabled={disabled}
      commit={ids => update({ resource_refs: resources.filter(item => ids.includes(objectKeyId({
        type: 'resource', id: item.resource_id, version: item.version,
      }))).map(item => ({ id: item.resource_id, version: item.version })) })} />}
    <KeyList keys={[...row.rule_applicability_ids.map(id => ({ type: 'rule_applicability' as const, id })),
      ...(row.resource_refs ?? []).map(ref => ({ type: 'resource' as const, ...ref }))]} locate={locate} />
  </>
}

export function NodeV2Fields(props: V2Props & { node: NodeV2 }) {
  const { propose } = useEditImpact()
  const { draft, node, disabled } = props
  const { edit, permits, validation } = useSession()
  const caps = draft.capabilities.filter(row => row.node_id === node.node_id)
  const section = draft.process_sections.find(row => row.section_id === node.process_section_id)
  const oven = draft.pvc_oven_modes.find(row => row.node_id === node.node_id)
  const ovenKey = { type: 'pvc_oven_mode', id: node.node_id } as const
  const saveCap = (value: Capability) => edit('维护作业能力', model => setCapabilityV2(model, value))
  const [registerSpray, setRegisterSpray] = useState(false)
  const addCap = (kind: Capability['kind'], operation: Capability['operation']) => {
    const capabilityId = crypto.randomUUID()
    const sync = operation === 'spray' && section?.kind !== 'pvc' && registerSpray && !draft.baseline.spray_ids.includes(node.node_id)
    const update = (model: DraftV2) => {
      setCapabilityV2(model, {
        ...reviewFields(), capability_id: capabilityId, node_id: node.node_id, kind, operation,
        step_codes: operation ? [operation === 'spray' ? section?.kind === 'pvc' ? 'pvc_seal' : 'main_color' : operation] : [],
        rule_applicability_ids: [], resource_refs: [], exit_paths: [],
      })
      if (sync) setBaselineV2(model, { ...model.baseline, spray_ids: [...model.baseline.spray_ids, node.node_id] })
    }
    if (sync) propose('登记喷涂作业并调整基准清单', update)
    else edit('登记作业能力', update)
  }
  const operationName = (op: NonNullable<Capability['operation']>) => op === 'spray' && section?.kind === 'pvc' ? '涂胶' : operationLabels[op]
  return <>
    <Section label="所属工段"><Choice label="工段" field="process_section_id" value={node.process_section_id ?? ''}
      options={draft.process_sections.map(row => ({ value: row.section_id, label: row.name }))} empty="未登记" disabled={disabled} commit={id =>
        edit('修改所属工段', model => setNodeV2(model, { ...node, process_section_id: id || null }))} /></Section>
    {(['operation', 'storage', 'transport'] as const).map(kind => <Section key={kind} label={capLabels[kind]}>
      {caps.filter(row => row.kind === kind).map(cap => {
        const key = { type: 'capability', id: cap.capability_id } as const
        return <div className="difference-row" data-object={objectKeyId(key)} key={cap.capability_id}>
          <strong>{cap.operation ? operationName(cap.operation) : capLabels[kind]} · {cap.capability_id}</strong>
          {cap.operation && <MultiChoice label="匹配工序码" field="step_codes"
            options={operationSteps[cap.operation].map(value => ({ value, label: stepLabels[value] }))}
            value={cap.step_codes} disabled={disabled} commit={step_codes => saveCap({ ...cap, step_codes })} />}
          <References {...props} target={key} row={cap} update={patch => saveCap({ ...cap, ...patch })} />
          {cap.kind === 'storage' && <ExitPaths key={JSON.stringify([objectKeyId(key), cap.exit_paths])} target={key} draft={draft} node={node.node_id} value={cap.exit_paths}
            disabled={disabled} stock={oven?.configuration === 'D'} commit={exit_paths => saveCap({ ...cap, exit_paths })} />}
          <ReviewLink {...props} value={key} row={cap} /><Remove key={objectKeyId(key)} keyValue={key} disabled={disabled}
            sprayNode={cap.operation === 'spray' && section?.kind !== 'pvc' ? node.node_id : undefined} />
        </div>
      })}
      {kind === 'operation' && section?.kind !== 'pvc' && !caps.some(row => row.operation === 'spray') && <>
        <p>登记喷涂作业时请核对基准喷涂节点清单。修改清单可能触发退核及范围收缩。</p>
        {!draft.baseline.spray_ids.includes(node.node_id) && <label><input type="checkbox" checked={registerSpray} disabled={disabled}
          onChange={event => setRegisterSpray(event.target.checked)} />同时选入基准喷涂清单</label>}
      </>}
      {kind === 'operation' ? (Object.keys(operationLabels) as NonNullable<Capability['operation']>[]).filter(op =>
        !caps.some(cap => cap.operation === op)).map(op => <button key={op} disabled={disabled}
          onClick={() => addCap(kind, op)}>登记{operationName(op)}</button>) :
        !caps.some(cap => cap.kind === kind) && <button disabled={disabled} onClick={() => addCap(kind, null)}>登记{capLabels[kind]}</button>}
    </Section>)}
    {section?.kind === 'pvc' && caps.some(row => row.operation === 'dry') && <Section label="烘房基准配置">
      <div data-object={objectKeyId(ovenKey)}>
        <Choice label="基准配置" field="configuration" options={{ normal: '正常', C: 'C · 停烘', D: 'D · 全面停用' }}
          value={oven?.configuration ?? ''} empty="未登记" disabled={disabled} commit={configuration => {
            if (configuration) edit('维护烘房基准配置', model => setPvcOvenModeV2(model, {
              ...reviewFields(), node_id: node.node_id, rule_applicability_ids: [], exit_paths: [], ...oven, configuration,
            }))
          }} />
        {oven && <>
          <References {...props} target={ovenKey} row={oven} update={patch => edit('维护烘房引用', model => setPvcOvenModeV2(model, { ...oven, ...patch }))} />
          <ExitPaths key={JSON.stringify([objectKeyId(ovenKey), oven.exit_paths])} target={ovenKey} draft={draft} node={node.node_id} value={oven.exit_paths} disabled={disabled} stock={oven.configuration === 'D'}
            commit={exit_paths => edit('维护烘房出路', model => setPvcOvenModeV2(model, { ...oven, exit_paths }))} />
          <ReviewLink {...props} value={ovenKey} row={oven} /><Remove key={objectKeyId(ovenKey)} keyValue={ovenKey} disabled={disabled} />
        </>}
      </div>
    </Section>}
    {(caps.some(row => row.kind === 'storage') || oven) && <Section label="暂存出路核验">
      <PermitDetails permits={permits} failed={validation?.permission.state === 'invalid'} locate={props.locate}
        owners={[...caps.filter(row => row.kind === 'storage').map(row => ({ type: 'capability' as const, id: row.capability_id })), ...(oven ? [ovenKey] : [])]} />
    </Section>}
  </>
}

function ExitPaths({ draft, node, target, value, commit, disabled, stock }: {
  draft: DraftV2; node: string; target: ObjectKey; value: Capability['exit_paths']; commit: (value: Capability['exit_paths']) => void; disabled: boolean; stock: boolean
}) {
  const [index, setIndex] = useState<number | null>(null)
  const [path, setPath] = useState<Capability['exit_paths'][number] | null>(null)
  const last = draft.edges.find(edge => edge.edge_id === path?.edge_ids.at(-1))?.to_id ?? node
  const validEvidence = path?.existing_stock_evidence == null || Object.values(path.existing_stock_evidence).every(text => text.trim())
  return <Section label="有序出路">
    {value.map((item, i) => <details key={i}><summary>{purposeLabels[item.purpose]} · {item.edge_ids.join(' → ')}</summary>
      {stock && <p>{item.existing_stock_evidence ?
        Object.values(item.existing_stock_evidence).join(' · ') : '独立在位证据待核'}</p>}
      {item.rule_applicability_ids.length > 0 && <KeyList keys={item.rule_applicability_ids.map(id => ({ type: 'rule_applicability', id }))} />}
      <button disabled={disabled} onClick={() => { setIndex(i); setPath(structuredClone(item)) }}>编辑出路</button>
      <button disabled={disabled} onClick={() => { commit(value.filter((_, j) => i !== j)); setPath(null) }}>移除出路</button>
    </details>)}
    {path ? <div data-field="exit_paths">
      <Choice label="出路用途" field="purpose" options={purposeLabels} value={path.purpose} disabled={disabled}
        commit={purpose => { if (purpose) setPath({ ...path, purpose }) }} />
      <ol>{path.edge_ids.map((id, i) => <li key={id}>{id}<button disabled={disabled} className="text-button"
        onClick={() => setPath({ ...path, edge_ids: path.edge_ids.slice(0, i) })}>从此处截断</button></li>)}</ol>
      <Choice label="追加出路连线" field="edge_ids" value="" empty="选择" disabled={disabled}
        options={draft.edges.filter(edge => edge.from_id === last && !path.edge_ids.includes(edge.edge_id))
          .map(edge => ({ value: edge.edge_id, label: `${edge.edge_id} → ${edge.to_id}` }))}
        commit={id => { if (id) setPath({ ...path, edge_ids: [...path.edge_ids, id] }) }} />
      <MultiChoice label="出路规则适用性引用" field="rule_applicability_ids" value={path.rule_applicability_ids}
        options={draft.rule_applicability.filter(row => objectKeyId(row.target) === objectKeyId(target)).map(row => ({ value: row.applicability_id, label: row.applicability_id }))}
        disabled={disabled} commit={rule_applicability_ids => setPath({ ...path, rule_applicability_ids })} />
      {stock && <EvidenceFields value={path.existing_stock_evidence ?? emptyEvidence()} disabled={disabled} prefix="在位库存 · "
        change={evidence => setPath({ ...path, existing_stock_evidence: Object.values(evidence).some(Boolean) ? evidence : null })} />}
      {!validEvidence && <p role="alert">在位证据须填写来源、版本或日期及定位。</p>}
      <button onClick={() => setPath(null)}>取消</button>
      <button disabled={disabled || !path.edge_ids.length || !validEvidence} onClick={() => {
        commit(index === null ? [...value, path] : value.map((item, i) => i === index ? path : item))
        setPath(null)
      }}>应用出路</button>
    </div> : <button disabled={disabled} onClick={() => {
      setIndex(null); setPath({ edge_ids: [], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null })
    }}>新增有序出路</button>}
  </Section>
}

export function ChannelFields({ value, commit, disabled }: {
  value: ChannelIdentity | null; commit: (value: ChannelIdentity | null) => void; disabled: boolean
}) {
  const [id, setId] = useState(value?.channel_id ?? '')
  const [stations, setStations] = useState(value?.station_sequence.join('\n') ?? '')
  const [evidence, setEvidence] = useState(value?.evidence ?? emptyEvidence())
  const station_sequence = stations.split(/\r?\n/).map(item => item.trim()).filter(Boolean)
  return <>
    <label className="field"><span>通道 ID</span><input data-field="channel_id" value={id} disabled={disabled} onChange={event => setId(event.target.value)} /></label>
    <label className="field"><span>按顺序登记站点（可空，每行一站）</span>
      <textarea data-field="station_sequence" value={stations} disabled={disabled} onChange={event => setStations(event.target.value)} />
    </label>
    <EvidenceFields value={evidence} change={setEvidence} disabled={disabled} />
    <button disabled={disabled || !id.trim() || !Object.values(evidence).every(text => text.trim())}
      onClick={() => commit({ channel_id: id.trim(), station_sequence, evidence })}>应用通道身份</button>
    {value && <button disabled={disabled} onClick={() => commit(null)}>清除通道身份</button>}
  </>
}

export function EdgeV2Fields(props: V2Props & { edge: EdgeV2; selected: LocationKey }) {
  const { propose } = useEditImpact()
  const { draft, edge, disabled, locate, selected } = props
  const { edit, permits, validation } = useSession()
  const key = { type: 'edge', id: edge.edge_id } as const
  const save = (value: EdgeV2) => edit('维护整边许可', model => setEdgeV2(model, value))
  const capsFor = (purpose: keyof typeof capabilityKinds) => draft.capabilities
    .filter(row => row.node_id === edge.to_id && (row.kind === capabilityKinds[purpose] ||
      purpose === 'production' && row.kind === 'transport'))
    .map(row => ({ value: row.capability_id, label: `${row.operation ? operationLabels[row.operation] : capLabels[row.kind]} · ${row.capability_id}` }))
  return <>
    <p className="muted">整边{scopeIncludesV2(draft.scope, key) ? '已选入' : '未选入'}确认范围
      {validation ? ` · 当前核验修订 ${validation.revision}` : ' · 待校验'}</p>
    <Section label="整边引用" initiallyOpen={edge.route_status === 'allowed'}>
      {edge.route_status === 'allowed' && purposes.map(purpose => <MultiChoice label={`${purposeLabels[purpose]}能力`} key={purpose}
        field={purposeFields[purpose]} options={capsFor(purpose)} value={edge[purposeFields[purpose]]} disabled={disabled}
        commit={ids => save({ ...edge, [purposeFields[purpose]]: ids })} />)}
      <References {...props} target={key} row={edge} update={patch => save({ ...edge, ...patch })} />
    </Section>
    {edge.route_status === 'purpose_restricted' ? purposes.map(purpose => {
      const permission = draft.purpose_permissions.find(row => row.edge_id === edge.edge_id && row.purpose === purpose)
      const target = { type: 'purpose_permission', id: edge.edge_id, purpose } as const
      const savePurpose = (patch: Partial<PurposePermission>) => edit('维护按用途许可', model => setPurposeV2(model, {
        ...reviewFields(), edge_id: edge.edge_id, purpose, route_status: 'unknown',
        capability_ids: [], rule_applicability_ids: [], resource_refs: [], ...permission, ...patch,
      }))
      return <Section label={purposeLabels[purpose]} key={purpose} initiallyOpen={selected.type !== 'purpose_permission' || selected.purpose === purpose}>
        <div data-object={objectKeyId(target)}>
          <Choice label="拟填状态" field="route_status" value={permission?.route_status ?? ''}
            empty="未配置 · 待核" options={individualRouteLabels} disabled={disabled}
            commit={route_status => { if (route_status) savePurpose({ route_status }) }} />
          <small>本用途{scopeIncludesV2(draft.scope, target) ? '已选入' : '未选入'}确认范围</small>
          {permission && <>
            <MultiChoice label="能力引用" field="capability_ids" value={permission.capability_ids} options={capsFor(purpose)}
              disabled={disabled} commit={capability_ids => savePurpose({ capability_ids })} />
            <References {...props} target={target} row={permission} update={savePurpose} />
            <ReviewLink {...props} value={target} row={permission} /><Remove key={objectKeyId(target)} keyValue={target} disabled={disabled} />
          </>}
        </div>
      </Section>
    }) : <Section label="历史用途记录" initiallyOpen={false}>
      {draft.purpose_permissions.filter(row => row.edge_id === edge.edge_id).map(row =>
        <details key={row.purpose}><summary>{purposeLabels[row.purpose]}</summary><pre>{JSON.stringify(row, null, 2)}</pre></details>)}
    </Section>}
    <Section label="同向通道身份" initiallyOpen={!!edge.channel_identity || draft.edges.some(row =>
      row.edge_id !== edge.edge_id && row.from_id === edge.from_id && row.to_id === edge.to_id)}>
      <ChannelFields key={JSON.stringify(edge.channel_identity)} value={edge.channel_identity} disabled={disabled}
        commit={channel_identity => propose('修改连线通道身份', model => {
          const current = model.edges.find(row => row.edge_id === edge.edge_id)
          if (current) setEdgeV2(model, { ...current, channel_identity })
        })} />
    </Section>
    <Section label="服务端许可判定">
      <PermitDetails permits={permits} failed={validation?.permission.state === 'invalid'} edge={edge.edge_id} locate={locate} />
    </Section>
  </>
}
