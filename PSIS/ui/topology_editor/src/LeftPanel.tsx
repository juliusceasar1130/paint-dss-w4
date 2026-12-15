import { useLayoutEffect, useRef, useState } from 'react'
import type { CSSProperties, KeyboardEvent, PointerEvent, ReactNode } from 'react'
import { clampPanelWidth, maxPanelWidth, maximumPanelWidth, minimumCanvasWidth, minimumPanelWidth,
  readLeftPanelPreference, writeLeftPanelPreference } from './uiPanel'
import type { LeftPanelPreference } from './uiPanel'

const directoryId = 'device-directory'
const keyboardStep = 16
type Dimensions = { width: number; minimum: number; maximum: number }
type PanelDrag = { pointer: number; startX: number; width: number; target: HTMLDivElement }

function panelDimensions(grid: HTMLElement, left: HTMLElement, right: Element): Dimensions {
  return {
    width: left.getBoundingClientRect().width,
    minimum: Number.parseFloat(getComputedStyle(grid).getPropertyValue('--device-panel-aria-min')),
    maximum: maxPanelWidth(grid.getBoundingClientRect().width, right.getBoundingClientRect().width),
  }
}

function dragWidth(drag: PanelDrag, x: number, maximum: number) {
  const delta = x - drag.startX
  const initial = Math.min(drag.width, maximum)
  const width = clampPanelWidth(drag.width + delta, maximum)
  if ((delta > 0 && width > initial) || (delta < 0 && width < initial)) return width
}

