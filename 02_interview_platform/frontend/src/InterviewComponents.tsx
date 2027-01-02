import { useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { ArrowLeftRight, Check, ChevronDown, ChevronUp, GripVertical, Info, MoreHorizontal, Pencil, Play, Plus, RefreshCw, Undo2, UserRound } from 'lucide-react'
import { CanvasActions } from '@yonder/participant-ui/CanvasActions'
import positionSheet from '../reference/c03-c04-c07a-c06-c12.png'
import directionSheet from '../reference/c09-c02-c07b-c08.png'
import mediaSheet from '../reference/c05-c10-c11-c06.png'
import { StartScreen } from './components/StartScreen'
import { ConsentScreen } from '@yonder/participant-ui/ConsentScreen'

export const screens = [
  ['start', '01 首页 (启动页)'],
  ['start-expand', '02 页内展开主题'],
  ['privacy-unauth', '03 待授权'],
  ['privacy-voice', '04 对话模式'],
  ['privacy-keyboard', '05 键盘模式'],
  ['main', '自由交流'], ['text', '文字交流'], ['c01', 'C01 开放话题'],
  ['c03', 'C03 话题回顾'], ['c04', 'C04 / C07a 位置指认'],
  ['c06', 'C06 语义核对'], ['c06-edit', 'C06 编辑核对'], ['c12', 'C12 结束概览'],
  ['c09', 'C09 观点对比'], ['c02', 'C02 经历编辑'], ['c07b', 'C07b 方向标注'], ['c07m', 'C07m 确认型号'],
  ['c08', 'C08 顺序编辑'], ['c05', 'C05 后期补充'], ['c10', 'C10 自由归类'], ['c11', 'C11 媒体回放'],
] as const
export type Screen = typeof screens[number][0]
export const isScreen = (value: string | null): value is Screen => screens.some(([id]) => id === value)

// Reuse the supplied illustration pixels. Native SVG restores the neutral cup
// and table beneath baked-in annotations, so interactive marks can be undone.
function ReferenceImage({ kind }: { kind: 'position' | 'direction' | 'media' }) {
  const asset = {
    position: { src: positionSheet, box: '420 248 318 257' },
    direction: { src: directionSheet, box: '790 317 338 239' },
    media: { src: mediaSheet, box: '789 304 341 249' },
  }[kind]
  return <svg className="reference-image" viewBox={asset.box} role="img" aria-label={kind === 'position' ? '通用涡旋混匀仪示例，非特定机型' : kind === 'direction' ? '从操作者位置看的通用实验台示例' : '合成演示中的设备操作静态画面'}>
    <defs>
      <linearGradient id={'rubber-' + kind} x1="0" x2="1"><stop stopColor="#333432" /><stop offset=".25" stopColor="#171815" /><stop offset=".75" stopColor="#30312d" /><stop offset="1" stopColor="#4d4e49" /></linearGradient>
      <radialGradient id={'cup-' + kind}><stop stopColor="#0c0d0b" /><stop offset=".7" stopColor="#1b1c19" /><stop offset="1" stopColor="#565750" /></radialGradient>
      <linearGradient id="cup-surround"><stop stopColor="#faf8f5" /><stop offset="1" stopColor="#f8f6f3" /></linearGradient>
      <filter id="reference-feather"><feGaussianBlur stdDeviation="2" /></filter>
      <mask id="arrow-restoration" maskUnits="userSpaceOnUse" x="940" y="345" width="122" height="103"><path d="M968 428 L1038 370 M1026 373 L1038 370 L1035 384" fill="none" stroke="white" strokeWidth="22" strokeLinecap="round" strokeLinejoin="round" filter="url(#reference-feather)" /></mask>
    </defs>
    {kind === 'direction' ? <>
      <image href={asset.src} width="1536" height="1024" />
      <image href={asset.src} x="40" y="40" width="1536" height="1024" mask="url(#arrow-restoration)" />
      <ellipse cx="967" cy="433" rx="27" ry="22" fill="url(#rubber-direction)" />
      <ellipse cx="967" cy="428" rx="23" ry="18" fill="#4c4e4a" />
      <ellipse cx="967" cy="427" rx="18" ry="14" fill="url(#cup-direction)" />
      <ellipse cx="967" cy="427" rx="12" ry="9" fill="#191a17" />
    </> : <>
      <image href={asset.src} width="1536" height="1024" />
      {kind === 'position' && <>
        <path d="M515 252 H642 V294 Q631 311 578 317 Q525 313 515 297 Z" fill="url(#cup-surround)" />
        <path d="M526 278 Q578 253 630 278 L636 298 Q635 315 578 319 Q522 316 520 300 Z" fill="url(#rubber-position)" />
        <ellipse cx="578" cy="281" rx="53" ry="20" fill="#565750" />
        <ellipse cx="578" cy="280" rx="48" ry="17" fill="url(#cup-position)" />
        <ellipse cx="578" cy="280" rx="42" ry="13" fill="#11120f" />
        <path d="M535 279 Q578 257 622 279" fill="none" stroke="#888a80" strokeWidth="1.5" opacity=".65" />
      </>}
    </>}
  </svg>
}

export function CanvasButton({ children, onClick, disabled = false }: { children: React.ReactNode; onClick: () => void; disabled?: boolean }) {
  return <button className="canvas-primary" onClick={onClick} disabled={disabled}>{children}</button>
}

export { TopicCards } from '@yonder/participant-ui/TopicCards'

function OriginalQuote() {
  return <details className="original-quote"><summary><span>原话　“旁边人说话没那么清楚”</span><ChevronDown size={20} /></summary><p>混小管子挺方便的。就是有时候声音有点大，旁边人说话没那么清楚。</p></details>
}

function Review({ editing, onDone }: { editing: boolean; onDone: (message: string) => void }) {
  const [isEditing, setEditing] = useState(editing)
  const [text, setText] = useState('声音有时会影响我听清旁边的人说话。')
  const editor = useRef<HTMLTextAreaElement>(null)
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>这样理解对吗？</h1></div>
    </div>
    <div className="review-editor soft-surface">{isEditing ? <textarea ref={editor} autoFocus aria-label="修改理解" value={text} onChange={e => setText(e.target.value)} /> : <p>{text}</p>}<button className="canvas-icon edit-corner" aria-label="编辑理解" onClick={() => { setEditing(true); requestAnimationFrame(() => editor.current?.focus()) }}><Pencil /></button></div>
    <OriginalQuote />
    <CanvasActions><div className="canvas-bottom"><CanvasButton disabled={!text.trim()} onClick={() => onDone('已保留您的' + (isEditing ? '修改' : '核对') + '（仅本地演示）。')}>{isEditing ? '提交修改' : '确认理解'}</CanvasButton></div></CanvasActions>
  </>
}

function Position({ onDone }: { onDone: (message: string) => void }) {
  const [point, setPoint] = useState<{ x: number; y: number } | null>({ x: .5, y: .14 })
  const [different, setDifferent] = useState(false)
  const selected = point && (point.y < .33 ? '顶部接触区' : point.x > .7 ? '右侧区域' : '机身区域')
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>您说的是哪个位置？</h1></div>
    </div>
    <div className="component-body">
      <button className="device-picker" aria-label="在设备示意图上选择位置" onClick={e => { const box = e.currentTarget.getBoundingClientRect(); setPoint({ x: (e.clientX - box.left) / box.width, y: (e.clientY - box.top) / box.height }) }}><ReferenceImage kind="position" />{point && <span className={'position-ring ' + (point.y < .33 ? 'top-ring' : '')} style={{ left: `${point.x * 100}%`, top: `${point.y * 100}%` }} />}</button>
      <div className="image-caption"><span>通用设备示例</span><button className="canvas-link" onClick={() => { setDifferent(!different); setPoint(null) }}>设备不同</button></div>
      {different && <p className="canvas-hint">可以直接描述您的设备；示意图不用于确定真实部件。</p>}
      <div className="selection-label">{selected ? <>已选：<strong>{selected}</strong></> : '尚未选择位置'}</div>
    </div>
    <CanvasActions>
      <div className="canvas-bottom">
        <CanvasButton disabled={!point} onClick={() => onDone(`已指认图示的${selected}，真实机型部件仍未确定（演示）。`)}>确认位置</CanvasButton>
        <button className="canvas-link uncertain" onClick={() => onDone('保留原话，位置标记为未确定（演示）。')}>位置不确定</button>
      </div>
    </CanvasActions>
  </>
}

function Direction({ onDone }: { onDone: (message: string) => void }) {
  const [reference, setReference] = useState('operator')
  const [end, setEnd] = useState<{ x: number; y: number } | null>({ x: .74, y: .2 })
  const move = (event: PointerEvent<HTMLDivElement>) => {
    const bounds = event.currentTarget.getBoundingClientRect()
    setEnd({ x: Math.max(.02, Math.min(.98, (event.clientX - bounds.left) / bounds.width)), y: Math.max(.02, Math.min(.98, (event.clientY - bounds.top) / bounds.height)) })
  }
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>大致往哪个方向？</h1></div>
    </div>
    <div className="component-body">
      <label className="reference-select"><span className="sr-only">方向参照</span><select value={reference} onChange={e => { setReference(e.target.value); setEnd(null) }}><option value="operator">参照：从操作者位置看</option><option value="image">参照：从图片正面看</option><option value="unknown">参照：尚不确定</option></select><ChevronDown size={19} /></label>
      <div className="direction-image" onPointerDown={e => { e.currentTarget.setPointerCapture(e.pointerId); move(e) }} onPointerMove={e => { if (e.currentTarget.hasPointerCapture(e.pointerId)) move(e) }}><ReferenceImage kind="direction" /><svg viewBox="0 0 338 239" className="direction-overlay" aria-label="您标注的方向">{end && <><defs><marker id="direction-arrow" markerWidth="10" markerHeight="10" refX="6" refY="4" orient="auto"><path d="M 1 1 L 6 4 L 1 7" fill="none" stroke="#22a67d" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></marker></defs><path d={`M 177 112 L ${end.x * 338} ${end.y * 239}`} stroke="white" strokeWidth="9" strokeLinecap="round" /><path d={`M 177 112 L ${end.x * 338} ${end.y * 239}`} stroke="#22a67d" strokeWidth="4" strokeLinecap="round" markerEnd="url(#direction-arrow)" /></>}</svg><button className="canvas-icon undo-image" aria-label="撤销方向" onPointerDown={e => e.stopPropagation()} onClick={() => setEnd(null)}><Undo2 size={20} /></button><span className="operator-tag"><UserRound size={17} />{reference === 'operator' ? '操作者站位' : reference === 'image' ? '图片正面' : '参照未确定'}</span></div>
    </div>
    <CanvasActions>
      <div className="canvas-bottom">
        <CanvasButton disabled={!end || reference === 'unknown'} onClick={() => onDone('已保留方向与参照（仅本地演示）。')}>确认方向</CanvasButton>
        <button className="canvas-link uncertain" onClick={() => onDone('保留原话，方向标记为未确定（演示）。')}>方向不确定</button>
      </div>
    </CanvasActions>
  </>
}

const VORTEX_TYPES = [
  { id: 'benchtop-standard', title: '标准台式机型', label: 'Standard Benchtop' },
  { id: 'compact-touch', title: '小型点动机型', label: 'Compact Touch' },
  { id: 'large-multitube', title: '多管/大容量机型', label: 'Multi-Tube' },
]

function ModelConfirm({ onDone }: { onDone: (message: string) => void }) {
  const [typeIndex, setTypeIndex] = useState(0)
  const currentType = VORTEX_TYPES[typeIndex]

  const nextType = () => {
    setTypeIndex(prev => (prev + 1) % VORTEX_TYPES.length)
  }

  return <>
    <div className="component-header-row">
      <div className="component-title-wrap">
        <h1>平时用的是这款机型吗？</h1>
        <p className="canvas-subtitle">核对您日常使用的设备机型（可点击右上角切换）</p>
      </div>
    </div>
    <div className="direction-image model-confirm-image">
      <svg className="reference-image" viewBox="0 0 320 200" role="img" aria-label={currentType.title}>
        <rect width="320" height="200" rx="12" fill="#f3f5f7" />
        <rect x="96" y="54" width="128" height="82" rx="14" fill="#d9e2ec" stroke="#829ab1" strokeWidth="2" />
        <circle cx="160" cy="95" r="22" fill="#bcccdc" stroke="#627d98" strokeWidth="2" />
        <text x="160" y="168" textAnchor="middle" fill="#486581" fontSize="13">{currentType.label}</text>
      </svg>
      <button
        className="canvas-icon switch-model-btn"
        type="button"
        aria-label="切换机型"
        onClick={nextType}
        title="点击切换其他常见机型"
      >
        <RefreshCw size={18} aria-hidden="true" />
      </button>
      <span className="operator-tag model-name-tag">
        {currentType.title}
      </span>
    </div>
    <CanvasActions>
      <div className="canvas-bottom">
        <CanvasButton onClick={() => onDone(`已确认实验室使用机型为：${currentType.title}。`)}>确认使用该机型</CanvasButton>
        <button className="canvas-link uncertain" onClick={() => onDone('受访者未找到对应机型，记录为其他/未确定。')}>机型不在此列 / 不确定</button>
      </div>
    </CanvasActions>
  </>
}

function Sequence({ onDone }: { onDone: (message: string) => void }) {
  const initial = ['拿起粗管', '调整接触角度', '开始混匀']
  const [steps, setSteps] = useState(initial)
  const [drag, setDrag] = useState<number | null>(null)
  const [selected, setSelected] = useState(1)
  const [adding, setAdding] = useState(false)
  const [newStep, setNewStep] = useState('')
  const [editing, setEditing] = useState<number | null>(null)
  const touchDrag = useRef<number | null>(null)
  const reorder = (from: number, to: number) => {
    if (to < 0 || to >= steps.length || from === to) return
    setSteps(current => { const next = [...current]; next.splice(to, 0, next.splice(from, 1)[0]); return next })
    setSelected(to)
  }
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap">
        <div className="canvas-title-row"><h1>把记得的步骤排一排</h1><button className="canvas-icon" aria-label="重置步骤" onClick={() => { setSteps(initial); setSelected(1) }}><Undo2 /></button></div>
        <p className="canvas-subtitle">只放您记得的步骤</p>
      </div>
    </div>
    <div className="component-body">
      <ol className="sequence-list">{steps.map((step, index) => <li key={index} draggable={editing !== index} onDragStart={() => setDrag(index)} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); if (drag !== null) reorder(drag, index); setDrag(null) }} className={selected === index ? 'is-selected' : ''}><button className="canvas-icon step-grip" onPointerDown={e => { if (e.pointerType === 'touch') { touchDrag.current = index; e.currentTarget.setPointerCapture(e.pointerId) } }} onPointerUp={e => { if (touchDrag.current !== null) { const list = e.currentTarget.closest('ol')!; const target = document.elementFromPoint(e.clientX, e.clientY)?.closest('li'); const to = target ? Array.from(list.children).indexOf(target) : -1; reorder(touchDrag.current, to); touchDrag.current = null } }} onPointerCancel={() => { touchDrag.current = null }} aria-label={`移动步骤 ${index + 1}，使用上下方向键排序`} onClick={() => setSelected(index)} onKeyDown={e => { if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); reorder(index, index + (e.key === 'ArrowUp' ? -1 : 1)) } }}><GripVertical /></button>{editing === index ? <input aria-label="编辑步骤" autoFocus value={step} onChange={e => setSteps(current => current.map((s, i) => i === index ? e.target.value : s))} onBlur={() => setEditing(null)} onKeyDown={e => { if (e.key === 'Enter') setEditing(null) }} /> : <span>{step}</span>}<button className="canvas-icon" aria-label={`编辑步骤 ${index + 1}`} onClick={() => setEditing(index)}><MoreHorizontal size={22} /></button></li>)}</ol>
      {adding ? <form className="add-step-form" onSubmit={e => { e.preventDefault(); if (newStep.trim()) { setSteps([...steps, newStep.trim()]); setNewStep(''); setAdding(false) } }}><input autoFocus aria-label="新步骤" value={newStep} onChange={e => setNewStep(e.target.value)} /><button className="canvas-icon" aria-label="保存新步骤" disabled={!newStep.trim()}><Check /></button></form> : <button className="canvas-outline" onClick={() => setAdding(true)}><Plus size={20} />添加步骤</button>}
    </div>
    <CanvasActions>
      <div className="canvas-bottom">
        <CanvasButton disabled={steps.some(s => !s.trim())} onClick={() => onDone('已保留您排列的步骤（仅本地演示）。')}>确认顺序</CanvasButton>
        <button className="canvas-link uncertain" onClick={() => onDone('保留零散步骤，顺序标记为未确定（演示）。')}>顺序不确定</button>
      </div>
    </CanvasActions>
  </>
}

