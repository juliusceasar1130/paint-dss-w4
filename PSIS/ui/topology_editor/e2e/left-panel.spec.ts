import { createHash } from 'node:crypto'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import type { Locator, Page } from '@playwright/test'
import { leftPanelStorageKey } from '../src/uiPanel'
import { blockExternalRequests, expect, test } from './editor-fixture'

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true })
const separator = (page: Page) => page.getByRole('separator', { name: '调整设备面板宽度' })
const directory = (page: Page) => page.getByRole('region', { name: '设备标签', exact: true })
const fold = (page: Page) => button(page, '收起设备目录')
const unfold = (page: Page) => button(page, '展开设备目录')
const diagnostics = (page: Page) => page.getByRole('region', { name: '校验与对账' })
const canvas = (page: Page) => page.getByTestId('canvas')
const header = (page: Page) => page.locator('.header-model')
const diskDigest = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex')

async function open(page: Page, model: string) {
  await button(page, '打开').click()
  const dialog = page.getByRole('dialog').and(page.locator(':not(.ant-zoom-leave)')).filter({ visible: true })
  await dialog.getByLabel('模型 ID').fill(model)
  await dialog.getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(dialog).toBeHidden()
  await expect(header(page)).toContainText('格式 2.0')
}

const stored = (page: Page) => page.evaluate(key => JSON.parse(localStorage.getItem(key) ?? 'null'), leftPanelStorageKey)
const panelWidth = (page: Page) => page.locator('.left-device-panel').evaluate(element => element.getBoundingClientRect().width)
const dimensions = (page: Page) => page.locator('.workspace').evaluate(grid => ({
  workspace: grid.getBoundingClientRect().width,
  canvas: grid.querySelector('.graph-workspace')!.getBoundingClientRect().width,
  inspector: grid.querySelector('.inspector')!.getBoundingClientRect().width,
}))

async function dragStart(page: Page, delta: number) {
  const hit = () => separator(page).evaluate(target => {
    const bounds = target.getBoundingClientRect()
    const x = bounds.x + bounds.width / 2
    const y = bounds.y + 120
    return { x, y, ready: document.elementFromPoint(x, y) === target }
  })
  await expect.poll(async () => (await hit()).ready).toBe(true)
  const { x, y } = await hit()
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + delta, y, { steps: 6 })
}

function viewport(graph: Locator) {
  return graph.locator('.react-flow__viewport').evaluate(element => {
    const matrix = new DOMMatrixReadOnly(getComputedStyle(element).transform)
    return { x: matrix.e, y: matrix.f, zoom: matrix.a }
  })
}

test('LP01 blocked storage keeps the current page usable', async ({ local, page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(window, 'localStorage', { get() { throw new DOMException('Blocked', 'SecurityError') } })
  })
  await page.goto(local.origin)
  await separator(page).press('End')
  await expect.poll(() => panelWidth(page)).toBe(620)
  await fold(page).click()
  await expect.poll(() => panelWidth(page)).toBe(32)
  await unfold(page).click()
  await expect.poll(() => panelWidth(page)).toBe(620)
  await page.reload()
  await expect.poll(() => panelWidth(page)).toBeCloseTo(266.4, 1)
})

