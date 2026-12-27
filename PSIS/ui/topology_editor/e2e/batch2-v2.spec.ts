import type { Page } from '@playwright/test'
import { mkdir, readFile, rename, stat, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import type { Draft, DraftV2, EditModel, ExportPreview, ObjectKey, PermitView } from '../src/contracts.generated'
import { indexV2 } from '../src/model'
import { keyLabel } from '../src/ModelViews'
import { objectKeyId } from '../src/objectKey'
import { scopeKeysV2 } from '../src/scopeSelection'
import { candidateScope, expect, scopeGroups, sha256, test } from './editor-fixture'

const button = (page: Page, name: string | RegExp) => page.getByRole('button', { name, exact: true })
const header = (page: Page) => page.locator('.header-model')
const canvas = (page: Page) => page.getByTestId('canvas').first()
const inspector = (page: Page) => page.getByRole('complementary', { name: '模型检查器' })
const writeHeaders = (origin: string) => ({ Origin: origin, 'X-PSIS-Editor': '1' })

test('B2-18 replaces storage evidence for multiple objects after changing context', async ({ local, page }, info) => {
  test.setTimeout(90_000)
  await writeFile(local.device, syntheticDevice)
  const initial = local.buildV2(stopBuilder + `
builder.add_catalog("replacement-catalog", 1, "body_type", [
    {"code":"A","label":"Replacement A","source_kind":"source","source_missing":False},
])
builder.add_resource("replacement-meter", 1, "throughput", [{"type":"edge","id":"spray3out"}],
    metering={"kind":"node","node_id":"spray3","edge_ids":[]})
builder.doc["scope"]["catalog_refs"] = [{"id":"replacement-catalog","version":1}]
builder.doc["scope"]["resource_refs"] = [{"id":"replacement-meter","version":1}]
`)
  initial.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
    { edge_ids: ['spray3out'], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
  ]
  const directory = await local.seed(initial)
  await open(page, local.origin, initial.model_id)
  const oldPreview = await exportPreview(page)
  await publishAndReplay(page, local.origin, initial, directory, info.outputPath('old-context.json'), oldPreview)
  await open(page, local.origin, initial.model_id)
  const context = inspector(page).getByLabel('基准工况')
  await context.fill('replacement-context')
  await context.press('Tab')
  await button(page, /^保\s*存$/).click()
  await expect(header(page)).toContainText('修订 2')
  const draftPath = join(directory, 'draft.json')
  const demoted = JSON.parse(await readFile(draftPath, 'utf8')) as DraftV2
  assertEmptyScope(demoted)

  const required = scopeKeysV2(initial.scope)
  const index = indexV2(demoted)
  for (const row of index.values()) expect(row.row.review_status).toBe('draft')
  await button(page, '批量核对').click()
  const review = page.getByRole('dialog', { name: /^(批量核对|核对对象)$/ })
  for (const key of required) {
    const label = keyLabel(key)
    await review.locator('.review-object-list label').filter({ hasText: label }).getByRole('checkbox').check()
  }
  for (const key of required) {
    const label = keyLabel(key)
    const row = review.locator('.review-v2-item').filter({
      has: page.locator('summary').filter({ hasText: label + ' · 待核' }),
    })
    await row.locator(':scope > summary').click()
    await row.locator('input[data-field="owner"]').fill('替代工况核对人')
    await row.locator('input[data-field="effective_from"]').fill('2026-12-21')
    await row.locator('input[data-field="context"]').fill('replacement-context')
    await row.getByLabel('证据来源', { exact: true }).fill('替代工况实物清单')
    await row.getByLabel('证据版本或日期', { exact: true }).fill('2026-12-21')
    await row.getByLabel('证据定位', { exact: true }).fill(key.type + '/' + key.id)
  }
  const requests: EditModel[] = []
  page.on('request', request => {
    if (request.method() === 'PUT' && request.url() === local.origin + '/api/model') requests.push(request.postDataJSON())
  })
  const reviewAction = (name: string) => review.getByRole('button', { name, exact: true })
  await reviewAction('预览核对').click()
  await reviewAction('仅保存').click()
  await expect(review.getByText('已保存 · 修订 3')).toBeVisible()
  await reviewAction('预览核对').click()
  await reviewAction('确认 ' + required.length + ' 项').click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 4' })).toBeVisible()
  expect(requests).toHaveLength(2)
  expect(requests[0]).not.toHaveProperty('confirm_keys')
  expect(requests[1].confirm_keys).toEqual(expect.arrayContaining(required))
  expect(requests[1].confirm_keys).toHaveLength(required.length)
  const confirmed = JSON.parse(await readFile(draftPath, 'utf8')) as DraftV2
  assertEmptyScope(confirmed)
  for (const key of required) expect(indexV2(confirmed).get(objectKeyId(key))!.row).toMatchObject({
    review_status: 'confirmed', owner: '替代工况核对人', effective_from: '2026-12-21', context: 'replacement-context',
    evidence: [{ source: '替代工况实物清单', version_or_date: '2026-12-21', locator: key.type + '/' + key.id }],
  })

  await open(page, local.origin, initial.model_id)
  await button(page, '发布预检').click()
  await button(page, '选择发布范围').click()
  const scope = page.getByRole('dialog', { name: '选择发布范围' })
  await scope.getByLabel('发布用途').selectOption('confirmed')
  await scope.locator('.scope-category > summary').filter({ hasText: /^按用途许可 · / }).click()
  const storage = scope.locator('.scope-v2-row').filter({ has: page.getByRole('checkbox', { name: /^按用途许可 · spray3in · 暂存/ }) })
  await storage.getByRole('checkbox').check()
  await storage.getByText(/^依赖 \d+$/).click()
  await storage.getByRole('button', { name: '显式选入所缺依赖' }).click()
  const exit = scope.locator('.scope-v2-row').filter({ has: page.getByRole('checkbox', { name: /^按用途许可 · spray3out · 通过/ }) })
  await exit.getByRole('checkbox').check()
  await exit.getByText(/^依赖 \d+$/).click()
  await exit.getByRole('button', { name: '显式选入所缺依赖' }).click()
  await button(page, '预览范围').click()
  await button(page, '应用范围到草稿').click()
  const freshPreview = page.waitForResponse(result => new URL(result.url()).pathname === '/api/model/export/preview')
  await button(page, '保存并预检').click()
  const preview = await (await freshPreview).json() as ExportPreview
  expect(preview.can_publish).toBe(true)
  expect(view(preview.permits!, 'storage').edge_ids).toEqual(['spray3in'])
  expect(view(preview.permits!, 'production').edge_ids).toEqual([])
  expect(view(preview.permits!, 'permitted').edge_ids).toEqual([])
  expect(view(preview.permits!, 'transit').edge_ids).toEqual(['spray3out'])
  expect(view(preview.permits!, 'storage').storage_exits).toContainEqual(expect.objectContaining({
    entry_key: { type: 'purpose_permission', id: 'spray3in', purpose: 'storage' },
    storage_exit_status: 'confirmed', witness_edge_ids: ['spray3out'],
  }))
  const storageSummary = page.locator('summary').filter({ hasText: /^暂存 · \d+ 节点/ })
  await storageSummary.click()
  await expect(page.getByText('出路已核', { exact: true }).first()).toBeVisible()
  const stored = JSON.parse(await readFile(draftPath, 'utf8')) as DraftV2
  expect(stored.scope.context).toBe('replacement-context')
  await publishAndReplay(page, local.origin, stored, directory, info.outputPath('replacement-context.json'), preview)
  await storageSummary.click()
  await expect(page.getByText('出路已核', { exact: true }).first()).toBeVisible()
  expect(await readFile(join(directory, 'releases', '1.json'))).toEqual(await readFile(info.outputPath('old-context.json')))
  await page.goto(local.origin)
  const replay = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/release')
  await frozen(page, initial.model_id, 1)
  expect((await (await replay).json()).permits).toEqual(oldPreview.permits)
  expect(await download(page, info.outputPath('old-context-reopened.json')))
    .toEqual(await readFile(info.outputPath('old-context.json')))
})

for (const variant of ['occupied', 'source drift', 'device drift', 'damaged source', 'missing device',
  'missing release', 'invalid release identity', 'invalid release replay', 'device appeared', 'device disappeared'] as const) {
  test('B2-15 installed HTTP upgrade matrix ' + variant, async ({ local, page }) => {
    await local.seedLegacy()
    const source = await readFile(local.draft)
    const request = page.request
    const headers = writeHeaders(local.origin)
    const releasePath = join(local.directory, 'releases', '4.json')
    const releaseBytes = await readFile(releasePath)
    const preview = (kind: 'draft' | 'release') => request.post(local.origin + '/api/model/upgrade/preview', { headers, data: {
      source_model_id: 'demo', source_kind: kind, source_revision: 4, target_model_id: 'upgrade-target',
    } })
    const apply = (offer: { binding: unknown; preview_sha256: string }) =>
      request.post(local.origin + '/api/model/upgrade', {
        headers, data: { binding: offer.binding, preview_sha256: offer.preview_sha256 },
      })
    if (variant === 'occupied') {
      await local.seed({ ...local.initial, model_id: 'upgrade-target' })
      const result = await preview('draft')
      expect(result.status()).toBe(200)
      expect(await result.json()).toMatchObject({ can_apply: false, issues: expect.arrayContaining([
        expect.objectContaining({ code: 'TARGET_EXISTS' }),
      ]) })
    } else if (variant === 'damaged source') {
      await writeFile(local.draft, '{invalid')
      const result = await preview('draft')
      expect(result.status()).toBe(422)
      expect((await result.json()).issues).toContainEqual(expect.objectContaining({ code: 'FORMAT_INVALID' }))
    } else if (variant === 'missing device') {
      await rename(local.device, local.device + '.offline')
      const missing = await preview('draft')
      expect(missing.status()).toBe(503)
      const frozen = await preview('release')
      expect(frozen.status()).toBe(200)
      const offer = await frozen.json()
      expect(offer).toMatchObject({
        can_apply: true, binding: { observed_device_sha256: null, source_kind: 'release' },
      })
      const applied = await apply(offer)
      expect(applied.status()).toBe(201)
      expect(await applied.json()).toMatchObject({ target_model_id: 'upgrade-target', initial_revision: 1 })
      await open(page, local.origin, 'upgrade-target')
      await expect(header(page)).toContainText('修订 1')
      await expect(button(page, '＋ 节点')).toBeDisabled()
      await expect(button(page, '发布预检')).toBeDisabled()
      await expect(button(page, '校验')).toBeDisabled()
      await rename(local.device + '.offline', local.device)
      const reopened = page.waitForResponse(response => response.url() === local.origin + '/api/model?model_id=upgrade-target')
      await open(page, local.origin, 'upgrade-target')
      expect((await (await reopened).json()).device_sha256).toBe(sha256(local.initialDevice))
      await button(page, '校验').click()
      await expect(button(page, '＋ 节点')).toBeEnabled()
      assertEmptyScope(JSON.parse(await readFile(join(local.root, 'upgrade-target', 'draft.json'), 'utf8')))
      expect(await readFile(releasePath)).toEqual(releaseBytes)
    } else if (variant === 'missing release' || variant.startsWith('invalid release')) {
      if (variant === 'missing release') await rename(releasePath, releasePath + '.offline')
      else {
        const invalid = JSON.parse(releaseBytes.toString())
        if (variant === 'invalid release identity') invalid.model_id = 'other-model'
        else invalid.mappings[0].resolved_keys.pop()
        await writeFile(releasePath, JSON.stringify(invalid))
      }
      const result = await preview('release')
      expect(result.status()).toBe(variant === 'missing release' ? 404 : 422)
      expect((await result.json()).issues.length).toBeGreaterThan(0)
    } else if (variant === 'device appeared' || variant === 'device disappeared') {
      if (variant === 'device appeared') await rename(local.device, local.device + '.offline')
      const result = await preview('release')
      expect(result.status()).toBe(200)
      const offer = await result.json()
      expect(offer.binding.observed_device_sha256).toBe(variant === 'device appeared' ? null : sha256(local.initialDevice))
      if (variant === 'device appeared') await rename(local.device + '.offline', local.device)
      else await rename(local.device, local.device + '.offline')
      const applied = await apply(offer)
      expect(applied.status()).toBe(409)
      expect((await applied.json()).issues).toContainEqual(expect.objectContaining({ code: 'CONFIG_CHANGED' }))
    } else {
      const result = await preview('draft')
      expect(result.status()).toBe(200)
      const offer = await result.json()
      expect(offer.can_apply).toBe(true)
      if (variant === 'device drift') await writeFile(local.device, Buffer.concat([local.initialDevice, Buffer.from(' ')]))
      else await writeFile(local.draft, Buffer.concat([source, Buffer.from(' ')]))
      const applied = await apply(offer)
      expect(applied.status()).toBe(409)
      expect((await applied.json()).issues).toContainEqual(expect.objectContaining({
        code: variant === 'device drift' ? 'CONFIG_CHANGED' : 'REVISION_CONFLICT',
      }))
    }
    if (variant !== 'occupied' && variant !== 'missing device') {
      await expect(readFile(join(local.root, 'upgrade-target', 'draft.json'))).rejects.toMatchObject({ code: 'ENOENT' })
    }
  })
}

for (const { fault, status, code } of [
  { fault: 'missing release', status: 404, code: 'NOT_FOUND' },
  { fault: 'damaged release', status: 422, code: 'FORMAT_INVALID' },
  { fault: 'release identity mismatch', status: 422, code: 'FORMAT_INVALID' },
  { fault: 'release replay mismatch', status: 422, code: 'RELEASE_INCONSISTENT' },
  { fault: 'release byte drift', status: 409, code: 'REVISION_CONFLICT' },
  { fault: 'background drift', status: 409, code: 'REVISION_CONFLICT' },
  { fault: 'release read failure', status: 503, code: 'IO_FAILED' },
]) {
  test('B2-15 applies an installed frozen upgrade after ' + fault, async ({ local, page }) => {
    await local.seedLegacy()
    const headers = writeHeaders(local.origin)
    const releasePath = join(local.directory, 'releases', '4.json')
    const releaseBytes = await readFile(releasePath)
    const backgroundRoot = join(local.directory, 'backgrounds')
    const backgroundPath = join(backgroundRoot, 'plan.png')
    const backgroundBytes = Buffer.from(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jgYQAAAAASUVORK5CYII=', 'base64',
    )
    if (fault === 'background drift') {
      const withBackground = JSON.parse(releaseBytes.toString())
      withBackground.layout.background = { path: 'plan.png', x: 0, y: 0, visible: true, scale: 1 }
      await mkdir(backgroundRoot)
      await writeFile(backgroundPath, backgroundBytes)
      await writeFile(releasePath, JSON.stringify(withBackground))
    }
    const target = 'upgrade-target'
    const preview = () => page.request.post(local.origin + '/api/model/upgrade/preview', { headers, data: {
      source_model_id: 'demo', source_kind: 'release', source_revision: 4, target_model_id: target,
    } })
    const response = await preview()
    expect(response.status(), await response.text()).toBe(200)
    const offer = await response.json()
    expect(offer).toMatchObject({
      can_apply: true, binding: { source_kind: 'release', source_revision: 4, target_model_id: target },
    })
    if (fault === 'missing release' || fault === 'release read failure') {
      await rename(releasePath, releasePath + '.offline')
      if (fault === 'release read failure') await mkdir(releasePath)
    } else if (fault === 'damaged release') {
      await writeFile(releasePath, '{invalid')
    } else if (fault === 'release identity mismatch' || fault === 'release replay mismatch') {
      const inconsistent = JSON.parse(releaseBytes.toString())
      if (fault === 'release identity mismatch') inconsistent.model_id = 'other-model'
      else inconsistent.mappings[0].resolved_keys.pop()
      await writeFile(releasePath, JSON.stringify(inconsistent))
    } else if (fault === 'release byte drift') {
      await writeFile(releasePath, Buffer.concat([releaseBytes, Buffer.from(' ')]))
    } else {
      expect(offer.binding.background_sha256).toBe(sha256(backgroundBytes))
      await writeFile(backgroundPath, Buffer.concat([backgroundBytes, Buffer.from(' ')]))
    }
    try {
      if (fault === 'release read failure') {
        const failedPreview = await preview()
        expect(failedPreview.status()).toBe(503)
        expect((await failedPreview.json()).issues).toContainEqual(expect.objectContaining({ code }))
      }
      const applied = await page.request.post(local.origin + '/api/model/upgrade', {
        headers, data: { binding: offer.binding, preview_sha256: offer.preview_sha256 },
      })
      expect(applied.status(), await applied.text()).toBe(status)
      expect((await applied.json()).issues).toContainEqual(expect.objectContaining({ code }))
      await expect(stat(join(local.root, target))).rejects.toMatchObject({ code: 'ENOENT' })
    } finally {
      if (fault === 'release read failure') await rename(releasePath, join(local.directory, 'unreadable-release'))
    }
  })
}

for (const verified of [false, true]) {
  test('B2-18 restores storage backup with ' + (verified ? 'verified release history' : 'unproved highest history'), async ({ local, page }) => {
    await writeFile(local.device, syntheticDevice)
    const storageDraft = local.buildV2(stopBuilder + `
builder.add_edge("sort3-bypass", "sort3", "out3")
builder.add_purpose("sort3-bypass", "transit", "allowed", capability_ids=["transport"])
builder.doc["scope"]["edge_ids"].append("sort3-bypass")
builder.doc["scope"]["purpose_keys"].append({"edge_id":"sort3-bypass","purpose":"transit"})
`)
    storageDraft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
      { edge_ids: ['spray3out'], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
    ]
    const original = structuredClone(storageDraft)
    original.edges.find(row => row.edge_id === 'spray3in')!.route_status = 'blocked'
    original.scope.purpose_keys = original.scope.purpose_keys.filter(key => key.edge_id !== 'spray3in')
    const directory = await local.seed(original)
    const headers = writeHeaders(local.origin)
    const save = async (before: DraftV2, edit: Partial<EditModel>) => {
      const response = await page.request.put(local.origin + '/api/model', {
        headers, data: { ...binding(before), ...edit },
      })
      const json = await response.json()
      expect(response.status(), JSON.stringify(json.issues)).toBe(200)
      return json.working_copy as DraftV2
    }
    const publish = async (draft: DraftV2) => {
      const response = await page.request.post(local.origin + '/api/model/export', { headers, data: binding(draft) })
      expect(response.status(), await response.text()).toBe(201)
      return JSON.parse(await readFile(join(directory, 'releases', draft.revision + '.json'), 'utf8'))
    }
    const blocked = await publish(original)
    expect(view(blocked.freeze.permits, 'storage').edge_ids).toEqual([])
    const expanded = structuredClone(storageDraft)
    expanded.scope.context = 'recovery-context-B'
    for (const { row } of indexV2(expanded).values()) Object.assign(row, {
      context: expanded.scope.context,
      evidence: [{ source: 'B1-10 式替代证据', version_or_date: '2026-12-21', locator: '仅准暂存' }],
    })
    const candidate = await save(original, { working_copy: expanded })
    assertEmptyScope(candidate)
    const keys = scopeKeysV2(expanded.scope)
    const checked = await save(candidate, { confirm_keys: keys })
    const ready = await save(checked, { working_copy: { ...checked, scope: expanded.scope } })
    const release = await publish(ready)
    const voucher = expect.objectContaining({ context: 'recovery-context-B', purpose: 'storage', revision: ready.revision })
    expect(release.baseline_boundary.entries).toContainEqual(expect.objectContaining({
      subject: { type: 'edge', id: 'spray3in' }, replacements: [voucher],
    }))
    expect(view(release.freeze.permits, 'storage').edge_ids).toEqual(['spray3in'])
    const transitKey = { type: 'purpose_permission', id: 'sort3-bypass', purpose: 'transit' } as const
    const independentTransit = { edge_id: transitKey.id, purpose: transitKey.purpose }
    const transitRow = (draft: DraftV2) => draft.purpose_permissions.find(
      row => row.edge_id === transitKey.id && row.purpose === transitKey.purpose,
    )
    expect(transitRow(ready)).toMatchObject({ review_status: 'confirmed', route_status: 'allowed' })
    expect(ready.scope.purpose_keys).toContainEqual(independentTransit)
    expect(purposeDecision(release.freeze.permits, transitKey.id, 'transit')).toMatchObject({ result: 'passed', reasons: [] })
    expect(view(release.freeze.permits, 'transit').edge_ids).toContain(transitKey.id)
    const tightened = structuredClone(ready)
    transitRow(tightened)!.route_status = 'blocked'
    const saved = await save(ready, { working_copy: tightened })
    const current = await save(saved, { confirm_keys: [transitKey] })
    if (verified) {
      const newest = await publish(current)
      expect(newest.baseline_boundary.entries).toContainEqual(expect.objectContaining({
        subject: transitKey, limit: expect.objectContaining({ kind: 'route' }),
      }))
      expect(view(newest.freeze.permits, 'transit').edge_ids).not.toContain(transitKey.id)
    }
    await writeFile(join(directory, 'previous.json'), JSON.stringify(ready))
    await writeFile(join(directory, 'draft.json'), '{corrupt')
    await page.goto(local.origin)
    await button(page, /^打\s*开$/).click()
    const opening = page.getByRole('dialog', { name: '打开草稿' })
    await opening.getByLabel('模型 ID').fill(original.model_id)
    await opening.getByRole('button', { name: /^应\s*用$/ }).click()
    await opening.getByRole('button', { name: '预览上一有效稿' }).click()
    const dialog = page.getByRole('dialog', { name: '预览上一有效稿' })
    await expect(dialog).toContainText('备份修订 ' + ready.revision)
    const response = page.waitForResponse(result => result.url() === local.origin + '/api/model/recovery' && result.request().method() === 'POST')
    await dialog.getByRole('button', { name: '应用恢复预览' }).click()
    const recovered = await response
    expect(recovered.status(), await recovered.text()).toBe(200)
    const receipt = await recovered.json()
    await expect(header(page)).toContainText('修订 ' + (current.revision + 1))
    expect(receipt.working_copy.baseline_boundary.verification).toBe(verified ? 'verified' : 'review_required')
    if (verified) {
      expect(receipt.working_copy.scope.purpose).toBe('confirmed')
      expect(receipt.working_copy.baseline_boundary.source_revision).toBe(current.revision)
      expect(receipt.working_copy.baseline_boundary.entries).toContainEqual(expect.objectContaining({
        subject: { type: 'edge', id: 'spray3in' }, replacements: [voucher],
      }))
      expect(receipt.working_copy.baseline_boundary.entries).toContainEqual(expect.objectContaining({
        subject: transitKey, limit: expect.objectContaining({ kind: 'route', value: { route_status: 'blocked', purpose: 'transit' } }),
      }))
      expect(receipt.working_copy.scope.purpose_keys).not.toContainEqual(independentTransit)
      expect(view(receipt.permits, 'transit').edge_ids).not.toContain(transitKey.id)
      expect(view(receipt.permits, 'storage').edge_ids).toEqual(['spray3in'])
      expect(view(receipt.permits, 'production').edge_ids).toEqual([])
      expect(view(receipt.permits, 'transit').edge_ids).not.toContain('spray3in')
      expect(purposeDecision(receipt.permits, 'spray3in', 'production').result).toBe('blocked')
      expect(purposeDecision(receipt.permits, 'spray3in', 'transit').result).toBe('review_required')
    } else {
      assertEmptyScope(receipt.working_copy)
      assertEmptyPermits(receipt.permits)
    }
  })
}

const d4Builder = `
builder = V2Builder("d4-matrix", device)
for section, kind in [("main","topcoat_main"), ("bypass","topcoat_bypass_41"), ("other","other")]:
    builder.add_section(section, kind)
for i, (node, section, line, kind) in enumerate([
    ("start","main","1","process"), ("start2","main","1","process"),
    ("base","main","1","process"), ("flash","main",None,"transfer"),
    ("clear","main","1","process"), ("spare","main","2","process"),
    ("break","main","1","transfer"), ("bp-start","bypass","41","transfer"),
    ("bp-spray","bypass","41","process"), ("stock-in","other",None,"transfer"),
    ("stock","other",None,"buffer"),
]):
    builder.add_node(node, kind=kind, line=line, process_section_id=section,
        binding_status="mapped" if node == "stock" else "not_required", x=230*(i%4), y=130*(i//4))
builder.add_mapping("stock-mapping", "stock", "B2-A")
builder.add_production_section("ps-main", "main", "spray", ["main_color"], line_policy="same_line")
builder.add_production_section("ps-bp", "bypass", "spray", ["blacktop"], line_policy="same_line")
for node, step in [("base","main_color"),("clear","main_color"),("spare","main_color"),("bp-spray","blacktop")]:
    builder.add_capability(node, node, "operation", operation="spray", step_codes=[step])
    builder.attach_fit_rules({"type":"capability","id":node}, dims=("body_type","color","body_type_color"))
builder.add_capability("flash","flash","transport")
builder.add_capability("stock","stock","storage")
for node in ["flash","stock"]:
    builder.attach_fit_rules({"type":"capability","id":node})
for node, section in [("start","ps-main"),("start2","ps-main"),("bp-start","ps-bp")]:
    builder.add_role("role-"+node, "production_start", node, production_section_id=section)
for edge, source, target, section, relation in [
    ("entry","start","base","ps-main","forward"),
    ("entry2","start2","base","ps-main","forward"),
    ("flash-in","base","flash","ps-main","same_round"),
    ("clear-in","flash","clear","ps-main","same_round"),
    ("bp-in","bp-start","bp-spray","ps-bp","forward"),
]:
    builder.add_edge(edge, source, target)
    builder.add_purpose(edge, "production", "allowed", capability_ids=[target])
    builder.add_relation("rel-"+edge, section, edge, relation)
    if target != "flash":
        builder.add_role("role-"+edge, "spray_production_entry", target, production_section_id=section, edge_id=edge)
builder.add_edge("stock-in","stock-in","stock")
builder.add_purpose("stock-in","storage","allowed",capability_ids=["stock"])
builder.doc["baseline"]["pre_start_ids"] = ["start","start2","bp-start"]
builder.doc["baseline"]["spray_ids"] = ["base","clear","spare","bp-spray"]
builder.select_all_confirmed()
builder.doc["scope"]["node_ids"].remove("spare")
builder.doc["scope"]["capability_ids"].remove("spare")
for ra in builder.doc["rule_applicability"]:
    if ra["target"]["id"] == "spare":
        builder.doc["scope"]["rule_applicability_ids"].remove(ra["applicability_id"])
`

type D4Case = {
  name: string
  change?: (draft: DraftV2) => void
  codes?: string[]
  reason?: string
  witness?: string[]
  related?: ObjectKey[]
  localEdge?: string
}
const without = (items: string[], ...ids: string[]) => items.filter(id => !ids.includes(id))
const omitD4Edge = (draft: DraftV2, edge: string) => {
  draft.scope.edge_ids = without(draft.scope.edge_ids, edge)
  draft.scope.purpose_keys = draft.scope.purpose_keys.filter(key => key.edge_id !== edge)
  draft.scope.production_relation_ids = without(draft.scope.production_relation_ids, 'rel-' + edge)
  draft.scope.baseline_role_ids = without(draft.scope.baseline_role_ids, 'role-' + edge)
}
const setLine = (draft: DraftV2, id: string, line: string | null) => {
  draft.nodes.find(node => node.node_id === id)!.line = line
}
const d4Cases: D4Case[] = [
  { name: '1/4/5 full roles, legal same-round and local Bypass', localEdge: 'bp-in' },
  { name: '1 missing out-of-scope spray declaration', reason: 'spray_id_missing',
    change: d => { d.baseline.spray_ids = without(d.baseline.spray_ids, 'spare') } },
  { name: '1 undeclared start role', reason: 'start_role_not_in_pre_start_ids',
    change: d => { d.baseline.pre_start_ids = without(d.baseline.pre_start_ids, 'start2') } },
  { name: '1 overlapping start and spray', reason: 'start_spray_overlap', change: d => { d.baseline.pre_start_ids.push('base') } },
  { name: '1 missing entry role', reason: 'spray_entry_role_missing', change: d => {
    d.baseline_roles = d.baseline_roles.filter(role => role.role_id !== 'role-clear-in')
    d.scope.baseline_role_ids = without(d.scope.baseline_role_ids, 'role-clear-in')
  } },
  { name: '2 omit required upstream start', codes: ['SCOPE_OPEN'],
    reason: 'upstream_supply_scope_open', witness: ['flash-in'],
    related: [{ type: 'node', id: 'start2' }, { type: 'edge', id: 'entry2' }], change: d => {
    omitD4Edge(d, 'entry2')
    d.scope.node_ids = without(d.scope.node_ids, 'start2')
    d.scope.baseline_role_ids = without(d.scope.baseline_role_ids, 'role-start2')
  } },
  { name: '2 omit a same-round edge', codes: ['SCOPE_OPEN'],
    reason: 'upstream_supply_scope_open', witness: ['clear-in'],
    related: [{ type: 'edge', id: 'flash-in' }, { type: 'production_relation', id: 'rel-flash-in' }],
    change: d => omitD4Edge(d, 'flash-in') },
  { name: '2 actual same-round break', codes: ['BASELINE_CONFLICT'],
    reason: 'production_start_missing', witness: ['clear-in'],
    related: [{ type: 'edge', id: 'clear-in' }, { type: 'production_section', id: 'ps-main' }],
    change: d => { d.edges.find(edge => edge.edge_id === 'flash-in')!.from_id = 'break' } },
  { name: '3 direct wrong line', reason: 'same_line_edge_mismatch', witness: ['entry'], localEdge: 'entry', change: d => setLine(d, 'start', '2') },
  { name: '3 wrong line through unlabelled intermediate', reason: 'same_line_path_mismatch', witness: ['flash-in', 'clear-in'], change: d => {
    setLine(d, 'clear', '2')
    d.edges.find(edge => edge.edge_id === 'flash-in')!.from_id = 'start'
    for (const relation of d.production_relations) {
      if (relation.edge_id === 'flash-in' || relation.edge_id === 'clear-in') relation.kind = 'forward'
    }
  } },
  { name: '4 wrong same-round finish', reason: 'same_round_line_mismatch', witness: ['flash-in', 'clear-in'], change: d => setLine(d, 'clear', '2') },
  { name: '5 Bypass missing local start', localEdge: 'bp-in', change: d => {
    d.baseline.pre_start_ids = without(d.baseline.pre_start_ids, 'bp-start')
    d.baseline_roles = d.baseline_roles.filter(role => role.role_id !== 'role-bp-start')
    d.scope.baseline_role_ids = without(d.scope.baseline_role_ids, 'role-bp-start')
  } },
  { name: '5 Bypass entry omitted', codes: ['SCOPE_OPEN'], reason: 'spray_entry_role_omitted', localEdge: 'bp-in',
    change: d => { d.scope.baseline_role_ids = without(d.scope.baseline_role_ids, 'role-bp-in') } },
  { name: '6 Bypass duplicate main line', reason: 'bypass41_shares_main_line', localEdge: 'bp-in',
    change: d => setLine(d, 'bp-spray', '1') },
  { name: '6 Bypass missing line', reason: 'bypass41_line_missing', localEdge: 'bp-in', change: d => setLine(d, 'bp-spray', null) },
  { name: '6 Bypass local policy', reason: 'topcoat_requires_same_line', localEdge: 'bp-in',
    change: d => { d.production_sections.find(row => row.production_section_id === 'ps-bp')!.line_policy = 'local' } },
  { name: '6 direct cross-building supply', reason: 'cross_building_supply', localEdge: 'bp-in', witness: ['xb'] },
  { name: '6 segmented cross-building supply', reason: 'cross_building_supply', localEdge: 'bp-in', witness: ['flash-in', 'xb'] },
  { name: '7 concurrent omissions and wrong line', codes: ['SCOPE_OPEN', 'BASELINE_CONFLICT'],
    reason: 'same_line_edge_mismatch', witness: ['entry'], localEdge: 'entry', change: d => {
      omitD4Edge(d, 'entry2')
      d.scope.node_ids = without(d.scope.node_ids, 'start2')
      d.scope.baseline_role_ids = without(d.scope.baseline_role_ids, 'role-start2')
      setLine(d, 'start', '2')
    } },
]

for (const example of d4Cases) {
  test('B2-10b §7.2 ' + example.name, async ({ local, page }, info) => {
    await writeFile(local.device, syntheticDevice)
    const segmented = example.name.includes('segmented cross-building')
    const cross = example.name.includes('cross-building') ? [
      'builder.add_edge("xb", "' + (segmented ? 'flash' : 'start') + '", "bp-spray", kind="cross_line")',
      'builder.add_relation("rel-xb", "ps-main", "xb", "' + (segmented ? 'same_round' : 'forward') + '")',
      'builder.doc["scope"]["edge_ids"].append("xb")',
      'builder.doc["scope"]["production_relation_ids"].append("rel-xb")',
    ].join('\n') : ''
    const draft = local.buildV2(d4Builder + '\n' + cross)
    example.change?.(draft)
    const directory = await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    const preview = await exportPreview(page)
    const permits = preview.permits!
    expect(purposeDecision(permits, 'stock-in', 'storage')).toMatchObject({ result: 'passed', reasons: [] })
    expect(purposeDecision(permits, example.localEdge ?? 'clear-in', 'production')).toMatchObject({ result: 'passed', reasons: [] })
    if (!example.change && !cross) {
      expect(preview.can_publish).toBe(true)
      for (const permit of permits) expect(permit.node_ids.slice().sort()).toEqual(draft.scope.node_ids.slice().sort())
      expect(view(permits, 'production').edge_ids).toEqual(['bp-in', 'clear-in', 'entry', 'entry2', 'flash-in'])
      expect(view(permits, 'storage').edge_ids).toEqual(['stock-in'])
      expect(view(permits, 'permitted').edge_ids).toEqual([])
      expect(view(permits, 'transit').edge_ids).toEqual([])
      await publishAndReplay(page, local.origin, draft, directory, info.outputPath('d4-release.json'), preview)
      return
    }
    expect(preview.can_publish).toBe(false)
    expect(preview.checklist.issues.map(issue => issue.code)).toEqual(expect.arrayContaining(example.codes ?? ['BASELINE_CONFLICT']))
    if (example.reason) expect(preview.checklist.issues).toContainEqual(expect.objectContaining({
      reason: example.reason, ...(example.witness ? { witness_edge_ids: example.witness } : {}),
      ...(example.related ? {
        code: example.codes![0], purpose: 'production', related_objects: expect.arrayContaining(example.related),
      } : {}),
    }))
    for (const id of ['entry2', 'flash-in'].filter(id => !draft.scope.edge_ids.includes(id))) {
      expect(purposeDecision(permits, id, 'production')).toMatchObject({
        result: 'excluded', reasons: expect.arrayContaining([expect.objectContaining({ reason: 'outside_scope' })]),
      })
    }
    assertEmptyPermits(permits)
    await rejectRelease(page, local.origin, draft, directory)
    if (example.name.startsWith('7 ')) {
      const modal = page.getByRole('dialog', { name: '发布预检' })
      const omission = modal.locator('.issue-row').filter({ hasText: /SCOPE_OPEN.*start2/ }).first()
      await omission.locator('..').getByRole('button', { name: '节点 · start2', exact: true }).click()
      await expect(inspector(page).getByLabel('节点名称')).toHaveValue('start2')
      await exportPreview(page)
      const mismatch = modal.locator('.issue-row').filter({ hasText: /BASELINE_CONFLICT.*rel-entry/ }).first()
      await mismatch.locator('..').getByRole('button', { name: '连线 · entry', exact: true }).click()
      await expect(inspector(page).getByLabel('起点')).toHaveValue('start')
    }
  })
}

async function open(page: Page, origin: string, id: string) {
  await page.goto(origin)
  await button(page, /^打\s*开$/).click()
  const modal = page.getByRole('dialog', { name: '打开草稿' })
  await modal.getByLabel('模型 ID').fill(id)
  await modal.getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(modal).toBeHidden()
}

async function frozen(page: Page, id: string, revision: number) {
  await button(page, '查看冻结版').click()
  const modal = page.getByRole('dialog', { name: '查看冻结版' })
  await modal.getByLabel('发布模型 ID').fill(id)
  await modal.getByLabel('发布修订').fill(String(revision))
  await modal.getByRole('button', { name: '读取冻结版' }).click()
  await expect(modal.getByRole('button', { name: '下载冻结 JSON' })).toBeEnabled()
  return modal
}

async function download(page: Page, destination: string) {
  const pending = page.waitForEvent('download')
  await button(page, '下载冻结 JSON').click()
  await (await pending).saveAs(destination)
  return readFile(destination)
}

function assertEmptyScope(draft: DraftV2) {
  expect(draft.scope.purpose).toBe('candidate')
  for (const group of scopeGroups) expect(draft.scope[group], group).toEqual([])
}

function assertEmptyPermits(permits: PermitView[]) {
  expect(permits.map(view => view.view).sort()).toEqual(['permitted', 'production', 'storage', 'transit'])
  for (const view of permits) {
    expect(view.node_ids, view.view).toEqual([])
    expect(view.edge_ids, view.view).toEqual([])
  }
}

test('B2-01 creation after a lost response reads back the original 2.0 identity', async ({ local, page }) => {
  const creates: unknown[] = []
  await page.route(local.origin + '/api/model', async route => {
    const request = route.request()
    if (request.method() !== 'POST') return route.continue()
    creates.push(request.postDataJSON())
    expect((await route.fetch()).status()).toBe(201)
    await route.abort()
  })
  await page.goto(local.origin)
  await button(page, /^新\s*建$/).click()
  const modal = page.getByRole('dialog', { name: '新建工艺模型' })
  await modal.getByLabel('模型名称').fill('新建验收')
  await modal.getByLabel('基准工况').fill('B2-A')
  await modal.getByLabel('基准日期').fill('2026-12-22')
  await modal.getByRole('button', { name: /^应\s*用$/ }).click()
  await button(page, '核实创建结果').click()
  await expect(header(page)).toContainText('修订 1')
  expect(creates).toHaveLength(1)
  const request = creates[0] as { model_id: string; schema_version: string }
  expect(request.schema_version).toBe('2.0')
  const stored: DraftV2 = JSON.parse(await readFile(join(local.root, request.model_id, 'draft.json'), 'utf8'))
  expect(stored).toMatchObject({
    model_id: request.model_id, schema_version: '2.0', revision: 1,
    baseline_boundary: { source_revision: null, entries: [] },
  })
  assertEmptyScope(stored)
})

for (const counter of [null, 12]) {
  test('B2-01 explicit create retry after ' + (counter === null ? '404 absent directory' : '409 counter-only directory'), async ({ local, page }) => {
    const creates: { model_id: string }[] = []
    await page.route(local.origin + '/api/model', async route => {
      if (route.request().method() !== 'POST') return route.continue()
      const body = route.request().postDataJSON()
      creates.push(body)
      if (creates.length === 1) {
        if (counter !== null) {
          const directory = join(local.root, body.model_id)
          await mkdir(directory)
          await writeFile(join(directory, 'revision.counter'), String(counter))
        }
        await route.abort()
      } else {
        await route.continue()
      }
    })
    await page.goto(local.origin)
    await button(page, /^新\s*建$/).click()
    const modal = page.getByRole('dialog', { name: '新建工艺模型' })
    await modal.getByLabel('模型名称').fill('原创建意图')
    await modal.getByLabel('基准工况').fill('A')
    await modal.getByLabel('基准日期').fill('2026-12-22')
    await modal.getByRole('button', { name: /^应\s*用$/ }).click()
    const lookup = page.waitForResponse(response => response.url().includes('/api/model?model_id='))
    await button(page, '核实创建结果').click()
    const missing = await lookup
    expect(missing.status()).toBe(counter === null ? 404 : 409)
    expect((await missing.json()).issues).toContainEqual(expect.objectContaining({ code: 'BASELINE_MISSING' }))
    expect(creates).toHaveLength(1)
    await button(page, '按原模型 ID 重试创建').click()
    const revision = (counter ?? 0) + 1
    await expect(header(page)).toContainText('修订 ' + revision)
    expect(creates).toEqual([creates[0], creates[0]])
    const draft = JSON.parse(await readFile(join(local.root, creates[0].model_id, 'draft.json'), 'utf8'))
    expect(draft).toMatchObject({ model_id: creates[0].model_id, revision, schema_version: '2.0' })
    assertEmptyScope(draft)
  })
}

test('B2-02 a verified node summary becomes pending without effective keys', async ({ local, page }) => {
  const node = () => canvas(page).getByTestId('node:t')
  await open(page, local.origin, 'demo')
  await expect(node()).toContainText('样例交接')
  await expect(node()).toContainText('输送已核')
  await page.route(local.origin + '/api/model?model_id=demo', async route => {
    const response = await route.fetch()
    const json = await response.json()
    delete json.effective_review_keys
    await route.fulfill({ response, json })
  })
  await open(page, local.origin, 'demo')
  await expect(node()).toContainText('待校验')
  expect(await local.readDraft()).toEqual(local.initial)
})

for (const entry of ['inspector', 'scope'] as const) {
  test(`B2-06 changing to candidate clears all 13 groups through ${entry}`, async ({ local, page }) => {
    const puts: EditModel[] = []
    page.on('request', request => {
      if (request.method() === 'PUT' && new URL(request.url()).pathname === '/api/model') puts.push(request.postDataJSON())
    })
    await open(page, local.origin, 'demo')
    if (entry === 'inspector') {
      await inspector(page).getByLabel('发布用途').selectOption('candidate')
    } else {
      await button(page, '发布预检').click()
      await button(page, '选择发布范围').click()
      const modal = page.getByRole('dialog', { name: '选择发布范围' })
      await expect(modal.locator('.scope-category')).toHaveCount(13)
      await modal.getByLabel('发布用途').selectOption('candidate')
      await modal.getByRole('button', { name: '预览范围' }).click()
      await modal.getByRole('button', { name: '应用范围到草稿' }).click()
    }
    await button(page, entry === 'scope' ? '保存并预检' : /^保\s*存$/).click()
    await expect(header(page)).toContainText('修订 5')
    expect(puts).toHaveLength(1)
    assertEmptyScope(puts[0].working_copy as DraftV2)
    const stored = await local.readDraft()
    assertEmptyScope(stored)
    expect(stored.nodes).toEqual(local.initial.nodes)
    expect(stored.edges).toEqual(local.initial.edges)
    await open(page, local.origin, 'demo')
    const response = await page.request.get(`${local.origin}/api/model?model_id=demo`)
    expect(response.ok()).toBeTruthy()
    assertEmptyPermits((await response.json()).permits)
  })
}

test('B2-14 legacy shortcuts and writes leave the original bytes and freeze available with a corrupt draft', async ({ local, page }, info) => {
  await local.seedLegacy()
  const original = await readFile(local.draft)
  const freezePath = join(local.directory, 'releases', '4.json')
  const originalFreeze = await readFile(freezePath)
  await open(page, local.origin, 'demo')
  await expect(header(page)).toContainText('只读')
  const writes: string[] = []
  page.on('request', request => {
    if (['PUT', 'POST'].includes(request.method())) writes.push(request.url())
  })
  for (const key of ['Control+s', 'Control+z', 'Control+y', 'Delete', 'Backspace']) await page.keyboard.press(key)
  expect(writes).toEqual([])
  const response = await page.request.put(`${local.origin}/api/model`, { headers: writeHeaders(local.origin), data: {
    model_id: 'demo', expected_revision: 4, expected_device_sha256: sha256(local.initialDevice),
    working_copy: JSON.parse(original.toString()),
  } })
  expect((await response.json()).issues.map((issue: { code: string }) => issue.code)).toContain('MODEL_READ_ONLY')
  const upload = await page.request.post(`${local.origin}/api/backgrounds?model_id=demo`, {
    headers: { ...writeHeaders(local.origin), 'Content-Type': 'image/png' },
    data: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+Wc1kAAAAASUVORK5CYII=', 'base64'),
  })
  expect((await upload.json()).issues).toContainEqual(expect.objectContaining({ code: 'MODEL_READ_ONLY' }))
  expect(await readFile(local.draft)).toEqual(original)
  await writeFile(local.draft, '{invalid')
  await frozen(page, 'demo', 4)
  expect(await download(page, info.outputPath('legacy-download.json'))).toEqual(originalFreeze)
  expect(await readFile(freezePath)).toEqual(originalFreeze)
})

test('B2-14 missing background degrades the frozen preview independently of a corrupt current draft', async ({ local, page }, info) => {
  const draft = structuredClone(local.initial)
  draft.layout.background = { path: 'missing.png', x: 10, y: 20, visible: true, scale: 1 }
  await local.seed(draft)
  await open(page, local.origin, 'demo')
  const preview = await exportPreview(page)
  expect(preview.can_publish).toBe(true)
  await button(page, '确认范围发布').click()
  const bytes = await download(page, info.outputPath('missing-background-release.json'))
  await writeFile(local.draft, '{invalid')
  await page.goto(local.origin)
  const modal = await frozen(page, 'demo', draft.revision)
  await expect(modal.getByTestId('canvas')).toContainText('底图不可用')
  await expect(modal.getByTestId('canvas')).toHaveAttribute('data-edge-count', '2')
  await modal.getByRole('button', { name: '基准许可图' }).click()
  await modal.getByRole('button', { name: '通过', exact: true }).click()
  await expect(modal.getByTestId('canvas')).toHaveAttribute('data-edge-count', '1')
  expect(await download(page, info.outputPath('replayed-without-background.json'))).toEqual(bytes)
  expect(JSON.parse(bytes.toString()).document_type).toBe('release')
})

test('B2-12 incompatible 2.0 write payloads reject atomically before changing the draft or counter', async ({ local, page }) => {
  const draft = local.initial
  const paths = [local.draft, join(local.directory, 'revision.counter')]
  const before = await Promise.all(paths.map(path => readFile(path)))
  const key = { type: 'node', id: 'b' }
  const malformed = [
    { working_copy: draft, confirm: { node: ['b'] } },
    { working_copy: draft, confirm: { node: ['b'] }, confirm_keys: [key] },
    { working_copy: draft, confirm_keys: [key], withdraw_keys: [key] },
    { confirm_keys: [{ type: 'purpose_permission', id: 'e1' }] },
    { confirm_keys: [{ type: 'rule', id: 'r-all-body_type', version: 0 }] },
    { working_copy: { ...draft, schema_version: '3.0' } },
  ]
  for (const fields of malformed) {
    const response = await page.request.put(local.origin + '/api/model', {
      headers: writeHeaders(local.origin), data: { ...binding(draft), ...fields },
    })
    expect(response.status(), JSON.stringify(Object.keys(fields))).toBe(422)
    const code = fields.working_copy?.schema_version === '3.0' ? 'VERSION_UNSUPPORTED' : 'FORMAT_INVALID'
    expect((await response.json()).issues).toContainEqual(expect.objectContaining({ code }))
    expect(await Promise.all(paths.map(path => readFile(path)))).toEqual(before)
  }
  await expect(readFile(join(local.directory, 'previous.json'))).rejects.toMatchObject({ code: 'ENOENT' })
})

for (const source of ['draft', 'release'] as const) {
  test(`B2-15 upgrades a legacy ${source} and verifies the same request after losing the receipt`, async ({ local, page }) => {
    await local.seedLegacy()
    const freezePath = join(local.directory, 'releases', '4.json')
    const inputs = [local.draft, freezePath, local.device]
    const before = await Promise.all(inputs.map(path => readFile(path)))
    await open(page, local.origin, 'demo')
    if (source === 'release') {
      const modal = await frozen(page, 'demo', 4)
      await modal.getByRole('button', { name: '升级为 2.0', exact: true }).click()
    } else {
      await button(page, '升级为 2.0').click()
    }
    const modal = page.getByRole('dialog', { name: '升级为 2.0' })
    const requests: unknown[] = []
    await page.route(local.origin + '/api/model/upgrade', async route => {
      requests.push(route.request().postDataJSON())
      const response = await route.fetch()
      expect(response.status()).toBe(201)
      if (requests.length === 1) await route.abort()
      else await route.fulfill({ response })
    })
    await modal.getByLabel('目标模型 ID').fill(`upgraded-${source}`)
    await modal.getByRole('button', { name: '预览升级' }).click()
    for (const label of ['已转入', '待核', '失配', '新增']) await expect(modal.locator('summary').filter({ hasText: new RegExp(`^${label} \\d+$`) })).toBeVisible()
    await expect(modal).toContainText(sha256(before[source === 'draft' ? 0 : 1]))
    await modal.getByRole('button', { name: '应用升级' }).click()
    await expect(modal).toContainText('升级结果待核')
    expect(requests).toHaveLength(1)
    await modal.getByRole('button', { name: '核实升级结果' }).click()
    await expect(modal).toContainText('首稿已创建 · 修订 1')
    expect(requests).toEqual([requests[0], requests[0]])
    const target = JSON.parse(await readFile(join(local.root, `upgraded-${source}`, 'draft.json'), 'utf8'))
    expect(target).toMatchObject({ schema_version: '2.0', revision: 1, model_id: `upgraded-${source}` })
    assertEmptyScope(target)
    expect(await Promise.all(inputs.map(path => readFile(path)))).toEqual(before)
  })
}

test('B2-16 lost committed save shows group entities in the readback without replaying the write', async ({ local, page }) => {
  await open(page, local.origin, 'demo')
  const puts: EditModel[] = []
  await page.route(local.origin + '/api/model', async route => {
    if (route.request().method() !== 'PUT') return route.continue()
    puts.push(route.request().postDataJSON())
    expect((await route.fetch()).status()).toBe(200)
    await route.abort()
  })
  await button(page, '＋ 分组').click()
  const group = page.getByRole('dialog', { name: '新建分组' })
  await group.getByLabel('分组名称').fill('待核对分组')
  await group.getByRole('button', { name: /^应\s*用$/ }).click()
  await button(page, /^保\s*存$/).click()
  await expect(page.getByText('保存结果待核', { exact: false }).first()).toBeVisible()
  await button(page, '查询已存状态').click()
  const readback = page.getByRole('dialog', { name: '核对落盘结果' })
  const groups = readback.locator('details').filter({ has: page.locator('summary', { hasText: '分组实体' }) })
  await groups.locator('summary').click()
  await expect(groups.getByText('待核对分组', { exact: false })).toHaveCount(2)
  expect(puts).toHaveLength(1)
  await readback.getByRole('button', { name: '重新打开实际修订' }).click()
  await expect(header(page)).toContainText('修订 5')
  expect((await local.readDraft()).groups).toContainEqual(expect.objectContaining({ name: '待核对分组' }))
})

async function exportPreview(page: Page): Promise<ExportPreview> {
  const waiting = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/export/preview')
  await button(page, '发布预检').click()
  const response = await waiting
  expect(response.status()).toBe(200)
  return response.json()
}

function binding(draft: DraftV2) {
  return { model_id: draft.model_id, expected_revision: draft.revision, expected_device_sha256: draft.device_sha256 }
}

function view(permits: PermitView[], name: PermitView['view']) {
  const found = permits.find(item => item.view === name)
  expect(found, name).toBeDefined()
  return found!
}

function purposeDecision(permits: PermitView[], id: string, purpose: 'production' | 'storage' | 'transit') {
  const result = view(permits, purpose).decisions.find(row => row.key.type === 'purpose_permission' && row.key.id === id && row.key.purpose === purpose)
  expect(result, id + ' ' + purpose).toBeDefined()
  return result!
}

async function rejectRelease(page: Page, origin: string, draft: DraftV2, directory: string) {
  await expect(page.getByRole('dialog', { name: '发布预检' }).getByRole('button', { name: /^(确认范围发布|候选发布)$/ })).toBeDisabled()
  const response = await page.request.post(origin + '/api/model/export', { headers: writeHeaders(origin), data: binding(draft) })
  expect(response.status()).toBe(422)
  await expect(readFile(join(directory, 'releases', draft.revision + '.json'))).rejects.toMatchObject({ code: 'ENOENT' })
}

async function publishAndReplay(page: Page, origin: string, draft: DraftV2, directory: string, output: string, preview: ExportPreview) {
  const waiting = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/export')
  await button(page, '确认范围发布').click()
  expect((await waiting).status()).toBe(201)
  const bytes = await readFile(join(directory, 'releases', draft.revision + '.json'))
  expect(await download(page, output)).toEqual(bytes)
  const parsed = JSON.parse(bytes.toString())
  expect(parsed).toMatchObject({ schema_version: '2.0', document_type: 'release', scope: preview.scope })
  expect(parsed.freeze.permits).toEqual(preview.permits)
  await page.goto(origin)
  await frozen(page, draft.model_id, draft.revision)
  const replay = await page.request.get(origin + '/api/model/release', { params: { model_id: draft.model_id, revision: draft.revision } })
  expect(replay.ok()).toBeTruthy()
  expect((await replay.json()).permits).toEqual(preview.permits)
  expect(await readFile(join(directory, 'releases', draft.revision + '.json'))).toEqual(bytes)
}

const stopBuilder = `
builder = V2Builder("stop-storage", device)
builder.add_section("top", "topcoat_main")
builder.add_node("sort3", kind="transfer", line="3", process_section_id="top", x=20, y=40)
builder.add_node("spray3", line="3", binding_status="mapped", process_section_id="top", x=320, y=40)
builder.add_node("out3", kind="transfer", line="3", process_section_id="top", x=620, y=40)
builder.add_mapping("m-a", "spray3", "B2-A").add_mapping("m-b", "spray3", "B2-B")
builder.add_capability("spray", "spray3", "operation", operation="spray", step_codes=["main_color"])
builder.add_capability("stock", "spray3", "storage")
builder.add_capability("transport", "out3", "transport")
builder.attach_fit_rules({"type":"capability","id":"stock"})
builder.attach_fit_rules({"type":"capability","id":"transport"})
builder.add_edge("spray3in", "sort3", "spray3").add_edge("spray3out", "spray3", "out3")
builder.add_purpose("spray3in", "production", "blocked")
builder.add_purpose("spray3in", "storage", "allowed", capability_ids=["stock"])
builder.add_purpose("spray3in", "transit", "conditional")
builder.add_purpose("spray3out", "transit", "allowed", capability_ids=["transport"])
builder.doc["baseline"]["spray_ids"] = ["spray3"]
builder.doc["baseline"]["stopped_spray_ids"] = ["spray3"]
builder.select_all_confirmed()
builder.doc["scope"]["purpose_keys"] = [k for k in builder.doc["scope"]["purpose_keys"]
    if k["edge_id"] != "spray3in" or k["purpose"] == "storage"]
`

const syntheticDevice = JSON.stringify({ config: { SYN: [
  { tag: 'A', process_area: 'B2-A' },
  { tag: 'B', process_area: 'B2-B' },
] } })

test('B2-04 edits, reviews and scopes the stopped entrance through the installed editor', async ({ local, page }, info) => {
  await writeFile(local.device, syntheticDevice)
  const draft = local.buildV2(stopBuilder)
  draft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
    { edge_ids: ['spray3out'], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
  ]
  const permission = draft.purpose_permissions.find(row => row.edge_id === 'spray3in' && row.purpose === 'storage')!
  permission.route_status = 'conditional'
  permission.review_status = 'draft'
  draft.scope.purpose_keys = draft.scope.purpose_keys.filter(row => row.edge_id !== 'spray3in')
  const directory = await local.seed(draft)
  await open(page, local.origin, draft.model_id)
  await canvas(page).locator('[data-edge-id="spray3in"] .react-flow__edge-interaction').dispatchEvent('click')
  const storage = inspector(page).locator('details.property-section').filter({
    has: page.locator('summary').filter({ hasText: /^暂存$/ }),
  })
  const changed = page.waitForResponse(response => response.url() === local.origin + '/api/model/validate')
  await storage.getByLabel('拟填状态').selectOption('allowed')
  await changed
  await button(page, /^保\s*存$/).click()
  await expect(header(page)).toContainText('修订 2')
  await storage.getByRole('button', { name: '核对资料', exact: true }).click()
  const review = page.getByRole('dialog', { name: '核对对象' })
  await expect(review.getByRole('checkbox', { name: /按用途许可 · spray3in · 暂存/ })).toBeChecked()
  await review.getByRole('button', { name: '预览核对' }).click()
  await review.getByRole('button', { name: '确认 1 项' }).click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 3' })).toBeVisible()
  await review.getByRole('button', { name: '关闭', exact: true }).click()
  await button(page, '发布预检').click()
  await button(page, '选择发布范围').click()
  const scope = page.getByRole('dialog', { name: '选择发布范围' })
  await scope.locator('.scope-category > summary').filter({ hasText: /^按用途许可 · / }).click()
  await scope.getByRole('checkbox', { name: /^按用途许可 · spray3in · 暂存/ }).check()
  await button(page, '预览范围').click()
  await button(page, '应用范围到草稿').click()
  const preflight = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/export/preview')
  await button(page, '保存并预检').click()
  const preview = await (await preflight).json() as ExportPreview
  const stored = JSON.parse(await readFile(join(directory, 'draft.json'), 'utf8')) as DraftV2
  expect(stored.revision).toBe(4)
  expect(purposeDecision(preview.permits!, 'spray3in', 'production').result).toBe('blocked')
  expect(view(preview.permits!, 'storage').edge_ids).toEqual(['spray3in'])
  expect(view(preview.permits!, 'storage').storage_exits).toContainEqual(expect.objectContaining({
    entry_key: { type: 'purpose_permission', id: 'spray3in', purpose: 'storage' },
    storage_exit_status: 'confirmed', witness_edge_ids: ['spray3out'],
  }))
  expect(purposeDecision(preview.permits!, 'spray3in', 'transit').result).toBe('review_required')
  expect(view(preview.permits!, 'permitted').edge_ids).toEqual([])
  await publishAndReplay(page, local.origin, stored, directory, info.outputPath('storage-release.json'), preview)
})

for (const [name, path, reason] of [
  ['reversed', ['spray3in'], 'exit_path_reversed_or_disconnected'],
  ['disconnected', ['spray3out', 'spray3in'], 'exit_path_disconnected'],
  ['dangling', ['missing-edge'], 'REF_MISSING'],
] as const) {
  test('B2-05 storage exit ' + name, async ({ local, page }) => {
    await writeFile(local.device, syntheticDevice)
    const draft = local.buildV2(stopBuilder)
    if (name === 'dangling') {
      await local.seed(draft)
      draft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
        { edge_ids: [...path], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
      ]
      await open(page, local.origin, draft.model_id)
      const validation = await page.request.post(local.origin + '/api/model/validate', {
        headers: writeHeaders(local.origin), data: { ...binding(draft), working_copy: draft },
      })
      const reply = await validation.json()
      expect(reply.issues ?? reply.checklist.issues)
        .toContainEqual(expect.objectContaining({ code: reason }))
      return
    }
    draft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
      { edge_ids: [...path], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
    ]
    await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    const preview = await exportPreview(page)
    expect(preview.can_publish).toBe(true)
    const exit = view(preview.permits!, 'storage').storage_exits.find(row => row.owner_key.id === 'stock')
    expect(exit).toMatchObject({ storage_exit_status: 'review_required', reasons: expect.arrayContaining([
      expect.objectContaining({ reason, witness_edge_ids: path }),
    ]) })
    const modal = page.getByRole('dialog', { name: '发布预检' })
    await modal.locator('summary').filter({ hasText: /^暂存 · \d+ 节点/ }).click()
    await expect(modal.getByText('仅盘点可用 · 出路待核').first()).toBeVisible()
  })
}

test('B2-08 PVC D requires independent evidence on the capability exit despite a verified oven exit', async ({ local, page }) => {
  await writeFile(local.device, syntheticDevice)
  const draft = local.buildV2(pvcBuilder + `
builder.add_pvc_oven("oven", "D", exit_paths=[{"edge_ids":["out"],"purpose":"transit",
    "rule_applicability_ids":[],"existing_stock_evidence":ev("independent-stock")}])
builder.select_all_confirmed()
`)
  draft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
    { edge_ids: ['out'], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
  ]
  await local.seed(draft)
  await open(page, local.origin, draft.model_id)
  const preview = await exportPreview(page)
  expect(preview.can_publish).toBe(true)
  const exits = view(preview.permits!, 'storage').storage_exits
  expect(exits).toContainEqual(expect.objectContaining({
    owner_key: { type: 'capability', id: 'stock' }, storage_exit_status: 'review_required',
    reasons: expect.arrayContaining([expect.objectContaining({ reason: 'existing_stock_evidence_missing' })]),
  }))
  expect(exits).toContainEqual(expect.objectContaining({
    owner_key: { type: 'pvc_oven_mode', id: 'oven' }, storage_exit_status: 'confirmed', witness_edge_ids: ['out'],
  }))
})

for (const variant of ['whole blocked', 'both pending', 'unconfirmed scope', 'conditional scope'] as const) {
  test('B2-10a two-level independent restrictions ' + variant, async ({ local, page }) => {
    await writeFile(local.device, syntheticDevice)
    const draft = local.buildV2(stopBuilder)
    const edge = draft.edges.find(row => row.edge_id === 'spray3in')!
    const storage = draft.purpose_permissions.find(row => row.edge_id === 'spray3in' && row.purpose === 'storage')!
    const child = { edge_id: 'spray3in', purpose: 'transit' } as const
    if (variant === 'whole blocked' || variant === 'both pending') {
      edge.route_status = variant === 'whole blocked' ? 'blocked' : 'conditional'
      draft.scope.purpose_keys = draft.scope.purpose_keys.filter(key => key.edge_id !== edge.edge_id)
      draft.baseline.conditional_edge_ids = [edge.edge_id]
      draft.baseline.conditional_purposes = [child]
    } else if (variant === 'unconfirmed scope') {
      storage.review_status = 'draft'
    } else {
      draft.baseline.conditional_purposes = [{ ...child, purpose: 'storage' }]
    }
    const directory = await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    const preview = await exportPreview(page)
    const permits = preview.permits!
    if (variant === 'whole blocked' || variant === 'both pending') {
      expect(preview.can_publish).toBe(true)
      expect(purposeDecision(permits, edge.edge_id, 'transit')).toMatchObject({
        result: variant === 'whole blocked' ? 'blocked' : 'review_required',
        reasons: expect.arrayContaining([expect.objectContaining({ reason: 'conditional_edge' }),
          expect.objectContaining({ reason: 'conditional_purpose' })]),
      })
      expect(view(permits, 'transit').edge_ids).toEqual(['spray3out'])
    } else {
      expect(preview.can_publish).toBe(false)
      const reasons = purposeDecision(permits, edge.edge_id, 'storage').reasons
      expect([...reasons, ...preview.checklist.issues]).toContainEqual(expect.objectContaining({
        reason: variant === 'unconfirmed scope' ? 'purpose_unconfirmed' : 'conditional_purpose_conflict',
      }))
      assertEmptyPermits(permits)
      await rejectRelease(page, local.origin, draft, directory)
    }
  })
}

for (const mode of ['confirmed exit', 'inventory only', 'missing mapping', 'independent pending', 'static conflict'] as const) {
  test('B2-04/05/09/10a stopped spray storage ' + mode, async ({ local, page }, info) => {
    await writeFile(local.device, syntheticDevice)
    const draft = local.buildV2(stopBuilder)
    if (mode === 'confirmed exit') draft.capabilities.find(row => row.capability_id === 'stock')!.exit_paths = [
      { edge_ids: ['spray3out'], purpose: 'transit', rule_applicability_ids: [], existing_stock_evidence: null },
    ]
    if (mode === 'missing mapping') draft.scope.mapping_ids = ['m-a']
    if (mode === 'independent pending') draft.baseline.conditional_purposes = [{ edge_id: 'spray3in', purpose: 'transit' }]
    if (mode === 'static conflict') {
      draft.purpose_permissions.find(row => row.edge_id === 'spray3in' && row.purpose === 'production')!.route_status = 'allowed'
      draft.scope.purpose_keys.push({ edge_id: 'spray3in', purpose: 'production' })
    }
    const directory = await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    await expect(canvas(page)).toHaveAttribute('data-edge-count', '2')
    const preview = await exportPreview(page)
    expect(preview.permits).not.toBeNull()
    const permits = preview.permits!
    expect(purposeDecision(permits, 'spray3in', 'production')).toMatchObject({ result: 'blocked', reasons: expect.arrayContaining([
      expect.objectContaining({ reason: 'stopped_spray' }),
    ]) })
    expect(purposeDecision(permits, 'spray3in', 'transit').result).toBe('review_required')
    expect(view(permits, 'permitted').edge_ids).not.toContain('spray3in')
    if (mode === 'missing mapping' || mode === 'static conflict') {
      expect(preview.can_publish).toBe(false)
      expect(preview.checklist.issues.map(issue => issue.code)).toContain(mode === 'missing mapping' ? 'SCOPE_OPEN' : 'BASELINE_CONFLICT')
      assertEmptyPermits(permits)
      if (mode === 'static conflict') expect(purposeDecision(permits, 'spray3in', 'storage').result).toBe('passed')
      await rejectRelease(page, local.origin, draft, directory)
      return
    }
    expect(preview.can_publish).toBe(true)
    expect(view(permits, 'storage').edge_ids).toEqual(['spray3in'])
    expect(purposeDecision(permits, 'spray3in', 'storage').result).toBe('passed')
    expect(preview.scope).toMatchObject({ mapping_ids: ['m-a', 'm-b'] })
    const exit = view(permits, 'storage').storage_exits.find(row => row.entry_key?.id === 'spray3in')
    expect(exit?.storage_exit_status).toBe(mode === 'confirmed exit' ? 'confirmed' : 'review_required')
    if (mode === 'confirmed exit') expect(exit?.witness_edge_ids).toEqual(['spray3out'])
    else {
      const modal = page.getByRole('dialog', { name: '发布预检' })
      await modal.locator('summary').filter({ hasText: /^暂存 · \d+ 节点/ }).click()
      await expect(modal.getByText('仅盘点可用 · 出路待核').first()).toBeVisible()
    }
    await publishAndReplay(page, local.origin, draft, directory, info.outputPath('frozen.json'), preview)
  })
}

const pvcBuilder = `
builder = V2Builder("pvc-oven", device)
builder.add_section("pvc", "pvc")
builder.add_node("in", kind="transfer", process_section_id="pvc", x=20, y=40)
builder.add_node("oven", binding_status="mapped", process_section_id="pvc", x=320, y=40)
builder.add_node("out", kind="transfer", process_section_id="pvc", x=620, y=40)
builder.add_mapping("m-a", "oven", "B2-A")
builder.add_capability("dry", "oven", "operation", operation="dry", step_codes=["dry"])
builder.add_capability("stock", "oven", "storage")
builder.add_capability("pass", "oven", "transport")
builder.add_capability("out", "out", "transport")
for capability in ["stock", "pass", "out"]:
    builder.attach_fit_rules({"type":"capability","id":capability})
builder.add_edge("in", "in", "oven").add_edge("out", "oven", "out")
builder.add_purpose("out", "transit", "allowed", capability_ids=["out"])
`

for (const [mode, variant] of [
  ['C', 'legal'], ['C', 'production'], ['C', 'permitted'],
  ['D', 'legal'], ['D', 'missing stock evidence'], ['D', 'production'], ['D', 'storage'], ['D', 'transit'], ['D', 'permitted'],
] as const) {
  test('B2-07/08 PVC ' + mode + ' ' + variant, async ({ local, page }, info) => {
    await writeFile(local.device, syntheticDevice)
    const stockEvidence = variant === 'missing stock evidence' ? 'None' : 'ev("stock-location")'
    const purposes = mode === 'C' && variant === 'legal' ? ['storage', 'transit'] :
      ['production', 'storage', 'transit'].includes(variant) ? [variant] : []
    const draft = local.buildV2(pvcBuilder + '\n' + [
      'builder.add_pvc_oven("oven", ' + JSON.stringify(mode) + ', exit_paths=[{"edge_ids":["out"],"purpose":"transit",',
      '    "rule_applicability_ids":[],"existing_stock_evidence":' + stockEvidence + '}])',
      'for purpose in ' + JSON.stringify(purposes) + ':',
      '    capability = {"production":"dry","storage":"stock","transit":"pass"}[purpose]',
      '    builder.add_purpose("in", purpose, "allowed", capability_ids=[capability])',
      'builder.select_all_confirmed()',
    ].join('\n'))
    if (variant === 'permitted') Object.assign(draft.edges[0], {
      route_status: 'allowed', production_capability_ids: ['dry'], storage_capability_ids: ['stock'], transit_capability_ids: ['pass'],
    })
    const directory = await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    const preview = await exportPreview(page)
    const permits = preview.permits!
    if (variant !== 'legal' && variant !== 'missing stock evidence') {
      expect(preview.can_publish).toBe(false)
      expect(preview.checklist.issues).toContainEqual(expect.objectContaining({ code: 'BASELINE_CONFLICT' }))
      assertEmptyPermits(permits)
      expect(purposeDecision(permits, 'out', 'transit')).toMatchObject({ result: 'passed', reasons: [] })
      await rejectRelease(page, local.origin, draft, directory)
      return
    }
    expect(preview.can_publish).toBe(true)
    expect(view(permits, 'production').edge_ids).not.toContain('in')
    expect(view(permits, 'storage').edge_ids).toEqual(mode === 'C' ? ['in'] : [])
    expect(view(permits, 'transit').edge_ids).toEqual(mode === 'C' ? ['in', 'out'] : ['out'])
    const exit = view(permits, 'storage').storage_exits.find(item => item.owner_key.type === 'pvc_oven_mode')
    expect(exit?.storage_exit_status).toBe(variant === 'missing stock evidence' ? 'review_required' : 'confirmed')
    if (variant === 'missing stock evidence') expect(exit?.reasons).toContainEqual(expect.objectContaining({ reason: 'existing_stock_evidence_missing' }))
    else expect(exit?.witness_edge_ids).toEqual(['out'])
    await publishAndReplay(page, local.origin, draft, directory, info.outputPath('oven-release.json'), preview)
    const release = JSON.parse(await readFile(join(directory, 'releases', '1.json'), 'utf8'))
    expect(release.capabilities).toContainEqual(expect.objectContaining({ operation: 'dry', step_codes: ['dry'] }))
  })
}

test('B2-02 PVC seal uses the spray operation and PVC step', async ({ local, page }) => {
  await writeFile(local.device, syntheticDevice)
  const draft = candidateScope(local.buildV2(pvcBuilder))
  await local.seed(draft)
  await open(page, local.origin, draft.model_id)
  await canvas(page).getByTestId('node:oven').click()
  await inspector(page).getByRole('button', { name: '登记涂胶', exact: true }).click()
  await button(page, /^保\s*存$/).click()
  await expect(header(page)).toContainText('修订 2')
  const stored = JSON.parse(await readFile(join(local.root, draft.model_id, 'draft.json'), 'utf8')) as DraftV2
  expect(stored.capabilities.filter(row => row.node_id === 'oven' && row.operation === 'spray')).toMatchObject([
    { kind: 'operation', operation: 'spray', step_codes: ['pvc_seal'] },
  ])
  await expect(inspector(page).getByRole('button', { name: '登记涂胶', exact: true })).toHaveCount(0)
})

test('B2-19 whole-shop candidate isolated projection preserves inspected physical directions and empty permits', async ({ local, page }) => {
  const data = fileURLToPath(new URL('../../../data/', import.meta.url))
  const source = join(data, 'topology', 'whole-shop-candidate', 'draft.json')
  const original = await readFile(source)
  const deviceSource = join(data, 'deviceConfig.json')
  const config = await readFile(deviceSource)
  const model = JSON.parse(original.toString()) as Draft
  await local.seed(model, { draftBytes: original })
  await writeFile(local.device, config)
  await open(page, local.origin, model.model_id)
  await expect(header(page)).toContainText('只读')
  await expect(canvas(page)).toHaveAttribute('data-edge-count', String(model.edges.length))
  const result = await page.request.get(local.origin + '/api/model', { params: { model_id: model.model_id } })
  expect(result.ok()).toBeTruthy()
  const state: { working_copy: Draft } = await result.json()
  expect(state.working_copy.scope).toMatchObject({ purpose: 'candidate', node_ids: [], edge_ids: [], mapping_ids: [] })
  await button(page, '基准许可图').click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '0')
  const coverage = {
    C01: ['weld-in', 'ed-1-skid-in', 'ed-2-skid-in', 'ed-1-buffer', 'ed-2-buffer', 'ed-f21', 'ed-emergency'],
    C02: ['pvc-1', 'pvc-2', 'pvc-3', 'pvc-bake-1', 'pvc-bake-2', 'pvc-buffer-1', 'pvc-buffer-2', 'sanding-1', 'sanding-2', 'sanding-3'],
    C03: [1, 2, 3].flatMap(line => ['precoat-sequence-' + line, 'topcoat-' + line + '-spray', 'topcoat-' + line + '-bake']),
    C04: ['postcoat-1', 'postcoat-2', 'postcoat-3'],
    C05: ['hub-145m', 'report-1', 'report-2', 'report-3'],
    C06: ['touchup-1-done', 'touchup-2-done', 'touchup-3-done', 'rework-1-prep', 'rework-2-prep', 'rework-3-prep', 'main-blacktop-dispatch'],
    C07: ['ring-exit-1', 'ring-exit-2', 'ring-exit-3', 'bridge-1-entry', 'bridge-2-entry', 'bridge-1-exit', 'bridge-2-exit'],
    C08: ['hrk-dispatch', 'hrk-wax-buffer', 'bypass-42-entry', 'bypass-41-blacktop', 'bypass-42-return', 'wax-transfer'],
    C09: ['line-exit-1', 'line-exit-2', 'line-exit-3', 'line-exit-purple', 'after-exit-1', 'after-exit-2', 'after-exit-3',
      'assembly-handoff-350', 'assembly-handoff-360'],
  }
  const nodes = state.working_copy.nodes.map(node => node.node_id)
  for (const [section, ids] of Object.entries(coverage)) expect(nodes, section).toEqual(expect.arrayContaining(ids))
  expect(state.working_copy.baseline).toMatchObject({
    pre_start_ids: ['topcoat-1-inlet', 'topcoat-2-inlet', 'topcoat-3-inlet'],
    spray_ids: ['topcoat-1-spray', 'topcoat-2-spray', 'topcoat-3-spray'],
    stopped_spray_ids: ['topcoat-3-spray'],
    conditional_edge_ids: expect.arrayContaining([1, 2, 3].flatMap(line => ['postcoat-' + line + '-to-hub', 'hub-to-report-' + line])),
  })
  expect(state.working_copy.mappings).toContainEqual(expect.objectContaining({ node_id: 'ed-f21', process_area: '预处理 F21储存线' }))
  for (const [id, from, to] of [
    ['touchup-1-done-to-ring-exit', 'touchup-1-done', 'ring-exit-1'],
    ['touchup-1-done-to-dispatch', 'touchup-1-done', 'report-1-dispatch'],
    ['ring-exit-1-to-bridge-transfer', 'ring-exit-1', 'ring-bridge-transfer'],
    ['hrk-dispatch-to-buffer', 'hrk-dispatch', 'hrk-wax-buffer'],
    ['hrk-direct-wax', 'hrk-dispatch', 'wax-transfer'],
    ['hrk-buffer-to-wax', 'hrk-wax-buffer', 'wax-transfer'],
    ['bypass-42-to-41', 'bypass-42-entry', 'bypass-41-blacktop'],
    ['bypass-41-to-42', 'bypass-41-blacktop', 'bypass-42-return'],
    ['wax-to-purple-exit', 'wax-transfer', 'line-exit-purple'],
  ]) {
    expect(state.working_copy.edges).toContainEqual(expect.objectContaining({ edge_id: id, from_id: from, to_id: to }))
  }
  expect(await readFile(source)).toEqual(original)
  expect(await readFile(deviceSource)).toEqual(config)
})

