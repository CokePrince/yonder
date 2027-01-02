"""Browser regression for single microphone capture; LiveKit transport is stubbed.

Run with a Vite server at 127.0.0.1:5173 and Playwright Chromium installed.
"""
from playwright.sync_api import sync_playwright


LIVEKIT = """
export const Track = {Kind:{Audio:'audio'}, Source:{Microphone:'microphone'}};
export const RoomEvent = {TrackSubscribed:'sub',TrackUnsubscribed:'unsub',DataReceived:'data',Disconnected:'disconnect'};
export class Room {
  constructor(){
    this.handlers={}; this.publication=null; window.testRoom=this;
    this.localParticipant={
      getTrackPublication:()=>this.publication,
      publishTrack:async(track)=>{this.publication={track};window.publishedTrack=track},
      setMicrophoneEnabled:async(enabled)=>{if(this.publication)this.publication.track.enabled=enabled;else if(enabled)throw Error('unexpected device capture')}
    };
  }
  on(event,handler){this.handlers[event]=handler}
  async connect(){} async startAudio(){}
  async disconnect(){this.publication?.track.stop();this.handlers.disconnect?.()}
}
"""


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel='chrome', headless=True, args=['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'])
        page = browser.new_page(permissions=['microphone'])
        page.route('**/node_modules/.vite/deps/livekit-client.js*', lambda route: route.fulfill(status=200, content_type='application/javascript', body=LIVEKIT))
        page.goto('http://127.0.0.1:5173/')
        page.evaluate("""async()=>{
          const real=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          window.captures=0;window.states=[];window.errors=[];
          navigator.mediaDevices.getUserMedia=async(...args)=>{
            if(++window.captures>1)throw Error('device already in use');
            const stream=await real(...args);window.originalTrack=stream.getAudioTracks()[0];return stream;
          };
          window.fetch=async()=>({ok:true,json:async()=>({url:'ws://mock',token:'mock'})});
          const React=(await import('/node_modules/.vite/deps/react.js')).default;
          const {createRoot}=(await import('/node_modules/.vite/deps/react-dom_client.js')).default;
          const {VoicePanel}=await import('/src/VoicePanel.tsx');
          const host=document.createElement('div');document.body.appendChild(host);
          window.voiceRef=React.createRef();window.voiceRoot=createRoot(host);
          window.voiceRoot.render(React.createElement(VoicePanel,{ref:window.voiceRef,sessionId:'test',token:'test',enabled:true,recording:false,initialConnect:true,onConnected:value=>window.states.push(value),onError:value=>window.errors.push(value)}));
        }""")
        page.wait_for_function('window.states.includes(true)')
        assert page.evaluate('window.captures === 1 && window.originalTrack !== window.publishedTrack && window.publishedTrack.readyState === "live"')
        page.evaluate('window.voiceRef.current.toggle()')
        page.wait_for_function('window.states.at(-1) === false')
        assert page.evaluate('!window.publishedTrack.enabled && window.originalTrack.enabled && window.originalTrack.readyState === "live"')
        page.evaluate('window.voiceRef.current.toggle()')
        page.wait_for_function('window.states.at(-1) === true')
        assert page.evaluate('window.publishedTrack.enabled && window.captures === 1 && window.errors.length === 0')
        page.evaluate('window.voiceRoot.unmount()')
        page.wait_for_function('window.originalTrack.readyState === "ended" && window.publishedTrack.readyState === "ended"')
        print('PASS: one capture, automatic connection, mute/unmute, and cleanup (stubbed LiveKit)')
        browser.close()


if __name__ == '__main__':
    main()
