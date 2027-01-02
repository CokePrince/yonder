import React, {useEffect, useState} from 'react'

type Item = Record<string, any>
type RecordData = Record<string, any>
const rawSections: [string, string][] = [['events','完整 L0 事件'], ['evidence','证据列表'], ['intelligence_tasks','05 任务'], ['intelligence_strategies','05 策略'], ['intelligence_curations','05 整理记录'], ['intelligence_curation_history','05 整理历史'], ['model_runs','模型运行'], ['完整 JSON','完整 JSON']]
const stamp = (value:unknown) => {if(typeof value!=='string') return '—'; const date=new Date(value);return Number.isNaN(date.valueOf())?value:`${date.toISOString().replace('T',' ').replace('.000Z',' UTC')} / ${date.toLocaleString()}（本地）`}
const cell = (value:unknown) => value==null?'—':String(value)
const roles:Record<string,string> = {participant:'受访者',assistant:'访谈助手',researcher:'研究者'}

export function RecordingView({sessionId, token, focusEventId, onError}:{sessionId:string;token:string;focusEventId?:string;onError:(error:string)=>void}) {
 const [data,setData]=useState<RecordData|null>(null)
 const [exporting,setExporting]=useState<string|null>(null)
 const url=`/api/research/sessions/${encodeURIComponent(sessionId)}/record`
 useEffect(()=>{let active=true;setData(null);fetch(url,{headers:{Authorization:`Bearer ${token}`}}).then(async r=>{if(!r.ok)throw Error(`读取记录失败 (${r.status})`);return r.json()}).then(value=>{if(active)setData(value)}).catch(e=>{if(active)onError(e.message)});return()=>{active=false}},[url,token])
 useEffect(() => {
  if (!focusEventId || !data) return
  const event = document.getElementById(`record-event-${focusEventId}`)
  event?.querySelector('details')?.setAttribute('open', '')
  event?.scrollIntoView({ block: 'center' })
 }, [focusEventId, data])
 const save=async(format:'json'|'html'|'md'|'pdf'|'docx')=>{setExporting(format);try{const response=await fetch(`${url}?format=${format}`,{headers:{Authorization:`Bearer ${token}`}});if(!response.ok)throw Error(`下载失败 (${response.status})`);const blob=await response.blob();const cd=response.headers.get('Content-Disposition')||'';const match=cd.match(/filename\*=UTF-8''([^;]+)/i);const fallback=`interview-record-${sessionId}.${format}`;const filename=match?decodeURIComponent(match[1]):fallback;const href=URL.createObjectURL(blob);const link=document.createElement('a');link.href=href;link.download=filename;link.click();URL.revokeObjectURL(href)}catch(e){onError(e instanceof Error?e.message:'下载失败')}finally{setExporting(null)}}
 if(!data)return <div className="panel-content">正在读取记录…</div>
 const events:Item[]=data.events||[], dialogue:Item[]=data.dialogue||[], traces:Item[]=data.api_traces||[]
 const operations=events.filter(e=>/^(decision\.|interview\.decision|tool\.|component\.|card\.)/.test(e.event_type||''))
 return <div className="panel-content"><div className="report-buttons"><button className="secondary" disabled={!!exporting} onClick={()=>save('md')}>{exporting==='md'?'导出中…':'导出 Markdown'}</button> <button className="secondary" disabled={!!exporting} onClick={()=>save('pdf')}>{exporting==='pdf'?'导出中…':'导出 PDF'}</button> <button className="secondary" disabled={!!exporting} onClick={()=>save('docx')}>{exporting==='docx'?'导出中…':'导出 Word'}</button> <button className="secondary" disabled={!!exporting} onClick={()=>save('json')}>下载完整 JSON</button> <button className="secondary" disabled={!!exporting} onClick={()=>save('html')}>下载离线 HTML</button></div><p className="muted">主题：{cell(data.session?.study?.title)} · 发言 {dialogue.length} 条 · L0 {events.length} 条 · API {traces.length} 次</p><p className="muted">知识库绑定：{JSON.stringify(data.session?.study?.knowledge_binding??null)}。未建立的记录表显示为 null。</p>
 <h3>对话时间线</h3><div className="events" style={{padding:0}}>{dialogue.map((e:Item)=><article key={e.event_id} id={`record-event-${e.event_id}`} className={e.event_id===focusEventId?'topic-source-focus':undefined}><small>#{e.sequence_no} · {roles[e.actor]||e.actor} · {stamp(e.occurred_at)} · {e.event_type}</small><p style={{whiteSpace:'pre-wrap'}}>{e.display_text}</p></article>)}{!dialogue.length&&<p>暂无发言记录</p>}</div>
 <h3>工具与组件时间线</h3><div style={{overflowX:'auto'}}><table><thead><tr><th>序号</th><th>时间</th><th>事件</th><th>详情</th></tr></thead><tbody>{operations.map(e=><tr key={e.event_id} id={`record-event-${e.event_id}`} className={e.event_id===focusEventId?'topic-source-focus':undefined}><td>#{e.sequence_no}</td><td>{stamp(e.occurred_at)}</td><td>{e.event_type}</td><td><details><summary>查看内容</summary><pre>{JSON.stringify(e.payload,null,2)}</pre></details></td></tr>)}</tbody></table></div>
 <h3>原始 API 调用</h3><div style={{overflowX:'auto'}}><table><thead><tr><th>开始时间</th><th>类型</th><th>模型</th><th>状态</th><th>耗时 ms</th><th>触发事件</th><th>任务</th><th>详情</th></tr></thead><tbody>{traces.map((t:Item)=><tr key={t.id}><td>{stamp(t.started_at)}</td><td>{cell(t.kind)}</td><td>{cell(t.model)}</td><td>{cell(t.status)}</td><td>{cell(t.duration_ms)}</td><td>{cell(t.trigger_event_id)}</td><td>{cell(t.task_id)}</td><td><details><summary>查看请求与响应</summary><pre>{JSON.stringify(t,null,2)}</pre></details></td></tr>)}</tbody></table></div>
 <h3>原始记录</h3>{rawSections.map(([key,title])=><details key={key}><summary>{title}</summary><pre>{JSON.stringify(key==='完整 JSON'?data:data[key],null,2)}</pre></details>)}</div>
}