test('B2-03 same-direction duplicate requires independent physical evidence; one edge presents three purposes', async ({ local, page }) => {
  await open(page, local.origin, 'demo')
  await button(page, '＋ 连线').click()
  const modal = page.getByRole('dialog', { name: '新增连线' })
  await modal.getByLabel('起点').selectOption('b')
  await modal.getByLabel('终点').selectOption('t')
  await expect(modal.getByRole('button', { name: /^应\s*用$/ })).toBeDisabled()
  await modal.getByRole('button', { name: '查看已有连线 e1' }).click()
  const purposes = inspector(page).locator('details.property-section').filter({
    has: page.locator('summary').filter({ hasText: /^(加工|暂存|通过)$/ }),
  })
  await expect(purposes).toHaveCount(3)
  await expect(purposes.getByLabel('拟填状态')).toHaveCount(3)
  await expect(purposes.getByLabel('拟填状态').last()).toHaveValue('allowed')
  await button(page, '＋ 连线').click()
  await modal.getByLabel('起点').selectOption('b')
  await modal.getByLabel('终点').selectOption('t')
  await modal.getByLabel('通道 ID').fill('ch-demo-3')
  await modal.getByLabel(/按顺序登记站点/).fill('D3\nD4')
  await modal.getByLabel('证据来源').fill('实体通道图')
  await modal.getByLabel('证据版本或日期').fill('v3')
  await modal.getByLabel('证据定位').fill('D3 至 D4')
  await modal.getByRole('button', { name: '应用通道身份' }).click()
  await modal.getByRole('button', { name: /^应\s*用$/ }).click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '3')
  await button(page, '撤销').click()
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '2')
  await button(page, '重做').click()
  await button(page, /^保\s*存$/).click()
  await expect(header(page)).toContainText('修订 5')
  expect((await local.readDraft()).edges).toContainEqual(expect.objectContaining({
    from_id: 'b', to_id: 't', channel_identity: { channel_id: 'ch-demo-3', station_sequence: ['D3', 'D4'],
      evidence: { source: '实体通道图', version_or_date: 'v3', locator: 'D3 至 D4' } },
  }))
  await open(page, local.origin, 'demo')
  await expect(canvas(page)).toHaveAttribute('data-edge-count', '3')
})