function Grouping({ onDone }: { onDone: (message: string) => void }) {
  const cards = ['小管子混匀方便', '声音有时影响交流', '粗管要找接触角度', '按钮位置']
  const [groups, setGroups] = useState<{ name: string; cards: string[] }[]>([{ name: '', cards: [] }])
  const [selectedGroup, setSelectedGroup] = useState(0)
  const [drag, setDrag] = useState('')
  const assigned = groups.flatMap(g => g.cards)
  const assign = (card: string, index: number) => setGroups(current => current.map((group, i) => ({ ...group, cards: i === index ? [...group.cards.filter(c => c !== card), card] : group.cards.filter(c => c !== card) })))
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap">
        <h1>把相关的体验放一起</h1>
        <p className="canvas-subtitle">给分组起名，再把卡片拖进去。<br /><span>也可以直接说，我来帮您整理。</span></p>
      </div>
    </div>
    <div className="component-body">
      <div className="group-scroll">{groups.map((group, index) => <div key={index} className={'group-box soft-surface ' + (selectedGroup === index ? 'group-active' : '')} onClick={() => setSelectedGroup(index)} onDragOver={e => e.preventDefault()} onDrop={e => { e.preventDefault(); if (drag) assign(drag, index); setDrag('') }}><label className="group-name"><input aria-label={`分组 ${index + 1} 名称`} placeholder="给这组起个名字…" value={group.name} onChange={e => setGroups(current => current.map((g, i) => i === index ? { ...g, name: e.target.value } : g))} /><Pencil size={19} /></label><div className="group-drop">{group.cards.length ? group.cards.map(card => <button key={card} className="group-chip" aria-label={`移回未分组：${card}`} onClick={e => { e.stopPropagation(); setGroups(current => current.map(g => ({ ...g, cards: g.cards.filter(c => c !== card) }))) }}>{card} ×</button>) : '拖入相关卡片'}</div></div>)}</div>
      <p className="ungrouped-label">未分组</p>
      <div className="ungrouped-cards">{cards.filter(card => !assigned.includes(card)).map(card => <button className="group-chip" key={card} draggable onDragStart={() => setDrag(card)} onClick={() => assign(card, selectedGroup)} title="点击放入当前分组，或拖入分组"><GripVertical size={17} />{card}</button>)}</div>
      <button className="canvas-outline new-group" onClick={() => { setGroups([...groups, { name: '', cards: [] }]); setSelectedGroup(groups.length) }}><Plus size={20} />新建分组</button>
    </div>
    <CanvasActions><div className="canvas-bottom"><CanvasButton disabled={!groups.some(g => g.name.trim() && g.cards.length)} onClick={() => onDone('已保留有名称的分组（仅本地演示）。')}>保存分组</CanvasButton></div></CanvasActions>
  </>
}