test('LP02 resize, capture, clamp and reset', async ({ local, page }) => {
  await page.addInitScript(key => {
    const original = Storage.prototype.setItem
    Storage.prototype.setItem = function (storageKey, value) {
      original.call(this, storageKey, value)
      if (storageKey === key) {
        const root = document.documentElement
        root.dataset.panelWrites = String(Number(root.dataset.panelWrites ?? 0) + 1)
      }
    }
  }, leftPanelStorageKey)
  await page.goto(local.origin)
  const handle = separator(page)
  const original = await panelWidth(page)
  expect(original).toBeCloseTo(266.4, 1)
  await expect(handle).toHaveAttribute('aria-orientation', 'vertical')
  await expect(handle).toHaveAttribute('aria-controls', 'device-directory')
  await expect(handle).toHaveAttribute('aria-valuemin', '220')
  await expect(handle).toHaveAttribute('aria-valuemax', '620')
  await expect(handle).toHaveAttribute('aria-valuenow', String(original))
  expect((await handle.boundingBox())!.width).toBe(6)
  expect(await stored(page)).toBeNull()

  await handle.evaluate(target => target.addEventListener('gotpointercapture', event => {
    if (event instanceof PointerEvent) target.setAttribute('data-captured-pointer', String(event.pointerId))
  }))
  await dragStart(page, 160)
  await expect(handle).toHaveAttribute('data-captured-pointer', /^\d+$/)
  await expect.poll(() => panelWidth(page)).toBeGreaterThan(296)
  expect(await stored(page)).toBeNull()
  await page.mouse.up()
  const widened = await panelWidth(page)
  expect(widened - original).toBeCloseTo(160, 1)
  expect(await stored(page)).toEqual({ width: widened })
  await expect(page.locator('html')).toHaveAttribute('data-panel-writes', '1')

  await page.reload()
  await expect.poll(() => panelWidth(page)).toBe(widened)
  await page.setViewportSize({ width: 820, height: 1040 })
  await expect.poll(() => panelWidth(page)).toBe(296)
  const narrow = await dimensions(page)
  expect(narrow).toMatchObject({ workspace: 820, inspector: 224 })
  expect(narrow.canvas).toBeGreaterThanOrEqual(300)
  await expect(handle).toHaveAttribute('aria-valuemax', '296')
  await expect(handle).toHaveAttribute('aria-valuemin', '205')
  await expect(handle).toHaveAttribute('aria-valuenow', '296')
  expect(await stored(page)).toEqual({ width: widened })
  await handle.press('ArrowRight')
  expect(await stored(page)).toEqual({ width: widened })
  await page.setViewportSize({ width: 1480, height: 1040 })
  await expect.poll(() => panelWidth(page)).toBe(widened)

  for (const cancel of ['pointercancel', 'lostpointercapture']) {
    await handle.evaluate(target => target.addEventListener('gotpointercapture', event => {
      if (event instanceof PointerEvent) target.setAttribute('data-captured-pointer', String(event.pointerId))
    }, { once: true }))
    await dragStart(page, -54)
    await expect.poll(() => panelWidth(page)).toBeLessThan(widened)
    await handle.evaluate((target, eventName) => {
      const pointerId = Number(target.getAttribute('data-captured-pointer'))
      if (eventName === 'pointercancel') target.dispatchEvent(new PointerEvent(eventName, { bubbles: true, pointerId }))
      else target.releasePointerCapture(pointerId)
    }, cancel)
    await page.mouse.up()
    await expect.poll(() => panelWidth(page)).toBe(widened)
    await expect(page.locator('.workspace')).not.toHaveAttribute('data-devices-resizing', 'true')
    expect(await stored(page)).toEqual({ width: widened })
  }
  await expect(page.locator('html')).not.toHaveAttribute('data-panel-writes', /\d+/)

  await handle.press('Enter')
  await expect.poll(() => panelWidth(page)).toBe(original)
  expect(await stored(page)).toEqual({})
  await handle.press('ArrowRight')
  await expect.poll(() => panelWidth(page)).toBeCloseTo(original + 16, 1)
  await handle.press('ArrowLeft')
  await expect.poll(() => panelWidth(page)).toBe(original)
  await handle.press('Home')
  await expect.poll(() => panelWidth(page)).toBe(220)
  await handle.focus()
  for (let step = 0; step < 5; step++) await page.keyboard.press('ArrowRight')
  await expect.poll(() => panelWidth(page)).toBe(300)
  await handle.press('End')
  await expect.poll(() => panelWidth(page)).toBe(620)
  await handle.dblclick({ position: { x: 3, y: 120 } })
  await expect.poll(() => panelWidth(page)).toBe(original)
  expect(await stored(page)).toEqual({})

  await page.setViewportSize({ width: 820, height: 1040 })
  await expect.poll(() => panelWidth(page)).toBe(205)
  await expect(handle).toHaveAttribute('aria-valuenow', '205')
  await handle.press('ArrowLeft')
  expect(await stored(page)).toEqual({})
  await handle.press('ArrowRight')
  await expect.poll(() => panelWidth(page)).toBe(220)
  expect(await stored(page)).toEqual({ width: 220 })
  await handle.press('End')
  await expect(handle).toHaveAttribute('aria-valuenow', '296')
  await handle.press('Enter')
  await expect(handle).toHaveAttribute('aria-valuenow', '205')
})

