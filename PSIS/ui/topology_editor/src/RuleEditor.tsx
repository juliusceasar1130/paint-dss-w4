import { useState } from 'react'
import { api } from './api'
import type { DraftV2, RuleApplicability, RulePreviewResponse, RuleValues, SetRule } from './contracts.generated'
import { useEditImpact } from './EditImpact'
import { putApplicability, GraphEditError } from './graph'
import { reviewFields, same } from './model'
import { objectKeyId } from './objectKey'
import { removeScopeKeysV2 } from './scopeSelection'
import { canEdit, useSession } from './session'

type Rule = DraftV2['rules'][number]
type Target = RuleApplicability['target']
type Condition = RuleApplicability['condition_key']
type Context = Pick<RuleApplicability, 'process_section_id' | 'production_section_id' | 'operation' | 'step_codes'>
const dimensions = ['body_type', 'color', 'body_type_color', 'carrier_type'] as const
const conditionKeys = ['supply', 'storage_exit', 'physical_fit', 'interlock', 'operation_prerequisite', 'line_lock', 'reentry'] as const
const declarations = { pending: '待核', all_allowed_confirmed: '已核不限', allow_list: '允许清单', deny_list: '禁止清单' }
const statuses = { applicable: '适用', not_applicable: '不适用', pending: '待核' }
const results = { passed: '通过', blocked: '禁止', pending: '待核', not_applicable: '不适用' }
const steps = ['electrocoat', 'dry', 'sand', 'pvc_seal', 'main_color', 'blacktop', 'respray'] as const
const lineItems = (value: string) => value.split(/\r?\n/).map(item => item.trim()).filter(Boolean)
const ruleKey = (rule: Rule) => objectKeyId({ type: 'rule', id: rule.rule_id, version: rule.version })
const conditionOf = (rule: Rule): Condition => rule.kind === 'set' ? rule.definition.dimension : rule.definition.condition_key
const references = (draft: DraftV2, rule: Rule) => draft.rule_applicability.filter(ra =>
  ra.rule_ref?.id === rule.rule_id && ra.rule_ref.version === rule.version)
const codesText = (codes: SetRule['definition']['codes']) =>
  codes.map(code => typeof code === 'string' ? code : [code.body_type, code.color].join(',')).join('\n')

function pairs(text: string) {
  return lineItems(text).map(line => {
    const [body_type, color, ...rest] = line.split(',').map(value => value.trim())
    if (!body_type || !color || rest.length) throw new Error('每行填写一个车型,颜色组合。')
    return { body_type, color }
  })
}

export function coverageComplement(dimension: SetRule['definition']['dimension'], coverage: string, denied: string) {
  const parse = dimension === 'body_type_color' ? (text: string) => pairs(text).map(pair => codesText([pair])) : lineItems
  try {
    const exceptions = new Set(parse(denied))
    return parse(coverage).filter(code => !exceptions.has(code))
  } catch {
    return null
  }
}

export function coverageDescription(dimension: SetRule['definition']['dimension'], coverage: string, denied: string,
  hasCoverage: boolean) {
  if (!hasCoverage) return '未列明细待核。'
  const complement = coverageComplement(dimension, coverage, denied)
  return complement ? `覆盖内允许：${complement.join('、') || '无'}。域外待核。` : '请先补齐车型和颜色组合。'
}

