import { Check } from 'lucide-react'
import { catalog } from './catalog'

type Fields = Record<string, unknown>
type Event = { event_type: string; payload: unknown }
const fields = (v: unknown): Fields => (v && typeof v === 'object' ? (v as Fields) : {})
const text = (v: unknown) => (typeof v === 'string' ? v : '')
const items = (v: unknown) => (Array.isArray(v) ? v.map(text).filter(Boolean) : [])
const labels: Record<string, string> = {
  submitted: '已提交',
  skipped: '已跳过',
  rendered: '已展示',
  shown: '已展示',
}

export function componentPrompts(events: Event[]) {
  const prompts = new Map<string, string>()
  for (const e of events) {
    if (e.event_type !== 'component.dispatched') continue
    const payload = fields(e.payload)
    const config = fields(payload.config)
    const id = text(payload.component_instance_id)
    if (id) prompts.set(id, text(config.prompt) || text(config.title))
  }
  return prompts
}

function Answer({ id, data }: { id: string; data: Fields }) {
  switch (id) {
    case 'C02':
      return (
        <>
          <b>{text(data.title)}</b>
          <p>{text(data.text)}</p>
        </>
      )
    case 'C05':
      return <p>{[text(data.choice), text(data.other_text)].filter(Boolean).join(' · ')}</p>
    case 'C07m': {
      const confirmed = data.confirmed ?? data.confirm
      const title =
        text(data.type_title) || text(data.model_title) || text(data.machine_type) || text(data.model_id)
      if (confirmed === false) return <p>机型不在选项中或不确定</p>
      return (
        <p>
          {title || '参考机型'} · {confirmed === true ? '已确认' : '未记录确认结果'}
        </p>
      )
    }
    case 'C08':
      return (
        <ol>
          {items(data.items).map((value, i) => (
            <li key={i}>{value}</li>
          ))}
        </ol>
      )
    case 'C09': {
      const side = data.selected_side
      return (
        <>
          <div className="record-comparison">
            {['left', 'right'].map((key) => (
              <span key={key} data-picked={side === key}>
                {side === key && <Check size={15} aria-label="已选" />}
                {text(data[key])}
              </span>
            ))}
          </div>
          {side !== 'left' && side !== 'right' && <small>未选择偏好</small>}
          {text(data.explanation) && <p>{text(data.explanation)}</p>}
        </>
      )
    }
    case 'C10':
      return (
        <>
          {Array.isArray(data.groups) &&
            data.groups.map((raw, i) => {
              const g = fields(raw)
              return (
                <p key={i}>
                  <b>{text(g.name)}</b>　{items(g.items).join('、')}
                </p>
              )
            })}
          {items(data.ungrouped).length > 0 && <p>未归类　{items(data.ungrouped).join('、')}</p>}
        </>
      )
    case 'C11':
      return typeof data.start_seconds === 'number' && typeof data.end_seconds === 'number' ? (
        <p>
          选取片段 · {data.start_seconds}–{data.end_seconds} 秒
        </p>
      ) : null
    case 'C12':
      return <p>{text(data.summary)}</p>
    case 'C04':
    case 'C07a':
    case 'C07b':
      if (Array.isArray(data.strokes)) return <p>已标注 {data.strokes.length} 条轨迹</p>
      if (id === 'C07b') return <p>{data.unknown ? '方向不确定' : text(data.reference)}</p>
      return <p>{data.shape === 'box' ? '框选区域' : data.shape === 'point' ? '标记位置' : ''}</p>
    default:
      return <p>{text(data.text) || text(data.choice)}</p>
  }
}

export function RecordComponent({ event, prompts }: { event: Event; prompts: Map<string, string> }) {
  const payload = fields(event.payload)
  if (event.event_type === 'card.selected')
    return <p>选择话题 · {text(payload.choice) || text(payload.text)}</p>
  if (!event.event_type.startsWith('component.')) return null
  const id = text(payload.component_id)
  const name = catalog.find((c) => c.id === id)?.name
  const status = event.event_type === 'component.dispatched' ? '已发送' : text(payload.status)
  if (!id || !status) return null
  const prompt = prompts.get(text(payload.component_instance_id))
  return (
    <div className="record-component">
      <strong>
        {name || '访谈组件'} · {labels[status] || status}
      </strong>
      {prompt && (status === 'submitted' || status === '已发送') && <small>{prompt}</small>}
      {status === 'submitted' &&
        (payload.data ? <Answer id={id} data={fields(payload.data)} /> : <p>{text(payload.text)}</p>)}
    </div>
  )
}
