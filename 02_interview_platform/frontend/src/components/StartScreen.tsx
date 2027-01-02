import React, { useState, useEffect, useRef } from 'react'
import {
  ChevronDownIcon,
  ChevronUpIcon,
  SearchIcon,
  CheckIcon,
  ArrowRightIcon,
} from '@yonder/participant-ui/VividIcons'
import { StartInkLandscape } from '@yonder/participant-ui/StartInkLandscape'

export type StartScreenProps = {
  participantId?: string
  onParticipantIdChange?: (id: string) => void
  topic?: string
  onTopicChange?: (topic: string) => void
  topics?: string[]
  onAddTopic?: (newTopic: string) => void
  onNext?: () => void
  defaultExpanded?: boolean
  standalone?: boolean
  canCreateTopic?: boolean
  participantError?: string
  participantInfo?: { name?: string; organization?: string; title?: string } | null
  isVerifying?: boolean
}

const DEFAULT_TOPICS = ['涡旋振荡器使用体验', '实验室设备使用体验']

export function StartScreen({
  participantId = '',
  onParticipantIdChange,
  topic = '涡旋振荡器使用体验',
  onTopicChange,
  topics = DEFAULT_TOPICS,
  onAddTopic,
  onNext,
  defaultExpanded = false,
  standalone = false,
  canCreateTopic = true,
  participantError = '',
  participantInfo = null,
  isVerifying = false,
}: StartScreenProps) {
  const [localId, setLocalId] = useState(participantId)
  const [localTopic, setLocalTopic] = useState(topic)
  const [topicList, setTopicList] = useState<string[]>(topics)
  const [expanded, setExpanded] = useState(defaultExpanded)
  const [enteringParticipantId, setEnteringParticipantId] = useState(false)
  const [searchQuery, setSearchQuery] = useState('')
  const suppressBlurRef = useRef(false)

  const currentId = onParticipantIdChange ? participantId : localId
  const currentTopic = onTopicChange ? topic : localTopic
  const lifted = expanded || enteringParticipantId || isVerifying

  const isSingleTopicReadOnly = (topics.length === 1 || topicList.length === 1) && !canCreateTopic
  const singleTopic = topics[0] || topicList[0] || currentTopic

  useEffect(() => {
    if (topics && topics.length > 0) {
      setTopicList(topics)
    }
  }, [topics])

  useEffect(() => {
    if (isSingleTopicReadOnly && singleTopic) {
      if (currentTopic !== singleTopic) {
        setLocalTopic(singleTopic)
        onTopicChange?.(singleTopic)
      }
    }
  }, [isSingleTopicReadOnly, singleTopic, currentTopic, onTopicChange])

  // 手机端软键盘防遮挡：监听 visualViewport 动态保持活动输入框居中
  useEffect(() => {
    if (!window.visualViewport) return
    const handleViewportResize = () => {
      const activeEl = document.activeElement
      if (activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA')) {
        setTimeout(() => {
          activeEl.scrollIntoView({ behavior: 'smooth', block: 'center' })
        }, 120)
      }
    }
    const vp = window.visualViewport
    vp.addEventListener('resize', handleViewportResize)
    return () => vp.removeEventListener('resize', handleViewportResize)
  }, [])

  const handleInputFocus = (e: React.FocusEvent<HTMLInputElement>) => {
    const target = e.target
    // 延迟等待移动端键盘完全展开后平滑居中
    setTimeout(() => {
      target.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }, 280)
  }

  const handleIdChange = (val: string) => {
    setLocalId(val)
    onParticipantIdChange?.(val)
  }

  const handleSelectTopic = (t: string) => {
    setLocalTopic(t)
    onTopicChange?.(t)
    // If selecting, keep expanded or toggle as desired, in design it shows the selected state
  }

  const handleCreateTopic = (e?: React.FormEvent) => {
    e?.preventDefault()
    if (!canCreateTopic) return
    const trimmed = searchQuery.trim()
    if (!trimmed) return
    if (!topicList.includes(trimmed)) {
      setTopicList(prev => [...prev, trimmed])
      onAddTopic?.(trimmed)
    }
    handleSelectTopic(trimmed)
    setSearchQuery('')
    setExpanded(false)
  }

  const filteredTopics = topicList.filter(t =>
    t.toLowerCase().includes(searchQuery.trim().toLowerCase())
  )

  return (
    <div className={`vivid-phone-screen ${standalone ? 'standalone' : ''} ${lifted ? 'is-start-lifted' : ''}`}>
      <StartInkLandscape lifted={lifted} />

      {/* Main Content Area */}
      <div className="vivid-content vivid-start-content">
        {/* Brand Header */}
        <header className="vivid-brand-header">
          <h1 className="vivid-brand-title">远见</h1>
          <p className="vivid-brand-subtitle">言近旨远，真意自见</p>
        </header>

        {/* Form Container */}
        <div className="vivid-form-body" onBlur={e => {
          const nextTarget = e.relatedTarget as HTMLElement | null
          if (suppressBlurRef.current || nextTarget?.closest('.vivid-start-bottom-action')) return
          if (!e.currentTarget.contains(nextTarget)) setEnteringParticipantId(false)
        }}>
          {/* Participant ID Field */}
          <div className="vivid-field-group">
            <label className="vivid-field-label">受访者编号</label>
            <div className="vivid-input-pill-wrap">
              <input
                className="vivid-input-pill"
                type="text"
                value={currentId}
                onChange={e => handleIdChange(e.target.value)}
                onFocus={e => {
                  if (!expanded) setEnteringParticipantId(true)
                  handleInputFocus(e)
                }}
                placeholder="请输入受访者编号"
                spellCheck={false}
              />
            </div>
            {participantError ? (
              <div style={{ color: '#d9534f', fontSize: 13, marginTop: 6, paddingLeft: 4 }}>
                {participantError}
              </div>
            ) : participantInfo && (participantInfo.name || participantInfo.organization || participantInfo.title) ? (
              <div style={{ color: 'var(--vivid-primary, var(--theme-primary, #1e594a))', fontSize: 13, marginTop: 6, paddingLeft: 4, fontWeight: 500 }}>
                {[participantInfo.name, participantInfo.organization, participantInfo.title].filter(Boolean).join(' · ')}
              </div>
            ) : null}
          </div>

          {/* Topic Selector Field */}
          <div className="vivid-field-group vivid-topic-group">
            <label className="vivid-field-label">访谈主题</label>

            {isSingleTopicReadOnly ? (
              /* Single Topic Readonly State: 直接选中，不显示下拉菜单，垂直居中显示 */
              <div className="vivid-input-pill vivid-select-readonly">
                <span className="vivid-select-val">{singleTopic}</span>
              </div>
            ) : !expanded ? (
              /* Collapsed State: 01 首页 */
              <button
                type="button"
                className="vivid-input-pill vivid-select-trigger"
                onClick={() => {
                  setExpanded(true)
                  setEnteringParticipantId(false)
                }}
                aria-expanded="false"
              >
                <span className="vivid-select-val">{currentTopic}</span>
                <span className="vivid-select-icon">
                  <ChevronDownIcon size={20} />
                </span>
              </button>
            ) : (
              /* Expanded State: 02 页内展开主题 */
              <div className="vivid-topic-expanded-panel">
                {/* Search Box with Chevron Up */}
                <div className="vivid-input-pill vivid-topic-search-row">
                  <SearchIcon size={18} className="vivid-search-icon" />
                  <input
                    type="text"
                    className="vivid-topic-search-input"
                    placeholder={canCreateTopic ? "搜索或创建主题" : "搜索主题"}
                    value={searchQuery}
                    onChange={e => setSearchQuery(e.target.value)}
                    onFocus={handleInputFocus}
                    onKeyDown={e => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing && filteredTopics.length === 0 && canCreateTopic) {
                        handleCreateTopic(e)
                      }
                    }}
                    autoFocus
                  />
                  {canCreateTopic && searchQuery.trim() && filteredTopics.length === 0 ? (
                    <button type="button" className="vivid-create-btn" onClick={() => handleCreateTopic()}>创建</button>
                  ) : (
                    <button
                      type="button"
                      className="vivid-collapse-btn"
                      onClick={() => setExpanded(false)}
                      aria-label="收起主题列表"
                    >
                      <ChevronUpIcon size={20} />
                    </button>
                  )}
                </div>

                {/* Topic Options List */}
                <div className="vivid-topic-list" role="listbox">
                  {filteredTopics.length === 0 ? (
                    <div style={{ padding: '12px 16px', fontSize: 13, color: '#777', textAlign: 'center' }}>
                      {canCreateTopic ? '未找到相关主题，可点击上方创建' : '未找到匹配的主题'}
                    </div>
                  ) : filteredTopics.map(t => {
                    const isSelected = t === currentTopic
                    return (
                      <button
                        key={t}
                        type="button"
                        role="option"
                        aria-selected={isSelected}
                        className={`vivid-topic-item ${isSelected ? 'active' : ''}`}
                        onClick={() => handleSelectTopic(t)}
                      >
                        <span className="vivid-topic-item-text">{t}</span>
                        {isSelected && (
                          <span className="vivid-topic-check">
                            <CheckIcon size={18} />
                          </span>
                        )}
                      </button>
                    )
                  })}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Next Step Action */}
        <div className="vivid-start-bottom-action">
          <button
            type="button"
            className="vivid-btn-primary vivid-btn-full"
            disabled={!!participantError || isVerifying}
            onPointerDown={() => {
              suppressBlurRef.current = true
              setTimeout(() => {
                suppressBlurRef.current = false
              }, 400)
            }}
            onClick={onNext}
          >
            <span>{isVerifying ? '验证中…' : '下一步'}</span>
            <ArrowRightIcon size={18} />
          </button>
        </div>
      </div>
    </div>
  )
}
