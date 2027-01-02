import { concept, fromTalks, type Study, type Finding } from './findings'
import { useSavedStudy } from './useFindings'
import { Arrival } from './Arrival'
import { useEffect, useMemo, useRef, useState } from 'react'
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronRight,
  CircleDashed,
  Copy,
  Layers,
  MessageCircleQuestion,
  Rows3,
  ChevronsUpDown,
  Trash2,
} from 'lucide-react'
import { states, sessionKey, type Talk, type Turn, type Case } from './claims'
import { EvidenceSummary } from './EvidenceSummary'
import { useTalks } from './useTalks'
import { personName, stamp, type Person } from './model'
import { useStudio, copyText, readLine, clearLine, workspaceScroll } from './state'
import { Sheet, Empty, PageHead, Portrait, SearchBox } from './ui/common'
import { Choice } from './ui/Choice'
import { Record as Transcript } from './Records'

const levels: Record<string, string> = { L1: '表述', L2: '假设', L3: '洞察' }
const scopes = ['全部状态', ...new Set(Object.values(states))]
type Drafts = Record<string, string>
const personKey = (p: Person) => JSON.stringify([p.topic, p.id])
function matchesStatus(r: Case, scope: string) {
  if (scope === '全部状态') return true
  return states[r.claim.claim_status] === scope
}
type Idea = { finding: Finding; source: Study['source'] }
type Group = { id: string; title: string; rows: Case[]; sessions: Map<string, Case[]>; idea?: Idea }
function collect(items: Case[], idea?: Idea) {
  const groups = new Map<string, Group>()
  for (const row of items) {
    const session = sessionKey(row.who)
    const id =
      idea?.finding.key ?? JSON.stringify([row.who.topic, row.label || null, row.label ? null : session])
    let group = groups.get(id)
    if (!group) {
      group = {
        id,
        title:
          (idea?.source === 'report' ? idea.finding.label : idea?.finding.title) ||
          row.label ||
          personName(row.who) + '的访谈',
        rows: [],
        sessions: new Map(),
        idea,
      }
      groups.set(id, group)
    }
    const members = group.sessions.get(session) || []
    members.push(row)
    group.sessions.set(session, members)
    group.rows.push(row)
  }
  return [...groups.values()]
}

// Join citations to existing evidence by both session and event. A report can
// cite material with no claims. Do not manufacture a claim or copy its status.
function byFinding(study: Study, items: Case[]) {
  if (study.source !== 'report') {
    const eligible = new Map(items.map((r) => [r.id, r]))
    return study.items.flatMap((finding) =>
      collect(
        finding.evidence.flatMap((r) => eligible.get(r.id) ?? []),
        { finding, source: study.source },
      ),
    )
  }
  const rowsByEvent = new Map<string, Case[]>()
  for (const row of items)
    for (const source of row.sources) {
      const key = JSON.stringify([sessionKey(row.who), source.id])
      const rows = rowsByEvent.get(key) ?? []
      rows.push(row)
      rowsByEvent.set(key, rows)
    }
  return study.items.flatMap((finding) => {
    const rows = new Set<Case>()
    for (const ref of finding.refs) {
      const id = sessionKey(ref.who)
      for (const row of rowsByEvent.get(JSON.stringify([id, ref.event])) ?? []) rows.add(row)
    }
    return collect([...rows], { finding, source: study.source })
  })
}

function Question({ who, value, save }: { who: Person; value: string; save: (q: string) => void }) {
  const { close } = useStudio()
  const [text, write] = useState(value)
  return (
    <Sheet title="追问草稿" eyebrow={personName(who)}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          if (text.trim()) save(text.trim())
        }}
      >
        <label>
          还想了解什么？
          <textarea
            required
            value={text}
            onChange={(e) => write(e.target.value)}
            rows={4}
            maxLength={500}
            placeholder="写下原话里还没说清、又会影响研究的问题"
          />
        </label>
        <p className="hint">
          同一主题下，这位受访者共用一份草稿。仅在当前浏览器标签页保留，不会发送给对方。
        </p>
        <footer className="actions">
          {value && (
            <button type="button" className="quiet danger" onClick={() => save('')}>
              <Trash2 />
              删除草稿
            </button>
          )}
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={!text.trim()}>
            保存草稿
          </button>
        </footer>
      </form>
    </Sheet>
  )
}

