import { readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Locator, Page, Request } from '@playwright/test'
import type { DraftV2, EditModel } from '../src/contracts.generated'
import { reviewFields } from '../src/model'
import { candidateScope, expect, sha256, test } from './editor-fixture'

const panel = (page: Page) => page.getByRole('dialog', { name: /^(批量核对|核对对象)$/ })
const action = (scope: Page | Locator, name: string | RegExp) => scope.getByRole('button', { name, exact: true })
const item = (scope: Locator, name: RegExp) => scope.getByRole('checkbox', { name })
const row = (scope: Locator, name: RegExp) => scope.locator('.review-v2-item').filter({ has: scope.page().locator('summary').filter({ hasText: name }) })
const nodeB = { type: 'node', id: 'b' } as const
const nodeT = { type: 'node', id: 't' } as const
const mapping = { type: 'mapping', id: 'm' } as const
const edge1 = { type: 'edge', id: 'e1' } as const

test('B2-13 RC13 empty withdrawal preview keeps apply disabled', async ({ page, local }) => {
  await open(page, local.origin)
  const puts = capturePuts(page)
  await page.route(local.origin + '/api/model/validate', async route => {
    const response = await route.fetch()
    if (!operation(route.request(), 'withdraw_keys').length) return route.fulfill({ response })
    await route.fulfill({ response, json: { ...await response.json(), can_save: false, validated_draft: null } })
  })
  await action(await inspectNode(page, 'b'), '撤回确认').click()
  const modal = page.getByRole('dialog', { name: /^撤回确认 · / })
  const preview = page.waitForResponse(response => operation(response.request(), 'withdraw_keys').length > 0)
  await action(modal, '预览撤回').click()
  const result = await preview
  expect(result.status()).toBe(200)
  expect(await result.json()).toMatchObject({ can_save: false, validated_draft: null })
  await expect(action(modal, '预览撤回')).toBeEnabled()
  await expect(action(modal, '取消')).toBeEnabled()
  await expect(action(modal, '撤回并保存')).toBeDisabled()
  await action(modal, '取消').click()
  expect(puts).toEqual([])
  expect((await local.readDraft()).revision).toBe(4)
})

test('B2-13 RC13 withdrawal preview expires when the stored revision advances', async ({ page, local }) => {
  await open(page, local.origin)
  const puts = capturePuts(page)
  await action(await inspectNode(page, 'b'), '撤回确认').click()
  const modal = page.getByRole('dialog', { name: /^撤回确认 · / })
  await action(modal, '预览撤回').click()
  await expect(action(modal, '撤回并保存')).toBeEnabled()
  const updated = await page.request.put(local.origin + '/api/model', {
    headers: { Origin: local.origin, 'X-PSIS-Editor': '1' },
    data: { model_id: 'demo', expected_revision: 4, expected_device_sha256: local.initial.device_sha256,
      working_copy: { ...local.initial, name: '另一个会话已保存' } },
  })
  expect(updated.status()).toBe(200)
  const failed = page.waitForResponse(response => response.request().method() === 'PUT' && response.status() === 409)
  await action(modal, '撤回并保存').click()
  const conflict = await (await failed).json()
  const issue = conflict.issues[0]
  expect(issue).toMatchObject({ code: 'REVISION_CONFLICT', message: expect.stringMatching(/\S/) })
  await expect(action(modal, '取消')).toBeEnabled()
  const status = modal.getByRole('status')
  await expect(status).toHaveText(issue.message)
  await expect(status).toBeVisible()
  await expect(action(modal, '撤回并保存')).toBeDisabled()
  await expect(action(modal, '预览撤回')).toBeDisabled()
  expect(puts).toHaveLength(1)
  expect((await local.readDraft()).nodes[0].review_status).toBe('confirmed')
})

