import { useEffect, useRef, useState } from 'react'
import { Terminal } from '@xterm/xterm'
import { FitAddon } from '@xterm/addon-fit'
import '@xterm/xterm/css/xterm.css'

const THEME = {
  background: '#0a0e15', foreground: '#d6deeb', cursor: '#f2b84b', selectionBackground: '#2a3a5c',
  black: '#1b2434', red: '#ff7b7b', green: '#7fd6a2', yellow: '#f2b84b', blue: '#7c9cff',
  magenta: '#c49bff', cyan: '#6fd3e0', white: '#d6deeb',
}

// Interactive Xterm.js terminal connected to the backend over /ws/terminal/{kind}.
// An Xterm.js screen linked to a backend shell by WebSocket.
export default function TerminalPane({ kind }) {
  const host = useRef(null)
  const [status, setStatus] = useState('connecting')

  useEffect(() => {
    const t = new Terminal({
      fontFamily: '"JetBrains Mono", "Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace',
      fontSize: 13, cursorBlink: true, scrollback: 5000, theme: THEME, allowProposedApi: true,
    })
    const f = new FitAddon()
    t.loadAddon(f)
    t.open(host.current)

    let ws
    let timer
    let closed = false
    const send = (obj) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)) }

    const connect = () => {
      const proto = location.protocol === 'https:' ? 'wss' : 'ws'
      ws = new WebSocket(`${proto}://${location.host}/ws/terminal/${kind}`)
      ws.onopen = () => {
        setStatus('connected')
        t.reset()
        try { f.fit() } catch { /* hidden */ }
        send({ type: 'resize', rows: t.rows, cols: t.cols })
      }
      ws.onmessage = (e) => {
        const msg = JSON.parse(e.data)
        if (msg.type === 'output') t.write(msg.data)
      }
      ws.onclose = () => {
        setStatus('disconnected')
        if (!closed) timer = setTimeout(connect, 1500)
      }
    }
    connect()

    const dataSub = t.onData((data) => send({ type: 'input', data }))
    const resizeSub = t.onResize(({ rows, cols }) => send({ type: 'resize', rows, cols }))
    const ro = new ResizeObserver(() => { try { f.fit() } catch { /* hidden */ } })
    ro.observe(host.current)

    return () => {
      closed = true
      clearTimeout(timer)
      ro.disconnect()
      dataSub.dispose()
      resizeSub.dispose()
      if (ws) ws.close()
      t.dispose()
    }
  }, [kind])

  return (
    <div className="termpane">
      <div ref={host} className="term-host" />
      {status !== 'connected' && <div className="term-status">{status === 'connecting' ? 'Connecting…' : 'Reconnecting to the backend…'}</div>}
    </div>
  )
}
