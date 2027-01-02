import { useEffect, useRef, useState } from 'react'
import { GripVertical, Plus, Trash2 } from 'lucide-react'
import {EditableText} from './ComponentEditors'
type Group = { name: string; items: string[] }
type Location = { group: number; index: number }
type Props = { groups: Group[]; ungrouped: string[]; onChange: (groups: Group[], ungrouped: string[]) => void }

export function GroupingEditor({ groups, ungrouped, onChange }: Props) {
 const [message, setMessage] = useState('')
 const [ghost, setGhost] = useState<{ item: string; x: number; y: number } | null>(null)
 const drag = useRef<{ pointerId: number; from: Location; x: number; y: number } | null>(null)
 const scrolling = useRef<{ frame: number; canvas: HTMLElement | null; speed: number }>({ frame: 0, canvas: null, speed: 0 })
 const stopScroll = () => { cancelAnimationFrame(scrolling.current.frame); scrolling.current.frame = 0; scrolling.current.speed = 0 }
 useEffect(() => () => stopScroll(), [])
 const scrollAt = (handle: HTMLElement, y: number) => {
  const canvas = handle.closest<HTMLElement>('.component-canvas')
  if (!canvas) return
  const rect = canvas.getBoundingClientRect(), edge = Math.min(60, rect.height / 4)
  const speed = y < rect.top + edge ? -Math.min(18, Math.max(0, (rect.top + edge - y) / edge * 18)) : y > rect.bottom - edge ? Math.min(18, Math.max(0, (y - rect.bottom + edge) / edge * 18)) : 0
  scrolling.current.canvas = canvas; scrolling.current.speed = speed
  if (!speed) { stopScroll(); return }
  if (!scrolling.current.frame) {
   const tick = () => { const state = scrolling.current; if (!state.speed || !state.canvas) { state.frame = 0; return } state.canvas.scrollBy(0, state.speed); state.frame = requestAnimationFrame(tick) }
   scrolling.current.frame = requestAnimationFrame(tick)
  }
 }
 const pool = ungrouped
 const move = (from: Location, target: number) => {
  if (from.group === target) return
  const nextGroups = groups.map(group => ({ ...group, items: [...group.items] })), nextPool = [...pool]
  const source = from.group < 0 ? nextPool : nextGroups[from.group]?.items
  const destination = target < 0 ? nextPool : nextGroups[target]?.items
  if (!source || !destination || from.index >= source.length) return
  const [item] = source.splice(from.index, 1); destination.push(item); onChange(nextGroups, nextPool)
  setMessage(`已将${item}移至${target < 0 ? '未分组' : (nextGroups[target].name || `分组 ${target + 1}`)}`)
 }
 const card = (item: string, from: Location) => <div className="grouping-card" key={`${from.group}-${from.index}`} data-testid="group-item">
  <button type="button" className="grouping-handle" onKeyDown={e=>{if(e.key==='ArrowRight'||e.key==='ArrowLeft'){e.preventDefault();move(from,Math.max(-1,Math.min(groups.length-1,from.group+(e.key==='ArrowRight'?1:-1))))}}} aria-label={`拖动条目：${item}`} title="拖动到其他分组" onPointerDown={e => { if (e.button !== 0) return; drag.current = { pointerId: e.pointerId, from, x: e.clientX, y: e.clientY }; e.currentTarget.setPointerCapture(e.pointerId) }} onPointerMove={e => { const active = drag.current; if (active && active.pointerId === e.pointerId && Math.hypot(e.clientX - active.x, e.clientY - active.y) >= 5) { setGhost({ item, x: e.clientX, y: e.clientY }); scrollAt(e.currentTarget, e.clientY) } }} onPointerUp={e => { const active = drag.current; drag.current = null; stopScroll(); setGhost(null); if (!active || active.pointerId !== e.pointerId || Math.hypot(e.clientX - active.x, e.clientY - active.y) < 5) return; const target = (e.currentTarget.getRootNode() as Document | ShadowRoot).elementFromPoint(e.clientX, e.clientY)?.closest<HTMLElement>('[data-group-target]'); if (target) move(active.from, Number(target.dataset.groupTarget)) }} onPointerCancel={() => { drag.current = null; stopScroll(); setGhost(null) }}><GripVertical size={18}/></button>
  <span>{item}</span><select className="sr-only" aria-label={`移动条目：${item}`} value={from.group} onChange={e => move(from, Number(e.target.value))}><option value={-1}>未分组</option>{groups.map((group, i) => <option key={i} value={i}>{group.name || `分组 ${i + 1}`}</option>)}</select>

 </div>
 return <section className="grouping-editor" aria-label="分组编辑器" data-testid="grouping-editor">
  <p>给分组起名，再把卡片拖进去。也可以直接说，我来帮您整理。</p>
  <div className="grouping-groups">{groups.map((group, index) => <div className="grouping-box" key={index} data-group-target={index} data-testid={`group-drop-${index}`}><div className="grouping-heading"><EditableText placeholder="给这组起个名字…" label={`分组 ${index + 1} 名称`} multiline={false} value={group.name} onChange={name=>onChange(groups.map((g,i)=>i===index?{...g,name}:g),pool)}/><button type="button" className="grouping-remove" aria-label={`删除分组 ${index + 1}`} onClick={() => { onChange(groups.filter((_, i) => i !== index), [...pool, ...group.items]); setMessage('分组已删除，条目已移回未分组') }}><Trash2 size={18}/></button></div><div className="grouping-drop">{group.items.length ? group.items.map((item, i) => card(item, { group: index, index: i })) : <span>拖入相关条目</span>}</div></div>)}</div>
  <button type="button" className="canvas-outline grouping-add-group" onClick={() => onChange([...groups, { name: '', items: [] }], pool)}><Plus size={18}/>新建分组</button>
  <div className="grouping-box" data-group-target={-1} data-testid="group-drop-ungrouped"><strong>未分组</strong><div className="grouping-drop">{pool.length ? pool.map((item, i) => card(item, { group: -1, index: i })) : <span>暂无未分组条目</span>}</div></div>

  <span className="grouping-live" aria-live="polite">{message}</span>{ghost && <div className="grouping-ghost" style={{ left: ghost.x + 10, top: ghost.y + 10 }} aria-hidden="true">{ghost.item}</div>}
 </section>
}
