import { mkdir, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import type { SaveModel } from '../src/contracts.generated'
import { reviewFields } from '../src/model'
import type { Draft } from '../src/model'
import { expect, test } from './editor-fixture'

const batchDialog = (page: Page) => page.getByRole('dialog', { name: '批量核对' })
const singleDialog = (page: Page) => page.getByRole('dialog', { name: /^核对对象 · / })
const withdrawDialog = (page: Page) => page.getByRole('dialog', { name: /^撤回确认 · / })
const rowCard = (dialog: Locator, type: string, id: string) =>
  dialog.locator(`[aria-label="${type} ${id} 核对行"]`)
const header = (page: Page) => page.locator('.header-model')
const canvas = (page: Page) => page.getByRole('region', { name: '工艺画布' }).getByTestId('canvas')

async function openModel(page: Page, origin: string, id: string) {
  await page.goto(origin)
  await page.getByRole('button', { name: /^打\s*开$/ }).click()
  const modal = page.getByRole('dialog', { name: '打开草稿' })
  await modal.getByLabel('模型 ID').fill(id)
  await modal.getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(header(page)).toContainText('修订')
}

async function openBatch(page: Page, origin: string, id: string) {
  await openModel(page, origin, id)
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog = batchDialog(page)
  await expect(dialog).toBeVisible()
  return dialog
}

function candidate(initial: Draft) {
  const draft = structuredClone(initial)
  Object.assign(draft.scope, { purpose: 'candidate', node_ids: [], edge_ids: [], mapping_ids: [] })
  return draft
}

test('RC02/RC04 batch saves shared evidence and locator exception via save-only, then confirms and reuses evidence', async ({ page, local }) => {
  const draft = candidate(local.initial)
  for (const row of [draft.mappings[0], draft.nodes[0], draft.edges[0]]) Object.assign(row, reviewFields())
  await writeFile(local.draft, JSON.stringify(draft))

  await openModel(page, local.origin, draft.model_id)
  await page.getByLabel('模型名称', { exact: true }).fill('批量核对测试模型')
  await page.getByLabel('模型名称', { exact: true }).press('Tab')

  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog = batchDialog(page)
  await expect(dialog).toBeVisible()

  await dialog.getByRole('combobox', { name: '工艺区域', exact: true }).selectOption('b')
  await expect(dialog.getByRole('checkbox', { name: /节点 样例交接/ })).toHaveCount(0)
  await dialog.getByRole('checkbox', { name: /映射 DEMO 缓存区/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()

  await dialog.getByLabel('共用责任人', { exact: true }).fill('现场核对人')
  await dialog.getByLabel('共用生效日期', { exact: true }).fill('2026-12-10')
  await dialog.getByLabel('共用证据来源', { exact: true }).fill('现场记录')
  await dialog.getByLabel('共用证据版本或日期', { exact: true }).fill('2026-12-10')
  await dialog.getByLabel('共用证据定位', { exact: true }).fill('缓存区')

  const e1Row = rowCard(dialog, '连线', 'e1')
  await e1Row.getByRole('button', { name: '修改', exact: true }).click()
  await e1Row.getByLabel('此对象证据定位', { exact: true }).fill('出车入口')
  await expect(e1Row).toContainText('现场记录 · 2026-12-10 · 出车入口')
  await expect(e1Row).toContainText('可确认 · 单独定位')
  await expect(rowCard(dialog, '节点', 'b')).toContainText('可确认 · 使用共用资料')

  await dialog.locator('.review-impact-details summary').click()
  await expect(dialog.getByText('模型名称 · 修改', { exact: true })).toBeVisible()
  expect(await local.readDraft()).toEqual(draft)

  // Save-only first (V0.2 §4.1)
  await expect(dialog.getByRole('button', { name: '保存并确认 3 项', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog.getByText(/已保存修订 5/)).toBeVisible()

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

  // Now draft is clean -> save-only omitted, primary says 确认 3 项
  await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toHaveCount(0)
  await dialog.getByRole('button', { name: '确认 3 项', exact: true }).click()
  await expect(dialog.getByRole('status', { name: '确认回执' })).toContainText('已确认 3 项 · 缺项未提交 0 项 · 服务端未通过 0 项')

  const confirmed = await local.readDraft()
  expect(confirmed.scope).toEqual(saved.scope)
  expect([confirmed.mappings[0], confirmed.nodes[0], confirmed.edges[0]].map(row => row.review_status))
    .toEqual(['confirmed', 'confirmed', 'confirmed'])

  // Reopen & search saved evidence
  const reopened = await openBatch(page, local.origin, draft.model_id)
  await reopened.getByRole('button', { name: '选用证据', exact: true }).click()
  await reopened.getByLabel('搜索本模型已存证据', { exact: true }).fill('现场记录')
  const option = reopened.getByRole('option', { name: /现场记录.*缓存区.*映射.*节点/ })
  const value = await option.getAttribute('value')
  expect(value).toBeTruthy()
  await reopened.getByRole('combobox', { name: '选用已存证据', exact: true }).selectOption(value!)
  await expect(reopened.getByLabel('共用证据定位')).toHaveValue('缓存区')
  expect(await local.readDraft()).toEqual(confirmed)
})

test('RC03 previews missing metadata, late dates, blocked dependencies and protects cancel discard', async ({ page, local }) => {
  const draft = candidate(local.initial)
  Object.assign(draft.mappings[0], { ...reviewFields(), context: '其他工况' })
  Object.assign(draft.nodes[0], { review_status: 'draft', effective_from: '2026-12-30' })
  Object.assign(draft.nodes[1], { review_status: 'draft', binding_status: 'pending' })
  draft.edges[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))

  const dialog = await openBatch(page, local.origin, draft.model_id)
  for (const name of [/映射 DEMO 缓存区/, /节点 样例缓存/, /节点 样例交接/, /连线 .*\be1\b/]) {
    await dialog.getByRole('checkbox', { name }).check()
  }
  await expect(dialog.locator('.review-batch-blockers')).toContainText('缺责任人、缺生效日期、工况不匹配、缺完整证据')
  await expect(dialog.locator('.review-batch-blockers')).toContainText('生效日期晚于基准日期')
  await expect(dialog.locator('.review-batch-blockers')).toContainText('节点待绑定')
  await expect(dialog.locator('.review-batch-blockers')).toContainText('依赖未核')
  await expect(dialog.getByRole('button', { name: /^确认/ })).toBeDisabled()

  // Unapplied input triggers exit discard prompt
  await dialog.getByLabel('共用责任人', { exact: true }).fill('未提交')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  const discard = page.getByRole('dialog', { name: '放弃未应用的核对输入' })
  await expect(discard).toBeVisible()
  await discard.getByRole('button', { name: '继续编辑', exact: true }).click()
  await expect(dialog.getByLabel('共用责任人', { exact: true })).toHaveValue('未提交')

  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await discard.getByRole('button', { name: '放弃输入', exact: true }).click()
  await expect(dialog).toBeHidden()
  expect(await local.readDraft()).toEqual(draft)
})

test('RC04 shows mutually exclusive partial confirmation receipt and persists confirmed objects only', async ({ page, local }) => {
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
    json.issues.push({
      severity: 'review', code: 'REVIEW_REQUIRED', object_type: 'edge', object_id: 'e2',
      path: '/edges/1', message: '服务端要求重新核对此边', suggestion: '定位并检查证据',
    })
    await route.fulfill({ response: reply, json })
  })

  const dialog = await openBatch(page, local.origin, draft.model_id)
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check() // already confirmed -> excluded from attemptedCount
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 缺资料交接/ }).check()
  await expect(dialog.locator('.review-batch-footer')).toContainText('已选 4 = 已核 1 + 预计提交 2 + 待处理 1')

  await dialog.getByRole('button', { name: '确认 2 项', exact: true }).click()
  const receipt = dialog.getByRole('status', { name: '确认回执' })
  await expect(receipt).toContainText(/已确认 1 项 · 缺项未提交 1 项 · 服务端未通过 1 项\s*（本次拟办理 3 项）/)
  await expect(receipt.getByRole('button', { name: /未提交 · 节点 缺资料交接/ })).toBeVisible()
  await expect(receipt).toContainText('REVIEW_REQUIRED · 服务端要求重新核对此边')

  const stored = await local.readDraft()
  expect(stored.edges.map(edge => edge.review_status)).toEqual(['confirmed', 'draft'])
  expect(stored.scope).toEqual(draft.scope)
})

