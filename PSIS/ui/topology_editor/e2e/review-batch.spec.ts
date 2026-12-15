import { writeFile } from 'node:fs/promises'
import type { Locator, Page } from '@playwright/test'
import type { SaveModel } from '../src/contracts.generated'
import { reviewFields } from '../src/model'
import type { Draft } from '../src/model'
import { expect, test } from './editor-fixture'

const review = (page: Page) => page.getByRole('dialog', { name: '批量核对' })
const preview = (dialog: Locator, type: string, id: string) => dialog.getByLabel(`${type} ${id} 核对预览`, { exact: true })
const submit = (dialog: Locator) => dialog.getByRole('button', { name: '提交确认', exact: true })

async function openReview(page: Page, origin: string, id: string) {
  await page.goto(origin)
  await page.getByRole('button', { name: /^打\s*开$/ }).click()
  await page.getByRole('dialog').getByLabel('模型 ID').fill(id)
  await page.getByRole('dialog').getByRole('button', { name: /^应\s*用$/ }).click()
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  await expect(review(page)).toBeVisible()
  return review(page)
}

function candidate(initial: Draft) {
  const draft = structuredClone(initial)
  Object.assign(draft.scope, { purpose: 'candidate', node_ids: [], edge_ids: [], mapping_ids: [] })
  return draft
}