const versionedBuilder = `
builder.add_pvc_oven("oven", "D")
builder.add_production_section("ps", "pvc", "dry", ["dry"], line_policy="local")
builder.add_role("start", "production_start", "oven", production_section_id="ps")
builder.add_relation("rel", "ps", "out")
builder.doc["baseline"]["pre_start_ids"] = ["oven"]
for version in [1, 2]:
    builder.add_catalog("types", version, "body_type", [
        {"code":"A","label":f"Model A {version}","source_kind":"source","source_missing":False},
    ])
    builder.add_condition_rule("rule", version, "interlock", f"requires fixture input {version}", ["shift"])
    builder.add_resource("meter", version, "throughput", targets=[{"type":"edge","id":"out"}],
        metering={"kind":"node","node_id":"oven","edge_ids":[]})
builder.attach_ra({"type":"edge","id":"out"}, "interlock", status="applicable", rule_ref={"id":"rule","version":2})
builder.select_all_confirmed()
`

test('B2-06 every candidate scope group rejects a structurally valid member', async ({ local, page }) => {
  await writeFile(local.device, syntheticDevice)
  const complete = local.buildV2(pvcBuilder + versionedBuilder)
  const attempts: string[] = []
  for (const group of scopeGroups) {
    const selected = complete.scope[group][0]
    expect(selected, group).toBeDefined()
    const draft = candidateScope({ ...structuredClone(complete), model_id: 'bad-' + group })
    Object.assign(draft.scope, { [group]: [selected] })
    const directory = await local.seed(draft)
    const previewResponse = await page.request.get(local.origin + '/api/model/export/preview', { params: binding(draft) })
    expect(previewResponse.status(), group).toBe(200)
    const preview = await previewResponse.json() as ExportPreview
    expect(preview.can_publish, group).toBe(false)
    expect(preview.checklist.issues.map(issue => issue.code), group).toContain('SCOPE_OPEN')
    expect(preview.checklist.issues.map(issue => issue.code), group).not.toContain('REF_MISSING')
    const response = await page.request.post(local.origin + '/api/model/export', {
      headers: writeHeaders(local.origin), data: binding(draft),
    })
    expect(response.status(), group).toBe(422)
    await expect(readFile(join(directory, 'releases', '1.json'))).rejects.toMatchObject({ code: 'ENOENT' })
    attempts.push(group)
  }
  expect(attempts).toEqual([...scopeGroups])
})

