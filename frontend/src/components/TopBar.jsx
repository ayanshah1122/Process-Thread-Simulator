import { Boxes, Layers, Network, Wifi, WifiOff } from 'lucide-react'

const MODE_ICONS = { process: Network, thread: Layers, combined: Boxes }

export default function TopBar({ modes, mode, onMode, environments, envName, onEnv, connected }) {
  return (
    <header className="topbar">
      <div className="brand">
        <svg viewBox="0 0 32 32" className="brand-mark" aria-hidden="true">
          <rect width="32" height="32" rx="9" fill="#141b29" />
          <path d="M16 8v6M16 14l-6 6M16 14l6 6" stroke="#7c9cff" strokeWidth="2" fill="none" strokeLinecap="round" />
          <circle cx="16" cy="8" r="3.2" fill="#7c9cff" />
          <circle cx="10" cy="22" r="3.2" fill="#f2b84b" />
          <circle cx="22" cy="22" r="3.2" fill="#f2b84b" />
        </svg>
        <div className="brand-text">
          <strong>Process and Thread Simulator</strong>
          <span>Operating Systems lab</span>
        </div>
      </div>

      <nav className="modes" aria-label="Simulator mode">
        {modes.map((m) => {
          const Icon = MODE_ICONS[m.key] || Boxes
          return (
            <button key={m.key} className={`mode ${mode === m.key ? 'active' : ''}`} onClick={() => onMode(m.key)}>
              <Icon size={16} />
              {m.label}
            </button>
          )
        })}
      </nav>

      <div className="topbar-right">
        <div className="envswitch" role="group" aria-label="Run processes on">
          <span className="envswitch-label">Run on</span>
          {environments.map((e) => (
            <button
              key={e.name}
              className={`env ${e.name} ${envName === e.name ? 'active' : ''}`}
              disabled={!e.available}
              onClick={() => onEnv(e.name)}
              title={e.detail}
            >
              <span className="env-dot" />
              <span className="env-name">{e.label}</span>
              <span className="env-method">{e.method}</span>
            </button>
          ))}
        </div>
        <div className={`conn ${connected ? 'ok' : 'down'}`} title={connected ? 'Live updates connected' : 'Reconnecting to the backend'}>
          {connected ? <Wifi size={15} /> : <WifiOff size={15} />}
          {connected ? 'Live' : 'Offline'}
        </div>
      </div>
    </header>
  )
}
