import { test as base, expect } from '@playwright/test'
import { spawn, execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdir, readdir, readFile, writeFile } from 'node:fs/promises'
import { createServer } from 'node:net'
import { join } from 'node:path'
import { once } from 'node:events'
import { fileURLToPath } from 'node:url'
import type { Draft } from '../src/model'

export { expect }
const samples = fileURLToPath(new URL('../../../tests/fixtures/topology/', import.meta.url))
const source = fileURLToPath(new URL('../../../src/psis/', import.meta.url))
const sha256 = (bytes: Buffer) => createHash('sha256').update(bytes).digest('hex')

async function optionalBytes(path: string) {
  return readFile(path).catch(error => {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') return null
    throw error
  })
}

type LocalModel = {
  origin: string
  root: string
  directory: string
  draft: string
  device: string
  initial: Draft
  initialDevice: Buffer
  readDraft: () => Promise<Draft>
  python: string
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
  local: LocalModel
}>({
  sample: ['demo', { option: true }],
  local: async ({ browser, context, sample }, use, info) => {
    const python = process.env.PSIS_EDITOR_PYTHON
    if (!python) throw new Error('Set PSIS_EDITOR_PYTHON to the isolated Python installation of the PSIS production wheel.')
    const originModule = execFileSync(python, ['-c', 'import psis; print(psis.__file__)'], { encoding: 'utf8' }).trim()
    if (originModule.toLowerCase().replaceAll('\\', '/').startsWith(source.toLowerCase().replaceAll('\\', '/'))) {
      throw new Error(`PSIS is importing the source checkout. Set PSIS_EDITOR_PYTHON to the installed wheel. ${originModule}`)
    }
    const root = info.outputPath('models')
    const initialBytes = await readFile(join(samples, `${sample}_draft.json`))
    const initial = JSON.parse(initialBytes.toString()) as Draft
    const directory = join(root, initial.model_id)
    const draft = join(directory, 'draft.json')
    const device = info.outputPath('device.json')
    const initialDevice = await readFile(join(samples, `${sample}_device.json`))
    await mkdir(directory, { recursive: true })
    await writeFile(draft, initialBytes)
    await writeFile(join(directory, 'revision.counter'), String(initial.revision))
    await writeFile(device, initialDevice)

    const port = await unusedPort()
    const origin = `http://127.0.0.1:${port}`
    const external: string[] = []
    await context.route(url => url.origin !== origin && url.protocol !== 'blob:' && url.protocol !== 'data:', async route => {
      external.push(route.request().url())
      await route.abort()
    })
    const service = spawn(python, ['-m', 'psis.topology_editor', '--model-root', root,
      '--device-config', device, '--port', String(port)], {
      windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'],
      env: { ...process.env, PYTHONIOENCODING: 'utf8' },
    })
    const closed = once(service, 'close')
    let serviceLog = ''
    service.stdout.on('data', data => { serviceLog += data.toString() })
    service.stderr.on('data', data => { serviceLog += data.toString() })
    try {
      await expect.poll(async () => {
        try { return (await fetch(origin, { signal: AbortSignal.timeout(700) })).status }
        catch { return 0 }
      }, { timeout: 10_000, message: 'Installed PSIS wheel serves the built index' }).toBe(200)
      await use({ origin, root, directory, draft, device, initial, initialDevice, python,
        readDraft: async () => JSON.parse(await readFile(draft, 'utf8')) as Draft })
    } finally {
      if (service.exitCode === null && service.signalCode === null) service.kill()
      await closed
      await info.attach('isolated local service', { body: `${originModule}\n${serviceLog}`, contentType: 'text/plain' })
      const finalDraft = await optionalBytes(draft)
      const finalDevice = await optionalBytes(device)
      const releaseDirectory = join(directory, 'releases')
      const versions = await readdir(releaseDirectory).catch(error => {
        if ((error as NodeJS.ErrnoException).code === 'ENOENT') return []
        throw error
      })
      const releases = await Promise.all(versions.sort().map(async file => ({
        file, sha256: sha256(await readFile(join(releaseDirectory, file))),
      })))
      let revision = null
      try { revision = finalDraft ? JSON.parse(finalDraft.toString()).revision : null }
      catch (error) { if (!(error instanceof SyntaxError)) throw error }
      await info.attach('offline fixture evidence', { contentType: 'application/json', body: JSON.stringify({
        fixture: sample, model_id: initial.model_id, browser: browser.version(),
        initial: { revision: initial.revision, draft_sha256: sha256(initialBytes), device_sha256: sha256(initialDevice) },
        final: { revision, draft_sha256: finalDraft && sha256(finalDraft), device_sha256: finalDevice && sha256(finalDevice) },
        releases, external_requests: external.length,
      }, null, 2) })
      expect(external, 'Browser traffic stays on the assigned loopback origin').toEqual([])
    }
  },
})
