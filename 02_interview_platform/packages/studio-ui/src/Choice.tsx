import {
  Children,
  Fragment,
  isValidElement,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
  type KeyboardEvent,
} from 'react'
import { createPortal } from 'react-dom'
import { Check, ChevronDown } from 'lucide-react'

interface ChoiceProps {
  children: ReactNode
  value: string
  onValue: (value: string) => void
  icon?: ReactNode
  'aria-label'?: string
  id?: string
  className?: string
  disabled?: boolean
  required?: boolean
}
interface Entry {
  text: string
  value: string
  disabled?: boolean
}

function entries(children: ReactNode): Entry[] {
  const rows: Entry[] = []
  Children.forEach(children, (child) => {
    if (!isValidElement<{ children: ReactNode; value?: string | number; disabled?: boolean }>(child)) return
    const { children: label, value, disabled } = child.props
    if (child.type === Fragment) rows.push(...entries(label))
    else {
      const text = Children.toArray(label).join('')
      rows.push({ text, value: String(value ?? text), disabled })
    }
  })
  return rows
}

export function Choice({
  children,
  value,
  onValue,
  icon,
  id,
  className,
  disabled,
  required,
  'aria-label': label,
}: ChoiceProps) {
  const uid = useId()
  const listId = uid + '-list'
  const trigger = useRef<HTMLButtonElement>(null)
  const popup = useRef<HTMLDivElement>(null)
  const [open, show] = useState(false)
  const [active, aim] = useState(-1)
  const prefix = useRef({ text: '', time: 0 })
  const rows = entries(children)
  const selected = rows.findIndex((item) => item.value === value)
  const text = rows[selected]?.text || rows[0]?.text || '请选择'
  const button = trigger.current
  const accessibleName = label || button?.labels?.[0]?.firstChild?.textContent?.trim() || text

  function expand() {
    aim(selected >= 0 && !rows[selected].disabled ? selected : rows.findIndex((item) => !item.disabled))
    show(true)
  }

  function commit(i: number) {
    if (!rows[i] || rows[i].disabled) return
    show(false)
    trigger.current?.focus({ preventScroll: true })
    if (value !== rows[i].value) onValue(rows[i].value)
  }

  useLayoutEffect(() => {
    if (!open) return
    const field = trigger.current!
    const menu = popup.current!
    try {
      menu.showPopover?.()
    } catch {
      /* already open or unsupported */
    }
    function place() {
      const box = field.getBoundingClientRect()
      const edge = 12
      const view = window.visualViewport
      const height = view?.height ?? window.innerHeight
      const top = view?.offsetTop ?? 0
      const mobile = window.matchMedia('(max-width: 600px)').matches
      const width = mobile
        ? window.innerWidth - 2 * edge
        : Math.min(Math.max(205, box.width), window.innerWidth - 2 * edge)
      menu.style.width = width + 'px'
      menu.style.left = Math.max(edge, Math.min(box.left, window.innerWidth - width - edge)) + 'px'
      const below = height + top - box.bottom - edge - 7
      const above = box.top - top - edge - 7
      const upward = above > below && below < Math.min(280, menu.scrollHeight)
      const max = mobile ? height * 0.65 : Math.min(324, upward ? above : below)
      menu.style.maxHeight = Math.max(80, max) + 'px'
      menu.style.top =
        (mobile
          ? height + top - menu.offsetHeight - edge
          : upward
            ? box.top - menu.offsetHeight - 7
            : box.bottom + 7) + 'px'
      menu.dataset.side = mobile ? 'bottom' : upward ? 'above' : 'below'
    }
    place()
    function outside(e: Event) {
      const el = e.target as Node
      if (!field.contains(el) && !menu.contains(el)) show(false)
    }
    function scroll(e: Event) {
      if (menu.contains(e.target as Node)) return
      if (e.target !== document && !(e.target instanceof Element && e.target.contains(field))) return
      const box = field.getBoundingClientRect()
      const clip = field.closest('.sheet-scroll')?.getBoundingClientRect()
      if (box.bottom <= (clip?.top ?? 0) || box.top >= (clip?.bottom ?? innerHeight)) show(false)
      else place()
    }
    const observer = new ResizeObserver(place)
    observer.observe(field)
    document.addEventListener('pointerdown', outside, true)
    document.addEventListener('focusin', outside, true)
    document.addEventListener('scroll', scroll, true)
    window.addEventListener('resize', place)
    window.visualViewport?.addEventListener('resize', place)
    const sheet = field.closest('dialog')
    sheet?.addEventListener('animationend', place)
    return () => {
      observer.disconnect()
      document.removeEventListener('pointerdown', outside, true)
      document.removeEventListener('focusin', outside, true)
      document.removeEventListener('scroll', scroll, true)
      window.removeEventListener('resize', place)
      window.visualViewport?.removeEventListener('resize', place)
      sheet?.removeEventListener('animationend', place)
    }
  }, [open])

  useLayoutEffect(() => {
    if (!open || active < 0) return
    const el = popup.current!
    const item = el.querySelectorAll<HTMLElement>('[role="option"]')[active]
    if (!item) return
    const padding = 8
    if (item.offsetTop < el.scrollTop + padding) el.scrollTop = item.offsetTop - padding
    if (item.offsetTop + item.offsetHeight > el.scrollTop + el.clientHeight - padding)
      el.scrollTop = item.offsetTop + item.offsetHeight - el.clientHeight + padding
  }, [open, active])

  function keys(e: KeyboardEvent) {
    const key = e.key
    if (key === 'Tab') {
      show(false)
      return
    }
    if (key === 'Escape' && open) {
      e.preventDefault()
      e.stopPropagation()
      show(false)
      return
    }
    if (e.metaKey || e.altKey || e.ctrlKey || e.nativeEvent.isComposing) return
    const enabled = rows.flatMap((r, i) => (r.disabled ? [] : [i]))
    if (!enabled.length) return
    if (['ArrowDown', 'ArrowUp', 'Home', 'End', ' ', 'Enter'].includes(key)) {
      e.preventDefault()
      if (!open) expand()
      if (key === 'Enter' || key === ' ') {
        if (open) commit(active)
        return
      }
      const idx = enabled.indexOf(open ? active : selected)
      const next =
        key === 'Home' ? 0 : key === 'End' ? enabled.length - 1 : idx + (key === 'ArrowUp' ? -1 : 1)
      aim(enabled[Math.max(0, Math.min(enabled.length - 1, next))])
    } else if (key.length === 1) {
      const now = performance.now()
      prefix.current = {
        text: (now - prefix.current.time < 750 ? prefix.current.text : '') + key.toLowerCase(),
        time: now,
      }
      const match = enabled.find((i) => rows[i].text.toLowerCase().startsWith(prefix.current.text))
      if (match !== undefined) {
        show(true)
        aim(match)
      }
    }
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        id={id || uid}
        className={'choice' + (icon ? ' has-icon' : '') + (className ? ' ' + className : '')}
        role="combobox"
        aria-label={label}
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open && active >= 0 ? listId + active : undefined}
        aria-required={required}
        disabled={disabled}
        value={value}
        aria-haspopup="listbox"
        onClick={() => (open ? show(false) : expand())}
        onKeyDown={keys}
      >
        {icon}
        <span>{text}</span>
        <ChevronDown size={16} />
      </button>
      {open &&
        button &&
        createPortal(
          <div
            ref={popup}
            {...({ popover: 'manual' } as Record<string, string>)}
            className="choice-menu"
            role="listbox"
            id={listId}
            aria-label={accessibleName}
          >
            <div className="choice-heading" aria-hidden>
              {accessibleName}
            </div>
            {rows.map((row, i) => (
              <div
                key={i}
                role="option"
                id={listId + i}
                aria-disabled={row.disabled}
                aria-selected={selected === i}
                data-value={row.value}
                data-active={active === i}
                onPointerMove={(e) => {
                  if (e.pointerType === 'mouse' && !row.disabled) aim(i)
                }}
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => commit(i)}
              >
                <span>{row.text}</span>
                {selected === i && <Check size={17} />}
              </div>
            ))}
          </div>,
          button.closest('dialog') || document.body,
        )}
    </>
  )
}
