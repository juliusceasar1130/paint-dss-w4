import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Background as Grid, BackgroundVariant, BaseEdge, EdgeLabelRenderer, Handle, MarkerType, NodeChangeset, NodeResizer,
  Position as Side, ReactFlow, ViewportPortal, useReactFlow,
} from '@xyflow/react'
import type {
  Connection, Edge as FlowEdge, EdgeProps, Node as FlowNode, NodeProps, ResizeParams, Viewport,
} from '@xyflow/react'
import { api } from './api'
import type { Permission, Validation } from './api'
import { addEdge, graphKey, moveItem, positions, project, resizeGroup } from './graph'
import type { GraphLink } from './graph'
import { edgeKinds, nodeKinds, reviewed, routeStatuses } from './model'
import type { Background, Draft, ObjectRef, Position } from './model'
import { useSession } from './session'

type Items = ReturnType<typeof project>['items']
type CardData = {
  item: Items[number]
  review: string
  points: string
  toggleGroup: (id: string) => void
  resize?: { changing: () => void; finish: (id: string, bounds: ResizeParams) => void }
}
type Card = FlowNode<CardData, 'card'>
type Link = FlowEdge<{ link: GraphLink; color: string; active: boolean }, 'link'>

function NodeCard({ data, selected, isConnectable }: NodeProps<Card>) {
  const { item, review, points } = data
  const connectable = isConnectable && !item.group
  const handle = { isConnectable: connectable, isConnectableStart: connectable, isConnectableEnd: connectable }
  return <>
    <Handle type="target" id="in" position={Side.Left} {...handle} />
    {item.group ? <div data-testid={item.id} className={`group-card ${item.group.collapsed ? 'collapsed' : ''} ${selected ? 'selected' : ''}`}>
      <div className="group-title">
        <button type="button" className="nodrag nopan mini-toggle" aria-label={`${item.group.collapsed ? '展开' : '折叠'}分组 ${item.name}`}
          onClick={event => { event.stopPropagation(); data.toggleGroup(item.ref.id) }}>{item.group.collapsed ? '+' : '−'}</button>
        <span>{item.name}</span>
      </div>
      {item.group.collapsed && <span className="group-closed-caption">已折叠</span>}
      {selected && !item.group.collapsed && data.resize && <NodeResizer color="#17765e"
        handleClassName="nodrag nopan group-resize-handle" lineClassName="nodrag nopan group-resize-line"
        onResize={data.resize.changing} onResizeEnd={(_, bounds) => data.resize?.finish(item.ref.id, bounds)} />}
    </div> : <div data-testid={item.id} className={`process-card ${item.node?.kind} ${selected ? 'selected' : ''}`}>
      <div className="node-category"><span className="node-symbol" aria-hidden="true"></span>{item.node && nodeKinds[item.node.kind]}
        {item.node?.line && <span className="node-line">{item.node.line} 线</span>}
      </div>
      <div className="node-name" title={item.name}>{item.name}</div>
      <div className="node-footer"><span>{points}</span><span>{review}</span></div>
    </div>}
    <Handle type="source" id="out" position={Side.Right} {...handle} />
  </>
}

const colors = { allowed: '#17745e', conditional: '#ad6c20', blocked: '#a5454d', unknown: '#647a77' }
const dashes = { allowed: '', conditional: '7 5', blocked: '3 4', unknown: '2 5' }
function DirectionalEdge(props: EdgeProps<Link>) {
  const { id, sourceX, sourceY, targetX, targetY, markerEnd, data, selected } = props
  if (!data) return null
  const { link, color, active } = data
  const row = link.originals[0]
  const loop = link.source === link.target
  const reverse = targetX < sourceX
  const bend = Math.max(48, Math.min(155, Math.abs(targetX - sourceX) * .45))
  const extra = loop ? -112 - link.offset : reverse ? -86 + link.offset : link.offset
  const c1 = { x: sourceX + bend, y: sourceY + extra }
  const c2 = { x: targetX - bend, y: targetY + extra }
  const x = (sourceX + targetX + 3 * (c1.x + c2.x)) / 8
  const y = (sourceY + targetY + 3 * (c1.y + c2.y)) / 8
  const path = `M ${sourceX},${sourceY} C ${c1.x},${c1.y} ${c2.x},${c2.y} ${targetX},${targetY}`
  return <g data-edge-id={link.proxy ? undefined : row.edge_id} data-proxy-id={link.proxy ? id : undefined}>
    <BaseEdge id={id} path={path} interactionWidth={16} markerEnd={markerEnd}
      style={{ stroke: color, strokeWidth: selected ? 3.5 : active ? 2.5 : 1.8, strokeDasharray: link.proxy ? '6 4' : dashes[row.route_status] }} />
    {(selected || link.proxy) && <EdgeLabelRenderer>
      <span className="edge-label" style={{ transform: `translate(-50%,-50%) translate(${x}px,${y}px)`, color }}>
        {link.proxy ? `${link.originals.length} 条连线` : `${edgeKinds[row.kind]} · ${routeStatuses[row.route_status]}`}
      </span>
    </EdgeLabelRenderer>}
  </g>
}

