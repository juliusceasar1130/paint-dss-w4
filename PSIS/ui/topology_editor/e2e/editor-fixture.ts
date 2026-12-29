import { test as base, expect } from '@playwright/test'
import type { BrowserContext } from '@playwright/test'
import { spawn, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, readdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { join } from 'node:path'
import { once } from 'node:events'
import { fileURLToPath } from 'node:url'
import type { Draft, DraftV2 } from '../src/model'

export { expect }
const samples = fileURLToPath(new URL('../../../tests/fixtures/topology/', import.meta.url))
const helpers = fileURLToPath(new URL('../../../tests/', import.meta.url))
export const sha256 = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex')

export async function blockExternalRequests(context: BrowserContext, origin: string, external: string[] = []) {
  await context.route(url => url.origin !== origin && url.protocol !== 'blob:' && url.protocol !== 'data:', async route => {
    external.push(route.request().url())
    await route.abort()
  })
  return external
}

async function optionalBytes(path: string) {
  return readFile(path).catch(error => {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw error
  })
}

export const scopeGroups = [
  'node_ids', 'edge_ids', 'mapping_ids', 'purpose_keys', 'capability_ids', 'production_section_ids',
  'baseline_role_ids', 'production_relation_ids', 'pvc_oven_node_ids', 'rule_applicability_ids',
  'rule_refs', 'catalog_refs', 'resource_refs',
] as const

export function candidateScope<T extends Draft | DraftV2>(draft: T): T {
  Object.assign(draft.scope, { purpose: 'candidate' }, Object.fromEntries(scopeGroups.map(key => [key, []])))
  return draft
}

export type LocalModel = {
  origin: string
  root: string
  directory: string
  draft: string
  device: string
  initial: DraftV2
  initialDevice: Buffer
  readDraft: () => Promise<DraftV2>
  seed: (document: Draft | DraftV2, assets?: { draftBytes?: Buffer; releaseBytes?: Buffer }) => Promise<string>
  seedLegacy: () => Promise<string>
  buildV2: (script: string) => DraftV2
  python: string
  external: string[]
}

async function unusedPort() {
  const socket = createServer().listen(0, '127.0.0.1')
  await once(socket, 'listening')
  const port = socket.address()
  const closed = once(socket, 'close')
  socket.close()
  await closed
  if (!port || typeof port === 'string') throw new Error('Local test port unavailable')
  return port.port
}

export const test = base.extend<{
  sample: 'demo' | 'topcoat'
  catalogPgFixture: boolean
  local: LocalModel
}>({
  sample: ['demo', { option: true }],
  catalogPgFixture: [false, { option: true }],
  local: async ({ browser, context, sample, catalogPgFixture }, use, info) => {
    const python = process.env.PSIS_EDITOR_PYTHON
    if (!python) throw new Error('Set PSIS_EDITOR_PYTHON to the isolated Python installation of the PSIS production wheel.')
    const originModule = execFileSync(python, ['-I', '-B', '-c',
      'from pathlib import Path; import sys, sysconfig, psis; p = Path(psis.__file__).resolve(); assert sys.prefix != sys.base_prefix and p.is_relative_to(Path(sysconfig.get_path("purelib")).resolve()), p; print(p)',
    ], { encoding: 'utf8' }).trim()
    const root = info.outputPath('models')
    const initialBytes = execFileSync(python, ['-I', '-B', '-c', [
      'import json, pathlib, sys',
      'sys.path.insert(0, sys.argv[1])',
      'import topology_v2_helpers as fixtures',
      'sample = sys.argv[2]',
      'legacy = json.loads(pathlib.Path(sys.argv[3]).read_bytes())',
      'model = getattr(fixtures, sample + "_v2_dict")(revision=legacy["revision"])',
      'model["layout"] = legacy["layout"]',
      'print(json.dumps(model))',
    ].join('\n'), helpers, sample, join(samples, `${sample}_draft.json`)])
    const initial = JSON.parse(initialBytes.toString()) as DraftV2
    const directory = join(root, initial.model_id)
    const draft = join(directory, 'draft.json')
    const device = info.outputPath('device.json')
    const initialDevice = await readFile(join(samples, `${sample}_device.json`))
    await mkdir(directory, { recursive: true })
    await writeFile(draft, initialBytes)
    await writeFile(join(directory, 'revision.counter'), String(initial.revision))
    await writeFile(device, initialDevice)
    const seeded = new Map([[initial.model_id, { draft_sha256: sha256(initialBytes), revision: initial.revision }]])

    const port = await unusedPort()
    const origin = `http://127.0.0.1:${port}`
    const external = await blockExternalRequests(context, origin)
    const entry = catalogPgFixture ? ['-c', [
      'from psis.topology_editor import catalog_source',
      'from psis.topology_editor.__main__ import main',
      'catalog_source.read_pg_snapshot = lambda: ({"body_type": {"SUV": "SUV", "MPV": "MPV", "SEDAN": "SEDAN", "004": "PG model"}, "color": {"007": "PG color"}}, "2026-12-28T08:00:00+08:00")',
      'main()',
    ].join('\n')] : ['-m', 'psis.topology_editor']
    const service = spawn(python, ['-I', '-B', ...entry, '--model-root', root,
      '--device-config', device, '--port', String(port)], {
      windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONIOENCODING: 'utf8' },
    })
    const closed = once(service, 'close')
    let serviceLog = ''
    service.stdout.on('data', data => { serviceLog += data.toString() })
    service.stderr.on('data', data => { serviceLog += data.toString() })
    const seed: LocalModel['seed'] = async (document, { draftBytes = Buffer.from(JSON.stringify(document)), releaseBytes } = {}) => {
      if (!/^[a-zA-Z0-9_-]+$/.test(document.model_id)) throw new Error('Invalid fixture model ID')
      const path = join(root, document.model_id)
      await mkdir(path, { recursive: true })
      await writeFile(join(path, 'draft.json'), draftBytes)
      seeded.set(document.model_id, { draft_sha256: sha256(draftBytes), revision: document.revision })
      const frozen = releaseBytes ? JSON.parse(releaseBytes.toString()) : null
      await writeFile(join(path, 'revision.counter'), String(Math.max(document.revision, frozen?.revision ?? 0)))
      if (releaseBytes && frozen) {
        expect(frozen.model_id).toBe(document.model_id)
        await mkdir(join(path, 'releases'), { recursive: true })
        await writeFile(join(path, 'releases', `${frozen.revision}.json`), releaseBytes)
      }
      return path
    }
    try {
      await expect.poll(async () => {
        try { return (await fetch(origin, { signal: AbortSignal.timeout(700) })).status }
        catch { return 0 }
      }, { timeout: 10_000, message: 'Installed PSIS wheel serves the built index' }).toBe(200)
      await use({ origin, root, directory, draft, device, initial, initialDevice, python, external,
        readDraft: async () => JSON.parse(await readFile(draft, 'utf8')) as DraftV2,
        buildV2: script => JSON.parse(execFileSync(python, ['-I', '-B', '-c', [
          'import json, pathlib, sys',
          'sys.path.insert(0, sys.argv[1])',
          'from topology_v2_helpers import V2Builder, ev',
          'device = pathlib.Path(sys.argv[2]).read_bytes()',
          script,
          'print(json.dumps(builder.build().model_dump(mode="json")))',
        ].join('\n'), helpers, device], { encoding: 'utf8' })),
        seed,
        seedLegacy: async () => {
          const [draftBytes, releaseBytes] = await Promise.all([
            readFile(join(samples, 'demo_draft.json')), readFile(join(samples, 'demo_release.json')),
          ])
          return seed(JSON.parse(draftBytes.toString()), { draftBytes, releaseBytes })
        },
      })
    } finally {
      if (service.exitCode === null && service.signalCode === null) service.kill()
      await closed
      await info.attach('isolated local service', { body: `${originModule}\n${serviceLog}`, contentType: 'text/plain' })
      const finalDevice = await optionalBytes(device)
      const ids = (await readdir(root, { withFileTypes: true })).filter(entry => entry.isDirectory()).map(entry => entry.name)
      const models = await Promise.all(ids.sort().map(async modelId => {
        const path = join(root, modelId)
        const finalDraft = await optionalBytes(join(path, 'draft.json'))
        const releaseDirectory = join(path, 'releases')
        const versions = await readdir(releaseDirectory).catch(error => {
          if ((error as NodeJS.ErrnoException).code === 'ENOENT') return []
          throw error
        })
        const releases = await Promise.all(versions.sort().map(async file => ({
          file, sha256: sha256(await readFile(join(releaseDirectory, file))),
        })))
        let revision = null
        try { revision = finalDraft ? JSON.parse(finalDraft.toString())?.revision ?? null : null }
        catch (error) { if (!(error instanceof SyntaxError)) throw error }
        return { model_id: modelId, initial: seeded.get(modelId) ?? null,
          final: { revision, draft_sha256: finalDraft && sha256(finalDraft) }, releases }
      }))
      await info.attach('offline fixture evidence', { contentType: 'application/json', body: JSON.stringify({
        fixture: sample, browser: browser.version(), models,
        initial_device_sha256: sha256(initialDevice), final_device_sha256: finalDevice && sha256(finalDevice),
        external_requests: external.length,
      }, null, 2) })
      expect(external, 'Browser traffic stays on the assigned loopback origin').toEqual([])
    }
  },
})
