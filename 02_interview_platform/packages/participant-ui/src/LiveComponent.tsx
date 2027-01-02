import {EditableText} from './ComponentEditors'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { CanvasActions } from './CanvasActions'
import { StructuredComponent, componentTitles } from './StructuredComponent'

type ComponentEvent = {event_id:string; status:string; data?:{review_status:string;text:string}; supersedes_event_id?:string}
export type ComponentInstance = {
  component_instance_id:string; component_id:string; config?:Record<string, any>; component_version:'0.1';
  status:string; decision_id?:string; dispatch_event_id?:string; candidate_text?:string; candidate_claim_id?:string; source_event_ids:string[]; actions:ComponentEvent[]
}
export type ComponentAction = {component_version:'0.1';status:'rendered'|'submitted'|'skipped';review_status?:string;text?:string;supersedes_event_id?:string;data?:Record<string, unknown>}

/** Mounted content acknowledges its own render; backend dispatch is insufficient. */
export function LiveComponent({component,disabled,onAction,children,revision=false,onReturn,base,token,images,uploadImage,quotes=[],request,storage,emptyFamiliesMessage}:{
  component:ComponentInstance;disabled:boolean;onAction:(action:ComponentAction)=>Promise<void>;
  children?:ReactNode;revision?:boolean;onReturn?:()=>void; base:string;token:string;images:{asset_id:string}[];uploadImage:(file:File)=>Promise<string>;quotes?:string[];
  request?:(path:string,init?:RequestInit)=>Promise<Response>;storage?:Pick<Storage,'getItem'|'setItem'|'removeItem'>;emptyFamiliesMessage?:string
}) {
  const latest = [...component.actions].reverse().find(a=>a.status==='submitted')
  const [text,setText] = useState(latest?.data?.text || component.candidate_text || '')
  const [rendered,setRendered] = useState(component.actions.some(a=>a.status==='rendered'))
  const [pending,setPending] = useState(false)
  const [error,setError] = useState('')
  const actionRef=useRef(onAction);actionRef.current=onAction
  useEffect(()=>{
    if(component.actions.some(a=>a.status==='rendered')) {setRendered(true);return}
    let mounted=true
    actionRef.current({component_version:component.component_version,status:'rendered'})
      .then(()=>{if(mounted)setRendered(true)})
      .catch(()=>{if(mounted)setError('界面回执未送达，请刷新后重试。')})
    return()=>{mounted=false}
  },[component.component_instance_id])
  const submit=async(review_status:string)=>{
    setPending(true);setError('')
    try {await onAction({component_version:component.component_version,status:'submitted',review_status,text,
      ...(latest?{supersedes_event_id:latest.event_id}:{})});onReturn?.()}
    catch(e){setError(e instanceof Error?e.message:'未保存，请重试。')}
    finally{setPending(false)}
  }
  const dynamicTitle = (typeof component.config?.title === 'string' && component.config.title.trim()) || ''
  const c06Title = dynamicTitle || '这样理解对吗？'
  const c06Prompt = typeof component.config?.prompt === 'string' && component.config.prompt.trim() && component.config.prompt.trim() !== c06Title ? component.config.prompt.trim() : ''
  return <section className="live-component" aria-label={dynamicTitle || (component.component_id==='C06'?'语义核对':componentTitles[component.component_id]||'话题回顾')} data-component-instance={component.component_instance_id}>
    {component.component_id==='C03'?<fieldset disabled={!rendered||disabled} style={{border:0,padding:0,margin:0}}>{children}</fieldset>:component.component_id!=='C06'?<StructuredComponent quotes={quotes} revision={revision} onReturn={onReturn} component={component} disabled={!rendered||disabled} base={base} token={token} images={images} uploadImage={uploadImage} request={request} storage={storage} emptyFamiliesMessage={emptyFamiliesMessage} submit={data=>onAction({component_version:component.component_version,status:'submitted',data,...(latest?{supersedes_event_id:latest.event_id}:{})}).then(()=>onReturn?.())} skip={()=>onAction({component_version:component.component_version,status:'skipped'})}/>:<>
      <div className="component-header-row">
        <div className="component-title-wrap">
          <h1>{c06Title}</h1>
          {c06Prompt&&<p className="canvas-subtitle">{c06Prompt}</p>}
        </div>
      </div>
      <div className="component-body">
        <EditableText label="核对表述" value={text} onChange={setText}/>
      </div>
      <CanvasActions>
        {error&&<p className="canvas-action-message is-error" role="alert">{error}</p>}
        <div className="aid-actions"><button className="canvas-primary" disabled={!rendered||disabled||pending||!text.trim()} onClick={()=>submit('confirmed')}>保存</button></div>
      </CanvasActions>
    </>}
    {component.component_id!=='C06'&&error&&<p role="alert">{error}</p>}
  </section>
}