const nodeTypes = { card: NodeCard }
const edgeTypes = { link: DirectionalEdge }
const emptyPermission: Permission = { state: 'invalid', node_ids: [], edge_ids: [], exclusions: [] }

function BackgroundImage({ draft, position, moving, onCommit }: {
  draft: Draft; position: Background; moving: boolean; onCommit: (position: Position) => void
}) {
  const { getZoom } = useReactFlow()
  const gesture = useRef<{ clientX: number; clientY: number; x: number; y: number; zoom: number } | null>(null)
  const [preview, setPreview] = useState<Position | null>(null)
  const [missing, setMissing] = useState(false)
  useEffect(() => { setMissing(false) }, [position.path, draft.model_id])
  const xy = preview ?? position
  return <>
    <ViewportPortal>
      <img className={`source-image ${moving ? 'nodrag nopan moving' : ''}`}
        src={api.background(draft.model_id, position.path)} alt="工艺底图" draggable={false}
        style={{ left: xy.x, top: xy.y, transform: `scale(${position.scale})`, visibility: !position.visible || missing ? 'hidden' : undefined }}
        onError={() => setMissing(true)}
        onPointerDown={event => {
          if (!moving) return
          event.stopPropagation()
          event.currentTarget.setPointerCapture(event.pointerId)
          gesture.current = { clientX: event.clientX, clientY: event.clientY, x: position.x, y: position.y, zoom: getZoom() }
        }}
        onPointerMove={event => {
          const start = gesture.current
          if (start) setPreview({ x: start.x + (event.clientX - start.clientX) / start.zoom, y: start.y + (event.clientY - start.clientY) / start.zoom })
        }}
        onPointerUp={event => {
          const start = gesture.current
          if (start) onCommit({ x: start.x + (event.clientX - start.clientX) / start.zoom, y: start.y + (event.clientY - start.clientY) / start.zoom })
          gesture.current = null
          setPreview(null)
        }}
        onPointerCancel={() => { gesture.current = null; setPreview(null) }}
      />
    </ViewportPortal>
    {missing && position.visible && <div className="background-warning" role="status">底图缺失或无法解码。草稿保留底图引用。</div>}
  </>
}

export type ViewMode = 'physical' | 'permission'
export type CanvasProps = {
  draft: Draft
  viewMode: ViewMode
  editable: boolean
  validation: Validation | null
  selected: ObjectRef
  select: (ref: ObjectRef) => void
  localGroup: string | null
  expanded: Set<string>
  toggleGroup: (id: string) => void
  fitSignal: number
  locateSignal: number
  panning?: boolean
  movingBackground: boolean
  frozenPermission?: Permission
  preview?: boolean
}

