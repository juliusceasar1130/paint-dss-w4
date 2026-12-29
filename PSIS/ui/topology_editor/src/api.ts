import { identityIssues, objectKeyId, positiveIdentity, record, validKeyList } from './objectKey'
import type {
  BackgroundUpload, Conflict, CreateModel, DraftState, EditModel, ErrorState, Issue, IssueV2,
  ExportPreview, ExportReceipt, ExportRequest, LabelPage, ModelList, PointPage, RecoveryRequest,
  RecoveryState, ReleaseState, SaveModel, ValidationState, PlcNames, UpgradeApplyRequest, UpgradeApplyResponse,
  UpgradePreviewRequest, UpgradePreviewResponse, CatalogPreviewRequest, CatalogPreviewResponse,
  RulePreviewRequest, RulePreviewResponse,
} from './contracts.generated'

export type {
  Comparison, Conflict, DeviceLabel as Label, DevicePoint as Point, MappingSummary,
  ModelListItem as ModelSummary, Permission,
} from './contracts.generated'
export type DraftResponse = DraftState
export type Validation = ValidationState
export type EditRequest = EditModel
export type CreateRequest = CreateModel
export type Page<T> = Omit<LabelPage, 'items'> & { items: T[] }

export class ApiError extends Error {
  readonly retryable = false

  constructor(readonly status: number, readonly issues: (Issue | IssueV2)[], readonly conflict?: Conflict) {
    super(issues[0]?.message ?? (status === 0 ? '请求未完成，请核对本机服务与已存状态' :
      status === 502 ? '无法读取本机服务的回执' : `请求失败（${status}）`))
  }
}

const query = (values: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(values).flatMap(([key, value]) => value === undefined ? [] : [[key, String(value)]])).toString()

async function request<T>(path: string, options?: RequestInit, status = 200): Promise<T> {
  try {
    const res = await fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(15000), ...options })
    const body = await res.json().catch((error: unknown) => {
      if (error instanceof SyntaxError) throw new ApiError(res.ok ? 502 : res.status, [])
      throw error
    }) as T | ErrorState
    if (!res.ok) throw parseError(res.status, body)
    if (res.status !== status || (body as ErrorState | null)?.api_version !== 1) throw new ApiError(502, [])
    const issues = identityIssues(body)
    if (issues.length) throw new ApiError(502, issues)
    return body as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(0, [])
  }
}

export function parseError(status: number, body: unknown): ApiError {
  if (!record(body) || body.api_version !== 1 || !Array.isArray(body.issues) ||
      !body.issues.every(issue => record(issue) && typeof issue.code === 'string' && typeof issue.message === 'string')) {
    return new ApiError(status, [])
  }
  const error = body as ErrorState
  const issues = identityIssues(error)
  return new ApiError(status, issues.length ? issues : error.issues,
    issues.length || !record(error.conflict) ? undefined : error.conflict)
}

export function editPayload(body: EditRequest, confirm?: SaveModel['confirm'],
  version: '1.0' | '2.0' = body.working_copy?.schema_version ?? '2.0'): SaveModel {
  const { model_id, expected_revision, expected_device_sha256, working_copy, confirm_keys, withdraw_keys } = body
  const identity = identityIssues(body)
  if (identity.length) throw new ApiError(422, identity)
  const invalid = !positiveIdentity(expected_revision) ||
    (working_copy != null && (working_copy.schema_version !== version ||
      working_copy.model_id !== model_id || working_copy.revision !== expected_revision)) ||
    (version === '2.0' && (confirm !== undefined || Object.hasOwn(body, 'confirm'))) ||
    (version === '1.0' && (Object.hasOwn(body, 'confirm_keys') || Object.hasOwn(body, 'withdraw_keys'))) ||
    (!!confirm_keys?.length && !validKeyList(confirm_keys)) ||
    (!!withdraw_keys?.length && !validKeyList(withdraw_keys)) ||
    (!!confirm_keys?.length && !!withdraw_keys?.length &&
      confirm_keys.some(key => withdraw_keys.some(withdrawn => objectKeyId(withdrawn) === objectKeyId(key))))
  if (invalid) throw new ApiError(422, [{
    severity: 'error', code: 'FORMAT_INVALID', path: '', message: '编辑请求的对象键、版本或修订不符。',
    object_type: 'model', object_id: model_id, suggestion: '', source_paths: [], related_ids: [], keys: [],
  }])
  const legacy = confirm && Object.fromEntries(Object.entries(confirm).filter(([, ids]) => ids.length > 0))
  return {
    model_id, expected_revision, expected_device_sha256,
    ...(working_copy == null ? {} : { working_copy }),
    ...(confirm_keys?.length ? { confirm_keys } : {}),
    ...(withdraw_keys?.length ? { withdraw_keys } : {}),
    ...(legacy && Object.keys(legacy).length ? { confirm: legacy } : {}),
  }
}

