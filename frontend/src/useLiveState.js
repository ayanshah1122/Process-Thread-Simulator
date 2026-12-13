import { useEffect, useState } from 'react'

// Live snapshots (processes, threads, OS data) pushed by the backend over a WebSocket.
// Receives live process snapshots from the backend over a WebSocket.
export function useLiveState() {
  const [state, setState] = useState({ snapshot: null, environments: [], connected: false })

  useEffect(() => {
    let ws
    let timer
    let closed = false

    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws/state`)
      ws.onopen = () => setState((s) => ({ ...s, connected: true }))
      ws.onmessage = (event) => {
        const msg = JSON.parse(event.data)
        if (msg.type === 'snapshot') {
          setState({ snapshot: msg.data, environments: msg.environments, connected: true })
        }
      }
      ws.onclose = () => {
        setState((s) => ({ ...s, connected: false }))
        if (!closed) timer = setTimeout(connect, 1000)
      }
    }
    connect()
    return () => {
      closed = true
      clearTimeout(timer)
      if (ws) ws.close()
    }
  }, [])

  return state
}