test('RC07/RC15 single-click save-and-confirm sends exact PUT sequence and handles failures and lost replies safely', async ({ page, local }) => {
  const draft = candidate(local.initial)
  draft.mappings[0].review_status = 'draft'
  draft.mappings[0].owner = null
  draft.nodes[0].review_status = 'draft'
  draft.nodes[0].owner = null
  draft.edges[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))

  const puts: { rev: number; hasConfirm: boolean; confirm?: SaveModel['confirm'] }[] = []
  page.on('request', req => {
    if (req.method() === 'PUT' && new URL(req.url()).pathname === '/api/model') {
      const body = req.postDataJSON() as SaveModel
      puts.push({ rev: body.expected_revision, hasConfirm: Boolean(body.confirm), confirm: body.confirm })
    }
  })

  // 1. Dirty path: 保存并确认 2 项 -> exactly 1 ordinary PUT (rev 4) + 1 confirm PUT (rev 5)
  // Rapid double-click must still trigger only 1 chain, and fresh receipt must NOT show 历史回执 until input/selection changes!
  const dialog = await openBatch(page, local.origin, draft.model_id)
  await dialog.getByRole('checkbox', { name: /映射 DEMO 缓存区/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()
  await dialog.getByLabel('共用责任人', { exact: true }).fill('连贯核对人')
  const primary = dialog.getByRole('button', { name: '保存并确认 2 项', exact: true })
  await expect(primary).toBeEnabled()
  await primary.dblclick()
  const receipt = dialog.getByRole('status', { name: '确认回执' })
  await expect(receipt).toContainText('已确认 2 项')
  await expect(receipt).not.toContainText('历史回执')

  expect(puts).toHaveLength(2)
  expect(puts[0]).toMatchObject({ rev: 4, hasConfirm: false })
  expect(puts[1]).toMatchObject({ rev: 5, hasConfirm: true, confirm: { mapping: ['m'], node: ['b'], edge: [] } })

  // Changing selection immediately marks prior receipt as 历史回执 (P1-1!)
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await expect(receipt).toContainText('[修订 6 的历史回执]')
  const confirmClean = dialog.getByRole('button', { name: '确认 1 项', exact: true })
  await expect(confirmClean).toBeEnabled()
  await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toHaveCount(0)
  await confirmClean.click()
  await expect(receipt).toContainText('修订 7 核对结果：已确认 1 项')
  await expect(receipt).not.toContainText('历史回执')
  expect(puts).toHaveLength(3)
  expect(puts[2]).toMatchObject({ rev: 6, hasConfirm: true, confirm: { mapping: [], node: [], edge: ['e1'] } })

  // 3. Step 1 explicit failure -> 0 confirm PUTs, keeps inputs
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  const draft2 = candidate(await local.readDraft())
  draft2.edges[1].review_status = 'draft'
  draft2.edges[1].owner = null
  await writeFile(local.draft, JSON.stringify(draft2))
  const dialog2 = await openBatch(page, local.origin, draft.model_id)
  await dialog2.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await dialog2.getByLabel('共用责任人', { exact: true }).fill('失败保留输入')
  await expect(dialog2.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()

  const beforeFailCount = puts.length
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    await route.fulfill({
      status: 422,
      contentType: 'application/json',
      body: JSON.stringify({
        api_version: 1,
        issues: [{ severity: 'error', code: 'FORMAT_INVALID', object_type: 'model', object_id: null, path: '', message: '模拟第一步失败', suggestion: '' }],
      }),
    })
  }, { times: 1 })
  await dialog2.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog2).toContainText('模拟第一步失败')
  await expect(dialog2.getByLabel('共用责任人', { exact: true })).toHaveValue('失败保留输入')
  expect(puts.length).toBe(beforeFailCount + 1)
  expect(puts.at(-1)?.hasConfirm).toBe(false)

  // 4. Step 2 explicit failure (422) -> Step 1 persists rev 8, UI shows 确认未通过, retry sends ONLY 1 confirm PUT!
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    const body = route.request().postDataJSON() as SaveModel
    if (body.confirm) {
      await route.fulfill({
        status: 422,
        contentType: 'application/json',
        body: JSON.stringify({
          api_version: 1,
          issues: [{ severity: 'error', code: 'REVIEW_REQUIRED', object_type: 'edge', object_id: 'e2', path: '', message: '模拟第二步明确失败', suggestion: '' }],
        }),
      })
      return
    }
    await route.fallback()
  }, { times: 2 })
  const beforeStep2Fail = puts.length
  await dialog2.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog2).toContainText('已保存修订 8，确认未通过')
  expect((await local.readDraft()).revision).toBe(8)
  expect(puts.length).toBe(beforeStep2Fail + 2)
  // Retry on clean draft -> sends ONLY 1 confirm PUT!
  await page.unroute('**/api/model')
  const beforeRetry = puts.length
  await dialog2.getByRole('button', { name: '确认 1 项', exact: true }).click()
  await expect(dialog2.getByRole('status', { name: '确认回执' })).toContainText('已确认 1 项')
  expect(puts.length).toBe(beforeRetry + 1)
  expect(puts.at(-1)?.hasConfirm).toBe(true)

  // 5. Step 1 lost reply -> 0 confirm PUTs, shows 保存结果待核; Step 2 lost reply -> 确认结果待核
  await dialog2.getByRole('button', { name: '取消', exact: true }).click()
  await openModel(page, local.origin, draft.model_id)
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog3 = batchDialog(page)
  await dialog3.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  const e2Row3 = rowCard(dialog3, '连线', 'e2')
  await e2Row3.getByRole('button', { name: '修改', exact: true }).click()
  await e2Row3.getByLabel('责任人', { exact: true }).fill('首步丢回执人')
  await expect(dialog3.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  const beforeLostStep1 = puts.length
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    await route.abort()
  }, { times: 1 })
  await dialog3.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog3).toContainText('保存结果待核')
  expect(puts.length).toBe(beforeLostStep1 + 1)
  expect(puts.at(-1)?.hasConfirm).toBe(false)

  // Resume after verifying rev unchanged on server, then inject Step 2 lost reply
  await page.unroute('**/api/model')
  await dialog3.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('dialog', { name: '放弃未应用的核对输入' }).getByRole('button', { name: '放弃输入', exact: true }).click()
  await page.getByRole('button', { name: '继续编辑', exact: true }).click()
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  await dialog3.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await rowCard(dialog3, '连线', 'e2').getByRole('button', { name: '修改', exact: true }).click()
  await rowCard(dialog3, '连线', 'e2').getByLabel('责任人', { exact: true }).fill('次步丢回执人')
  await expect(dialog3.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    const body = route.request().postDataJSON() as SaveModel
    if (body.confirm) {
      await route.abort()
      return
    }
    await route.fallback()
  })
  await dialog3.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog3).toContainText('确认结果待核')
  const storedAfterStep1 = await local.readDraft()
  expect(storedAfterStep1.revision).toBe(10)
  expect(storedAfterStep1.edges[1].owner).toBe('次步丢回执人')
  expect(storedAfterStep1.edges[1].review_status).toBe('draft')
})

