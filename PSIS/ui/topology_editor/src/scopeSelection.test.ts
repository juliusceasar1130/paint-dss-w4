import { describe, expect, it } from 'vitest'
import demo from '../../../tests/fixtures/topology/demo_draft.json'
import type { Draft } from './model'
import { publicationObjects, scopeBaselineChange, scopeDependencies, scopeProblems } from './scopeSelection'

const draft = () => structuredClone(demo) as Draft

describe('publication scope selection', () => {
  it('shows crossed areas and the end nodes and mappings required by each edge', () => {
    const model = draft()
    const rows = publicationObjects(model)
    const edge = rows.find(row => row.type === 'edge' && row.id === 'e1')!
    expect(edge).toMatchObject({ crossArea: true, areas: ['b', ''] })
    const incomplete = { ...model.scope, node_ids: ['b'], mapping_ids: [] }
    expect(scopeDependencies(incomplete, edge)).toEqual([
      { type: 'mapping', id: 'm' }, { type: 'node', id: 't' },
    ])
    expect(scopeProblems(incomplete, rows)).toContain(`${edge.label} 需要补齐核对或依赖。`)
    expect(scopeProblems(model.scope, rows)).toEqual([])
  })

  it('identifies missing review information and permits confirmed edges with no route permission', () => {
    const model = draft()
    model.nodes[0].context = '另一工况'
    model.nodes[0].effective_from = '2026-12-31'
    model.edges[0].route_status = 'blocked'
    const rows = publicationObjects(model)
    expect(rows.find(row => row.id === 'b')?.reviewProblems).toEqual(['工况不符', '生效日晚于基准日期'])
    expect(rows.find(row => row.id === 'e1')?.reviewProblems).toEqual([])
    expect(scopeProblems(model.scope, rows)).toHaveLength(1)
    expect(scopeProblems({ ...model.scope, purpose: 'candidate' }, rows)).toEqual([])
  })

  it('warns before changing either baseline field on the same model', () => {
    const saved = draft()
    const working = draft()
    expect(scopeBaselineChange(saved, working)).toBeNull()
    working.scope.context = '切换工况'
    working.scope.as_of = '2026-12-13'
    expect(scopeBaselineChange(saved, working)).toContain('确认范围清空并退为候选')
    expect(scopeBaselineChange(saved, working)).toContain('工况由 demo 改为 切换工况')
    expect(scopeBaselineChange(saved, working)).toContain('基准日期由 2026-12-12 改为 2026-12-13')
    working.model_id = 'other-model'
    expect(scopeBaselineChange(saved, working)).toBeNull()
  })
})
