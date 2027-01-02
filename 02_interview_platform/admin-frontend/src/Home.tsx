import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import {
  ArrowUpRight,
  ChevronRight,
  ChevronLeft,
  GitFork,
  Plus,
  SlidersHorizontal,
  RefreshCw,
} from 'lucide-react'
import { useStudio, go } from './state'
import { palettes, phases } from './model'
import { TopicMenu, More, Empty, Pager, Sheet } from './ui/common'
import { TopicEditor } from './topics'
import { Invite } from './People'
import { RecordRow } from './Records'
import { useSavedStudy } from './useFindings'
import { useTalks } from './useTalks'
import { Reader } from './Reports'
import { FindingDetail } from './FindingDetail'
import { type Finding, fromTalks, rankFindings, through } from './findings'
import { EvidenceField, MarkIcon } from './EvidenceField'
import { assignMarks, fieldLimit, type Mark } from './ink/marks'
import { Arrival } from './Arrival'
import { catalog } from './catalog'
import { WidgetPanel, useSlots } from './Market'
import { Print } from './Art'

export function Home() {
  const { topic } = useStudio()
  return <Desk key={topic.id} />
}
function Desk() {
  const { ids } = useSlots()
  const { data, topic, select, people, records, open, close, openReport } = useStudio()
  const [hover, point] = useState<string>()
  const [page, turn] = useState(0)
  const [insightPage, turnInsight] = useState(0)
  const { talks, loading, failed, loaded, total, retry } = useTalks(topic.id)
  const { current: savedReport, checking: checkingReport, refresh: refreshReport } = useSavedStudy(topic.id)
  const study = useMemo(() => fromTalks(talks), [talks])
  const theme = palettes[topic.palette]
  const colors = useMemo(
    () => [
      theme.extra[1],
      '#94607a',
      '#407790',
      '#a55742',
      theme.accent,
      theme.main,
      theme.ink,
      theme.extra[0],
    ],
    [theme],
  )
  const { items } = study
  const book = useRef({ colors, marks: new Map<string, Mark>() })
  const marks = useMemo(
    () => assignMarks(book.current.colors === colors ? book.current.marks : new Map(), items, colors),
    [colors, items],
  )
  useLayoutEffect(() => {
    book.current = { colors, marks }
  }, [colors, marks])
  const ordered = useMemo(() => [...study.sample].sort((a, b) => a.time - b.time), [study.sample])
  const [cursor, change] = useState<{ source: typeof items; position: number }>()
  const cutoff = cursor?.source === items ? cursor.position : undefined
  const seek = (position?: number) => {
    turn(0)
    change(position === undefined ? undefined : { source: items, position })
  }
  const viewed = useMemo(
    () => (cutoff === undefined ? study : through(study, ordered, cutoff)),
    [study, ordered, cutoff],
  )
  const ranked = useMemo(() => rankFindings(viewed), [viewed])
  const current = Math.min(page, Math.max(0, Math.ceil(ranked.length / fieldLimit) - 1))
  const rows = ranked.slice(current * fieldLimit, (current + 1) * fieldLimit)

  const reportStudy = savedReport?.study
  const insightItems = useMemo(() => (reportStudy ? rankFindings(reportStudy) : []), [reportStudy])
  const insightMarks = useMemo(() => assignMarks(new Map(), insightItems, colors), [insightItems, colors])
  const insightIndex = Math.min(insightPage, Math.max(0, Math.ceil(insightItems.length / fieldLimit) - 1))
  const insightRows = insightItems.slice(insightIndex * fieldLimit, (insightIndex + 1) * fieldLimit)

  const findingsRef = useRef<HTMLElement>(null)
  const insightsRef = useRef<HTMLElement>(null)
  const latestRef = useRef<HTMLElement>(null)
  const [solo, setSolo] = useState<'findings' | 'insights' | 'latest'>('findings')

  useLayoutEffect(() => {
    const mobile = window.matchMedia('(max-width: 720px)')
    const findings = findingsRef.current!
    const latest = latestRef.current!
    const insights = insightsRef.current!
    // Equal widths keep wrapping stable when the tallest section moves to its own column.
    function arrange() {
      if (mobile.matches) return setSolo('findings')
      const heights = {
        findings: findings.offsetHeight,
        latest: latest.offsetHeight,
        insights: insights.offsetHeight,
      }
      const keys = ['findings', 'latest', 'insights'] as const
      setSolo(keys.reduce((a, b) => (heights[b] > heights[a] ? b : a)))
    }
    arrange()
    const observer = new ResizeObserver(arrange)
    observer.observe(findings)
    observer.observe(latest)
    observer.observe(insights)
    mobile.addEventListener('change', arrange)
    return () => {
      observer.disconnect()
      mobile.removeEventListener('change', arrange)
    }
  }, [])

  const index = data.topics.indexOf(topic)
  function switchBy(by: number) {
    select(data.topics[(index + by + data.topics.length) % data.topics.length].id)
  }
  function details(item: Finding) {
    if (!item.sessions.length) return
    point(undefined)
    open(<FindingDetail item={item} study={viewed} />)
  }
  function readReport() {
    if (checkingReport) return
    if (savedReport?.error) return refreshReport()
    if (savedReport?.book) return openReport(<Reader book={savedReport.book} topic={topic.title} />)
    open(
      <Sheet title="暂无报告">
        <div className="form">
          <p>「{topic.title}」还没有报告，是否前往访谈记录生成报告？</p>
          <footer className="actions">
            <button className="btn light" onClick={close}>
              取消
            </button>
            <button className="btn" onClick={() => go('records')}>
              前往访谈记录
            </button>
          </footer>
        </div>
      </Sheet>,
    )
  }

  const label = '正在汇集访谈'
  const wait = <Arrival immediate motion="gather" label={label} done={loaded} total={total} />

  const sections = {
    findings: (
      <section className="findings" ref={findingsRef}>
        <div className="section-title">
          <h2>
            证据汇总
            {cutoff !== undefined && <small>回看 · 前 {cutoff} 场</small>}
          </h2>
          <More onClick={() => go('evidence')}>证据管理</More>
        </div>
        <p className="hint">按已有话题和相近表述归组。</p>
        {!loading && !!failed && (
          <p className="warning" role="alert">
            {failed} 场读取失败，当前仅显示已读取材料。
            <button className="quiet teal" onClick={retry}>
              <RefreshCw />
              重试
            </button>
          </p>
        )}
        {loading && !items.length ? (
          <div className="reading-sheets" aria-hidden>
            {[0, 1, 2].map((i) => (
              <i key={i} />
            ))}
          </div>
        ) : items.length ? (
          <>
            {rows.map((f) => (
              <button
                key={f.key}
                disabled={!f.sessions.length}
                className="finding"
                data-lit={hover === f.key}
                onPointerEnter={(e) => e.pointerType !== 'touch' && point(f.key)}
                onPointerLeave={() => point(undefined)}
                onFocus={(e) => e.currentTarget.matches(':focus-visible') && point(f.key)}
                onBlur={() => point(undefined)}
                onClick={() => details(f)}
              >
                <FindingSummary item={f} mark={marks.get(f.key)!} />
              </button>
            ))}
            {ranked.length > fieldLimit && (
              <Pager
                total={ranked.length}
                unit="组"
                index={current}
                change={(i) => {
                  turn(i)
                  point(undefined)
                }}
                limit={fieldLimit}
              />
            )}
          </>
        ) : (
          <p className="hint">暂无可汇总的访谈证据。</p>
        )}
      </section>
    ),
    latest: (
      <section className="latest" ref={latestRef}>
        <div className="section-title">
          <h2>最近访谈</h2>
          <More onClick={() => go('records')}>查看全部</More>
        </div>
        {records.slice(0, 4).map((p) => (
          <RecordRow key={p.session || p.id} person={p} />
        ))}
        {!records.length && <Empty>还没有访谈记录</Empty>}
      </section>
    ),
    insights: (
      <section className="insights" ref={insightsRef}>
        <div className="section-title">
          <h2>报告洞察</h2>
          {topic.id && (
            <More onClick={readReport}>
              {checkingReport ? '读取中…' : savedReport?.error ? '重试' : '查看报告'}
            </More>
          )}
        </div>
        <p className="hint">以下洞察来自于已生成的最新报告。</p>
        {reportStudy &&
          insightRows.map((item) => (
            <button
              className="finding insight"
              key={item.key}
              onClick={() => open(<FindingDetail item={item} study={reportStudy} />)}
            >
              <FindingSummary item={item} mark={insightMarks.get(item.key)!} report />
            </button>
          ))}
        {insightItems.length > fieldLimit && (
          <Pager
            index={insightIndex}
            limit={fieldLimit}
            change={turnInsight}
            total={insightItems.length}
            unit="条"
          />
        )}
        {!checkingReport && !insightItems.length && (
          <Empty>{savedReport?.error ? '报告暂时无法读取' : '暂无报告洞察'}</Empty>
        )}
      </section>
    ),
  }

  const sideOrder: ('findings' | 'insights' | 'latest')[] =
    solo === 'findings'
      ? ['latest', 'insights']
      : solo === 'insights'
        ? ['findings', 'latest']
        : ['findings', 'insights']
  return (
    <>
      <section className="hero">
        <div className="intro">
          {topic.id && (
            <div className="eyebrow">
              <TopicMenu label="切换主题" />
              <span className={'active-note ' + (topic.active ? '' : 'paused')}>
                <i className="dot" />
                {topic.active ? '进行中' : '已暂停'}
              </span>
              {data.topics.length > 1 && (
                <div className="step-topic">
                  <button aria-label="上一个主题" onClick={() => switchBy(-1)}>
                    <ChevronLeft />
                  </button>
                  <button aria-label="下一个主题" onClick={() => switchBy(1)}>
                    <ChevronRight />
                  </button>
                </div>
              )}
            </div>
          )}
          <div className="headline">
            <h1 className={topic.title.length > 8 ? 'long' : ''}>{topic.id ? topic.title : '工作台'}</h1>
            <p>{topic.id ? topic.description || '当前主题还没有研究说明。' : '新建主题后即可邀请受访者。'}</p>
          </div>
          <div className="metrics" aria-label="访谈进度">
            {phases.map((phase, i) => {
              const count = people.filter((p) => p.phase === phase).length
              return (
                <button
                  key={phase}
                  style={{ '--tone': [theme.main, theme.accent, theme.ink][i] } as CSSProperties}
                  onClick={() => go('people', String(i))}
                  aria-label={'查看' + phase + '的 ' + count + ' 位受访者'}
                >
                  <strong>{count}</strong>
                  <span>
                    <i className="dot" />
                    {phase}
                  </span>
                </button>
              )
            })}
          </div>
          <div className="calls">
            {!topic.id ? (
              <button className="btn" onClick={() => open(<TopicEditor create />)}>
                <Plus />
                新建主题
              </button>
            ) : (
              <>
                <button className="btn" onClick={() => open(topic.active ? <Invite /> : <TopicEditor />)}>
                  {topic.active ? (
                    <>
                      <Plus />
                      邀请受访者
                    </>
                  ) : (
                    '启用主题'
                  )}
                </button>
                <button className="quiet" onClick={() => open(<TopicEditor />)}>
                  <SlidersHorizontal />
                  主题设置
                </button>
              </>
            )}
          </div>
        </div>
        <div className="hero-picture" aria-busy={loading}>
          {items.length ? (
            <EvidenceField
              key={study.source}
              items={items}
              ranked={ranked}
              sample={ordered}
              index={cutoff}
              seek={seek}
              marks={marks}
              hover={hover}
              point={point}
              show={details}
              busy={loading}
              report={false}
            />
          ) : loading ? (
            wait
          ) : (
            <div className="no-study">
              <GitFork />
              <h3>{records.length ? '等待更多关联材料' : '从第一场访谈开始'}</h3>
              <p>
                {records.length
                  ? '有多场访谈提到同一话题时，将在这里汇集。'
                  : '邀请受访者，或先试试访谈中会出现的组件。'}
              </p>
              <button className="quiet teal" onClick={() => go(records.length ? 'evidence' : 'market')}>
                {records.length ? '查看已有证据' : '试用访谈组件'}
                <ArrowUpRight />
              </button>
            </div>
          )}
          {loading && !!items.length && <Arrival immediate small motion="gather" label={label} done={loaded} total={total} />}
        </div>
      </section>
      <div className="home-lower" data-solo={solo}>
        {[solo, ...sideOrder].map((key) => (
          <div key={key} className="desk-slot">
            {sections[key]}
          </div>
        ))}
      </div>
      <section className="toolbox desk-catalog">
        <div className="section-title">
          <h2>已挂载组件</h2>
          <More onClick={() => go('market')}>组件市场</More>
        </div>
        <div className="mini-grid">
          {ids.map((id) => {
            const item = catalog.find((entry) => entry.id === id)
            if (!item) return <span key={id}>{id}</span>
            return (
              <button key={id} onClick={() => open(<WidgetPanel item={item} />)}>
                <Print item={item} />
                <span>
                  {item.name}
                  <ArrowUpRight size={15} />
                </span>
              </button>
            )
          })}
        </div>
        <button className="all-widgets" onClick={() => go('market')}>
          浏览全部组件
          <ChevronRight size={15} />
        </button>
      </section>
    </>
  )
}

function FindingSummary({ item: f, mark, report = false }: { item: Finding; mark: Mark; report?: boolean }) {
  const subtitle = report ? f.label : f.note
  return (
    <>
      <MarkIcon mark={mark} />
      <span>
        <b>{f.title}</b>
        {subtitle && <small>{subtitle}</small>}
      </span>
      <small className="finding-count">
        {f.sessions.length} 场
        {!report && (
          <em>{f.evidence.length ? '确定 ' + f.confirmed + '/' + f.evidence.length + ' 条' : '尚未提及'}</em>
        )}
      </small>
      <ChevronRight />
    </>
  )
}
