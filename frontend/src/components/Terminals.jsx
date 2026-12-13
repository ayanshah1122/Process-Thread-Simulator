import { SquareTerminal } from 'lucide-react'
import TerminalPane from './TerminalPane.jsx'

const PANES = [
  { kind: 'linux', title: 'Ubuntu (WSL)', sub: 'Bash, real Linux commands' },
  { kind: 'windows', title: 'Windows PowerShell', sub: 'PowerShell, real Windows commands' },
]

// Both terminals stay visible at the same time and run as independent shells.
export default function Terminals() {
  return (
    <div className="terminals">
      {PANES.map((p) => (
        <section key={p.kind} className={`panel termcard ${p.kind}`}>
          <div className="panel-head">
            <h2><SquareTerminal size={15} /> {p.title}</h2>
            <span className="muted small">{p.sub}</span>
          </div>
          <div className="term-stack"><TerminalPane kind={p.kind} /></div>
        </section>
      ))}
    </div>
  )
}
