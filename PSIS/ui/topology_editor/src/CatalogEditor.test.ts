import { describe, expect, it } from 'vitest'
import { readCatalogCsv } from './CatalogEditor'

describe('catalog file boundary', () => {
  it('decodes a UTF-8 BOM and preserves leading zeros', async () => {
    const csv = 'kind,code,label\nbody_type,003,车型\n'
    expect(await readCatalogCsv(new File(['\uFEFF', csv], 'a.csv'))).toBe(csv)
  })

  it('rejects invalid encoding and files over the byte limit', async () => {
    await expect(readCatalogCsv(new File([new Uint8Array([0xff])], 'bad.csv'))).rejects.toThrow('UTF-8')
    await expect(readCatalogCsv(new File([new Uint8Array(2 * 1024 * 1024 + 1)], 'large.csv'))).rejects.toThrow('2 MiB')
  })
})
