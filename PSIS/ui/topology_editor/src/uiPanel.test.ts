import { describe, expect, it, vi } from 'vitest'
import { clampPanelWidth, leftPanelStorageKey, maxPanelWidth, readLeftPanelPreference, writeLeftPanelPreference } from './uiPanel'

describe('LP01 left panel preference and dimensions', () => {
  it.each([null, '', '{', 'null', '[]', '[{"width":400}]', 'false', '620', '"folded"'])
  ('defaults when the stored value is missing or invalid (%s)', value => {
    const storage = { getItem: vi.fn(() => value), setItem: vi.fn() }
    expect(readLeftPanelPreference(() => storage)).toEqual({})
    expect(storage.getItem).toHaveBeenCalledWith(leftPanelStorageKey)
  })

  it.each([
    ['{"width":220,"collapsed":false}', { width: 220, collapsed: false }],
    ['{"width":620,"unknown":"ignored"}', { width: 620 }],
    ['{"width":299.5,"collapsed":"true"}', { width: 299.5 }],
    ['{"width":"430","collapsed":true}', { collapsed: true }],
    ['{"width":219,"collapsed":true}', { collapsed: true }],
    ['{"width":621,"collapsed":false}', { collapsed: false }],
    ['{"width":1e400,"collapsed":true}', { collapsed: true }],
    ['{"width":null,"collapsed":0}', {}],
  ])('accepts fields independently in %s', (value, expected) => {
    expect(readLeftPanelPreference(() => ({ getItem: () => value, setItem: vi.fn() }))).toEqual(expected)
  })

  it('tolerates unavailable storage and throwing read and write operations', () => {
    const unavailable = () => { throw new DOMException('Blocked', 'SecurityError') }
    expect(readLeftPanelPreference(unavailable)).toEqual({})
    expect(() => writeLeftPanelPreference({ collapsed: true }, unavailable)).not.toThrow()

    const readBlocked = { getItem: vi.fn(unavailable), setItem: vi.fn() }
    expect(readLeftPanelPreference(() => readBlocked)).toEqual({})
    expect(() => writeLeftPanelPreference({ width: 410 }, () => readBlocked)).not.toThrow()
    expect(readBlocked.setItem).not.toHaveBeenCalled()

    const writeBlocked = { getItem: () => '{"collapsed":true}', setItem: vi.fn(unavailable) }
    expect(() => writeLeftPanelPreference({ width: 410 }, () => writeBlocked)).not.toThrow()
    expect(writeBlocked.setItem).toHaveBeenCalledExactlyOnceWith(leftPanelStorageKey, '{"collapsed":true,"width":410}')
  })

  it('merges each change with the latest stored value and removes only the reset width', () => {
    let raw = '{"width":420}'
    const storage = () => ({ getItem: () => raw, setItem: (_key: string, value: string) => { raw = value } })
    writeLeftPanelPreference({ collapsed: true }, storage)
    expect(JSON.parse(raw)).toEqual({ width: 420, collapsed: true })
    writeLeftPanelPreference({ width: 320 }, storage)
    expect(JSON.parse(raw)).toEqual({ width: 320, collapsed: true })
    writeLeftPanelPreference({ width: undefined }, storage)
    expect(JSON.parse(raw)).toEqual({ collapsed: true })
  })

  it('clamps display at 296px in the smallest workspace and 620px on a wide screen', () => {
    expect(maxPanelWidth(820, 224)).toBe(296)
    expect(maxPanelWidth(1080, 224)).toBe(556)
    expect(maxPanelWidth(1480, 296)).toBe(620)
    expect(clampPanelWidth(210, 296)).toBe(220)
    expect(clampPanelWidth(420, 296)).toBe(296)
    expect(clampPanelWidth(420, 620)).toBe(420)
  })
})
