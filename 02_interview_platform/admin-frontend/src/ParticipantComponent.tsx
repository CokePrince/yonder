import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { LiveComponent } from '@yonder/participant-ui/LiveComponent'
import { TopicCards } from '@yonder/participant-ui/TopicCards'
import { attach, clearUploads, previewRequest, transient } from '../participant02/previewResources'
import styles from '@yonder/participant-ui/interview.css?inline'
import grouping from '@yonder/participant-ui/grouping.css?inline'
import type { Widget } from './catalog'

export default function ParticipantComponent({ item }: { item: Widget }) {
  const [host, mount] = useState<ShadowRoot>()
  const [done, finish] = useState(false)
  useEffect(() => clearUploads, [])
  const items = ['准备工作', '操作步骤', '等待时间', '结果反馈']
  const component = {
    component_instance_id: 'preview',
    component_version: '0.1' as const,
    component_id: item.id,
    actions: [],
    source_event_ids: [],
    status: 'active',
    config: {
      items,
      options: items,
      groups: ['使用前', '使用中'],
      left: '按提示逐步完成',
      right: '自主探索',
    },
  }
  return (
    <div
      ref={(el) => {
        if (el && !el.shadowRoot) mount(el.attachShadow({ mode: 'open' }))
      }}
    >
      {host &&
        createPortal(
          <>
            <style>{styles + grouping + overrides}</style>
            <div className="interview-experience">
              {done ? (
                <div className="aid-actions">
                  <button
                    className="canvas-primary"
                    onClick={() => {
                      clearUploads()
                      finish(false)
                    }}
                  >
                    重新试用
                  </button>
                </div>
              ) : (
                <LiveComponent
                  component={component}
                  disabled={false}
                  base="/preview"
                  token=""
                  images={[]}
                  uploadImage={attach}
                  request={previewRequest}
                  storage={transient}
                  emptyFamiliesMessage="暂无可预览的机型资料。"
                  onAction={async (action) => {
                    if (action.status !== 'rendered') finish(true)
                  }}
                >
                  <h1>想从哪一点继续？</h1>
                  <TopicCards choices={items} onSelect={() => finish(true)} />
                </LiveComponent>
              )}
            </div>
          </>,
          host,
        )}
    </div>
  )
}
const overrides =
  ' *{box-sizing:border-box} .interview-experience{--theme-primary:#007b70;--theme-tile-selected:#cce6d9;--theme-gradient:linear-gradient(115deg,#155447,#00796c);height:auto;min-height:0;padding:22px;border-radius:18px;font:16px/1.55 Studio,sans-serif;overflow-wrap:anywhere} h1{font-size:21px;margin:0 0 18px} button{cursor:pointer;color:inherit;border:none;background:none} button:disabled{opacity:.55} .aid-actions{margin-top:20px;display:flex;gap:8px;flex-wrap:wrap} .live-component{padding:0} input,textarea{max-width:100%} .canvas-primary{background:var(--ink);color:white;padding:10px 20px;border-radius:24px} .component-body{max-width:100%} @media(max-width:540px){.interview-experience{padding:15px}.topic-grid{grid-template-columns:1fr}}'