test('RC08 single review supports ungrouped node, multi-evidence, diagnostic focus, and adding/removing dependencies', async ({ page, local }) => {
  const draft = candidate(local.initial)
  draft.nodes[1].review_status = 'draft'
  draft.nodes[1].evidence = [
    { source: '图1', version_or_date: 'v1', locator: 'loc1' },
    { source: '图2', version_or_date: 'v2', locator: 'loc2' },
  ]
  draft.mappings[0].review_status = 'draft'
  draft.nodes[0].review_status = 'draft'
  draft.edges[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))

  await openModel(page, local.origin, draft.model_id)
  // Select ungrouped node t on canvas
  await canvas(page).getByTestId('node:t').click()
  await page.getByRole('button', { name: '核对对象', exact: true }).click()
  const dialog = singleDialog(page)
  await expect(dialog).toBeVisible()
  await expect(dialog).toContainText('节点 样例交接 (t)')
  // Single mode hides region filter & shared form
  await expect(dialog.getByLabel('工艺区域')).toHaveCount(0)
  await expect(dialog.getByLabel('共用责任人')).toHaveCount(0)

  // Edit evidence 2, add evidence 3, remove evidence 1
  const ev2 = dialog.locator('[data-evidence-index="1"]')
  await ev2.getByRole('button', { name: '修改', exact: true }).click()
  await ev2.getByLabel('证据 2 定位').fill('loc2-改')
  await dialog.getByRole('button', { name: '添加证据', exact: true }).click()
  const newEv = dialog.locator('.review-evidence-card').last()
  await newEv.getByLabel('证据 3 来源').fill('图3')
  await newEv.getByLabel('证据 3 版本或日期').fill('v3')
  await newEv.getByLabel('证据 3 定位').fill('loc3')
  await dialog.locator('[data-evidence-index="0"]').getByRole('button', { name: '移除', exact: true }).click()

  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 5')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()

  // Reopen & verify multi-evidence persisted verbatim
  await openModel(page, local.origin, draft.model_id)
  const stored = await local.readDraft()
  expect(stored.nodes[1].evidence).toEqual([
    { source: '图2', version_or_date: 'v2', locator: 'loc2-改' },
    { source: '图3', version_or_date: 'v3', locator: 'loc3' },
  ])

  // Diagnostic entry with /evidence/1/locator expands target evidence & focuses locator without stealing focus on subsequent typing (P1-2!)
  await page.route('**/api/model/validate', async route => {
    const reply = await route.fetch()
    const json = await reply.json()
    json.checklist.issues.push({
      severity: 'review', code: 'EVIDENCE_MISSING', object_type: 'node', object_id: 't',
      path: '/nodes/1/evidence/1/locator', message: '定位待核实', suggestion: '检查证据 2 定位',
    })
    await route.fulfill({ response: reply, json })
  }, { times: 1 })
  await page.getByRole('button', { name: '校验', exact: true }).click()
  const diag = page.getByRole('region', { name: '校验与对账' })
  await diag.getByRole('button', { name: /定位待核实/ }).click()
  const tDiagDialog = singleDialog(page)
  await expect(tDiagDialog).toBeVisible()
  const focusedLoc = tDiagDialog.locator('[data-evidence-index="1"] [data-evidence-field="locator"]')
  await expect(focusedLoc).toBeFocused()
  // Typing into another evidence field must NOT lose focus back to locator!
  const src2 = tDiagDialog.locator('[data-evidence-index="1"] [data-evidence-field="source"]')
  await src2.click()
  await page.keyboard.type('-ok')
  await expect(src2).toBeFocused()
  await expect(src2).toHaveValue('图3-ok')
  await tDiagDialog.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('dialog', { name: '放弃未应用的核对输入' }).getByRole('button', { name: '放弃输入', exact: true }).click()

  // Diagnostic entry opens single review directly for draft edge e1
  await diag.getByRole('button', { name: /REVIEW_REQUIRED.*e1/ }).first().click()
  const edgeSingle = singleDialog(page)
  await expect(edgeSingle).toBeVisible()
  await expect(edgeSingle).toContainText('连线')
  await expect(edgeSingle).toContainText('(e1)')
  await edgeSingle.getByLabel('责任人', { exact: true }).fill('单对象保留人')

  // Add missing dependencies -> lists name, type, ID before confirming, then switches to batch mode keeping e1 input
  await edgeSingle.getByRole('button', { name: '加入本次核对', exact: true }).first().click()
  const depConfirm = edgeSingle.getByRole('region', { name: '确认加入缺失依赖' })
  await expect(depConfirm).toContainText('映射')
  await expect(depConfirm).toContainText('DEMO 缓存区')
  await expect(depConfirm).toContainText('m')
  await expect(depConfirm).toContainText('节点')
  await expect(depConfirm).toContainText('样例缓存')
  await expect(depConfirm).toContainText('b')
  await depConfirm.getByRole('button', { name: '确认加入本次核对', exact: true }).click()
  const switched = batchDialog(page)
  await expect(switched).toBeVisible()
  await expect(rowCard(switched, '连线', 'e1')).toContainText('单对象保留人')
  // Remove added dependency -> original e1 stays visible & missing dep returns
  await rowCard(switched, '映射', 'm').locator('.review-row-actions').getByRole('button', { name: '移除', exact: true }).click()
  await expect(rowCard(switched, '连线', 'e1')).toBeVisible()
  await expect(rowCard(switched, '连线', 'e1')).toContainText('依赖未核')
})

