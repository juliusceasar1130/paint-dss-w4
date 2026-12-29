import type { Page } from '@playwright/test'
import { readFile, writeFile } from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { join } from 'node:path'
import type { DraftV2, DraftState, ReleaseV2, ValidationState } from '../src/contracts.generated'
import { keyLabel } from '../src/ModelViews'
import { expect, test } from './editor-fixture'
import type { LocalModel } from './editor-fixture'

test.use({ catalogPgFixture: true })
const samples = fileURLToPath(new URL('../../../tests/fixtures/topology/', import.meta.url))
const helpers = fileURLToPath(new URL('../../../tests/', import.meta.url))
const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true })
const inspector = (page: Page) => page.getByRole('complementary', { name: '模型检查器' })
const header = (page: Page) => page.locator('.header-model')
const section = (page: Page, name: string) => inspector(page).locator('.property-section').filter({
  has: page.locator('summary').filter({ hasText: new RegExp('^' + name + '$') }),
})

async function open(page: Page, origin: string, id: string) {
  await page.goto(origin)
  await button(page, /^打\s*开$/).click()
  const modal = page.getByRole('dialog', { name: '打开草稿' })
  await modal.getByLabel('模型 ID').fill(id)
  await modal.getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(modal).toBeHidden()
}

async function catalog(page: Page) {
  return expand(page, '清单')
}

async function expand(page: Page, name: string) {
  const panel = section(page, name)
  if (await panel.getAttribute('open') === null) await panel.locator(':scope > summary').click()
  return panel
}

async function applyCatalog(page: Page) {
  await button(page, '预览清单更新').click()
  await button(page, '查看清单更新影响').click()
  const modal = page.getByRole('dialog', { name: /更新清单.*影响预览/ })
  await modal.getByRole('button', { name: '确认应用' }).click()
  await expect(modal).toBeHidden()
}

async function seedBatch3(local: LocalModel, prepare?: (draft: DraftV2) => void) {
  const before = await readFile(join(samples, 'b3-legacy-complete_release.json'))
  const release = JSON.parse(before.toString()) as ReleaseV2
  const { freeze, published_at: _date, checklist, ...source } = release
  const initial: DraftV2 = { ...source, document_type: 'draft', revision: release.revision + 1,
    mappings: source.mappings.map(({ resolved_keys: _resolved, ...mapping }) => mapping) }
  prepare?.(initial)
  const config = execFileSync(local.python, ['-I', '-B', '-c', [
    'import sys', 'sys.path.insert(0, sys.argv[1])',
    'from topology_v2_helpers import make_device_config',
    'sys.stdout.buffer.write(make_device_config([{"tag":"E3-1","process_area":"L3-BUF"}]))',
  ].join('\n'), helpers])
  await writeFile(local.device, config)
  const directory = await local.seed(initial, { releaseBytes: before })
  const path = join(directory, 'draft.json')
  const stored = async () => JSON.parse((await readFile(path)).toString()) as DraftV2
  return { before, release, initial, stored }
}

async function saveAfterUndo(page: Page, label: string) {
  await expect(button(page, '撤销')).toBeDisabled()
  await expect(button(page, '重做')).toBeDisabled()
  const node = page.getByTestId('canvas').getByTestId('node:buf3')
  await node.click()
  const name = page.getByRole('textbox', { name: '节点名称', exact: true })
  const originalName = await name.inputValue()
  await name.fill(label)
  await name.press('Tab')
  await name.fill(label + '撤销')
  await name.press('Tab')
  await button(page, '撤销').click()
  await expect(name).toHaveValue(label)
  const saved = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model' &&
    response.request().method() === 'PUT')
  await button(page, '保存').click()
  const response = await saved
  expect(response.ok()).toBe(true)
  const receipt = await response.json() as DraftState
  await expect(header(page)).toContainText('修订 ' + receipt.revision)
  await expect(button(page, '保存')).toBeDisabled()
  await button(page, '撤销').click()
  await expect(name).toHaveValue(originalName)
  await button(page, '重做').click()
  await expect(name).toHaveValue(label)
  await expect(button(page, '保存')).toBeDisabled()
  await button(page, '返回模型属性').click()
}