test('B2-17 third-batch objects preserve their business payload and versions through metadata-only editing', async ({ local, page }) => {
  await writeFile(local.device, syntheticDevice)
  const draft = candidateScope(local.buildV2(pvcBuilder + versionedBuilder))
  const directory = await local.seed(draft)
  await open(page, local.origin, draft.model_id)
  await button(page, '批量核对').click()
  const review = page.getByRole('dialog', { name: /^(批量核对|核对对象)$/ })
  const labels = [/^规则 · rule · 版本 2$/, /^规则适用性 · ra-7$/, /^清单 · types · 版本 2$/, /^共享资源 · meter · 版本 2 ·/]
  for (const label of labels) await review.getByRole('checkbox', { name: label }).check()
  const changed: string[] = []
  for (const label of labels) {
    const row = review.locator('.review-v2-item').filter({ has: page.locator('summary').filter({
      hasText: label.source.replace(/^\^|\$| ·$/g, ''),
    }) })
    await row.locator(':scope > summary').click()
    await row.locator('input[data-field="owner"]').fill('第二批核对人')
    await row.locator('input[data-field="effective_from"]').fill('2026-12-15')
    await row.locator('input[data-field="context"]').fill('baseline-A')
    await row.getByLabel('证据定位', { exact: true }).fill('第二批证据定位')
    changed.push(await row.locator(':scope > summary').innerText())
  }
  expect(changed).toHaveLength(4)
  await review.getByRole('button', { name: '预览核对' }).click()
  await review.getByRole('button', { name: '仅保存' }).click()
  await expect(review.getByText('已保存 · 修订 2')).toBeVisible()
  const saved = (JSON.parse(await readFile(join(directory, 'draft.json'), 'utf8'))) as DraftV2
  for (const [collection, identity, id] of [
    ['rules', 'rule_id', 'rule'], ['rule_applicability', 'applicability_id', 'ra-7'],
    ['catalogs', 'catalog_id', 'types'], ['resources', 'resource_id', 'meter'],
  ] as const) {
    const ignoreReview = (row: Record<string, unknown>) => {
      const { owner, effective_from, context, evidence, review_status, ...business } = row
      return business
    }
    const isEdited = (item: DraftV2[typeof collection][number]) =>
      (item as unknown as Record<string, unknown>)[identity] === id && (!('version' in item) || item.version === 2)
    expect(saved[collection].map(item => isEdited(item) ? ignoreReview(item) : item), collection)
      .toEqual(draft[collection].map(item => isEdited(item) ? ignoreReview(item) : item))
    const entry = saved[collection].find(isEdited)
    expect(entry).toMatchObject({
      owner: '第二批核对人', effective_from: '2026-12-15', context: 'baseline-A',
      evidence: [expect.objectContaining({ locator: '第二批证据定位' })],
    })
  }
  await open(page, local.origin, draft.model_id)
  expect(await readFile(join(directory, 'draft.json'), 'utf8')).toContain('第二批核对人')
})

