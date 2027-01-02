import { type CSSProperties, useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { Check, ChevronDown, FastForward, Keyboard, LogOut, Mic, MicOff, MoreHorizontal, Pause, Pencil, Play, Send, Volume2, VolumeX, X } from 'lucide-react'
import { CanvasFooterContext } from '@yonder/participant-ui/CanvasActions'
import { isScreen, PrototypeCanvas, screens, type Screen } from './InterviewComponents'
import './interview-font.css'
import '@yonder/participant-ui/interview.css'

type MenuAction = { label: string; action: () => void; disabled?: boolean }
export type InterviewExperienceProps = {
  demo?: boolean
  title?: string
  transcript?: string
  assistant?: string
  topics?: {title:string;summary:string}[]
  awaitingTranscript?: boolean
  pendingTranscript?: string
  awaitingAssistant?: boolean
  narrationEnabled?: boolean
  onNarrationToggle?: () => void
  voiceConnected?: boolean
  onVoiceToggle?: () => void
  microphoneSpectrum?: number[]
  speakingLevel?: number
  events?: {event_type:string;occurred_at:string;payload:Record<string,unknown>}[]
  draft?: string
  onDraft?: (value: string) => void
  onSend?: () => void
  onCorrect?: () => void
  onSkip?: () => void
  onSkipComponent?: () => void
  skippingTopic?: boolean
  onPause?: () => void
  onExit?: () => void
  onHome?: () => void
  busy?: boolean
  paused?: boolean
  ended?: boolean
  correction?: boolean
  error?: string
  onClearError?: () => void
  initialMode?: 'voice' | 'text'
  actions?: MenuAction[]
  auxiliary?: ReactNode
  voice?: ReactNode
  voiceAvailable?: boolean
  panel?: { title: string; content: ReactNode } | null
  onClosePanel?: () => void
}

const demoTranscript = '混小管子挺方便的。\n就是有时候声音有点大，\n旁边人说话没那么清楚。'
const wave = [7, 8, 7, 8, 7, 8, 10, 15, 20, 25, 31, 39, 33, 22, 17, 13, 10, 8, 8, 7, 7, 8, 7, 7]

export function interviewSeconds(events: NonNullable<InterviewExperienceProps['events']>, now: number) {
  let started: number | null = null, total = 0
  for (const event of events) {
    const at = Date.parse(event.occurred_at)
    if (!Number.isFinite(at)) continue
    if ((event.event_type === 'consent.recorded' && event.payload.accepted || event.event_type === 'session.resumed') && started === null) started = at
    if (['session.paused','session.ended'].includes(event.event_type) || event.event_type === 'consent.recorded' && !event.payload.accepted) {
      if (started !== null) total += Math.max(0, at-started)
      started = null
    }
  }
  return Math.floor((total + (started === null ? 0 : Math.max(0,now-started)))/1000)
}

export function InterviewExperience(props: InterviewExperienceProps) {
  const { demo = false, busy = false, ended = false } = props
  const [screen, setScreen] = useState<Screen>(() => { const query = new URLSearchParams(location.search).get('screen'); return demo && isScreen(query) ? query : 'main' })
  const [captions, setCaptions] = useState(() => new URLSearchParams(location.search).get('captions') !== 'off')
  const [mode, setMode] = useState<'voice' | 'text'>(props.initialMode || (!demo || screen === 'text' || screen === 'c06-edit' ? 'text' : 'voice'))
  const [keyboardActive, setKeyboardActive] = useState(props.initialMode !== 'voice')
  const [muted, setMuted] = useState(false)
  const [demoPaused, setDemoPaused] = useState(false)
  const [demoSkipping, setDemoSkipping] = useState(false)
  const skipping = props.skippingTopic || demoSkipping
  const [localDraft, setLocalDraft] = useState(screen === 'text' ? '尤其是旁边有人说话的时候' : '')
  const [localTranscript, setLocalTranscript] = useState(demoTranscript)
  const [submitted, setSubmitted] = useState(false)
  const [menu, setMenu] = useState(false)
  const [topicsOpen, setTopicsOpen] = useState(true)
  const [now,setNow]=useState(Date.now())
  useEffect(()=>{const timer=window.setInterval(()=>setNow(Date.now()),1000);return()=>clearInterval(timer)},[])
  const [notice, setNotice] = useState('')
  const [exit, setExit] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)
  const moreButton = useRef<HTMLButtonElement>(null)
  const input = useRef<HTMLTextAreaElement>(null)
  const contentRef = useRef<HTMLElement>(null)
  const canvasScrollRef = useRef<HTMLDivElement>(null)
  const [footerSlot, setFooterSlot] = useState<HTMLDivElement | null>(null)
  const [canvasEdges, setCanvasEdges] = useState({ top: false, bottom: false })
  const updateCanvasEdges = useCallback(() => {
    const el = canvasScrollRef.current
    if (!el) {
      setCanvasEdges(prev => (prev.top || prev.bottom ? { top: false, bottom: false } : prev))
      return
    }
    const top = el.scrollTop > 2
    const bottom = el.scrollTop + el.clientHeight < el.scrollHeight - 2
    setCanvasEdges(prev => (prev.top === top && prev.bottom === bottom ? prev : { top, bottom }))
  }, [])
  const [inputEdges,setInputEdges]=useState({top:false,bottom:false})
  const updateInputEdges=()=>{const el=input.current;if(el)setInputEdges({top:el.scrollTop>1,bottom:el.scrollTop+el.clientHeight<el.scrollHeight-1})}
  const paused = props.paused || demoPaused
  const micActive = demo ? mode==='voice'&&!muted : !!props.voiceConnected
  const draft = demo ? localDraft : props.draft || ''
  const setDraft = demo ? setLocalDraft : (props.onDraft || (() => {}))
  const transcript = demo ? localTranscript : props.transcript || ''
  const topics = demo ? [{title:'小管子混匀',summary:'混小管子挺方便的。'},{title:'运行声音',summary:'有时声音较大。'}] : (props.topics || []).filter(t=>t.summary.trim())
  const elapsed = interviewSeconds(props.events || [], now)
  const elapsedLabel = `${Math.floor(elapsed/60).toString().padStart(2,'0')}:${(elapsed%60).toString().padStart(2,'0')}`
  const isCanvas = demo ? !['main', 'text', 'c01'].includes(screen) : !!props.auxiliary
  const isOnboarding = demo && (screen === 'start' || screen === 'start-expand' || screen.startsWith('privacy-'))
  const disabled = busy || paused || ended
  const inputDisabled = !!paused || ended || busy && !props.correction
  const dialogOpen = !!props.panel || exit

  useEffect(() => {
    // Only scroll to bottom for participant utterances / live transcript, not assistant replies
    if (!isCanvas && contentRef.current && (props.pendingTranscript || transcript)) {
      contentRef.current.scrollTo({
        top: contentRef.current.scrollHeight,
        behavior: 'smooth',
      })
    }
  }, [props.pendingTranscript, transcript, isCanvas])

  useEffect(() => {
    if (!isCanvas) {
      setCanvasEdges({ top: false, bottom: false })
      return
    }
    const el = canvasScrollRef.current
    if (!el) return
    let raf = 0
    const schedule = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(updateCanvasEdges)
    }
    const observeChildren = (ro: ResizeObserver) => {
      ro.disconnect()
      ro.observe(el)
      for (const child of Array.from(el.children)) ro.observe(child)
    }
    const resizeObserver = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(schedule) : null
    if (resizeObserver) observeChildren(resizeObserver)
    const mutationObserver = typeof MutationObserver !== 'undefined' ? new MutationObserver(() => {
      if (resizeObserver) observeChildren(resizeObserver)
      schedule()
    }) : null
    mutationObserver?.observe(el, { childList: true })
    el.addEventListener('load', schedule, true)
    window.addEventListener('resize', schedule)
    schedule()
    return () => {
      cancelAnimationFrame(raf)
      resizeObserver?.disconnect()
      mutationObserver?.disconnect()
      el.removeEventListener('load', schedule, true)
      window.removeEventListener('resize', schedule)
    }
  }, [isCanvas, screen, mode, footerSlot, updateCanvasEdges])

  useEffect(() => {
    if (isCanvas && canvasScrollRef.current) {
      canvasScrollRef.current.scrollTop = 0
      updateCanvasEdges()
    }
  }, [isCanvas, screen, updateCanvasEdges])
  const loading = <span className="assistant-loading" role="status" aria-label="主持人正在生成"><i>·</i><i>·</i><i>·</i></span>

  useLayoutEffect(()=>{const el=input.current;if(!el)return;el.style.height='auto';const style=getComputedStyle(el);const max=4*parseFloat(style.lineHeight)+parseFloat(style.paddingTop)+parseFloat(style.paddingBottom);el.style.height=Math.min(el.scrollHeight,max)+'px';updateInputEdges()},[draft,mode])

  useEffect(() => {
    if (!menu) return
    const outside = (event: MouseEvent) => { if (!menuRef.current?.contains(event.target as Node)) setMenu(false) }
    const escape = (event: globalThis.KeyboardEvent) => { if (event.key === 'Escape') { setMenu(false); moreButton.current?.focus() } }
    document.addEventListener('mousedown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('mousedown', outside); document.removeEventListener('keydown', escape) }
  }, [menu])
  useEffect(() => { if (notice) { const timer = window.setTimeout(() => setNotice(''), 5000); return () => clearTimeout(timer) } }, [notice])
  useEffect(() => { if (props.correction) { setMode('text'); setKeyboardActive(true); input.current?.focus() } }, [props.correction])

  const selectScreen = (next: Screen) => {
    setScreen(next); setMenu(false); setNotice(''); setSubmitted(false); setLocalTranscript(demoTranscript); setMode(next === 'text' || next === 'c06-edit' ? 'text' : 'voice')
    setLocalDraft(next === 'text' ? '尤其是旁边有人说话的时候' : '')
    const params = new URLSearchParams(location.search); params.set('screen', next)
    history.replaceState(null, '', `${location.pathname}?${params}`)
  }
  const send = () => {
    if (!draft.trim() || inputDisabled) return
    if (demo) { setLocalTranscript(draft.trim()); setLocalDraft(''); setScreen('main'); setSubmitted(true); setNotice('文字已保留在本页演示中，没有发送到服务器。') }
    else props.onSend?.()
  }
  const microphone = () => {
    if (!demo) { if(props.voiceAvailable){if(mode!=='voice'){setMode('voice');setKeyboardActive(false);if(!props.voiceConnected)props.onVoiceToggle?.()}else props.onVoiceToggle?.()}else setNotice('语音暂不可用，请继续使用文字交流。'); return }
    if (mode === 'text') { setMode('voice'); setMuted(false) } else setMuted(!muted)
  }
  const correct = () => {
    setMode('text'); setKeyboardActive(true)
    if (demo) setLocalDraft(localTranscript.replaceAll('\n', ''))
    else props.onCorrect?.()
    requestAnimationFrame(() => input.current?.focus())
  }

  const participantIdentity = <div className="conversation-role participant-identity"><span>您</span>{props.onCorrect && <><span aria-hidden="true">·</span><button className="experience-icon" aria-label="纠正这条回答" onClick={correct} disabled={!!paused || ended}><Pencil /></button></>}</div>

  return <div className={'interview-experience ' + (demo ? 'is-demo ' : 'is-live ') + (props.speakingLevel ? 'assistant-speaking ' : '') + (isCanvas ? 'has-canvas ' : '') + (mode === 'text' ? 'text-mode ' : '') + (!captions ? 'captions-hidden ' : '')} style={{'--voice-level':props.speakingLevel||0} as CSSProperties}>
    <header className="experience-header">
      <button className="experience-exit" onClick={() => setExit(true)}><LogOut /><span>退出</span></button>
      <span className="experience-title" title={props.title || '使用体验访谈'}>{props.title || '使用体验访谈'}</span>
      <div className="experience-header-actions">
        <button className="experience-icon narration-toggle" aria-label={props.narrationEnabled ? '关闭朗读' : '开启朗读'} aria-pressed={!!props.narrationEnabled} onClick={props.onNarrationToggle}>{props.narrationEnabled ? <Volume2 /> : <VolumeX />}</button>
        <time className="interview-elapsed" aria-label="已访谈时间">{elapsedLabel}</time>
      </div>
    </header>

    {(props.error || notice) && <div className={'experience-notice ' + (props.error ? 'is-error' : '')} role={props.error ? 'alert' : 'status'}><span>{props.error || notice}</span><button className="experience-icon" aria-label="关闭提示" onClick={() => { setNotice(''); props.onClearError?.() }}><X size={17} /></button></div>}

    <main ref={contentRef} className={'experience-content ' + (isCanvas ? 'component-canvas canvas-' + screen : 'free-conversation')}>
      {isCanvas ? (
        <CanvasFooterContext.Provider value={footerSlot}>
          <div
            ref={canvasScrollRef}
            className={'canvas-scroll-area' + (canvasEdges.top ? ' can-scroll-top' : '') + (canvasEdges.bottom ? ' can-scroll-bottom' : '')}
            onScroll={updateCanvasEdges}
          >
            {(props.assistant || (demo && screen === 'c07m' ? '我调出了实验室常见的涡旋振荡器机型，您平时用的是这种机型吗？' : '')) && (
              <div className="canvas-host-prompt" role="region" aria-label="主持人当前提问">
                <div className="host-prompt-header">
                  <span className="conversation-role">主持人</span>
                  {props.speakingLevel && props.speakingLevel > 0.05 ? <span className="host-speaking-badge">正在说话…</span> : null}
                </div>
                <p className="host-prompt-text">{props.assistant || (demo && screen === 'c07m' ? '我调出了实验室常见的涡旋振荡器机型，您平时用的是这种机型吗？' : '')}</p>
              </div>
            )}
            {busy && loading}
            {demo ? <PrototypeCanvas key={screen} screen={screen} onDone={message => setNotice(message)} onScreen={selectScreen} /> : props.auxiliary}
          </div>
          <div
            ref={setFooterSlot}
            className={'canvas-sticky-footer' + (canvasEdges.bottom ? ' is-occluding' : '')}
          />
        </CanvasFooterContext.Provider>
      ) : <>
        {!demo && captions ? <>
          {paused || ended ? <div className="conversation-acknowledgement">{paused ? '访谈已暂停，按您的节奏来。' : '感谢您的分享。'}</div> : skipping ? <div className="conversation-acknowledgement skipping-acknowledgement"><span className="conversation-role">主持人</span><div className="skipping-loading-wrap"><span className="skipping-hint-text">正在为您准备新话题…</span>{loading}</div></div> : props.awaitingAssistant || busy ? <>
            {props.assistant && !props.correction && <div className="previous-answer previous-assistant"><div className="previous-copy"><span className="conversation-role">主持人</span><p className="conversation-previous" title={props.assistant}>{props.assistant}</p></div></div>}
            {(props.pendingTranscript || transcript) && <div className="participant-current">{participantIdentity}<p>{props.pendingTranscript || transcript}</p></div>}
            <div className="conversation-acknowledgement"><span className="conversation-role">主持人</span>{loading}</div>
          </> : <>
            {transcript && !props.awaitingTranscript && <div className="previous-answer"><div className="previous-copy">{participantIdentity}<p className="conversation-previous" title={transcript}>{transcript}</p></div></div>}
            <div className="conversation-acknowledgement"><span className="conversation-role">主持人</span>{props.assistant || loading}</div>
            {props.awaitingTranscript && <div className="participant-current"><span className="conversation-role">您</span><span className="assistant-loading participant-loading" role="status" aria-label="正在转写"><i>·</i><i>·</i><i>·</i></span></div>}
          </>}
        </> : captions && (demo && skipping ? <div className="conversation-acknowledgement skipping-acknowledgement"><span className="conversation-role">主持人</span><div className="skipping-loading-wrap"><span className="skipping-hint-text">正在为您准备新话题…</span>{loading}</div></div> : demo && !submitted && (screen === 'text' || mode === 'text') ? <><p className="conversation-previous">{transcript}</p><h1 className="assistant-current">您刚才说声音有点大，<br className="desktop-break" />我在听，可以接着说。</h1></> : <>
          <p className="conversation-acknowledgement">{paused ? '访谈已暂停，按您的节奏来。' : ended ? '感谢您的分享。' : demo ? screen === 'c01' ? '从任何想说的地方开始。' : '嗯，我在听。' : props.assistant || (transcript ? '嗯，我在听。' : '这次想听听您的体验和看法。您可以从任何想说的地方开始。')}</p>
          {transcript && (!demo || screen !== 'c01') && <><div className="transcript-heading"><span>您 · {demo && mode === 'voice' ? '实时转录' : '文字记录'}</span><button className="experience-icon" aria-label="纠正这条回答" onClick={correct} disabled={disabled || !props.onCorrect && !demo}><Pencil /></button></div><h1 className="transcript-current">{transcript}</h1></>}
          {demo && screen === 'c01' && <h1 className="assistant-current open-invitation">关于涡旋振荡器的使用，<br />您想说些什么？</h1>}
        </>)}
        {!captions && <span className="sr-only">字幕已关闭。您仍可使用文字输入或开启字幕。</span>}
      </>}
    </main>

    {!isOnboarding && (
      <div className="experience-bottom">
        {props.voice}
        {topics.length>0 && <div className={'topic-trail-wrap '+(!topicsOpen?'topics-collapsed':'')}>
          {topicsOpen && <div className="topic-trail"><span>最近的话题</span><div className="topic-pills">{topics.map((topic,i)=><div className="topic-summary" key={i} title={topic.summary}><strong>{topic.title}</strong></div>)}</div></div>}
          <button className="experience-icon topic-expand" aria-label={topicsOpen?'收起话题轨迹':'展开话题轨迹'} aria-expanded={topicsOpen} onClick={()=>setTopicsOpen(!topicsOpen)}><ChevronDown className={!topicsOpen?'rotated':''}/></button>
        </div>}
        <section className={'freeform-dock ' + (mode === 'text' ? 'dock-text ' : '') + (paused || muted ? 'dock-muted' : '')} aria-label="自由表达">
          {mode === 'text' && <div className="dock-input-row"><div className={'dock-input-window '+(inputEdges.top?'fade-top ':'')+(inputEdges.bottom?'fade-bottom':'')}><textarea ref={input} rows={1} aria-label="输入您的回答" placeholder={props.correction ? '修改刚才的回答…' : '想到什么，都可以说…'} value={draft} onScroll={updateInputEdges} onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); send() } }} disabled={inputDisabled} /></div><button className="dock-send" aria-label="发送回答" disabled={!draft.trim() || inputDisabled} onClick={send}><Send /></button></div>}
          {mode === 'voice' && <div className="dock-wave" aria-hidden="true">{wave.map((height, index) => <i key={index} style={{ height: demo ? height : 4 + (micActive && !paused ? (props.microphoneSpectrum?.[index] || 0) * 35 : 0), opacity: .38 + (1 - Math.abs(index - 11) / 12) * .62 }} />)}</div>}
          <div className="dock-controls"><button className={'dock-mode ' + (micActive ? 'mode-active' : '')} aria-label={demo ? muted || mode === 'text' ? '切换语音（演示，不录音）' : '暂停语音（演示）' : props.voiceAvailable ? '连接或关闭语音' : '语音暂不可用'} aria-pressed={micActive} disabled={busy || ended} onClick={microphone}>{micActive && !paused ? <Mic /> : <MicOff />}</button><button className={'dock-mode ' + (keyboardActive ? 'mode-active' : '')} aria-label="切换文字输入" aria-pressed={keyboardActive} onClick={() => { if(mode==='text'&&keyboardActive){setKeyboardActive(false);return}setMode('text');setKeyboardActive(true); requestAnimationFrame(() => input.current?.focus()) }}><Keyboard /></button><button className="dock-skip" aria-label={isCanvas ? "跳过操作" : "跳过 / 不愿回答"} disabled={disabled || skipping} onClick={() => { if (demo) { if (isCanvas) { selectScreen('main'); return; } setLocalTranscript(''); setLocalDraft(''); setNotice(''); setDemoSkipping(true); window.setTimeout(() => { setDemoSkipping(false); setLocalTranscript(''); setLocalDraft(''); setNotice('') }, 1500) } else if (isCanvas && props.onSkipComponent) { props.onSkipComponent(); } else { props.onSkip?.(); } }}><span>{isCanvas ? '跳过操作' : '跳过本轮'}</span><FastForward /></button></div>
        </section>
      </div>
    )}

    {dialogOpen && !ended && <ExperienceDialog title={exit ? '按您的节奏来' : props.panel!.title} onClose={() => { setExit(false); props.onClosePanel?.() }}>{exit ? <div className="exit-options"><p>可以暂停休息，也可以直接结束。未确定的内容会保持未确定。</p><button className="canvas-primary" onClick={() => { if (demo) { setDemoPaused(true); setNotice('演示已暂停，不会采集数据。') } else props.onPause?.(); setExit(false) }} disabled={busy || ended}>{paused?'继续访谈':'暂停访谈'}</button><button className="canvas-outline" onClick={() => { if (demo) { selectScreen('c12'); setNotice('结束概览为合成示例，可直接结束。') } else props.onExit?.(); setExit(false) }} disabled={busy || ended}>结束访谈</button></div> : props.panel!.content}</ExperienceDialog>}

    {ended && (
      <div className="vivid-modal-backdrop" style={{ alignItems: 'center', justifyContent: 'center' }}>
        <div
          className="vivid-modal-card"
          style={{
            maxWidth: 360,
            margin: '0 20px',
            borderRadius: 24,
            padding: '28px 24px 24px',
            textAlign: 'center',
            alignItems: 'center',
            boxShadow: '0 20px 40px rgba(10, 30, 24, 0.3)',
          }}
          role="dialog"
          aria-modal="true"
        >
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: '50%',
              backgroundColor: '#e6f4ea',
              color: '#137333',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              marginBottom: 16,
            }}
          >
            <Check size={30} strokeWidth={2.5} />
          </div>
          <h3 className="vivid-modal-title" style={{ fontSize: 20, marginBottom: 8, color: 'var(--vivid-brand-title)' }}>
            访谈已结束
          </h3>
          <div style={{ fontSize: 15, fontWeight: 600, color: '#1b4332', marginBottom: 12 }}>
            访谈时长：{Math.floor(elapsed / 60)} 分 {(elapsed % 60).toString().padStart(2, '0')} 秒
          </div>
          <p style={{ fontSize: 13.5, color: '#496356', lineHeight: 1.6, marginBottom: 24 }}>
            感谢您抽出宝贵时间参与本次研究交流，您的真实体验分享对我们非常重要。
          </p>
          <button
            type="button"
            className="vivid-btn-primary vivid-modal-close-btn"
            style={{ width: '100%', height: 48, borderRadius: 24, fontSize: 15, fontWeight: 600 }}
            onClick={() => {
              props.onHome ? props.onHome() : props.onExit?.()
            }}
          >
            返回主页
          </button>
        </div>
      </div>
    )}
  </div>
}

function ExperienceDialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const dialog = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  close.current = onClose
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null
    const element = dialog.current!
    element.querySelector<HTMLElement>('button')?.focus()
    const keydown = (event: globalThis.KeyboardEvent) => {
      if (event.key === 'Escape') close.current()
      if (event.key === 'Tab') {
        const items = [...element.querySelectorAll<HTMLElement>('button:not(:disabled), a[href], input:not(:disabled), textarea:not(:disabled), select:not(:disabled), summary, [tabindex="0"]')].filter(item => item.getClientRects().length)
        const first = items[0], last = items[items.length - 1]
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus() }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus() }
      }
    }
    document.addEventListener('keydown', keydown)
    const originalOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => { document.removeEventListener('keydown', keydown); document.body.style.overflow = originalOverflow; previous?.focus() }
  }, [])
  return <div className="experience-dialog-backdrop" onClick={e => { if (e.target === e.currentTarget) onClose() }}><div className="experience-dialog" role="dialog" aria-modal="true" aria-labelledby="experience-dialog-title" ref={dialog}><div className="dialog-heading"><h2 id="experience-dialog-title">{title}</h2><button className="experience-icon" aria-label="关闭面板" onClick={onClose}><X /></button></div><div className="dialog-content">{children}</div></div></div>
}