export function Canvas({ draft, viewMode, editable, validation, selected, select, localGroup, expanded,
  toggleGroup, fitSignal, locateSignal, panning = false, movingBackground, frozenPermission, preview }: CanvasProps) {
  const edit = useSession(state => state.edit)
  const flow = useReactFlow<Card, Link>()
  const canDragObjects = editable && !panning
  const canResizeGroups = canDragObjects && !movingBackground
  const dragging = useRef(false)
  const resizing = useRef(false)
  const markResize = useCallback(() => { resizing.current = true }, [])
  const finishResize = useCallback((id: string, bounds: ResizeParams) => {
    resizing.current = false
    if (canResizeGroups) edit('调整分组大小', model => resizeGroup(model, id, bounds))
  }, [canResizeGroups, edit])
  const viewOnly = viewMode === 'permission'
  const permission = viewOnly ? frozenPermission ?? validation?.permission ?? emptyPermission : undefined
  const projection = useMemo(() => project(draft, { localGroup, expanded, permission }), [draft, localGroup, expanded, permission])
  const mapping = validation?.mapping_summary
  const visibleNodes = useMemo<Card[]>(() => projection.items.map(item => {
    const target = item.node ? reviewed(preview ? draft : validation?.validated_draft ?? null, 'node', item.ref.id) : undefined
    const count = mapping?.nodes.find(node => node.node_id === item.ref.id)?.point_count
    const points = item.node?.binding_status === 'not_required' ? '不适用' : item.node?.binding_status === 'pending' ? '点数未知' :
      count == null ? '点数待核' : `${count} 点`
    return {
      id: item.id, type: 'card', parentId: item.parentId, position: item.relative,
      data: {
        item, points, review: target ? (target.review_status === 'confirmed' ? '已核' : '待核') : '待验证', toggleGroup,
        resize: item.group && canResizeGroups ? { changing: markResize, finish: finishResize } : undefined,
      },
      selected: selected.type === item.ref.type && selected.id === item.ref.id,
      ariaLabel: `${item.ref.type === 'node' ? '节点' : '分组'} ${item.name}`,
      className: item.group ? 'flow-group' : 'flow-process',
      style: item.group ? { width: item.group.collapsed ? 178 : item.group.width, height: item.group.collapsed ? 74 : item.group.height } : undefined,
      dragHandle: item.group && movingBackground ? '.group-title' : undefined,
    }
  }), [projection.items, validation, mapping, selected, toggleGroup, preview, draft, canResizeGroups, markResize, finishResize, movingBackground])
  const [localNodes, setLocalNodes] = useState<Card[]>(visibleNodes)
  useEffect(() => {
    if (!canResizeGroups) resizing.current = false
    if (!dragging.current && !resizing.current) setLocalNodes(visibleNodes)
  }, [visibleNodes, canResizeGroups])

  const links: Link[] = projection.links.map(link => {
    const edge = link.originals[0]
    const color = link.proxy ? '#405e59' : colors[edge.route_status]
    return {
      id: link.id, type: 'link', source: link.source, target: link.target, sourceHandle: 'out', targetHandle: 'in',
      data: { link, color, active: viewOnly }, markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
      selected: selected.type === 'proxy' ? selected.id === link.id : selected.type === 'edge' && !link.proxy && selected.id === edge.edge_id,
      ariaLabel: link.proxy ? `汇总连线 ${link.originals.length} 条` : `连线 ${edge.edge_id} ${routeStatuses[edge.route_status]}`,
      reconnectable: canDragObjects && !link.proxy,
    }
  })

  const initialFit = useRef(preview || (!Object.keys(draft.layout.nodes).length && !Object.keys(draft.layout.groups).length))
  const fitObserved = useRef(fitSignal)
  const locateObserved = useRef(locateSignal)
  const viewRef = useRef({ viewOnly, localGroup, populated: Boolean(projection.items.length) })
  useEffect(() => {
    const prior = viewRef.current
    viewRef.current = { viewOnly, localGroup, populated: Boolean(projection.items.length) }
    if ((prior.viewOnly !== viewOnly || prior.localGroup !== localGroup || (viewOnly && !prior.populated)) &&
        projection.items.length) {
      if (!viewOnly && !localGroup) void flow.setViewport(draft.layout.viewport)
      else void flow.fitView({ padding: .18, maxZoom: 1.1 })
    }
  }, [viewOnly, localGroup, flow, draft.layout.viewport, projection.items.length])
  useEffect(() => {
    if (!flow.viewportInitialized || !projection.items.length) return
    if (fitSignal !== fitObserved.current || initialFit.current) {
      const user = fitSignal !== fitObserved.current
      fitObserved.current = fitSignal
      initialFit.current = false
      void flow.fitView({ padding: .16, maxZoom: 1.15 }).then(fitted => {
        if (fitted && editable && !localGroup && user) {
          edit('适应画布', model => { model.layout.viewport = flow.getViewport() })
        }
      })
    }
  }, [flow, fitSignal, projection.items.length, editable, edit, localGroup])
  useEffect(() => {
    if (locateObserved.current === locateSignal) return
    locateObserved.current = locateSignal
    const id = selected.type === 'node' || selected.type === 'group' ? graphKey(selected.type, selected.id) : null
    const edge = selected.type === 'edge' ? draft.edges.find(edge => edge.edge_id === selected.id) : undefined
    const wanted = id ? [id] : edge ? [graphKey('node', edge.from_id), graphKey('node', edge.to_id)] : []
    if (wanted.length) {
      const frame = requestAnimationFrame(() => { void flow.fitView({ nodes: wanted.map(id => ({ id })), maxZoom: 1.1, padding: .5 }) })
      return () => cancelAnimationFrame(frame)
    }
  }, [locateSignal, selected, draft.edges, flow])
  const { x, y, zoom: scale } = draft.layout.viewport
  useEffect(() => {
    if (!viewOnly && !localGroup) void flow.setViewport({ x, y, zoom: scale })
  }, [viewOnly, localGroup, x, y, scale, flow])

  function endpoints(connection: Connection) {
    const source = projection.items.find(item => item.id === connection.source)?.ref
    const target = projection.items.find(item => item.id === connection.target)?.ref
    return source?.type === 'node' && target?.type === 'node' ? [source.id, target.id] : null
  }
  function writeViewport(event: unknown, viewport: Viewport) {
    if (event && editable && !localGroup) edit('平移或缩放画布', model => { model.layout.viewport = viewport })
  }
  function zoom(amount: number) {
    const viewport = flow.getViewport()
    const next = { ...viewport, zoom: Math.min(3, Math.max(.2, viewport.zoom * amount)) }
    void flow.setViewport(next)
    if (editable && !localGroup) edit('缩放画布', model => { model.layout.viewport = next })
  }

  const permissionEmpty = viewOnly && !permission?.node_ids.length
  return <div className={`canvas-body ${panning ? 'panning' : ''}`} data-testid="canvas" data-view={viewMode}
    data-node-count={projection.items.filter(item => item.ref.type === 'node').length}
    data-edge-count={projection.links.reduce((total, link) => total + link.originals.length, 0)}>
    <ReactFlow<Card, Link> nodes={localNodes} edges={links} nodeTypes={nodeTypes} edgeTypes={edgeTypes}
      defaultViewport={draft.layout.viewport} minZoom={.2} maxZoom={3}
      nodesDraggable={canDragObjects} nodesConnectable={canDragObjects} edgesReconnectable={canDragObjects}
      connectOnClick={canDragObjects}
      deleteKeyCode={null} multiSelectionKeyCode={null} selectionKeyCode={null}
      ariaLabelConfig={{ 'node.a11yDescription.default': '使用 Tab 选择对象，在右侧查看属性。' }}
      onNodesChange={changes => {
        const internal = [...changes.getByType('position'), ...changes.getByType('dimensions')]
        if (internal.length) setLocalNodes(nodes => new NodeChangeset<Card>(internal).applyTo(nodes))
      }}
      onNodeClick={(_, item) => select(item.data.item.ref)}
      onNodeDragStart={() => { dragging.current = true }}
      onNodeDragStop={(_, item) => {
        dragging.current = false
        if (canDragObjects) edit('移动画布对象', model => moveItem(model, item.data.item.ref, item.position))
      }}
      onEdgeClick={(_, item) => {
        const link = item.data?.link
        if (link) select(link.proxy ? { type: 'proxy', id: link.id } : { type: 'edge', id: link.originals[0].edge_id })
      }}
      onPaneClick={() => select({ type: 'model', id: draft.model_id })}
      onConnect={connection => {
        const ids = endpoints(connection)
        if (!canDragObjects || !ids) return
        const id = crypto.randomUUID()
        edit('新增连线', model => addEdge(model, ids[0], ids[1], id))
        select({ type: 'edge', id })
      }}
      onReconnect={(item, connection) => {
        const ids = endpoints(connection)
        const link = item.data?.link
        if (!canDragObjects || !ids || !link || link.proxy) return
        edit('重连边', model => {
          const row = model.edges.find(edge => edge.edge_id === link.originals[0].edge_id)
          if (row) [row.from_id, row.to_id] = ids
        })
      }}
      onMoveEnd={writeViewport}>
      <Grid color="#c8d4d0" gap={22} size={1.1} variant={BackgroundVariant.Dots} />
      {!preview && draft.layout.background && <BackgroundImage key={draft.layout.background.path} draft={draft}
        position={draft.layout.background} moving={editable && movingBackground}
        onCommit={position => edit('拖动底图', model => {
          if (model.layout.background) Object.assign(model.layout.background, position)
        })} />}
    </ReactFlow>
    {permissionEmpty && <div className="canvas-empty" role="status">
      <span className="empty-graphic" aria-hidden="true">⇢</span>
      <strong>{validation || frozenPermission ? '当前没有可显示的许可路径' : '等待本次许可校验'}</strong>
      <span>{validation?.permission.state === 'candidate' ? '当前工况范围为候选' : '在诊断区查看核验结果'}</span>
    </div>}
    {!viewOnly && !draft.nodes.length && !draft.groups.length && <div className="canvas-empty">
      <span className="empty-graphic" aria-hidden="true">⇢</span>
      <strong>从第一个工艺节点开始</strong><span>新建节点，或从设备标签新建绑定节点</span>
    </div>}
    <div className="canvas-zoom" aria-label="画布缩放">
      <button className="icon-button" aria-label="缩小画布" onClick={() => zoom(1 / 1.2)}>−</button>
      <button className="icon-button" aria-label="放大画布" onClick={() => zoom(1.2)}>+</button>
    </div>
  </div>
}

export function setCollapsed(draft: Draft, id: string) {
  const previous = positions(draft).groups.get(id)
  if (previous) draft.layout.groups = { ...draft.layout.groups, [id]: { ...previous, collapsed: !previous.collapsed } }
}
