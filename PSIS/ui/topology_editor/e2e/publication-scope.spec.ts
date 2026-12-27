import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { expect, scopeGroups, test } from './editor-fixture'

const modal = (page: Page) => page.getByRole('dialog').and(page.locator(':not(.ant-zoom-leave)')).filter({ visible: true })
const save = (page: Page) => page.getByRole('button', { name: '保存', exact: true })

async function openModel(page: Page, origin: string, id: string) {
  await page.goto(origin)
  await page.getByRole('button', { name: /^打\s*开$/ }).click()
  await modal(page).getByLabel('模型 ID').fill(id)
  await modal(page).getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(page.locator('.header-model')).toContainText('修订 4')
}

test('review dialog shortcuts leave the underlying draft and undo history untouched', async ({ page, local }) => {
  await openModel(page, local.origin, local.initial.model_id)
  const name = page.getByLabel('模型名称', { exact: true })
  await name.fill('保留本次草稿改名')
  await name.press('Tab')
  await name.fill('可重做的下一次改名')
  await name.press('Tab')
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  const title = page.locator('.header-model strong')
  await expect(title).toHaveText('保留本次草稿改名')
  const writes: string[] = []
  page.on('request', request => {
    if (request.method() === 'PUT') writes.push(new URL(request.url()).pathname)
  })
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const review = page.getByRole('dialog', { name: '批量核对' })
  const owner = review.getByLabel('共用责任人', { exact: true })
  await owner.focus()
  await page.keyboard.insertText('保留在面板中的文字')
  await owner.press('Control+z')
  await expect(owner).toHaveValue('')
  await owner.press('Control+Shift+z')
  await expect(owner).toHaveValue('保留在面板中的文字')
  await owner.press('Control+s')
  await expect(owner).toBeFocused()
  const close = review.getByRole('button', { name: '关闭', exact: true })
  await close.focus()
  await page.keyboard.press('Control+z')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+y')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+Shift+z')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+s')
  await close.click()
  await page.getByRole('dialog', { name: '放弃暂填核对资料？' }).getByRole('button', { name: /^放\s*弃$/ }).click()
  await expect(review).toBeHidden()
  await expect(page.locator('.header-model')).toContainText('未保存')
  expect(writes).toEqual([])
  expect(await local.readDraft()).toEqual(local.initial)
  await page.keyboard.press('Control+y')
  await expect(title).toHaveText('可重做的下一次改名')
  await page.keyboard.press('Control+z')
  await expect(title).toHaveText('保留本次草稿改名')
})

test('RC05 edits the loaded scope with explicit cross-area dependencies and saves the matching preview', async ({ page, local }) => {
  await openModel(page, local.origin, local.initial.model_id)
  await page.getByRole('button', { name: '发布预检', exact: true }).click()
  await modal(page).getByRole('button', { name: '选择发布范围', exact: true }).click()
  const category = (label: string) => modal(page).locator('.scope-category').filter({
    has: page.locator('summary').filter({ hasText: new RegExp(`^${label} · [0-9]+ /`) }),
  })
  const expand = (label: string) => category(label).locator(':scope > summary').click()
  const target = () => category('节点').getByRole('checkbox', { name: /节点 · t · 样例交接/ })
  await expand('节点')
  await target().uncheck()
  await modal(page).getByRole('button', { name: '取消范围选择' }).click()
  expect((await local.readDraft()).scope).toEqual(local.initial.scope)
  await modal(page).getByRole('button', { name: '选择发布范围', exact: true }).click()
  await expect(modal(page).locator('.scope-category')).toHaveCount(13)
  await expand('节点')
  await expect(target()).toBeChecked()
  await target().uncheck()
  await expand('连线')
  const edge = category('连线').locator('.scope-v2-row').filter({
    has: page.getByRole('checkbox', { name: /^连线 · e1/ }),
  })
  await edge.locator('summary', { hasText: /依赖/ }).click()
  await expect(edge).toContainText('节点 · t')
  await expect(modal(page).getByRole('button', { name: '应用范围到草稿' })).toBeDisabled()
  await edge.getByRole('button', { name: '显式选入所缺依赖' }).click()
  await expect(target()).toBeChecked()
  await category('连线').getByRole('checkbox', { name: /^连线 · e2/ }).uncheck()
  await modal(page).getByRole('button', { name: '预览范围' }).click()
  await modal(page).getByRole('button', { name: '应用范围到草稿' }).click()
  expect((await local.readDraft()).scope).toEqual(local.initial.scope)
  await modal(page).getByRole('button', { name: '保存并预检' }).click()
  await expect(modal(page)).toContainText('修订 5')
  await expect(modal(page)).toContainText('通过 · 2 节点 · 1 条连线')
  const stored = (await local.readDraft()).scope
  expect(stored).toMatchObject({ purpose: 'confirmed', context: local.initial.scope.context, edge_ids: ['e1'] })
  for (const field of scopeGroups.filter(field => field !== 'edge_ids')) {
    expect(stored[field].map(value => JSON.stringify(value)).sort(), field)
      .toEqual(local.initial.scope[field].map(value => JSON.stringify(value)).sort())
  }
})