test('B2-16 RC13 withdrawal lost reply is read back with one PUT even after repeated apply', async ({ page, local }) => {
  await open(page, local.origin)
  const puts = capturePuts(page)
  await page.route(local.origin + '/api/model', async route => {
    if (!operation(route.request(), 'withdraw_keys').length) return route.continue()
    const response = await route.fetch()
    expect(response.status()).toBe(200)
    await route.abort()
  })
  await action(await inspectNode(page, 'b'), '撤回确认').click()
  const modal = page.getByRole('dialog', { name: /^撤回确认 · / })
  await action(modal, '预览撤回').click()
  const apply = action(modal, '撤回并保存')
  await expect(apply).toBeEnabled()
  await apply.evaluate(button => { (button as HTMLButtonElement).click(); (button as HTMLButtonElement).click() })
  await expect(page.getByText('撤回结果待核', { exact: true })).toBeVisible()
  await expect(modal).toBeVisible()
  await action(modal, '取消').click()
  await action(page, '查询已存状态').click()
  const checked = page.getByRole('dialog', { name: '核对落盘结果' })
  await expect(checked).toContainText('服务端实际修订 5')
  await expect(checked).toContainText('节点 · b')
  await action(checked, '重新打开实际修订').click()
  await expect(page.locator('.header-model')).toContainText('修订 5')
  expect(puts).toHaveLength(1)
  expect(puts[0].withdraw_keys).toEqual([nodeB])
  expect((await local.readDraft()).nodes[0].review_status).toBe('draft')
})

test('B2-16 RC15 device drift between PUTs stops confirmation after ordinary save', async ({ page, local }) => {
  const draft = await workingCandidate(local.initial, local.draft)
  draft.nodes[1].review_status = 'draft'
  await local.seed(draft)
  await open(page, local.origin)
  const name = page.getByLabel('模型名称')
  await name.fill('先存后漂移')
  await name.press('Tab')
  const puts = capturePuts(page)
  await page.route(local.origin + '/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.continue()
    const reply = await route.fetch()
    expect(reply.status()).toBe(200)
    await writeFile(local.device, Buffer.concat([local.initialDevice, Buffer.from(' ')]))
    await route.fulfill({ response: reply })
  })
  const review = await batch(page)
  await item(review, /节点 · t ·/).check()
  await preview(review)
  await action(review, '保存并确认 1 项').click()
  await expect(review.getByRole('status').filter({ hasText: '确认计划已变化' })).toBeVisible()
  expect(puts).toHaveLength(1)
  expect(puts[0]).not.toHaveProperty('confirm_keys')
  expect(await local.readDraft()).toMatchObject({ revision: 5, name: '先存后漂移' })
  expect((await local.readDraft()).nodes[1].review_status).toBe('draft')
})

test('RC14 discards an older asynchronous validation response after the newer edit', async ({ page, local }) => {
  await open(page, local.origin)
  let releaseOld!: () => void
  let observedOld!: () => void
  const gate = new Promise<void>(resolve => { releaseOld = resolve })
  const oldStarted = new Promise<void>(resolve => { observedOld = resolve })
  const path = local.origin + '/api/model/validate'
  await page.route(path, async route => {
    const body: EditModel = route.request().postDataJSON()
    if (body.working_copy?.name !== '较迟回执') return route.continue()
    const response = await route.fetch()
    const json = await response.json()
    observedOld()
    await gate
    await route.fulfill({ response, json: { ...json, validated_draft: null, can_save: false } })
  })
  const name = page.getByLabel('模型名称')
  const oldResponse = page.waitForResponse(response => response.url() === path &&
    response.request().postDataJSON().working_copy?.name === '较迟回执')
  try {
    await name.fill('较迟回执')
    await name.press('Tab')
    await oldStarted
    const newer = page.waitForResponse(response => response.url() === path &&
      response.request().postDataJSON().working_copy?.name === '最后编辑')
    await name.fill('最后编辑')
    await name.press('Tab')
    expect((await newer).ok()).toBeTruthy()
    await expect(action(page, /^保\s*存$/)).toBeEnabled()
  } finally {
    releaseOld()
  }
  expect(await (await oldResponse).json()).toMatchObject({ validated_draft: null, can_save: false })
  await expect(name).toHaveValue('最后编辑')
  await expect(action(page, /^保\s*存$/)).toBeEnabled()
  await action(page, /^保\s*存$/).click()
  await expect(page.locator('.header-model')).toContainText('修订 5')
  expect((await local.readDraft()).name).toBe('最后编辑')
})

async function open(page: Page, origin: string, id = 'demo') {
  await page.goto(origin)
  await action(page, /^打\s*开$/).click()
  const dialog = page.getByRole('dialog', { name: '打开草稿' })
  await dialog.getByLabel('模型 ID').fill(id)
  await action(dialog, /^应\s*用$/).click()
  await expect(dialog).toBeHidden()
  await expect(page.locator('.header-model')).toContainText('格式 2.0')
}

async function batch(page: Page) {
  await action(page, '批量核对').click()
  return panel(page)
}

async function inspectNode(page: Page, id: string) {
  await page.getByTestId('node:' + id).click()
  return page.getByRole('complementary', { name: '模型检查器' })
}