test('RC09 supports ungrouped filter, batch pending select, canvas minimize/return, and cross-model isolation', async ({ page, local }) => {
  const draft = candidate(local.initial)
  draft.nodes[1].review_status = 'draft'
  draft.edges[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))

  // Create a second model in local.root for isolation test
  const otherDir = join(local.root, 'other')
  await mkdir(otherDir, { recursive: true })
  const otherDraft = { ...structuredClone(local.initial), model_id: 'other', name: '另一模型' }
  await writeFile(join(otherDir, 'draft.json'), JSON.stringify(otherDraft))
  await writeFile(join(otherDir, 'revision.counter'), '4')

  const dialog = await openBatch(page, local.origin, draft.model_id)
  await dialog.getByRole('combobox', { name: '工艺区域', exact: true }).selectOption('__ungrouped__')
  await dialog.getByRole('button', { name: '选择本区待核对象', exact: true }).click()
  await expect(dialog).toContainText('本次新增 2 项待核对象，共已选 2 项')

  // Switch filter to group b -> cross-area selection stays checked
  await dialog.getByRole('combobox', { name: '工艺区域', exact: true }).selectOption('b')
  await expect(dialog.getByRole('checkbox', { name: /节点 样例交接.*跨区已选/ })).toBeChecked()

  await dialog.getByLabel('共用责任人', { exact: true }).fill('暂收保留人')
  const e1Row = rowCard(dialog, '连线', 'e1')
  await e1Row.getByRole('button', { name: '修改', exact: true }).click()
  await e1Row.getByRole('button', { name: '在画布查看', exact: true }).click()
  await expect(dialog).toBeHidden()

  // Banner shows 返回本次核对; opening another object from inspector MUST guard minimized batch instead of silently wiping it!
  const returnBtn = page.getByRole('button', { name: '返回本次核对', exact: true })
  await expect(returnBtn).toBeVisible()
  await canvas(page).getByTestId('node:b').click()
  await page.getByRole('button', { name: '核对对象', exact: true }).click()
  const guardModal = page.getByRole('dialog', { name: '处理已暂收的核对批次' })
  await expect(guardModal).toBeVisible()
  await guardModal.getByRole('button', { name: '返回原核对', exact: true }).click()
  await expect(dialog).toBeVisible()
  await expect(dialog.getByLabel('共用责任人', { exact: true })).toHaveValue('暂收保留人')
  await expect(dialog).toContainText('已选 2 项')

  // Uncheck t after editing t -> explicitly edit selected e1 & save -> re-check t restores t's stashed edit; uncheck again triggers exit discard prompt!
  await dialog.getByRole('combobox', { name: '工艺区域', exact: true }).selectOption('')
  const tRow = rowCard(dialog, '节点', 't')
  await tRow.getByRole('button', { name: '修改', exact: true }).click()
  await tRow.getByLabel('责任人', { exact: true }).fill('暂存不丢人A')
  const e1EditRow = rowCard(dialog, '连线', 'e1')
  const e1OpenBtn = e1EditRow.getByRole('button', { name: '修改', exact: true })
  if (await e1OpenBtn.count()) await e1OpenBtn.click()
  await e1EditRow.getByLabel('责任人', { exact: true }).fill('已选保存人B')
  await dialog.getByRole('checkbox', { name: /节点 样例交接/ }).uncheck()
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 5')
  await expect(dialog).not.toContainText('历史回执')
  expect((await local.readDraft()).edges[0].owner).toBe('已选保存人B')
  expect((await local.readDraft()).nodes[1].owner).toBe('示例核对人')
  await dialog.getByRole('checkbox', { name: /节点 样例交接/ }).check()
  await expect(rowCard(dialog, '节点', 't')).toContainText('暂存不丢人A')
  // Uncheck t so ONLY unchecked t has stashed edit -> Cancel must STILL prompt discard!
  await dialog.getByRole('checkbox', { name: /节点 样例交接/ }).uncheck()
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  const discardUnchecked = page.getByRole('dialog', { name: '放弃未应用的核对输入' })
  await expect(discardUnchecked).toBeVisible()
  await discardUnchecked.getByRole('button', { name: '继续编辑', exact: true }).click()
  await dialog.getByRole('checkbox', { name: /节点 样例交接/ }).check()
  await dialog.getByLabel('共用责任人', { exact: true }).fill('暂收保留人')

  // Minimize again and switch model -> triggers discard prompt and isolates inputs
  await rowCard(dialog, '连线', 'e1').getByRole('button', { name: '在画布查看', exact: true }).click()
  await page.getByRole('button', { name: /^打\s*开$/ }).click()
  await page.getByRole('dialog', { name: '打开草稿' }).getByLabel('模型 ID').fill('other')
  await page.getByRole('dialog', { name: '打开草稿' }).getByRole('button', { name: /^应\s*用$/ }).click()
  await page.getByRole('dialog', { name: '处理当前草稿' }).getByRole('button', { name: '放弃并继续', exact: true }).click()
  await expect(header(page)).toContainText('另一模型')
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  await expect(batchDialog(page).getByLabel('共用责任人', { exact: true })).toHaveValue('')
})

