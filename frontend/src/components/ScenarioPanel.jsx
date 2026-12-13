import { Cpu, Download, Info } from 'lucide-react'

function Outline({ scenario }) {
  const kids = (key) => scenario.processes.filter((p) => p.parent === key)
  const render = (p, depth) => (
    <li key={p.key} style={{ marginLeft: depth * 14 }}>
      <div className="outline-proc">
        <span className="swatch process" />
        <span>{p.name}</span>
      </div>
      {p.role && <div className="outline-role">{p.role}</div>}
      {p.threads.map((t) => (
        <div className="outline-thread" key={t.name}>
          <span className="swatch thread" />
          {t.name}
        </div>
      ))}
      {kids(p.key).length > 0 && <ul>{kids(p.key).map((k) => render(k, 0))}</ul>}
    </li>
  )
  return <ul className="outline">{scenario.processes.filter((p) => !p.parent).map((r) => render(r, 0))}</ul>
}

// Lists the scenarios of the current mode and loads the chosen one.
export default function ScenarioPanel({ scenarios, mode, modeLabel, previewId, onPreview, loadedId, onLoad, loading, envLabel, envReady }) {
  const list = scenarios.filter((s) => s.mode === mode)
  const preview = scenarios.find((s) => s.id === previewId && s.mode === mode)
  const isLoaded = preview && preview.id === loadedId

  return (
    <section className="panel scenarios">
      <div className="panel-head">
        <h2>{modeLabel}</h2>
        <span className="muted">{list.length} {list.length === 1 ? 'scenario' : 'scenarios'}</span>
      </div>

      <div className="scenario-list">
        {list.map((s) => (
          <button
            key={s.id}
            className={`scenario-card ${preview && preview.id === s.id ? 'selected' : ''}`}
            onClick={() => onPreview(s.id)}
          >
            <span className="scenario-title">{s.title}</span>
            <span className="scenario-foot">
              <span className={`tag ${s.category.toLowerCase()}`}>{s.category}</span>
              {s.id === loadedId && <span className="tag loaded">Loaded</span>}
            </span>
          </button>
        ))}
      </div>

      <div className="preview-actions">
        <button className="btn primary" disabled={!preview || loading || !envReady} onClick={() => onLoad(preview.id)}>
          {loading ? <Cpu size={16} className="spin" /> : <Download size={16} />}
          {loading ? 'Starting processes…' : isLoaded ? 'Reload scenario' : 'Load scenario'}
        </button>
        <span className="muted small">Runs on {envLabel}</span>
      </div>

      {preview ? (
        <div className="preview">
          <h3>{preview.title}</h3>
          <p>{preview.description}</p>
          <details className="structure">
            <summary>Structure ({preview.processes.length} {preview.processes.length === 1 ? 'process' : 'processes'}, {preview.processes.reduce((n, p) => n + p.threads.length, 0)} threads)</summary>
            <Outline scenario={preview} />
          </details>
          {preview.learning_points.length > 0 && (
            <details className="structure">
              <summary>What to look for</summary>
              <ul className="points">{preview.learning_points.map((p) => <li key={p}>{p}</li>)}</ul>
            </details>
          )}
        </div>
      ) : (
        <div className="preview empty">
          <Info size={18} />
          <p>Select a scenario to read its description before loading it.</p>
        </div>
      )}
    </section>
  )
}