async function preview(scope: Locator) {
  await action(scope, '预览核对').click()
  await expect(scope.locator('.review-v2-results')).toBeVisible()
}

function capturePuts(page: Page) {
  const puts: EditModel[] = []
  page.on('request', request => {
    if (request.method() === 'PUT' && new URL(request.url()).pathname === '/api/model') puts.push(request.postDataJSON())
  })
  return puts
}

function operation(request: Request, key: 'confirm_keys' | 'withdraw_keys') {
  if (request.method() !== 'PUT' && !request.url().endsWith('/validate')) return []
  return (request.postDataJSON() as EditModel)[key] ?? []
}

async function bytes(path: string) {
  try { return await readFile(path) }
  catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw error
  }
}

async function workingCandidate(draft: DraftV2, path: string) {
  const candidate = candidateScope(structuredClone(draft))
  await writeFile(path, JSON.stringify(candidate))
  return candidate
}

test('RC02/RC04 B2-11 shared metadata, locator exception, save-only and clean full-key confirmation', async ({ page, local }) => {
  const draft = await workingCandidate(local.initial, local.draft)
  for (const target of [draft.nodes[0], draft.mappings[0], draft.edges[0]]) Object.assign(target, reviewFields())
  await writeFile(local.draft, JSON.stringify(draft))
  await open(page, local.origin)
  const puts = capturePuts(page)
  const review = await batch(page)
  await review.getByLabel('区域').selectOption('b')
  await expect(item(review, /节点 · t ·/)).toHaveCount(0)
  for (const label of [/映射 · m$/, /节点 · b ·/, /连线 · e1$/]) await item(review, label).check()
  await review.getByLabel('共用责任人').fill('现场核对人')
  await review.getByLabel('共用生效日期').fill('2026-12-10')
  await action(review, '采用基准工况 demo').click()
  await review.getByLabel('共用证据来源').fill('现场记录')
  await review.getByLabel('共用证据版本或日期').fill('v1')
  await review.getByLabel('共用证据定位').fill('缓存区')
  const edge = row(review, /^连线 · e1 ·/)
  await edge.locator('summary').first().click()
  await edge.getByLabel('对象证据定位覆盖').fill('出车入口')
  await preview(review)
  await expect(review.getByText('拟确认', { exact: true })).toBeVisible()
  await action(review, '仅保存').click()
  await expect(review.getByText('已保存 · 修订 5')).toBeVisible()
  expect(puts[0]).toMatchObject({ expected_revision: 4, working_copy: { scope: draft.scope } })
  expect(puts[0]).not.toHaveProperty('confirm_keys')
  const stored = await local.readDraft()
  expect(stored.edges[0].evidence).toEqual([{ source: '现场记录', version_or_date: 'v1', locator: '出车入口' }])
  expect(stored.nodes[0].evidence).toEqual([{ source: '现场记录', version_or_date: 'v1', locator: '缓存区' }])
  await preview(review)
  await action(review, '确认 3 项').click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 6' })).toBeVisible()
  expect(puts).toHaveLength(2)
  expect(puts[1].confirm_keys).toEqual(expect.arrayContaining([nodeB, mapping, edge1]))
  expect(puts[1].confirm_keys).toHaveLength(3)
  expect(puts[1]).not.toHaveProperty('working_copy')
  expect((await local.readDraft()).scope).toEqual(draft.scope)
  await open(page, local.origin)
  const reopened = await batch(page)
  await expect(reopened.getByLabel('复用已存证据').getByRole('option', { name: /现场记录.*缓存区/ })).toHaveCount(1)
})

test('RC03/RC04 B2-11 clean plan separates eligible, already reviewed, waiting and server-rejected keys', async ({ page, local }) => {
  const draft = await workingCandidate(local.initial, local.draft)
  for (const target of [draft.nodes[0], draft.mappings[0], ...draft.edges]) target.review_status = 'draft'
  draft.edges[1].owner = null
  await writeFile(local.draft, JSON.stringify(draft))
  await open(page, local.origin)
  const puts = capturePuts(page)
  const review = await batch(page)
  for (const label of [/映射 · m$/, /节点 · t ·/, /连线 · e1$/, /连线 · e2$/]) await item(review, label).check()
  await preview(review)
  const sections = review.locator('.review-v2-results section')
  await expect(sections.filter({ hasText: '原已核' })).toContainText('节点 · t')
  await expect(sections.filter({ hasText: '待处理' })).toContainText('连线 · e2')
  await expect(sections.filter({ hasText: '预览未通过' })).toContainText('连线 · e1')
  await expect(sections.filter({ hasText: '可确认' })).toContainText('映射 · m')
  await action(review, '确认 1 项').click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 5' })).toBeVisible()
  for (const label of ['已确认 · 1', '原已核 · 1', '缺项未提交 · 1', '预览未通过 · 1', '服务端未通过 · 0']) {
    await expect(review.getByText(label, { exact: true })).toBeVisible()
  }
  expect(puts).toHaveLength(1)
  expect(puts[0].confirm_keys).toEqual([mapping])
  expect(puts[0]).not.toHaveProperty('working_copy')
  expect((await local.readDraft()).scope).toEqual(draft.scope)
})

