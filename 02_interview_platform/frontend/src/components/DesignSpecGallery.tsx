import React, { useState } from 'react'
import { StartScreen } from './StartScreen'
import { ConsentScreen } from '@yonder/participant-ui/ConsentScreen'

export function DesignSpecGallery() {
  const [tab, setTab] = useState<'all' | 'start' | 'privacy'>('all')

  return (
    <div className="vivid-spec-page">
      <header className="vivid-spec-topbar">
        <div className="vivid-spec-brand">
          <strong>远见设计规范复刻</strong>
          <span>像素级对照展示</span>
        </div>
        <div className="vivid-spec-tabs">
          <button
            className={`vivid-spec-tab ${tab === 'all' ? 'active' : ''}`}
            onClick={() => setTab('all')}
          >
            全部视图
          </button>
          <button
            className={`vivid-spec-tab ${tab === 'start' ? 'active' : ''}`}
            onClick={() => setTab('start')}
          >
            01/02 启动与展开
          </button>
          <button
            className={`vivid-spec-tab ${tab === 'privacy' ? 'active' : ''}`}
            onClick={() => setTab('privacy')}
          >
            03/04/05 知情与授权
          </button>
          <a href="/" className="vivid-spec-exit">
            进入实际访谈 →
          </a>
        </div>
      </header>

      <main className="vivid-spec-gallery">
        {/* START GROUP */}
        {(tab === 'all' || tab === 'start') && (
          <section className="vivid-spec-section">
            <h2 className="vivid-spec-section-title">
              设计稿一：frontend/reference/start.png
            </h2>
            <div className="vivid-spec-row">
              {/* Screen 01 */}
              <div className="vivid-spec-item">
                <StartScreen defaultExpanded={false} standalone />
                <div className="vivid-spec-label">01 首页</div>
              </div>

              {/* Screen 02 */}
              <div className="vivid-spec-item">
                <StartScreen defaultExpanded={true} standalone />
                <div className="vivid-spec-label">02 页内展开主题</div>
              </div>
            </div>
            <div className="vivid-spec-note">概念稿 · 页内展开，不遮挡内容</div>
          </section>
        )}

        {/* PRIVACY & CONSENT GROUP */}
        {(tab === 'all' || tab === 'privacy') && (
          <section className="vivid-spec-section">
            <h2 className="vivid-spec-section-title">
              设计稿二：frontend/reference/privacy-and-consent.png
            </h2>
            <div className="vivid-spec-row">
              {/* Screen 03 */}
              <div className="vivid-spec-item">
                <ConsentScreen
                  initialAuthorized={false}
                  initialAgreed={false}
                  initialMode="voice"
                  standalone
                />
                <div className="vivid-spec-label">03 待授权</div>
              </div>

              {/* Screen 04 */}
              <div className="vivid-spec-item">
                <ConsentScreen
                  initialAuthorized={true}
                  initialAgreed={true}
                  initialMode="voice"
                  standalone
                />
                <div className="vivid-spec-label">04 对话模式</div>
              </div>

              {/* Screen 05 */}
              <div className="vivid-spec-item">
                <ConsentScreen
                  initialAuthorized={true}
                  initialAgreed={true}
                  initialMode="text"
                  standalone
                />
                <div className="vivid-spec-label">05 键盘模式</div>
              </div>
            </div>
            <div className="vivid-spec-note">概念稿 · 两种模式共用同意与权限流程</div>
          </section>
        )}
      </main>
    </div>
  )
}
