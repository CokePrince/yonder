import React, { useEffect, useState } from 'react'
import {
  ChevronLeftIcon,
  ChevronRightIcon,
  UserIcon,
  FileLinesIcon,
  InfoCircleIcon,
  MicOutlineIcon,
  KeyboardOutlineIcon,
  CheckIcon,
  ArrowRightIcon,
  SpinnerIcon,
} from './VividIcons'
import { StartInkLandscape } from './StartInkLandscape'

export type Study = {
  study_id: string
  title: string
  purpose: string
  consent_text: string
  retention_text: string
  session_kind: string
  kb_version: string
  voice_available: boolean
  opening_question?: string
}

export type ConsentAdminInfo = {
  name?: string
  organization?: string
  title?: string
  show_in_consent?: boolean
  show_org_in_consent?: boolean
  show_title_in_consent?: boolean
  theme_primary?: string
  avatar_image?: string | null
  logo_watermark?: string | null
}

export function ConsentHost({ adminInfo, administeredBy }: {
  adminInfo?: ConsentAdminInfo | null
  administeredBy?: string
}) {
  const name = adminInfo?.name?.trim() || administeredBy || '平台管理员'
  const organization = adminInfo?.show_org_in_consent !== false ? adminInfo?.organization?.trim() : ''
  const title = adminInfo?.show_title_in_consent !== false ? adminInfo?.title?.trim() : ''
  return (
    <div className="vivid-consent-host">
      {adminInfo?.avatar_image && (
        <img className="vivid-consent-avatar" src={adminInfo.avatar_image} alt="" />
      )}
      <div className="vivid-consent-host-text">
        <div className="vivid-consent-host-identity">
          <strong>{name}</strong>
          <span>{[organization, title || '访谈管理者'].filter(Boolean).join(' · ')}</span>
        </div>
        <p>本次访谈由 AI 主持</p>
      </div>
    </div>
  )
}

export function ConsentLogoWatermark({ src }: { src: string }) {
  return <img className="vivid-consent-logo-watermark" src={src} alt="" aria-hidden="true" />
}

export type ConsentScreenProps = {
  topic?: string
  participantId?: string
  administeredBy?: string
  participantInfo?: { name?: string; organization?: string; title?: string } | null
  adminInfo?: ConsentAdminInfo | null
  onBack?: () => void
  onStartInterview?: (mode: 'voice' | 'text', consent: { image_upload: boolean; third_party_model: boolean; audio_processing: boolean }) => void
  initialMode?: 'voice' | 'text'
  initialAuthorized?: boolean
  initialAgreed?: boolean
  authorized?: boolean
  onAuthorizedChange?: (authorized: boolean) => void
  agreed?: boolean
  onAgreedChange?: (agreed: boolean) => void
  study?: Study | null
  busy?: boolean
  standalone?: boolean
}