test('LP03 fold, tab order and shared preference', async ({ browser, context, local, page }) => {
  const config = JSON.parse(local.initialDevice.toString())
  const extra = Array.from({ length: 14 }, (_, index) => ({ tag: `panel-point-${index + 1}`,
    process_area: `panel-label-${String(index + 1).padStart(2, '0')}` }))
  extra.push({ tag: 'panel-point-15', process_area: 'panel-label-14' }, { tag: 'other', process_area: 'panel-label-14' })
  config.config.DEMO.push(...extra)
  const bytes = Buffer.from(JSON.stringify(config))
  const draft = { ...local.initial, device_sha256: diskDigest(bytes),
    device_index: [...local.initial.device_index, ...extra.map(row => ({ ...row, plc: 'DEMO', rb_index: '' }))] }
  await writeFile(local.device, bytes)
  await writeFile(local.draft, JSON.stringify(draft))
  const second = join(local.root, 'panel-second')
  await mkdir(second)
  await writeFile(join(second, 'draft.json'), JSON.stringify({ ...draft, model_id: 'panel-second', name: 'Second panel model' }))
  await writeFile(join(second, 'revision.counter'), String(draft.revision))

  await page.goto(local.origin)
  await open(page, draft.model_id)
  await separator(page).press('End')
  await expect.poll(() => panelWidth(page)).toBe(620)
  const search = directory(page).getByRole('textbox', { name: '搜索设备标签' })
  const plc = directory(page).getByLabel('PLC 筛选')
  await search.fill('panel-label')
  await plc.selectOption('DEMO')
  await button(page, '标签下一页').click()
  const area = button(page, /^panel-label-14/)
  await area.click()
  const pointSearch = directory(page).getByRole('textbox', { name: '搜索滚床' })
  await pointSearch.fill('panel-point')
  await directory(page).getByLabel('滚床每页条数').selectOption('1')
  await button(page, '滚床下一页').click()
  const chosen = directory(page).getByRole('checkbox', { name: '选中滚床 DEMO / panel-point-15' })
  await chosen.check()

  await expect(fold(page)).toHaveAttribute('aria-expanded', 'true')
  await fold(page).press('Space')
  await expect(unfold(page)).toBeFocused()
  await expect(unfold(page)).toHaveAttribute('aria-expanded', 'false')
  await expect(unfold(page)).toHaveAttribute('aria-controls', 'device-directory')
  await expect.poll(() => panelWidth(page)).toBe(32)
  await expect(directory(page)).toHaveCount(0)
  await expect(separator(page)).toHaveCount(0)
  await expect(page.locator('#device-directory')).toBeHidden()
  await page.keyboard.press('Tab')
  expect(await page.evaluate(() => Boolean(document.activeElement?.closest('#device-directory, .device-panel-separator')))).toBe(false)
  await unfold(page).press('Enter')
  await expect(fold(page)).toBeFocused()
  await expect(search).toHaveValue('panel-label')
  await expect(plc).toHaveValue('DEMO')
  await expect(area).toHaveAttribute('aria-expanded', 'true')
  await expect(button(page, '标签上一页')).toBeEnabled()
  await expect(pointSearch).toHaveValue('panel-point')
  await expect(directory(page).getByLabel('滚床每页条数')).toHaveValue('1')
  await expect(button(page, '滚床上一页')).toBeEnabled()
  await expect(chosen).toBeChecked()
  await expect.poll(() => panelWidth(page)).toBe(620)

  await fold(page).click()
  expect(await stored(page)).toEqual({ width: 620, collapsed: true })
  await page.reload()
  await expect(unfold(page)).toBeVisible()
  await open(page, 'panel-second')
  await expect(unfold(page)).toBeVisible()
  await unfold(page).click()
  await expect.poll(() => panelWidth(page)).toBe(620)
  await search.fill('old session query')
  await open(page, draft.model_id)
  await expect(search).toHaveValue('')
  await expect.poll(() => panelWidth(page)).toBe(620)
  expect(await stored(page)).toEqual({ width: 620, collapsed: false })

  const sameOrigin = await context.newPage()
  await sameOrigin.goto(local.origin)
  await expect.poll(() => panelWidth(sameOrigin)).toBe(620)
  await separator(page).press('Home')
  await expect.poll(() => panelWidth(page)).toBe(220)
  await fold(sameOrigin).click()
  expect(await stored(page)).toEqual({ width: 220, collapsed: true })
  await separator(page).press('Enter')
  expect(await stored(sameOrigin)).toEqual({ collapsed: true })
  await sameOrigin.reload()
  await expect(unfold(sameOrigin)).toBeVisible()
  await sameOrigin.close()

  const isolated = await browser.newContext({ viewport: { width: 1480, height: 1040 }, serviceWorkers: 'block' })
  const external = await blockExternalRequests(isolated, local.origin, local.external)
  try {
    const fresh = await isolated.newPage()
    await fresh.goto(local.origin)
    await expect.poll(() => panelWidth(fresh)).toBeCloseTo(266.4, 1)
    await expect(fold(fresh)).toBeVisible()
    expect(await stored(fresh)).toBeNull()
  } finally {
    await isolated.close()
    expect(external).toEqual([])
  }
})

