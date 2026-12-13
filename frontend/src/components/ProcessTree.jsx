import { useCallback, useEffect, useMemo, useRef } from 'react'
import {
  Background, BackgroundVariant, Controls, Handle, MarkerType, Position,
  ReactFlow, ReactFlowProvider, useNodesState, useReactFlow,
} from '@xyflow/react'
import '@xyflow/react/dist/style.css'
import { Box, Cpu } from 'lucide-react'
import { THREAD_H, THREAD_W, layoutTree, threadPosition } from '../treeLayout.js'

const cx = (...parts) => parts.filter(Boolean).join(' ')

function ProcessNode({ data }) {
  const { p, selected } = data
  return (
    <div className={cx('pnode', selected && 'is-selected', !p.alive && 'is-dead', p.orphaned && 'is-orphan')}>
      <Handle type="target" position={Position.Top} />
      <div className="pnode-head">
        <span className="pnode-icon"><Box size={18} /></span>
        <div className="pnode-title">
          <span className="pnode-name" title={p.name}>{p.name}</span>
          <span className="pnode-ids">
            <b>PID</b> {p.pid} <i /> <b>PPID</b> {p.ppid ?? '–'}
          </span>
        </div>
        <span className={cx('status', p.alive ? 'on' : 'off')} title={p.alive ? `Running (${p.os_state})` : 'Terminated'} />
      </div>
      {p.orphaned && <span className="pnode-flag">orphaned · new PPID {p.ppid}</span>}
      <Handle type="source" position={Position.Bottom} />
    </div>
  )
}

function ThreadNode({ data }) {
  const { t, related, alive } = data
  const state = alive ? t.state : 'terminated'
  return (
    <div className={cx('tnode', state, related && 'is-related')}>
      <div className="tnode-main">
        <span className="tnode-name" title={t.name}>{t.name}</span>
        <span className="tnode-meta"><b>TID</b> {t.tid ?? '–'} <i /> {data.taskLabel}</span>
      </div>
      <span className="tnode-count" title="Loop iterations completed"><Cpu size={11} />{t.iterations}</span>
    </div>
  )
}

const nodeTypes = { process: ProcessNode, thread: ThreadNode }

// Build React Flow nodes (processes + nested thread nodes) and parent->child edges.
// Threads are child nodes drawn inside their process; edges link parent to child processes.
function buildGraph(processes, selectedLid, taskLabels, userPos) {
  const { positions, sizes } = layoutTree(processes)
  const nodes = []
  const edges = []
  const ids = new Set(processes.map((p) => p.lid))
  for (const p of processes) {
    nodes.push({
      id: p.lid, type: 'process', position: userPos[p.lid] || positions[p.lid],
      style: { width: sizes[p.lid].w, height: sizes[p.lid].h },
      data: { p, selected: p.lid === selectedLid },
    })
  }
  for (const p of processes) {
    p.threads.forEach((t, i) => {
      nodes.push({
        id: `${p.lid}:${t.key}`, type: 'thread', parentId: p.lid, extent: 'parent',
        position: threadPosition(i, sizes[p.lid].cols),
        style: { width: THREAD_W, height: THREAD_H },
        draggable: false, selectable: false,
        data: { t, related: p.lid === selectedLid, alive: p.alive, taskLabel: taskLabels[t.task] || t.task },
      })
    })
    if (p.parent && ids.has(p.parent)) {
      const color = p.alive ? '#7c9cff' : '#3a4560'
      edges.push({
        id: `e-${p.parent}-${p.lid}`, source: p.parent, target: p.lid, type: 'smoothstep',
        animated: p.alive, style: { stroke: color, strokeWidth: 1.6 },
        markerEnd: { type: MarkerType.ArrowClosed, color, width: 16, height: 16 },
      })
    }
  }
  return { nodes, edges }
}

function Tree({ processes, selectedLid, onSelect, taskLabels, scenarioId }) {
  const { fitView } = useReactFlow()
  const [nodes, setNodes, onNodesChange] = useNodesState([])
  const userPos = useRef({})
  const dragging = useRef(false)
  const lastSig = useRef('')

  const structure = useMemo(
    () => scenarioId + '|' + processes.map((p) => `${p.lid}:${p.threads.map((t) => t.key).join(',')}`).join(';'),
    [processes, scenarioId],
  )

  const edgesAndNodes = useMemo(
    () => buildGraph(processes, selectedLid, taskLabels, userPos.current),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [processes, selectedLid, taskLabels],
  )

  useEffect(() => {
    if (structure !== lastSig.current) userPos.current = {}   // new shape -> fresh layout
    if (dragging.current) return
    const graph = structure !== lastSig.current ? buildGraph(processes, selectedLid, taskLabels, {}) : edgesAndNodes
    setNodes(graph.nodes)
  }, [edgesAndNodes, structure, processes, selectedLid, taskLabels, setNodes])

  useEffect(() => {
    if (structure === lastSig.current) return
    lastSig.current = structure
    const t = setTimeout(() => fitView({ padding: 0.18, duration: 450, maxZoom: 1.1 }), 80)
    return () => clearTimeout(t)
  }, [structure, fitView])

  const onNodeClick = useCallback((_e, node) => {
    onSelect(node.type === 'thread' ? node.parentId : node.id)
  }, [onSelect])

  return (
    <ReactFlow
      nodes={nodes}
      edges={edgesAndNodes.edges}
      nodeTypes={nodeTypes}
      onNodesChange={onNodesChange}
      onNodeClick={onNodeClick}
      onPaneClick={() => onSelect(null)}
      onNodeDragStart={() => { dragging.current = true }}
      onNodeDragStop={(_e, node) => { dragging.current = false; userPos.current[node.id] = node.position }}
      minZoom={0.15}
      maxZoom={1.6}
      nodesConnectable={false}
      deleteKeyCode={null}
      fitView
      fitViewOptions={{ padding: 0.18, maxZoom: 1.1 }}
    >
      <Background variant={BackgroundVariant.Dots} gap={22} size={1.2} color="#243044" />
      <Controls showInteractive={false} position="bottom-left" />
    </ReactFlow>
  )
}

export default function ProcessTree({ snapshot, selectedLid, onSelect, taskLabels }) {
  const processes = snapshot?.processes || []
  const running = processes.filter((p) => p.alive).length
  const threads = snapshot?.stats?.threads || 0
  return (
    <section className="panel tree">
      <div className="panel-head">
        <h2>Process tree</h2>
        <div className="legend">
          <span><i className="swatch process" /> Process</span>
          <span><i className="swatch thread" /> Thread inside its process</span>
          <span><i className="status on" /> Running</span>
          <span><i className="status off" /> Terminated</span>
        </div>
        <span className="muted small">{running} of {processes.length} processes{threads ? `, ${threads} threads` : ''}</span>
      </div>
      <div className="tree-canvas">
        {processes.length === 0 ? (
          <div className="tree-empty">
            <Box size={30} />
            <strong>No processes yet</strong>
            <p>Choose a scenario on the left and select Load scenario. The tree appears here with real process IDs.</p>
          </div>
        ) : (
          <ReactFlowProvider>
            <Tree processes={processes} selectedLid={selectedLid} onSelect={onSelect}
              taskLabels={taskLabels} scenarioId={snapshot?.scenario?.id || 'custom'} />
          </ReactFlowProvider>
        )}
      </div>
    </section>
  )
}
