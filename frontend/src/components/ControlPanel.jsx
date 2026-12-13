import { useEffect, useState } from 'react'
import { Cpu, Plus, Power, RefreshCw, Trash2 } from 'lucide-react'

export default function ControlPanel({ mode, processes, tasks, selected, onSelect, busy, onAddProcess, onAddThread, onTerminate, onClear, onRefresh, hasLoaded }) {
  const alive = processes.filter((p) => p.alive)
  const [procName, setProcName] = useState('')
  const [asRoot, setAsRoot] = useState(false)
  const [threadName, setThreadName] = useState('')
  const [task, setTask] = useState('timer')
  const [cascade, setCascade] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => { setError('') }, [selected])
  // Thread mode focuses on one process with multiple threads; Process mode hides thread creation
  const parentChoice = mode !== 'thread'
  const showThread = mode !== 'process'
  const sel = processes.find((p) => p.lid === selected)
  const selAlive = sel && sel.alive
  const childCount = sel ? processes.filter((p) => p.parent === sel.lid && p.alive).length : 0

  const run = async (fn) => {
    setError('')
    try { await fn() } catch (e) { setError(e.message) }
  }

  return (
    <section className="panel controls">
      <div className="panel-head"><h2>Controls</h2></div>

      <label className="field">
        <span>Selected process</span>
        <select value={selected || ''} onChange={(e) => onSelect(e.target.value || null)} disabled={!alive.length}>
          <option value="">{alive.length ? 'Choose a process' : 'No running process'}</option>
          {alive.map((p) => <option key={p.lid} value={p.lid}>{p.name}  (PID {p.pid})</option>)}
        </select>
      </label>

      <form className="group" onSubmit={(e) => { e.preventDefault(); run(async () => { await onAddProcess(procName.trim(), parentChoice && !asRoot ? selected : null); setProcName('') }) }}>
        <h3>{mode === 'thread' ? 'New process for threads' : 'New process'}</h3>
        <input value={procName} onChange={(e) => setProcName(e.target.value)} maxLength={60} placeholder="Process name" aria-label="Process name" />
        {parentChoice && alive.length > 0 && (
          <label className="check">
            <input type="checkbox" checked={asRoot || !selected} disabled={!selected} onChange={(e) => setAsRoot(e.target.checked)} />
            <span>{selected ? `Start as an independent process (no parent)` : 'Select a parent process, or it starts independently'}</span>
          </label>
        )}
        <button className="btn" disabled={busy || !procName.trim()}>
          <Plus size={15} /> {asRoot || !selected || !parentChoice ? 'Create process' : `Create child of ${sel?.name || 'selected'}`}
        </button>
      </form>

      {showThread && (
        <form className="group" onSubmit={(e) => { e.preventDefault(); run(async () => { await onAddThread(selected, threadName.trim(), task); setThreadName('') }) }}>
          <h3>New thread</h3>
          <input value={threadName} onChange={(e) => setThreadName(e.target.value)} maxLength={60} placeholder="Thread name" aria-label="Thread name" />
          <select value={task} onChange={(e) => setTask(e.target.value)} aria-label="Thread task">
            {tasks.map((t) => <option key={t.key} value={t.key}>{t.label}: {t.description}</option>)}
          </select>
          <button className="btn" disabled={busy || !selAlive || !threadName.trim()}>
            <Cpu size={15} /> {selAlive ? `Add thread to ${sel.name}` : 'Select a process first'}
          </button>
        </form>
      )}

      <div className="group">
        <h3>Terminate</h3>
        <label className="check">
          <input type="checkbox" checked={cascade} onChange={(e) => setCascade(e.target.checked)} />
          <span>Also terminate its children</span>
        </label>
        {!cascade && selAlive && childCount > 0 && (
          <p className="note warn">{childCount} child {childCount === 1 ? 'process keeps' : 'processes keep'} running and the OS will give {childCount === 1 ? 'it' : 'them'} a new parent (orphaned).</p>
        )}
        <div className="row">
          <button className="btn danger" disabled={busy || !selAlive} onClick={() => run(() => onTerminate(selected, cascade))}>
            <Power size={15} /> Terminate process
          </button>
          <button className="btn ghost" disabled={busy || !processes.some((p) => !p.alive)} onClick={() => run(onClear)}>
            <Trash2 size={15} /> Clear terminated
          </button>
          <button className="btn ghost" disabled={busy || !hasLoaded && !processes.length} onClick={() => run(onRefresh)}>
            <RefreshCw size={15} /> Refresh
          </button>
        </div>
      </div>

      {error && <p className="note error" role="alert">{error}</p>}
    </section>
  )
}
