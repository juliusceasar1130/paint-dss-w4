import { useEffect, useState } from 'react'
import type { InputHTMLAttributes, ReactNode } from 'react'
import type { Evidence } from './contracts.generated'

export function TextField({ label, value, commit, field, multiline, ...props }: {
  label: string; value: string; commit: (value: string) => void; field?: string; multiline?: boolean
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange'>) {
  const [text, setText] = useState(value)
  useEffect(() => { setText(value) }, [value])
  return <label className="field">
    <span>{label}</span>
    {multiline ? <textarea data-field={field} value={text} disabled={props.disabled} placeholder={props.placeholder}
      onChange={event => setText(event.target.value)} onBlur={() => { if (text !== value) commit(text) }} /> :
      <input {...props} data-field={field} value={text} onChange={event => setText(event.target.value)}
        onBlur={() => { if (text !== value) commit(text) }}
        onKeyDown={event => { if (event.key === 'Enter' && !event.nativeEvent.isComposing) event.currentTarget.blur() }} />}
  </label>
}

export function Choice<T extends string>({ label, value, options, commit, disabled, field, empty }: {
  label: string; value: T | ''; options: Record<T, string> | { value: T; label: string }[]
  commit: (value: T | '') => void; disabled?: boolean; field?: string; empty?: string
}) {
  const items = Array.isArray(options) ? options : Object.entries(options).map(([value, label]) => ({ value, label: label as string }))
  return <label className="field">
    <span>{label}</span>
    <select value={value} onChange={event => commit(event.target.value as T | '')} disabled={disabled} data-field={field}>
      {empty !== undefined && <option value="">{empty}</option>}
      {items.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
    </select>
  </label>
}

export function NumericField({ label, value, commit, positive = false, field, disabled }: {
  label: string; value: number; commit: (value: number) => void; positive?: boolean; field?: string; disabled?: boolean
}) {
  return <TextField label={label} value={String(value)} type="number" step="any" min={positive ? '0.01' : undefined}
    field={field} disabled={disabled} commit={valueText => {
      const number = Number(valueText)
      if (valueText && Number.isFinite(number) && (!positive || number > 0)) commit(number)
    }} />
}

export function Section({ label, children, initiallyOpen = true }: {
  label: string; children: ReactNode; initiallyOpen?: boolean
}) {
  return <details className="property-section" open={initiallyOpen}>
    <summary>{label}</summary><div className="property-fields">{children}</div>
  </details>
}
export function EvidenceFields({ value, change, prefix = '', disabled }: {
  value: Evidence; change: (value: Evidence) => void; prefix?: string; disabled?: boolean
}) {
  const fields = { source: '证据来源', version_or_date: '证据版本或日期', locator: '证据定位' } as const
  return <div className="field-grid">{(Object.keys(fields) as (keyof Evidence)[]).map(field =>
    <label className="field" key={field}><span>{prefix}{fields[field]}</span>
      <input data-field={field} disabled={disabled} value={value[field]}
        onChange={event => change({ ...value, [field]: event.target.value })} />
    </label>)}</div>
}

export function MultiChoice<T extends string>({ label, options, value, commit, disabled, field }: {
  label: string; options: { value: T; label: string }[]; value: readonly T[]; commit: (value: T[]) => void
  disabled?: boolean; field?: string
}) {
  return <fieldset className="member-list" data-field={field}><legend>{label}</legend>
    {options.map(option => <label key={option.value}>
      <input type="checkbox" checked={value.includes(option.value)} disabled={disabled}
        onChange={event => commit(event.target.checked ? [...value, option.value] : value.filter(id => id !== option.value))} />
      {option.label}
    </label>)}
    {!options.length && <span className="muted">暂无可选对象</span>}
  </fieldset>
}
