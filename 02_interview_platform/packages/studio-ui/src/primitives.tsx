import { useEffect, useId, useRef, type ReactNode } from 'react'
import { ArrowRight, ChevronLeft, ChevronRight, Search, X } from 'lucide-react'

export function BaseSheet({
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
  onDismiss: () => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const id = useId()

  useEffect(() => {
    const el = dialog.current
    if (!el) return
    const source = document.activeElement as HTMLElement | null
    if (!el.open) el.showModal()
    const scrollEl = el.querySelector('.sheet-scroll')
    if (scrollEl) scrollEl.scrollTop = 0

    let pressedOutside = false
    const isOutside = (e: PointerEvent) => {
      const r = el.getBoundingClientRect()
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom
    }
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e)
    }
    const onUp = (e: PointerEvent) => {
      if (!('closedBy' in HTMLDialogElement.prototype) && pressedOutside && isOutside(e)) {
        onDismiss()
      }
      pressedOutside = false
    }
    el.addEventListener('pointerdown', onDown)
    el.addEventListener('pointerup', onUp)
    return () => {
      el.removeEventListener('pointerdown', onDown)
      el.removeEventListener('pointerup', onUp)
      if (el.open) el.close()
      source?.focus({ preventScroll: true })
    }
  }, [onDismiss])

  return (
    <dialog
      ref={dialog}
      className={'sheet ' + size}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault()
        onDismiss()
      }}
      onClose={() => onDismiss()}
      {...({ closedby: 'any' } as Record<string, string>)}
    >
      <div className="sheet-body">
        <header className="sheet-top">
          <div>
            {eyebrow && <small className="kicker">{eyebrow}</small>}
            <h2 id={id}>{title}</h2>
          </div>
          <button type="button" className="circle" onClick={onDismiss} aria-label="关闭">
            <X />
          </button>
        </header>
        <div className="sheet-scroll">{children}</div>
      </div>
    </dialog>
  )
}

export function SearchBox({
  value,
  onChange,
  placeholder,
}: {
  value: string
  onChange: (v: string) => void
  placeholder: string
}) {
  return (
    <search className="searchbox">
      <Search />
      <input
        type="search"
        placeholder={placeholder}
        aria-label={placeholder}
        autoCorrect="off"
        autoCapitalize="none"
        spellCheck={false}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </search>
  )
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="empty">
      <span className="empty-mark" aria-hidden="true" />
      <p>{children}</p>
      {action}
    </div>
  )
}

export function Tabs({
  value,
  options,
  change,
}: {
  value: string
  options: readonly string[]
  change: (s: string) => void
}) {
  return (
    <div className="tabs">
      {options.map((s) => (
        <button type="button" key={s} aria-pressed={s === value} onClick={() => change(s)}>
          {s}
        </button>
      ))}
    </div>
  )
}

export function Pager({
  unit = '条',
  total,
  index,
  change,
  limit,
}: {
  total: number
  unit?: string
  index: number
  change: (page: number) => void
  limit: number
}) {
  const n = Math.ceil(total / limit)
  return (
    <div className="pager">
      <span className="num">
        共 {total} {unit}
      </span>
      {n > 1 && (
        <>
          <button
            type="button"
            className="circle"
            aria-label="上一页"
            disabled={index === 0}
            onClick={() => change(index - 1)}
          >
            <ChevronLeft />
          </button>
          <span className="num">
            {index + 1} / {n}
          </span>
          <button
            type="button"
            className="circle"
            aria-label="下一页"
            disabled={index + 1 >= n}
            onClick={() => change(index + 1)}
          >
            <ChevronRight />
          </button>
        </>
      )}
    </div>
  )
}

export function More({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button type="button" className="more" onClick={onClick}>
      {children}
      <ArrowRight size={16} />
    </button>
  )
}

export function PortraitBadge({
  label,
  tone,
}: {
  label: string
  tone: number | 'User'
}) {
  return (
    <span aria-hidden="true" className={'portrait tone' + tone}>
      {label}
    </span>
  )
}
