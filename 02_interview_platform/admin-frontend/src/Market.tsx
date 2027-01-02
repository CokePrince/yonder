import { Choice } from './ui/Choice'
import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState, createContext, useContext, type ReactNode } from 'react'
import { ArrowUpRight, Bookmark, X, Plus, Minus } from 'lucide-react'
import { catalog, categories, widget, type Widget } from './catalog'
import { prepareSlotMotion } from './slotMotion'
import { api } from './platform'
import { Print, printColor } from './Art'
import { useStudio } from './state'
import { Empty, PageHead, SearchBox, Sheet } from './ui/common'
const ParticipantComponent = lazy(() => import('./ParticipantComponent'))
const picks = [widget('C09'), widget('C08'), widget('C10'), widget('C06')]
const capacity = 15
type Slots = { topic_id: string; enabled_ids: string[]; configs: Record<string, unknown> }
const SlotContext = createContext<{
  ids: string[]
  disabled: boolean
  toggle: (id: string, source: HTMLElement) => void
  load: () => void
}>(null!)

export function SlotProvider({ children }: { children: ReactNode }) {
  const { data, topic, toast } = useStudio()
  const [requested, request] = useState(false)
  const [slots, update] = useState<Slots>()
  const [saving, save] = useState(false)
  const path = 'topics/' + encodeURIComponent(topic.id) + '/components'
  useEffect(() => {
    update(undefined)
    if (!requested || !topic.id) return
    const ctl = new AbortController()
    api<Slots>(path, 'GET', undefined, ctl.signal)
      .then((result) => {
        if (!ctl.signal.aborted) update(result)
      })
      .catch(() => {
        if (!ctl.signal.aborted) toast('无法读取挂载组件，请刷新数据')
      })
    return () => ctl.abort()
  }, [requested, path, data.topics, toast])
  const current = slots?.topic_id === topic.id ? slots : undefined
  const ids = current?.enabled_ids ?? []
  const motion = useRef<{ result: Slots; play: ReturnType<typeof prepareSlotMotion> } | null>(null)
  useLayoutEffect(() => {
    const pending = motion.current
    motion.current = null
    if (pending && pending.result === current) return pending.play?.()
  }, [current, saving])

  async function toggle(id: string, source: HTMLElement) {
    if (!current || saving) return
    const adding = !ids.includes(id)
    if (adding && ids.length >= capacity) return toast('槽位已满，请先取出一个组件')
    const enabled_ids = adding ? [...ids, id] : ids.filter((item) => item !== id)
    save(true)
    try {
      const result = await api<Slots>(path, 'PUT', { enabled_ids, configs: current.configs })
      if (result.enabled_ids.includes(id) === adding) {
        motion.current = { result, play: prepareSlotMotion(id, adding, source) }
      }
      update((old) => (old === current ? result : old))
    } catch (e) {
      toast(e instanceof Error ? e.message : '挂载设置未保存')
    } finally {
      save(false)
    }
  }
  return (
    <SlotContext.Provider value={{ ids, toggle, disabled: saving || !current, load: () => request(true) }}>
      {children}
    </SlotContext.Provider>
  )
}

export function useSlots() {
  const slots = useContext(SlotContext)
  useEffect(() => slots.load(), [])
  return slots
}

function Mount({ item }: { item: Widget }) {
  const { ids, disabled, toggle } = useContext(SlotContext)
  const on = ids.includes(item.id)
  return (
    <button
      className="quiet mount"
      disabled={disabled}
      aria-pressed={on}
      aria-label={(on ? '取出' : '挂载') + item.name}
      onClick={(e) => toggle(item.id, e.currentTarget)}
    >
      {on ? <Minus /> : <Plus />}
      {on ? '取出' : '挂载'}
    </button>
  )
}

function SlotBar() {
  const { ids, disabled, toggle } = useContext(SlotContext)
  return (
    <section className="slot-bar" aria-label="已挂载组件">
      <span>
        已挂载{' '}
        <b>
          {ids.length} / {capacity}
        </b>
      </span>
      <div className="slots">
        {Array.from({ length: capacity }, (_, i) => {
          const id = ids[i]
          const item = catalog.find((c) => c.id === id)
          if (!id) return <i key={i} aria-hidden="true" />
          const label = '取出' + (item?.name || id)
          return (
            <button
              key={id}
              disabled={disabled}
              title={label}
              aria-label={label}
              data-slot={id}
              onClick={(e) => toggle(id, e.currentTarget)}
            >
              {item ? <Print item={item} /> : id}
              <small>{item?.name || id}</small>
              <X size={15} />
            </button>
          )
        })}
      </div>
    </section>
  )
}