test.describe('LP04 locating and permission', () => {
  test.use({ sample: 'topcoat' })

  test('reveals directory temporarily and preserves the allowed graph', async ({ local, page }) => {
    const config = JSON.parse(local.initialDevice.toString())
    const extra = { tag: 'panel-extra', process_area: 'panel-unassigned' }
    const secondExtra = { tag: 'second-extra', process_area: 'panel-unassigned' }
    config.config.DEMO.push(extra, secondExtra)
    const bytes = Buffer.from(JSON.stringify(config))
    const draft = { ...local.initial, device_sha256: diskDigest(bytes),
      device_index: [...local.initial.device_index, ...[extra, secondExtra].map(point => ({ ...point, plc: 'DEMO', rb_index: '' }))] }
    await writeFile(local.device, bytes)
    await writeFile(local.draft, JSON.stringify(draft))

    await page.goto(local.origin)
    await open(page, draft.model_id)
    await button(page, '基准许可图').click()
    await button(page, '加工').click()
    const graph = canvas(page)
    await expect(graph).toHaveAttribute('data-view', 'permission')
    await expect(graph).toHaveAttribute('data-edge-count', '8')
    const renderedEdges = graph.locator('.react-flow__edge[data-id]')
    const edgeSet = () => renderedEdges.evaluateAll(items => items.map(item => item.getAttribute('data-id')).sort())
    await expect(renderedEdges).toHaveCount(8)
    const edges = await edgeSet()
    expect(new Set(edges).size).toBe(8)
    await fold(page).click()
    await expect(unfold(page)).toBeVisible()
    await diagnostics(page).getByRole('button', { name: /^问题 / }).click()
    await diagnostics(page).getByRole('button', { name: /UNASSIGNED_KEY.*DEMO \/ panel-extra/ }).click()
    await expect(directory(page).locator('.point-row.highlight')).toContainText('DEMO / panel-extra')
    await diagnostics(page).getByRole('button', { name: /^未归属 / }).click()
    await diagnostics(page).getByRole('button', { name: /DEMO \/ second-extra/ }).click()
    await expect(directory(page).locator('.point-row.highlight')).toContainText('DEMO / second-extra')
    await expect(graph).toHaveAttribute('data-view', 'permission')
    await expect.poll(edgeSet).toEqual(edges)
    expect(await stored(page)).toEqual({ collapsed: true })
    await separator(page).press('End')
    await expect.poll(() => panelWidth(page)).toBe(620)
    expect(await stored(page)).toEqual({ width: 620, collapsed: true })
    await expect(button(page, '绑定到节点')).toBeDisabled()
    await expect(button(page, '新建绑定节点')).toBeDisabled()
    await expect(button(page, '标记排除')).toBeDisabled()
    await expect(button(page, '保存')).toBeDisabled()
    await expect(graph).toHaveAttribute('data-view', 'permission')
    await expect(graph).toHaveAttribute('data-edge-count', '8')
    await expect.poll(edgeSet).toEqual(edges)
    await button(page, '许可核验').click()
    await expect(diagnostics(page)).toContainText('加工 · 16 节点 · 8 条连线')

    await open(page, draft.model_id)
    await expect(unfold(page)).toBeVisible()
    config.config.DEMO.push({ tag: 'panel-drift', process_area: 'panel-drifts' })
    await writeFile(local.device, JSON.stringify(config))
    await open(page, draft.model_id)
    await expect(unfold(page)).toBeVisible()
    await button(page, '查看设备差异').click()
    await diagnostics(page).getByRole('button', { name: 'DEMO / panel-drift', exact: true }).click()
    await expect(directory(page).getByRole('heading', { name: '设备对账定位' })).toBeVisible()
    await expect(directory(page).locator('.point-row.highlight')).toContainText('DEMO / panel-drift')
    await expect(directory(page)).toContainText('变更后 panel-drifts')
    expect(await stored(page)).toEqual({ width: 620, collapsed: true })
    await page.reload()
    await expect(unfold(page)).toBeVisible()
    expect(await stored(page)).toEqual({ width: 620, collapsed: true })
  })
})

