import { Fragment, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import { treeOrder } from '../treeLayout.js'

// Live table of real processes; expand a row to see its threads.
export default function Monitor({ snapshot, selectedLid, onSelect, taskLabels }) {
  const [open, setOpen] = useState({})
  const processes = snapshot?.processes || []
  const rows = treeOrder(processes)
  const env = snapshot?.env
  const stats = snapshot?.stats || {}

  return (
    <section className="panel monitor">
      <div className="panel-head">
        <h2>Live process monitor</h2>
        {env && <span className="muted small">Real data from {env.label}{env.emulated ? ' (development mode)' : ''}{snapshot.agent_pid ? `, manager PID ${snapshot.agent_pid}` : ''}</span>}
        <div className="stats">
          <span><b>{stats.running ?? 0}</b> running</span>
          <span><b>{stats.terminated ?? 0}</b> terminated</span>
          <span><b>{stats.threads ?? 0}</b> threads</span>
        </div>
      </div>
      {processes.length === 0 ? (
        <p className="empty-line">Nothing to monitor yet. Load a scenario to start real processes.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Process Name</th><th>PID</th><th>PPID</th><th>Process State</th><th>Thread Count</th>
              </tr>
            </thead>
            <tbody>
              {rows.map(({ p, depth }) => {
                const expandable = p.threads.length > 0
                const isOpen = !!open[p.lid]
                return (
                  <Fragment key={p.lid}>
                    <tr className={`${p.lid === selectedLid ? 'sel' : ''} ${p.alive ? '' : 'dead'}`} onClick={() => onSelect(p.lid)}>
                      <td>
                        <span className="name-cell" style={{ paddingLeft: depth * 16 }}>
                          {expandable ? (
                            <button className={`twisty ${isOpen ? 'open' : ''}`} aria-label={isOpen ? 'Hide threads' : 'Show threads'}
                              onClick={(e) => { e.stopPropagation(); setOpen({ ...open, [p.lid]: !isOpen }) }}>
                              <ChevronRight size={14} />
                            </button>
                          ) : <span className="twisty-gap" />}
                          {p.name}
                        </span>
                      </td>
                      <td className="num">{p.pid}</td>
                      <td className="num">{p.ppid ?? '–'}{p.orphaned && <span className="chip warn" title={`Parent was ${p.expected_ppid}; the OS re-parented this process`}>orphan</span>}</td>
                      <td><span className={`chip ${p.alive ? 'ok' : 'off'}`}>{p.alive ? p.os_state : 'terminated'}</span></td>
                      <td className="num" title="All OS threads; 'managed' = threads created by this app">{p.alive ? <>{p.os_threads}{p.threads.length > 0 && <span className="sub"> ({p.threads.length} managed)</span>}</> : '–'}</td>
                    </tr>
                    {isOpen && (
                      <tr className="threads-row">
                        <td colSpan={5}>
                          <table className="inner">
                            <thead><tr><th>Thread</th><th>TID</th><th>Task</th><th>State</th><th>Iterations</th><th>Doing</th></tr></thead>
                            <tbody>
                              {p.threads.map((t) => (
                                <tr key={t.key}>
                                  <td>{t.name}</td><td className="num">{t.tid ?? '–'}</td><td>{taskLabels[t.task] || t.task}</td>
                                  <td><span className={`chip ${t.state === 'running' ? 'ok' : 'off'}`}>{t.state}</span></td>
                                  <td className="num">{t.iterations}</td>
                                  <td className="sub">{p.alive ? t.message : ''}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