export function RuleEditor({ draft, disabled, rule, target, context }: {
  draft: DraftV2; disabled: boolean; rule?: Rule; target?: Target; context?: Partial<Context>
}) {
  const { propose } = useEditImpact()
  const definition = rule?.kind === 'set' ? rule.definition : null
  const [id, setId] = useState(rule?.rule_id ?? '')
  const [kind, setKind] = useState<Rule['kind']>(rule?.kind ?? 'set')
  const [dimension, setDimension] = useState<SetRule['definition']['dimension']>(definition?.dimension ?? 'body_type')
  const [declaration, setDeclaration] = useState<SetRule['definition']['declaration']>(definition?.declaration ?? 'pending')
  const [codes, setCodes] = useState(definition ? codesText(definition.codes) : '')
  const [complete, setComplete] = useState(definition?.complete ?? false)
  const [strict, setStrict] = useState(definition?.unlisted_denied ?? false)
  const [coverageCodes, setCoverageCodes] = useState(definition?.coverage ? codesText(definition.coverage.codes) : '')
  const [catalogs, setCatalogs] = useState(definition?.coverage?.catalog_refs.map(ref => JSON.stringify(ref)) ?? [])
  const [condition, setCondition] = useState<typeof conditionKeys[number]>(rule?.kind === 'condition' ? rule.definition.condition_key : 'physical_fit')
  const [statement, setStatement] = useState(rule?.kind === 'condition' ? rule.definition.statement : '')
  const [inputs, setInputs] = useState(rule?.kind === 'condition' ? rule.definition.required_inputs.join('\n') : '')
  const users = rule ? references(draft, rule) : []
  const [migrate, setMigrate] = useState(users.map(ra => ra.applicability_id))
  const [error, setError] = useState('')
  const catalog_refs = draft.catalogs.map(row => ({ id: row.catalog_id, version: row.version }))
    .filter(ref => catalogs.includes(JSON.stringify(ref)))
  const hasCoverage = declaration === 'deny_list' && catalog_refs.length > 0
  function build(): Rule {
    const version = 1 + Math.max(0, ...draft.rules.filter(row => row.rule_id === id.trim()).map(row => row.version))
    const base = { ...reviewFields(), rule_id: id.trim(), version, source: rule?.source ?? null,
      source_kind: rule?.source_kind ?? (target ? 'local' : 'shared') } as const
    if (kind === 'condition') return { ...base, kind, definition: { condition_key: condition,
      statement: statement.trim(), required_inputs: lineItems(inputs) } }
    const listed = declaration === 'allow_list' || declaration === 'deny_list'
    const flags = { declaration, complete: declaration === 'allow_list' && complete, unlisted_denied: declaration === 'allow_list' && strict }
    if (dimension === 'body_type_color') {
      return { ...base, kind, definition: { ...flags, dimension, codes: listed ? pairs(codes) : [],
        coverage: hasCoverage ? { catalog_refs, codes: pairs(coverageCodes) } : null } }
    }
    return { ...base, kind, definition: { ...flags, dimension, codes: listed ? lineItems(codes) : [],
      coverage: hasCoverage ? { catalog_refs, codes: lineItems(coverageCodes) } : null } }
  }
  return <fieldset className="batch3-fields" disabled={disabled}>
    <legend>{rule ? '规则换版' : target ? '新建局部规则' : '新建共用规则'}</legend>
    <label>规则 ID<input value={id} disabled={!!rule} onChange={e => setId(e.target.value)} /></label>
    <label>规则种类<select value={kind} onChange={e => setKind(e.target.value as typeof kind)}>
      <option value="set">集合</option><option value="condition">条件声明</option>
    </select></label>
    {kind === 'condition' ? <>
      <label>条件键<select value={condition} onChange={e => setCondition(e.target.value as typeof condition)}>
        {conditionKeys.map(key => <option key={key}>{key}</option>)}</select></label>
      <label>条件声明<textarea value={statement} onChange={e => setStatement(e.target.value)} /></label>
      <label>必需输入（每行一个）<textarea value={inputs} onChange={e => setInputs(e.target.value)} /></label>
    </> : <>
      <label>集合维度<select value={dimension} onChange={e => { setDimension(e.target.value as typeof dimension); setCatalogs([]) }}>
        {dimensions.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>集合声明<select value={declaration} onChange={e => setDeclaration(e.target.value as typeof declaration)}>
        {Object.entries(declarations).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      {(declaration === 'allow_list' || declaration === 'deny_list') && <label>{dimension === 'body_type_color' ?
        '明细（每行车型,颜色）' : '代码（每行一个）'}<textarea value={codes} onChange={e => setCodes(e.target.value)} /></label>}
      {declaration === 'allow_list' && <>
        <label><input type="checkbox" checked={complete} onChange={e => setComplete(e.target.checked)} />明细完整</label>
        <label><input type="checkbox" checked={strict} onChange={e => setStrict(e.target.checked)} />未列即禁</label>
      </>}
      {declaration === 'deny_list' && <>
        <label>覆盖清单版本<select multiple value={catalogs} onChange={e => setCatalogs(Array.from(e.target.selectedOptions, opt => opt.value))}>
          {draft.catalogs.filter(cat => dimension === 'body_type_color' ? cat.kind !== 'carrier_type' : cat.kind === dimension)
            .map(cat => <option key={JSON.stringify([cat.catalog_id, cat.version])}
              value={JSON.stringify({ id: cat.catalog_id, version: cat.version })}>{cat.catalog_id} v{cat.version}</option>)}
        </select></label>
        <label>显式覆盖域<textarea value={coverageCodes} onChange={e => setCoverageCodes(e.target.value)} /></label>
        <p>{coverageDescription(dimension, coverageCodes, codes, hasCoverage)}</p>
      </>}
    </>}
    {users.map(ra => <label key={ra.applicability_id}><input type="checkbox" checked={migrate.includes(ra.applicability_id)}
      onChange={e => setMigrate(e.target.checked ? [...migrate, ra.applicability_id] : migrate.filter(id => id !== ra.applicability_id))}/>
      迁移 {ra.target.id} · {ra.condition_key} · {ra.applicability_id}
    </label>)}
    {error && <p role="alert">{error}</p>}
    <button disabled={!id.trim() || (!rule && draft.rules.some(row => row.rule_id === id.trim()))}
      onClick={() => {
        try {
          const next = build()
          setError('')
          const key = conditionOf(next)
          propose(rule ? '规则换版' : '新建规则', model => {
            model.rules.push(next)
            for (const ra of model.rule_applicability) {
              if (!rule || ra.rule_ref?.id !== rule.rule_id || ra.rule_ref.version !== rule.version ||
                  !migrate.includes(ra.applicability_id)) continue
              ra.rule_ref = { id: next.rule_id, version: next.version }
              ra.condition_key = key
            }
            if (target) {
              const applicability_id = crypto.randomUUID()
              putApplicability(model, applicability_id, { ...reviewFields(), production_section_id: null,
                process_section_id: null, operation: null, step_codes: [], ...context, applicability_id,
                target, condition_key: key, status: 'applicable', rule_ref: { id: next.rule_id, version: next.version } })
            }
          }, undefined, true)
        } catch (err) { setError(err instanceof Error ? err.message : '规则输入无效。') }
      }}>{rule ? '预览规则换版' : '预览新建规则'}</button>
    {rule && rule.review_status === 'draft' && !users.length && <button onClick={() => propose('删除待核规则', model => {
      const key = { type: 'rule', id: rule.rule_id, version: rule.version } as const
      if (references(model, rule).length) throw new GraphEditError('规则仍有挂接。', [key])
      model.rules = model.rules.filter(row => ruleKey(row) !== ruleKey(rule))
      model.scope = removeScopeKeysV2(model.scope, [key])
    }, undefined, true)}>删除待核规则</button>}
  </fieldset>
}

export function ApplicabilityEditor({ draft, disabled, target, initial, context }: {
  draft: DraftV2; disabled: boolean; target: Target; initial?: RuleApplicability; context?: Partial<Context>
}) {
  const { propose } = useEditImpact()
  const [ruleId, setRule] = useState(initial?.rule_ref ?
    objectKeyId({ type: 'rule', ...initial.rule_ref }) : '')
  const [status, setStatus] = useState<RuleApplicability['status']>(initial?.status ?? 'applicable')
  const [condition, setCondition] = useState<Condition>(initial?.condition_key ?? 'body_type')
  const [targetId, setTarget] = useState(objectKeyId(target))
  const [process, setProcess] = useState(initial?.process_section_id ?? context?.process_section_id ?? '')
  const [interval, setInterval] = useState(initial?.production_section_id ?? '')
  const [operation, setOperation] = useState<RuleApplicability['operation']>(initial?.operation ?? context?.operation ?? null)
  const [codes, setCodes] = useState(initial?.step_codes ?? context?.step_codes ?? [])
  const [values, setValues] = useState<RuleValues>({})
  const [result, setResult] = useState<{ value: RulePreviewResponse; fresh: () => boolean }>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const availableTargets: Target[] = [
    ...draft.capabilities.map(row => ({ type: 'capability' as const, id: row.capability_id })),
    ...draft.edges.map(row => ({ type: 'edge' as const, id: row.edge_id })),
    ...draft.purpose_permissions.map(row => ({ type: 'purpose_permission' as const, id: row.edge_id, purpose: row.purpose })),
    ...draft.resources.map(row => ({ type: 'resource' as const, id: row.resource_id, version: row.version })),
    ...draft.production_relations.map(row => ({ type: 'production_relation' as const, id: row.relation_id })),
    ...draft.pvc_oven_modes.map(row => ({ type: 'pvc_oven_mode' as const, id: row.node_id })),
    ...draft.baseline_roles.map(row => ({ type: 'baseline_role' as const, id: row.role_id })),
  ]
  const nextTarget = availableTargets.find(item => objectKeyId(item) === targetId) ?? target
  const rules = draft.rules.filter(rule => rule.source_kind === 'shared' ||
    draft.rule_applicability.some(ra => same(ra.target, nextTarget) && ra.rule_ref?.id === rule.rule_id))
  const chosen = rules.find(rule => ruleKey(rule) === ruleId)
  const keys = draft.rule_applicability.filter(row => same(row.target, target)).map(row => row.applicability_id)

  async function preview() {
    const state = useSession.getState()
    if (!canEdit(state) || state.draft !== draft || state.revision === null || !state.digest || !keys.length) return
    const fresh = () => {
      const now = useSession.getState()
      return now.token === state.token && now.generation === state.generation && now.revision === state.revision &&
        now.digest === state.digest && now.draft === draft && canEdit(now) && !now.conflict
    }
    setBusy(true)
    setResult(undefined)
    setError('')
    try {
      const value = await api.previewRules({ edit: { model_id: draft.model_id, expected_device_sha256: state.digest,
        expected_revision: state.revision, working_copy: draft }, applicability_ids: keys, values })
      if (fresh() && value.revision === state.revision && value.model_id === draft.model_id) setResult({ value, fresh })
    } catch (err) {
      if (fresh()) setError(err instanceof Error ? err.message : '规则示例未取得。')
    } finally { setBusy(false) }
  }
  return <div className="batch3-fields">
    <fieldset disabled={disabled}>
      <legend>{initial ? '维护适用性' : '挂接规则'}</legend>
      {initial && <label>挂接目标<select value={targetId} onChange={e => setTarget(e.target.value)}>
        {availableTargets.map(item => <option key={objectKeyId(item)} value={objectKeyId(item)}>
          {item.type} · {item.id}{'purpose' in item ? ' · ' + item.purpose : 'version' in item ? ' v' + item.version : ''}
        </option>)}</select></label>}
      <label>工段<select value={process} onChange={e => setProcess(e.target.value)}><option value="">未指定</option>
        {draft.process_sections.map(row => <option key={row.section_id} value={row.section_id}>{row.name}</option>)}
      </select></label>
      <label>生产区间<select value={interval} onChange={e => setInterval(e.target.value)}><option value="">未指定</option>
        {draft.production_sections.map(row => <option key={row.production_section_id}>{row.production_section_id}</option>)}
      </select></label>
      <label>作业<select value={operation ?? ''} onChange={e => setOperation((e.target.value || null) as typeof operation)}>
        <option value="">未指定</option>{['spray', 'electrocoat', 'sand', 'dry'].map(op => <option key={op}>{op}</option>)}
      </select></label>
      <label>工序<select multiple value={codes} onChange={e => setCodes(Array.from(e.target.selectedOptions, opt => opt.value as typeof steps[number]))}>
        {steps.map(step => <option key={step}>{step}</option>)}</select></label>
      <label>适用状态<select value={status} onChange={e => setStatus(e.target.value as typeof status)}>
        {Object.entries(statuses).map(([value, text]) => <option key={value} value={value}>{text}</option>)}</select></label>
      <label>规则版本<select value={ruleId} onChange={e => setRule(e.target.value)}><option value="">无引用</option>
        {rules.map(rule => <option key={ruleKey(rule)} value={ruleKey(rule)}>{rule.rule_id} v{rule.version}</option>)}
      </select></label>
      <label>条件键<select disabled={!!chosen} value={chosen ? conditionOf(chosen) : condition}
        onChange={e => setCondition(e.target.value as Condition)}>
        {[...dimensions, ...conditionKeys].map(key => <option key={key}>{key}</option>)}</select></label>
      <button disabled={status === 'applicable' && !chosen} onClick={() => propose('维护规则挂接', model => {
        const id = initial?.applicability_id ?? crypto.randomUUID()
        putApplicability(model, id, { ...(initial ?? reviewFields()), applicability_id: id, target: nextTarget,
          process_section_id: process || null, production_section_id: interval || null, operation, step_codes: codes,
          status, condition_key: chosen ? conditionOf(chosen) : condition,
          rule_ref: chosen ? { id: chosen.rule_id, version: chosen.version } : null })
      }, undefined, true)}>预览规则挂接</button>
      {initial && <button disabled={initial.review_status === 'confirmed'} onClick={() => propose('解除规则挂接',
        model => putApplicability(model, initial.applicability_id, null), undefined, true)}>解除待核挂接</button>}
    </fieldset>
    {keys.length > 0 && <fieldset disabled={disabled || busy}>
      <legend>条件示例</legend>
      {(['body_type', 'color', 'carrier_type'] as const).map(key => <label key={key}>{key}
        <input value={values[key] ?? ''} onChange={e => { setValues({ ...values, [key]: e.target.value || null }); setResult(undefined) }} />
      </label>)}
      <button onClick={() => void preview()}>核对条件示例</button>
      {error && <p role="alert">{error}</p>}
      {result?.fresh() && <div role="status">{results[result.value.result]}<ul>{result.value.conditions.map(row =>
        <li key={row.applicability_id}>{row.applicability_id} · {results[row.result]} · {row.reason}
          {row.missing_fields.length > 0 && ' · 缺少 ' + row.missing_fields.join('、')}
          {row.matched_code && ' · 命中 ' + (typeof row.matched_code === 'string' ? row.matched_code : codesText([row.matched_code]))}
        </li>)}</ul></div>}
    </fieldset>}
  </div>
}