test('RC10 verifies evidence boundary rules: blank placeholder, cleared locator, partial block/clear, same-source diff locators', async ({ page, local }) => {
  const draft = candidate(local.initial)
  Object.assign(draft.edges[0], reviewFields())
  Object.assign(draft.edges[1], reviewFields())
  await writeFile(local.draft, JSON.stringify(draft))

  const savedBodies: SaveModel[] = []
  page.on('request', req => {
    if (req.method() === 'PUT' && new URL(req.url()).pathname === '/api/model') {
      savedBodies.push(req.postDataJSON() as SaveModel)
    }
  })

  const dialog = await openBatch(page, local.origin, draft.model_id)
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await dialog.getByLabel('共用责任人', { exact: true }).fill('证据边界人')
  await dialog.getByLabel('共用生效日期', { exact: true }).fill('2026-12-05')

  // Half-filled shared evidence -> blocks submit, clicking 清除此条 unblocks
  await dialog.getByLabel('共用证据来源', { exact: true }).fill('半条总图')
  await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toBeDisabled()
  await expect(dialog).toContainText('缺少版本或日期、定位')
  await dialog.locator('.review-batch-blockers').getByRole('button', { name: '清除此条', exact: true }).first().click()
  await expect(dialog.getByLabel('共用证据来源', { exact: true })).toHaveValue('')
  await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toBeEnabled()

  // Same source, different locators (shared locator stays blank)
  await dialog.getByLabel('共用证据来源', { exact: true }).fill('半条总图')
  await dialog.getByLabel('共用证据版本或日期', { exact: true }).fill('v2')
  const e1Row = rowCard(dialog, '连线', 'e1')
  const e2Row = rowCard(dialog, '连线', 'e2')
  await e1Row.getByRole('button', { name: '修改', exact: true }).click()
  await e1Row.getByLabel('此对象证据定位', { exact: true }).fill('位置1')
  // Add a blank placeholder row on e1 -> must NOT block or enter payload!
  await e1Row.getByRole('button', { name: '添加证据', exact: true }).click()
  await e2Row.getByRole('button', { name: '修改', exact: true }).click()
  await e2Row.getByLabel('此对象证据定位', { exact: true }).fill('位置2')

  // Verify 恢复默认 resets per-object override, then re-enter 位置2
  await e2Row.getByRole('button', { name: '恢复默认', exact: true }).click()
  await expect(e2Row.getByLabel('此对象证据定位', { exact: true })).toHaveValue('')
  await e2Row.getByLabel('此对象证据定位', { exact: true }).fill('位置2')

  // Verify locator clear reverts to inherited shared evidence
  await dialog.getByLabel('共用证据定位', { exact: true }).fill('共用定位')
  await e2Row.getByLabel('此对象证据定位', { exact: true }).fill('')
  await expect(e2Row).toContainText('半条总图 · v2 · 共用定位')
  await e2Row.getByLabel('此对象证据定位', { exact: true }).fill('位置2')
  await dialog.getByLabel('共用证据定位', { exact: true }).fill('')

  await expect(dialog.getByRole('button', { name: '保存并确认 2 项', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 5')

  expect(savedBodies).toHaveLength(1)
  const sent = savedBodies[0].working_copy as unknown as Draft
  expect(sent.edges[0].evidence).toEqual([{ source: '半条总图', version_or_date: 'v2', locator: '位置1' }])
  expect(sent.edges[1].evidence).toEqual([{ source: '半条总图', version_or_date: 'v2', locator: '位置2' }])

  // P1-3: Clearing all 3 fields of an existing evidence shows missing alert + 恢复原值 restores it
  const e1After = rowCard(dialog, '连线', 'e1')
  await e1After.locator('[data-evidence-index="0"]').getByRole('button', { name: '修改', exact: true }).click()
  await e1After.locator('[data-evidence-index="0"] [data-evidence-field="source"]').fill('')
  await e1After.locator('[data-evidence-index="0"] [data-evidence-field="version_or_date"]').fill('')
  await e1After.locator('[data-evidence-index="0"] [data-evidence-field="locator"]').fill('')
  await expect(e1After.locator('[data-evidence-index="0"]')).toContainText('缺少来源、版本或日期、定位')
  await e1After.locator('[data-evidence-index="0"]').getByRole('button', { name: '恢复原值', exact: true }).click()
  await expect(e1After.locator('[data-evidence-index="0"] [data-evidence-field="source"]')).toHaveValue('半条总图')

  // Finding #4: Object with 2 evidences -> editing first evidence to match second deduplicates to 1 record!
  await e1After.getByRole('button', { name: '添加证据', exact: true }).click()
  const addCard = e1After.locator('.review-evidence-card').last()
  await addCard.getByLabel('证据 2 来源').fill('第二图')
  await addCard.getByLabel('证据 2 版本或日期').fill('v9')
  await addCard.getByLabel('证据 2 定位').fill('第二位')
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 6')
  expect((await local.readDraft()).edges[0].evidence).toHaveLength(2)

  const e1Two = rowCard(dialog, '连线', 'e1')
  const editBtn0 = e1Two.locator('[data-evidence-index="0"]').getByRole('button', { name: '修改', exact: true })
  if (await editBtn0.count()) await editBtn0.click()
  await e1Two.locator('[data-evidence-index="0"] [data-evidence-field="source"]').fill('第二图')
  await e1Two.locator('[data-evidence-index="0"] [data-evidence-field="version_or_date"]').fill('v9')
  await e1Two.locator('[data-evidence-index="0"] [data-evidence-field="locator"]').fill('第二位')
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 7')
  expect((await local.readDraft()).edges[0].evidence).toEqual([
    { source: '第二图', version_or_date: 'v9', locator: '第二位' },
  ])
})

test('RC11 verifies preservation rule vs explicit override and disabled button reasons', async ({ page, local }) => {
  await openModel(page, local.origin, local.initial.model_id)
  // Unsaved draft edit + empty selection MUST NOT enable save
  await page.getByLabel('模型名称', { exact: true }).fill('空批次不应保存')
  await page.getByLabel('模型名称', { exact: true }).press('Tab')

  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog = batchDialog(page)
  await expect(dialog.locator('.review-batch-footer')).toContainText('请选择核对对象')
  await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '确认', exact: true })).toBeDisabled()

  // Reload clean model to test preservation rule
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await openModel(page, local.origin, local.initial.model_id)

  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()
  await expect(dialog.locator('.review-batch-footer')).toContainText('所选对象均已核对')
  await expect(dialog.locator('.review-batch-footer')).not.toContainText('缺项列表')

  // Shared owner B against existing 示例核对人 -> preserved, NOT described as identical
  await dialog.getByLabel('共用责任人', { exact: true }).fill('新共用人B')
  await expect(dialog.locator('.review-batch-footer')).toContainText('已有值已保留')
  await expect(dialog.locator('.review-batch-footer')).not.toContainText('与已存值一致')
  const bRow = rowCard(dialog, '节点', 'b')
  await bRow.getByRole('button', { name: '修改此对象', exact: true }).click()
  await bRow.getByRole('button', { name: '使用共用值', exact: true }).click()
  await expect(dialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '仅保存', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 5')
  expect((await local.readDraft()).nodes[0].owner).toBe('新共用人B')
})

test('RC12 previews cascading re-review for m and b, commits only selected targets, and handles pre-existing unsaved edits', async ({ page, local }) => {
  const dialog = await openBatch(page, local.origin, local.initial.model_id)
  await dialog.getByRole('checkbox', { name: /映射 DEMO 缓存区/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()

  const mRow = rowCard(dialog, '映射', 'm')
  await mRow.getByRole('button', { name: '修改', exact: true }).click()
  await mRow.getByLabel('责任人', { exact: true }).fill('改映射责任人')

  // Server preview shows BOTH m and b will reset, confirmable count is 2, scope drops to t
  await expect(dialog.getByRole('button', { name: '保存并确认 2 项', exact: true })).toBeEnabled()
  await expect(dialog.locator('.review-impact-details summary')).toContainText('将退核 2 项')

  // Uncheck b -> only m submitted, b remains draft on disk
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).uncheck()
  await expect(dialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog.getByRole('status', { name: '确认回执' })).toContainText('已确认 1 项')

  const afterM = await local.readDraft()
  expect(afterM.mappings[0].review_status).toBe('confirmed')
  expect(afterM.nodes[0].review_status).toBe('draft')
  expect(afterM.scope.node_ids).toEqual(['t'])

  // Pre-existing unsaved edit on confirmed node t (changing note on not_required node causes server reset) must NOT report all confirmed
  await dialog.getByRole('button', { name: '取消', exact: true }).click()
  await expect(dialog).toBeHidden()
  await canvas(page).getByTestId('node:t').click()
  await expect(page.getByRole('complementary', { name: '模型检查器' })).toContainText('样例交接')
  const noteBox = page.getByRole('textbox', { name: '无需绑定理由', exact: true })
  await noteBox.fill('未存的理由修改')
  await noteBox.press('Tab')
  await page.getByRole('button', { name: '核对对象', exact: true }).click()
  const tDialog = singleDialog(page)
  await expect(tDialog).toContainText('保存后将变为 待核')
  await expect(tDialog.locator('.review-batch-footer')).not.toContainText('所选对象均已核对')
  await expect(tDialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
})

test('RC13 verifies withdraw preview, withdraw-and-save, re-confirm without auto-scope, re-include scope, and b/e1 cases', async ({ page, local }) => {
  // Full SPEC §5 reproducible table on demo rev 4
  await openModel(page, local.origin, local.initial.model_id)
  await canvas(page).getByTestId('node:b').click()
  await page.getByRole('complementary', { name: '模型检查器' }).getByRole('button', { name: /DEMO 缓存区/ }).click()
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()

  const wd = withdrawDialog(page)
  await expect(wd).toBeVisible()
  await expect(wd).toContainText('将退回待核')
  await expect(wd).toContainText('映射 DEMO 缓存区')
  await expect(wd).toContainText('节点 样例缓存')
  await expect(wd).toContainText('将移出确认范围')
  await expect(wd).toContainText('仍为已核')
  await expect(wd).toContainText('将失去许可的连线')
  await expect(wd).toContainText('重新确认后，需另行选择发布范围')
  await expect(wd.getByRole('button', { name: '应用撤回，待保存' })).toHaveCount(0)

  // Cancel leaves rev 4 untouched
  await wd.getByRole('button', { name: '取消', exact: true }).click()
  expect((await local.readDraft()).revision).toBe(4)

  // Reopen & execute 撤回并保存 -> rev 5
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await expect(wd.getByRole('button', { name: '撤回并保存', exact: true })).toBeEnabled()
  await wd.getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(header(page)).toContainText('修订 5')

  const rev5 = await local.readDraft()
  expect(rev5.mappings[0].review_status).toBe('draft')
  expect(rev5.nodes[0].review_status).toBe('draft')
  expect(rev5.nodes[1].review_status).toBe('confirmed')
  expect(rev5.scope).toMatchObject({ purpose: 'confirmed', node_ids: ['t'], mapping_ids: [], edge_ids: [] })
  // Metadata preserved
  expect(rev5.mappings[0].owner).toBe('示例核对人')
  // Server permission graph is empty
  await page.getByRole('button', { name: '基准许可图', exact: true }).click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '0')
  await page.getByRole('button', { name: '物理图', exact: true }).click()

  // Explicitly confirm m and b -> rev 6, scope STILL only t, permitted STILL 0
  await page.getByRole('button', { name: '返回模型属性' }).click()
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog = batchDialog(page)
  await dialog.getByRole('checkbox', { name: /映射 DEMO 缓存区/ }).check()
  await dialog.getByRole('checkbox', { name: /节点 样例缓存/ }).check()
  await dialog.getByRole('button', { name: '确认 2 项', exact: true }).click()
  await expect(dialog.getByRole('status', { name: '确认回执' })).toContainText('已确认 2 项')
  await dialog.getByRole('button', { name: '取消', exact: true }).click()

  const rev6 = await local.readDraft()
  expect(rev6.mappings[0].review_status).toBe('confirmed')
  expect(rev6.nodes[0].review_status).toBe('confirmed')
  expect(rev6.scope).toMatchObject({ node_ids: ['t'], mapping_ids: [], edge_ids: [] })

  // Re-include original scope and save -> rev 7, permitted edge e1 restored
  await page.locator('[data-field=node_ids]').getByRole('checkbox', { name: /样例缓存/ }).check()
  await page.locator('[data-field=mapping_ids]').getByRole('checkbox', { name: /DEMO 缓存区/ }).check()
  await page.locator('[data-field=edge_ids]').getByRole('checkbox', { name: /e1/ }).check()
  await page.locator('[data-field=edge_ids]').getByRole('checkbox', { name: /e2/ }).check()
  await page.getByRole('button', { name: /^保\s*存$/ }).click()
  await expect(header(page)).toContainText('修订 7')
  await page.getByRole('button', { name: '基准许可图', exact: true }).click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '1')
  await page.getByRole('button', { name: '物理图', exact: true }).click()

  // Withdraw node b from rev 7 -> m stays confirmed, scope only t
  await canvas(page).getByTestId('node:b').click()
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await withdrawDialog(page).getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(header(page)).toContainText('修订 8')
  const afterB = await local.readDraft()
  expect(afterB.nodes[0].review_status).toBe('draft')
  expect(afterB.mappings[0].review_status).toBe('confirmed')
  expect(afterB.scope).toMatchObject({ node_ids: ['t'], mapping_ids: [], edge_ids: [] })
})

test('RC13b withdraws edge e1 preserving b/t/m/e2 scope, handles co-existing edits, undo/redo, and lost withdraw reply', async ({ page, local }) => {
  await openModel(page, local.origin, local.initial.model_id)
  await page.getByRole('button', { name: '批量核对', exact: true }).click()
  const dialog = batchDialog(page)
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await rowCard(dialog, '连线', 'e1').getByRole('button', { name: '修改', exact: true }).click()
  await rowCard(dialog, '连线', 'e1').getByRole('button', { name: '在画布查看', exact: true }).click()
  await expect(dialog).toBeHidden()

  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await expect(withdrawDialog(page)).toContainText('将失去许可的连线')
  await withdrawDialog(page).getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(header(page)).toContainText('修订 5')
  const afterE1 = await local.readDraft()
  expect(afterE1.edges[0].review_status).toBe('draft')
  expect(afterE1.scope).toMatchObject({ node_ids: ['b', 't'], mapping_ids: ['m'], edge_ids: ['e2'] })
  await page.getByRole('button', { name: '基准许可图', exact: true }).click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '0')
  await page.getByRole('button', { name: '物理图', exact: true }).click()

  // Co-existing unsaved edit + withdraw + undo must NEVER restore confirmed flag
  await page.getByRole('button', { name: '返回模型属性' }).click()
  await page.getByLabel('模型名称', { exact: true }).fill('撤回并存改名')
  await page.getByLabel('模型名称', { exact: true }).press('Tab')
  await canvas(page).getByTestId('node:t').click()
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  const wdT = withdrawDialog(page)
  await expect(wdT).toContainText('将一并保存的未存修改')
  await expect(wdT).toContainText('模型名称')
  await wdT.getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(header(page)).toContainText('修订 6')
  await page.getByRole('button', { name: '撤销', exact: true }).click()
  await expect(header(page)).toContainText('脱敏交接')
  await expect(page.getByRole('complementary', { name: '模型检查器' })).toContainText('待核')

  // Single review withdraw with unapplied inputs -> 3-way prompt (仅保存 / 放弃输入 / 返回编辑)
  // Opening single review while earlier batch is minimized triggers 暂收保护 modal -> click 放弃原批次并打开
  await canvas(page).getByTestId('node:b').click()
  await page.getByRole('button', { name: '核对对象', exact: true }).click()
  await page.getByRole('dialog', { name: '处理已暂收的核对批次' }).getByRole('button', { name: '放弃原批次并打开', exact: true }).click()
  const bSingle = singleDialog(page)
  await bSingle.getByLabel('责任人', { exact: true }).fill('撤回前未应用输入')
  await bSingle.getByRole('button', { name: '撤回确认', exact: true }).click()
  const threeWay = page.getByRole('dialog', { name: '撤回前处理未应用输入' })
  await expect(threeWay.getByRole('button', { name: '仅保存', exact: true })).toBeVisible()
  await expect(threeWay.getByRole('button', { name: '放弃输入', exact: true })).toBeVisible()
  await expect(threeWay.getByRole('button', { name: '返回编辑', exact: true })).toBeVisible()
  await threeWay.getByRole('button', { name: '返回编辑', exact: true }).click()
  await bSingle.getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('dialog', { name: '放弃未应用的核对输入' }).getByRole('button', { name: '放弃输入', exact: true }).click()
  await expect(bSingle).toBeHidden()

  // Pre-existing unsaved edit already causing reset -> alreadyResetByDraft blocks redundant withdraw!
  await page.getByRole('combobox', { name: '节点类型', exact: true }).selectOption('process')
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await expect(withdrawDialog(page)).toContainText('当前草稿的未存修改已导致此对象在保存后退回待核，无需重复撤回')
  await expect(withdrawDialog(page).getByRole('button', { name: '撤回并保存', exact: true })).toHaveCount(0)
  await withdrawDialog(page).getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '撤销', exact: true }).click()

  // 409 conflict on withdraw -> shows error and leaves rev 6 intact
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    await route.fulfill({
      status: 409,
      contentType: 'application/json',
      body: JSON.stringify({
        api_version: 1,
        issues: [{ severity: 'error', code: 'REVISION_CONFLICT', object_type: 'model', object_id: null, path: '/revision', message: '撤回遇到修订冲突', suggestion: '' }],
        conflict: { model_id: local.initial.model_id, expected_revision: 6, current_revision: 7 },
      }),
    })
  }, { times: 1 })
  await withdrawDialog(page).getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(withdrawDialog(page)).toContainText('撤回遇到修订冲突')
  await withdrawDialog(page).getByRole('button', { name: '取消', exact: true }).click()
  await page.getByRole('button', { name: '校验', exact: true }).click()

  // Lost withdraw reply -> 撤回结果待核
  await page.getByRole('button', { name: '撤回确认', exact: true }).click()
  await page.route('**/api/model', async route => {
    if (route.request().method() === 'PUT') { await route.abort(); return }
    await route.fallback()
  }, { times: 1 })
  await withdrawDialog(page).getByRole('button', { name: '撤回并保存', exact: true }).click()
  await expect(withdrawDialog(page)).toContainText('撤回结果待核')
})