test('RC04 B2-11 the second dirty-flow PUT records a partial receipt with disjoint full keys', async ({ page, local }) => {
  const draft = await workingCandidate(local.initial, local.draft)
  draft.nodes[1].review_status = 'draft'
  draft.mappings[0].review_status = 'draft'
  await writeFile(local.draft, JSON.stringify(draft))
  await open(page, local.origin)
  const puts = capturePuts(page)
  const name = page.getByLabel('模型名称')
  await name.fill('部分确认测试')
  await name.press('Tab')
  await page.route(local.origin + '/api/model', async route => {
    const keys = operation(route.request(), 'confirm_keys')
    if (!keys.length) return route.continue()
    expect(keys).toEqual(expect.arrayContaining([mapping, nodeT]))
    expect(keys).toHaveLength(2)
    const response = await route.fetch({ postData: { ...route.request().postDataJSON(), confirm_keys: [nodeT] } })
    expect(response.status()).toBe(200)
    const json = await response.json()
    expect(json.review_result.confirmed_keys).toEqual([nodeT])
    json.review_result.rejected_confirm_keys = [mapping]
    await route.fulfill({ response, json })
  })
  const review = await batch(page)
  await item(review, /映射 · m$/).check()
  await item(review, /节点 · t ·/).check()
  await preview(review)
  await action(review, '保存并确认 2 项').click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 6' })).toBeVisible()
  const receipt = review.getByRole('heading', { name: '确认回执 · 修订 6' }).locator('..')
  await expect(receipt.getByText('已确认 · 1', { exact: true }).locator('..')).toContainText('节点 · t')
  await expect(receipt.getByText('服务端未通过 · 1', { exact: true }).locator('..')).toContainText('映射 · m')
  expect(puts.map(put => put.expected_revision)).toEqual([4, 5])
  expect(puts[0]).not.toHaveProperty('confirm_keys')
  expect(puts[1]).not.toHaveProperty('working_copy')
  const actual = await local.readDraft()
  expect(actual.nodes[1].review_status).toBe('confirmed')
  expect(actual.mappings[0].review_status).toBe('draft')
  expect(actual.scope).toEqual(draft.scope)
})

for (const changeAfterSave of [false, true]) {
  test('RC07/RC14/RC15 B2-11 two-stage confirm ' + (changeAfterSave ? 'stops when the same-size key set changes' : 'submits the exact new-revision key set'), async ({ page, local }) => {
    const draft = await workingCandidate(local.initial, local.draft)
    draft.nodes[1].review_status = 'draft'
    draft.edges[1].review_status = 'draft'
    draft.edges[1].effective_from = '2026-12-31'
    await writeFile(local.draft, JSON.stringify(draft))
    await open(page, local.origin)
    const puts = capturePuts(page)
    const name = page.getByLabel('模型名称')
    await name.fill('保留普通保存')
    await name.press('Tab')
    if (changeAfterSave) {
      await page.route(local.origin + '/api/model/validate', async route => {
        const body = route.request().postDataJSON() as EditModel
        const response = await route.fetch()
        if (body.expected_revision !== 5 || !body.confirm_keys?.length) return route.fulfill({ response })
        const json = await response.json()
        json.review_result.confirmed_keys = [edge1]
        json.review_result.rejected_confirm_keys = [nodeT]
        await route.fulfill({ response, json })
      })
    }
    const review = await batch(page)
    await item(review, /节点 · t ·/).check()
    await preview(review)
    await action(review, '保存并确认 1 项').click()
    if (changeAfterSave) {
      await expect(review.getByRole('status').filter({ hasText: '确认计划已变化' })).toBeVisible()
      expect(puts).toHaveLength(1)
      expect((await local.readDraft()).nodes[1].review_status).toBe('draft')
    } else {
      await expect(review.getByRole('heading', { name: '确认回执 · 修订 6' })).toBeVisible()
      expect(puts).toHaveLength(2)
      expect(puts[1]).toMatchObject({ expected_revision: 5, confirm_keys: [nodeT] })
      expect(puts[1]).not.toHaveProperty('working_copy')
      expect((await local.readDraft()).nodes[1].review_status).toBe('confirmed')
    }
    expect(puts[0]).toMatchObject({ expected_revision: 4, working_copy: { name: '保留普通保存' } })
    expect(puts[0]).not.toHaveProperty('confirm_keys')
    expect(puts[0]).not.toHaveProperty('withdraw_keys')
  })
}