test('B2-18 changing work context resets confirmation and requires explicit review and scope before republishing', async ({ local, page }, info) => {
  const draft = structuredClone(local.initial)
  draft.nodes = [draft.nodes[1]]
  draft.edges = []
  draft.mappings = []
  draft.purpose_permissions = []
  draft.capabilities = []
  draft.rules = []
  draft.rule_applicability = []
  draft.layout.nodes = { t: draft.layout.nodes.t }
  candidateScope(draft)
  draft.scope = { ...draft.scope, purpose: 'confirmed', node_ids: ['t'] }
  const directory = await local.seed(draft)
  await open(page, local.origin, draft.model_id)
  const first = await exportPreview(page)
  await publishAndReplay(page, local.origin, draft, directory, info.outputPath('prior.json'), first)
  await open(page, local.origin, draft.model_id)
  const context = inspector(page).getByLabel('基准工况')
  await context.fill('后续工况')
  await context.press('Tab')
  await button(page, /^保\s*存$/).click()
  await expect(header(page)).toContainText('修订 5')
  assertEmptyScope(await local.readDraft())
  await canvas(page).getByTestId('node:t').click()
  await inspector(page).getByRole('button', { name: '核对对象', exact: true }).click()
  const review = page.getByRole('dialog', { name: '核对对象' })
  const detail = review.locator('.review-v2-item')
  await detail.locator('input[data-field="context"]').fill('后续工况')
  await detail.getByLabel('证据定位', { exact: true }).fill('后续工况替代证据')
  await review.getByRole('button', { name: '预览核对' }).click()
  await review.getByRole('button', { name: '保存并确认 1 项' }).click()
  await expect(review.getByRole('heading', { name: '确认回执 · 修订 7' })).toBeVisible()
  assertEmptyScope(await local.readDraft())
  await open(page, local.origin, draft.model_id)
  await button(page, '发布预检').click()
  await button(page, '选择发布范围').click()
  const scope = page.getByRole('dialog', { name: '选择发布范围' })
  await scope.getByLabel('发布用途').selectOption('confirmed')
  await scope.locator('summary').filter({ hasText: /^节点 · / }).click()
  await scope.getByRole('checkbox', { name: /^节点 · t ·/ }).check()
  await button(page, '预览范围').click()
  await button(page, '应用范围到草稿').click()
  const preflight = page.waitForResponse(response => new URL(response.url()).pathname === '/api/model/export/preview')
  await button(page, '保存并预检').click()
  const preview = await (await preflight).json()
  const stored = await local.readDraft()
  expect(stored).toMatchObject({ revision: 8, scope: { purpose: 'confirmed', context: '后续工况', node_ids: ['t'] } })
  await publishAndReplay(page, local.origin, stored, directory, info.outputPath('reconfirmed.json'), preview)
  expect(await readFile(join(directory, 'releases', '4.json'))).toEqual(await readFile(info.outputPath('prior.json')))
})