test('LP05 panel leaves revision, viewport and history intact', async ({ local, page }) => {
  const writes: string[] = []
  page.on('request', request => {
    const path = new URL(request.url()).pathname
    if (path.startsWith('/api/') && request.method() !== 'GET' && path !== '/api/model/validate') {
      writes.push(`${request.method()} ${path}`)
    }
  })
  const before = await readFile(local.draft)
  await page.goto(local.origin)
  await open(page, local.initial.model_id)
  const graph = canvas(page)
  const undo = button(page, '撤销')
  const redo = button(page, '重做')
  const assertRevision = () => expect(header(page)).toContainText(`修订 ${local.initial.revision}`)

  async function workingCopy() {
    const response = page.waitForResponse(result => new URL(result.url()).pathname === '/api/model/validate' && result.ok())
    await button(page, '校验').click()
    return (await response).request().postDataJSON().working_copy
  }

  async function exercisePanel() {
    await dragStart(page, 130)
    await page.mouse.up()
    await expect.poll(() => panelWidth(page)).toBeGreaterThan(390)
    await fold(page).click()
    await expect.poll(() => panelWidth(page)).toBe(32)
    await unfold(page).click()
    await separator(page).press('Enter')
    await expect.poll(() => panelWidth(page)).toBeCloseTo(266.4, 1)
  }

  await expect(graph.getByTestId('node:b')).toBeVisible()
  const initialView = await viewport(graph)
  const clean = await workingCopy()
  await exercisePanel()
  expect(await viewport(graph)).toEqual(initialView)
  expect(await workingCopy()).toEqual(clean)
  await assertRevision()
  await expect(header(page)).toContainText('已保存')
  await expect(button(page, '保存')).toBeDisabled()
  await expect(undo).toBeDisabled()
  await expect(redo).toBeDisabled()

  await button(page, '放大画布').click()
  await expect.poll(async () => (await viewport(graph)).zoom).toBeCloseTo(1.2)
  const zoomed = await viewport(graph)
  await button(page, '平移画布').click()
  const pane = (await graph.locator('.react-flow__pane').boundingBox())!
  const x = pane.x + pane.width * .66
  const y = pane.y + pane.height * .48
  await page.mouse.move(x, y)
  await page.mouse.down()
  await page.mouse.move(x + 52, y + 24, { steps: 7 })
  await page.mouse.up()
  await expect.poll(async () => (await viewport(graph)).x).not.toBe(zoomed.x)
  const panned = await viewport(graph)
  await button(page, '平移画布').click()
  const node = graph.getByTestId('node:b')
  await node.click()
  const name = page.getByRole('textbox', { name: '节点名称', exact: true })
  const initialName = await name.inputValue()
  await name.fill('panel history exercise')
  await name.press('Tab')
  await undo.click()
  await expect(name).toHaveValue(initialName)
  await expect(undo).toBeEnabled()
  await expect(redo).toBeEnabled()
  await expect(header(page)).toContainText('未保存')
  await expect(node).toHaveClass(/\bselected\b/)
  const dirty = await workingCopy()

  await exercisePanel()
  await assertRevision()
  await expect(header(page)).toContainText('未保存')
  await expect(undo).toBeEnabled()
  await expect(redo).toBeEnabled()
  await expect(node).toHaveClass(/\bselected\b/)
  expect(await viewport(graph)).toEqual(panned)
  expect(await workingCopy()).toEqual(dirty)
  await redo.click()
  await expect(name).toHaveValue('panel history exercise')
  await undo.click()
  await expect(name).toHaveValue(initialName)
  await undo.click()
  await expect.poll(() => viewport(graph)).toEqual(zoomed)
  await redo.click()
  await expect.poll(() => viewport(graph)).toEqual(panned)
  expect(await readFile(local.draft)).toEqual(before)
  expect(writes).toEqual([])
})
