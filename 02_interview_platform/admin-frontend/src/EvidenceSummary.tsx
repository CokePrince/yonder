import { useMemo, useState } from 'react'
import { ChevronDown, ArrowUpRight } from 'lucide-react'
import { concept, statements } from './findings'
import { type Case, sessionKey } from './claims'
import { personName } from './model'
import { Pager } from './ui/common'

// Rows are grouped by content and original claim, never by turn offset.
// Keep equal wording and related vocabulary separate, even in the overview.
export function EvidenceSummary({ rows, onSelect }: { rows: Case[]; onSelect: (row: Case) => void }) {
  const groups = useMemo(() => {
    const bins = new Map<string, Case[]>()
    for (const r of rows) {
      const key = concept(r)?.[1] || r.label || '其他表述'
      const bin = bins.get(key) ?? []
      bin.push(r)
      bins.set(key, bin)
    }
    return [...bins]
      .map(([title, list]) => ({
        title,
        entries: statements(list),
        confirmed: list.filter((r) => r.claim.claim_status === 'confirmed').length,
        total: list.length,
        count: new Set(list.map((r) => sessionKey(r.who))).size,
      }))
      .sort((a, b) => b.count - a.count)
  }, [rows])
  const [expanded, set] = useState<string | null>()
  const [at, move] = useState(0)
  const max = groups[0]?.count || 1
  return (
    <div className="idea-summary">
      <p>相同表述已合并。点姓名查看原话和上下文。</p>
      {groups.map((g) => {
        const active = (expanded === undefined ? groups[0]?.title : expanded) === g.title
        const current = Math.min(at, Math.max(0, Math.ceil(g.entries.length / 6) - 1))
        return (
          <div key={g.title} className="summary-group">
            <button
              aria-expanded={active}
              className="summary-row"
              onClick={() => {
                set(active ? null : g.title)
                move(0)
              }}
            >
              <b>{g.title}</b>
              <strong>{g.count} 场</strong>
              <small>
                确定 {g.confirmed}/{g.total} 条
              </small>
              <ChevronDown size={16} />
              <i style={{ width: (g.count / max) * 100 + '%' }}>
                <i style={{ width: (g.confirmed / g.total) * 100 + '%' }} />
              </i>
            </button>
            {active && (
              <div className="summary-items">
                {g.entries.slice(current * 6, current * 6 + 6).map((entry) => (
                  <Statement key={entry.text} entry={entry} onSelect={onSelect} />
                ))}
                {g.entries.length > 6 && (
                  <Pager total={g.entries.length} index={current} limit={6} change={move} />
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
function Statement({
  entry,
  onSelect,
}: {
  entry: ReturnType<typeof statements>[number]
  onSelect: (row: Case) => void
}) {
  const [open, show] = useState(false)
  const sessions = [...entry.sessions]
  return (
    <div className="statement">
      <span>{entry.text}</span>
      <div>
        {sessions.length > 1 && (
          <button className="all-voices" aria-expanded={open} onClick={() => show(!open)}>
            {open ? '收起名单' : sessions.length + ' 场同一表述'}
            <ChevronDown size={13} />
          </button>
        )}
        {(open || sessions.length === 1) &&
          sessions.map(([id, rows]) => (
            <button key={id} onClick={() => onSelect(rows[0])}>
              {personName(rows[0].who)}
              <ArrowUpRight size={13} />
            </button>
          ))}
      </div>
    </div>
  )
}
