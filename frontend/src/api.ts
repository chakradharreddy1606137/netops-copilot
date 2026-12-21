export type LinkState = 'FULL' | 'EXSTART' | 'DOWN'

export interface Topology {
  devices: { name: string; router_id: string; interfaces: { name: string; ip: string; description: string }[] }[]
  links: { a: string; a_if: string; b: string; b_if: string; state: LinkState }[]
  health: {
    healthy: boolean
    adjacencies_full: number
    adjacencies_total: number
    down: { link: string; state: string }[]
    standards_violations: string[]
  }
  injected_faults: { category: string; device: string; interface: string }[]
}

export interface Finding { category: string; device: string; interface: string; evidence: string }
export interface Change { device: string; config_lines: string[]; reason: string }
export interface Diagnosis {
  summary: string
  findings: Finding[]
  proposed_changes: Change[]
  physical_actions: string[]
  runbooks_used: string[]
  confidence: 'low' | 'medium' | 'high'
}

export type Step =
  | { type: 'text'; text: string }
  | { type: 'tool_call'; id: string; name: string; input: Record<string, string> }
  | { type: 'tool_result'; id: string; name: string; output: string; is_error: boolean }
  | { type: 'diagnosis'; input: Diagnosis }
  | { type: 'error'; text: string }

export interface ChangeReport {
  outcome: string
  reason: string
  applied?: string[]
  links_restored?: string[]
  approved_by?: string
  note?: string
}

export interface Incident {
  id: string
  problem: string
  status: string
  trace: Step[]
  diagnosis: Diagnosis | null
  change: ChangeReport | null
  usage?: { input_tokens: number; output_tokens: number; cache_read_input_tokens: number; cost_usd: number }
  tool_calls?: number
  latency_s?: number
  model?: string
  error?: string | null
  created_at: number
}

export interface AuditEntry { ts: string; event: string; [k: string]: unknown }

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    throw new Error(body.detail ?? `${res.status} ${res.statusText}`)
  }
  return res.json() as Promise<T>
}

const post = <T,>(path: string, body: unknown = {}) => call<T>(path, { method: 'POST', body: JSON.stringify(body) })

export const api = {
  status: () => call<{ model: string; categories: string[] }>('/status'),
  topology: () => call<Topology>('/topology'),
  reset: () => post<Topology>('/lab/reset'),
  inject: (body: { faults?: { category: string; device: string; interface: string }[]; random_count?: number }) =>
    post<Topology>('/lab/inject', body),
  show: (device: string, command: string) => post<{ output: string }>(`/devices/${device}/show`, { command }),
  createIncident: (problem: string) => post<Incident>('/incidents', { problem }),
  incident: (id: string) => call<Incident>(`/incidents/${id}`),
  incidents: () => call<Incident[]>('/incidents'),
  approve: (id: string, reviewer: string, note: string) => post<Incident>(`/incidents/${id}/approve`, { reviewer, note }),
  reject: (id: string, reviewer: string, note: string) => post<Incident>(`/incidents/${id}/reject`, { reviewer, note }),
  audit: () => call<AuditEntry[]>('/audit?limit=50'),
}
