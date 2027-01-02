import { useLayoutEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import type { ParticipantView } from '../src/register/model'
import '@yonder/participant-ui/style.css'
import '@yonder/participant-ui/vivid.css'
import { ConsentScreen, type Study } from '@yonder/participant-ui/ConsentScreen'
import { applyTheme } from '@yonder/participant-ui/theme'

const topic = '访谈主题'

function Preview({ view }: { view: ParticipantView }) {
  const { profile, voiceAvailable } = view
  const [authorized, authorize] = useState(false)
  const { theme_primary } = profile
  useLayoutEffect(() => {
    applyTheme(theme_primary)
  }, [theme_primary])
  const study: Study = {
    study_id: 'preview',
    title: topic,
    purpose: '',
    kb_version: '',
    session_kind: 'internal_test',
    voice_available: voiceAvailable,
    consent_text: '',
    retention_text: '',
  }
  return (
    <div
      className="vivid-viewport"
      onClickCapture={(event) => {
        // The real component requests getUserMedia here. Preview only the local permission state.
        if ((event.target as Element).closest('.vivid-btn-auth')) {
          event.stopPropagation()
          authorize(true)
        }
      }}
    >
      <ConsentScreen
        topic={topic}
        study={study}
        participantInfo={{ name: '' }}
        adminInfo={{
          name: profile.name,
          organization: profile.organization,
          title: profile.title,
          show_org_in_consent: profile.show_org_in_consent,
          show_title_in_consent: profile.show_title_in_consent,
          avatar_image: profile.avatar_image,
          theme_primary,
          logo_watermark: profile.use_logo_watermark ? profile.organization_logo : null,
        }}
        authorized={authorized}
        onAuthorizedChange={authorize}
        initialMode="text"
      />
    </div>
  )
}

// A sandboxed srcdoc has its own viewport and no origin storage. The only input
// comes over the channel supplied by the embedding page, never a URL or API.
const root = createRoot(document.getElementById('root')!)
window.addEventListener(
  'message',
  (event) => {
    if (event.source !== parent || !event.ports[0]) return
    const port = event.ports[0]
    port.onmessage = ({ data }: MessageEvent<ParticipantView>) => {
      root.render(<Preview view={data} />)
    }
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !document.querySelector('[role=dialog]')) port.postMessage('back')
    })
  },
  { once: true },
)