for (const drift of ['unchanged', 'digest', 'assignment'] as const) {
  test('B2-12 UI processes a zero-success confirmation with ' + drift + ' device state', async ({ page, local }) => {
    const draft = await workingCandidate(local.initial, local.draft)
    draft.mappings[0].review_status = 'draft'
    await local.seed(draft)
    const tracked = ['draft.json', 'previous.json', 'revision.counter'].map(file => join(local.directory, file))
    const before = await Promise.all(tracked.map(bytes))
    const endpoint = local.origin + '/api/model?model_id=demo'
    const original = await (await page.request.get(endpoint)).json()
    const oldSha = sha256(local.initialDevice)
    const config = JSON.parse(local.initialDevice.toString())
    const witnesses = { reopened: 0, zeroReceipts: 0 }
    await open(page, local.origin)
    const puts = capturePuts(page)
    await page.route(endpoint, route => {
      witnesses.reopened += 1
      return route.continue()
    })
    await page.route(local.origin + '/api/model', async route => {
      if (route.request().method() !== 'PUT') return route.continue()
      expect(route.request().postDataJSON()).toEqual({
        expected_revision: 4, expected_device_sha256: oldSha, model_id: 'demo', confirm_keys: [mapping],
      })
      if (drift === 'digest') await writeFile(local.device, Buffer.concat([local.initialDevice, Buffer.from(' ')]))
      if (drift === 'assignment') {
        config.config.DEMO.find((point: { tag: string }) => point.tag === 'B').process_area = '归属变更'
        await writeFile(local.device, JSON.stringify(config))
      }
      const current = await (await page.request.get(endpoint)).json()
      if (drift !== 'unchanged') expect(current.needs_reconcile).toBe(true)
      witnesses.zeroReceipts += 1
      await route.fulfill({ json: {
        ...original, needs_reconcile: false,
        working_copy: { ...original.working_copy, name: '零成功回执重审投影' },
        comparison: { ...current.comparison, previous_sha256: oldSha, current_sha256: current.device_sha256 },
        review_result: {
          confirmed_keys: [], rejected_confirm_keys: [mapping], demoted_keys: [], removed_scope_only_keys: [],
          permit_before: current.permits, permit_after: current.permits, issues: [],
        },
      } })
    })
    const review = await batch(page)
    await item(review, /映射 · m$/).check()
    await preview(review)
    await action(review, '确认 1 项').click()
    if (drift === 'unchanged') {
      await expect(review.getByText('本次没有对象获得确认。', { exact: true })).toBeVisible()
      expect(witnesses.reopened).toBe(0)
    } else {
      await expect.poll(() => witnesses.reopened).toBe(1)
      await expect(review).toBeHidden()
      await expect(action(page, '查看设备差异')).toBeVisible()
      await expect(action(page, /^保\s*存$/)).toBeDisabled()
    }
    await expect(page.locator('.header-model')).toContainText('修订 4')
    await expect(page.locator('.header-model')).toContainText(draft.name)
    await expect(page.getByText('确认结果待核', { exact: true })).toHaveCount(0)
    expect(witnesses.zeroReceipts).toBe(1)
    expect(puts).toHaveLength(1)
    expect(await Promise.all(tracked.map(bytes))).toEqual(before)
  })
}

test('RC08/RC09 B2-11 single review, cross-area selection, minimize and session isolation', async ({ page, local }) => {
  const other = { ...structuredClone(local.initial), model_id: 'other', name: '其他模型' }
  await local.seed(other)
  await open(page, local.origin)
  const inspector = await inspectNode(page, 't')
  await action(inspector, '核对对象').click()
  const review = panel(page)
  await expect(item(review, /节点 · t ·/)).toBeChecked()
  await review.getByLabel('区域').selectOption('b')
  await item(review, /节点 · b ·/).check()
  await review.getByLabel('共用责任人').fill('暂存输入')
  await action(review, '暂收').click()
  await action(page, '返回本次核对').click()
  await expect(review.getByLabel('共用责任人')).toHaveValue('暂存输入')
  await expect(review.getByText('已选 2 项', { exact: true })).toBeVisible()
  await open(page, local.origin, other.model_id)
  const next = await batch(page)
  await expect(next.getByLabel('共用责任人')).toHaveValue('')
  await expect(next.getByText('已选 0 项', { exact: true })).toBeVisible()
})

