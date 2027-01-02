import { forwardRef, useEffect, useImperativeHandle, useRef } from 'react'
import { Room, RoomEvent, Track } from 'livekit-client'

export type VoiceControls = { toggle: () => void; flush: () => Promise<void> }
type Props = {
  sessionId: string; token: string; enabled: boolean; recording: boolean; initialConnect: boolean
  playbackEnabled?: boolean; actionId?: string
  onPlaybackStarted?: (actionId:string) => void
  onRefresh?: () => void | Promise<unknown>; onError?: (message:string) => void
  onConnected?: (connected:boolean) => void; onLevel?: (level:number) => void
  onSpectrum?: (spectrum:number[]) => void
  onSpeechActivity?: (speaking:boolean) => void
  onTranscript?: (text:string) => void
  onWaiting?: (waiting:boolean) => void
}

// The existing dock owns the controls. This component adds no visible UI.
export const VoicePanel = forwardRef<VoiceControls, Props>(function VoicePanel(props, ref) {
  const latest = useRef(props); latest.current = props
  const audio = useRef<HTMLDivElement>(null)
  const controls = useRef<VoiceControls>({toggle:()=>{},flush:async()=>{}})
  useImperativeHandle(ref,()=>({toggle:()=>controls.current.toggle(),flush:()=>controls.current.flush()}),[])

  const enablePlayback=useRef<()=>void>(()=>{})
  useEffect(()=>{audio.current?.querySelectorAll('audio').forEach(el=>{el.muted=!props.playbackEnabled});if(props.playbackEnabled)enablePlayback.current()},[props.playbackEnabled])

  useEffect(()=>{
    if (!props.enabled) return
    let disposed=false, current:Room|null=null, connecting=false, mic:MediaStream|null=null
    let context:AudioContext|null=null, destination:MediaStreamAudioDestinationNode|null=null
    let recorder:MediaRecorder|null=null, timer:number|undefined, frame=0, micFrame=0
    let talking=false, lastVoice=0, voiceStarted=0, microphoneOn=false, speechAction="", announcedAction=""
    let uploads=Promise.resolve(), rotating=Promise.resolve()
    const pendingUploads:(()=>Promise<void>)[]=[]
    const remoteSources=new Map<Track,MediaStreamAudioSourceNode>()
    const fail=(message:string)=>latest.current.onError?.(message)
    const upload=(blob:Blob)=>{
      const id=crypto.randomUUID()
      const task=async()=>{
        for(let attempt=0;attempt<3;attempt++) {
          try {
            const form=new FormData();form.set('file',blob,'recording.webm');form.set('idempotency_key',id);form.set('recording','true')
            const response=await fetch(`/api/sessions/${props.sessionId}/media/upload`,{method:'POST',headers:{Authorization:`Bearer ${props.token}`},body:form})
            if(!response.ok)throw Error('录音保存失败')
            return
          } catch(error){if(attempt===2)throw error}
        }
      }
      pendingUploads.push(task)
      drain()
      void uploads.catch(()=>fail('录音尚未保存，请检查连接后再退出。'))
    }
    const drain=()=>{
      uploads=uploads.catch(()=>{}).then(async()=>{
        while(pendingUploads.length){await pendingUploads[0]();pendingUploads.shift()}
      })
      return uploads
    }
    const begin=()=>{
      if(disposed||!destination||!props.recording)return
      const next=new MediaRecorder(destination.stream);recorder=next
      const chunks:Blob[]=[]
      const started=Date.now()
      next.ondataavailable=event=>{if(event.data.size)chunks.push(event.data)}
      next.onstop=()=>{if(chunks.length&&Date.now()-started>150)upload(new Blob(chunks,{type:next.mimeType||chunks[0].type}))}
      next.start()
    }
    const rotate=(restart=true)=>{
      rotating=rotating.catch(()=>{}).then(async()=>{
        const previous=recorder
        if(previous?.state==='recording') {
          await new Promise<void>(resolve=>{previous.addEventListener('stop',()=>resolve(),{once:true});previous.stop()})
        }
        if(restart)begin()
        await drain()
      })
      return rotating
    }
    const disconnect=async()=>{
      const previous=current;current=null
      await previous?.disconnect()
      audio.current?.replaceChildren();latest.current.onConnected?.(false);latest.current.onLevel?.(0)
      latest.current.onWaiting?.(false);latest.current.onSpeechActivity?.(false)
    }
    const setMicrophone=async(room:Room, enabled:boolean)=>{
      if(enabled&&!room.localParticipant.getTrackPublication(Track.Source.Microphone)){
        const source=mic?.getAudioTracks()[0]
        if(!source||source.readyState!=='live')throw Error('microphone unavailable')
        // Publish a clone of the recording stream so LiveKit never opens a second device.
        const track=source.clone()
        try {await room.localParticipant.publishTrack(track,{source:Track.Source.Microphone})}
        catch(error){track.stop();throw error}
      }else await room.localParticipant.setMicrophoneEnabled(enabled)
      microphoneOn=enabled;latest.current.onConnected?.(enabled)
    }
    const connect=async(microphone=true)=>{
      if(disposed||connecting||current)return
      connecting=true
      const room=new Room({adaptiveStream:false,dynacast:false});current=room
      room.on(RoomEvent.TrackSubscribed,track=>{
        if(track.kind!==Track.Kind.Audio)return
        const element=track.attach();element.muted=!latest.current.playbackEnabled;audio.current?.appendChild(element)
        void element.play().catch(()=>fail('主持人声音播放受阻，请点击麦克风重新连接。'))
        if(context&&destination) {
          const source=context.createMediaStreamSource(new MediaStream([track.mediaStreamTrack]))
          source.connect(destination);remoteSources.set(track,source)
          const analyser=context.createAnalyser();analyser.fftSize=256;source.connect(analyser)
          const data=new Uint8Array(analyser.fftSize)
          const measure=()=>{
            if(disposed||current!==room||!remoteSources.has(track))return
            analyser.getByteTimeDomainData(data)
            const rms=Math.sqrt(data.reduce((sum,n)=>sum+((n-128)/128)**2,0)/data.length)
            latest.current.onLevel?.(latest.current.playbackEnabled&&rms>.003?Math.min(1,rms*8):0)
            const action=speechAction||latest.current.actionId
            if(rms>.003&&latest.current.playbackEnabled&&action&&announcedAction!==action){announcedAction=action;latest.current.onPlaybackStarted?.(action)}
            frame=requestAnimationFrame(measure)
          };measure()
        }
      })
      room.on(RoomEvent.TrackUnsubscribed,track=>{track.detach().forEach(el=>el.remove());remoteSources.get(track)?.disconnect();remoteSources.delete(track);latest.current.onLevel?.(0)})
      room.on(RoomEvent.ParticipantDisconnected,participant=>{
        if(participant.identity==='voice-worker-'+props.sessionId){
          latest.current.onWaiting?.(false)
          latest.current.onConnected?.(false)
          fail('主持人语音连接中断，请点击麦克风重新连接或使用文字交流。')
        }
      })
      room.on(RoomEvent.DataReceived,(payload,participant,_kind,topic)=>{
        if(topic!=='interview-state'||participant?.identity!=='voice-worker-'+props.sessionId)return
        try {const data=JSON.parse(new TextDecoder().decode(payload));if(data.type==='assistant.speech.starting'){speechAction=data.action_id;return}if(data.type==='assistant.generating'){if(data.active===true){if(data.text)latest.current.onTranscript?.(data.text);latest.current.onWaiting?.(true)}else{void Promise.resolve(latest.current.onRefresh?.()).then(()=>latest.current.onWaiting?.(false))}}} catch { /* Ignore unrelated packets. */ }
      })
      room.on(RoomEvent.Disconnected,()=>{if(current===room){current=null;latest.current.onConnected?.(false);latest.current.onLevel?.(0);latest.current.onWaiting?.(false);latest.current.onSpeechActivity?.(false)}})
      try {
        let response=await fetch(`/api/sessions/${props.sessionId}/livekit-token`,{method:'POST',headers:{Authorization:`Bearer ${props.token}`}})
        if(!response.ok && response.status===503 && microphone) {
          // If local worker is still starting up, retry once after a short wait
          await new Promise(r=>setTimeout(r,1500))
          if(disposed)return
          response=await fetch(`/api/sessions/${props.sessionId}/livekit-token`,{method:'POST',headers:{Authorization:`Bearer ${props.token}`}})
        }
        if(!response.ok)throw Error(`voice unavailable (${response.status})`)
        const connection=await response.json() as {url:string;token:string}
        if(disposed)return
        await room.connect(connection.url,connection.token)
        if(disposed){await room.disconnect();return}
        try {
          await room.startAudio()
        } catch (audioErr) {
          console.warn('Autoplay prevented room.startAudio(), will resume on first user interaction:', audioErr)
        }
        try {
          await context?.resume()
        } catch (ctxErr) {
          console.warn('Autoplay prevented context.resume():', ctxErr)
        }
        await setMicrophone(room,microphone)
      } catch (err) {
        console.warn('Voice connect failed:', err)
        await disconnect()
        if(!disposed)fail('语音连接或麦克风不可用，请点击麦克风重试。')
      }
      finally {connecting=false}
    }
    const ready=(async()=>{
      try {
        mic=await navigator.mediaDevices.getUserMedia({audio:true})
        if(disposed){mic.getTracks().forEach(track=>track.stop());return}
        context=new AudioContext()
        try { await context.resume() } catch { /* Resumes on user gesture */ }
        destination=context.createMediaStreamDestination()
        const micSource=context.createMediaStreamSource(mic)
        micSource.connect(destination)
        const micAnalyser=context.createAnalyser();micAnalyser.fftSize=2048;micAnalyser.smoothingTimeConstant=.7
        micSource.connect(micAnalyser)
        const frequencyData=new Uint8Array(micAnalyser.frequencyBinCount)
        const timeData=new Uint8Array(micAnalyser.fftSize)
        const measureMicrophone=()=>{
          if(disposed)return
          micAnalyser.getByteFrequencyData(frequencyData)
          // Only report sustained speech and its trailing silence, not idle silence.
          micAnalyser.getByteTimeDomainData(timeData)
          const rms=Math.sqrt(timeData.reduce((sum,n)=>sum+((n-128)/128)**2,0)/timeData.length)
          const now=performance.now()
          if(current&&microphoneOn&&rms>.025){
            lastVoice=now
            if(!voiceStarted)voiceStarted=now
            if(!talking&&now-voiceStarted>120){talking=true;latest.current.onSpeechActivity?.(true)}
          }else{
            if(talking&&now-lastVoice>550){talking=false;voiceStarted=0;latest.current.onSpeechActivity?.(false)}
            else if(!talking)voiceStarted=0
          }
          // Mirror the speech bands across the centre: bass at both ends,
          // consonants toward the middle. Compress amplitudes to retain quiet bands.
          const bands=Array.from({length:12},(_,i)=>{
            const start=Math.max(1,Math.floor(100*Math.pow(32,i/12)*micAnalyser.fftSize/context!.sampleRate))
            const end=Math.min(frequencyData.length,Math.max(start+1,Math.ceil(100*Math.pow(32,(i+1)/12)*micAnalyser.fftSize/context!.sampleRate)))
            let peak=0;for(let bin=start;bin<end;bin++)peak=Math.max(peak,frequencyData[bin])
            return Math.min(1,Math.pow(peak/255,.65))
          })
          const spectrum=[...bands,...bands.slice().reverse()]
          latest.current.onSpectrum?.(spectrum)
          micFrame=requestAnimationFrame(measureMicrophone)
        };measureMicrophone()
        begin();timer=window.setInterval(()=>{void rotate().catch(()=>{})},15000)
        if(props.initialConnect||latest.current.playbackEnabled)await connect(props.initialConnect)
      } catch (err) {
        console.warn('Microphone stream initialization failed:', err)
        if(!disposed)fail('麦克风录音不可用，请检查浏览器权限。')
      }
    })()
    enablePlayback.current=()=>{void ready.then(()=>{if(!current)return connect(false)})}
    controls.current={toggle:()=>{void ready.then(async()=>{
      if(context && context.state === 'suspended'){
        try { await context.resume() } catch {}
      }
      if(!current){await connect();return}
      try{
        if(current.canPlaybackAudio === false){
          try { await current.startAudio() } catch {}
        }
        await setMicrophone(current,!microphoneOn)
      }catch{fail('语音连接或麦克风不可用，请点击麦克风重试。')}
    })},flush:async()=>{await ready;await rotate()}}
    return ()=>{
      disposed=true;clearInterval(timer);cancelAnimationFrame(frame);cancelAnimationFrame(micFrame);latest.current.onSpectrum?.([])
      void rotate(false).catch(()=>{})
      void disconnect();mic?.getTracks().forEach(track=>track.stop());void context?.close()
      enablePlayback.current=()=>{};controls.current={toggle:()=>{},flush:async()=>{}}
    }
  },[props.enabled,props.sessionId,props.token,props.recording])
  return <div ref={audio} hidden aria-hidden="true" />
})
