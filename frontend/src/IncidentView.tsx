import { useState } from 'react'
import type { Incident, Step } from './api'

const STATUS_LABEL: Record<string, string> = {
  investigating: 'Investigating',
  awaiting_approval: 'Waiting for your approval',
  needs_physical_action: 'Needs a technician',
  no_change_proposed: 'No change proposed',
  resolved: 'Resolved and verified',
  partially_resolved: 'Partly resolved',
  rolled_back: 'Change rolled back',
  rejected: 'Rejected',
  refused: 'Model declined',
  no_diagnosis: 'No diagnosis',
  error: 'Error',
}

export function StatusPill({ status }: { status: string }) {
  return <span className={`pill pill-${status}`}>{STATUS_LABEL[status] ?? status}</span>
}

function TraceStep({ step, result }: { step: Step; result?: Step }) {
  const [open, setOpen] = useState(false)
  if (step.type === 'text') return <div className="step step-text">{step.text}</div>
  if (step.type === 'error') return <div className="step step-error">{step.text}</div>
  if (step.type !== 'tool_call') return null
  const r = result && result.type === 'tool_result' ? result : undefined
  const label =
    step.name === 'run_show_command'
      ? <><span className="dev">{step.input.device}#</span> {step.input.command}</>
      : step.name === 'search_runbooks'
        ? <>Runbooks: “{step.input.query}”</>
        : <>List devices</>
  return (
    <div className={`step step-tool ${r?.is_error ? 'is-error' : ''}`}>
      <button className="step-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="chev">{open ? '▾' : '▸'}</span>
        <span className="tool-label">{label}</span>
        {!r && <span className="spinner" aria-label="running" />}
      </button>
      {open && r && <pre className="output">{r.output}</pre>}
    </div>
  )
}

export function IncidentView({
  incident, onApprove, onReject, busy,
}: {
  incident: Incident
  onApprove: (note: string) => void
  onReject: (note: string) => void
  busy: boolean
}) {
  const [note, setNote] = useState('')
  const results = new Map(
    incident.trace.filter((s) => s.type === 'tool_result').map((s) => [(s as { id: string }).id, s]),
  )
  const d = incident.diagnosis
  const awaiting = incident.status === 'awaiting_approval'

  return (
    <div className="incident">
      <div className="incident-head">
        <div>
          <div className="muted small">Incident {incident.id}</div>
          <div className="problem">{incident.problem}</div>
        </div>
        <StatusPill status={incident.status} />
      </div>

      <section>
        <h3>Investigation</h3>
        <div className="trace">
          {incident.trace.map((s, i) => (
            <TraceStep key={i} step={s} result={s.type === 'tool_call' ? results.get(s.id) : undefined} />
          ))}
          {incident.status === 'investigating' && <div className="step step-text muted">Thinking…</div>}
          {incident.error && <div className="step step-error">{incident.error}</div>}
        </div>
      </section>

      {d && (
        <section className="diagnosis">
          <h3>Diagnosis <span className={`conf conf-${d.confidence}`}>{d.confidence} confidence</span></h3>
          <p className="summary">{d.summary}</p>
          <table className="findings">
            <thead><tr><th>Root cause</th><th>Where</th><th>Evidence</th></tr></thead>
            <tbody>
              {d.findings.map((f, i) => (
                <tr key={i}>
                  <td><code>{f.category}</code></td>
                  <td>{f.device} {f.interface.replace('GigabitEthernet', 'Gi')}</td>
                  <td className="evidence">{f.evidence}</td>
                </tr>
              ))}
            </tbody>
          </table>

          {d.proposed_changes.length > 0 && (
            <>
              <h4>Proposed change</h4>
              {d.proposed_changes.map((c, i) => (
                <div key={i} className="change">
                  <div className="muted small">{c.device}: {c.reason}</div>
                  <pre className="config">{c.config_lines.join('\n')}</pre>
                </div>
              ))}
            </>
          )}
          {d.physical_actions.length > 0 && (
            <>
              <h4>For a technician</h4>
              <ul>{d.physical_actions.map((a, i) => <li key={i}>{a}</li>)}</ul>
            </>
          )}
          {d.runbooks_used.length > 0 && (
            <div className="muted small">Runbooks: {d.runbooks_used.join(', ')}</div>
          )}

          {awaiting && (
            <div className="approval">
              <input
                placeholder="Note for the audit log (optional)"
                value={note}
                onChange={(e) => setNote(e.target.value)}
                aria-label="Approval note"
              />
              <button className="btn primary" disabled={busy} onClick={() => onApprove(note)}>Approve and apply</button>
              <button className="btn" disabled={busy} onClick={() => onReject(note)}>Reject</button>
            </div>
          )}
        </section>
      )}

      {incident.change && (
        <section className={`change-result outcome-${incident.change.outcome}`}>
          <h3>Change result: {incident.change.outcome.replace(/_/g, ' ')}</h3>
          <p>{incident.change.reason ?? incident.change.note}</p>
          {incident.change.links_restored && incident.change.links_restored.length > 0 && (
            <p className="small">Restored: {incident.change.links_restored.join('; ')}</p>
          )}
        </section>
      )}

      {incident.usage && (
        <div className="metrics muted small">
          {incident.tool_calls} tool calls · {incident.latency_s}s · {incident.usage.input_tokens + incident.usage.cache_read_input_tokens} input /{' '}
          {incident.usage.output_tokens} output tokens · ${incident.usage.cost_usd.toFixed(3)} · {incident.model}
        </div>
      )}
    </div>
  )
}
