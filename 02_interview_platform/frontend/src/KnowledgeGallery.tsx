import { useEffect, useState } from 'react'

type Photo = {id:string; title:string; type:string; source_page?:string; model?:string}

/** Public references stay hidden until the participant asks to browse them. */
export function KnowledgeGallery({base,token}:{base:string;token:string}) {
  const [photos,setPhotos]=useState<Photo[]>([]),[selected,setSelected]=useState<Photo|null>(null)
  const [url,setUrl]=useState(''),[error,setError]=useState('')
  useEffect(()=>{
    let alive=true
    fetch('/api'+base+'/knowledge/resources/visual_index',{headers:{Authorization:`Bearer ${token}`}})
      .then(async response=>response.ok?response.json():null)
      .then(value=>{if(alive&&Array.isArray(value?.data))setPhotos(value.data.filter((item:Photo)=>item.type==='real_product_photo'))})
      .catch(()=>{if(alive)setError('参照图库暂不可用，可以继续口述。')})
    return()=>{alive=false}
  },[base,token])
  useEffect(()=>{
    if(!selected)return
    let alive=true,object=''
    fetch('/api'+base+'/knowledge/assets/'+encodeURIComponent(selected.id),{headers:{Authorization:`Bearer ${token}`}})
      .then(async response=>{if(!response.ok)throw Error('asset');return response.blob()})
      .then(blob=>{if(alive){object=URL.createObjectURL(blob);setUrl(object)}})
      .catch(()=>{if(alive)setError('图片暂不可用，可以用文字或语音描述。')})
    return()=>{alive=false;if(object)URL.revokeObjectURL(object);setUrl('')}
  },[base,token,selected])
  if(!photos.length&&!error)return null
  return <details><summary>查看设备参照图片</summary>
    <p>这些图片来自不同机型，仅供辨认，不表示您使用的是其中某一款。也可以继续用语音或文字说明。</p>
    <div className="image-list">{photos.map(photo=><button key={photo.id} onClick={()=>{setError('');setSelected(photo)}}>{photo.title}</button>)}</div>
    {selected&&url&&<figure><img src={url} alt={selected.title} style={{maxWidth:'100%',maxHeight:400,objectFit:'contain'}}/>
      <figcaption>{selected.title} · <a href={selected.source_page} target="_blank" rel="noreferrer">图片来源</a></figcaption></figure>}
    {error&&<p role="status">{error}</p>}
  </details>
}
