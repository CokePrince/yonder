import {
  useId,
  useRef,
  useState,
  useEffect,
  type ReactNode,
  type PointerEvent,
  type CSSProperties,
} from 'react'
import { ArrowLeft, ArrowRight, Eye, EyeOff, X } from 'lucide-react'

// Start the state layer at the actual point of contact, even on a moving segment.
export function ripple(event: PointerEvent) {
  if (event.button !== 0 || matchMedia('(prefers-reduced-motion: reduce)').matches) return
  const target = (event.target as Element).closest<HTMLElement>('.ripple:not(:disabled)')
  if (!target) return
  const bounds = target.getBoundingClientRect()
  const x = event.clientX - bounds.left,
    y = event.clientY - bounds.top
  const diameter = Math.hypot(Math.max(x, bounds.width - x), Math.max(y, bounds.height - y)) * 2
  const wave = document.createElement('i')
  wave.className = 'state-layer'
  wave.style.cssText = `width:${diameter}px;left:${x - diameter / 2}px;top:${y - diameter / 2}px`
  target.append(wave)
  const animation = wave.animate(
    [
      { transform: 'scale(0)', opacity: 0.17 },
      { transform: 'scale(1)', opacity: 0.1, offset: 0.63 },
      { transform: 'scale(1)', opacity: 0 },
    ],
    { duration: 440, easing: 'cubic-bezier(.2,0,0,1)' },
  )
  animation.onfinish = animation.oncancel = () => wave.remove()
}

interface FieldProps {
  label: string
  value: string
  onChange: (v: string) => void
  type?: string
  required?: boolean
  error?: string
  inlineMessage?: string
  hint?: ReactNode
  trailing?: ReactNode
  placeholder?: string
  autoComplete?: string
  name?: string
  maxLength?: number
  rows?: number
  onBlur?: () => void
}

export function Field({
  label,
  value,
  onChange,
  type = 'text',
  onBlur,
  required,
  error,
  inlineMessage,
  hint,
  trailing,
  placeholder,
  rows,
  maxLength,
  autoComplete = 'off',
  name,
}: FieldProps) {
  const id = useId()
  const [reveal, show] = useState(false)
  const input = {
    id,
    name,
    value,
    required,
    maxLength,
    inputMode: autoComplete === 'one-time-code' ? 'numeric' as const : undefined,
    autoComplete,
    onBlur,
    placeholder: placeholder || ' ',
    'aria-invalid': !!error,
    'aria-describedby': error || hint || inlineMessage ? id + '-hint' : undefined,
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange(e.target.value),
  }
  return (
    <div className="reg-field">
      <div className={'reg-input' + (value ? ' filled' : '') + (error ? ' invalid' : '')}>
        {rows ? <textarea {...input} rows={rows} /> : <input {...input} type={reveal ? 'text' : type} />}
        <label htmlFor={id}>{label}</label>
        {inlineMessage && (
          <span className="code-message" id={id + '-hint'} role={error ? 'alert' : 'status'}>
            {inlineMessage}
          </span>
        )}
        {trailing}
        {type === 'password' && (
          <button
            type="button"
            className="icon ripple"
            aria-label={(reveal ? '隐藏' : '显示') + label}
            onMouseDown={(event) => event.preventDefault()}
            onClick={() => show(!reveal)}
          >
            {reveal ? <EyeOff size={19} /> : <Eye size={19} />}
          </button>
        )}
      </div>
      {!inlineMessage && (error || hint) && (
        <small id={id + '-hint'} role={error ? 'alert' : undefined}>
          {error}
          {hint}
        </small>
      )}
    </div>
  )
}

export function Segment<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T
  options: [T, ReactNode][]
  onChange: (key: T) => void
}) {
  const name = useId()
  return (
    <div
      className="reg-segment"
      role="radiogroup"
      aria-label={label}
      style={
        { '--total': options.length, '--index': options.findIndex(([id]) => id === value) } as CSSProperties
      }
    >
      {options.map(([key, text]) => (
        <label className="ripple" key={key}>
          <input type="radio" name={name} checked={key === value} onChange={() => onChange(key)} />
          {text}
        </label>
      ))}
    </div>
  )
}

export function Toggle({
  checked,
  disabled,
  onChange,
  children,
}: {
  checked: boolean
  disabled?: boolean
  onChange: (v: boolean) => void
  children: ReactNode
}) {
  return (
    <label className="reg-toggle" title={typeof children === 'string' ? children : undefined}>
      <span>{children}</span>
      <input
        type="checkbox"
        role="switch"
        disabled={disabled}
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
      />
    </label>
  )
}

export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const id = useId()
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return (
    <dialog
      className="sheet"
      ref={ref}
      aria-labelledby={id}
      onCancel={close}
      onClick={(e) => {
        if (e.target === e.currentTarget) close()
      }}
    >
      <div className="sheet-body">
        <header className="sheet-top">
          <h2 id={id}>{title}</h2>
          <button type="button" className="circle ripple" aria-label="关闭" onClick={close}>
            <X />
          </button>
        </header>
        <div className="sheet-scroll">{children}</div>
      </div>
    </dialog>
  )
}

export function Advance({
  back,
  children = '下一步',
  skip,
  showNext = true,
  disabled,
}: {
  back?: () => void
  children?: ReactNode
  skip?: () => void
  showNext?: boolean
  disabled?: boolean
}) {
  return (
    <div className="advance">
      {back && (
        <button type="button" className="quiet back ripple" onClick={back}>
          <ArrowLeft />
          上一步
        </button>
      )}
      {skip && <button type="button" className="quiet ripple" disabled={disabled} onClick={skip}>稍后配置</button>}
      {showNext && (
        <button type="submit" className="btn ripple" disabled={disabled}>
          {children}
          <ArrowRight />
        </button>
      )}
    </div>
  )
}
