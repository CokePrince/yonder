import { useEffect, useState, type CSSProperties } from 'react'
import { ArrowUpRight, ChevronRight, FileChartColumn, Layers } from 'lucide-react'
import { CoverArt } from './ink/CoverArt'
import { Arrival } from './Arrival'
import type { Report } from './LiveReport'
import { ReportPreview, ReportDownloads, ReportFrame } from './ReportView'
import { Record, sid } from './Records'
import { palettes, personName, stamp, type Person } from './model'
import { authorizedRows, loadVolumes, readVolume, type Volume } from './reportLibrary'
import { go, useStudio } from './state'
import { Choice } from './ui/Choice'
import { Empty, PageHead, Portrait, SearchBox, Tabs } from './ui/common'
import './reports.css'

function VolumeButton({ book, topic, palette }: { book: Volume; topic: string; palette: number }) {
  const { openReport } = useStudio()
  // Keep a volume's artwork when another report arrives or filters change.
  let variant = 0
  for (const c of book.id) variant = (31 * variant + c.charCodeAt(0)) % 6
  const date = stamp(book.created, true)
  const full = book.title.replace(/｜访谈分析报告$/, '')
  const [lead] = full.split('：')
  const title = full.length > 16 && lead.length >= 5 ? lead : full
  return (
    <button
      className="report-volume"
      data-edition={variant}
      title={book.title + ' · ' + date}
      aria-label={book.title + ' · ' + book.sessions.length + ' 场访谈 · ' + date}
      onClick={() => openReport(<Reader book={book} topic={topic} />)}
    >
      <span className="volume-top">
        <time>{date.slice(0, 10)}</time>
      </span>
      <strong>{title}</strong>
      <span className="volume-count">
        {book.sessions.length} 场访谈{book.expires && ' · ' + date.slice(11)}
      </span>
      <CoverArt variant={variant} palette={palette} />
      <ArrowUpRight className="volume-arrow" size={17} />
    </button>
  )
}

type Library = Awaited<ReturnType<typeof loadVolumes>>

export function Reports() {
  const { data, select: selectTopic } = useStudio()
  const [scope, select] = useState('')
  const [term, search] = useState('')
  const [revision, bump] = useState(0)
  const [library, receive] = useState<Library>()
  const [now, tick] = useState(Date.now)
  useEffect(() => {
    const ctl = new AbortController()
    receive(undefined)
    void loadVolumes(data, ctl.signal)
      .then((result) => {
        if (!ctl.signal.aborted) receive(result)
      })
      .catch(() => {
        if (!ctl.signal.aborted) receive({ volumes: [], failed: true })
      })
    const refresh = () => bump((n) => n + 1)
    const expire = () => tick(Date.now())
    const timer = window.setInterval(expire, 15000)
    document.addEventListener('visibilitychange', expire)
    window.addEventListener('yonder-report-saved', refresh)
    return () => {
      ctl.abort()
      clearInterval(timer)
      document.removeEventListener('visibilitychange', expire)
      window.removeEventListener('yonder-report-saved', refresh)
    }
  }, [data.records, revision])

  const names = new Map(data.topics.map((t) => [t.id, t]))
  const shelves = new Map<string, Volume[]>()
  for (const book of library?.volumes || []) {
    if (book.expires && book.expires <= now) continue
    if (!shelves.has(book.topic)) shelves.set(book.topic, [])
    shelves.get(book.topic)!.push(book)
  }
  const heading = (id: string) => names.get(id)?.title || id
  const query = term.trim().toLowerCase()
  const groups = [...shelves]
    .map(([id, books]) => ({
      id,
      title: heading(id),
      palette: palettes[names.get(id)?.palette ?? 0],
      books: books.sort((a, b) => b.created - a.created),
    }))
    .sort((a, b) => b.books[0].created - a.books[0].created)
  const visible = groups
    .filter((g) => !scope || g.id === scope)
    .map((g) => ({
      ...g,
      books: g.books.filter((book) => (g.title + ' ' + book.title).toLowerCase().includes(query)),
    }))
    .filter((g) => g.books.length)
  const count = visible.reduce((n, g) => n + g.books.length, 0)
  const loading = !library
  return (
    <>
      <PageHead title="访谈报告" topic={false}>
        <SearchBox value={term} onChange={search} placeholder="搜索报告或主题" />
        <Choice icon={<Layers size={16} />} aria-label="筛选报告主题" value={scope} onValue={select}>
          <option value="">全部主题</option>
          {groups.map((g) => (
            <option key={g.id} value={g.id}>
              {g.title}
            </option>
          ))}
        </Choice>
        <button
          className="btn"
          onClick={() => {
            if (scope && names.has(scope)) selectTopic(scope)
            go('records')
          }}
        >
          <FileChartColumn />
          生成报告
        </button>
      </PageHead>
      {library?.failed && (
        <p className="library-note" role="alert">
          部分报告读取失败。
          <button className="quiet teal" onClick={() => bump((n) => n + 1)}>
            重新加载
          </button>
        </p>
      )}
      {loading && <Arrival motion="gather" label="正在整理访谈报告" />}
      {visible.map(({ id, title, books, palette }) => (
        <section
          className="report-shelf"
          key={id}
          aria-label={title}
          style={
            { '--pigment': palette.main, '--ink': palette.ink, '--accent': palette.accent } as CSSProperties
          }
        >
          <header>
            <i className="dot" />
            <h2>{title}</h2>
            <small>{books.length} 篇</small>
          </header>
          <div className="shelf-books">
            {books.map((book) => (
              <VolumeButton key={book.id} book={book} topic={title} palette={names.get(id)?.palette ?? 0} />
            ))}
          </div>
        </section>
      ))}
      {!loading &&
        !library?.failed &&
        !count &&
        (query || scope ? (
          <Empty
            action={
              <button
                className="quiet teal"
                onClick={() => {
                  select('')
                  search('')
                }}
              >
                清除筛选
              </button>
            }
          >
            没有匹配的访谈报告
          </Empty>
        ) : (
          <Empty
            action={
              <button className="btn light" onClick={() => go('records')}>
                前往访谈记录
              </button>
            }
          >
            还没有访谈报告，选择访谈记录即可生成。
          </Empty>
        ))}
    </>
  )
}

