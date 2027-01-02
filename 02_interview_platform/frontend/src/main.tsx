import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ArrowRight, ArrowUp, Check, ChevronLeft, CircleHelp, ClipboardList, ImagePlus, LockKeyhole, MessageCircle, MicOff, Pause, Play, RefreshCw, ShieldCheck, Trash2, X } from 'lucide-react'
import '@yonder/participant-ui/style.css'
import '@yonder/participant-ui/vivid.css'
import '@yonder/participant-ui/grouping.css'
import { InterviewExperience } from './InterviewExperience'
import { CanvasActions } from '@yonder/participant-ui/CanvasActions'
import { TopicCards } from '@yonder/participant-ui/TopicCards'
import { VoicePanel, type VoiceControls } from './VoicePanel'
import { LiveComponent, type ComponentInstance, type ComponentAction } from '@yonder/participant-ui/LiveComponent'
import { KnowledgeGallery } from './KnowledgeGallery'
import { RecordingView } from './RecordingView'
import { StartScreen } from './components/StartScreen'
import { ConsentScreen, type ConsentAdminInfo } from '@yonder/participant-ui/ConsentScreen'
import { DesignSpecGallery } from './components/DesignSpecGallery'
import { initThemeSystem, applyTheme, DEFAULT_THEME_PRIMARY } from '@yonder/participant-ui/theme'

initThemeSystem()

type Study = { study_id:string; title:string; purpose:string; consent_text:string; retention_text:string; session_kind:string; kb_version:string; voice_available:boolean; opening_question?:string }
type Event = {event_id:string; sequence_no:number; event_type:string; actor:string; occurred_at:string; payload:Record<string, unknown>}
type Claim = {claim_id:string; text:string; claim_status:string; evidence_level?:string; evidence_event_ids:string[]}
type Asset = {asset_id:string; [key:string]:unknown}
type Card = {card_id:string; prompt:string; choices:string[]; source_knowledge_ids:string[]; trigger_type?:string; ui_variant?:string; choice_sources?:{text:string;event_id:string}[]; exposure_id?:string};
type Snapshot = {topic_summaries?:{topic:string;summary:string;source_event_ids:string[]}[];study:Study; cards:Card[]; components:ComponentInstance[];active_component_id?:string|null;handoff:boolean; session_id:string; status:string; stage:string; consent:Record<string, boolean>|null; events:Event[]; claims:Claim[]; images:Asset[]; next_action:{question?:string; trigger_type?:string|null; ui_variant?:string|null}|null; active_card_id?:string|null; recovery_processing?:boolean; versions:Record<string,string>}
type Credentials = {session_id:string; token:string; theme_primary?:string}
type PendingMessage = {id:string; body:{text:string; correction_of?:string}}
const storageKey = 'interview-session-v1'
const draftKey = (id:string) => `interview-draft-v1:${id}`
const messageKey = (id:string) => `interview-pending-message-v1:${id}`
const correctionKey = (id:string) => `interview-correction-v1:${id}`
function readPending(id:string):PendingMessage|null { try { return JSON.parse(localStorage.getItem(messageKey(id))||'null') } catch { return null } }
const stageLabels: Record<string,string> = {unprompted_recall:'自由表达', event_probing:'细节了解', optional_aids:'可选辅助', semantic_review:'表述确认', open_additions:'自由补充'}
const statusLabels: Record<string,string> = {active:'进行中', paused:'已暂停', ended:'已结束', pending_consent:'等待同意', awaiting_consent:'等待同意', handoff:'人工接管中'}
const key = () => crypto.randomUUID()
async function request<T>(path:string, token?:string, options:RequestInit = {}):Promise<T> {
  const headers = new Headers(options.headers)
  if(token) headers.set('Authorization', `Bearer ${token}`)
  if(options.body && !(options.body instanceof FormData)) headers.set('Content-Type','application/json')
  const response = await fetch('/api'+path,{...options,headers})
  if(!response.ok) { let message = `请求失败 (${response.status})`; try { const data = await response.json(); if(typeof data.detail === 'string') message = data.detail } catch { /* use status */ } throw new Error(message) }
  if(response.status===204) return undefined as T
  const contentType=response.headers.get('content-type')||''
  return (contentType.includes('json') ? response.json() : response.text()) as Promise<T>
}
// Pending request identifiers stay only in memory, including across an uncertain network failure.
const pendingWrites = new Map<string, Map<string,string>>()
function canonical(value:unknown):unknown {
  if(Array.isArray(value)) return value.map(canonical)
  if(value && typeof value==='object') return Object.fromEntries(Object.entries(value as Record<string,unknown>).sort(([a],[b])=>a.localeCompare(b)).map(([name,item])=>[name,canonical(item)]))
  return value
}
async function pendingWrite<T>(path:string, signature:string, perform:(id:string)=>Promise<T>):Promise<T> {
  let entries=pendingWrites.get(path)
  if(!entries){entries=new Map();pendingWrites.set(path,entries)}
  let id=entries.get(signature)
  if(!id){id=key();entries.set(signature,id)}
  const result=await perform(id)
  if(entries.get(signature)===id) entries.delete(signature)
  if(entries.size===0) pendingWrites.delete(path)
  return result
}
const post = <T,>(path:string, token:string|undefined, body:Record<string,unknown>) => pendingWrite(path,JSON.stringify(canonical(body)),id=>request<T>(path,token,{method:'POST',body:JSON.stringify({idempotency_key:id,...body})}))
function App(){
  const path = window.location.pathname
  if (path === '/start' || path.startsWith('/start/')) return <Participant />
  if (path.startsWith('/spec') || path.startsWith('/reference-spec')) return <DesignSpecGallery />
  if (path.startsWith('/prototype')) return <InterviewExperience demo />
  if (path.startsWith('/research')) return <Researcher />
  return <Participant />
}
function Header({research=false}:{research?:boolean}) { return <header className="header"><a href="/" className="brand"><span className="brand-icon"><span/></span><span>使用体验访谈<small>EXPERIENCE RESEARCH</small></span></a><div className="header-right"><span className="private"><LockKeyhole size={14}/> 本地访谈空间</span><a className="header-link" style={{marginRight: 10}} href="/">管理控制台</a><a className="header-link" href={research?'/start':'/research'}>{research?'返回访谈':'研究者入口'} <ArrowRight size={14}/></a></div></header> }

const DEFAULT_STUDY: Study = {
  study_id: 'default',
  title: '涡旋振荡器使用体验',
  purpose: '我们希望了解您的体验与看法。没有标准答案，您可以按照自己的节奏讲述。',
  consent_text: '本访谈保存文字、操作及访谈录音，用于研究分析。请等待研究说明加载后再开始。',
  retention_text: '访谈结束后，您可以随时在工作台撤回授权或申请清除所有个人数据。研究团队严格遵循学术伦理与隐私保护规范，不记录任何与研究无关的敏感隐私信息。',
  session_kind: 'pilot_deployment',
  kb_version: 'v0.5.1',
  voice_available: false
}

