import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Check, ChevronDown, Layers, Plus } from 'lucide-react'
import {
  BaseSheet,
  Empty,
  More,
  Pager,
  PortraitBadge,
  SearchBox,
  Tabs,
} from '@yonder/studio-ui/primitives'
import { useStudio } from '../state'
import { palettes, phases, type Person, type Phase } from '../model'
import { TopicEditor } from '../topics'

export { Empty, More, Pager, SearchBox, Tabs }

export function Sheet({
  title,
  children,
  size = '',
  eyebrow,
  onDismiss,
}: {
  title: string
  children: ReactNode
  size?: string
  eyebrow?: string
  onDismiss?: () => void
}) {
  const studio = useStudio()
  return (
    <BaseSheet title={title} size={size} eyebrow={eyebrow} onDismiss={onDismiss || studio.close}>
      {children}
    </BaseSheet>
  )
}

export function TopicMenu({ label }: { label?: string }) {
  const { data, topic, select, open } = useStudio()
  const ref = useRef<HTMLDivElement>(null)
  const [shown, show] = useState(false)
  useEffect(() => {
    if (!shown) return
    const away = (event: Event) => {
      if (!ref.current?.contains(event.target as Node)) show(false)
    }
    const escape = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        show(false)
        ref.current?.querySelector('button')?.focus()
      }
    }
    document.addEventListener('pointerdown', away)
    document.addEventListener('focusin', away)
    document.addEventListener('keydown', escape)
    return () => {
      document.removeEventListener('pointerdown', away)
      document.removeEventListener('focusin', away)
      document.removeEventListener('keydown', escape)
    }
  }, [shown])
  return (
    <div className="topics-menu" ref={ref}>
      <button
        className="current-topic"
        aria-label="切换访谈主题"
        aria-expanded={shown}
        onClick={() => show(!shown)}
      >
        <Layers size={17} />
        <span>{label || topic.title}</span>
        <ChevronDown size={15} />
      </button>
      {shown && (
        <div className="pop">
          <small>切换访谈主题</small>
          <div className="pop-list">
            {data.topics.map((t) => (
              <button
                key={t.id}
                onClick={() => {
                  select(t.id)
                  show(false)
                }}
                className={topic.id === t.id ? 'chosen' : ''}
              >
                <i className="dot" style={{ background: palettes[t.palette].main }} />
                <span>{t.title}</span>
                {t.id === topic.id && <Check size={16} />}
              </button>
            ))}
          </div>
          <button
            className="add-line"
            onClick={() => {
              show(false)
              open(<TopicEditor create />)
            }}
          >
            <Plus />
            新建访谈主题
          </button>
        </div>
      )}
    </div>
  )
}

export function PageHead({
  title,
  children,
  topic = true,
  sub,
}: {
  title: ReactNode
  children?: ReactNode
  topic?: boolean
  sub?: string
}) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="description">{sub}</p>}
      </div>
      <div className="tools">
        {topic && <TopicMenu />}
        {children}
      </div>
    </div>
  )
}

export function PhaseTag({ phase }: { phase: Phase }) {
  return (
    <span className={'phase p' + phases.indexOf(phase)}>
      <i className="dot" />
      {phase}
    </span>
  )
}

export function Portrait({ person }: { person?: Person }) {
  const { data } = useStudio()
  const name = person ? person.name : data.user.name
  const tone = person ? (parseInt(person.id.slice(-2), 36) || 0) % 6 : 'User'
  return <PortraitBadge label={name.trim().at(0) || person?.id.slice(-2) || ''} tone={tone} />
}
