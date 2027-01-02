import { useEffect, useRef, useState, type ReactNode } from 'react'
import { ArrowLeft, ArrowUpRight, AudioLines, Download, Video, ZoomIn, X } from 'lucide-react'
import { catalog } from './catalog'
import { sessionKey } from './claims'
import { personName, stamp } from './model'
import { token, useAction } from './platform'
import { type ReportContent, type ReportFormat, type Reference } from './reportDocument'
import { download, useStudio, pages } from './state'
import { Sheet } from './ui/common'
import './reportView.css'

export type OpenSession = (id: string, event?: string) => void

export function ReportFrame({
  title,
  topic,
  children,
}: {
  title: string
  topic: string
  children: ReactNode
}) {
  const { reportPage, closeReport } = useStudio()
  if (!reportPage)
    return (
      <Sheet title={title} size="wide report-reader" eyebrow={topic}>
        {children}
      </Sheet>
    )
  return (
    <>
      <div className="report-path">
        <button className="quiet teal" onClick={closeReport}>
          <ArrowLeft size={16} />
          返回{reportPage === 'reports' ? '书架' : pages[reportPage]}
        </button>
        <span>{topic}</span>
      </div>
      {children}
    </>
  )
}
const formats: [ReportFormat, string][] = [
  ['pdf', 'PDF'],
  ['docx', 'Word'],
  ['md', 'Markdown'],
]

function useParticipants() {
  const { data } = useStudio()
  return new Map(
    (data.records || data.people).filter((p) => p.consent && !p.restricted).map((p) => [sessionKey(p), p]),
  )
}

async function asset(path: string, signal?: AbortSignal) {
  const url = new URL(path, location.href)
  if (url.origin !== location.origin || !url.pathname.startsWith('/api/admin/topic-analysis/reports/'))
    throw Error('报告资源地址无效')
  const response = await fetch(url, {
    headers: { Authorization: 'Bearer ' + token() },
    signal,
    redirect: 'error',
    cache: 'no-store',
  })
  if (!response.ok || response.headers.get('content-type')?.includes('text/html'))
    throw Error('文件已过期或来源已不可用')
  return response.blob()
}

