import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import {
  PanelLeftClose,
  PanelLeftOpen,
  Bell,
  BookOpen,
  Check,
  ChevronRight,
  CircleEllipsis,
  FileAudio2,
  FolderOpen,
  GitFork,
  LayoutDashboard,
  Library,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  Shapes,
  Users,
  X,
} from 'lucide-react'
import { Evidence } from './Evidence'
import { Home } from './Home'
import { People } from './People'
import { Books, TopicEditor, Topics } from './topics'
import { Market, SlotProvider, WidgetPanel } from './Market'
import { Records } from './Records'
import { Reports } from './Reports'
import { ImportantMessage, Notifications, Settings } from './Settings'
import { Context, route, pages, go, type Page, type ToastOptions, workspaceScroll } from './state'
import { personName, type Workspace, type Topic } from './model'
import { catalog } from './catalog'
import { api, loadInbox, loadPlatform, loadSyncState, persist } from './platform'
import { Empty, Portrait, Sheet } from './ui/common'
import '@yonder/studio-ui/base.css'
import '@yonder/studio-ui/shell.css'
import '@yonder/studio-ui/interactions.css'
import './layout.css'
import './pages.css'
import './mobile.css'
import './interactions.css'
import './evidence.css'
import './atlas.css'
import './studio.css'
import './launch.css'
import { Login } from './login/Login'

const icons = {
  home: LayoutDashboard,
  topics: FolderOpen,
  people: Users,
  records: FileAudio2,
  evidence: GitFork,
  reports: Library,
  books: BookOpen,
  market: Shapes,
  settings: Settings2,
}
const primary: Page[] = ['home', 'people', 'records', 'evidence']
const groups: [string, Page[]][] = [
  ['研究管理', ['home', 'topics', 'people', 'records', 'evidence', 'reports']],
  ['研究资源', ['books', 'market']],
]
const noTopic: Topic = {
  id: '',
  title: '未选择主题',
  description: '',
  book: 'none',
  active: false,
  palette: 0,
}

function Brand() {
  return (
    <a className="brand" href="#home" aria-label="远见 Yonder 工作台">
      <img src="./mark.svg" alt="" />
      <span>Yonder</span>
    </a>
  )
}
function Navigation({
  mobile = false,
  more = false,
  close,
  page,
}: {
  mobile?: boolean
  more?: boolean
  close: () => void
  page: Page
}) {
  const item = (p: Page) => {
    const Icon = icons[p]
    return (
      <a
        href={'#' + p}
        key={p}
        title={pages[p]}
        aria-label={mobile ? undefined : pages[p]}
        aria-current={p === page ? 'page' : undefined}
        onClick={close}
      >
        <Icon />
        <span>
          {mobile && p === 'records'
            ? '记录'
            : mobile && p === 'market'
              ? '组件'
              : mobile && p === 'evidence'
                ? '证据'
                : pages[p]}
        </span>
      </a>
    )
  }
  return mobile ? (
    <>{primary.map(item)}</>
  ) : (
    <nav className={more ? 'more-nav' : 'side-nav'}>
      {groups.map(([group, links]) => (
        <section key={group}>
          <small>{group}</small>
          {links.map(item)}
        </section>
      ))}
      {more && (
        <section>
          <small>个人</small>
          {item('settings')}
        </section>
      )}
    </nav>
  )
}
function Finder({
  w,
  close,
  open,
  select,
}: {
  w: Workspace
  close: () => void
  open: (node: ReactNode) => void
  select: (id: string) => void
}) {
  const [q, search] = useState('')
  const query = q.toLowerCase().trim()
  const matches = (s: string) => s.toLowerCase().includes(query)
  const results = [
    ...Object.entries(pages)
      .filter(([, label]) => matches(label))
      .map(([p, label]) => ({
        label,
        area: '页面',
        click: () => go(p as Page),
      })),
    ...w.topics
      .filter((t) => matches(t.title))
      .map((t) => ({
        label: t.title,
        area: '主题',
        click: () => {
          select(t.id)
          go('home')
        },
      })),
    ...catalog
      .filter((c) => matches(c.name))
      .map((c) => ({ label: c.name, area: '组件', click: () => open(<WidgetPanel item={c} />) })),
    ...w.people
      .filter((p) => matches(p.id + p.name))
      .map((p) => ({
        label: personName(p) + ' · ' + p.id,
        area: '受访者',
        click: () => {
          if (p.topic) select(p.topic)
          go('people', 'find-' + p.id)
        },
      })),
  ].slice(0, 15)
  return (
    <Sheet title="全局搜索">
      <div className="searchbox">
        <Search />
        <input
          autoFocus
          placeholder="查找页面、主题、受访者、组件"
          value={q}
          onChange={(e) => search(e.target.value)}
        />
      </div>
      <div className="results">
        {results.map((r, i) => (
          <button
            key={i}
            onClick={() => {
              close()
              r.click()
            }}
          >
            <small>{r.area}</small>
            {r.label}
            <ChevronRight />
          </button>
        ))}
        {!results.length && <Empty>未找到结果</Empty>}
      </div>
    </Sheet>
  )
}
interface ToastEntry extends ToastOptions {
  id: number
  message: string
}

