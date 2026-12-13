async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options })
  } catch {
    throw new Error('Cannot reach the simulator backend. Is it running?')
  }
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    let detail = data.detail
    if (Array.isArray(detail)) detail = detail.map((d) => d.msg).join(', ')
    throw new Error(detail || `Request failed (${response.status})`)
  }
  return data
}

const post = (path, body = {}) => request(path, { method: 'POST', body: JSON.stringify(body) })

// REST API client for simulator actions; live updates arrive via WebSocket (useLiveState.js).
export const api = {
  scenarios: () => request('/api/scenarios'),
  load: (scenario_id, env) => post('/api/session/load', { scenario_id, env }),
  addProcess: (name, parent, env) => post('/api/processes', { name, parent, env }),
  addThread: (process, name, task) => post('/api/threads', { process, name, task }),
  terminate: (lid, cascade) => post(`/api/processes/${lid}/terminate`, { cascade }),
  clearTerminated: () => post('/api/processes/clear-terminated'),
  refresh: () => post('/api/refresh'),
}
