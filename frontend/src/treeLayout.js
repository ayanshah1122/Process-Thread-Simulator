// Layout of the process tree. Threads live INSIDE their process node, so the size of a
// process depends on how many threads it owns.
export const THREAD_W = 250
export const THREAD_H = 50
export const GAP = 10
export const PAD = 12
export const HEAD = 66
const MIN_W = 274
const H_GAP = 36
const V_GAP = 78

export function threadColumns(count) {
  return count <= 4 ? 1 : 2
}

export function processSize(threadCount) {
  if (!threadCount) return { w: MIN_W, h: HEAD + 4, cols: 1 }
  const cols = threadColumns(threadCount)
  const rows = Math.ceil(threadCount / cols)
  return {
    w: Math.max(MIN_W, PAD * 2 + cols * THREAD_W + (cols - 1) * GAP),
    h: HEAD + rows * THREAD_H + (rows - 1) * GAP + PAD + 4,
    cols,
  }
}

export function threadPosition(index, cols) {
  return {
    x: PAD + (index % cols) * (THREAD_W + GAP),
    y: HEAD + Math.floor(index / cols) * (THREAD_H + GAP),
  }
}

// Groups processes under their parent's id (null = no parent in the list).
function childrenByParent(processes) {
  const ids = new Set(processes.map((p) => p.lid))
  const byParent = new Map()
  for (const p of processes) {
    const parent = p.parent && ids.has(p.parent) ? p.parent : null
    if (!byParent.has(parent)) byParent.set(parent, [])
    byParent.get(parent).push(p)
  }
  return byParent
}

// Classic top-down tidy tree: every subtree gets the width of its children, parents are centred.
export function layoutTree(processes) {
  const byParent = childrenByParent(processes)
  const sizes = {}
  for (const p of processes) sizes[p.lid] = processSize(p.threads.length)

  const subtree = {}
  const measure = (p) => {
    const kids = byParent.get(p.lid) || []
    const kidsWidth = kids.reduce((sum, k) => sum + measure(k), 0) + Math.max(0, kids.length - 1) * H_GAP
    subtree[p.lid] = Math.max(sizes[p.lid].w, kidsWidth)
    return subtree[p.lid]
  }
  const roots = byParent.get(null) || []
  roots.forEach(measure)

  // y of each depth = bottom of the tallest node above it
  const depthHeight = []
  const walkDepth = (p, d) => {
    depthHeight[d] = Math.max(depthHeight[d] || 0, sizes[p.lid].h)
    ;(byParent.get(p.lid) || []).forEach((k) => walkDepth(k, d + 1))
  }
  roots.forEach((r) => walkDepth(r, 0))
  const depthY = []
  depthHeight.forEach((h, d) => { depthY[d] = d === 0 ? 0 : depthY[d - 1] + depthHeight[d - 1] + V_GAP })

  const positions = {}
  const place = (p, left, d) => {
    const size = sizes[p.lid]
    positions[p.lid] = { x: left + (subtree[p.lid] - size.w) / 2, y: depthY[d] }
    const kids = byParent.get(p.lid) || []
    const kidsWidth = kids.reduce((sum, k) => sum + subtree[k.lid], 0) + Math.max(0, kids.length - 1) * H_GAP
    let x = left + (subtree[p.lid] - kidsWidth) / 2
    for (const k of kids) {
      place(k, x, d + 1)
      x += subtree[k.lid] + H_GAP
    }
  }
  let x = 0
  for (const r of roots) {
    place(r, x, 0)
    x += subtree[r.lid] + H_GAP * 2
  }
  return { positions, sizes }
}

// Depth-first order (parents first) used by the monitor table.
export function treeOrder(processes) {
  const byParent = childrenByParent(processes)
  const out = []
  const walk = (p, depth) => {
    out.push({ p, depth })
    ;(byParent.get(p.lid) || []).forEach((k) => walk(k, depth + 1))
  }
  ;(byParent.get(null) || []).forEach((r) => walk(r, 0))
  return out
}
