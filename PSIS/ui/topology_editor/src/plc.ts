export type PlcNameMap = Record<string, string> | null

export function plcName(code: string, names: PlcNameMap): string | undefined {
  if (!names || !Object.prototype.hasOwnProperty.call(names, code)) return undefined
  const name = names[code]
  return typeof name === 'string' && name.trim() ? name : undefined
}

export function plcLabel(code: string, names: PlcNameMap): string {
  const name = plcName(code, names)
  return name ? `${code} · ${name}` : code
}