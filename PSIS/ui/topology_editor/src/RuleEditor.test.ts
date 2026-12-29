import { expect, it } from 'vitest'
import type { DraftV2, RuleApplicability } from './contracts.generated'
import { putApplicability } from './graph'
import { actionFor, replay } from './history'
import { reviewFields } from './model'
import { readFileSync } from 'node:fs'
import { coverageComplement, coverageDescription } from './RuleEditor'

it('compares trimmed combination codes exactly as submitted', () => {
  expect(coverageComplement('body_type_color', 'SUV, black\nSUV, blue', ' SUV,black ')).toEqual(['SUV,blue'])
  expect(coverageComplement('body_type_color', 'SUV, black', 'SUV,black')).toEqual([])
  expect(coverageComplement('body_type_color', 'SUV,', 'SUV,black')).toBeNull()
})

it('keeps unlisted combinations pending when all coverage catalog versions are deselected', () => {
  const coverage = 'SUV, black\nSUV, blue'
  expect(coverageDescription('body_type_color', coverage, 'SUV,black', true)).toBe('覆盖内允许：SUV,blue。域外待核。')
  expect(coverageDescription('body_type_color', coverage, 'SUV,black', false)).toBe('未列明细待核。')
})

it('moves a rule between exact purpose keys as one undoable edit', () => {
  const { freeze: _freeze, published_at: _date, checklist: _checklist, ...raw } =
    JSON.parse(readFileSync(new URL('../../../tests/fixtures/topology/b3-legacy-complete_release.json', import.meta.url), 'utf8'))
  const before: DraftV2 = { ...raw, document_type: 'draft', revision: 2 }
  const id = 'rule-attach-test'
  const row: RuleApplicability = { ...reviewFields(), applicability_id: id, target: { type: 'purpose_permission', id: 'e3', purpose: 'storage' },
    process_section_id: 'sec-other', production_section_id: null, operation: null, step_codes: [],
    condition_key: 'body_type', status: 'pending', rule_ref: null }
  putApplicability(before, id, row)
  const after = structuredClone(before)
  putApplicability(after, id, { ...row, target: { type: 'purpose_permission', id: 'e3', purpose: 'transit' } })
  const uses = (draft: DraftV2) => draft.purpose_permissions.filter(item => item.rule_applicability_ids.includes(id)).map(item => item.purpose)
  const change = actionFor('换绑', before, after)
  expect(uses(after)).toEqual(['transit'])
  expect(uses(replay(after, change, 'before'))).toEqual(['storage'])
  expect(uses(replay(before, change, 'after'))).toEqual(['transit'])
  putApplicability(after, id, null)
  expect(uses(after)).toEqual([])
})
