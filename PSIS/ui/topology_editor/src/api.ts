import type {
  BackgroundUpload, Conflict, CreateModel, DraftState, EditModel, ErrorState, Issue,
  ExportPreview, ExportReceipt, ExportRequest, LabelPage, ModelList, PointPage, RecoveryRequest,
  RecoveryState, ReleaseState, SaveModel, ValidationState, PlcNames,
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
  constructor(readonly status: number, readonly issues: Issue[], readonly conflict?: Conflict) {
    super(issues[0]?.message ?? (status === 0 ? '请求未完成，请核对本机服务与已存状态' :
      status === 502 ? '无法读取本机服务的回执' : `请求失败（${status}）`))
  }
}

const query = (values: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(values).flatMap(([key, value]) => value === undefined ? [] : [[key, String(value)]])).toString()

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  try {
    const res = await fetch(path, { cache: 'no-store', signal: AbortSignal.timeout(15000), ...options })
    const body = await res.json().catch((error: unknown) => {
      if (error instanceof SyntaxError) throw new ApiError(502, [])
      throw error
    }) as T | ErrorState
    if ((body as ErrorState | null)?.api_version !== 1) throw new ApiError(502, [])
    if (!res.ok) {
      const error = body as ErrorState
      throw new ApiError(res.status, error.issues ?? [], error.conflict ?? undefined)
    }
    return body as T
  } catch (error) {
    if (error instanceof ApiError) throw error
    throw new ApiError(0, [])
  }
}

function json(method: string, body: object): RequestInit {
  return {
    method,
    headers: { 'Content-Type': 'application/json', 'X-PSIS-Editor': '1' },
    body: JSON.stringify(body),
  }
}

async function downloadRelease(model_id: string, revision: number) {
  try {
    const res = await fetch(`/api/model/release?${query({ model_id, revision, download: 'true' })}`, {
      cache: 'no-store', signal: AbortSignal.timeout(15000),
    })
    if (!res.ok) {
      const error = await res.json() as ErrorState
      throw new ApiError(res.status, error.issues ?? [])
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
  create: (body: CreateRequest) => request<DraftResponse>('/api/model', json('POST', body)),
  save: (body: EditRequest, confirm?: SaveModel['confirm']) => request<DraftResponse>('/api/model', json('PUT', { ...body, confirm } satisfies SaveModel)),
  validate: (body: EditRequest) => request<Validation>('/api/model/validate', json('POST', body)),
  recovery: (model_id: string) => request<RecoveryState>(`/api/model/recovery?${query({ model_id })}`),
  restore: (body: RecoveryRequest) => request<DraftResponse>('/api/model/recovery', json('POST', body)),
  exportPreview: (body: ExportRequest) => request<ExportPreview>(`/api/model/export/preview?${query(body)}`),
  publish: (body: ExportRequest) => request<ExportReceipt>('/api/model/export', json('POST', body)),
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
    },
  ),
  background: (model_id: string, path: string) => `/api/backgrounds?${query({ model_id, path })}`,
}