function Featured({ active }: { active: boolean }) {
  const { open } = useStudio()
  const [index, step] = useState(0)
  const [paused, pause] = useState(() => matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [hover, hold] = useState(false)

  const [playing, play] = useState(false)
  useEffect(() => {
    if (!active || matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const frame = requestAnimationFrame(() => play(true))
    const timer = setTimeout(() => play(false), 950)
    return () => {
      cancelAnimationFrame(frame)
      clearTimeout(timer)
      play(false)
    }
  }, [index, active])
  const item = picks[index]
  useEffect(() => {
    if (!active || paused || hover) return
    const timer = setTimeout(() => step((index + 1) % picks.length), 6500)
    return () => clearTimeout(timer)
  }, [active, paused, hover, index])
  return (
    <section
      className="featured"
      aria-label="组件推荐"
      aria-roledescription="轮播"
      onMouseEnter={() => hold(true)}
      onMouseLeave={() => hold(false)}
      onBlur={() => pause(matchMedia('(prefers-reduced-motion: reduce)').matches)}
      onFocus={(e) => {
        if (e.target.matches(':focus-visible')) pause(true)
      }}
    >
      <button key={item.id} className="recommend" data-playing={playing} onClick={() => open(<WidgetPanel item={item} />)}>
        <Print item={item} />
        <span>
          <small>推荐组件</small>
          <b>
            {item.name} <ArrowUpRight size={22} />
          </b>
          {item.desc}
        </span>
      </button>
      <div className="slide-lines">
        {picks.map((pick, i) => (
          <button
            key={pick.id}
            style={{ color: printColor(pick) }}
            aria-label={'推荐：' + pick.name}
            aria-current={i === index}
            onClick={() => step(i)}
          />
        ))}
      </div>
    </section>
  )
}
export function Market({ active }: { active: boolean }) {
  const { ids } = useSlots()
  const { data, open, set, toast } = useStudio()
  const [q, search] = useState('')
  const [category, filter] = useState('')
  const [scope, show] = useState('全部组件')
  const list = catalog.filter(
    (item) =>
      (!category || item.category === category) &&
      (scope === '全部组件' ||
        (scope === '已挂载' && ids.includes(item.id)) ||
        (scope === '我的收藏' && data.liked.includes(item.id))) &&
      (item.name + item.desc + item.note).toLowerCase().includes(q.trim().toLowerCase()),
  )
  return (
    <div className="market">
      <PageHead title="组件市场" sub="挂载后，访谈助手会在新访谈中按需选用这些组件。" />
      <Featured active={active} />
      <div className="filter-bar">
        <SearchBox value={q} onChange={search} placeholder="搜索用途或名称" />
        <div className="tools">
          <Choice value={category} aria-label="按组件用途筛选" onValue={(value) => filter(value)}>
            <option value="">全部用途</option>
            {categories.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Choice>
          <Choice value={scope} aria-label="按收藏筛选" onValue={show}>
            <option value="全部组件">全部组件 · {catalog.length}</option>
            <option value="已挂载">已挂载</option>
            <option value="我的收藏">我的收藏 · {data.liked.length}</option>
          </Choice>
        </div>
      </div>
      <section className="gallery">
        {list.map((item) => {
          const liked = data.liked.includes(item.id)
          return (
            <article key={item.id} className="sample">
              <button
                className="sample-art"
                aria-label={'预览' + item.name}
                onClick={() => open(<WidgetPanel item={item} />)}
              >
                <Print item={item} />
              </button>
              <button
                className="save-art"
                aria-label={(liked ? '取消收藏' : '收藏') + item.name}
                aria-pressed={liked}
                onClick={() => {
                  set({
                    ...data,
                    liked: liked ? data.liked.filter((id) => id !== item.id) : [...data.liked, item.id],
                  })
                  toast(liked ? '已取消收藏' : '已收藏' + item.name)
                }}
              >
                <Bookmark fill={liked ? 'currentColor' : 'none'} />
              </button>
              <h3>
                {item.name}
                <small>{item.category}</small>
              </h3>
              <p>{item.desc}</p>
              <div className="line">
                <button className="quiet" onClick={() => open(<WidgetPanel item={item} />)}>
                  试用组件
                  <ArrowUpRight />
                </button>
                <Mount item={item} />
              </div>
            </article>
          )
        })}
      </section>
      {!list.length && (
        <Empty
          action={
            <button
              className="btn light"
              onClick={() => {
                search('')
                filter('')
                show('全部组件')
              }}
            >
              浏览全部组件
            </button>
          }
        >
          {scope === '已挂载' ? '暂无匹配的挂载组件。' : '这里还没有匹配的组件'}
        </Empty>
      )}
      <SlotBar />
    </div>
  )
}
export function WidgetPanel({ item }: { item: Widget }) {
  useSlots()
  const { topic } = useStudio()
  return (
    <Sheet title={item.name} size="wide trial-sheet" eyebrow={item.category}>
      <div className="trial-layout">
        <div className="explain">
          <Print item={item} />
          <h4>何时弹出</h4>
          <p>{item.note}</p>
          <h4>记录内容</h4>
          <p>{item.output}</p>
          <div className="line">
            <small>{topic.title}</small>
            <Mount item={item} />
          </div>
        </div>
        <Suspense fallback={<p>正在打开组件…</p>}>
          <ParticipantComponent item={item} />
        </Suspense>
      </div>
    </Sheet>
  )
}