for (const [label, value] of [
  ['基准工况', '切换工况'],
  ['基准日期', '2026-11-30'],
] as const) {
  test(`RC05 changing ${label} warns before saving and retains prior evidence after review reset`, async ({ page, local }) => {
    await openModel(page, local.origin, local.initial.model_id)
    const control = page.getByLabel(label, { exact: true })
    await control.fill(value)
    await control.press('Tab')
    await expect(page.getByRole('alert').filter({ hasText: '基准工况或基准日期已修改' })).toBeVisible()
    expect((await local.readDraft()).scope).toEqual(local.initial.scope)
    await save(page).click()
    await expect(page.locator('.header-model')).toContainText('修订 5')
    const draft = await local.readDraft()
    expect(draft.scope.purpose).toBe('candidate')
    for (const field of scopeGroups) expect(draft.scope[field], field).toEqual([])
    expect(draft.nodes[0]).toMatchObject({ review_status: 'draft', context: local.initial.nodes[0].context,
      evidence: local.initial.nodes[0].evidence })
  })
}

test.describe('RC06 stop and conditional route baseline', () => {
  test.use({ sample: 'topcoat' })

  test('publishes the physical graph and checks the permitted projection of its frozen release', async ({ page, local }) => {
    const permission = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/export/preview')
    await openModel(page, local.origin, local.initial.model_id)
    await page.getByRole('button', { name: '发布预检', exact: true }).click()
    const response = await permission
    expect(response.ok()).toBeTruthy()
    const preview = await response.json()
    expect(preview.can_publish).toBe(true)
    expect(preview.permits.map((view: { edge_ids: string[] }) => view.edge_ids.length)).toEqual([0, 8, 0, 6])
    expect(preview.permits[1].edge_ids).not.toContain('spray3in')
    expect(preview.permits[3].edge_ids).not.toContain('buffer2hub')
    await modal(page).getByRole('button', { name: '确认范围发布', exact: true }).click()
    await expect(modal(page).getByRole('region', { name: '冻结发布详情' })).toBeVisible()
    const path = join(local.directory, 'releases', '4.json')
    const bytes = await readFile(path, 'utf8')
    const freeze = JSON.parse(bytes)
    expect(freeze.nodes.map((row: { node_id: string }) => row.node_id)).toContain('spray3')
    expect(freeze.edges.map((row: { edge_id: string }) => row.edge_id)).toEqual(expect.arrayContaining(['spray3in', 'buffer2hub']))
    await modal(page).getByRole('button', { name: '基准许可图' }).click()
    await modal(page).getByRole('button', { name: '加工', exact: true }).click()
    await expect(modal(page).getByTestId('canvas')).toHaveAttribute('data-edge-count', '8')
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: '查看冻结版', exact: true }).click()
    await modal(page).getByLabel('发布修订').fill('4')
    await modal(page).getByRole('button', { name: '读取冻结版' }).click()
    await expect(modal(page).getByRole('region', { name: '冻结发布详情' })).toContainText('确认范围发布')
    expect(await readFile(path, 'utf8')).toBe(bytes)
  })

  test('blocks publication when the signed stop entrance is incorrectly set to allowed', async ({ page, local }) => {
    local.initial.edges.find(edge => edge.edge_id === 'spray3in')!.route_status = 'allowed'
    await writeFile(local.draft, JSON.stringify(local.initial))
    await openModel(page, local.origin, local.initial.model_id)
    await page.getByRole('button', { name: '发布预检', exact: true }).click()
    await expect(modal(page)).toContainText('BASELINE_CONFLICT')
    await expect(modal(page)).toContainText('加工 · 0 节点 · 0 条连线')
    await expect(modal(page).getByRole('button', { name: '确认范围发布', exact: true })).toBeDisabled()
  })
})
