import { api, type Usage, reportPeriod } from './platform'
import { Sheet } from './ui/common'
import { Arrival } from './Arrival'
import { Choice } from './ui/Choice'
// Adapted from 02_interview_platform/frontend/src/TopicRecords.tsx
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Check, Sparkles } from 'lucide-react'
import { remember } from './reportLibrary'
import { useStudio } from './state'
import { ReportPreview, type OpenSession } from './ReportView'
import type { ReportContent } from './reportDocument'

export type Report = ReportContent & {
  report_id: string
  created_at: string
  expires_at: string
}

type ServerProgress =
  | { phase: 'analysis'; sessions: number; completed: number; total: number; stage?: string }
  | { phase: 'rendering'; sessions: number }
type GenerationProgress = { phase: 'preparing' } | ServerProgress
type GenerationEvent =
  | ({ type: 'progress' } & ServerProgress)
  | { type: 'error'; message: string }
  | { type: 'report'; report: Report }

const progressMediaType = 'application/x-ndjson'
const reportSteps = [
  { phase: 'preparing', name: '读取访谈', title: '正在准备访谈资料', motion: 'echo' },
  { phase: 'analysis', name: '分析与撰写', title: '正在分析访谈并撰写报告', motion: 'link' },
  { phase: 'rendering', name: '整理报告', title: '正在整理报告和下载文件', motion: 'compose' },
] as const