const supportsPopover =
  typeof HTMLElement !== 'undefined' && Object.hasOwn(HTMLElement.prototype, 'popover')

function ToastCard({
  entry,
  index,
  dismiss,
}: {
  entry: ToastEntry
  index: number
  dismiss: (id: number) => void
}) {
  const ref = useRef<HTMLDivElement>(null)
  const paused = useRef(false)
  const timeout = useRef<number>(0)

  useEffect(() => {
    const el = ref.current
    if (!el || !supportsPopover) return
    try {
      el.showPopover()
    } catch {
      /* Already open or not connected. */
    }
    return () => {
      try {
        if (el.matches(':popover-open')) el.hidePopover()
      } catch {
        /* Ignore cleanup error. */
      }
    }
  }, [])

  const scheduleDismiss = useCallback(() => {
    clearTimeout(timeout.current)
    const ms = entry.duration ?? (entry.tone === 'inbox' ? 6000 : 3200)
    if (ms <= 0 || paused.current) return
    timeout.current = window.setTimeout(() => {
      if (!paused.current) dismiss(entry.id)
    }, ms)
  }, [dismiss, entry.duration, entry.id, entry.tone])

  useEffect(() => {
    scheduleDismiss()
    return () => clearTimeout(timeout.current)
  }, [scheduleDismiss])

  const offset = index * 58
  return (
    <div
      ref={ref}
      {...(supportsPopover ? ({ popover: 'manual' } as Record<string, string>) : {})}
      role="status"
      className="toast"
      data-tone={entry.tone || 'info'}
      style={supportsPopover ? { bottom: `calc(var(--toast-base, 28px) + ${offset}px)` } : undefined}
      onPointerEnter={() => {
        paused.current = true
        clearTimeout(timeout.current)
      }}
      onPointerLeave={() => {
        paused.current = false
        scheduleDismiss()
      }}
      onFocus={() => {
        paused.current = true
        clearTimeout(timeout.current)
      }}
      onBlur={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
          paused.current = false
          scheduleDismiss()
        }
      }}
    >
      {entry.tone === 'inbox' ? <Bell /> : <Check />}
      <span className="toast-text">{entry.message}</span>
      {entry.actionLabel && entry.onAction && (
        <button
          type="button"
          className="toast-action"
          onClick={() => {
            dismiss(entry.id)
            entry.onAction?.()
          }}
        >
          {entry.actionLabel}
        </button>
      )}
      <button type="button" aria-label="关闭提示" onClick={() => dismiss(entry.id)}>
        <X size={14} />
      </button>
    </div>
  )
}

function isImportant(n: Workspace['notifications'][number]) {
  return n.payload?.important || n.payload?.level === 'warning'
}