test.describe('D4 same-line witnesses', () => {
  test.use({ sample: 'topcoat' })

  test('B2-10b an unlabelled intermediate node cannot conceal a cross-line route', async ({ local, page }) => {
    const draft = structuredClone(local.initial)
    draft.nodes.find(node => node.node_id === 'sort1')!.line = null
    draft.nodes.find(node => node.node_id === 'spray1')!.line = '2'
    await local.seed(draft)
    await open(page, local.origin, draft.model_id)
    const preview = await exportPreview(page)
    expect(preview.can_publish).toBe(false)
    assertEmptyPermits(preview.permits!)
    expect(purposeDecision(preview.permits!, 'spray1in', 'production')).toMatchObject({ result: 'passed', reasons: [] })
    const mismatch = preview.checklist.issues.find(issue => 'reason' in issue && issue.reason === 'same_line_path_mismatch')
    expect(mismatch).toMatchObject({
      code: 'BASELINE_CONFLICT', witness_edge_ids: ['sort1in', 'spray1in'],
    })
    await rejectRelease(page, local.origin, draft, local.directory)
    const modal = page.getByRole('dialog', { name: '发布预检' })
    const witness = modal.locator('.witness-path').filter({ has: page.getByRole('button', { name: '连线 · sort1in', exact: true }) }).first()
    await expect(witness.getByRole('button')).toHaveText(['连线 · sort1in', '连线 · spray1in'])
    await witness.getByRole('button', { name: '连线 · spray1in', exact: true }).click()
    await expect(inspector(page).getByLabel('终点')).toHaveValue('spray1')
  })
})
