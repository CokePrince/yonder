import { Arrival } from './Arrival'
import { Choice } from './ui/Choice'
import { useEffect, useMemo, useState } from 'react'
import { ChevronRight, Download, FileChartColumn, Layers, LockKeyhole } from 'lucide-react'
import { duration, personName, stamp, type Person } from './model'
import { Sheet, Empty, PageHead, SearchBox, PhaseTag, Portrait, Pager, Tabs } from './ui/common'
import { useStudio, download, workspaceScroll } from './state'
import { api, token, useAction } from './platform'
import { LiveReport } from './LiveReport'
import { ReportFrame } from './ReportView'
import { RecordComponent, componentPrompts } from './RecordComponent'
export const sid = (p: Person) => p.session || p.id
export const eligible = (p: Person) => !p.restricted && p.consent

export function RecordRow({
  person: p,
  detail = false,
  active,
  point,
}: {
  person: Person
  detail?: boolean
  active?: boolean
  point?: (on: boolean) => void
}) {
  const { open } = useStudio()
  return (
    <button
      className="record-row"
      disabled={p.restricted}
      data-focused={active}
      onPointerEnter={(e) => {
        if (e.pointerType === 'mouse') point?.(true)
      }}
      onPointerLeave={() => point?.(false)}
      onFocus={() => point?.(true)}
      onBlur={() => point?.(false)}
      onClick={() => open(<Record person={p} />)}
    >
      <div className="identity">
        <Portrait person={p} />
        <div>
          {personName(p)}
          {detail && <small>{p.id}</small>}
        </div>
      </div>
      <time>{stamp(p.time, detail)}</time>
      {detail ? (
        <span className="why">{p.org}</span>
      ) : p.duration ? (
        <span className="length">{duration(p.duration)}</span>
      ) : null}
      {p.restricted || p.statusText ? (
        <span className="phase">{p.restricted ? '访问受限' : p.statusText}</span>
      ) : (
        <PhaseTag phase={p.phase} />
      )}
      {p.restricted ? <LockKeyhole size={16} /> : <ChevronRight size={17} />}
    </button>
  )
}
export function Records({ param }: { param: string }) {
  const { data, topic, open, records, select, toast, openReport } = useStudio()
  const all = data.records || data.people.filter((p) => p.phase !== '未开始')
  const [scope, show] = useState(topic.id || all[0]?.topic || '')
  const [q, search] = useState('')
  const [phase, filter] = useState('')
  const [selected, pick] = useState<string[]>([])
  const [index, turn] = useState(0)
  const title = data.topics.find((t) => t.id === scope)?.title || scope
  const sessions = scope === topic.id ? records : all.filter((p) => p.topic === scope)
  useEffect(() => {
    if (!param) return
    const p = all.find((p) => sid(p) === param)
    if (p) {
      show(p.topic)
      if (p.restricted) toast('访问受限，当前账号无法查看这场访谈的详情')
      else open(<Record person={p} />)
    } else toast('未找到这场访谈，请核对编号或刷新记录')
    history.replaceState(null, '', '#records')
  }, [param])
  const available = sessions.filter(eligible)
  const items = sessions.filter(
    (p) =>
      (!phase || phase === (p.statusText || p.phase)) &&
      [p.id, p.name, p.session || ''].some((k) => k.toLowerCase().includes(q.trim().toLowerCase())),
  )
  const chosen = items.filter((p) => selected.includes(sid(p)))
  const page = Math.min(index, Math.max(0, Math.ceil(items.length / 10) - 1))
  return (
    <>
      <PageHead title="访谈记录" topic={false}>
        <button
          className="btn"
          disabled={!title}
          onClick={() => openReport(<Report available={available} chosen={chosen} title={title} />)}
        >
          <FileChartColumn />
          生成报告
        </button>
      </PageHead>
      <div className="filter-bar">
        <SearchBox
          value={q}
          onChange={(v) => {
            pick([])
            search(v)
            turn(0)
          }}
          placeholder="搜索编号、昵称或会话 ID"
        />
        <div className="tools">
          <Choice
            icon={<Layers size={16} />}
            aria-label="记录所属主题"
            value={scope}
            onValue={(value) => {
              show(value)
              if (data.topics.some((t) => t.id === value)) select(value)
              turn(0)
              pick([])
              filter('')
            }}
          >
            {data.topics.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
            {[...new Set(all.map((p) => p.topic))]
              .filter((id) => !data.topics.some((t) => t.id === id))
              .map((id) => (
                <option key={id} value={id}>
                  {id}（历史）
                </option>
              ))}
          </Choice>
          <Choice
            aria-label="记录状态"
            value={phase}
            onValue={(value) => {
              pick([])
              filter(value)
              turn(0)
            }}
          >
            <option value="">全部状态</option>
            {[...new Set(sessions.map((p) => p.statusText || p.phase))].map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Choice>
        </div>
      </div>
      <div className="batch">
        {!!chosen.length && (
          <label className="check">
            <input
              type="checkbox"
              checked={items.length === chosen.length}
              onChange={(e) => pick(e.target.checked ? items.map(sid) : [])}
            />
            全选
          </label>
        )}
        <span>{chosen.length ? '已选 ' + chosen.length + ' 场' : '共 ' + items.length + ' 场记录'}</span>
        {!!chosen.length && (
          <button className="quiet" onClick={() => pick([])}>
            清空
          </button>
        )}
      </div>
      <div className="records">
        {items.slice(page * 10, page * 10 + 10).map((p) => (
          <div key={sid(p)} className="record-select">
            <input
              type="checkbox"
              aria-label={'选取 ' + personName(p)}
              checked={selected.includes(sid(p))}
              onChange={(e) =>
                pick(e.target.checked ? [...selected, sid(p)] : selected.filter((id) => id !== sid(p)))
              }
            />
            <RecordRow person={p} detail />
          </div>
        ))}
        {!items.length && <Empty>没有匹配的访谈记录</Empty>}
      </div>
      <Pager
        total={items.length}
        limit={10}
        index={page}
        change={(n) => {
          turn(n)
          workspaceScroll().scrollTo(0, 0)
        }}
      />
    </>
  )
}
export function Report({
  available,
  chosen,
  title,
}: {
  available: Person[]
  chosen: Person[]
  title: string
}) {
  const { data, reportPage } = useStudio()
  const excluded = chosen.filter((p) => !eligible(p))
  const rows = chosen.length ? chosen.filter(eligible) : available
  const [source, view] = useState<{ id: string; event?: string }>()
  const origin = source && (data.records || data.people).find((p) => sid(p) === source.id && eligible(p))
  const record = source && origin && (
    <Record
      key={source.id + source.event}
      inline={!!reportPage}
      person={origin}
      event={source.event}
      back={() => view(undefined)}
    />
  )
  return (
    <>
      <ReportFrame title="生成报告" topic={title}>
        {!!excluded.length && (
          <div role="alert" className="notice">
            <b>
              以下 {excluded.length} 场无法分析{rows.length ? '，已从指定范围排除' : '，请返回重新选择'}
            </b>
            {excluded.map((p) => (
              <p key={sid(p)}>
                {personName(p)} · {p.reason || (p.restricted ? '访问受限' : '缺少分析授权')}
              </p>
            ))}
          </div>
        )}
        {(!chosen.length || !!rows.length) && (
          <LiveReport
            selected={chosen.filter(eligible).map(sid)}
            eligible={available.map(sid)}
            token={token()}
            topic={title}
            open={(id, event) => view({ id, event })}
            record={record}
          />
        )}
      </ReportFrame>
      {!reportPage && record}
    </>
  )
}

interface EventData {
  event_id: string
  sequence_no: number
  actor: string
  event_type: string
  display_text: string
  occurred_at: string
  payload: unknown
}
interface Log {
  dialogue: EventData[]
  events: EventData[]
  api_traces: unknown[]
}
export function Record({
  person: p,
  event,
  back,
  inline = false,
  returnLabel = '返回访谈报告',
}: {
  person: Person
  event?: string
  back?: () => void
  inline?: boolean
  returnLabel?: string
}) {
  const [log, load] = useState<Log>()
  const prompts = useMemo(() => componentPrompts(log?.events || []), [log])
  const { error, busy, run, setError } = useAction()
  const path = '/api/research/sessions/' + encodeURIComponent(sid(p)) + '/record'
  const [tab, change] = useState('对话')
  const [format, formatAs] = useState('json')
  useEffect(() => {
    let active = true
    void api<Log>(path)
      .then((value) => {
        if (active) load(value)
      })
      .catch((e) => {
        if (active) setError(e.message)
      })
    return () => {
      active = false
    }
  }, [path])
  useEffect(() => {
    if (!event || !log) return
    if (!log.dialogue?.some((e) => e.event_id === event)) change('组件与工具')
    const id = requestAnimationFrame(() => {
      const el = document.getElementById('source-' + event)
      const list = el?.closest('.timeline')
      if (inline && el && list)
        list.scrollTop =
          el.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight * 0.28
      else el?.scrollIntoView({ block: 'center' })
    })
    return () => cancelAnimationFrame(id)
  }, [event, log, inline])
  async function save() {
    const file = '访谈-' + sid(p) + '.' + format
    if (!log) return
    const r = await fetch(path + '?format=' + format, { headers: { Authorization: 'Bearer ' + token() } })
    if (!r.ok) throw Error('无法导出此记录')
    download(file, await r.blob())
  }
  const events =
    tab === '对话'
      ? log?.dialogue
      : log?.events?.filter(
          (e) =>
            /^(decision\.|interview\.decision|tool\.|component\.|card\.)/.test(e.event_type) ||
            e.event_id === event,
        )
  const content = (
    <>
      <div className="line record-tools">
        {back ? (
          <button className="quiet teal" onClick={back}>
            ← {returnLabel}
          </button>
        ) : (
          <small>{p.id}</small>
        )}
        <div className="tools">
          <Choice aria-label="导出格式" value={format} onValue={(value) => formatAs(value)}>
            <option value="json">完整 JSON</option>
            <option value="md">Markdown</option>
            <option value="pdf">PDF</option>
            <option value="docx">Word</option>
            <option value="html">离线 HTML</option>
          </Choice>
          <button className="quiet" onClick={() => void run(save)} disabled={busy || !log}>
            <Download />
            导出
          </button>
        </div>
      </div>
      <Tabs options={['对话', '组件与工具', 'API 调用', '原始记录']} value={tab} change={change} />
      {error && <p role="alert">{error}</p>}
      {!log && !error && <Arrival motion="echo" label="正在读取访谈记录" />}
      {log && (
        <div className="timeline">
          {tab === '原始记录' || tab === 'API 调用' ? (
            <pre>{JSON.stringify(tab === '原始记录' ? log : log.api_traces, null, 2)}</pre>
          ) : events?.length ? (
            events.map((e) => (
              <article
                id={'source-' + e.event_id}
                key={e.event_id}
                className={event === e.event_id ? 'notice' : ''}
              >
                <small>
                  #{e.sequence_no}　
                  {e.actor === 'participant' ? '受访者' : e.actor === 'assistant' ? '访谈助手' : e.actor} ·{' '}
                  {stamp(Date.parse(e.occurred_at))}
                </small>
                {tab === '对话' ? (
                  <p>{e.display_text}</p>
                ) : (
                  <>
                    <RecordComponent event={e} prompts={prompts} />
                    <details open={e.event_id === event && !/^(component\.|card\.)/.test(e.event_type)}>
                      <summary>{e.event_type}</summary>
                      <pre>{JSON.stringify(e.payload, null, 2)}</pre>
                    </details>
                  </>
                )}
              </article>
            ))
          ) : (
            <Empty>没有相关事件</Empty>
          )}
        </div>
      )}
    </>
  )
  if (inline)
    return (
      <div className="record-preview">
        <h3>{personName(p)}</h3>
        <small title={sid(p)}>{stamp(p.time, true)} · 访谈记录</small>
        {content}
      </div>
    )
  return (
    <Sheet
      title={personName(p)}
      onDismiss={back}
      size="wide"
      eyebrow={'访谈记录 · ' + (Number.isFinite(p.time) ? stamp(p.time, true) : p.id)}
    >
      {content}
    </Sheet>
  )
}
