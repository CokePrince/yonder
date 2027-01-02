import { useEffect, useState } from 'react'
import { ArrowUpRight, ChevronRight } from 'lucide-react'
import { type Finding, type Study, peopleOf, sharedSessions, type Citation } from './findings'
import { personName, stamp } from './model'
import { Choice } from './ui/Choice'
import { Sheet, Empty, Pager, SearchBox } from './ui/common'
import { Record as Transcript } from './Records'
import { goToLine, goToFinding, useStudio } from './state'
import { sessionKey } from './claims'

export function FindingDetail({ item, study }: { item: Finding; study: Study }) {
  const { close } = useStudio()
  useEffect(() => {
    const expiry = study.expires
    if (!expiry) return
    const expire = () => {
      if (Date.now() >= expiry) close()
    }
    const id = window.setInterval(expire, 1000)
    document.addEventListener('visibilitychange', expire)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', expire)
    }
  }, [study.expires, close])
  const [source, read] = useState<Citation>()
  const [facet, pick] = useState(-1)
  const [query, search] = useState('')
  const [page, turn] = useState(0)
  const [also, narrow] = useState('')
  const related = study.items
    .filter((f) => f.key !== item.key)
    .map((f) => ({ f, sessions: sharedSessions(item, f) }))
    .filter((g) => g.sessions.size)
  const joint = related.find((g) => g.f.key === also)
  const refs =
    facet === -1
      ? item.refs
      : [
          ...new Map(
            item.facets[facet].refs.map((r) => [JSON.stringify([sessionKey(r.who), r.event]), r]),
          ).values(),
        ]
  const match = query.trim().toLowerCase()
  const visible = refs.filter(
    (r) =>
      (!joint || joint.sessions.has(sessionKey(r.who))) &&
      [personName(r.who), r.who.id, r.label, r.excerpt].join(' ').toLowerCase().includes(match),
  )
  const subset = visible.slice(page * 5, page * 5 + 5)
  const report = study.source === 'report'
  function change(i: number) {
    pick(i)
    narrow('')
    turn(0)
    search('')
  }
  return (
    <>
      <Sheet
        title={item.label}
        eyebrow={(report ? '报告发现' : '访谈证据') + '　·　' + item.sessions.length + ' 场访谈'}
        size="wide"
      >
        <section className="finding-detail">
          {item.title !== item.label && <h3>{item.title}</h3>}
          {item.note && item.facets.length < 2 && <p>{item.note}</p>}
          <small>
            {study.through !== undefined ? '回看前 ' + study.through + ' 场，仅显示当时已有的来源。' : ''}
            {report ? '本条引用' : study.confirmedOnly ? '确定的证据涉及' : '本组涉及'}{' '}
            {item.sessions.length} 场，共 {study.sample.length} 场{report ? '报告样本' : '访谈'}。
            {!report && (
              <>
                共 {item.evidence.length} 条证据，{item.confirmed} 条为确定。
              </>
            )}
            同一场可计入多组，提及不代表赞同。
          </small>
          {study.through === undefined && item.sessions.length > 1 && (
            <button
              className="quiet teal study-compare"
              onClick={() => goToFinding(item.key, report, study.confirmedOnly)}
            >
              对照整组证据
              <ArrowUpRight size={15} />
            </button>
          )}
          {item.facets.length > 1 && (
            <div className={report ? 'facets long' : 'facets'}>
              <button aria-pressed={facet < 0} onClick={() => change(-1)}>
                全部来源
              </button>
              {item.facets.map((f, i) => (
                <button key={i} aria-pressed={facet === i} onClick={() => change(i)}>
                  {f.title}
                  <small>{peopleOf(f.refs).length} 场</small>
                </button>
              ))}
            </div>
          )}
          <div className="line">
            {related.length && !report ? (
              <Choice
                aria-label="筛选共同提及的访谈"
                value={also}
                onValue={(key) => {
                  narrow(key)
                  pick(-1)
                  search('')
                  turn(0)
                }}
              >
                <option value="">所有访谈</option>
                {related.map(({ f, sessions }) => (
                  <option value={f.key} key={f.key}>
                    也提到{f.label} · {sessions.size} 场
                  </option>
                ))}
              </Choice>
            ) : (
              <h4>引用来源</h4>
            )}
            <SearchBox
              placeholder={report ? '搜索受访者' : '搜索受访者或原话'}
              value={query}
              onChange={(q) => {
                search(q)
                turn(0)
              }}
            />
          </div>
          {subset.map((r) => (
            <div className="citation-row" key={JSON.stringify([sessionKey(r.who), r.event])}>
              <button className="citation" onClick={() => read(r)}>
                <div>
                  <b>{personName(r.who)}</b>
                  <small>
                    {stamp(r.who.time, true)}　·　#{r.seq}
                  </small>
                </div>
                {r.excerpt && <span>{r.excerpt}</span>}
                <ArrowUpRight size={15} />
              </button>
              {!!r.label && (
                <button
                  title="在证据管理中对照"
                  className="citation-label"
                  onClick={() => goToLine(r.label!, sessionKey(r.who), r.event)}
                >
                  {r.label}
                  <ChevronRight size={13} />
                </button>
              )}
            </div>
          ))}
          {!subset.length ? (
            <Empty>没有匹配的来源</Empty>
          ) : (
            <Pager total={visible.length} index={page} change={turn} limit={5} />
          )}
        </section>
      </Sheet>
      {source && (
        <Transcript
          person={source.who}
          event={source.event}
          back={() => read(undefined)}
          returnLabel="返回引用来源"
        />
      )}
    </>
  )
}