test('B3-14 installed editor imports three sources and preserves the old 2.0 release', async ({ local, page }, info) => {
  test.setTimeout(120_000)
  page.setDefaultTimeout(10_000)
  const { before, release, initial, stored } = await seedBatch3(local)
  const archive = local.origin + '/api/model/release?model_id=' + initial.model_id + '&revision=' + release.revision
  const headers = { Origin: local.origin, 'X-PSIS-Editor': '1' }
  const oldProjection = await (await page.request.get(archive, { headers })).json()
  expect(oldProjection.permits).toEqual(release.freeze.permits)
  expect(oldProjection.release_view.freeze.dependency_keys).toEqual(release.freeze.dependency_keys)
  expect(oldProjection.release_view.checklist.issues.map((issue: { code: string }) => issue.code))
    .toEqual(release.checklist.issues.map(issue => issue.code))

  await open(page, local.origin, initial.model_id)
  await expect(page.getByTestId('canvas').first()).toBeVisible()
  await catalog(page)
  await page.getByRole('combobox', { name: '车型清单', exact: true }).selectOption('cat_bt')
  await page.getByRole('combobox', { name: '颜色清单', exact: true }).selectOption('+new')
  await page.getByLabel('新颜色清单 ID').fill('b3-colors')
  await applyCatalog(page)
  await button(page, '撤销').click()
  await expect(button(page, '保存')).toBeDisabled()
  await button(page, '重做').click()
  await button(page, '保存').click()
  await expect(header(page)).toContainText('修订 3')
  expect((await stored()).catalogs.find(cat => cat.catalog_id === 'b3-colors')?.items[0]?.code).toBe('007')

  await open(page, local.origin, initial.model_id)
  await catalog(page)
  await page.getByRole('combobox', { name: '清单来源', exact: true }).selectOption('csv')
  await page.getByRole('combobox', { name: '车型清单', exact: true }).selectOption('cat_bt')
  await page.getByLabel('清单 CSV').setInputFiles({
    name: 'body-types.csv', mimeType: 'text/csv',
    buffer: Buffer.from('kind,code,label\nbody_type,SUV,SUV\nbody_type,MPV,MPV\nbody_type,SEDAN,SEDAN\nbody_type,004,PG model\nbody_type,005,CSV model\n'),
  })
  await applyCatalog(page)
  await button(page, '保存').click()
  await expect(header(page)).toContainText('修订 4')

  await page.getByRole('combobox', { name: '清单来源', exact: true }).selectOption('manual')
  await page.getByLabel('代码', { exact: true }).fill('006')
  await page.getByLabel('显示名', { exact: true }).fill('手工车型')
  await page.getByLabel('证据来源', { exact: true }).fill('离线登记')
  await page.getByLabel('证据版本或日期', { exact: true }).fill('2026-12-28')
  await page.getByLabel('证据定位', { exact: true }).fill('车型/006')
  await applyCatalog(page)
  await button(page, '保存').click()
  await expect(header(page)).toContainText('修订 5')
  expect((await stored()).catalogs.find(cat => cat.catalog_id === 'cat_bt' && cat.version === 4)?.items)
    .toContainEqual({ code: '006', label: '手工车型', source_kind: 'manual', source_missing: false })
  const savedCatalogs = (await stored()).catalogs
  await saveAfterUndo(page, '清单落盘后编辑')
  expect((await stored()).catalogs).toEqual(savedCatalogs)
  await catalog(page)

  const reviewed = { type: 'catalog', id: 'cat_bt', version: 4 } as const
  await inspector(page).getByRole('button', { name: keyLabel(reviewed), exact: true }).click()
  await button(page, '核对资料').click()
  const review = page.getByRole('dialog', { name: /^(批量核对|核对对象)$/ })
  const row = review.locator('.review-v2-item').filter({ hasText: keyLabel(reviewed) }).first()
  if (await row.getAttribute('open') === null) await row.locator(':scope > summary').click()
  await row.locator('input[data-field="owner"]').fill('清单核对人')
  await row.locator('input[data-field="effective_from"]').fill(initial.scope.as_of)
  await row.locator('input[data-field="context"]').fill(initial.scope.context)
  await row.getByRole('button', { name: '添加证据', exact: true }).click()
  await row.getByLabel('证据来源', { exact: true }).fill('离线清单')
  await row.getByLabel('证据版本或日期', { exact: true }).fill(initial.scope.as_of)
  await row.getByLabel('证据定位', { exact: true }).fill('cat_bt/4')
  await review.getByRole('button', { name: '预览核对' }).click()
  await review.getByRole('button', { name: '仅保存' }).click()
  await expect(review.getByText('已保存 · 修订 7')).toBeVisible()
  await review.getByRole('button', { name: '预览核对' }).click()
  await review.getByRole('button', { name: '确认 1 项' }).click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 8' })).toBeVisible()

  await open(page, local.origin, initial.model_id)
  await button(page, '发布预检').click()
  await button(page, '选择发布范围').click()
  const scope = page.getByRole('dialog', { name: '选择发布范围' })
  await scope.locator('.scope-category > summary').filter({ hasText: /^清单 · / }).click()
  await scope.getByRole('checkbox', { name: new RegExp(keyLabel(reviewed)) }).check()
  await button(page, '预览范围').click()
  await button(page, '应用范围到草稿').click()
  await button(page, '保存并预检').click()
  await expect.poll(async () => (await stored()).scope.catalog_refs).toContainEqual({ id: 'cat_bt', version: 4 })

  await open(page, local.origin, initial.model_id)
  await expand(page, '规则')
  const pinned = { type: 'rule', id: 'r_deny_bt', version: 1 } as const
  await inspector(page).getByRole('button', { name: keyLabel(pinned), exact: true }).click()
  await page.getByLabel('代码（每行一个）').fill('SUV\nMPV\nSEDAN')
  await button(page, '预览规则换版').click()
  await button(page, '确认应用').click()
  await button(page, '撤销').click()
  await expect(button(page, '保存')).toBeDisabled()
  await button(page, '重做').click()
  await button(page, '保存').click()
  await expect.poll(async () => (await stored()).rules.filter(rule => rule.rule_id === pinned.id).map(rule => rule.version))
    .toEqual([1, 2])
  await expect.poll(async () => (await stored()).rule_applicability.some(ra => ra.rule_ref?.id === pinned.id && ra.rule_ref.version === 2)).toBe(true)
  const savedRules = (await stored()).rules
  const savedBindings = (await stored()).rule_applicability
  await saveAfterUndo(page, '规则落盘后编辑')
  expect((await stored()).rules).toEqual(savedRules)
  expect((await stored()).rule_applicability).toEqual(savedBindings)

  await open(page, local.origin, initial.model_id)
  await expand(page, '共享资源')
  const resourceKey = { type: 'resource', id: 'res1', version: 1 } as const
  await inspector(page).getByRole('button', { name: keyLabel(resourceKey), exact: true }).click()
  await page.getByRole('combobox', { name: '计量节点', exact: true }).selectOption('buf3')
  await button(page, '预览资源影响').click()
  await button(page, '确认应用').click()
  await button(page, '撤销').click()
  await expect(button(page, '保存')).toBeDisabled()
  await button(page, '重做').click()
  await button(page, '保存').click()
  await expect.poll(async () => (await stored()).resources.find(row => row.resource_id === resourceKey.id))
    .toMatchObject({ version: 2, metering: { node_id: 'buf3' } })
  const meterTargets = (await stored()).purpose_permissions.filter(row => row.resource_refs.some(ref => ref.id === resourceKey.id))
  expect(meterTargets.map(row => [row.edge_id, row.purpose, row.resource_refs[0].version]))
    .toEqual([['e3', 'storage', 2], ['e3', 'transit', 2]])
  const savedResources = (await stored()).resources
  await saveAfterUndo(page, '资源落盘后编辑')
  expect((await stored()).resources).toEqual(savedResources)
  expect((await stored()).purpose_permissions.filter(row => row.resource_refs.some(ref => ref.id === resourceKey.id)))
    .toEqual(meterTargets)

  await open(page, local.origin, initial.model_id)
  await button(page, '查看冻结版').click()
  const frozen = page.getByRole('dialog', { name: '查看冻结版' })
  await frozen.getByLabel('发布修订').fill(String(release.revision))
  await frozen.getByRole('button', { name: '读取冻结版' }).click()
  const download = page.waitForEvent('download')
  await frozen.getByRole('button', { name: '下载冻结 JSON' }).click()
  const destination = info.outputPath('old-release.json')
  await (await download).saveAs(destination)
  expect(await readFile(destination)).toEqual(before)
  expect(await (await page.request.get(archive, { headers })).json()).toEqual(oldProjection)
})