function Surrounding({ turn, who, side }: { turn?: Turn; who: Person; side: string }) {
  const { open } = useStudio()
  return (
    <button
      className="nearby"
      disabled={!turn}
      onClick={() => turn && open(<Transcript person={who} event={turn.id} />)}
    >
      <small>{side}</small>
      <span>{turn?.text || '没有更多原话'}</span>
    </button>
  )
}
function Excerpt({
  row,

  turns,
  expand,
  chosen,
}: {
  chosen: boolean
  row: Case

  turns: Turn[]
  expand: boolean
}) {
  const { open } = useStudio()
  const { claim, who, level } = row
  return (
    <div className="case-focus" data-selected={chosen || undefined}>
      {row.sources.map((s) => {
        const pos = turns.findIndex((t) => t.id === s.id)
        const context = expand && pos >= 0
        return (
          <div className="source-slice" key={s.id}>
            {context && <Surrounding who={who} turn={turns[pos - 1]} side="前一句" />}
            <button className="utterance" onClick={() => open(<Transcript person={who} event={s.id} />)}>
              <span>{s.utterance ? '“' + s.text + '”' : s.text}</span>
              <small>
                {s.utterance ? '查看原文' : '查看记录'} · #{s.seq}
                <ArrowUpRight size={15} />
              </small>
            </button>
            {context && <Surrounding who={who} turn={turns[pos + 1]} side="后一句" />}
          </div>
        )
      })}
      <small className="quote-status">
        <span>{states[claim.claim_status]}</span> · {levels[level] || '其他'}
        {claim.claim_status === 'rejected' && ' · 不符合'}
        {claim.claim_status !== 'confirmed' &&
          (claim.unresolved_conflict
            ? ' · 存在跨轮陈述冲突'
            : claim.ambiguity_reason && ' · ' + claim.ambiguity_reason)}
        {claim.context_note && <span> · {claim.context_note}</span>}
      </small>
    </div>
  )
}
function Reading({
  group: allRows,
  target,
  talks,
  drafts,
  edit,
  back,
  followUp,
}: {
  group: Group
  target?: { session: string; event: string }
  talks: Talk[]
  drafts: Drafts
  edit: (p: Person) => void
  followUp: boolean
  back: () => void
}) {
  const { toast } = useStudio()
  const [filter, byIdea] = useState('')
  const [limit, showMore] = useState(6)
  const sentinel = useRef<HTMLDivElement>(null)
  const chips = useMemo(() => {
    const buckets = new Map<string, Case[]>()
    for (const row of allRows.rows) {
      const name = allRows.idea ? row.label || '其他' : concept(row)?.[0] || '其他'
      if (!buckets.has(name)) buckets.set(name, [])
      buckets.get(name)!.push(row)
    }
    return [...buckets].sort(([a, x], [b, y]) =>
      a === '其他' ? 1 : b === '其他' ? -1 : y.length - x.length,
    )
  }, [allRows])
  const filterLabel = allRows.idea ? '按访谈话题筛选' : '按相近表达筛选'
  function chooseFilter(name: string) {
    byIdea(name)
    showMore(6)
    pinpoint(undefined)
  }
  const options = chips.map(([name, rows]) => ({
    name,
    count: new Set(rows.map((r) => sessionKey(r.who))).size,
  }))
  const group = useMemo(() => {
    const chosen = chips.find(([idea]) => filter === idea)
    if (!chosen) return allRows
    return collect(chosen[1], allRows.idea)[0]
  }, [allRows, chips, filter])
  const sessions = Array.from(group.sessions)
  const selected = target && sessions.findIndex(([id]) => id === target.session)
  if (selected !== undefined && selected > 0) sessions.unshift(...sessions.splice(selected, 1))
  const list = useRef<HTMLDivElement>(null)
  const [context, expand] = useState(false)
  const [chosenRow, pinpoint] = useState<string>()
  const [overview, summarize] = useState(
    !!target && !target.session && !!allRows.idea && allRows.sessions.size > 1,
  )
  useEffect(() => {
    const end = sentinel.current
    if (!end || overview || limit >= sessions.length) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) showMore((n) => n + 6)
      },
      { rootMargin: '320px' },
    )
    observer.observe(end)
    return () => observer.disconnect()
  }, [overview, limit, sessions.length])
  const bySession = useMemo(() => new Map(talks.map((t) => [sessionKey(t.who), t])), [talks])
  const hasContext = group.rows.some((r) => r.sources.some((s) => s.utterance))
  const pending = allRows.rows.filter((r) => matchesStatus(r, '模糊')).length
  return (
    <article className="evidence-pane">
      <button className="quiet back-list" onClick={back}>
        <ArrowLeft />
        {followUp ? '返回待追问' : '返回证据列表'}
      </button>
      <header className="line">
        <div>
          <small>
            {followUp ? '待追问' : group.idea?.source === 'report' ? '报告引用' : '原话对照'} ·{' '}
            {allRows.sessions.size} 场访谈
            {pending > 0 ? '　·　' + pending + ' 条模糊' : ''}
          </small>
          <h2>{group.title}</h2>
        </div>
        <div className="source-options">
          {allRows.sessions.size > 1 && (
            <button
              className="reading-mode"
              aria-pressed={overview}
              onClick={() => {
                summarize(!overview)
                expand(false)
                showMore(6)
              }}
            >
              <Rows3 size={16} />
              {overview ? '逐场查看' : '按内容汇总'}
            </button>
          )}
          {!overview && hasContext && (
            <button className="reading-mode" aria-pressed={context} onClick={() => expand(!context)}>
              <ChevronsUpDown size={16} />
              {context ? '收起上下文' : '带上前后文'}
            </button>
          )}
        </div>
      </header>
      {chips.length > 1 &&
        allRows.sessions.size > 4 &&
        (options.length > 4 || options.some((o) => o.name.length > 16) ? (
          <div className="idea-select">
            <Choice value={filter} aria-label={filterLabel} onValue={chooseFilter}>
              <option value="">
                {allRows.idea ? '全部访谈话题' : '全部表述'} · {allRows.sessions.size} 场
              </option>
              {options.map(({ name, count }) => (
                <option key={name} value={name}>
                  {name} · {count} 场
                </option>
              ))}
            </Choice>
          </div>
        ) : (
          <div className="idea-filter" aria-label={filterLabel}>
            {[{ name: '', count: allRows.sessions.size }, ...options].map(({ name, count }) => (
              <button key={name} aria-pressed={name === filter} onClick={() => chooseFilter(name)}>
                {name || '全部'}
                <small>{count}</small>
              </button>
            ))}
          </div>
        ))}
      {overview ? (
        <EvidenceSummary
          key={filter}
          rows={group.rows}
          onSelect={(row) => {
            const id = sessionKey(row.who)
            pinpoint(row.id)
            const where = sessions.findIndex(([sid]) => id === sid)
            if (where < 0) return
            showMore((n) => Math.max(n, where + 1))
            summarize(false)
            expand(true)
            requestAnimationFrame(() => {
              const el = list.current?.querySelectorAll<HTMLElement>('.case-branch')[where]
              el?.focus({ preventScroll: true })
              const slice = el?.querySelector('.case-focus[data-selected] .utterance')
              if (slice) slice.scrollIntoView({ block: 'center' })
              else el?.scrollIntoView({ block: 'center' })
            })
          }}
        />
      ) : (
        <>
          <div ref={list} className="source-columns" data-single={group.sessions.size === 1}>
            {sessions.slice(0, limit).map(([id, rows]) => {
              const { who } = rows[0]
              const draft = drafts[personKey(who)]
              return (
                <section
                  key={id}
                  className="case-branch"
                  tabIndex={-1}
                  data-linked={id === target?.session}
                >
                  <div className="line">
                    <div className="identity">
                      <Portrait person={who} />
                      <div>
                        <b>{personName(who)}</b>
                        {id === target?.session && (
                          <small className="origin-marker">
                            原话定位 · #
                            {rows.flatMap((row) => row.sources).find((s) => s.id === target.event)?.seq}
                          </small>
                        )}
                        <small>{stamp(who.time, true)}</small>
                      </div>
                    </div>
                    <button className="quiet note-link" onClick={() => edit(who)}>
                      <MessageCircleQuestion />
                      {draft ? '编辑草稿' : '记下追问'}
                    </button>
                  </div>
                  {draft && (
                    <div className="question-note">
                      <p>{draft}</p>
                      <button className="quiet teal" onClick={() => copyText(draft, toast)}>
                        <Copy />
                        复制问题
                      </button>
                    </div>
                  )}
                  {rows.map((row) => (
                    <Excerpt
                      key={row.id}
                      row={row}
                      chosen={
                        chosenRow
                          ? chosenRow === row.id
                          : id === target?.session && row.sources.some((s) => s.id === target?.event)
                      }
                      turns={bySession.get(id)?.turns || []}
                      expand={context}
                    />
                  ))}
                </section>
              )
            })}
          </div>
          {sessions.length > limit && <div ref={sentinel} aria-hidden="true" />}
        </>
      )}
    </article>
  )
}
export function Evidence({ param }: { param: string }) {
  const { data, open, close, toast, topic, select } = useStudio()
  const all = data.records || data.people
  const [scopeId, chooseTopic] = useState(topic.id || all[0]?.topic || '')
  const { talks, loading, failed, retry, loaded, total } = useTalks(scopeId)
  const items = useMemo(() => talks.flatMap((t) => t.cases), [talks])
  const [q, search] = useState('')
  const [level, filter] = useState('')
  const [target, reset] = useState(() => (param === 'from-reading' ? readLine() : undefined))
  const [scope, change] = useState(target?.confirmed ? '确定' : scopes[0])
  const [fromReport, preferReport] = useState(!!target?.report)
  const statuses = scopes.slice(1).filter((status) => items.some((r) => matchesStatus(r, status)))
  const types = [...new Set(items.map((r) => r.level).filter(Boolean))]
  const showStatus = statuses.length > 1 || scope !== scopes[0]
  const showType = types.length > 1 || !!level
  const [selection, choose] = useState(target?.finding ?? '')
  const [pending, showPending] = useState(false)
  useEffect(() => {
    if (param === 'from-reading') clearLine()
  }, [param])

  const { checking, current: saved } = useSavedStudy(scopeId, fromReport)
  const native = useMemo(() => {
    const sets = new Map<string, Talk[]>()
    for (const t of talks) {
      const set = sets.get(t.who.topic) ?? []
      set.push(t)
      sets.set(t.who.topic, set)
    }
    return [...sets.values()].flatMap((set) => {
      const study = fromTalks(set)
      const rows = set.flatMap((t) => t.cases)
      const primary = byFinding(study, rows)
      const taken = new Set(primary.flatMap((g) => g.rows))
      return [...primary, ...collect(rows.filter((r) => !taken.has(r)))].map((g) => ({
        ...g,
        id: scopeId ? g.id : JSON.stringify([set[0].who.topic, g.id]),
      }))
    })
  }, [talks, scopeId])
  const detail = useRef<HTMLDivElement>(null)
  const previous = useRef<{ row: HTMLButtonElement; scroll: number } | null>(null)
  const draftKey = 'yonder:questions:' + data.user.id
  const [drafts, update] = useState<Drafts>(() => {
    try {
      return JSON.parse(sessionStorage.getItem(draftKey) || '{}') || {}
    } catch {
      return {}
    }
  })
  function edit(who: Person) {
    const key = personKey(who)
    open(
      <Question
        who={who}
        value={drafts[key] || ''}
        save={(value) => {
          const next = { ...drafts }
          if (value) next[key] = value
          else delete next[key]
          update(next)
          try {
            sessionStorage.setItem(draftKey, JSON.stringify(next))
          } catch {
            toast('浏览器存储不可用，离开本页后草稿将清除')
          }
          if (!value && pending) focus()
          close()
        }}
      />,
    )
  }
  const topicTitle = (id: string) => data.topics.find((t) => t.id === id)?.title || id
  const term = q.trim().toLowerCase()
  const questions = useMemo(() => {
    const byPerson = new Map<string, Group>()
    for (const row of items) {
      const id = personKey(row.who)
      if (!drafts[id]) continue
      let g = byPerson.get(id)
      if (!g) {
        g = { id, title: personName(row.who), rows: [], sessions: new Map() }
        byPerson.set(id, g)
      }
      g.rows.push(row)
      const key = sessionKey(row.who)
      const list = g.sessions.get(key) ?? []
      list.push(row)
      g.sessions.set(key, list)
    }
    for (const group of byPerson.values())
      for (const rows of group.sessions.values()) rows.sort((a, b) => a.sources[0].seq - b.sources[0].seq)
    return [...byPerson.values()]
  }, [items, drafts])
  const groups = useMemo(() => {
    if (pending)
      return questions.filter((g) => [g.title, drafts[g.id]].join(' ').toLowerCase().includes(term))
    const base = fromReport ? (saved?.study ? byFinding(saved.study, items) : []) : native
    return base.flatMap((g) => {
      const rows = g.rows.filter(
        (r) =>
          matchesStatus(r, scope) &&
          (!level || level === r.level) &&
          (!term ||
            [g.title, personName(r.who), r.who.id, r.label, ...r.sources.map((s) => s.text)]
              .join(' ')
              .toLowerCase()
              .includes(term)),
      )
      if (!rows.length) return []
      const sessions = new Map<string, Case[]>()
      for (const row of rows) {
        const id = sessionKey(row.who)
        const values = sessions.get(id) ?? []
        values.push(row)
        sessions.set(id, values)
      }
      return [{ ...g, rows, sessions }]
    })
  }, [pending, questions, term, drafts, fromReport, saved, items, native, scope, level])
  const unique = new Set(groups.flatMap((g) => g.rows)).size
  const selected = target?.session
    ? groups.find((g) =>
        g.rows.some(
          (r) => sessionKey(r.who) === target.session && r.sources.some((s) => s.id === target.event),
        ),
      )?.id
    : selection
  function switchPanel(next: boolean) {
    showPending(next)
    preferReport(false)
    search('')
    change(scopes[0])
    filter('')
    focus()
  }
  const current =
    groups.find((g) => g.id === selected) ||
    (selected && (loading || checking || target?.finding) ? undefined : groups[0])
  function focus(id = '') {
    reset(undefined)
    choose(id)
    if (id)
      requestAnimationFrame(() => {
        const pane = detail.current
        pane?.scrollTo(0, 0)
        if (pane && (pane.getBoundingClientRect().top < 0 || matchMedia('(max-width:760px)').matches))
          pane.scrollIntoView({ block: 'start' })
      })
  }
  const topics = [...new Set([...data.topics.map((t) => t.id), ...all.map((p) => p.topic)])].filter(Boolean)
  return (
    <>
      <PageHead
        topic={false}
        title="证据管理"
        sub="提取出的访谈原话。"
      >
        <Choice
          icon={<Layers size={16} />}
          value={scopeId}
          aria-label="筛选证据主题"
          onValue={(value) => {
            chooseTopic(value)
            showPending(false)
            preferReport(false)
            focus()
            search('')
            change(scopes[0])
            filter('')
            if (data.topics.some((t) => t.id === value)) select(value)
          }}
        >
          <option value="">全部主题</option>
          {topics.map((id) => (
            <option key={id} value={id}>
              {topicTitle(id)}
              {!data.topics.some((t) => t.id === id) && '（历史）'}
            </option>
          ))}
        </Choice>
      </PageHead>
      {!!failed && !loading && (
        <p role="alert">
          {failed} 场访谈暂时无法读取，列表仅含已读取的证据。
          <button className="quiet teal" onClick={retry}>
            重试
          </button>
        </p>
      )}
      {loading && !items.length ? (
        <Arrival motion="gather" label="正在汇集访谈证据" done={loaded} total={total} unit="场" />
      ) : !items.length ? (
        <Empty>当前范围暂无可查看的证据</Empty>
      ) : (
        <div className={'review-layout' + (selected && current ? ' inspecting' : '')}>
          <div className="queue" data-ideas="true" data-pending={pending}>
            <div className="group-switch" role="group" aria-label="证据与追问">
              <button aria-pressed={!pending} onClick={() => switchPanel(false)}>
                全部证据
              </button>
              <button aria-pressed={pending} onClick={() => switchPanel(true)}>
                待追问{questions.length ? ' · ' + questions.length : ''}
              </button>
            </div>
            <div className="line queue-heading" aria-live="polite">
              <h2>
                {checking
                  ? '读取报告中'
                  : pending
                    ? groups.length + ' 位受访者'
                    : groups.length + (fromReport ? ' 组报告引用' : ' 组证据')}
              </h2>
              <small>{loading ? '读取中 ' + loaded + ' / ' + total : unique + ' 条证据'}</small>
              {loading && (
                <progress className="arrival-meter" aria-label="正在汇集访谈证据" value={loaded} max={total} />
              )}
            </div>
            {pending && <p className="idea-note">仅保留本标签页记下的草稿，不会自动发送。</p>}
            {fromReport && (
              <p className="idea-note">
                {saved?.error ? '报告暂时无法读取' : '仅显示报告引用的证据。'}
                <button className="quiet teal" onClick={() => switchPanel(false)}>
                  返回全部证据
                </button>
              </p>
            )}
            <SearchBox
              value={q}
              placeholder={pending ? '搜索姓名或追问' : '搜索话题、原话或受访者'}
              onChange={(v) => {
                search(v)
                focus()
              }}
            />
            {!pending && (showType || showStatus) && (
              <div className="case-filter">
                {showStatus && (
                  <Choice
                    value={scope}
                    aria-label="证据状态"
                    onValue={(s) => {
                      change(s)
                      focus()
                    }}
                  >
                    {[scopes[0], ...statuses].map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </Choice>
                )}
                {showType && (
                  <Choice
                    value={level}
                    aria-label="证据类型"
                    onValue={(l) => {
                      filter(l)
                      focus()
                    }}
                  >
                    <option value="">全部类型</option>
                    {types.map((id) => (
                      <option key={id} value={id}>
                        {levels[id] || id}
                      </option>
                    ))}
                  </Choice>
                )}
              </div>
            )}
            <div className="review-list">
              {groups.map((g) => (
                <button
                  key={g.id}
                  className="case-row"
                  aria-current={current === g ? 'true' : undefined}
                  onClick={(e) => {
                    previous.current = { row: e.currentTarget, scroll: workspaceScroll().scrollTop }
                    focus(g.id)
                  }}
                >
                  {!scopeId && <small>{topicTitle(g.rows[0].who.topic)}</small>}
                  <div className="line">
                    <b>{g.title}</b>
                    <ChevronRight size={16} />
                  </div>

                  {pending && <p className="draft-preview">{drafts[g.id]}</p>}
                  <small>
                    {g.sessions.size} 场访谈　·　{g.rows.length} 条证据
                    {!pending && g.rows.some((r) => matchesStatus(r, '模糊')) && (
                      <span>{g.rows.filter((r) => matchesStatus(r, '模糊')).length} 模糊</span>
                    )}
                  </small>
                </button>
              ))}
              {!groups.length && !loading && !checking && (
                <Empty
                  action={
                    <button
                      className="quiet teal"
                      onClick={() => {
                        switchPanel(false)
                        change(scopes[0])
                        filter('')
                        search('')
                        focus()
                      }}
                    >
                      查看全部证据
                    </button>
                  }
                >
                  {pending
                    ? term
                      ? '没有匹配的追问'
                      : '暂无待追问。逐场查看原话时，可在姓名旁记下追问。'
                    : '没有匹配的证据'}
                </Empty>
              )}
            </div>
          </div>
          <div className="reading" ref={detail}>
            {current ? (
              <Reading
                key={JSON.stringify([current.id, term, scope, level, pending, fromReport])}
                target={current.id === selected ? target : undefined}
                group={current}
                talks={talks}
                drafts={drafts}
                edit={edit}
                followUp={pending}
                back={() => {
                  focus()
                  requestAnimationFrame(() => {
                    const entry = previous.current
                    if (!entry?.row.isConnected) return
                    workspaceScroll().scrollTo(0, entry.scroll)
                    entry.row.focus({ preventScroll: true })
                  })
                }}
              />
            ) : checking ? (
              <Arrival motion="focus" label="正在读取最新报告" />
            ) : (
              <div className="reading-empty">
                <CircleDashed />
                <p>{pending ? '从原话旁的「记下追问」保存草稿。' : '调整筛选条件，查看访谈原话。'}</p>
              </div>
            )}
          </div>
        </div>
      )}
    </>
  )
}