export function ReportDownloads({ report }: { report: ReportContent }) {
  const { busy, error, run } = useAction()
  async function save(format: ReportFormat) {
    const path = report.downloads?.[format]
    if (!path) throw Error('当前报告没有此格式的文件')
    const blob = await asset(path)
    download(report.title.replace(/[\\/:*?"<>|]/g, '_').slice(0, 110) + '.' + format, blob)
  }
  return (
    <div className="report-downloads" role="group" aria-label="下载报告" aria-busy={busy}>
      <Download size={16} aria-hidden />
      {formats.map(([id, label]) => {
        const missing = !report.downloads?.[id]
        return (
          <button
            key={id}
            title={missing ? '暂无此格式' : '下载 ' + label}
            disabled={busy || missing}
            onClick={() => void run(() => save(id))}
          >
            {label}
          </button>
        )
      })}
      {error && <small role="alert">{error}</small>}
    </div>
  )
}

function useAsset(path?: string) {
  const [result, update] = useState<{ path: string; src?: string }>()
  useEffect(() => {
    if (!path) return
    const ctl = new AbortController()
    let src: string | undefined
    void asset(path, ctl.signal)
      .then((blob) => {
        if (ctl.signal.aborted) return
        src = URL.createObjectURL(blob)
        update({ path, src })
      })
      .catch(() => {
        if (!ctl.signal.aborted) update({ path })
      })
    return () => {
      ctl.abort()
      if (src) URL.revokeObjectURL(src)
    }
  }, [path])
  return result?.path === path ? result : undefined
}

function Illustration({ figure }: { figure: ReportContent['figures'][number] }) {
  const result = useAsset(figure.asset_url)
  const popup = useRef<HTMLDialogElement>(null)
  if (!result?.src)
    return (
      <small role="status">
        {result ? '图版暂不可用' : '正在读取图版…'} {figure.alt}
      </small>
    )
  return (
    <>
      <button
        type="button"
        className="report-enlarge"
        aria-label={'放大查看 ' + figure.alt}
        onClick={() => popup.current?.showModal()}
      >
        <img alt={figure.alt} src={result.src} />
        <ZoomIn size={17} />
      </button>
      <dialog
        className="report-fullsize"
        ref={popup}
        aria-label={figure.alt}
        onClick={(e) => {
          if (e.target === popup.current) popup.current.close()
        }}
      >
        <button className="circle" aria-label="关闭大图" onClick={() => popup.current?.close()}>
          <X />
        </button>
        <div>
          <img alt={figure.alt} src={result.src} />
        </div>
        <p>{figure.caption}</p>
      </dialog>
    </>
  )
}

function ReportTable({ table }: { table: NonNullable<ReportContent['tables']>[number] }) {
  return (
    <div className="report-table" tabIndex={0} role="region" aria-label={table.title || '报告表格'}>
      <table>
        {table.title && <caption>{table.title}</caption>}
        <thead>
          <tr>
            {table.headers.map((h, j) => (
              <th key={j} scope="col">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, i) => (
            <tr key={i}>
              {table.headers.map((_, j) => (
                <td key={j}>{row[j] ?? ''}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function MediaClip({ media }: { media: NonNullable<Reference['media']> }) {
  const [show, setShow] = useState(false)
  const result = useAsset(show ? media.url : undefined)
  const video = media.mime.startsWith('video/')
  const Icon = video ? Video : AudioLines
  const Player = video ? 'video' : 'audio'
  return (
    <div className="report-clip">
      <button className="quiet teal" onClick={() => setShow(!show)} aria-expanded={show}>
        <Icon size={15} />
        {show ? '收起' : '查看'}片段 · {media.start_seconds}–{media.end_seconds} 秒
      </button>
      {show &&
        (result?.src ? (
          <Player
            controls
            preload="metadata"
            src={result.src + '#t=' + media.start_seconds + ',' + media.end_seconds}
            onTimeUpdate={(e) => {
              if (e.currentTarget.currentTime >= media.end_seconds) e.currentTarget.pause()
            }}
          />
        ) : (
          <small role="status">{result ? '媒体片段暂不可用' : '正在读取片段…'}</small>
        ))}
    </div>
  )
}

function CoverageChart({ report }: { report: ReportContent }) {
  const charts = report.structured_data?.filter(
    (c) => c.type === 'bar_chart' && c.data?.total > 0 && c.data.values?.length,
  )
  if (!charts?.length) return null
  return (
    <section className="report-coverage">
      <h4>样本覆盖</h4>
      {charts.map(({ data }, i) => (
        <div key={i} className="coverage-plot">
          {data.values.map((item) => (
            <div key={item.key}>
              <span>
                {catalog.find((c) => c.id === item.key)?.name ||
                  item.label.replace(/^C\d{1,2}[abm]?\s*[·-]?\s*/i, '') ||
                  '访谈组件'}
              </span>
              <div aria-hidden>
                <i style={{ width: Math.min(100, (100 * item.count) / data.total) + '%' }} />
              </div>
              <span>
                <b>{item.count}</b> / {data.total} 场
              </span>
            </div>
          ))}
        </div>
      ))}
      <small>同一场访谈在每一项中只计一次。</small>
    </section>
  )
}

export function ReportPreview({
  report,
  open,
  archived = false,
  record,
}: {
  report: ReportContent
  open: OpenSession
  archived?: boolean
  record?: ReactNode
}) {
  const { reportPage } = useStudio()
  const view = useRef<HTMLDivElement>(null)
  const [chapter, markChapter] = useState(-1)
  const people = useParticipants()
  const sample = new Map(report.sample.map((s) => [s.session_id, s]))
  useEffect(() => {
    if (!archived && !reportPage) view.current?.scrollIntoView({ block: 'start' })
  }, [report, archived, reportPage])
  useEffect(() => {
    if (!reportPage || report.sections.length < 2) return
    const sections = Array.from(view.current!.querySelectorAll<HTMLElement>('.report-section'))
    const track = () => {
      const active = sections.findIndex((s) => {
        const rect = s.getBoundingClientRect()
        return rect.top <= window.innerHeight * 0.28 && rect.bottom >= window.innerHeight * 0.28
      })
      markChapter(active)
    }
    const observer = new ResizeObserver(track)
    observer.observe(view.current!)
    document.addEventListener('scroll', track, { capture: true, passive: true })
    return () => {
      observer.disconnect()
      document.removeEventListener('scroll', track, true)
    }
  }, [reportPage, report.sections.length])
  function sources(keys: string[]) {
    if (!keys.length) return null
    return (
      <div className="sources">
        {Array.from(new Set(keys), (key) => {
          const ref = report.references[key]
          const row = ref && sample.get(ref.session_id)
          const who = row && people.get(row.session_id)
          if (!who || !row || !ref.event_id || ref.sequence_no > row.through_sequence)
            return (
              <small key={key} title="来源不可用">
                {key}
              </small>
            )
          const widget = catalog.find((c) => c.id === ref.kind)
          return (
            <div key={key}>
              <button
                className="topic-citation"
                title={personName(who) + ' · 事件 #' + ref.sequence_no}
                onClick={() => open(ref.session_id, ref.event_id)}
              >
                {key}
                {widget && ' · ' + widget.name}
                {ref.kind?.startsWith('assistant.') && ' · 助手提问'}
                <ArrowUpRight size={12} />
              </button>
              {ref.media?.url && <MediaClip media={ref.media} />}
            </div>
          )
        })}
      </div>
    )
  }
  // Old reports have no chapter indices. Put any unassigned items in one appendix.
  function exhibits(index?: number) {
    const matches = ({ section_index: n }: { section_index?: number }) =>
      index === undefined
        ? n === undefined || !Number.isInteger(n) || n < 0 || n >= report.sections.length
        : index === n
    const tables = report.tables?.filter(matches)
    const figures = report.figures.filter(matches)
    if (!tables?.length && !figures.length) return null
    return (
      <div className="report-figures">
        {index === undefined && <h4>图表与原始标注</h4>}
        {tables?.map((table, i) => (
          <ReportTable table={table} key={i} />
        ))}
        {figures.map((figure) => (
          <figure key={figure.asset_url} className={figure.source ? 'reference-plate' : ''}>
            <Illustration figure={figure} />
            <figcaption>
              {figure.caption}
              {figure.source && sources([figure.source])}
            </figcaption>
          </figure>
        ))}
      </div>
    )
  }
  const toc = report.sections.length > 1 && (
    <nav className="report-index" aria-label="报告目录">
      {report.sections.map((section, i) => (
        <button
          key={i}
          aria-current={chapter === i ? 'location' : undefined}
          onClick={() => {
            const target = view.current?.querySelectorAll<HTMLElement>('.report-section')[i]
            target?.focus({ preventScroll: true })
            target?.scrollIntoView({ block: 'start' })
          }}
        >
          <b>{String(i + 1).padStart(2, '0')}</b>
          <span>{section.title}</span>
        </button>
      ))}
    </nav>
  )
  return (
    <div className="report topic-report" ref={view}>
      <header className="report-intro">
        <div>
          {reportPage ? <h1>{report.title}</h1> : !archived && <h3>{report.title}</h3>}
          <small>{report.subtitle}</small>
        </div>
        {!archived && <ReportDownloads report={report} />}
      </header>
      <div className="report-layout">
        <div className="report-content">
          {report.executive_summary && (
            <section className="report-summary">
              <h4>执行摘要</h4>
              {report.executive_summary
                .split('\n')
                .filter(Boolean)
                .map((line, i) => (
                  <p key={i}>{line}</p>
                ))}
            </section>
          )}
          <div className="report-scope">
            {report.description.map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
          {!reportPage && toc}
          <CoverageChart report={report} />
          {report.sections.map((section, i) => (
            <section key={i} className="report-section" tabIndex={-1}>
              <h4>
                <span aria-hidden>{String(i + 1).padStart(2, '0')}</span>
                <span>{section.title}</span>
              </h4>
              {section.findings.map((finding, j) => (
                <article key={j}>
                  <p>{finding.text}</p>
                  {sources(finding.sources)}
                </article>
              ))}
              {exhibits(i)}
            </section>
          ))}
          {!!report.recommendations?.length && (
            <section className="report-actions">
              <h4>行动优先级建议</h4>
              {report.recommendations.map((rec, i) => (
                <article key={i}>
                  <strong>
                    {rec.priority && <span data-priority={rec.priority}>{rec.priority}</span>}
                    {rec.title}
                  </strong>
                  <p>{rec.action || rec.detail}</p>
                  {rec.sources?.length ? sources(rec.sources) : rec.evidence && <small>{rec.evidence}</small>}
                </article>
              ))}
            </section>
          )}
          {exhibits()}
          {!!report.limitations.length && (
            <section className="report-limits">
              <h4>局限与核验</h4>
              {report.limitations.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
            </section>
          )}
          {!reportPage && !archived && (
            <details className="report-sample">
              <summary>关联访谈 · {report.sample.length} 场</summary>
              {report.sample.map((s) => {
                const p = people.get(s.session_id)
                return (
                  <button disabled={!p} key={s.session_id} onClick={() => open(s.session_id)}>
                    <b>{s.label}</b> {p ? personName(p) : '来源不可用'}{' '}
                    <small>截至事件 #{s.through_sequence}</small>
                    <ArrowUpRight size={14} />
                  </button>
                )
              })}
            </details>
          )}
        </div>
        {reportPage && (
          <aside className="report-side" aria-label="报告来源">
            {record}
            <div hidden={!!record} className="report-links">
              {toc}
              <h3>关联记录 · {report.sample.length} 场</h3>
              <div className="report-people">
                {report.sample.map((s) => {
                  const p = people.get(s.session_id)
                  return (
                    <button
                      key={s.session_id}
                      disabled={!p}
                      title={s.session_id}
                      onClick={() => open(s.session_id)}
                    >
                      <b>{s.label}</b>
                      <span>
                        {p ? personName(p) : '来源不可用'}
                        <small>
                          {p && stamp(p.time)} · 截至 #{s.through_sequence}
                        </small>
                      </span>
                      <ArrowUpRight size={15} />
                    </button>
                  )
                })}
              </div>
            </div>
          </aside>
        )}
      </div>
    </div>
  )
}
