import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from './api.js'
import { useLiveState } from './useLiveState.js'
import TopBar from './components/TopBar.jsx'
import ScenarioPanel from './components/ScenarioPanel.jsx'
import ProcessTree from './components/ProcessTree.jsx'
import ControlPanel from './components/ControlPanel.jsx'
import Monitor from './components/Monitor.jsx'
import Terminals from './components/Terminals.jsx'

const FALLBACK_MODES = [
  { key: 'process', label: 'Process Management' },
  { key: 'thread', label: 'Thread Management' },
  { key: 'combined', label: 'Combined Process and Thread Management' },
]

export default function App() {
  // Live OS snapshot and environment status streamed over /ws/state
  const { snapshot, environments, connected } = useLiveState()
  const [catalog, setCatalog] = useState({ scenarios: [], tasks: [], modes: FALLBACK_MODES })
  const [mode, setMode] = useState('process')
  const [previewId, setPreviewId] = useState(null)
  const [envName, setEnvName] = useState('linux')
  const [selected, setSelected] = useState(null)
  const [loading, setLoading] = useState(false)
  const [busy, setBusy] = useState(false)
  const [banner, setBanner] = useState('')

  useEffect(() => {
    let cancelled = false
    const load = () => api.scenarios().then((c) => { if (!cancelled) setCatalog(c) }).catch(() => { if (!cancelled) setTimeout(load, 1500) })
    load()
    return () => { cancelled = true }
  }, [])

  const taskLabels = useMemo(() => Object.fromEntries(catalog.tasks.map((t) => [t.key, t.label])), [catalog.tasks])
  const processes = snapshot?.processes || []
  const loadedId = snapshot?.scenario?.id || null
  const env = environments.find((e) => e.name === envName)
  const modeInfo = catalog.modes.find((m) => m.key === mode)

  // keep the selection valid, and follow the backend's active environment
  useEffect(() => {
    // A just-created process may not be in the snapshot yet; only drop the selection once it is known to be dead.
    if (selected && processes.some((p) => p.lid === selected && !p.alive)) setSelected(null)
  }, [processes, selected])
  useEffect(() => {
    if (snapshot?.env?.name) setEnvName(snapshot.env.name)
  }, [snapshot?.env?.name])

  // when the mode changes, preview the first scenario of that mode
  useEffect(() => {
    const first = catalog.scenarios.find((s) => s.mode === mode)
    const current = catalog.scenarios.find((s) => s.id === previewId)
    if (!current || current.mode !== mode) setPreviewId(first ? first.id : null)
  }, [mode, catalog.scenarios, previewId])

  const guard = useCallback(async (fn, { loader } = {}) => {
    const set = loader ? setLoading : setBusy
    set(true)
    setBanner('')
    try { return await fn() } catch (e) { setBanner(e.message); throw e } finally { set(false) }
  }, [])

  const onLoad = (id) => guard(() => api.load(id, envName), { loader: true }).then(() => setSelected(null)).catch(() => {})
  const onEnv = (name) => {
    if (name === envName) return
    setEnvName(name)
    if (snapshot?.env && snapshot.env.name !== name && processes.length) {
      setBanner(`Switched to ${environments.find((x) => x.name === name)?.label}. Load a scenario to start processes there. The previous environment's processes are stopped when you do.`)
    }
  }
  const onAddProcess = (name, parent) => guard(() => api.addProcess(name, parent, envName)).then((p) => setSelected(p.lid))
  const onAddThread = (proc, name, task) => guard(() => api.addThread(proc, name, task))
  const onTerminate = (lid, cascade) => guard(() => api.terminate(lid, cascade))
  const onClear = () => guard(() => api.clearTerminated())
  const onRefresh = () => guard(() => api.refresh())

  return (
    <div className="app">
      <TopBar modes={catalog.modes} mode={mode} onMode={setMode} environments={environments}
        envName={envName} onEnv={onEnv} connected={connected} />
      {env && !env.available && <div className="banner error">{env.label} is not available. {env.detail}</div>}
      {env && env.available && env.emulated && <div className="banner info">{env.detail}</div>}
      {snapshot?.error && <div className="banner error">{snapshot.error}</div>}
      {banner && <div className="banner warn" role="alert">{banner}</div>}

      <main className="layout">
        <aside className="col left">
          <ScenarioPanel scenarios={catalog.scenarios} mode={mode} modeLabel={modeInfo?.label || ''}
            previewId={previewId} onPreview={setPreviewId} loadedId={loadedId} onLoad={onLoad}
            loading={loading} envLabel={env?.label || ''} envReady={!!env?.available} />
          <ControlPanel mode={mode} processes={processes} tasks={catalog.tasks} selected={selected}
            onSelect={setSelected} busy={busy || loading} onAddProcess={onAddProcess} onAddThread={onAddThread}
            onTerminate={onTerminate} onClear={onClear} onRefresh={onRefresh} hasLoaded={!!loadedId} />
        </aside>
        <div className="col main">
          <ProcessTree snapshot={snapshot} selectedLid={selected} onSelect={setSelected} taskLabels={taskLabels} />
          <Monitor snapshot={snapshot} selectedLid={selected} onSelect={setSelected} taskLabels={taskLabels} />
        </div>
        <div className="col right">
          <Terminals />
        </div>
      </main>
    </div>
  )
}