function App({ start }: { start: Workspace }) {
  const [data, set] = useState(start)
  const [compact, collapse] = useState(() => localStorage.getItem('yonder:compact') === '1')
  const foldLabel = compact ? '展开侧栏' : '收起侧栏'
  const avatar = data.user.avatar ? <img src={data.user.avatar} alt="" /> : <Portrait />
  const [{ page, param }, navigate] = useState(route)
  const [visited, visit] = useState<Page[]>([page])
  const [toasts, setToasts] = useState<ToastEntry[]>([])
  const [srAnnouncement, setSrAnnouncement] = useState('')
  const nextToastId = useRef(1)
  const pendingToasts = useRef<{ message: string; options?: ToastOptions }[]>([])
  const [overlay, open] = useState<ReactNode>(null)
  const close = useCallback(() => open(null), [])
  const [reading, showReport] = useState<ReactNode>(null)
  const shown = useRef(new Set<string>())
  useEffect(() => {
    if (overlay || reading) return
    const message = data.notifications.find(n => !n.is_read && !shown.current.has(n.id) && isImportant(n))
    if (!message) return
    shown.current.add(message.id)
    open(<ImportantMessage id={message.id} />)
    void api('notifications/' + message.id + '/read', 'POST').then(() => set(w => {
      if (!w.notifications.some(n => n.id === message.id && !n.is_read)) return w
      const unread = Math.max(0, w.unread - 1)
      return { ...w, unread, read: !unread && !w.transfers.some(t => !t.outgoing && t.status === '待接收'),
        notifications: w.notifications.map(n => n.id === message.id ? { ...n, is_read: true } : n) }
    })).catch(() => undefined)
  }, [data.notifications, overlay, reading])
  const origin = useRef<{ scroll: number; focus: Element | null; hash: string } | undefined>(undefined)
  const openReport = (node: ReactNode) => {
    if (matchMedia('(max-width: 900px)').matches) return open(node)
    close()
    origin.current = {
      scroll: workspaceScroll().scrollTop,
      focus: document.activeElement,
      hash: location.hash,
    }
    // Keep the underlying view mounted. No report data enters the URL or history.
    history.pushState({ reading: true }, '')
    showReport(node)
  }
  const closeReport = useCallback(() => {
    if (!reading) open(null)
    else if (history.state?.reading) history.back()
    else showReport(null)
  }, [reading])
  useLayoutEffect(() => {
    if (reading) {
      workspaceScroll().scrollTo(0, 0)
      document.querySelector<HTMLElement>('.page-document')?.focus({ preventScroll: true })
      const leave = () => showReport(null)
      window.addEventListener('popstate', leave)
      return () => window.removeEventListener('popstate', leave)
    }
    const saved = origin.current
    origin.current = undefined
    if (saved && saved.hash === location.hash) {
      workspaceScroll().scrollTo(0, saved.scroll)
      if (saved.focus instanceof HTMLElement) saved.focus.focus({ preventScroll: true })
    }
  }, [reading])
  const [loading, busy] = useState(false)
  const dismissToast = useCallback((id: number) => {
    setToasts((prev) => prev.filter((item) => item.id !== id))
  }, [])
  const announce = useCallback((text: string) => {
    const doc = document as Document & { ariaNotify?: (msg: string) => void }
    if (typeof doc.ariaNotify === 'function') {
      doc.ariaNotify(text)
    } else {
      setSrAnnouncement('')
      requestAnimationFrame(() => setSrAnnouncement(text))
    }
  }, [])
  const toast = useCallback(
    (message: string, options?: ToastOptions) => {
      if (options?.tone === 'inbox' && document.querySelector('dialog[open]')) {
        pendingToasts.current.push({ message, options })
        return
      }
      const id = nextToastId.current++
      setToasts((prev) => [...prev.slice(-2), { id, message, ...options }])
      announce(options?.actionLabel ? `${message}，可执行操作` : message)
    },
    [announce],
  )
  useEffect(() => {
    if (overlay || !pendingToasts.current.length) return
    const queued = pendingToasts.current.splice(0, pendingToasts.current.length)
    const latest = queued[queued.length - 1]
    if (latest) toast(latest.message, latest.options)
  }, [overlay, toast])

  const currentTopicRef = useRef(data.current)
  currentTopicRef.current = data.current
  const knownNotifIds = useRef(new Set(start.notifications.map((n) => n.id)))
  const knownTransferIds = useRef(new Set(start.transfers.map((t) => t.id)))
  const syncVersions = useRef<{ inbox: string; workspace: string }>({ inbox: '', workspace: '' })
  const syncInFlight = useRef(false)
  const lastSyncAt = useRef(0)

  const refresh = async (id?: string) => {
    if (loading) return
    busy(true)
    try {
      const fresh = await loadPlatform(id ?? currentTopicRef.current)
      fresh.notifications.forEach((n) => knownNotifIds.current.add(n.id))
      fresh.transfers.forEach((t) => knownTransferIds.current.add(t.id))
      set(fresh)
    } catch (e) {
      toast(e instanceof Error ? e.message : '数据刷新失败')
    } finally {
      busy(false)
    }
  }

  const syncPulse = useCallback(
    async (force = false) => {
      if (syncInFlight.current || document.visibilityState === 'hidden' || !navigator.onLine) return
      const now = Date.now()
      if (!force && now - lastSyncAt.current < 4000) return
      syncInFlight.current = true
      lastSyncAt.current = now
      try {
        const pulse = await loadSyncState()
        const prev = syncVersions.current
        const isFirst = !prev.inbox && !prev.workspace
        const inboxChanged = !isFirst && pulse.inbox_version !== prev.inbox
        const workspaceChanged = !isFirst && pulse.workspace_version !== prev.workspace
        syncVersions.current = { inbox: pulse.inbox_version, workspace: pulse.workspace_version }

        if (workspaceChanged) {
          const fresh = await loadPlatform(currentTopicRef.current)
          const freshUnread = fresh.notifications.filter(
            (n) => !n.is_read && !isImportant(n) && !knownNotifIds.current.has(n.id),
          )
          const freshIncoming = fresh.transfers.filter(
            (t) => !t.outgoing && t.status === '待接收' && !knownTransferIds.current.has(t.id),
          )
          fresh.notifications.forEach((n) => knownNotifIds.current.add(n.id))
          fresh.transfers.forEach((t) => knownTransferIds.current.add(t.id))
          set(fresh)
          if (freshUnread.length > 0 && fresh.unread > 0) {
            const first = freshUnread[0]
            toast(
              freshUnread.length > 1
                ? `收到 ${freshUnread.length} 条新站内信：${first.title}`
                : `新站内信：${first.title}`,
              {
                tone: 'inbox',
                actionLabel: '查看',
                onAction: () => open(<Notifications />),
              },
            )
          } else if (freshIncoming.length > 0) {
            const first = freshIncoming[0]
            toast(`收到新的受访者转移请求（来自 ${first.from}）`, {
              tone: 'inbox',
              actionLabel: '查看',
              onAction: () => open(<Notifications />),
            })
          }
        } else if (inboxChanged) {
          const inbox = await loadInbox()
          const freshUnread = inbox.notifications.filter(
            (n) => !n.is_read && !isImportant(n) && !knownNotifIds.current.has(n.id),
          )
          const freshIncoming = inbox.transfers.filter(
            (t) => !t.outgoing && t.status === '待接收' && !knownTransferIds.current.has(t.id),
          )
          inbox.notifications.forEach((n) => knownNotifIds.current.add(n.id))
          inbox.transfers.forEach((t) => knownTransferIds.current.add(t.id))
          set((w) => ({ ...w, ...inbox }))
          if (freshUnread.length > 0 && inbox.unread > 0) {
            const first = freshUnread[0]
            toast(
              freshUnread.length > 1
                ? `收到 ${freshUnread.length} 条新站内信：${first.title}`
                : `新站内信：${first.title}`,
              {
                tone: 'inbox',
                actionLabel: '查看',
                onAction: () => open(<Notifications />),
              },
            )
          } else if (freshIncoming.length > 0) {
            const first = freshIncoming[0]
            toast(`收到新的受访者转移请求（来自 ${first.from}）`, {
              tone: 'inbox',
              actionLabel: '查看',
              onAction: () => open(<Notifications />),
            })
          }
        }
      } catch {
        /* Silent background sync: avoid noisy errors on transient network blips. */
      } finally {
        syncInFlight.current = false
      }
    },
    [toast],
  )

  useEffect(() => {
    void syncPulse(true)
    const interval = window.setInterval(() => void syncPulse(false), 15000)
    const onFocus = () => void syncPulse(false)
    const onVisible = () => {
      if (document.visibilityState === 'visible') void syncPulse(false)
    }
    window.addEventListener('focus', onFocus)
    window.addEventListener('online', onFocus)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      clearInterval(interval)
      window.removeEventListener('focus', onFocus)
      window.removeEventListener('online', onFocus)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [syncPulse])
  const select = (id: string) => set((w) => ({ ...w, current: id }))
  const topic = data.topics.find((t) => t.id === data.current) || data.topics[0] || noTopic
  const people = data.people.filter((p) => p.topic === topic.id)
  const records = data.records
    ? data.records.filter((r) => r.topic === topic.id)
    : people.filter((p) => p.phase !== '未开始')
  useEffect(() => {
    try {
      persist(data)
    } catch {
      toast('无法写入本地存储，本次更改仅在当前页面有效')
    }
  }, [data, toast])
  useEffect(() => {
    const change = () => {
      const next = route()
      visit((old) => (old.includes(next.page) ? old : [...old, next.page]))
      navigate(next)
      showReport(null)
      open(null)
      workspaceScroll().scrollTo(0, 0)
      void syncPulse(false)
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [syncPulse])
  useEffect(() => {
    document.title = pages[page] + ' · 远见 Yonder'
  }, [page])
  const find = () => open(<Finder w={data} close={close} open={open} select={select} />)
  useEffect(() => {
    const keydown = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && reading && !document.querySelector('dialog[open],[role="listbox"]'))
        closeReport()
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        if (!overlay) find()
      }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  })
  const views = {
    home: <Home />,
    topics: <Topics />,
    market: <Market active={page === 'market' && !overlay} />,
    people: <People key={page === 'people' ? param : ''} param={page === 'people' ? param : ''} />,
    records: (
      <Records key={topic.id + (page === 'records' ? param : '')} param={page === 'records' ? param : ''} />
    ),
    reports: <Reports />,
    evidence: (
      <Evidence
        key={topic.id + (page === 'evidence' ? param : '')}
        param={page === 'evidence' ? param : ''}
      />
    ),
    books: <Books />,
    settings: <Settings />,
  }
  return (
    <Context.Provider
      value={{
        data,
        set,
        topic,
        select,
        people,
        records,
        refresh,
        open,
        close,
        toast,
        openReport,
        closeReport,
        reportPage: reading ? page : null,
      }}
    >
      <SlotProvider>
        <aside className={'sidebar' + (compact ? ' compact' : '')}>
          <div className="rail-top">
            <Brand />
            <button
              className="icon"
              title={foldLabel}
              aria-label={foldLabel}
              aria-expanded={!compact}
              onClick={() => {
                collapse(!compact)
                localStorage.setItem('yonder:compact', compact ? '0' : '1')
              }}
            >
              {compact ? <PanelLeftOpen /> : <PanelLeftClose />}
            </button>
          </div>
          <Navigation
            page={page}
            close={() => {
              close()
              showReport(null)
            }}
          />
          <button
            className="account profile"
            aria-current={page === 'settings' ? 'page' : undefined}
            onClick={() => go('settings')}
            aria-label="个人设置"
          >
            {avatar}
            <span>
              <b>{data.user.name}</b>
              <small>{data.user.job || '研究者'}</small>
            </span>
            <Settings2 className="profile-gear" size={18} />
          </button>
        </aside>
        <div className="workspace">
          <header className="top">
            <div className="breadcrumb">
              <span>{data.user.org || '个人工作区'}</span>
              <ChevronRight />
              {reading ? (
                <>
                  <button onClick={closeReport}>{pages[page]}</button>
                  <ChevronRight />
                  <b>{page !== 'records' ? '报告详情' : '生成报告'}</b>
                </>
              ) : (
                <b>{pages[page]}</b>
              )}
            </div>
            <Brand />
            <div className="utilities">
              <button
                className="icon"
                aria-label="刷新数据"
                title="刷新数据"
                disabled={loading}
                aria-busy={loading}
                onClick={() => void refresh()}
              >
                <RefreshCw className={loading ? 'spin' : ''} />
              </button>

              <button className="icon" onClick={find} aria-label="全局搜索" title="全局搜索 Ctrl + K">
                <Search />
              </button>
              <button
                className="icon bell"
                onClick={() => open(<Notifications />)}
                aria-label="通知中心"
                title="通知中心"
              >
                <Bell />
                {!data.read && <i />}
              </button>
              <button className="mobile-account" aria-label="个人设置" onClick={() => go('settings')}>
                {avatar}
              </button>
              {page === 'home' && topic.id && !reading && (
                <button
                  className="new-topic"
                  aria-label="新建主题"
                  onClick={() => open(<TopicEditor create />)}
                >
                  <Plus size={16} />
                  新建主题
                </button>
              )}
            </div>
          </header>
          <div className="sr-only" role="status">{loading && '正在同步工作区'}</div>
          {visited.map((id) => (
            <main key={id} className={'page page-' + id} inert={id !== page || !!reading}>
              {views[id]}
            </main>
          ))}
          {reading && (
            <main className="page page-document" tabIndex={-1}>
              {reading}
            </main>
          )}
        </div>
        <nav className="bottom">
          <Navigation mobile page={page} close={close} />
          <button
            aria-current={!primary.includes(page) ? 'page' : undefined}
            onClick={() =>
              open(
                <Sheet title="全部功能" size="menu-sheet">
                  <Navigation page={page} more close={close} />
                </Sheet>,
              )
            }
          >
            <CircleEllipsis />
            <span>更多</span>
          </button>
        </nav>
        {overlay}
        <div className="sr-only" aria-live="polite" aria-atomic="true">
          {srAnnouncement}
        </div>
        <div className="toast-stack" role="region" aria-label="系统通知">
          {toasts.map((entry, idx) => (
            <ToastCard key={entry.id} entry={entry} index={idx} dismiss={dismissToast} />
          ))}
        </div>
      </SlotProvider>
    </Context.Provider>
  )
}
function Root() {
  const [w, ready] = useState<Workspace | null>(null)
  return w ? <App start={w} /> : <Login ready={ready} />
}
createRoot(document.getElementById('root')!).render(<Root />)
