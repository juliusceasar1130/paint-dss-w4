export type LeftPanelPreference = { width?: number; collapsed?: boolean }

export const leftPanelStorageKey = 'psis-editor:left-panel'
export const minimumPanelWidth = 220
export const maximumPanelWidth = 620
export const minimumCanvasWidth = 300

export function maxPanelWidth(workspace: number, inspector: number) {
  return Math.min(maximumPanelWidth, workspace - inspector - minimumCanvasWidth)
}

export function clampPanelWidth(width: number, maximum: number) {
  return Math.min(maximum, Math.max(minimumPanelWidth, width))
}

type PanelStorage = () => Pick<Storage, 'getItem' | 'setItem'>
const browserStorage: PanelStorage = () => window.localStorage

function parseLeftPanelPreference(raw: string | null): LeftPanelPreference {
  try {
    const saved: unknown = JSON.parse(raw ?? 'null')
    if (!saved || typeof saved !== 'object' || Array.isArray(saved)) return {}
    const { width, collapsed } = saved as Record<string, unknown>
    return {
      ...(typeof width === 'number' && Number.isFinite(width) && width >= minimumPanelWidth && width <= maximumPanelWidth
        ? { width } : {}),
      ...(typeof collapsed === 'boolean' ? { collapsed } : {}),
    }
  } catch {
    return {}
  }
}

export function readLeftPanelPreference(storage: PanelStorage = browserStorage): LeftPanelPreference {
  try {
    return parseLeftPanelPreference(storage().getItem(leftPanelStorageKey))
  } catch {
    return {}
  }
}

export function writeLeftPanelPreference(change: LeftPanelPreference, storage: PanelStorage = browserStorage) {
  try {
    const current = storage()
    const previous = parseLeftPanelPreference(current.getItem(leftPanelStorageKey))
    current.setItem(leftPanelStorageKey, JSON.stringify({ ...previous, ...change }))
  } catch {
    // The caller keeps the preference for the current page even when storage is blocked.
  }
}