function Participant(){
 const voiceControls=useRef<VoiceControls|null>(null)
 const [microphoneSpectrum,setMicrophoneSpectrum]=useState<number[]>([])
 const [voiceWaiting,setVoiceWaiting]=useState(false)
 const [awaitingTranscript,setAwaitingTranscript]=useState(false)
 const [voiceTranscript,setVoiceTranscript]=useState('')
 const voiceSpeaking=useRef(false)
 const sendsInFlight=useRef(0)
 const [pendingInput,setPendingInput]=useState('')
 const [playedAction,setPlayedAction]=useState('')
 const [narrationEnabled,setNarrationEnabled]=useState(()=>localStorage.getItem('interview-mode')==='voice')
 const [speaking,setSpeaking]=useState(0)
 const [voiceConnected,setVoiceConnected]=useState(false)
 const [speechTimedOutAction,setSpeechTimedOutAction]=useState('')
 const [reviewInstance,setReviewInstance]=useState<string|null>(null)
 const [lostCorrection,setLostCorrection]=useState(false)
 const [consentAgreed,setConsentAgreed]=useState(false)
 const [consentAuthorized,setConsentAuthorized]=useState(false)
 const [study,setStudy]=useState<Study|null>(null), [creds,setCreds]=useState<Credentials|null>(()=>{try{return JSON.parse(localStorage.getItem(storageKey)||'null')}catch{return null}}), [snapshot,setSnapshot]=useState<Snapshot|null>(null), [error,setError]=useState(''), [busy,setBusy]=useState(false), [accepted,setAccepted]=useState(false), [imagesAllowed,setImagesAllowed]=useState(false), [audioProcess,setAudioProcess]=useState(false), [thirdParty,setThirdParty]=useState(false), [draft,setDraft]=useState(''), [correction,setCorrection]=useState<Event|null>(null), [tab,setTab]=useState<'conversation'|'review'|'images'|'settings'|'history'>('conversation')
 const [step, setStep] = useState<'start' | 'consent'>('start')
 const [participantId, setParticipantId] = useState('')
 const [topic, setTopic] = useState('涡旋振荡器使用体验')
 const [topicOptions,setTopicOptions]=useState(['涡旋振荡器使用体验','实验室设备使用体验'])
 const [participantError, setParticipantError] = useState('')
 const [participantInfo, setParticipantInfo] = useState<{ name?: string; organization?: string; title?: string } | null>(null)
 const [adminInfo, setAdminInfo] = useState<ConsentAdminInfo | null>(null)
 const [canCreateTopic, setCanCreateTopic] = useState(true)
 const [administeredBy, setAdministeredBy] = useState('平台管理团队')
 const [isVerifying, setIsVerifying] = useState(false)
 const initializedParticipant = useRef('')

 const verifyParticipant = async (code: string) => {
   const trimmed = code.trim()
   if (!trimmed) {
     setParticipantError('请输入受访者编号')
     return false
   }
   setIsVerifying(true)
   setParticipantError('')
   try {
     const data = await request<{
       valid: boolean
       participant_id: string
       participant_info?: { name?: string; organization?: string; title?: string }
       admin_info?: ConsentAdminInfo
       allowed_topics: string[]
       default_topic?: string
       can_create_topic: boolean
       administered_by: string
     }>(`/participants/verify/${trimmed}`)
     setParticipantInfo(data.participant_info || null)
     setAdminInfo(data.admin_info || null)
     setCanCreateTopic(data.can_create_topic)
     const adminTheme = data.admin_info?.theme_primary || DEFAULT_THEME_PRIMARY
     applyTheme(adminTheme)
     try { sessionStorage.setItem('participant_theme_primary', adminTheme) } catch { /* ignore */ }
     if (data.administered_by) setAdministeredBy(data.administered_by)
     if (data.allowed_topics) {
       const alreadyInitialized = initializedParticipant.current === trimmed
       setTopicOptions(current => alreadyInitialized && data.can_create_topic
         ? [...new Set([...data.allowed_topics, ...current])]
         : data.allowed_topics)
       if (!alreadyInitialized) {
         setTopic(current => data.default_topic && data.allowed_topics.includes(data.default_topic!)
           ? data.default_topic!
           : data.allowed_topics.includes(current) ? current : (data.allowed_topics[0] ?? ''))
       }
     }
     initializedParticipant.current = trimmed
     return true
   } catch (e) {
     setParticipantError(e instanceof Error ? e.message : '未找到受访者编号')
     return false
   } finally {
     setIsVerifying(false)
   }
 }

 const handleNextFromStart = async () => {
   const ok = await verifyParticipant(participantId)
   if (ok) {
     setStep('consent')
   }
 }

 useEffect(() => {
   try {
     const params = new URLSearchParams(window.location.search)
    const codeFromUrl = params.get('participant_id')
     if (codeFromUrl && !participantId) {
       setParticipantId(codeFromUrl.trim())
     }
   } catch { /* ignore */ }
 }, [])

 useEffect(() => {
   const studyTheme = (snapshot?.study as Record<string, unknown> | undefined)?.theme_primary as string | undefined
   if (studyTheme) {
     applyTheme(studyTheme)
     try { sessionStorage.setItem('participant_theme_primary', studyTheme) } catch { /* ignore */ }
   }
 }, [snapshot?.study])

 useEffect(() => {
   if (participantId.length === 8 && /^\d+$/.test(participantId)) {
     void verifyParticipant(participantId)
   }
 }, [participantId])

 useEffect(()=>{
   request<{items:{title:string}[]}>('/interview-topics')
     .then(data=>{
       if (!initializedParticipant.current) {
         setTopicOptions(current=>[...new Set([...current,...data.items.map(item=>item.title)])])
       }
     }).catch(()=>{})
 },[])
 const [interviewMode, setInterviewMode] = useState<'voice' | 'text'>(()=>localStorage.getItem('interview-mode')==='voice'?'voice':'text')
 const [skippingTopic, setSkippingTopic] = useState(false)
 const [reconnecting,setReconnecting]=useState(false)
 const reconnectingRef=useRef(false)
 const disconnectedRef=useRef(false)
 const existingSessionRef=useRef(!!creds)
 const bottom=useRef<HTMLDivElement>(null), input=useRef<HTMLTextAreaElement>(null), submittedCards=useRef(new Set<string>())
 useEffect(()=>{request<Study>('/studies/current').then(setStudy).catch(()=>setError('无法加载访谈说明，请确认 API 已启动后刷新页面。'))},[])
 const updateDraft=(value:string)=>{setDraft(value);if(creds)localStorage.setItem(draftKey(creds.session_id),value)}
 const startCorrection=(event:Event)=>{setCorrection(event);setLostCorrection(false);if(creds)localStorage.setItem(correctionKey(creds.session_id),event.event_id);updateDraft(String(event.payload.text||''))}
 const clearCorrection=()=>{setCorrection(null);setLostCorrection(false);if(creds)localStorage.removeItem(correctionKey(creds.session_id))}
 const reconnect=async(resumeGreeting=false)=>{
   if(!creds||reconnectingRef.current)return
   reconnectingRef.current=true;setReconnecting(true)
   const path=`/sessions/${creds.session_id}`
   try {
     let next=await request<Snapshot>(path,creds.token)
     setSnapshot(next)
     const correctionId=localStorage.getItem(correctionKey(creds.session_id))
     if(correctionId){const target=next.events.find(e=>e.event_id===correctionId&&['participant.utterance.final','participant.utterance.corrected'].includes(e.event_type));const superseded=next.events.some(e=>e.event_type==='participant.utterance.corrected'&&e.payload.correction_of===correctionId);setCorrection(target&&!superseded?target:null);setLostCorrection(!target||superseded)}
     if(next.status==='active' && next.consent?.accepted){
       const pending=readPending(creds.session_id)
       if(pending){
         next=await request<Snapshot>(path+'/messages',creds.token,{method:'POST',body:JSON.stringify({idempotency_key:pending.id,...pending.body})})
         if(readPending(creds.session_id)?.id===pending.id)localStorage.removeItem(messageKey(creds.session_id))
         setDraft(current=>{if(current.trim()!==pending.body.text)return current;localStorage.removeItem(draftKey(creds.session_id));return ''})
         if(pending.body.correction_of){localStorage.removeItem(correctionKey(creds.session_id));setCorrection(null);setLostCorrection(false)}
         setSnapshot(next)
       }
       next=await request<Snapshot>(path+'/recover',creds.token,{method:'POST',body:JSON.stringify({resume_greeting:resumeGreeting&&!pending})})
       setSnapshot(next)
       if(next.recovery_processing)window.setTimeout(()=>void reconnect(),2000)
     }
     disconnectedRef.current=false;setError('')
   } catch {disconnectedRef.current=true;setError('连接中断，您的会话和未发送内容已保留。请检查网络后重试。')}
   finally{reconnectingRef.current=false;setReconnecting(false)}
 }
 useEffect(()=>{if(!creds)return;setDraft(localStorage.getItem(draftKey(creds.session_id))||'');void reconnect(existingSessionRef.current);existingSessionRef.current=true;const online=()=>{if(disconnectedRef.current)void reconnect(true)};window.addEventListener('online',online);return()=>window.removeEventListener('online',online)},[creds])
 useEffect(()=>{bottom.current?.scrollIntoView({behavior:'smooth'})},[snapshot?.events.length])
 useEffect(()=>{if(!creds)return;const timer=window.setInterval(()=>{request<Snapshot>(`/sessions/${creds.session_id}`,creds.token).then(next=>{setSnapshot(current=>current && current.events.length>next.events.length?current:next);if(disconnectedRef.current)void reconnect(true)}).catch(()=>{disconnectedRef.current=true;setError('连接中断，您的会话和未发送内容已保留。请检查网络后重试。')})},5000);return()=>window.clearInterval(timer)},[creds])
 const handleReturnHome = () => {
    localStorage.removeItem(storageKey)
    try { sessionStorage.removeItem('participant_theme_primary') } catch { /* ignore */ }
    applyTheme(DEFAULT_THEME_PRIMARY)
    setCreds(null)
    setSnapshot(null)
    setStep('start')
    setTab('conversation')
    setDraft('')
    setCorrection(null)
    setLostCorrection(false)
  }
  useEffect(() => {
    if (snapshot?.status === 'ended') {
      void voiceControls.current?.flush()
    }
  }, [snapshot?.status])
 const run=async(fn:()=>Promise<Snapshot>)=>{setBusy(true);setError('');try{const next=await fn();if(localStorage.getItem(storageKey))setSnapshot(next)}catch(e){setError(e instanceof Error?e.message:'请求失败')}finally{setBusy(false)}}
 const base=creds?`/sessions/${creds.session_id}`:''
 const control = (action: string) => creds && run(async () => {
    if (action === 'pause' || action === 'end') await voiceControls.current?.flush()
    const next = await post<Snapshot>(base + '/control', creds.token, { action })
    if (action === 'resume') {
      await reconnect()
      return request<Snapshot>(base, creds.token)
    }
    return next
  })
 const handleSkip = async () => {
   setSkippingTopic(true)
   try {
     await control('skip')
   } catch (e) {
     setSkippingTopic(false)
     setError(e instanceof Error ? e.message : '跳过本轮失败')
   }
 }
 useEffect(() => {
   if (skippingTopic && snapshot) {
     const lastSkip = [...snapshot.events].reverse().find(e => e.event_type === 'card.selected' && e.payload?.control === 'skip')
     if (lastSkip) {
       const newerAssistant = [...snapshot.events].reverse().find(e => e.event_type === 'assistant.question.approved' && snapshot.events.indexOf(e) > snapshot.events.indexOf(lastSkip))
       if (newerAssistant) {
         setSkippingTopic(false)
       }
     }
   }
 }, [snapshot?.events, skippingTopic])
 useEffect(() => {
   const latest = [...(snapshot?.events || [])].reverse().find(e => e.event_type === 'assistant.question.approved')
   if (!latest?.event_id || !voiceConnected || !narrationEnabled) return
   if (playedAction === latest.event_id) return
   const timer = window.setTimeout(() => {
     setSpeechTimedOutAction(latest.event_id)
   }, 7000)
   return () => clearTimeout(timer)
 }, [snapshot?.events, playedAction, voiceConnected, narrationEnabled])
 const send=async(text=draft)=>{
   if(!creds||!text.trim()||lostCorrection)return
   const content=text.trim(), edit=correction
   if(!edit&&readPending(creds.session_id))return
   const pending:PendingMessage={id:key(),body:{text:content,...(edit?{correction_of:edit.event_id}:{})}}
   if(!edit)localStorage.setItem(messageKey(creds.session_id),JSON.stringify(pending))
   sendsInFlight.current++;setBusy(true);setPendingInput(content);setError('')
   try{
     const body=JSON.stringify({idempotency_key:pending.id,...pending.body})
     const next=edit?await pendingWrite<Snapshot>(base+'/messages',JSON.stringify(pending.body),id=>request<Snapshot>(base+'/messages',creds.token,{method:'POST',body:JSON.stringify({idempotency_key:id,...pending.body})})):await request<Snapshot>(base+'/messages',creds.token,{method:'POST',body})
     if(!edit&&readPending(creds.session_id)?.id===pending.id)localStorage.removeItem(messageKey(creds.session_id))
     setSnapshot(current=>current&&current.events.length>next.events.length?current:next)
     setDraft(current=>{if(current.trim()!==content)return current;localStorage.removeItem(draftKey(creds.session_id));return ''})
     if(edit)clearCorrection();setTab('conversation')
   }catch{disconnectedRef.current=true;setError('消息尚未确认，内容已保留。请检查网络后重试连接。')}
   finally{sendsInFlight.current--;if(!sendsInFlight.current){setBusy(false);setPendingInput('')}}
 }
 const selectCard=async(card:Card,choice:string)=>{if(!creds||submittedCards.current.has(card.card_id))return;submittedCards.current.add(card.card_id);setBusy(true);setError('');try{setSnapshot(await post<Snapshot>(base+'/cards/select',creds.token,{card_id:card.card_id,choice}))}catch(e){submittedCards.current.delete(card.card_id);setError(e instanceof Error?e.message:'选择失败，请重试')}finally{setBusy(false)}}
 const remove=async()=>{if(!creds||!window.confirm('确定删除此会话及其关联数据吗？此操作无法撤销。'))return;setBusy(true);try{await request(base,creds.token,{method:'DELETE'});for(const path of pendingWrites.keys())if(path.startsWith(base+'/'))pendingWrites.delete(path);snapshot?.components.forEach(c=>localStorage.removeItem(`component-draft:${c.component_instance_id}`));localStorage.removeItem(storageKey);localStorage.removeItem(draftKey(creds.session_id));localStorage.removeItem(messageKey(creds.session_id));localStorage.removeItem(correctionKey(creds.session_id));setCreds(null);setSnapshot(null);try{sessionStorage.removeItem('participant_theme_primary')}catch{}applyTheme(DEFAULT_THEME_PRIMARY);setError('会话已删除。')}catch(e){setError(e instanceof Error?e.message:'删除失败')}finally{setBusy(false)}}
 const supersededAssistantIds = new Set<string>()
 if (snapshot?.events) {
   const correctionEvents = snapshot.events.filter(e => e.event_type === 'participant.utterance.corrected')
   for (const ce of correctionEvents) {
     const origId = ce.payload?.correction_of
     if (origId) {
       const origIdx = snapshot.events.findIndex(e => e.event_id === origId)
       const corrIdx = snapshot.events.indexOf(ce)
       if (origIdx !== -1 && corrIdx > origIdx) {
         for (let i = origIdx + 1; i < corrIdx; i++) {
           if (snapshot.events[i].event_type === 'assistant.question.approved') {
             supersededAssistantIds.add(snapshot.events[i].event_id)
           }
         }
       }
     }
   }
   if (correction) {
     const editIdx = snapshot.events.findIndex(e => e.event_id === correction.event_id)
     if (editIdx !== -1) {
       for (let i = editIdx + 1; i < snapshot.events.length; i++) {
         if (snapshot.events[i].event_type === 'assistant.question.approved') {
           supersededAssistantIds.add(snapshot.events[i].event_id)
         }
       }
     }
   }
 }
 const messages=snapshot?.events.filter(e=>['participant.utterance.final','participant.utterance.corrected','assistant.question.approved','session.handoff'].includes(e.event_type)&&!supersededAssistantIds.has(e.event_id))||[]
 const consented=!!snapshot?.consent?.accepted
 const consentEvents=snapshot?.events.filter(e=>e.event_type==='consent.recorded')||[]
 const refused=!consented&&consentEvents.some(e=>e.payload.accepted===false)
 const withdrew=refused&&consentEvents.some(e=>e.payload.accepted===true)
 const correctedIds=new Set(messages.filter(e=>e.event_type==='participant.utterance.corrected').map(e=>String(e.payload.correction_of||'')))
 const isPaused=snapshot?.status==='paused'; const ended=snapshot?.status==='ended'
 const activeCard=snapshot?.cards.find(card=>card.card_id===snapshot.active_card_id)
 const activeComponent=snapshot?.components?.find(component=>component.component_instance_id===(reviewInstance||snapshot.active_component_id))
 const componentAction=async(component:ComponentInstance,action:ComponentAction)=>{
   if(!creds)return
   if(action.status!=='rendered')setBusy(true)
   try{setSnapshot(await post<Snapshot>(`${base}/components/${component.component_instance_id}/actions`,creds.token,action))}
   catch(e){setError(e instanceof Error?e.message:'组件操作失败');throw e}
   finally{if(action.status!=='rendered')setBusy(false)}
 }
 const handleSkipComponent=async()=>{
   if(reviewInstance){
     setReviewInstance(null)
     return
   }
   if(activeComponent&&!ended){
     localStorage.removeItem(`component-draft:${activeComponent.component_instance_id}`)
     try{
       await componentAction(activeComponent,{component_version:activeComponent.component_version,status:'skipped'})
     }catch{
       // componentAction already sets error state
     }
     return
   }
   if(activeCard&&!ended){
     await handleSkip()
   }
 }

 const lastSkip = [...(snapshot?.events || [])].reverse().find(e => e.event_type === 'card.selected' && e.payload?.control === 'skip')
 const lastSkipIdx = lastSkip ? (snapshot?.events.indexOf(lastSkip) ?? -1) : -1
 const rawLatestParticipant=[...messages].reverse().find(e=>e.actor==='participant'&&!correctedIds.has(e.event_id))
 const latestParticipant = (rawLatestParticipant && lastSkipIdx !== -1 && (snapshot?.events.indexOf(rawLatestParticipant) ?? -1) < lastSkipIdx) ? undefined : rawLatestParticipant
 const latestAssistant=[...messages].reverse().find(e=>e.event_type==='assistant.question.approved')
 const listeningDecision=snapshot?.events.some(e=>e.event_type==='interview.decision'&&e.payload.decision==='NO_INTERVENTION'&&snapshot.events.indexOf(e)>snapshot.events.indexOf(latestParticipant!))
 const awaitingAssistant=!!snapshot?.recovery_processing||!!latestParticipant&&!listeningDecision&&(!latestAssistant||messages.indexOf(latestParticipant)>messages.indexOf(latestAssistant))&&!!snapshot?.events.some(e=>e.event_type==='decision.requested'&&snapshot.events.indexOf(e)>snapshot.events.indexOf(latestParticipant))
 const reviewPanel=snapshot?<div className="panel-content"><div className="panel-title"><div><h3>确认是否忠于您的意思</h3><p>这些是待核对的表述。确认只表示符合您的自述，并不代表客观事实已验证。</p></div></div>{snapshot.components?.filter(c=>c.component_id==='C06').map(c=>{const latest=[...c.actions].reverse().find(a=>a.status==='submitted');return latest?<div className="claim" key={c.component_instance_id}><p>{latest.data?.text}</p><span>{latest.data?.review_status==='confirmed'?'已确认符合自述':latest.data?.review_status==='rejected'?'不符合':'不确定'}</span><button className="secondary" disabled={busy||isPaused||ended} onClick={()=>{setReviewInstance(c.component_instance_id);setTab('conversation')}}>更正核对结果</button></div>:null})}{snapshot.components?.filter(c=>!['C03','C06','C12'].includes(c.component_id)&&c.actions.some(a=>a.status==='submitted')).map(c=><div className="claim" key={c.component_instance_id}><p>{c.component_id}</p><button className="secondary" disabled={busy||isPaused||ended} onClick={()=>{setReviewInstance(c.component_instance_id);setTab('conversation')}}>更正组件结果</button></div>)}{snapshot.claims.length===0?<div className="empty"><ClipboardList size={28}/><strong>暂时没有待确认的命题</strong></div>:snapshot.claims.map(c=><div className="claim" key={c.claim_id}><div className="claim-top"><span>{c.evidence_level==='L2_hypothesis'?'原因解释（尚未验证）':'表述'} · {c.claim_status==='proposed'?'待确认':c.claim_status==='confirmed'?'已确认':c.claim_status==='rejected'?'不符合':'不确定'}</span><small>来源：{c.evidence_event_ids.map(id=>id.slice(0,8)).join('、')||'无'}</small></div><p>{c.text}</p>{c.claim_status==='proposed'&&<div className="claim-actions">{([['confirmed','符合我的意思'],['rejected','不符合'],['uncertain','不确定']] as const).map(([status,label])=><button key={status} className={status==='confirmed'?'secondary accent':'secondary'} disabled={busy} onClick={()=>creds&&run(()=>post(`${base}/claims/${c.claim_id}/review`,creds.token,{status}))}>{label}</button>)}</div>}</div>)}</div>:null

 if(snapshot&&creds&&consented){
   const speechReturned=snapshot.events.some(e=>e.event_type==='assistant.speech.completed'&&e.payload.action_id===latestAssistant?.event_id)
   const speechTimedOut=speechTimedOutAction===latestAssistant?.event_id
   const speechPending=voiceConnected&&narrationEnabled&&!!study?.voice_available&&!error&&!!latestAssistant&&playedAction!==latestAssistant.event_id&&!speechReturned&&!speechTimedOut&&(!latestParticipant||messages.indexOf(latestAssistant)>messages.indexOf(latestParticipant))
   const previousAssistant=[...messages].reverse().find(e=>e.event_type==='assistant.question.approved'&&e.event_id!==latestAssistant?.event_id)
   const dispatchIdx = activeComponent?.dispatch_event_id ? snapshot.events.findIndex(e => e.event_id === activeComponent.dispatch_event_id) : -1
   const latestAssistantIdx = latestAssistant ? snapshot.events.indexOf(latestAssistant) : -1
   const latestParticipantIdx = latestParticipant ? snapshot.events.indexOf(latestParticipant) : -1
   const assistantBelongsToComponent = !!latestAssistant && (
     (Boolean(activeComponent?.decision_id) && latestAssistant.payload.decision_id === activeComponent?.decision_id) ||
     (dispatchIdx !== -1 && latestAssistantIdx >= dispatchIdx) ||
     (latestParticipantIdx !== -1 && latestAssistantIdx > latestParticipantIdx)
   )
   const suppressStaleComponentAssistant = !!activeComponent && !ended && !snapshot.handoff && !assistantBelongsToComponent
   const panel=tab==='review'?{title:'表述确认',content:reviewPanel}:tab==='images'?{title:'图片',content:<Images snapshot={snapshot} creds={creds} base={base} run={run} busy={busy}/>} :tab==='settings'?{title:'授权设置',content:<ConsentSettings key={JSON.stringify(snapshot.consent)} snapshot={snapshot} creds={creds} base={base} run={run} busy={busy}/>} :tab==='history'?{title:'对话记录',content:<div className="conversation">{messages.map(e=><Message key={e.event_id} event={e} corrected={correctedIds.has(e.event_id)} disabled={isPaused||ended||busy} onCorrect={()=>{startCorrection(e);setTab('conversation')}}/>)}</div>}:null
   return <InterviewExperience
     title={snapshot.study.title}
     voiceAvailable={study?.voice_available}
     initialMode={interviewMode}
     narrationEnabled={narrationEnabled} onNarrationToggle={()=>setNarrationEnabled(value=>!value)}
     voice={<VoicePanel ref={voiceControls} sessionId={creds.session_id} token={creds.token} playbackEnabled={narrationEnabled} actionId={latestAssistant?.event_id} onPlaybackStarted={setPlayedAction} enabled={!isPaused&&!ended&&!!snapshot.consent?.audio_processing} recording={!!snapshot.consent?.audio_storage} initialConnect={interviewMode==='voice'&&!snapshot.handoff} onConnected={setVoiceConnected} onLevel={setSpeaking} onSpectrum={setMicrophoneSpectrum} onWaiting={setVoiceWaiting} onTranscript={text=>{setVoiceTranscript(text);setAwaitingTranscript(false);setVoiceWaiting(true)}} onSpeechActivity={active=>{if(active){voiceSpeaking.current=true;setAwaitingTranscript(false);setVoiceTranscript('')}else if(voiceSpeaking.current){voiceSpeaking.current=false;setAwaitingTranscript(true)}}} onRefresh={()=>request<Snapshot>(base,creds.token).then(next=>{setSnapshot(next);const last=[...next.events].reverse().find(e=>['assistant.question.approved','participant.utterance.final','participant.utterance.corrected'].includes(e.event_type));if(last?.event_type==='assistant.question.approved'){setVoiceTranscript('');setAwaitingTranscript(false)}}).catch(()=>{})} onError={setError}/>}
     voiceConnected={voiceConnected} onVoiceToggle={()=>{
       if(study?.voice_available && !snapshot.consent?.audio_processing){
         void run(async ()=>{
           const next = await post<Snapshot>(`/sessions/${creds.session_id}/consent`, creds.token, {
             ...snapshot.consent,
             accepted: true,
             audio_processing: true,
             audio_storage: true,
           })
           setInterviewMode('voice')
           setNarrationEnabled(true)
           localStorage.setItem('interview-mode', 'voice')
           return next
         })
         return
       }
       voiceControls.current?.toggle()
     }} speakingLevel={speaking} microphoneSpectrum={microphoneSpectrum} events={snapshot.events}
     skippingTopic={skippingTopic}
     transcript={skippingTopic ? '' : (latestParticipant?String(latestParticipant.payload.text||''):'')}
     awaitingTranscript={voiceConnected&&awaitingTranscript&&!voiceWaiting&&!awaitingAssistant}
     awaitingAssistant={skippingTopic || awaitingAssistant || speechPending}
     pendingTranscript={skippingTopic ? '' : (voiceTranscript||pendingInput)}
     assistant={skippingTopic || suppressStaleComponentAssistant ? '' : (snapshot.handoff?'研究者已接管，自动提问暂停。您可以继续用文字交流。':String(((speechPending?previousAssistant:latestAssistant)?.payload.action as {question?:string}|undefined)?.question||(!speechPending?snapshot.next_action?.question:'')||''))}
     topics={snapshot.topic_summaries?.map(item=>({title:item.topic,summary:item.summary}))||[]}
     draft={draft} onDraft={updateDraft} onSend={()=>send()} correction={!!correction||lostCorrection}
     onCorrect={latestParticipant||pendingInput||voiceTranscript?async()=>{
       if(busy||voiceWaiting){
         try{const next=await request<Snapshot>(base,creds.token);setSnapshot(current=>current&&current.events.length>next.events.length?current:next);const corrected=new Set(next.events.filter(e=>e.event_type==='participant.utterance.corrected').map(e=>e.payload.correction_of));const target=[...next.events].reverse().find(e=>['participant.utterance.final','participant.utterance.corrected'].includes(e.event_type)&&!corrected.has(e.event_id));if(target)startCorrection(target)}catch{setError('无法加载回答，请重试。')}
       }else if(latestParticipant)startCorrection(latestParticipant)
     }:undefined}
     onSkip={handleSkip} onSkipComponent={handleSkipComponent} onPause={()=>control(isPaused?'resume':'pause')} onExit={()=>control('end')} onHome={handleReturnHome}
     busy={busy||voiceWaiting||reconnecting} paused={isPaused} ended={ended} error={error} onClearError={()=>setError('')}
     actions={[
       {label:reconnecting?'正在连接…':'重试连接',disabled:reconnecting||busy,action:()=>void reconnect(disconnectedRef.current)},
       {label:'对话',action:()=>setTab('history')},
       {label:'表述确认',action:()=>setTab('review')},
       {label:'图片',action:()=>setTab('images')},
       {label:'授权设置',action:()=>setTab('settings')},
       ...(messages.some(e=>e.actor==='participant')?[{label:'请求辅助选项',disabled:busy||isPaused||ended||snapshot.handoff,action:()=>control('request_aids')}]:[]),
       {label:'不知道',disabled:busy||isPaused||ended||!!correction||!!draft.trim(),action:()=>send('不知道')},
       ...(correction||lostCorrection?[{label:'取消纠正',action:()=>{clearCorrection();updateDraft('')}}]:[]),
       {label:'删除会话',disabled:busy,action:remove},
     ]}
     auxiliary={skippingTopic ? undefined : (activeComponent&&!ended?<LiveComponent key={activeComponent.component_instance_id} component={activeComponent} quotes={snapshot.events.filter(e=>activeComponent.source_event_ids.includes(e.event_id)&&e.actor==='participant').map(e=>String(e.payload.text||''))} base={base} token={creds.token} images={snapshot.images} uploadImage={async file=>{const form=new FormData();form.set('file',file);form.set('idempotency_key',key());const next=await request<Snapshot>(base+'/images/upload',creds.token,{method:'POST',body:form});setSnapshot(next);const asset=next.images[next.images.length-1];if(!asset)throw Error('上传后未收到图片');return asset.asset_id}} disabled={busy||isPaused||snapshot.handoff} onAction={action=>componentAction(activeComponent,action)} revision={!!reviewInstance} onReturn={()=>setReviewInstance(null)}>{activeCard&&<><h1>{(typeof activeComponent.config?.title === 'string' && activeComponent.config.title.trim()) || '想从哪一点继续？'}</h1>{((typeof activeComponent.config?.prompt === 'string' && activeComponent.config.prompt.trim()) || activeCard.prompt)&&<p className="canvas-subtitle">{(typeof activeComponent.config?.prompt === 'string' && activeComponent.config.prompt.trim()) || activeCard.prompt}</p>}<TopicCards key={activeCard.card_id} choices={activeCard.choices} onSelect={choice=>selectCard(activeCard,choice)} disabled={busy||isPaused||submittedCards.current.has(activeCard.card_id)}/><CanvasActions><div className="aid-actions"><button onClick={()=>document.querySelector<HTMLTextAreaElement>('.dock-input-row textarea')?.focus()}>直接说</button></div></CanvasActions></>}</LiveComponent>:activeCard&&!ended?<section aria-label="话题回顾"><h1>想从哪一点继续？</h1><p className="canvas-subtitle">{activeCard.prompt}</p><TopicCards key={activeCard.card_id} choices={activeCard.choices} onSelect={choice=>selectCard(activeCard,choice)} disabled={busy||isPaused||submittedCards.current.has(activeCard.card_id)}/><div className="aid-actions"></div></section>:undefined)}
     panel={panel} onClosePanel={()=>setTab('conversation')}/>
 }

 const handleStartFromConsent = async (selectedMode: 'voice' | 'text', consent: { image_upload: boolean; third_party_model: boolean; audio_processing: boolean }) => {
   setInterviewMode(selectedMode)
   setNarrationEnabled(selectedMode==='voice');setPlayedAction('')
   localStorage.setItem('interview-mode',selectedMode)
   setBusy(true)
   setError('')
   try {
     const c = creds || await post<Credentials & { theme_primary?: string }>('/sessions', undefined, { participant_id: participantId, topic: topic || undefined })
     localStorage.setItem(storageKey, JSON.stringify(c))
     setCreds(c)
     if (c.theme_primary) {
       applyTheme(c.theme_primary)
       try { sessionStorage.setItem('participant_theme_primary', c.theme_primary) } catch { /* ignore */ }
     }
     const next = await post<Snapshot>(`/sessions/${c.session_id}/consent`, c.token, {
       accepted: true,
       audio_processing: consent.audio_processing,
       audio_storage: selectedMode === 'voice' && consent.audio_processing,
       image_upload: consent.image_upload,
       third_party_model: consent.third_party_model,
     })
     setSnapshot(next)
   } catch (e) {
     setError(e instanceof Error ? e.message : '启动访谈失败')
   } finally {
     setBusy(false)
   }
 }

 if (creds && snapshot && refused) {
   return (
     <main className="shell">
       <section className="consent-card">
         <div className="eyebrow"><span className="dot"/> 您的选择已记录</div>
         <h1>{withdrew?'已撤回研究同意':'已拒绝参与'}</h1>
         <p className="intro">{withdrew?'研究者将停止读取和分析已保存的访谈内容。您可以删除此会话及其关联数据。':'您不需要参与访谈。您可以关闭页面，或删除本会话。'}</p>
         <button className="secondary danger" onClick={remove} disabled={busy}><Trash2 size={16}/> 删除会话</button>
       </section>
     </main>
   )
 }

 if(creds&&!snapshot)return <main className="shell"><section className="consent-card"><h1>继续访谈</h1><p className="intro">{error||'正在连接上次的访谈…'}</p><button className="secondary" disabled={reconnecting} onClick={()=>void reconnect(disconnectedRef.current)}>重试连接</button></section></main>

 return (
   <div className="vivid-viewport">
     {error && (
       <div className="alert" role="alert" style={{ maxWidth: 414, width: '100%', marginBottom: 12 }}>
         <CircleHelp size={17} />{error}
         <button onClick={() => setError('')} aria-label="关闭提示"><X size={16} /></button>
       </div>
     )}

     {step === 'start' ? (
       <StartScreen
         topics={topicOptions}
         participantId={participantId}
         onParticipantIdChange={setParticipantId}
         topic={topic}
         onTopicChange={setTopic}
         onAddTopic={created => setTopicOptions(current => [...new Set([...current, created])])}
         onNext={handleNextFromStart}
         canCreateTopic={canCreateTopic}
         participantError={participantError}
         participantInfo={participantInfo}
         isVerifying={isVerifying}
       />
     ) : (
       <ConsentScreen
         topic={topic}
         participantId={participantId}
         administeredBy={administeredBy}
         participantInfo={participantInfo}
         adminInfo={adminInfo}
         study={study}
         busy={busy}
         initialMode={interviewMode}
         agreed={consentAgreed}
         onAgreedChange={setConsentAgreed}
         authorized={consentAuthorized}
         onAuthorizedChange={setConsentAuthorized}
         onBack={() => setStep('start')}
         onStartInterview={handleStartFromConsent}
       />
     )}


   </div>
 )
}
function Message({event,onCorrect,disabled,corrected}:{event:Event;onCorrect:()=>void;disabled:boolean;corrected:boolean}){const participant=event.actor==='participant'; const action=event.payload.action as {question?:string}|undefined; const text=String(event.payload.text||event.payload.question||action?.question||event.payload.message||'');if(!text)return null;return <div className={'bubble-row '+(participant?'user-row':'')} >{!participant&&<div className="avatar">✳</div>}<div className={'bubble '+(participant?'user':'assistant')}><span className="bubble-label">{participant?'您':event.actor==='researcher'?'研究者':'主持人'}{event.event_type==='participant.utterance.corrected'?' · 更正':''}</span><div>{text}</div>{participant&&<button className="correct" onClick={onCorrect} disabled={disabled||corrected}>{corrected?'已更正':'纠正这条回答'}</button>}</div></div>}
function ConsentSettings({snapshot,creds,base,run,busy}:{snapshot:Snapshot;creds:Credentials;base:string;run:(fn:()=>Promise<Snapshot>)=>Promise<void>;busy:boolean}){
 const original=snapshot.consent||{}
 const [third,setThird]=useState(!!original.third_party_model),[images,setImages]=useState(!!original.image_upload),[audio,setAudio]=useState(!!original.audio_processing),[audioStorage,setAudioStorage]=useState(!!original.audio_storage)
 const ended=snapshot.status==='ended'
 const save=()=>run(()=>post(base+'/consent',creds.token,{accepted:true,third_party_model:third,image_upload:images,audio_processing:audio||audioStorage,audio_storage:audioStorage}))
 const withdraw=()=>{if(window.confirm('撤回研究同意后，研究者将停止读取和分析已保存的访谈内容。您仍可删除会话。确定撤回吗？'))run(()=>post(base+'/consent',creds.token,{accepted:false,third_party_model:false,image_upload:false,audio_processing:false,audio_storage:false}))}
 return <div className="panel-content consent-settings"><div className="panel-title"><h3>授权设置</h3><p>您可以调整可选授权。撤回研究同意后，研究者将停止读取和分析已保存的内容；您仍可删除会话。</p>{ended&&<p>访谈已结束，您可以收窄现有授权。</p>}</div><label className="check-row"><input type="checkbox" checked={third} disabled={busy||(ended&&!original.third_party_model)} onChange={e=>setThird(e.target.checked)}/><span>允许研究者配置的第三方模型处理本次访谈文字</span></label><label className="check-row"><input type="checkbox" checked={images} disabled={busy||(ended&&!original.image_upload)} onChange={e=>setImages(e.target.checked)}/><span>允许我主动上传图片或视频用于本次访谈</span></label><label className="check-row"><input type="checkbox" checked={audio} disabled={busy||(ended&&!original.audio_processing)} onChange={e=>{setAudio(e.target.checked);if(!e.target.checked)setAudioStorage(false)}}/><span>允许处理访谈语音</span></label><label className="check-row"><input type="checkbox" checked={audioStorage} disabled={busy||(ended&&!original.audio_storage)} onChange={e=>{setAudioStorage(e.target.checked);if(e.target.checked)setAudio(true)}}/><span>允许保存访谈录音及音频素材</span></label><div className="consent-actions"><button className="primary" onClick={save} disabled={busy}>保存授权</button><button className="secondary danger" onClick={withdraw} disabled={busy}>撤回研究同意</button></div></div>
}