function Media({ onDone }: { onDone: (message: string) => void }) {
  const [start, setStart] = useState(12)
  const [end, setEnd] = useState(15)
  const [notice, setNotice] = useState(false)
  const [removed, setRemoved] = useState(false)
  return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>是这一段吗？</h1></div>
    </div>
    <div className="component-body">
      <div className="media-source"><span>您提供的片段 · 示例素材</span><button className="canvas-icon" aria-label="查看素材说明" onClick={() => setNotice(!notice)}><ChevronDown size={18} /></button><button className="canvas-icon" aria-label="移除示例素材" onClick={() => setRemoved(true)}><MoreHorizontal size={20} /></button></div>
      {removed ? <p className="canvas-hint">示例素材已移除，仍可直接用文字描述。</p> : <><div className="media-image"><ReferenceImage kind="media" /><button className="media-play" aria-label="播放状态说明" onClick={() => setNotice(!notice)}><Play fill="currentColor" size={25} /></button></div>{notice && <p className="canvas-hint" role="status">这是原型中的静态示例画面，没有可播放的视频，也不会录制或上传。</p>}<div className="clip-range"><div className="clip-track" style={{ '--start': `${(start - 8) / 10 * 100}%`, '--end': `${(end - 8) / 10 * 100}%` } as CSSProperties} /><input type="range" min="8" max="18" value={start} aria-label="片段起点（秒）" onChange={e => setStart(Math.min(Number(e.target.value), end - 1))} /><input type="range" min="8" max="18" value={end} aria-label="片段终点（秒）" onChange={e => setEnd(Math.max(Number(e.target.value), start + 1))} /></div><div className="clip-time">00:{String(start).padStart(2, '0')} — 00:{String(end).padStart(2, '0')}</div></>}
    </div>
    <CanvasActions><div className="canvas-bottom"><CanvasButton disabled={removed} onClick={() => onDone(`已选择示例片段 00:${start}–00:${end}（仅本地演示）。`)}>确认片段</CanvasButton></div></CanvasActions>
  </>
}

