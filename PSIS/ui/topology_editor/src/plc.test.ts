import { describe, expect, it } from 'vitest'
import { plcLabel, plcName } from './plc'

describe('PLC display annotations', () => {
  it('annotates known codes and falls back to the raw code', () => {
    const names = { L3FCC2: '面漆2 + 面漆烘房2' }
    expect(plcLabel('L3FCC2', names)).toBe('L3FCC2 · 面漆2 + 面漆烘房2')
    expect(plcName('L3FCC2', names)).toBe('面漆2 + 面漆烘房2')
    expect(plcLabel('L3F30', names)).toBe('L3F30')
    expect(plcName('L3F30', names)).toBeUndefined()
    expect(plcLabel('L3F30', null)).toBe('L3F30')
    expect(plcLabel('L3F30', { L3F30: '   ' })).toBe('L3F30')
    expect(plcName('L3F30', { L3F30: '  ' })).toBeUndefined()
  })

  it('ignores inherited object properties for exotic PLC codes', () => {
    const names = { L3FCC2: '面漆2 + 面漆烘房2' }
    for (const code of ['constructor', 'toString', '__proto__', 'hasOwnProperty', 'valueOf']) {
      expect(plcName(code, names)).toBeUndefined()
      expect(plcLabel(code, names)).toBe(code)
    }
  })
})