test('RC02/RC04 one batch saves shared evidence and a locator exception before confirming its selections', async ({ page, local }) => {
  const draft = candidate(local.initial)
  for (const row of [draft.mappings[0], draft.nodes[0], draft.edges[0]]) Object.assign(row, reviewFields())
  await writeFile(local.draft, JSON.stringify(draft))
  const dialog = await openReview(page, local.origin, draft.model_id)
  await dialog.getByRole('button', { name: '关闭', exact: true }).click()
  await page.getByLabel('模型名称', { exact: true }).fill('批量核对测试模型')
  await page.getByLabel('模型名称', { exact: true }).press('Tab')
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  await dialog.getByText('保存将一并写入 1 项未存修改').click()
  await expect(dialog.getByText('模型名称 · 修改', { exact: true })).toBeVisible()
  await dialog.getByRole('combobox', { name: '工艺区域', exact: true }).selectOption('b')
  await expect(dialog.getByRole('checkbox', { name: /节点 样例交接/ })).toHaveCount(0)
  await dialog.getByRole('checkbox', { name: /映射 DEMO 缓存区/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await expect(dialog.getByRole('checkbox', { name: /节点 样例交接.*已核.*依赖/ })).toBeVisible()

  await dialog.getByLabel('共用责任人', { exact: true }).fill('现场核对人')
  await dialog.getByLabel('共用生效日期', { exact: true }).fill('2026-12-10')
  await dialog.getByLabel('共用证据来源', { exact: true }).fill('现场记录')
  await dialog.getByLabel('共用证据版本或日期', { exact: true }).fill('2026-12-10')
  await dialog.getByLabel('共用证据定位', { exact: true }).fill('缓存区')
  const edge = preview(dialog, '连线', 'e1')
  await edge.getByText('调整此对象', { exact: true }).click()
  await edge.getByLabel('此对象证据定位', { exact: true }).fill('出车入口')
  await expect(edge).toContainText('现场记录 · 2026-12-10 · 出车入口')
  await expect(preview(dialog, '节点', 'b')).toContainText('现场记录 · 2026-12-10 · 缓存区')
  await expect(submit(dialog)).toBeDisabled()
  expect(await local.readDraft()).toEqual(draft)

  await dialog.getByRole('button', { name: '应用到所选并保存', exact: true }).click()
  await expect(dialog.getByText('已保存，待确认', { exact: true })).toBeVisible()
  const saved = await local.readDraft()
  const evidence = { source: '现场记录', version_or_date: '2026-12-10', locator: '缓存区' }
  for (const row of [saved.mappings[0], saved.nodes[0], saved.edges[0]]) {
    expect(row).toMatchObject({ owner: '现场核对人', context: draft.scope.context, effective_from: '2026-12-10', review_status: 'draft' })
  }
  expect(saved.mappings[0].evidence).toEqual([evidence])
  expect(saved.nodes[0].evidence).toEqual([evidence])
  expect(saved.edges[0].evidence).toEqual([{ ...evidence, locator: '出车入口' }])
  expect(saved.name).toBe('批量核对测试模型')
  expect(saved.nodes[1]).toEqual(draft.nodes[1])
  expect(saved.edges[1]).toEqual(draft.edges[1])

  await submit(dialog).click()
  await expect(dialog.getByText('已确认 3 项，待处理 0 项', { exact: true })).toBeVisible()
  const confirmed = await local.readDraft()
  expect(confirmed.scope).toEqual(saved.scope)
  expect([confirmed.mappings[0], confirmed.nodes[0], confirmed.edges[0]].map(row => row.review_status))
    .toEqual(['confirmed', 'confirmed', 'confirmed'])

  const reopened = await openReview(page, local.origin, draft.model_id)
  await reopened.getByLabel('搜索本模型已存证据', { exact: true }).fill('现场记录')
  const option = reopened.getByRole('option', { name: /现场记录.*缓存区.*映射.*节点/ })
  const value = await option.getAttribute('value')
  expect(value).toBeTruthy()
  await reopened.getByRole('combobox', { name: '选用已存证据', exact: true }).selectOption(value!)
  await expect(reopened.getByLabel('共用证据定位')).toHaveValue('缓存区')
  expect(await local.readDraft()).toEqual(confirmed)
})

test('RC03 previews missing metadata, late dates and blocked dependencies and cancels without writes', async ({ page, local }) => {
  const draft = candidate(local.initial)
  Object.assign(draft.mappings[0], { ...reviewFields(), context: '其他工况' })
  Object.assign(draft.nodes[0], { review_status: 'draft', effective_from: '2026-12-30' })
  Object.assign(draft.nodes[1], { review_status: 'draft', binding_status: 'pending' })
  draft.edges[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))
  const dialog = await openReview(page, local.origin, draft.model_id)
  for (const name of [/映射 DEMO 缓存区/, /节点 样例缓存/, /节点 样例交接/, /连线 .*\be1\b/]) {
    await dialog.getByRole('checkbox', { name }).check()
  }
  await expect(preview(dialog, '映射', 'm')).toContainText('缺责任人、缺生效日期、工况不匹配、缺完整证据')
  await expect(preview(dialog, '节点', 'b')).toContainText('生效日期晚于基准日期')
  await expect(preview(dialog, '节点', 't')).toContainText('节点待绑定')
  await expect(preview(dialog, '连线', 'e1')).toContainText('依赖未核')
  await expect(submit(dialog)).toBeDisabled()
  await dialog.getByLabel('共用责任人', { exact: true }).fill('未提交')
  await preview(dialog, '连线', 'e1').getByRole('button', { name: '定位对象' }).click()
  await expect(dialog).not.toBeVisible()
  await expect(page.getByRole('complementary', { name: '模型检查器' })).toContainText('连线 e1')
  expect(await local.readDraft()).toEqual(draft)
})

test('RC04 shows server partial confirmation by object and keeps the successful result persisted', async ({ page, local }) => {
  const draft = candidate(local.initial)
  draft.edges.forEach(edge => { edge.review_status = 'draft' })
  draft.nodes.push({ ...draft.nodes[1], ...reviewFields(), node_id: 'extra', name: '缺资料交接' })
  draft.layout.nodes.extra = { x: 450, y: 20 }
  await writeFile(local.draft, JSON.stringify(draft))
  await page.route('**/api/model', async route => {
    const request = route.request()
    if (request.method() !== 'PUT') return route.fallback()
    const body = request.postDataJSON() as SaveModel
    expect(body.confirm?.edge).toEqual(['e1', 'e2'])
    const reply = await route.fetch({ postData: { ...body, confirm: { ...body.confirm, edge: ['e1'] } } })
    const json = await reply.json()
    json.issues.push({ severity: 'review', code: 'REVIEW_REQUIRED', object_type: 'edge', object_id: 'e2',
      path: '/edges/1', message: '服务端要求重新核对此边', suggestion: '定位并检查证据' })
    await route.fulfill({ response: reply, json })
  })
  const dialog = await openReview(page, local.origin, draft.model_id)
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 缺资料交接/ }).check()
  await expect(dialog.locator('.review-batch-footer')).toContainText('可提交 2 项 · 缺项暂不提交 1 项')
  await submit(dialog).click()
  await expect(dialog.getByText('已确认 1 项，待处理 2 项', { exact: true })).toBeVisible()
  await expect(dialog.getByText('缺项未提交 1 项，服务端未通过 1 项', { exact: true })).toBeVisible()
  await expect(dialog.getByRole('button', { name: '未提交 · 节点 缺资料交接' })).toBeVisible()
  await expect(dialog.getByText(/REVIEW_REQUIRED · 服务端要求重新核对此边/)).toBeVisible()
  await dialog.getByRole('button', { name: /^待处理 · 连线/ }).click()
  await expect(page.getByRole('complementary', { name: '模型检查器' })).toContainText('连线 e2')
  const stored = await local.readDraft()
  expect(stored.edges.map(edge => edge.review_status)).toEqual(['confirmed', 'draft'])
  expect(stored.scope).toEqual(draft.scope)
})
