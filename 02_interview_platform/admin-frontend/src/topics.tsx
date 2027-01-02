import { Choice } from './ui/Choice'
import { useState } from 'react'
import {
  ArrowUpRight,
  CircleHelp,
  ChevronRight,
  Pause,
  Play,
  BookOpen,
  Check,
  Download,
  Plus,
  SlidersHorizontal,
  Trash2,
  Users,
} from 'lucide-react'
import { useStudio, go, saveTopic, copyText } from './state'
import { key, palettes, type Topic, type Book } from './model'
import { api, useAction } from './platform'
import { Sheet, PageHead, SearchBox, Empty, Tabs } from './ui/common'

export function Topics() {
  const { data, select, topic, open } = useStudio()
  const [q, search] = useState('')
  const [tab, change] = useState('全部')
  const items = data.topics.filter(
    (t) =>
      (t.title + t.description).toLowerCase().includes(q.trim().toLowerCase()) &&
      (tab === '全部' || t.active === (tab === '进行中')),
  )
  return (
    <>
      <PageHead title="访谈主题" topic={false}>
        <button className="btn" onClick={() => open(<TopicEditor create />)}>
          <Plus />
          新建主题
        </button>
      </PageHead>
      <div className="filter-bar">
        <Tabs options={['全部', '进行中', '已暂停']} value={tab} change={change} />
        <SearchBox placeholder="搜索主题或说明" value={q} onChange={search} />
      </div>
      <div className="study-list">
        {items.map((t) => {
          const count = data.people.filter((p) => p.topic === t.id).length
          return (
            <article className="study" key={t.id}>
              <button
                className="study-name"
                onClick={() => {
                  select(t.id)
                  go('home')
                }}
              >
                <i
                  className={'study-icon shape' + t.palette}
                  style={{ backgroundColor: palettes[t.palette].main }}
                />
                <div>
                  <h3>
                    {t.title}
                    {t.id === topic.id && <small>当前</small>}
                  </h3>
                  <p>{t.description || '暂无说明'}</p>
                </div>
              </button>
              <span className={'active-note ' + (t.active ? '' : 'paused')}>
                <i className="dot" />
                {t.active ? '进行中' : '已暂停'}
              </span>
              <button
                className="quiet"
                onClick={() => {
                  select(t.id)
                  go('people', 'topic')
                }}
              >
                <Users />
                {count} 位
              </button>
              <div className="tools">
                <button className="quiet" onClick={() => open(<TopicEditor target={t} />)}>
                  <SlidersHorizontal />
                  设置
                </button>
                <button
                  className="btn light"
                  onClick={() => {
                    select(t.id)
                    go('home')
                  }}
                >
                  进入主题
                  <ArrowUpRight />
                </button>
              </div>
            </article>
          )
        })}
      </div>
      {!items.length && <Empty>{data.topics.length ? '没有匹配的主题' : '新建主题后即可邀请受访者'}</Empty>}
    </>
  )
}
export function TopicEditor({
  create = false,
  target,
  book,
}: {
  create?: boolean
  target?: Topic
  book?: string
}) {
  const { topic, data, set, close, toast, refresh } = useStudio()
  const [draft, edit] = useState<Topic>(
    create
      ? {
          id: key(),
          title: '',
          description: '',
          book: book || 'none',
          active: true,
          palette: data.topics.length % 4,
        }
      : target || topic,
  )
  const [deleting, remove] = useState(false)
  const { run, busy, error } = useAction()
  const update = (v: Partial<Topic>) => edit({ ...draft, ...v })
  function save() {
    void run(async () => {
      const t = { ...draft, title: draft.title.trim(), description: draft.description.trim() }
      if (!t.title) throw Error('请填写主题名称')
      if (data.topics.some((v) => v.id !== t.id && v.title === t.title))
        throw Error('已有同名主题，请修改名称')
      const payload = { title: t.title, description: t.description, knowledge_base_id: t.book }
      if (create) t.id = (await api<{ id: string }>('topics', 'POST', payload)).id
      else await api('topics/' + t.id, 'PUT', { ...payload, is_active: t.active })
      set((w) => (create ? { ...w, current: t.id, topics: [t, ...w.topics] } : saveTopic(w, t)))
      if (!create && t.title !== (target || topic).title) await refresh()
      if (create) go('home')
      close()
      toast(create ? '已创建访谈主题' : '主题设置已保存')
    })
  }
  const used = data.people.some((p) => p.topic === draft.id || p.permissions.includes(draft.id))
  function erase() {
    void run(async () => {
      await api('topics/' + draft.id, 'DELETE')
      await refresh()
      close()
      toast('主题已删除')
    })
  }
  return (
    <Sheet title={create ? '新建访谈主题' : '主题设置'}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          save()
        }}
      >
        <label>
          主题名称
          <input
            required
            maxLength={100}
            placeholder="给这次研究命名"
            value={draft.title}
            onChange={(e) => update({ title: e.target.value })}
          />
        </label>
        <label>
          研究说明
          <textarea
            placeholder="希望了解哪些问题？"
            rows={3}
            maxLength={600}
            value={draft.description}
            onChange={(e) => update({ description: e.target.value })}
          />
        </label>
        <label>
          关联知识库
          <Choice value={draft.book} onValue={(value) => update({ book: value })}>
            <option value="none">不关联</option>
            {data.books
              .filter((b) => b.id !== 'none')
              .map((b) => (
                <option key={b.id} value={b.id}>
                  {b.title}
                </option>
              ))}
          </Choice>
        </label>
        <div className="line">
          <span>主题配色</span>
          <div className="swatches">
            {palettes.map((p, i) => (
              <button
                type="button"
                key={p.main}
                style={{ backgroundColor: p.main }}
                aria-label={['青绿', '靛蓝', '朱红', '草木'][i]}
                aria-pressed={draft.palette === i}
                onClick={() => update({ palette: i })}
              >
                {draft.palette === i && <Check size={15} />}
              </button>
            ))}
          </div>
        </div>
        {!create && (
          <div className="line topic-status">
            <div>
              <b>{draft.active ? '进行中' : '已暂停'}</b>
              <small>{draft.active ? '允许发出新邀请' : '暂停新邀请，保留已有记录'}</small>
            </div>
            <button type="button" className="quiet teal" onClick={() => update({ active: !draft.active })}>
              {draft.active ? (
                <>
                  <Pause />
                  暂停主题
                </>
              ) : (
                <>
                  <Play />
                  恢复主题
                </>
              )}
            </button>
          </div>
        )}
        {!create && draft.title !== (target || topic).title && (
          <p className="hint">修改名称后，历史记录保留原主题名。请核对已有编号的主题授权。</p>
        )}
        {deleting && (
          <div className="notice">
            {used ? (
              '请先调整关联受访者的主题权限，也可以暂停此主题。'
            ) : (
              <>
                删除后无法恢复。{' '}
                <button type="button" className="danger" disabled={busy} onClick={erase}>
                  确认删除
                </button>
              </>
            )}
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          {!create && (
            <button type="button" className="quiet danger push" onClick={() => remove(!deleting)}>
              <Trash2 />
              删除主题
            </button>
          )}
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={busy}>
            {create
              ? '创建主题'
              : draft.active === (target || topic).active
                ? '保存设置'
                : draft.active
                  ? '保存并恢复'
                  : '保存并暂停'}
          </button>
        </footer>
      </form>
    </Sheet>
  )
}
export function Books() {
  const { data, open } = useStudio()
  const [q, search] = useState('')
  const [tab, change] = useState('全部')
  const items = data.books.filter(
    (b) =>
      (b.title + b.domain).toLowerCase().includes(q.trim().toLowerCase()) &&
      (tab === '全部' || b.shared === (tab === '公开')),
  )
  return (
    <>
      <PageHead title="知识库" topic={false}>
        <button className="quiet" onClick={() => open(<Template />)}>
          <Download />
          下载模板
        </button>
        <button className="btn" onClick={() => open(<BookEditor />)}>
          <Plus />
          新建知识库
        </button>
      </PageHead>
      <div className="filter-bar">
        <Tabs options={['全部', '私有', '公开']} value={tab} change={change} />
        <SearchBox value={q} onChange={search} placeholder="搜索名称或领域" />
      </div>
      <div className="books">
        {items.map((book, i) => (
          <article key={book.id}>
            <button className="book-main" onClick={() => open(<BookEditor book={book} />)}>
              <span className="book-cover" style={{ backgroundColor: palettes[i % 4].main }}>
                <BookOpen />
              </span>
              <div>
                <small>
                  {book.shared ? '公开' : '私有'} · {book.domain || '通用'}
                </small>
                <h3>
                  {book.title} <ChevronRight size={17} />
                </h3>
              </div>
            </button>
            <p>{book.guide || book.description || '暂无访谈指引'}</p>
            <div className="line">
              <button className="quiet teal" onClick={() => open(<TopicEditor create book={book.id} />)}>
                用于新主题
                <ArrowUpRight />
              </button>
            </div>
          </article>
        ))}
      </div>
      {!items.length && <Empty>暂无匹配的知识库</Empty>}
    </>
  )
}
function Template() {
  const { toast } = useStudio()
  const prompt =
    '请阅读本知识库根目录下的 AGENTS.md 规范，根据我提供的产品资料/调研文献，提取实体、假设、事实、专有名词热词与刺激素材，在对应目录下生成标准的 JSONL/CSV 知识库文件。'
  return (
    <Sheet title="下载知识库模板">
      <div className="form">
        <h3>Agent 操作指引</h3>
        <p>解压模板，让 Agent 打开含 AGENTS.md 的目录。提供研究资料，复制以下指令交给它。</p>
        <p className="notice">{prompt}</p>
        <p>核对访谈指引和生成的文件，保留目录结构，压缩为 ZIP 后上传。</p>
        <footer className="actions">
          <button className="quiet teal" onClick={() => copyText(prompt, toast)}>
            复制指令
          </button>
          <a className="btn" href="/api/admin/knowledge-bases/template" download>
            <Download />
            下载 ZIP
          </a>
        </footer>
      </div>
    </Sheet>
  )
}
function BookEditor({ book }: { book?: Book }) {
  const { set, data, toast, close, refresh } = useStudio()
  const [d, edit] = useState<Book>(book || { id: key(), title: '', domain: '', guide: '', shared: false })
  const [parsing, parse] = useState(false)
  const [file, choose] = useState<File>()
  const [deleting, remove] = useState(false)
  const { run, busy, error } = useAction()
  const used = data.topics.filter((t) => t.book === d.id)
  const load = (f?: File) => {
    if (!f) return choose(undefined)
    parse(true)
    void run(async () => {
      choose(undefined)
      const form = new FormData()
      form.set('file', f)
      const result = await api<{
        name: string
        domain: string
        interview_guide: string
        description: string
      }>('knowledge-bases/parse-preview', 'POST', form)
      edit({
        ...d,
        title: result.name,
        domain: result.domain,
        guide: result.interview_guide,
        description: result.description,
      })
      choose(f)
    }).finally(() => parse(false))
  }
  const save = () =>
    run(async () => {
      if (!d.title.trim()) throw Error('请填写知识库名称')
      const payload = { name: d.title, domain: d.domain, interview_guide: d.guide, is_shared: d.shared }
      if (book) await api('knowledge-bases/' + d.id, 'PUT', payload)
      else {
        if (!file) throw Error('请先选择知识库压缩包')
        const form = new FormData()
        form.set('file', file)
        Object.entries({ ...payload, description: d.description || '' }).forEach(([k, v]) =>
          form.set(k, String(v)),
        )
        await api('knowledge-bases/upload', 'POST', form)
      }
      await refresh()
      close()
      toast('知识库已保存')
    })
  const erase = () =>
    run(async () => {
      await api('knowledge-bases/' + d.id, 'DELETE')
      set((w) => ({ ...w, books: w.books.filter((b) => b.id !== d.id) }))
      close()
      toast('知识库已删除')
    })
  return (
    <Sheet title={book ? '知识库详情' : '新建知识库'}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          void save()
        }}
      >
        {!book && (
          <label>
            上传知识库压缩包
            <input type="file" accept=".zip" disabled={busy} onChange={(e) => load(e.target.files?.[0])} />
            {parsing && <small role="status">正在解析访谈指引…</small>}
          </label>
        )}
        <fieldset disabled={book?.locked || busy} className="form">
          <label>
            名称
            <input required value={d.title} onChange={(e) => edit({ ...d, title: e.target.value })} />
          </label>
          <label>
            领域
            <input value={d.domain} onChange={(e) => edit({ ...d, domain: e.target.value })} />
          </label>
          <label>
            访谈指引
            <textarea rows={6} value={d.guide} onChange={(e) => edit({ ...d, guide: e.target.value })} />
          </label>
          <div className="visibility">
            <button
              className="toggle-public"
              disabled={d.system}
              type="button"
              aria-label="共享知识库"
              role="switch"
              aria-checked={d.shared}
              onClick={() => edit({ ...d, shared: !d.shared })}
            >
              <i>{d.shared ? '共享' : '私有'}</i>
            </button>
            <span className="help" tabIndex={0} aria-label="共享说明" aria-describedby="public-reward">
              <CircleHelp size={16} />
              <span role="tooltip" id="public-reward">
                公开后其他研究者可使用此知识库。
              </span>
            </span>
          </div>
        </fieldset>
        {!!used.length && <p className="hint">已关联 {used.map((t) => t.title).join('、')}</p>}
        {error && <p role="alert">{error}</p>}
        {deleting && (
          <p className="notice">
            {used.length ? (
              '请先解除已关联的主题。'
            ) : (
              <>
                此操作无法撤销。{' '}
                <button className="danger" type="button" disabled={busy} onClick={erase}>
                  确认删除
                </button>
              </>
            )}
          </p>
        )}
        <footer className="actions">
          {book && !book.locked && !book.system && (
            <button type="button" className="quiet danger push" onClick={() => remove(!deleting)}>
              删除知识库
            </button>
          )}
          <button type="button" className="btn light" onClick={close}>
            关闭
          </button>
          {!d.locked && (
            <button className="btn" disabled={busy}>
              保存知识库
            </button>
          )}
        </footer>
      </form>
    </Sheet>
  )
}
