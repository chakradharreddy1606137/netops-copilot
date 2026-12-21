import { useCallback, useEffect, useState } from 'react'
import { api, type AuditEntry, type Incident, type Topology as T } from './api'
import { IncidentView, StatusPill } from './IncidentView'
import { Topology } from './Topology'

const QUICK_COMMANDS = ['show ip ospf neighbor', 'show ip interface brief', 'show logging', 'show running-config']

export default function App() {
  const [topo, setTopo] = useState<T | null>(null)
  const [model, setModel] = useState('')
  const [categories, setCategories] = useState<string[]>([])
  const [incidents, setIncidents] = useState<Incident[]>([])
  const [current, setCurrent] = useState<Incident | null>(null)
  const [audit, setAudit] = useState<AuditEntry[]>([])
  const [problem, setProblem] = useState('Monitoring says an OSPF adjacency is down. Please investigate.')
  const [device, setDevice] = useState('R1')
  const [command, setCommand] = useState('show ip ospf neighbor')
  const [output, setOutput] = useState('')
  const [fault, setFault] = useState({ category: '', device: 'R1', interface: 'GigabitEthernet1' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    const [t, list, a] = await Promise.all([api.topology(), api.incidents(), api.audit()])
    setTopo(t)
    setIncidents(list)
    setAudit(a)
  }, [])

  useEffect(() => {
    api.status().then((s) => {
      setModel(s.model)
      setCategories(s.categories)
      setFault((f) => ({ ...f, category: s.categories[0] }))
    }).catch((e) => setError(`Cannot reach the backend: ${e.message}`))
    refresh().catch(() => {})
  }, [refresh])

  // Poll the open incident while the agent works.
  useEffect(() => {
    if (!current || current.status !== 'investigating') return
    const timer = setInterval(async () => {
      const inc = await api.incident(current.id)
      setCurrent(inc)
      if (inc.status !== 'investigating') refresh()
    }, 1000)
    return () => clearInterval(timer)
  }, [current, refresh])

  const run = async <R,>(fn: () => Promise<R>): Promise<R | undefined> => {
    setBusy(true)
    setError('')
    try {
      return await fn()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const investigate = () => run(async () => {
    const inc = await api.createIncident(problem)
    setCurrent(inc)
    refresh()
  })

  const review = (approve: boolean) => (note: string) => run(async () => {
    if (!current) return
    const inc = approve ? await api.approve(current.id, 'engineer', note) : await api.reject(current.id, 'engineer', note)
    setCurrent(inc)
    await refresh()
  })

  const ifaces = topo?.devices.find((d) => d.name === fault.device)?.interfaces ?? []

  return (
    <div className="app">
      <header>
        <div className="brand">
          <span className="logo">◆</span> NetOps Copilot
          <span className="muted small">AI root-cause analysis for OSPF networks, with human approval</span>
        </div>
        <div className="header-right">
          {topo && (
            <span className={topo.health.healthy ? 'health ok' : 'health bad'}>
              {topo.health.healthy ? 'Network healthy' : `${topo.health.adjacencies_total - topo.health.adjacencies_full} adjacency down`}
              {' · '}{topo.health.adjacencies_full}/{topo.health.adjacencies_total} FULL
            </span>
          )}
          <span className="muted small">{model}</span>
        </div>
      </header>

      {error && <div className="banner" role="alert">{error}</div>}

      <main>
        <aside className="col left">
          <section className="card">
            <h2>Topology</h2>
            {topo && <Topology topo={topo} selected={device} onSelect={setDevice} />}
            {topo && topo.health.standards_violations.length > 0 && (
              <details className="small">
                <summary>{topo.health.standards_violations.length} standards violations</summary>
                <ul>{topo.health.standards_violations.map((v) => <li key={v}>{v}</li>)}</ul>
              </details>
            )}
          </section>

          <section className="card">
            <h2>Lab controls</h2>
            <p className="muted small">Break the network, then ask the copilot to find out what happened.</p>
            <div className="row">
              <button className="btn" disabled={busy} onClick={() => run(async () => setTopo(await api.inject({ random_count: 1 })))}>
                Inject random fault
              </button>
              <button className="btn" disabled={busy} onClick={() => run(async () => setTopo(await api.reset()))}>Reset lab</button>
            </div>
            <div className="row">
              <select value={fault.category} onChange={(e) => setFault({ ...fault, category: e.target.value })} aria-label="Fault type">
                {categories.map((c) => <option key={c}>{c}</option>)}
              </select>
              <select value={fault.device} onChange={(e) => setFault({ ...fault, device: e.target.value, interface: 'GigabitEthernet1' })} aria-label="Device">
                {topo?.devices.map((d) => <option key={d.name}>{d.name}</option>)}
              </select>
              <select value={fault.interface} onChange={(e) => setFault({ ...fault, interface: e.target.value })} aria-label="Interface">
                {ifaces.map((i) => <option key={i.name} value={i.name}>{i.name.replace('GigabitEthernet', 'Gi')} ({i.description})</option>)}
              </select>
              <button className="btn" disabled={busy || !fault.category} onClick={() => run(async () => setTopo(await api.inject({ faults: [fault] })))}>
                Inject
              </button>
            </div>
            {topo && topo.injected_faults.length > 0 && (
              <details className="small">
                <summary>Answer key ({topo.injected_faults.length} injected)</summary>
                <ul>{topo.injected_faults.map((f, i) => <li key={i}>{f.category} on {f.device} {f.interface}</li>)}</ul>
              </details>
            )}
          </section>

          <section className="card">
            <h2>Read-only console</h2>
            <div className="row">
              <select value={device} onChange={(e) => setDevice(e.target.value)} aria-label="Console device">
                {topo?.devices.map((d) => <option key={d.name}>{d.name}</option>)}
              </select>
              <input list="cmds" value={command} onChange={(e) => setCommand(e.target.value)} aria-label="Show command" />
              <datalist id="cmds">{QUICK_COMMANDS.map((c) => <option key={c} value={c} />)}</datalist>
              <button className="btn" onClick={() => run(async () => setOutput((await api.show(device, command)).output))}>Run</button>
            </div>
            {output && <pre className="output console">{output}</pre>}
          </section>
        </aside>

        <section className="col center">
          <section className="card">
            <h2>Report a problem</h2>
            <textarea value={problem} onChange={(e) => setProblem(e.target.value)} rows={3} aria-label="Problem description" />
            <div className="row end">
              <button className="btn primary" disabled={busy || problem.trim().length < 5 || current?.status === 'investigating'} onClick={investigate}>
                Investigate
              </button>
            </div>
          </section>
          {current ? (
            <section className="card">
              <IncidentView incident={current} busy={busy} onApprove={review(true)} onReject={review(false)} />
            </section>
          ) : (
            <section className="card empty">
              <p>No incident open. Inject a fault from the lab controls, then click <b>Investigate</b>.</p>
              <p className="muted small">
                The copilot runs read-only show commands, searches the runbooks, and proposes a fix.
                Nothing changes on the network until you approve it. Every change is dry-run, verified and rolled back automatically if it breaks a working link.
              </p>
            </section>
          )}
        </section>

        <aside className="col right">
          <section className="card">
            <h2>Incidents</h2>
            {incidents.length === 0 && <p className="muted small">None yet.</p>}
            <ul className="list">
              {incidents.map((i) => (
                <li key={i.id}>
                  <button className="link" onClick={async () => setCurrent(await api.incident(i.id))}>
                    <span className="small">{i.problem.slice(0, 60)}</span>
                    <StatusPill status={i.status} />
                  </button>
                </li>
              ))}
            </ul>
          </section>
          <section className="card">
            <h2>Audit log</h2>
            <ul className="list audit">
              {audit.map((a, i) => (
                <li key={i} className="small">
                  <span className="muted">{new Date(a.ts).toLocaleTimeString()}</span> {a.event.replace(/_/g, ' ')}
                  {typeof a.incident === 'string' && <span className="muted"> · {a.incident}</span>}
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </main>
    </div>
  )
}