export function PrototypeCanvas({ screen, onDone, onScreen }: { screen: Screen; onDone: (message: string) => void; onScreen: (screen: Screen) => void }) {
  const [episodeTitle, setEpisodeTitle] = useState('上周混匀粗管样品')
  const [episode, setEpisode] = useState('试了几次角度，才找到合适的接触位置。')
  const [comparison, setComparison] = useState('')
  const [topic, setTopic] = useState('粗管接触角度')
  const [summary, setSummary] = useState(['小管子混匀方便', '声音有时影响交流', '接触位置尚未确定'])
  const [summaryEdit, setSummaryEdit] = useState<number | null>(null)
  if (screen === 'start' || screen === 'start-expand') {
    return (
      <div className="canvas-prototype-phone-wrap">
        <StartScreen
          defaultExpanded={screen === 'start-expand'}
          onNext={() => onScreen('privacy-unauth')}
          standalone
        />
      </div>
    )
  }
  if (screen === 'privacy-unauth') {
    return (
      <div className="canvas-prototype-phone-wrap">
        <ConsentScreen
          initialAuthorized={false}
          initialAgreed={false}
          initialMode="voice"
          onBack={() => onScreen('start')}
          onStartInterview={(m) => {
            onDone('已开始访谈（演示环境）。')
            onScreen(m === 'voice' ? 'main' : 'text')
          }}
          standalone
        />
      </div>
    )
  }
  if (screen === 'privacy-voice') {
    return (
      <div className="canvas-prototype-phone-wrap">
        <ConsentScreen
          initialAuthorized={true}
          initialAgreed={true}
          initialMode="voice"
          onBack={() => onScreen('start')}
          onStartInterview={() => {
            onDone('进入对话模式。')
            onScreen('main')
          }}
          standalone
        />
      </div>
    )
  }
  if (screen === 'privacy-keyboard') {
    return (
      <div className="canvas-prototype-phone-wrap">
        <ConsentScreen
          initialAuthorized={true}
          initialAgreed={true}
          initialMode="text"
          onBack={() => onScreen('start')}
          onStartInterview={() => {
            onDone('进入键盘文字模式。')
            onScreen('text')
          }}
          standalone
        />
      </div>
    )
  }
  if (screen === 'c06' || screen === 'c06-edit') return <Review editing={screen === 'c06-edit'} onDone={onDone} />
  if (screen === 'c04') return <Position onDone={onDone} />
  if (screen === 'c07b') return <Direction onDone={onDone} />
  if (screen === 'c07m') return <ModelConfirm onDone={onDone} />
  if (screen === 'c08') return <Sequence onDone={onDone} />
  if (screen === 'c10') return <Grouping onDone={onDone} />
  if (screen === 'c11') return <Media onDone={onDone} />
  if (screen === 'c03') return <><h1>想从哪一点继续？</h1><p className="canvas-subtitle">您刚才提到的</p><div className="topic-grid">{['小管子方便', '声音偏大', '粗管接触角度', '按钮位置'].map(t => <button key={t} className={'topic-tile ' + (topic === t ? 'is-selected' : '')} onClick={() => setTopic(t)} aria-pressed={topic === t}>{t}{topic === t && <Check size={19} />}</button>)}</div></>
  if (screen === 'c02') return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>这次经历，记对了吗？</h1></div>
    </div>
    <div className="component-body">
      <label className="episode-title"><input aria-label="经历标题" value={episodeTitle} onChange={e => setEpisodeTitle(e.target.value)} /><Pencil size={21} /></label>
      <textarea className="episode-editor soft-surface" aria-label="经历内容" value={episode} onChange={e => setEpisode(e.target.value)} />
      <details className="original-quote"><summary><span>查看原话</span><ChevronDown size={20} /></summary><p>换粗管的时候，试了几次角度，才找到合适的接触位置。</p></details>
    </div>
    <CanvasActions><div className="canvas-bottom"><CanvasButton disabled={!episode.trim() || !episodeTitle.trim()} onClick={() => onDone('已保留经历修改（仅本地演示）。')}>保存修改</CanvasButton></div></CanvasActions>
  </>
  if (screen === 'c09') return <>
    <div className="component-header-row">
      <div className="component-title-wrap"><h1>您在意的区别是什么？</h1></div>
    </div>
    <div className="component-body">
      <div className="comparison-pair"><div className="soft-surface"><strong>细管</strong><span>“轻轻按住就行”</span></div><ArrowLeftRight size={28} /><div className="soft-surface"><strong>粗管</strong><span>“要找接触角度”</span></div></div>
      <textarea className="comparison-editor soft-surface" aria-label="您在意的区别" placeholder={'写下您在意的区别，\n也可以直接说…'} value={comparison} onChange={e => setComparison(e.target.value)} />
    </div>
    <CanvasActions><div className="canvas-bottom"><CanvasButton disabled={!comparison.trim()} onClick={() => onDone('已保留您的对比（仅本地演示）。')}>提交对比</CanvasButton></div></CanvasActions>
  </>
  if (screen === 'c05') return <><h1>还有想聊的吗？</h1><p className="canvas-subtitle">研究资料中的补充主题 <Info size={18} /><small>不是您已表达的观点</small></p><div className="late-topics">{['清洁方式', '收纳习惯'].map(t => <button key={t} className="topic-tile" onClick={() => onDone(`您选择补充“${t}”（资料提示，仅演示）。`)}>{t}</button>)}</div><CanvasActions><div className="canvas-bottom"><button className="canvas-outline none-topic" onClick={() => onDone('不添加补充主题（仅本地演示）。')}>都没有</button></div></CanvasActions></>
  if (screen === 'c12') return <><h1>这些是我们聊到的</h1><div className="summary-list">{summary.map((text, index) => <div key={index} className={index === 2 ? 'unresolved' : ''}>{summaryEdit === index ? <input autoFocus aria-label="修改概览" value={text} onChange={e => setSummary(current => current.map((s, i) => i === index ? e.target.value : s))} onBlur={() => setSummaryEdit(null)} onKeyDown={e => { if (e.key === 'Enter') setSummaryEdit(null) }} /> : <span>{text}</span>}<button className="canvas-icon" aria-label={`编辑概览 ${index + 1}`} onClick={() => setSummaryEdit(index)}><Pencil /></button></div>)}</div><CanvasActions><div className="canvas-bottom"><CanvasButton onClick={() => { onScreen('main'); onDone('演示已结束，感谢您的分享。真实访谈数据未发生变化。') }}>结束访谈</CanvasButton></div></CanvasActions></>
  return null
}