function json(method: string, body: object): RequestInit {
  const issues = identityIssues(body)
  if (issues.length) throw new ApiError(422, issues)
  return {
    method,
    headers: { 'Content-Type': 'application/json', 'X-PSIS-Editor': '1' },
    body: JSON.stringify(body),
  }
}

async function downloadRelease(model_id: string, revision: number) {
  try {
    if (!positiveIdentity(revision)) throw new ApiError(422, [])
    const res = await fetch(`/api/model/release?${query({ model_id, revision, download: 'true' })}`, {
      cache: 'no-store', signal: AbortSignal.timeout(15000),
    })
    if (!res.ok) {
      throw parseError(res.status, await res.json().catch(() => null))
    }
    const name = res.headers.get('Content-Disposition')?.match(/filename="?([~\w.-]+\.json)"?(?:;|$)/i)?.[1]
    if (!name || !res.headers.get('Content-Type')?.startsWith('application/json')) throw new ApiError(502, [])
    return { name, blob: await res.blob() }
  } catch (err) {
    if (err instanceof ApiError) throw err
    throw new ApiError(0, [])
  }
}

export const api = {
  models: () => request<ModelList>('/api/models'),
  open: (model_id: string) => request<DraftResponse>(`/api/model?${query({ model_id })}`),
  create: (body: CreateRequest) => request<DraftResponse>('/api/model', json('POST', { ...body, schema_version: '2.0' }), 201),
  save: (body: EditRequest, confirm?: SaveModel['confirm']) => request<DraftResponse>('/api/model', json('PUT', editPayload(body, confirm))),
  validate: (body: EditRequest) => request<Validation>('/api/model/validate', json('POST', editPayload(body))),
  previewCatalogs: (body: CatalogPreviewRequest) =>
    request<CatalogPreviewResponse>('/api/model/catalogs/preview', json('POST', body)),
  previewRules: (body: RulePreviewRequest) =>
    request<RulePreviewResponse>('/api/model/rules/preview', json('POST', body)),
  upgradePreview: (body: UpgradePreviewRequest) =>
    request<UpgradePreviewResponse>('/api/model/upgrade/preview', json('POST', body)),
  upgrade: (body: UpgradeApplyRequest) =>
    request<UpgradeApplyResponse>('/api/model/upgrade', json('POST', body), 201),
  recovery: (model_id: string) => request<RecoveryState>(`/api/model/recovery?${query({ model_id })}`),
  restore: (body: RecoveryRequest) => request<DraftResponse>('/api/model/recovery', json('POST', body)),
  exportPreview: (body: ExportRequest) => request<ExportPreview>(`/api/model/export/preview?${query(body)}`),
  publish: (body: ExportRequest) => request<ExportReceipt>('/api/model/export', json('POST', body), 201),
  release: (model_id: string, revision: number) => request<ReleaseState>(`/api/model/release?${query({ model_id, revision })}`),
  downloadRelease,
  labels: (q = '', plc = '', offset = 0, limit = 50) =>
    request<LabelPage>(`/api/device-labels?${query({ q, plc: plc || undefined, offset, limit })}`),
  points: (process_area: string, expected_device_sha256: string, q: string, plc: string, offset: number, limit: number) =>
    request<PointPage>(`/api/device-labels/points?${query({
      process_area, expected_device_sha256, q, plc: plc || undefined, offset, limit,
    })}`),
  plcNames: () => request<PlcNames>('/api/plc-names'),
  upload: (model_id: string, file: File) => request<BackgroundUpload>(
    `/api/backgrounds?${query({ model_id })}`, {
      method: 'POST', headers: { 'Content-Type': file.type, 'X-PSIS-Editor': '1' }, body: file,
    }, 201,
  ),
  background: (model_id: string, path: string) => `/api/backgrounds?${query({ model_id, path })}`,
}