test('B3-14 locates an exact edge and undoes unlink and delete without changing independent permits or exits', async ({ local, page }) => {
  const bindingId = 'b3-undo-binding'
  const ruleId = 'b3-undo-rule'
  const edgeId = 'b3-undo-edge'
  const { initial } = await seedBatch3(local, draft => {
    const rule = draft.rules.find(row => row.rule_id === 'r-all-body_type')!
    const edge = draft.edges.find(row => row.edge_id === 'e3')!
    draft.rules.push({ ...rule, rule_id: ruleId, review_status: 'draft' })
    draft.rule_applicability.push({ ...draft.rule_applicability[0], applicability_id: bindingId, review_status: 'draft',
      target: { type: 'edge', id: edgeId }, rule_ref: { id: ruleId, version: 1 } })
    draft.edges.push({ ...edge, edge_id: edgeId, from_id: 'sand1', to_id: 'buf3', review_status: 'draft',
      route_status: 'unknown', rule_applicability_ids: [bindingId], resource_refs: [],
      production_capability_ids: [], storage_capability_ids: [], transit_capability_ids: [] })
  })
  await open(page, local.origin, initial.model_id)
  const validation = () => page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/model/validate' && response.ok())
  const beforeCheck = validation()
  await button(page, '校验').click()
  const before = await (await beforeCheck).json() as ValidationState
  expect(before.can_save).toBe(true)
  const permits = (result: ValidationState) => result.permits!.filter(view => view.view === 'transit' || view.view === 'storage')
  expect(permits(before).find(view => view.view === 'transit')?.edge_ids).toContain('e3')
  expect(permits(before).find(view => view.view === 'storage')?.storage_exits.length).toBeGreaterThan(0)

  const ruleKey = { type: 'rule', id: ruleId, version: 1 } as const
  const bindingKey = { type: 'rule_applicability', id: bindingId } as const
  const ruleButton = inspector(page).getByRole('button', { name: keyLabel(ruleKey), exact: true })
  const bindingButton = inspector(page).getByRole('button', { name: keyLabel(bindingKey), exact: true })
  await expand(page, '规则')
  await ruleButton.click()
  await inspector(page).getByRole('button', { name: keyLabel({ type: 'edge', id: edgeId }), exact: true }).click()
  await expect(page.getByTestId('canvas').locator(`.react-flow__edge.selected [data-edge-id="${edgeId}"]`)).toBeVisible()

  // Return to the model inspector to choose the exact applicability.
  await button(page, '返回模型属性').click()
  await expand(page, '规则适用性')
  await bindingButton.click()
  const unlinkCheck = validation()
  await button(page, '解除待核挂接').click()
  const unlinked = await (await unlinkCheck).json() as ValidationState
  expect(unlinked.can_save).toBe(true)
  await button(page, '确认应用').click()
  expect(permits(unlinked)).toEqual(permits(before))
  const unlinkDraft = unlinked.validated_draft as DraftV2
  expect(unlinkDraft.rule_applicability.some(row => row.applicability_id === bindingId)).toBe(false)
  expect(unlinkDraft.edges.find(row => row.edge_id === edgeId)?.rule_applicability_ids).not.toContain(bindingId)

  await expand(page, '规则')
  await ruleButton.click()
  await button(page, '删除待核规则').click()
  await button(page, '确认应用').click()
  await expand(page, '规则')
  await expect(ruleButton).toHaveCount(0)
  await button(page, '撤销').click()
  await expect(inspector(page).getByRole('heading', { name: keyLabel(ruleKey), exact: true })).toBeVisible()
  await button(page, '返回模型属性').click()
  await expand(page, '规则')
  await expect(ruleButton).toBeVisible()
  const undoCheck = page.waitForResponse(response => {
    if (new URL(response.url()).pathname !== '/api/model/validate' || !response.ok()) return false
    const body = response.request().postDataJSON() as { working_copy?: DraftV2 }
    return !!body.working_copy?.rule_applicability.some(row => row.applicability_id === bindingId)
  })
  await button(page, '撤销').click()
  const restored = await (await undoCheck).json() as ValidationState
  const restoredDraft = restored.validated_draft as DraftV2
  const beforeDraft = before.validated_draft as DraftV2
  expect(restoredDraft.rules).toEqual(beforeDraft.rules)
  expect(restoredDraft.rule_applicability).toEqual(beforeDraft.rule_applicability)
  expect(restoredDraft.edges).toEqual(beforeDraft.edges)
  expect(permits(restored)).toEqual(permits(before))
  await expect(button(page, '保存')).toBeDisabled()
})

