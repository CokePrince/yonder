import './frame.css'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Expand, RotateCcw, Smartphone, X } from 'lucide-react'
import { Arrival } from '../Arrival'
import type { ParticipantView } from './model'

const compact = matchMedia('(max-width: 840px)')

export function Frame({ view, close, title }: { view: ParticipantView; close: () => void; title: string }) {
  const [source, load] = useState<typeof import('virtual:participant02').default>()
  const [loading, setLoading] = useState(true)
  const [error, fail] = useState(false)
  const viewport = useRef<HTMLDivElement>(null)
  const port = useRef<MessagePort>(null)
  const dismiss = useRef(close)
  dismiss.current = close
  useLayoutEffect(() => {
    const el = viewport.current!
    const resize = () => {
      const scale = Math.min(el.clientWidth / 390, el.clientHeight / 844)
      el.style.setProperty('--scale', String(scale))
    }
    resize()
    const observer = new ResizeObserver(resize)
    observer.observe(el)
    import('virtual:participant02').then(({ default: doc }) => load(doc)).catch(() => fail(true))
    return () => {
      observer.disconnect()
      port.current?.close()
    }
  }, [])
  useEffect(() => {
    port.current?.postMessage(view)
  }, [view])
  return (
    <div ref={viewport} className="participant-frame">
      {error ? (
        <p role="alert">预览加载失败，请重试。</p>
      ) : (
        loading && <Arrival label="正在打开预览" motion="ask" />
      )}
      {source && (
        <iframe
          title={title}
          sandbox="allow-scripts"
          allow="microphone 'none'; camera 'none'"
          {...source}
          style={{ opacity: loading ? 0 : 1 }}
          width="390"
          height="844"
          onLoad={(e) => {
            const { port1, port2 } = new MessageChannel()
            port.current?.close()
            port.current = port1
            port1.onmessage = ({ data }) => {
              if (data === 'back') dismiss.current()
            }
            e.currentTarget.contentWindow?.postMessage('preview', '*', [port2])
            port1.postMessage(view)
            setLoading(false)
          }}
        />
      )}
    </div>
  )
}

export function Preview({ view }: { view: ParticipantView }) {
  const [small, setSmall] = useState(compact.matches)
  const [large, expand] = useState(false)
  const [round, restart] = useState(0)
  const modal = useRef<HTMLDialogElement>(null)
  const title = '受访者邀约页'
  useEffect(() => {
    const resize = () => setSmall(compact.matches)
    compact.addEventListener('change', resize)
    return () => compact.removeEventListener('change', resize)
  }, [])
  useLayoutEffect(() => {
    const el = modal.current!
    // Keep the same frame and interaction state when enlarging it.
    if (large) el.showModal()
    else el.open = !small
    return () => el.close()
  }, [large, small])
  const panel = (
    <div className="preview-panel">
      <div className="preview-head">
        <strong>{title}</strong>
        <small>
          <i className="dot" />
          实时预览
        </small>
        <button
          className="icon ripple"
          type="button"
          aria-label="重置预览"
          title="重置预览"
          onClick={() => restart(round + 1)}
        >
          <RotateCcw />
        </button>
        <button
          className="icon ripple"
          type="button"
          aria-label={large ? '收起预览' : '放大预览'}
          onClick={() => expand(!large)}
        >
          {large ? <X /> : <Expand />}
        </button>
      </div>
      <Frame
        view={view}
        key={round}
        title={title + '实时预览'}
        close={() => (large ? expand(false) : restart(round + 1))}
      />
    </div>
  )
  return (
    <>
      {small && (
        <button
          type="button"
          className="btn light preview-trigger ripple"
          aria-label={'预览' + title}
          onClick={() => expand(true)}
        >
          <Smartphone />
          预览
        </button>
      )}
      <dialog
        ref={modal}
        className={large ? 'preview-modal' : 'preview-aside'}
        aria-label={title + '预览'}
        inert={small && !large}
        onCancel={() => expand(false)}
        onClick={(e) => {
          if (e.target === e.currentTarget) expand(false)
        }}
      >
        {panel}
      </dialog>
    </>
  )
}