test('RC14 guards against out-of-order previews, null validated_draft, and post-Step-1 same-count different-ID mismatch', async ({ page, local }) => {
  const draft = candidate(local.initial)
  draft.edges[0].review_status = 'draft'
  draft.edges[0].owner = null
  draft.edges[1].review_status = 'draft'
  draft.edges[1].effective_from = '2026-12-31' // invalid date -> only e1 confirmable after filling owner
  await writeFile(local.draft, JSON.stringify(draft))

  // 0. Rapid out-of-order preview with DISTINCT confirmable counts:
  // Slow request has shared effective_from = 2026-12-01 (both e1 valid & e2 still 12-31 -> 1 confirmable),
  // Wait: make e1 draft with owner=null, e2 draft with owner=null & effective_from=2026-12-01 (valid).
  // Slow request sets shared effective_from='2026-12-31' (0 confirmable on e1? Let's vary shared owner: empty=0 vs valid=1!)
  let releaseFirstPreview!: () => void
  const firstPreviewHeld = new Promise<void>(resolve => { releaseFirstPreview = resolve })
  await page.route('**/api/model/validate', async route => {
    const body = route.request().postDataJSON()
    if (body.working_copy.edges[0].owner === '慢响应旧值') {
      const reply = await route.fetch()
      const json = await reply.json()
      // Mutate slow preview so e2 would ALSO look confirmable (2 items) if stale response leaked!
      json.validated_draft.edges[1].effective_from = '2026-12-01'
      await firstPreviewHeld
      await route.fulfill({ response: reply, json })
      return
    }
    if (body.working_copy.edges[0].owner === '触发空校验稿') {
      const reply = await route.fetch()
      const json = await reply.json()
      json.validated_draft = null
      await route.fulfill({ response: reply, json })
      return
    }
    if (body.working_copy.edges[0].owner === '触发旧修订预览') {
      const reply = await route.fetch()
      const json = await reply.json()
      json.revision = 3
      await route.fulfill({ response: reply, json })
      return
    }
    if (body.working_copy.edges[0].owner === '触发设备变更预览') {
      const reply = await route.fetch()
      const json = await reply.json()
      json.device_sha256 = '0'.repeat(64)
      await route.fulfill({ response: reply, json })
      return
    }
    await route.fallback()
  })

  const dialog = await openBatch(page, local.origin, draft.model_id)
  await dialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
  await dialog.getByRole('checkbox', { name: /连线 .*\be2\b/ }).check()
  await dialog.getByLabel('共用责任人', { exact: true }).fill('慢响应旧值')
  await dialog.getByLabel('共用责任人', { exact: true }).fill('快响应新值')
  await expect(dialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  releaseFirstPreview()
  await page.waitForTimeout(150)
  // Stale 2-item response MUST be discarded; latest 1-item count wins!
  await expect(dialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  await expect(dialog.getByRole('button', { name: '保存并确认 2 项', exact: true })).toHaveCount(0)
  expect((await local.readDraft()).edges[0].owner).toBeNull()

  // 1. Inject null validated_draft, stale revision, and changed device_sha256 -> ALL forbid write!
  for (const trigger of ['触发空校验稿', '触发旧修订预览', '触发设备变更预览']) {
    await dialog.getByLabel('共用责任人', { exact: true }).fill(trigger)
    await expect(dialog).toContainText('服务端返回的校验稿为空或与当前修订／设备摘要不一致')
    await expect(dialog.getByRole('button', { name: '仅保存', exact: true })).toBeDisabled()
    await expect(dialog.getByRole('button', { name: '重新校验', exact: true })).toBeVisible()
  }

  // 2. Step 1 returns same-count (1) DIFFERENT ID (e2 valid instead of e1) -> Step 2 MUST NOT fire!
  let confirmPuts = 0
  await page.unroute('**/api/model/validate')
  await page.route('**/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.fallback()
    const body = route.request().postDataJSON() as SaveModel
    if (body.confirm) {
      confirmPuts += 1
      return route.fallback()
    }
    const reply = await route.fetch()
    const json = await reply.json()
    // Mutate Step 1 response so e1 is no longer confirmable and e2 IS confirmable (same count 1, different ID!)
    json.working_copy.edges[0].effective_from = '2026-12-31'
    json.working_copy.edges[1].effective_from = '2026-12-01'
    await route.fulfill({ response: reply, json })
  })

  await dialog.getByLabel('共用责任人', { exact: true }).fill('正常核对人')
  await expect(dialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
  await dialog.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
  await expect(dialog).toContainText('已保存修订 5，确认尚未提交')
  await expect(dialog).toContainText('可确认连线集合变化')
  expect(confirmPuts).toBe(0)

  // 3. Finding #3: Step 1 receipt injects extra edge in scope OR changed scope.as_of -> MUST abort Step 2!
  // Reopen clean model for each injection so mutated client-side scope from iteration 1 does not leak into iteration 2.
  for (const mode of ['extra_edge', 'changed_as_of'] as const) {
    await page.unroute('**/api/model')
    const subDialog = await openBatch(page, local.origin, draft.model_id)
    await subDialog.getByRole('checkbox', { name: /连线 .*\be1\b/ }).check()
    let step2Count = 0
    await page.route('**/api/model', async route => {
      if (route.request().method() !== 'PUT') return route.fallback()
      const body = route.request().postDataJSON() as SaveModel
      if (body.confirm) {
        step2Count += 1
        return route.fallback()
      }
      const reply = await route.fetch()
      const json = await reply.json()
      if (mode === 'extra_edge') json.working_copy.scope.edge_ids = ['e1']
      else json.working_copy.scope.as_of = '2026-12-13'
      await route.fulfill({ response: reply, json })
    })
    const e1Row = rowCard(subDialog, '连线', 'e1')
    await e1Row.getByRole('button', { name: '修改', exact: true }).click()
    await e1Row.getByLabel('责任人', { exact: true }).fill(mode === 'extra_edge' ? '范围增边人' : '基准日改人')
    await expect(subDialog.getByRole('button', { name: '保存并确认 1 项', exact: true })).toBeEnabled()
    await subDialog.getByRole('button', { name: '保存并确认 1 项', exact: true }).click()
    await expect(subDialog).toContainText('确认尚未提交')
    await expect(subDialog).toContainText(mode === 'extra_edge' ? '纳入对象集合与预览不一致' : '基准日期')
    expect(step2Count).toBe(0)
  }
})

test('RC16 permission view hides edit/save/confirm/withdraw and persists no extra schema keys', async ({ page, local }) => {
  await openModel(page, local.origin, local.initial.model_id)
  await canvas(page).getByTestId('node:b').click()
  await expect(page.getByRole('button', { name: '撤回确认', exact: true })).toBeVisible()

  await page.getByRole('button', { name: '基准许可图', exact: true }).click()
  await expect(page.getByRole('button', { name: '撤回确认', exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '删除节点', exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '查看核对资料', exact: true }).click()
  const dialog = singleDialog(page)
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('button', { name: '仅保存' })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: /^确认|^保存并确认/ })).toHaveCount(0)
  await expect(dialog.getByRole('button', { name: '撤回确认' })).toHaveCount(0)
  await expect(dialog.getByLabel('责任人')).toHaveCount(0)
  await dialog.getByRole('button', { name: '取消', exact: true }).click()

  // Verify persisted draft has exact same top-level & object keys as initial schema
  const persisted = await local.readDraft()
  expect(Object.keys(persisted).sort()).toEqual(Object.keys(local.initial).sort())
})
