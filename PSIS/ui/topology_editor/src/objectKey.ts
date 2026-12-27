import type { Draft, DraftV2, IssueV2, ObjectKey, Release, ReleaseV2 } from './contracts.generated'

export type DraftDocument = Draft | DraftV2
export type ReleaseDocument = Release | ReleaseV2
export type ModelDocument = DraftDocument | ReleaseDocument
export type LocationKey = ObjectKey | { type: 'group' | 'model' | 'process_section'; id: string } |
  { type: 'proxy'; source: string; target: string }

export const record = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value)
export const isDraftV1 = (value: unknown): value is Draft =>
  record(value) && value.schema_version === '1.0' && value.document_type === 'draft'
export const isDraftV2 = (value: unknown): value is DraftV2 =>
  record(value) && value.schema_version === '2.0' && value.document_type === 'draft'
export const isReleaseV1 = (value: unknown): value is Release =>
  record(value) && value.schema_version === '1.0' && value.document_type === 'release'
export const isReleaseV2 = (value: unknown): value is ReleaseV2 =>
  record(value) && value.schema_version === '2.0' && value.document_type === 'release'

export const positiveIdentity = (value: unknown): value is number =>
  typeof value === 'number' && Number.isSafeInteger(value) && value > 0

const plainTypes = new Set(['node', 'edge', 'mapping', 'capability', 'production_section', 'baseline_role',
  'production_relation', 'pvc_oven_mode', 'rule_applicability'])
const versionedTypes = new Set(['rule', 'catalog', 'resource'])
export const purposes = ['production', 'storage', 'transit'] as const

export function isObjectKey(key: unknown): key is ObjectKey {
  if (!record(key) || typeof key.type !== 'string' || typeof key.id !== 'string' || !key.id.trim()) return false
  const size = Object.keys(key).length
  if (key.type === 'purpose_permission') return size === 3 && purposes.some(purpose => key.purpose === purpose)
  if (versionedTypes.has(key.type)) return size === 3 && positiveIdentity(key.version)
  return size === 2 && plainTypes.has(key.type)
}

export function objectKeyId(key: ObjectKey): string {
  if (!isObjectKey(key)) throw new Error('FORMAT_INVALID: 无效对象键')
  return JSON.stringify([key.type, key.id, 'purpose' in key ? key.purpose : '', 'version' in key ? key.version : 0])
}

export function locationKeyId(key: LocationKey): string {
  if (key.type === 'proxy') return JSON.stringify([key.type, key.source, key.target])
  if (key.type === 'group' || key.type === 'model' || key.type === 'process_section') {
    return JSON.stringify([key.type, key.id])
  }
  if (!isObjectKey(key)) throw new Error('FORMAT_INVALID: 无效定位键')
  return objectKeyId(key)
}

// Python compares Unicode code points. JS relational string comparison uses UTF-16 code units.
function unicodeOrder(a: string, b: string): number {
  const left = Array.from(a)
  const right = Array.from(b)
  for (let i = 0; i < Math.min(left.length, right.length); i++) {
    const difference = left[i].codePointAt(0)! - right[i].codePointAt(0)!
    if (difference) return difference
  }
  return left.length - right.length
}

export function objectKeyOrder(a: ObjectKey, b: ObjectKey): number {
  if (!isObjectKey(a) || !isObjectKey(b)) throw new Error('FORMAT_INVALID: 无效排序键')
  return unicodeOrder(a.type, b.type) || unicodeOrder(a.id, b.id) ||
    unicodeOrder('purpose' in a ? a.purpose : '', 'purpose' in b ? b.purpose : '') ||
    (('version' in a ? a.version : 0) - ('version' in b ? b.version : 0))
}

export const canonicalKeys = (keys: readonly ObjectKey[]) =>
  [...new Map(keys.map(key => [objectKeyId(key), key])).values()].sort(objectKeyOrder)

export function validKeyList(value: unknown): value is ObjectKey[] {
  return Array.isArray(value) && value.every(isObjectKey) && canonicalKeys(value).length === value.length
}

export const cloneDocument = <T>(value: T): T => structuredClone(value)

const identityFields = new Set(['version', 'revision', 'source_revision', 'expected_revision',
  'current_revision', 'initial_revision'])

export function identityIssues(value: unknown): IssueV2[] {
  const issues: IssueV2[] = []
  function visit(item: unknown, path: string) {
    if (Array.isArray(item)) {
      item.forEach((entry, index) => visit(entry, `${path}/${index}`))
      return
    }
    if (!record(item) || path.endsWith('/layout/nodes') || path.endsWith('/layout/groups')) return
    for (const [field, entry] of Object.entries(item)) {
      const pointer = `${path}/${field.replaceAll('~', '~0').replaceAll('/', '~1')}`
      if (identityFields.has(field) &&
          entry !== null && !positiveIdentity(entry)) {
        issues.push({
          severity: 'error', code: 'FORMAT_INVALID', object_type: 'model', object_id: null,
          path: pointer, message: '身份整数必须为安全正整数。', suggestion: '检查源文件中的版本或修订号。',
          related_ids: [], keys: [], source_paths: [], related_objects: [], witness_edge_ids: [], purpose: null,
          version: null, reason: null,
        })
      } else visit(entry, pointer)
    }
  }
  visit(value, '')
  return issues
}