export function Reader({ book, topic }: { book: Volume; topic: string }) {
  const { data, closeReport: close, toast, reportPage } = useStudio()
  const [doc, setDoc] = useState<Report>()
  const [error, fail] = useState('')
  const [notice, notify] = useState('')
  const [body, showBody] = useState(false)
  const [source, view] = useState<{ person: Person; event?: string }>()
  useEffect(() => {
    const ctl = new AbortController()
    void readVolume(book.id, ctl.signal)
      .then((result) => {
        if (ctl.signal.aborted) return
        if (!result || result.report_id !== book.id || !(Date.parse(result.expires_at) > Date.now())) {
          fail('报告已过期或来源已不可用')
          window.dispatchEvent(new Event('yonder-report-saved'))
        } else setDoc(result)
      })
      .catch(() => {
        if (!ctl.signal.aborted) fail('无法读取报告，请稍后重试')
      })
    return () => ctl.abort()
  }, [book.id])
  useEffect(() => {
    if (!doc) return
    const expire = () => {
      if (Date.parse(doc.expires_at) <= Date.now()) {
        close()
        toast('报告已过期')
      }
    }
    const timer = window.setInterval(expire, 10000)
    document.addEventListener('visibilitychange', expire)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', expire)
    }
  }, [doc, close, toast])
  const records = new Map((data.records || data.people).map((p) => [sid(p), p]))
  const rows = authorizedRows(doc ? doc.sample.map((s) => s.session_id) : book.sessions, records)
  const report = doc
  const open = (id: string, event?: string) => {
    const person = rows?.find((p) => sid(p) === id)
    if (person) view({ person, event })
    else notify('该访谈不在报告的可访问记录中')
  }
  const tab = '关联记录 · ' + (rows?.length || 0) + ' 场'
  const record = source && rows?.includes(source.person) && (
    <Record
      key={sid(source.person) + source.event}
      inline={!!reportPage}
      person={source.person}
      event={source.event}
      back={() => view(undefined)}
    />
  )
  return (
    <>
      <ReportFrame title={doc?.title || book.title} topic={topic}>
        {error ? (
          <Empty>{error}</Empty>
        ) : !doc ? (
          <Arrival motion="focus" label="正在读取报告" />
        ) : !rows?.length || !report ? (
          <Empty>报告来源已不可用</Empty>
        ) : reportPage ? (
          <ReportPreview report={report} open={open} record={record} />
        ) : (
          <>
            <div className="reader-bar">
              <Tabs
                options={[tab, '报告正文']}
                value={body ? '报告正文' : tab}
                change={(s) => showBody(s === '报告正文')}
              />
              <ReportDownloads report={report} />
            </div>
            {notice && <p role="alert">{notice}</p>}
            {body ? (
              <ReportPreview archived report={report} open={open} />
            ) : (
              <div className="reader-sources">
                <small>生成于 {stamp(book.created, true)}</small>
                {rows.map((p, i) => (
                  <button key={sid(p)} onClick={() => open(sid(p))}>
                    <Portrait person={p} />
                    <span>
                      <b>{report.sample[i].label}</b>
                      {personName(p)}
                      <small>{sid(p)}</small>
                    </span>
                    {doc && <small>截至事件 #{doc.sample[i].through_sequence}</small>}
                    <time>{stamp(p.time, true)}</time>
                    <ChevronRight size={16} />
                  </button>
                ))}
              </div>
            )}
          </>
        )}
      </ReportFrame>
      {!reportPage && record}
    </>
  )
}