export function useLeftPanel(token: number) {
  const [preference, setPreference] = useState(readLeftPanelPreference)
  const [locatedSession, setLocatedSession] = useState<number | null>(null)
  const [resizing, setResizing] = useState(false)
  const [preview, setPreview] = useState<number | undefined>()
  const [dimensions, setDimensions] = useState<Dimensions>({ width: minimumPanelWidth,
    minimum: minimumPanelWidth, maximum: maximumPanelWidth })
  const workspace = useRef<HTMLElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const inspector = useRef<Element>(null)
  const collapseButton = useRef<HTMLButtonElement>(null)
  const expandButton = useRef<HTMLButtonElement>(null)
  const focusToggle = useRef(false)
  const activeDrag = useRef<PanelDrag | null>(null)
  const collapsed = Boolean(preference.collapsed) && locatedSession !== token
  const customWidth = preview ?? preference.width

  useLayoutEffect(() => {
    const grid = workspace.current
    const left = panel.current
    const right = grid?.querySelector(':scope > .inspector')
    if (!grid || !left || !right) return
    inspector.current = right
    const measure = () => {
      const next = panelDimensions(grid, left, right)
      setDimensions(current => current.width === next.width && current.minimum === next.minimum && current.maximum === next.maximum
        ? current : next)
    }
    const observe = new ResizeObserver(measure)
    measure()
    observe.observe(grid)
    observe.observe(left)
    observe.observe(right)
    return () => observe.disconnect()
  }, [])

  useLayoutEffect(() => {
    if (!focusToggle.current) return
    focusToggle.current = false
    const recipient = collapsed ? expandButton : collapseButton
    recipient.current?.focus({ preventScroll: true })
  }, [collapsed])

  function currentDimensions() {
    if (workspace.current && panel.current && inspector.current) {
      return panelDimensions(workspace.current, panel.current, inspector.current)
    }
    return dimensions
  }

  function savePreference(change: LeftPanelPreference) {
    setPreference(current => ({ ...current, ...change }))
    writeLeftPanelPreference(change)
  }

  function endDrag() {
    const drag = activeDrag.current
    if (!drag) return
    activeDrag.current = null
    setPreview(undefined)
    setResizing(false)
    if (drag.target.hasPointerCapture(drag.pointer)) drag.target.releasePointerCapture(drag.pointer)
  }

  function changeFold(next: boolean) {
    endDrag()
    focusToggle.current = true
    setLocatedSession(null)
    savePreference({ collapsed: next })
  }

  function resetWidth() {
    endDrag()
    savePreference({ width: undefined })
  }

  function keyResize(event: KeyboardEvent<HTMLDivElement>) {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const { width, maximum } = currentDimensions()
    const options: Record<string, number> = {
      ArrowLeft: Math.min(width, clampPanelWidth(width - keyboardStep, maximum)),
      ArrowRight: clampPanelWidth(width < minimumPanelWidth ? minimumPanelWidth : width + keyboardStep, maximum),
      Home: minimumPanelWidth,
      End: maximum,
    }
    if (event.key === 'Enter') {
      event.preventDefault()
      resetWidth()
    } else if (Object.hasOwn(options, event.key)) {
      event.preventDefault()
      endDrag()
      const next = options[event.key]
      if (next !== width || (event.key === 'Home' || event.key === 'End') && next !== preference.width) {
        savePreference({ width: next })
      }
    }
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (!event.isPrimary || event.button !== 0 || activeDrag.current) return
    const target = event.currentTarget
    target.setPointerCapture(event.pointerId)
    event.preventDefault()
    target.focus({ preventScroll: true })
    activeDrag.current = { pointer: event.pointerId, startX: event.clientX, width: currentDimensions().width, target }
    setResizing(true)
  }

  function moveResize(event: PointerEvent<HTMLDivElement>) {
    const drag = activeDrag.current
    if (drag?.pointer !== event.pointerId) return
    setPreview(dragWidth(drag, event.clientX, dimensions.maximum))
  }

  function finishResize(event: PointerEvent<HTMLDivElement>) {
    const drag = activeDrag.current
    if (drag?.pointer !== event.pointerId) return
    const width = dragWidth(drag, event.clientX, currentDimensions().maximum)
    endDrag()
    if (width !== undefined && width !== preference.width) savePreference({ width })
  }

  function cancelResize(event: PointerEvent<HTMLDivElement>) {
    if (activeDrag.current?.pointer === event.pointerId) endDrag()
  }

  const style = {
    '--device-panel-minimum': `${minimumPanelWidth}px`,
    '--device-panel-maximum': `${maximumPanelWidth}px`,
    '--canvas-minimum': `${minimumCanvasWidth}px`,
    '--device-panel-width': customWidth === undefined ? undefined : `${customWidth}px`,
  } as CSSProperties

  return {
    workspaceProps: { ref: workspace, style, 'data-devices-collapsed': collapsed || undefined,
      'data-devices-custom-width': customWidth !== undefined || undefined, 'data-devices-resizing': resizing || undefined },
    reveal: () => { if (collapsed) setLocatedSession(token) },
    collapseControl: <button type="button" ref={collapseButton} className="icon-button device-fold-button"
      aria-label="收起设备目录" title="收起设备目录" aria-expanded={!collapsed} aria-controls={directoryId}
      onClick={() => changeFold(true)}><span aria-hidden="true">‹</span></button>,
    panelProps: {
      panel, collapsed,
      expandControl: <button type="button" ref={expandButton} hidden={!collapsed} className="device-rail-button"
        aria-label="展开设备目录" title="展开设备目录" aria-expanded={!collapsed} aria-controls={directoryId}
        onClick={() => changeFold(false)}><span aria-hidden="true">›</span>设备目录</button>,
      separator: <div className="device-panel-separator" role="separator" tabIndex={0} hidden={collapsed}
        aria-label="调整设备面板宽度" aria-orientation="vertical" aria-controls={directoryId}
        aria-valuemin={dimensions.minimum} aria-valuemax={dimensions.maximum} aria-valuenow={dimensions.width}
        onKeyDown={keyResize} onDoubleClick={resetWidth} onPointerDown={startResize} onPointerMove={moveResize}
        onPointerUp={finishResize} onPointerCancel={cancelResize} onLostPointerCapture={cancelResize} />,
    },
  }
}

export function LeftPanel({ panel, collapsed, expandControl, separator, children }:
  ReturnType<typeof useLeftPanel>['panelProps'] & { children: ReactNode }) {
  return <div ref={panel} className="left-device-panel">
    <div id={directoryId} className="device-panel-content" hidden={collapsed}>{children}</div>
    {separator}
    {expandControl}
  </div>
}