test('B3-14 reads back the stored revision after an extra business rewrite in the save receipt', async ({ local, page }) => {
  const { initial, stored } = await seedBatch3(local)
  await open(page, local.origin, initial.model_id)
  await catalog(page)
  await page.getByRole('combobox', { name: '车型清单', exact: true }).selectOption('cat_bt')
  await page.getByRole('combobox', { name: '颜色清单', exact: true }).selectOption('+new')
  await page.getByLabel('新颜色清单 ID').fill('b3-receipt-colors')
  await applyCatalog(page)
  let writes = 0
  await page.route(url => url.pathname === '/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    writes++
    const actual = await route.fetch()
    expect(actual.ok()).toBe(true)
    const receipt = await actual.json() as DraftState
    const draft = receipt.working_copy as DraftV2
    draft.purpose_permissions.find(row => row.edge_id === 'e3' && row.purpose === 'storage')!.capability_ids = []
    await route.fulfill({ response: actual, json: receipt })
  })
  await button(page, '保存').click()
  await expect(page.getByText('保存结果待核', { exact: true })).toBeVisible()
  await expect(button(page, '保存')).toBeDisabled()
  await expect(button(page, '撤销')).toBeDisabled()
  await page.keyboard.press('Control+s')
  expect(writes).toBe(1)
  const actual = await stored()
  expect(actual.revision).toBe(initial.revision + 1)
  expect(actual.purpose_permissions.find(row => row.edge_id === 'e3' && row.purpose === 'storage')?.capability_ids)
    .toEqual(['cap_b3_stor'])
  const readBack = page.waitForResponse(response => {
    const url = new URL(response.url())
    return url.pathname === '/api/model' && url.searchParams.get('model_id') === initial.model_id &&
      response.request().method() === 'GET'
  })
  await button(page, '查询已存状态').click()
  const reopened = await (await readBack).json() as DraftState
  expect(reopened.revision).toBe(actual.revision)
  expect((reopened.working_copy as DraftV2).purpose_permissions).toEqual(actual.purpose_permissions)
  const check = page.getByRole('dialog', { name: '核对落盘结果' })
  await expect(check.getByText(/服务端实际修订 3/)).toBeVisible()
  await expect(button(page, '保存')).toBeDisabled()
  await check.getByRole('button', { name: '重新打开实际修订' }).click()
  await expect(header(page)).toContainText('修订 3')
  await expect(page.getByText('保存结果待核', { exact: true })).toHaveCount(0)
  expect(writes).toBe(1)
})

test('B3-14 1.0 remains read-only in the installed editor', async ({ local, page }) => {
  await local.seedLegacy()
  await open(page, local.origin, 'demo')
  await expect(header(page)).toContainText('只读')
  await expect(button(page, '保存')).toBeDisabled()
  await expect(button(page, '预览清单更新')).toHaveCount(0)
})