async function readReport(
  response: Response,
  onProgress: (progress: ServerProgress) => void,
): Promise<Report> {
  if (!response.ok || !response.headers.get('Content-Type')?.includes(progressMediaType)) {
    const result = await response.json().catch(() => null)
    if (!response.ok || !result || result.error) {
      throw Error(
        result?.error || (typeof result?.detail === 'string' ? result.detail : '生成报告失败，请重试'),
      )
    }
    return result as Report
  }
  const reader = response.body?.pipeThrough(new TextDecoderStream()).getReader()
  if (!reader) throw Error('无法读取报告，请重试')
  let buffer = ''
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) throw Error('报告生成连接中断，请重试')
      buffer += value
      let newline = buffer.indexOf('\n')
      while (newline !== -1) {
        const line = buffer.slice(0, newline).trim()
        buffer = buffer.slice(newline + 1)
        if (line) {
          const event: GenerationEvent = JSON.parse(line)
          if (event.type === 'report') return event.report
          if (event.type === 'error') throw Error(event.message)
          if (event.type === 'progress') onProgress(event)
        }
        newline = buffer.indexOf('\n')
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

function ReportProgress({ progress }: { progress: GenerationProgress }) {
  const active = reportSteps.findIndex((step) => step.phase === progress.phase)
  const step = reportSteps[active]
  let detail = '读取所选范围内的对话和组件记录。'
  if (progress.phase === 'analysis') {
    detail = `已纳入 ${progress.sessions} 场访谈`
    if (progress.stage === 'reduce') {
      detail += ' · 正在深度思考、提炼洞察与规划图表'
    } else if (progress.total > 1) {
      detail += progress.completed === progress.total ? ' · 正在综合各批发现' : ' · 正在分批整理访谈'
    } else {
      detail += ' · 正在提炼发现并标注来源'
    }
  }
  if (progress.phase === 'rendering')
    detail = '正在核对来源、渲染业务图表与标注图版并生成 MD、PDF 和 Word。'

  return (
    <div className="topic-progress">
      <Arrival
        immediate
        motion={step.motion}
        label={step.title}
        unit="批"
        done={progress.phase === 'analysis' ? progress.completed : undefined}
        total={progress.phase === 'analysis' && progress.total > 1 ? progress.total : undefined}
      />
      <p role="status">{detail}</p>
      <p className="hint">您可以离开此页面，报告生成后会在此显示。</p>
      <ol className="topic-progress-steps" aria-label="报告生成阶段">
        {reportSteps.map((item, index) => (
          <li
            key={item.phase}
            aria-current={index === active ? 'step' : undefined}
            className={index < active ? 'complete' : index === active ? 'current' : undefined}
          >
            {index < active && <Check size={13} aria-hidden="true" />}
            {item.name}
          </li>
        ))}
      </ol>
    </div>
  )
}
export function LiveReport({
  topic,
  token,
  open,
  record,
  selected,
  eligible,
}: {
  topic: string
  token: string
  open: OpenSession
  record?: ReactNode
  selected: string[]
  eligible: string[]
}) {
  const [scope, setScope] = useState<'all' | 'selected'>(selected.length ? 'selected' : 'all')
  const { data } = useStudio()
  const [progress, setProgress] = useState<GenerationProgress | null>(null)
  const [error, setError] = useState('')
  const [report, setReport] = useState<Report | null>(null)
  const [checking, setChecking] = useState(true)
  const revision = useRef(0)
  const activeRequest = useRef<AbortController>(null)
  useEffect(() => () => activeRequest.current?.abort(), [token])
  useEffect(() => {
    const controller = new AbortController()
    let pollTimer: number | undefined
    setReport(null)
    setChecking(true)
    const fetchLatest = () => {
      const before = revision.current
      return fetch(`/api/admin/topic-analysis/latest?${new URLSearchParams({ topic })}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      })
        .then(async (response) => {
          if (response.status === 404) return
          if (!response.ok) throw Error('读取已保存的报告失败')
          const saved: Report = await response.json()
          if (!controller.signal.aborted && before === revision.current) setReport(saved)
        })
        .catch(() => {
          if (!controller.signal.aborted && before === revision.current && !activeRequest.current)
            setError('读取已保存的报告失败')
        })
    }

    const pollStatus = () => {
      void fetch(`/api/admin/topic-analysis/status?${new URLSearchParams({ topic })}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      })
        .then(async (res) => {
          if (!res.ok || controller.signal.aborted) return
          const st = await res.json()
          if (st.running) {
            setProgress(st.progress || { phase: 'preparing' })
            pollTimer = window.setTimeout(pollStatus, 1500)
          } else if (!activeRequest.current) {
            setProgress(null)
            if (st.error) setError(st.error)
            else if (st.status === 'done') void fetchLatest()
          }
        })
        .catch(() => {})
    }

    void fetchLatest().finally(() => {
      if (!controller.signal.aborted) setChecking(false)
    })
    pollStatus()
    return () => {
      controller.abort()
      if (pollTimer) window.clearTimeout(pollTimer)
    }
  }, [topic, token])
  useEffect(() => {
    if (!report) return
    remember(data.user.id, [report])
    const expire = () => {
      if (Date.parse(report.expires_at) <= Date.now()) setReport(null)
    }
    const timer = window.setInterval(expire, 60_000)
    expire()
    return () => window.clearInterval(timer)
  }, [report])

  const [usage, confirm] = useState<Usage>()
  const [asking, ask] = useState(false)
  const cancel = useCallback(() => confirm(undefined), [])
  const pending = progress !== null || asking
  async function askToGenerate() {
    if (pending) return
    ask(true)
    setError('')
    try {
      confirm(await api<Usage>('usage'))
    } catch {
      setError('无法读取剩余报告次数，请稍后重试。')
    } finally {
      ask(false)
    }
  }
  async function generate() {
    if (activeRequest.current || !usage || pending) return
    cancel()
    const controller = new AbortController()
    activeRequest.current = controller
    setProgress({ phase: 'preparing' })
    setError('')
    const statusPoll = window.setInterval(() => {
      void fetch(`/api/admin/topic-analysis/status?${new URLSearchParams({ topic })}`, {
        headers: { Authorization: `Bearer ${token}` },
        signal: controller.signal,
      })
        .then(async (res) => {
          if (!res.ok || controller.signal.aborted) return
          const st = await res.json()
          if (st.running && st.progress) setProgress(st.progress)
        })
        .catch(() => {})
    }, 2000)
    try {
      const response = await fetch('/api/admin/topic-analysis?inline_assets=false', {
        method: 'POST',
        headers: {
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
          Accept: progressMediaType,
        },
        body: JSON.stringify({ topic, session_ids: scope === 'selected' ? selected : null }),
        signal: controller.signal,
      })
      const result = await readReport(response, setProgress)
      if (!controller.signal.aborted) {
        revision.current++
        setReport(result)
        window.dispatchEvent(new Event('yonder-report-saved'))
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '生成报告失败')
    } finally {
      window.clearInterval(statusPoll)
      activeRequest.current = null
      if (!controller.signal.aborted) setProgress(null)
    }
  }

  return (
    <>
      {usage && (
        <Sheet title="确认生成报告？" onDismiss={cancel}>
          <div className="form">
            <p>
              将分析「{topic}」的 {scope === 'all' ? eligible.length : selected.length} 场访谈，成功生成后将
              {usage.reports.remaining ? '扣除 1 次报告额度' : '计入 1 次报告用量'}。
            </p>
            <p>
              {reportPeriod(usage)}剩余 {usage.reports.remaining} 次
              {usage.reports.remaining > 0 && `，生成后剩余 ${usage.reports.remaining - 1} 次`}。
            </p>
            <footer className="actions">
              <button className="btn light" onClick={cancel}>
                取消
              </button>
              <button className="btn" disabled={pending} onClick={generate}>
                确认生成
              </button>
            </footer>
          </div>
        </Sheet>
      )}
      <div className="topic-analysis-bar">
        <div>
          <div className="topic-controls">
            <label htmlFor="topic-report-scope">分析范围</label>
            <Choice
              id="topic-report-scope"
              value={scope}
              disabled={pending}
              onValue={(value) => setScope(value === 'all' ? 'all' : 'selected')}
            >
              <option value="all">全部可分析记录（{eligible.length} 场）</option>
              <option value="selected" disabled={!selected.length}>
                指定记录（已选 {selected.length} 场）
              </option>
            </Choice>
            <button
              className="topic-button topic-primary"
              onClick={askToGenerate}
              disabled={pending || (scope === 'all' ? !eligible.length : !selected.length)}
            >
              <Sparkles size={16} /> {asking ? '读取额度…' : pending ? '生成中…' : '生成报告'}
            </button>
          </div>
        </div>
        {error && (
          <p className="topic-error" role="alert">
            {error}
          </p>
        )}
      </div>
      {checking && !report && !progress && <Arrival motion="focus" label="正在读取已保存的报告" />}
      {progress && <ReportProgress progress={progress} />}
      {report && <ReportPreview key={report.report_id} report={report} open={open} record={record} />}
    </>
  )
}
