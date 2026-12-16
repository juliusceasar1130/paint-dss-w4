import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { expect, test } from './editor-fixture'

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
  const close = review.getByRole('button', { name: '取消', exact: true })
  await close.focus()
  await page.keyboard.press('Control+z')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+y')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+Shift+z')
  await expect(title).toHaveText('保留本次草稿改名')
  await page.keyboard.press('Control+s')
  await close.click()
  await page.getByRole('dialog', { name: '放弃未应用的核对输入' }).getByRole('button', { name: '放弃输入', exact: true }).click()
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
  await modal(page).getByRole('checkbox', { name: /^样例交接/ }).uncheck()
  await modal(page).getByLabel('工艺区域').selectOption('@b')
  await modal(page).getByRole('button', { name: '返回发布预检' }).click()
  expect((await local.readDraft()).scope).toEqual(local.initial.scope)
  await modal(page).getByRole('button', { name: '选择发布范围', exact: true }).click()
  await expect(modal(page).getByRole('checkbox', { name: /^样例交接/ })).toBeChecked()
  await modal(page).getByRole('checkbox', { name: /^样例交接/ }).uncheck()
  await modal(page).getByRole('checkbox', { name: /DEMO 缓存区 · m/ }).uncheck()
  await modal(page).getByLabel('工艺区域').selectOption('@b')
  await expect(modal(page).getByRole('checkbox', { name: /^样例交接/ })).toHaveCount(0)
  const cross = modal(page).getByRole('group', { name: /^跨区连线/ })
  const edge = cross.locator('.publication-scope-row').filter({ has: page.getByRole('checkbox', { name: /^e1 ·/ }) })
  await expect(edge).toContainText('缺少依赖')
  await expect(edge).toContainText('样例交接')
  await expect(edge).toContainText('DEMO 缓存区')
  await expect(modal(page).getByRole('button', { name: '应用范围' })).toBeDisabled()
  await edge.getByRole('button', { name: /^加入节点 样例交接/ }).click()
  await edge.getByRole('button', { name: /^加入映射 DEMO 缓存区/ }).click()
  await cross.getByRole('checkbox', { name: /^e2 ·/ }).uncheck()
  await expect(modal(page).getByRole('region', { name: '范围变化' })).toContainText('移除 e2')
  await modal(page).getByRole('button', { name: '应用范围' }).click()
  expect((await local.readDraft()).scope).toEqual(local.initial.scope)
  await modal(page).getByRole('button', { name: '保存并预检' }).click()
  await expect(modal(page)).toContainText('修订 5')
  await expect(modal(page)).toContainText('基准许可 1 条连线')
  expect((await local.readDraft()).scope).toMatchObject({ node_ids: ['b', 't'], mapping_ids: ['m'], edge_ids: ['e1'] })
})

for (const [label, value, change] of [
  ['工况标识', '切换工况', '工况由'],
  ['基准日期', '2026-12-13', '基准日期由'],
] as const) {
  test(`RC05 changing ${label} warns before saving and retains prior evidence after review reset`, async ({ page, local }) => {
    await openModel(page, local.origin, local.initial.model_id)
    const control = page.getByLabel(label, { exact: true })
    await control.fill(value)
    await control.press('Tab')
    await expect(page.getByRole('alert').filter({ hasText: change })).toContainText('确认范围清空并退为候选')
    expect((await local.readDraft()).scope).toEqual(local.initial.scope)
    await save(page).click()
    await expect(page.locator('.header-model')).toContainText('修订 5')
    const draft = await local.readDraft()
    expect(draft.scope).toMatchObject({ purpose: 'candidate', node_ids: [], edge_ids: [], mapping_ids: [] })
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
    expect(preview.permission.edge_ids).toHaveLength(13)
    expect(preview.permission.edge_ids).not.toContain('spray3in')
    expect(preview.permission.edge_ids).not.toContain('buffer2hub')
    await modal(page).getByRole('button', { name: '确认范围发布', exact: true }).click()
    await expect(modal(page).getByRole('region', { name: '冻结发布详情' })).toBeVisible()
    const path = join(local.directory, 'releases', '4.json')
    const bytes = await readFile(path, 'utf8')
    const freeze = JSON.parse(bytes)
    expect(freeze.nodes.map((row: { node_id: string }) => row.node_id)).toContain('spray3')
    expect(freeze.edges.map((row: { edge_id: string }) => row.edge_id)).toEqual(expect.arrayContaining(['spray3in', 'buffer2hub']))
    await modal(page).getByRole('button', { name: '冻结许可图' }).click()
    await expect(modal(page).getByTestId('canvas')).toHaveAttribute('data-edge-count', '13')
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
    await expect(modal(page)).toContainText('基准许可 0 条连线')
    await expect(modal(page).getByRole('button', { name: '确认范围发布', exact: true })).toBeDisabled()
  })
})