test('RC10/RC11 B2-11 half-filled evidence gates confirmation, complete evidence deduplicates and overrides preserve existing values', async ({ page, local }) => {
  await open(page, local.origin)
  const inspector = await inspectNode(page, 't')
  await action(inspector, '核对对象').click()
  const review = panel(page)
  const detail = row(review, /^节点 · t ·/)
  await review.getByLabel('共用责任人').fill('共用不能覆盖')
  await action(detail, '添加证据').click()
  const extra = detail.locator('[data-evidence-index="1"]')
  await extra.getByLabel('证据来源').fill('半条记录')
  await expect(action(review, '预览核对')).toBeDisabled()
  const old = local.initial.nodes[1].evidence[0]
  await extra.getByLabel('证据来源').fill(old.source)
  await extra.getByLabel('证据版本或日期').fill(old.version_or_date)
  await extra.getByLabel('证据定位').fill(old.locator)
  await expect(action(review, '预览核对')).toBeEnabled()
  await detail.locator('input[data-field="owner"]').fill('显式责任人')
  await preview(review)
  await action(review, '仅保存').click()
  await expect(review.getByText('已保存 · 修订 5')).toBeVisible()
  expect((await local.readDraft()).nodes[1]).toMatchObject({ owner: '显式责任人', evidence: [old] })
})

for (const dirty of [false, true]) {
  test('RC12/RC13 B2-13 ' + (dirty ? 'dirty two-part withdrawal' : 'clean withdrawal') + ' submits one full node key and cascades through the edge and purpose', async ({ page, local }) => {
    await open(page, local.origin)
    const puts = capturePuts(page)
    if (dirty) {
      const name = page.getByLabel('模型名称')
      await name.fill('撤回同时保存')
      await name.press('Tab')
    }
    const inspector = await inspectNode(page, 'b')
    await action(inspector, /撤回确认/).first().click()
    const modal = page.getByRole('dialog', { name: /^撤回确认 · / })
    await action(modal, '预览撤回').click()
    await expect(modal).toContainText('将退回待核')
    await action(modal, '取消').click()
    expect(puts).toEqual([])
    await action(inspector, /撤回确认/).first().click()
    await action(modal, '预览撤回').click()
    await expect(modal.getByRole('heading', { name: dirty ? '此次撤回的附加影响' : '撤回并保存后的影响' })).toBeVisible()
    if (dirty) await expect(modal.getByRole('heading', { name: '已有未存修改的保存影响' })).toBeVisible()
    await action(modal, '撤回并保存').click()
    await expect(page.locator('.header-model')).toContainText('修订 5')
    expect(puts).toHaveLength(1)
    expect(puts[0].withdraw_keys).toEqual([nodeB])
    expect(puts[0]).not.toHaveProperty('confirm_keys')
    if (dirty) expect(puts[0].working_copy).toMatchObject({ name: '撤回同时保存' })
    else expect(puts[0]).not.toHaveProperty('working_copy')
    const stored = await local.readDraft()
    expect(stored.nodes[0]).toMatchObject({ review_status: 'draft', evidence: local.initial.nodes[0].evidence })
    expect(stored.scope.node_ids).toEqual(['t'])
    expect(stored.scope.purpose_keys).toEqual([])
  })
}

test('RC16 permission view gates edits and keeps the stored 2.0 contract untouched', async ({ page, local }) => {
  const before = await readFile(local.draft)
  await open(page, local.origin)
  await action(page, '基准许可图').click()
  for (const name of ['通用', '加工', '暂存', '通过']) await expect(action(page, name)).toBeVisible()
  await action(page, '通过').click()
  await expect(page.getByTestId('canvas')).toHaveAttribute('data-edge-count', '1')
  await expect(action(page, /^保\s*存$/)).toBeDisabled()
  for (const shortcut of ['Control+s', 'Control+z', 'Control+Shift+z', 'Delete']) await page.keyboard.press(shortcut)
  expect(await readFile(local.draft)).toEqual(before)
})