function Images({snapshot,creds,base,run,busy}:{snapshot:Snapshot;creds:Credentials|null;base:string;run:(fn:()=>Promise<Snapshot>)=>Promise<void>;busy:boolean}) { const [selected,setSelected]=useState<string>(''),[url,setUrl]=useState(''),[point,setPoint]=useState<{x:number;y:number}|null>(null),[description,setDescription]=useState(''),[zoom,setZoom]=useState(1);const allowed=!!snapshot.consent?.image_upload
 useEffect(()=>{if(!selected||!creds)return;let object='';fetch('/api'+base+'/images/'+selected,{headers:{Authorization:`Bearer ${creds.token}`}}).then(r=>{if(!r.ok)throw Error('image');return r.blob()}).then(b=>{object=URL.createObjectURL(b);setUrl(object)}).catch(()=>setUrl(''));return()=>{if(object)URL.revokeObjectURL(object);setUrl('')}},[selected,base,creds])
 const upload=(file:File|undefined)=>{if(!file||!creds)return;run(async()=>{const hash=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());const signature=Array.from(new Uint8Array(hash),byte=>byte.toString(16).padStart(2,'0')).join('');const path=base+'/images/upload';return pendingWrite(path,signature,id=>{const form=new FormData();form.set('file',file);form.set('idempotency_key',id);return request<Snapshot>(path,creds.token,{method:'POST',body:form})})})}
 return <div className="panel-content">{creds&&snapshot.status==="active"&&<KnowledgeGallery base={base} token={creds.token}/>} <div className="panel-title"><h3>图片辅助说明</h3><p>图片完全可选。请只上传有权分享的图片，避免包含人员或敏感实验信息。</p></div>{allowed?<label className="upload"><ImagePlus size={22}/><strong>选择图片</strong><span>JPEG、PNG 或 WebP；大小限制以服务端提示为准</span><input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={e=>{upload(e.target.files?.[0]);e.target.value=''}}/></label>:<div className="inline-note">您未授权图片上传。无需提供图片也可以继续访谈。</div>}<div className="image-list">{snapshot.images.map(a=><button key={a.asset_id} className={selected===a.asset_id?'selected':''} onClick={()=>{setSelected(a.asset_id);setPoint(null)}}>图片 {a.asset_id.slice(0,8)}</button>)}</div>{selected&&<div className="image-detail"><div className="image-tools"><span>点击图片标记位置，随后提交说明</span><label>缩放 <input type="range" min="1" max="3" step="0.25" value={zoom} onChange={e=>setZoom(Number(e.target.value))}/></label><button className="text-button danger" onClick={()=>{if(creds&&window.confirm('删除这张图片？')){run(()=>request(base+'/images/'+selected,creds.token,{method:'DELETE'}));setSelected('')}}}><Trash2 size={15}/> 删除图片</button></div><div className="image-scroll">{url&&<div className="image-wrap" style={{width:`${zoom*100}%`}} onClick={e=>{const r=e.currentTarget.getBoundingClientRect();setPoint({x:Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),y:Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))})}}><img src={url} alt="待指认的上传图片"/>{point&&<span className="marker" style={{left:`${point.x*100}%`,top:`${point.y*100}%`}}/>}</div>}</div><input className="field" value={description} onChange={e=>setDescription(e.target.value)} placeholder="可选：描述您指的位置"/><button className="primary" disabled={!point||busy} onClick={()=>{if(creds&&point){run(()=>post(`${base}/images/${selected}/reference`,creds.token,{...point,width:0,height:0,description}));setPoint(null);setDescription('')}}}>提交指认</button></div>}</div>
}
function download(content:string,name:string,type:string){const url=URL.createObjectURL(new Blob([content],{type:type+';charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=name;a.click();URL.revokeObjectURL(url)}
function Researcher(){const [token,setToken]=useState(''),[authenticated,setAuthenticated]=useState(false),[sessions,setSessions]=useState<Snapshot[]>([]),[selected,setSelected]=useState<Snapshot|null>(null),[view,setView]=useState<'events'|'record'|'report'|'knowledge'|'study'>('events'),[report,setReport]=useState(''),[knowledge,setKnowledge]=useState<unknown[]>([]),[error,setError]=useState(''),[busy,setBusy]=useState(false),[handoffMessage,setHandoffMessage]=useState('');
 const load=async()=>{setBusy(true);setError('');try{const data=await request<{sessions:Snapshot[]}>('/research/sessions',token);setSessions(data.sessions);setAuthenticated(true)}catch(e){setError(e instanceof Error?e.message:'读取失败')}finally{setBusy(false)}}
 const open=async(id:string)=>{setBusy(true);setError('');try{setSelected(await request<Snapshot>('/research/sessions/'+id,token));setView('events')}catch(e){setError(e instanceof Error?e.message:'读取失败')}finally{setBusy(false)}}
 const showReport=async()=>{if(!selected)return;try{const text=await request<string>(`/research/sessions/${selected.session_id}/report?format=markdown`,token);setReport(typeof text==='string'?text:JSON.stringify(text,null,2));setView('report')}catch(e){setError(e instanceof Error?e.message:'读取报告失败')}}
 const showKnowledge=async()=>{try{const data=await request<{items:unknown[]}>('/research/knowledge',token);setKnowledge(data.items);setView('knowledge')}catch(e){setError(e instanceof Error?e.message:'读取知识库失败')}}
 const handoff=async(active:boolean)=>{if(!selected)return;setBusy(true);try{setSelected(await post(`/research/sessions/${selected.session_id}/handoff`,token,{active,message:handoffMessage}));setHandoffMessage('')}catch(e){setError(e instanceof Error?e.message:'接管失败')}finally{setBusy(false)}}
 return <><Header research/><main className="shell researcher">{error&&<div className="alert" role="alert">{error}<button onClick={()=>setError('')}><X size={16}/></button></div>}{!authenticated?<section className="login"><div className="login-icon"><LockKeyhole size={24}/></div><div className="eyebrow">RESEARCHER WORKSPACE</div><h1>研究者工作台</h1><p>使用服务端配置的研究者令牌进入。令牌仅保留在当前页面内存中。</p><label>研究者令牌<input className="field" type="password" autoComplete="off" value={token} onChange={e=>setToken(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')load()}}/></label><button className="primary" disabled={!token||busy} onClick={load}>进入工作台 <ArrowRight size={16}/></button></section>:<div className="research-layout"><aside className="research-side"><div className="side-heading">研究者工作台 <button onClick={load} title="刷新"><RefreshCw size={16}/></button></div><p>会话列表</p><div className="research-list">{sessions.length===0&&<div className="muted">暂无会话</div>}{sessions.map(s=><button className={selected?.session_id===s.session_id?'chosen':''} key={s.session_id} onClick={()=>open(s.session_id)}><strong>{s.session_id.slice(0,12)}</strong><small>{statusLabels[s.status]||s.status} · {stageLabels[s.stage]||s.stage}</small></button>)}</div><button className="side-control" onClick={()=>setView('study')}>研究配置</button><button className="side-control" onClick={showKnowledge}>知识来源</button><button className="side-control" onClick={()=>{setAuthenticated(false);setToken('');setSelected(null);setSessions([])}}>退出工作台</button></aside><section className="research-main"><div className="work-head"><div><div className="eyebrow">RESEARCHER WORKSPACE</div><h2>{view==='knowledge'?'知识来源':view==='study'?'研究配置':selected?'会话详情':'选择一个会话'}</h2></div>{selected&&<span className="work-status">{selected.session_id.slice(0,12)}</span>}</div>{view==='study'?<StudySettings token={token} onError={setError}/>:view==='knowledge'?<Knowledge token={token} items={knowledge} refresh={showKnowledge} onError={setError}/>:selected?<><div className="tabs"><button className={view==='events'?'active':''} onClick={()=>setView('events')}>事件记录</button><button className={view==='record'?'active':''} onClick={()=>setView('record')}>完整记录</button><button className={view==='report'?'active':''} onClick={showReport}>访谈报告</button></div>{view==='record'?<RecordingView sessionId={selected.session_id} token={token} onError={setError}/>:view==='report'?<><div className="report-buttons"><button className="secondary" onClick={()=>download(report,'interview-report.md','text/markdown')}>下载 Markdown 报告</button><button className="secondary" onClick={async()=>{try{const data=await request(`/research/sessions/${selected.session_id}/report?format=json`,token);download(JSON.stringify(data,null,2),'interview-report.json','application/json')}catch(e){setError(e instanceof Error?e.message:'操作失败')}}}>下载 JSON</button></div><pre className="report">{report}</pre></>:<><div className="handoff"><div><strong>知情人工接管</strong><p>接管状态及消息将对受访者可见，自动提问会暂停。</p></div><input className="field" placeholder="可选：告知受访者的消息" value={handoffMessage} onChange={e=>setHandoffMessage(e.target.value)}/><div><button className="secondary" disabled={busy} onClick={()=>handoff(true)}>开始接管</button> <button className="secondary" disabled={busy} onClick={()=>handoff(false)}>结束接管</button></div></div><div className="events">{selected.events.map(e=><article key={e.event_id}><div><strong>#{e.sequence_no} · {e.event_type}</strong><time>{new Date(e.occurred_at).toLocaleString()}</time></div><small>{e.actor} · {e.event_id}</small><pre>{JSON.stringify(e.payload,null,2)}</pre></article>)}</div></>}</>:<div className="empty"><ChevronLeft size={28}/><strong>从左侧选择会话</strong><span>查看事件、报告和人工接管状态。</span></div>}</section></div>}<footer><span>研究者工作台</span><span>请妥善处理访谈资料</span></footer></main></>}

function StudySettings({token,onError}:{token:string;onError:(s:string)=>void}){
 const [study,setStudy]=useState<Study|null>(null),[saved,setSaved]=useState(false)
 useEffect(()=>{request<Study>('/studies/current').then(setStudy).catch(e=>onError(e.message))},[])
 if(!study)return <div className="panel-content">正在加载配置…</div>
 const change=(name:string,value:string)=>{setSaved(false);setStudy({...study,[name]:value})}
 const save=async(e:React.FormEvent)=>{e.preventDefault();try{setStudy(await request<Study>('/research/study',token,{method:'PUT',body:JSON.stringify({...study,opening_question:study.opening_question?.trim() || undefined})}));setSaved(true)}catch(e){onError(e instanceof Error?e.message:'保存失败')}}
 return <form className="panel-content settings" onSubmit={save}><p className="muted">研究配置仅影响新建会话。正式访谈前，请明确保存期限、研究联系人和第三方数据处理情况。</p>{([['study_id','研究 ID'],['title','研究名称'],['purpose','研究目的'],['consent_text','知情说明'],['retention_text','保存期限与删除联系'],['kb_version','平台条目版本'],['opening_question','开场问题']] as const).map(([name,label])=><label key={name}>{label}<textarea className="field" rows={name==='consent_text'?4:2} required={name!=='opening_question'} value={study[name] || ''} onChange={e=>change(name,e.target.value)}/></label>)}<label>会话类型<select className="field" value={study.session_kind} onChange={e=>change('session_kind',e.target.value)}><option value="pilot_deployment">形成性 pilot</option><option value="internal_test">内部测试</option></select></label><button className="primary">保存配置</button>{saved&&<span className="saved"> 已保存，仅适用于新会话。</span>}</form>
}
function Knowledge({token,items,refresh,onError}:{token:string;items:unknown[];refresh:()=>Promise<void>;onError:(s:string)=>void}){
 const [external,setExternal]=useState<{available:boolean;description:unknown}|null>(null),[externalQuery,setExternalQuery]=useState(''),[externalResults,setExternalResults]=useState<unknown[]|null>(null)
 useEffect(()=>{request<{available:boolean;description:unknown}>('/research/external-knowledge',token).then(setExternal).catch(e=>onError(e.message))},[token])
 const searchExternal=async()=>{try{const data=await request<{items:unknown[]}>('/research/external-knowledge/search',token,{method:'POST',body:JSON.stringify({query:externalQuery})});setExternalResults(data.items)}catch(e){onError(e instanceof Error?e.message:'外挂知识库检索失败')}}
 const [form,setForm]=useState({source_id:'',source_uri:'',page_or_section:'',source_type:'device_verified',version:'',confidence:'',verification_status:'',content:''}),[query,setQuery]=useState(''),[results,setResults]=useState<unknown[]|null>(null)
 const update=(name:string,value:string)=>setForm(f=>({...f,[name]:value}))
 const create=async(e:React.FormEvent)=>{e.preventDefault();try{await request('/research/knowledge',token,{method:'POST',body:JSON.stringify(form)});setForm({source_id:'',source_uri:'',page_or_section:'',source_type:'device_verified',version:'',confidence:'',verification_status:'',content:''});await refresh()}catch(e){onError(e instanceof Error?e.message:'保存失败')}}
 const search=async()=>{try{const data=await request<{items:unknown[]}>('/research/knowledge/search',token,{method:'POST',body:JSON.stringify({query,stage:'unprompted_recall'})});setResults(data.items)}catch(e){onError(e instanceof Error?e.message:'搜索失败')}}
 const disable=async(id:string)=>{if(!window.confirm('停用此知识来源？'))return;try{await request('/research/knowledge/'+encodeURIComponent(id),token,{method:'DELETE'});setResults(null);await refresh()}catch(e){onError(e instanceof Error?e.message:'停用失败')}}
 return <div className="panel-content"><h3>外挂知识库</h3><p className="muted">{external===null?'加载中…':external.available?'已启用（只读）':'未启用'}</p>{external?.available&&<><pre className="report">{JSON.stringify(external.description,null,2)}</pre><div className="kb-search"><input className="field" placeholder="检索外挂知识" value={externalQuery} onChange={e=>setExternalQuery(e.target.value)}/><button className="secondary" onClick={searchExternal}>检索外挂知识</button></div>{externalResults&&<pre className="report">{JSON.stringify(externalResults,null,2)}</pre>}</>}<h3>平台维护条目</h3><p className="muted">这些条目与外挂知识库独立，搜索使用自由回忆阶段的过滤规则。</p><div className="kb-search"><input className="field" placeholder="检索知识内容" value={query} onChange={e=>setQuery(e.target.value)}/><button className="secondary" onClick={search}>搜索</button><button className="text-button" onClick={()=>setResults(null)}>显示全部</button></div><div className="kb-list">{(results??items).map((value,index)=>{const item=value as Record<string,unknown>;return <article key={String(item.source_id||index)}><strong>{String(item.source_id||'')}</strong><small>{String(item.source_type||'')} · {String(item.version||'')} · {item.active===false?'已停用':'启用'}</small><p>{String(item.content||'')}</p><small>来源：{String(item.source_uri||'')} · {String(item.page_or_section||'')} · {String(item.verification_status||'')} · {String(item.confidence||'')}</small>{item.active!==false&&<button className="text-button danger" onClick={()=>disable(String(item.source_id))}>停用</button>}</article>})}</div><details><summary>添加知识来源</summary><form onSubmit={create} className="kb-form">{([['source_id','来源 ID'],['source_uri','来源 URI'],['page_or_section','页码或章节'],['version','版本'],['confidence','置信度说明'],['verification_status','核验状态']] as const).map(([name,label])=><label key={name}>{label}<input className="field" required value={form[name]} onChange={e=>update(name,e.target.value)}/></label>)}<label>来源类型<select className="field" value={form.source_type} onChange={e=>update('source_type',e.target.value)}><option value="device_verified">可核对设备事实</option><option value="field_context">领域上下文</option><option value="market_hypotheses">市场假设</option><option value="interview_method">访谈方法</option></select></label><label className="full">内容<textarea className="field" required rows={5} value={form.content} onChange={e=>update('content',e.target.value)}/></label><button className="primary">保存来源</button></form></details></div>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>)