export function ConsentScreen({
  topic = '涡旋振荡器使用体验',
  participantId = '',
  administeredBy,
  participantInfo = null,
  adminInfo = null,
  onBack,
  onStartInterview,
  initialMode = 'text',
  initialAuthorized = false,
  initialAgreed = false,
  authorized: controlledAuthorized,
  onAuthorizedChange,
  agreed: controlledAgreed,
  onAgreedChange,
  study,
  busy = false,
  standalone = false,
}: ConsentScreenProps) {
  const voiceAvailable = !!study?.voice_available
  const [mode, setMode] = useState<'voice' | 'text'>(() => (voiceAvailable ? initialMode : 'text'))
  const [internalAuthorized, setInternalAuthorized] = useState(initialAuthorized)
  const [internalAgreed, setInternalAgreed] = useState(initialAgreed)
  const [showDetails, setShowDetails] = useState(false)
  const [authError, setAuthError] = useState('')

  useEffect(() => {
    if (!voiceAvailable && mode === 'voice') {
      setMode('text')
    }
  }, [voiceAvailable, mode])

  const authorized = controlledAuthorized !== undefined ? controlledAuthorized : internalAuthorized
  const setAuthorized = (val: boolean) => {
    setInternalAuthorized(val)
    onAuthorizedChange?.(val)
  }

  const agreed = controlledAgreed !== undefined ? controlledAgreed : internalAgreed
  const setAgreed = (val: boolean) => {
    setInternalAgreed(val)
    onAgreedChange?.(val)
  }

  // Handle requesting microphone permission
  const handleRequestMic = async () => {
    setAuthError('')
    if (navigator?.mediaDevices?.getUserMedia) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        // Once authorized, stop all audio tracks immediately (it's just a permission check)
        stream.getTracks().forEach(track => track.stop())
        setAuthorized(true)
      } catch (err) {
        console.warn('Microphone permission request failed or rejected:', err)
        setAuthorized(false)
        setAuthError('麦克风不可用，请允许浏览器使用麦克风后重试。')
      }
    } else {
      setAuthorized(false)
      setAuthError('当前环境无法使用麦克风，请使用支持麦克风的浏览器。')
    }
  }

  const canStart = !!onStartInterview && !!study && agreed && (mode === 'text' || (voiceAvailable && authorized))

  const handleStart = () => {
    if (!canStart || busy) return
    onStartInterview?.(mode, { image_upload: true, third_party_model: true, audio_processing: mode === 'voice' && authorized })
  }

  return (
    <div className={`vivid-phone-screen ${standalone ? 'standalone' : ''}`}>
      {adminInfo?.logo_watermark
        ? <ConsentLogoWatermark src={adminInfo.logo_watermark} />
        : <StartInkLandscape lifted />}

      {/* Main Content Area */}
      <div className="vivid-content vivid-consent-content">
        {/* Top Navigation Bar: < 返回 */}
        <div className="vivid-nav-bar">
          <button
            type="button"
            className="vivid-nav-back-btn"
            disabled={!onBack}
            onClick={onBack}
            aria-label="返回上一步"
          >
            <ChevronLeftIcon size={18} />
            <span>返回</span>
          </button>
        </div>

        {/* Page Title & Context Header */}
        <header className="vivid-consent-header">
          <h1 className="vivid-consent-title">开始之前</h1>
          <p className="vivid-consent-subtitle">
            {(() => {
              const participantDisplay = participantInfo
                ? [participantInfo.organization, participantInfo.name, participantInfo.title].filter(Boolean).join(' ')
                : ''
              return participantDisplay
                ? `${topic} · ${participantDisplay}`
                : (participantId ? `${topic} · ${participantId}` : topic)
            })()}
          </p>
          <ConsentHost adminInfo={adminInfo} administeredBy={administeredBy} />
        </header>

        {/* Informational & Permission Rows */}
        <div className="vivid-consent-rows">
          {/* Row 1: 自主参与 */}
          <div className="vivid-consent-row">
            <div className="vivid-consent-icon-box">
              <UserIcon size={22} />
            </div>
            <div className="vivid-consent-text-box">
              <div className="vivid-consent-row-title">自主参与</div>
              <div className="vivid-consent-row-desc">
                您可以跳过问题，也可以随时退出。
              </div>
            </div>
          </div>

          {/* Row 2: 记录与使用 */}
          <div className="vivid-consent-row">
            <div className="vivid-consent-icon-box">
              <FileLinesIcon size={22} />
            </div>
            <div className="vivid-consent-text-box">
              <div className="vivid-consent-row-title">记录与使用</div>
              <div className="vivid-consent-row-desc">
                {voiceAvailable
                  ? '访谈文字与操作记录会保存，用于本次研究分析；开启对话模式时还会保存访谈录音与助手语音。'
                  : '访谈文字与操作记录会保存，用于本次研究分析。'}
              </div>
            </div>
          </div>

          {/* Row 3: 数据处理与研究说明 */}
          <div
            className="vivid-consent-row vivid-clickable-row"
            onClick={() => setShowDetails(true)}
            role="button"
            tabIndex={0}
            onKeyDown={e => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                setShowDetails(true)
              }
            }}
          >
            <div className="vivid-consent-icon-box">
              <InfoCircleIcon size={22} />
            </div>
            <div className="vivid-consent-text-box">
              <div className="vivid-consent-row-title">数据处理与研究说明</div>
              <div className="vivid-consent-row-desc">
                AI 服务、保存期限及研究者联系方式
              </div>
            </div>
            <div className="vivid-consent-row-arrow">
              <ChevronRightIcon size={20} />
            </div>
          </div>

          {/* Row 4: 麦克风权限 */}
          {voiceAvailable && (
            <div className="vivid-consent-row">
              <div className="vivid-consent-icon-box">
                <MicOutlineIcon size={22} />
              </div>
              <div className="vivid-consent-text-box">
                <div className="vivid-consent-row-title">麦克风权限</div>
                <div className="vivid-consent-row-desc">
                  {mode === 'voice'
                    ? '对话模式需先授权麦克风，用于实时通话与保存访谈录音。'
                    : '文字模式可直接开始；如需中途切到语音，可先授权或在访谈中授权。'}
                </div>
              </div>
              <div className="vivid-consent-row-action">
                {!authorized ? (
                  <button
                    type="button"
                    className="vivid-btn-auth"
                    onClick={handleRequestMic}
                    disabled={busy}
                  >
                    授权
                  </button>
                ) : (
                  <div className="vivid-auth-status-badge">
                    <CheckIcon size={16} />
                    <span>已授权</span>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        {/* Checkbox: 我已阅读并同意本次研究说明 */}
        <div className="vivid-agreement-row">
          <label className="vivid-checkbox-label">
            <input
              type="checkbox"
              className="vivid-hidden-checkbox"
              aria-label="我已阅读说明，同意参与并处理必要的访谈文字。"
              checked={agreed}
              onChange={e => setAgreed(e.target.checked)}
            />
            <span className={`vivid-custom-checkbox ${agreed ? 'checked' : ''}`}>
              {agreed && <CheckIcon size={14} className="vivid-check-svg" />}
            </span>
            <span className="vivid-agreement-text">
              我已阅读并同意本次
              <button
                type="button"
                className="vivid-agreement-link"
                onClick={e => {
                  e.preventDefault()
                  e.stopPropagation()
                  setShowDetails(true)
                }}
              >
                研究说明
              </button>
            </span>
          </label>
        </div>

        {authError && <p role="alert">{authError}</p>}

        {/* Bottom Action Area: Mode Switcher & Start Button */}
        <div className="vivid-bottom-action-bar">
          {/* Mode Switcher Pill */}
          <div className="vivid-mode-pill-container" role="radiogroup" aria-label="访谈模式选择">
            <button
              type="button"
              role="radio"
              aria-checked={mode === 'voice'}
              disabled={!voiceAvailable}
              className={`vivid-mode-pill-btn ${mode === 'voice' ? 'active' : ''}`}
              onClick={() => setMode('voice')}
            >
              <MicOutlineIcon size={18} />
              <span>对话</span>
            </button>
            <button
              type="button"
              role="radio"
              aria-checked={mode === 'text'}
              className={`vivid-mode-pill-btn ${mode === 'text' ? 'active' : ''}`}
              onClick={() => setMode('text')}
            >
              <KeyboardOutlineIcon size={18} />
              <span>键盘</span>
            </button>
          </div>

          {/* Start Button */}
          <button
            type="button"
            className={`vivid-btn-start ${busy ? 'is-busy' : canStart ? 'enabled' : 'disabled'}`}
            disabled={!canStart || busy}
            aria-label={busy ? '正在启动访谈…' : '同意并继续'}
            onClick={handleStart}
          >
            <span>开始</span>
            {busy ? <SpinnerIcon size={18} className="vivid-spinner" /> : <ArrowRightIcon size={18} />}
          </button>
        </div>

        {/* Subtext: 访谈中可随时切换 */}
        <div className="vivid-bottom-switch-hint">{voiceAvailable ? '访谈中可随时切换' : '当前仅支持文字访谈'}</div>
      </div>

      {/* Research Details Bottom Sheet / Modal */}
      {showDetails && (
        <div className="vivid-modal-backdrop" onClick={() => setShowDetails(false)}>
          <div
            className="vivid-modal-card"
            onClick={e => e.stopPropagation()}
            role="dialog"
            aria-modal="true"
          >
            <div className="vivid-modal-drag-indicator" />
            <h3 className="vivid-modal-title">数据处理与研究说明</h3>
            <div className="vivid-modal-content">
              <h4>1. 关于本次访谈</h4>
              <p>
                {study?.consent_text ||
                  '正在读取本次访谈说明。'}
              </p>

              <h4>2. 数据保存与删除</h4>
              <p>
                {study?.retention_text ||
                  '访谈结束后，您可以随时在工作台撤回授权或申请清除所有个人数据。研究团队严格遵循学术伦理与隐私保护规范，不记录任何与研究无关的敏感隐私信息。'}
              </p>

              <h4>3. AI 服务与第三方模型</h4>
              <p>
                同意本研究说明后，访谈文字可交由研究者配置的第三方模型生成追问与表述核对，您主动上传的图片可用于访谈。麦克风录音及对话模式的助手语音会分段保存在本研究服务器，与会话记录关联；暂停或结束后停止录制。您可以撤回授权或删除会话及关联录音。保存期限、处理方与联系方式以本研究说明为准。
              </p>

              <h4>4. 研究者联系方式</h4>
              <p>如对研究流程、隐私权益或数据处理有任何疑问，可随时联系课题研究团队。</p>
            </div>
            <button
              type="button"
              className="vivid-btn-primary vivid-modal-close-btn"
              onClick={() => setShowDetails(false)}
            >
              我知道了
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
