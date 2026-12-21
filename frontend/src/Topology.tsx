import type { Topology as T } from './api'

const POS: Record<string, [number, number]> = {
  R1: [90, 60],
  R2: [350, 60],
  R3: [350, 230],
  R4: [90, 230],
}

const COLOR = { FULL: 'var(--ok)', EXSTART: 'var(--warn)', DOWN: 'var(--bad)' }

const short = (s: string) => s.replace('GigabitEthernet', 'Gi')

export function Topology({ topo, selected, onSelect }: { topo: T; selected?: string; onSelect: (d: string) => void }) {
  return (
    <svg viewBox="0 0 440 290" className="topology" role="img" aria-label="Network topology">
      {topo.links.map((l) => {
        const [x1, y1] = POS[l.a]
        const [x2, y2] = POS[l.b]
        const mx = (x1 + x2) / 2
        const my = (y1 + y2) / 2
        return (
          <g key={`${l.a}-${l.b}`}>
            <line
              x1={x1} y1={y1} x2={x2} y2={y2}
              stroke={COLOR[l.state]}
              strokeWidth={l.state === 'FULL' ? 3 : 4}
              strokeDasharray={l.state === 'FULL' ? undefined : '8 6'}
            />
            <text x={x1 + (x2 - x1) * 0.2} y={y1 + (y2 - y1) * 0.2 - 6} className="if-label">{short(l.a_if)}</text>
            <text x={x1 + (x2 - x1) * 0.8} y={y1 + (y2 - y1) * 0.8 - 6} className="if-label">{short(l.b_if)}</text>
            {l.state !== 'FULL' && (
              <text x={mx} y={my + 16} className="link-state" fill={COLOR[l.state]} textAnchor="middle">{l.state}</text>
            )}
          </g>
        )
      })}
      {topo.devices.map((d) => {
        const [x, y] = POS[d.name]
        return (
          <g key={d.name} onClick={() => onSelect(d.name)} className="router" tabIndex={0}
             onKeyDown={(e) => e.key === 'Enter' && onSelect(d.name)}>
            <circle cx={x} cy={y} r={26} className={selected === d.name ? 'router-dot selected' : 'router-dot'} />
            <text x={x} y={y + 5} textAnchor="middle" className="router-name">{d.name}</text>
            <text x={x} y={y + 44} textAnchor="middle" className="router-id">{d.router_id}</text>
          </g>
        )
      })}
    </svg>
  )
}
