import { Choice } from './ui/Choice'
import { useEffect, useState } from 'react'
import { ArrowRightLeft, ArrowUpRight, Check, X, Copy, Download, Layers, Link2, Plus, Trash2 } from 'lucide-react'
import { useStudio, csv, copyText, go, workspaceScroll } from './state'
import { phases, personName, type Person } from './model'
import { api, useAction } from './platform'
import { Sheet, Empty, Pager, PhaseTag, Portrait, SearchBox, PageHead } from './ui/common'
const perPage = 10
const invitation = (id: string) =>
  (import.meta.env.VITE_INTERVIEW_ORIGIN || location.origin) +
  '/start?participant_id=' +
  encodeURIComponent(id)
function exportList(items: Person[], titleOf: (id: string) => string) {
  csv('受访者名单', [
    [
      '受访者编号',
      '姓名',
      '机构',
      '职务',
      '默认主题',
      '授权范围',
      '可创建主题',
      '状态',
      '管理员',
      '访谈链接',
    ],
    ...items.map((p) => [
      p.id,
      p.name,
      p.org,
      p.job,
      titleOf(p.topic),
      p.all ? '全部' : p.permissions.map(titleOf).join('、'),
      p.canCreate ? '是' : '否',
      p.phase,
      p.owner || '我',
      invitation(p.id),
    ]),
  ])
}
export function People({ param }: { param: string }) {
  const { data, topic, open, select, toast } = useStudio()
  const [q, search] = useState(param.startsWith('find-') ? param.slice(5) : '')
  const [all, showAll] = useState(param === 'all' || !topic.id || param.startsWith('find-') || !param)
  const [phase, filter] = useState((param && phases[Number(param)]) || '')
  const [selected, pick] = useState<string[]>([])
  const [page, turn] = useState(0)
  const titleOf = (id: string) => data.topics.find((t) => t.id === id)?.title || id
  const items = data.people.filter(
    (p) =>
      (all || p.topic === topic.id) &&
      (!phase || phase === p.phase) &&
      [p.name, p.id, p.org, p.job, p.owner || '', titleOf(p.topic)].some((v) =>
        v.toLowerCase().includes(q.trim().toLowerCase()),
      ),
  )
  const current = Math.min(page, Math.max(0, Math.ceil(items.length / perPage) - 1))
  const visible = items.slice(current * perPage, (current + 1) * perPage)
  const pending = (p: Person) => data.transfers.some((t) => t.status === '待接收' && t.people.includes(p.id))
  const available = items.map((p) => p.id)
  const picked = items.filter((p) => selected.includes(p.id))
  const reset = () => {
    pick([])
    turn(0)
  }
  const toggle = (ids: string[], checked: boolean) =>
    pick(checked ? [...new Set([...selected, ...ids])] : selected.filter((id) => !ids.includes(id)))
  return (
    <>
      <PageHead title="受访者" topic={false}>
        <button
          className="quiet"
          disabled={!items.length}
          onClick={() => exportList(picked.length ? picked : items, titleOf)}
        >
          <Download />
          {picked.length ? '导出所选' : '导出名单'}
        </button>
        <button className="btn" onClick={() => open(<Invite />)}>
          <Plus />
          邀请受访者
        </button>
      </PageHead>
      <div className="filter-bar">
        <SearchBox
          placeholder="搜索编号、姓名、机构"
          value={q}
          onChange={(s) => {
            search(s)
            reset()
          }}
        />
        <div className="tools">
          <Choice
            icon={<Layers size={16} />}
            aria-label="筛选主题"
            value={all ? '' : topic.id}
            onValue={(value) => {
              showAll(!value)
              if (value) select(value)
              reset()
            }}
          >
            <option value="">全部主题</option>
            {data.topics.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title}
              </option>
            ))}
          </Choice>
          <Choice
            aria-label="筛选访谈状态"
            value={phase}
            onValue={(value) => {
              filter(value)
              reset()
            }}
          >
            <option value="">全部状态</option>
            {phases.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Choice>
        </div>
      </div>
      <div className="batch">
        {!!picked.length && (
          <label className="check">
            <input
              type="checkbox"
              checked={!!available.length && available.every((id) => selected.includes(id))}
              disabled={!available.length}
              onChange={(e) => toggle(available, e.target.checked)}
            />
            全选
          </label>
        )}
        <span>{picked.length ? '已选 ' + picked.length + ' 人' : '共 ' + items.length + ' 位受访者'}</span>
        <button
          className="quiet teal"
          disabled={!picked.length}
          onClick={() => open(<Transfer ids={picked.map((p) => p.id)} done={() => pick([])} />)}
        >
          <ArrowRightLeft />
          转移归属
        </button>
      </div>
      <div className="roster">
        <div className="person-grid table-label">
          <span>受访者 / 编号</span>
          <span>机构与职务</span>
          <span>默认主题</span>
          <span>状态</span>
          <span>操作</span>
        </div>
        {visible.map((p) => (
          <article className="person-grid" key={p.id}>
            <div className="identity">
              <input
                type="checkbox"
                aria-label={'选择 ' + p.id}
                checked={picked.includes(p)}
                onChange={(e) => toggle([p.id], e.target.checked)}
              />
              <button className="identity" onClick={() => open(<Invite person={p} />)}>
                <Portrait person={p} />
                <div>
                  {p.name || '未预设姓名'}
                  <small>{p.id}</small>
                </div>
              </button>
            </div>
            <span className="org">{[p.org, p.job].filter(Boolean).join(' · ')}</span>
            <span className="person-topic">{titleOf(p.topic) || '未指定'}</span>
            <div className="person-phase">
              {pending(p) ? (
                '交接中'
              ) : p.phase === '已完成' && p.session ? (
                <button
                  className="phase-link"
                  onClick={() => go('records', p.session)}
                  aria-label={'已完成，查看' + personName(p) + '的访谈记录'}
                >
                  <PhaseTag phase={p.phase} />
                  <ArrowUpRight size={14} />
                </button>
              ) : (
                <PhaseTag phase={p.phase} />
              )}
            </div>
            <div className="person-actions">
              <button className="quiet" onClick={() => copyText(invitation(p.id), toast)}>
                <Link2 />
                复制链接
              </button>
              <button className="quiet" onClick={() => open(<Invite person={p} />)}>
                编辑
              </button>
            </div>
          </article>
        ))}
        {!items.length && <Empty>没有符合条件的受访者</Empty>}
      </div>
      <Pager
        total={items.length}
        limit={perPage}
        index={current}
        change={(n) => {
          turn(n)
          workspaceScroll().scrollTo(0, 0)
        }}
      />
    </>
  )
}
export function Invite({ person }: { person?: Person }) {
  const { data, topic, set, close, toast, open, refresh } = useStudio()
  const target = topic.active ? topic.id : data.topics.find((t) => t.active)?.id || ''
  const [d, edit] = useState<Person>(
    person || {
      id: '',
      name: '',
      org: '',
      job: '',
      phase: '未开始',
      duration: 0,
      time: Date.now(),
      canCreate: false,
      permissions: target ? [target] : [],
      topic: target,
      consent: true,
    },
  )
  const [count, amount] = useState('1')
  const [deleting, remove] = useState(false)
  const { run, busy, error } = useAction()
  const update = (v: Partial<Person>) => edit({ ...d, ...v })
  const title = (id: string) => data.topics.find((t) => t.id === id)?.title || id
  const erase = () =>
    run(async () => {
      await api('participants/' + d.id, 'DELETE')
      set((w) => ({ ...w, people: w.people.filter((p) => p.id !== d.id) }))
      close()
      toast('编号已删除')
    })
  function save() {
    void run(async () => {
      if (!d.all && !d.permissions.length) throw Error('请至少选择一个授权主题')
      if (!person && !data.topics.some((t) => t.active)) throw Error('请先启用一个访谈主题')
      const payload = {
        name: d.name.trim(),
        organization: d.org.trim(),
        title: d.job.trim(),
        allowed_topic_mode: d.all ? 'all' : 'custom',
        allowed_topics: d.all ? [] : d.permissions.map(title),
        default_topic: title(d.topic),
        can_create_topic: d.canCreate,
      }
      if (person) {
        await api('participants/' + d.id, 'PUT', payload)
        set((w) => ({ ...w, people: w.people.map((p) => (p.id === person.id ? d : p)) }))
        close()
        toast('受访者信息已保存')
        return
      }
      const codes = (
        await api<{ codes: string[] }>('participants/generate', 'POST', {
          ...payload,
          count: Number(count),
        })
      ).codes
      const added = codes.map((id) => ({ ...d, id }))
      set((w) => ({ ...w, people: [...added, ...w.people], current: d.topic || w.current }))
      open(<Codes added={added} />)
      void refresh(d.topic)
    })
  }
  return (
    <Sheet title={person ? '编辑受访者' : '邀请受访者'} eyebrow={person ? person.id : undefined}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          save()
        }}
      >
        {!person && (
          <label>
            生成编号数量（1–200）
            <input
              type="number"
              required
              min={1}
              max={200}
              value={count}
              onChange={(e) => amount(e.target.value)}
            />
          </label>
        )}
        <label>
          默认访谈主题
          <Choice
            icon={<Layers size={16} />}
            value={d.topic}
            onValue={(value) => {
              const id = value
              update({
                topic: id,
                permissions: id
                  ? [...new Set([...d.permissions.filter((k) => k !== d.topic), id])]
                  : d.permissions,
              })
            }}
          >
            <option value="">由受访者选择</option>
            {data.topics.map((t) => (
              <option key={t.id} disabled={!t.active} value={t.id}>
                {t.title}
                {!t.active ? '（已暂停）' : ''}
              </option>
            ))}
          </Choice>
        </label>
        <details open={!d.topic || !!person}>
          <summary>主题权限与身份信息</summary>
          <div className="form inside">
            <label className="check">
              <input type="checkbox" checked={!!d.all} onChange={(e) => update({ all: e.target.checked })} />
              允许选择全部主题
            </label>
            {!d.all && (
              <div className="checks">
                {data.topics.map((t) => (
                  <label key={t.id} className="check">
                    <input
                      type="checkbox"
                      disabled={!t.active || d.topic === t.id}
                      checked={d.permissions.includes(t.id)}
                      onChange={(e) =>
                        update({
                          permissions: e.target.checked
                            ? [...d.permissions, t.id]
                            : d.permissions.filter((x) => x !== t.id),
                        })
                      }
                    />
                    {t.title}
                  </label>
                ))}
              </div>
            )}
            <label className="check">
              <input
                type="checkbox"
                checked={d.canCreate}
                onChange={(e) => update({ canCreate: e.target.checked })}
              />
              允许受访者自建主题
            </label>
            <label>
              姓名（选填）
              <input value={d.name} onChange={(e) => update({ name: e.target.value })} />
            </label>
            <div className="pair-fields">
              <label>
                机构
                <input value={d.org} onChange={(e) => update({ org: e.target.value })} />
              </label>
              <label>
                职务
                <input value={d.job} onChange={(e) => update({ job: e.target.value })} />
              </label>
            </div>
            {d.owner && <small>派发管理员 · {d.owner}</small>}
          </div>
        </details>
        {!person && <p className="hint">每人生成一个独立的 8 位编号和链接。</p>}
        {deleting && (
          <div className="notice">
            删除后该链接会失效。{' '}
            <button type="button" className="danger" disabled={busy} onClick={() => void erase()}>
              确认删除
            </button>
          </div>
        )}
        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          {person && d.phase === '未开始' && (
            <button className="quiet danger push" type="button" onClick={() => remove(!deleting)}>
              <Trash2 />
              删除编号
            </button>
          )}
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={busy}>
            {person ? '保存' : '生成邀请链接'}
          </button>
        </footer>
      </form>
    </Sheet>
  )
}
function Codes({ added }: { added: Person[] }) {
  const { data, close, toast } = useStudio()
  const [copied, mark] = useState('')
  const copy = (id: string, text: string) =>
    copyText(text, (s) => {
      toast(s)
      mark(id)
    })
  return (
    <Sheet title={'已生成 ' + added.length + ' 个邀请链接'}>
      <p className="hint">请将不同的链接分别发送给受访者。</p>
      <div className="code-list">
        {added.map((p) => (
          <div key={p.id} className="line">
            <button className="quiet" onClick={() => copy(p.id, p.id)}>
              {p.id}
              {copied === p.id ? <Check /> : <Copy />}
            </button>
            <button className="quiet teal" onClick={() => copy('link' + p.id, invitation(p.id))}>
              <Link2 />
              {copied === 'link' + p.id ? '已复制' : '复制链接'}
            </button>
          </div>
        ))}
      </div>
      <footer className="actions">
        <button
          className="quiet push"
          onClick={() => exportList(added, (id) => data.topics.find((t) => t.id === id)?.title || id)}
        >
          <Download />
          导出 CSV
        </button>
        <button
          className="btn light"
          onClick={() => copy('all', added.map((p) => invitation(p.id)).join('\n'))}
        >
          {copied === 'all' ? '已复制' : '复制全部'}
        </button>
        <button className="btn" onClick={close}>
          完成
        </button>
      </footer>
    </Sheet>
  )
}
type Recipient = { display_name: string; organization: string; title: string }
function Transfer({ ids, done }: { ids: string[]; done: () => void }) {
  const { data, refresh, close, toast } = useStudio()
  const [to, sendTo] = useState('')
  const [selected, pick] = useState(ids)
  const [note, write] = useState('')
  const { busy, error, run } = useAction()
  const username = to.trim()
  const [match, resolve] = useState<Recipient>()
  const [warning, warn] = useState('')
  const lookup = import.meta.env.VITE_TRANSFER_LOOKUP === 'true'
  useEffect(() => {
    if (!lookup || !username || username === data.user.username) return
    const ctl = new AbortController()
    const timer = setTimeout(() => {
      void api<Recipient>('transfers/recipient', 'POST', { username }, ctl.signal)
        .then((r) => {
          if (!ctl.signal.aborted) resolve(r)
        })
        .catch((e) => {
          if (!ctl.signal.aborted) warn(e.message)
        })
    }, 400)
    return () => {
      clearTimeout(timer)
      ctl.abort()
    }
  }, [username, lookup, data.user.username])
  const people = data.people
    .filter((p) => selected.includes(p.id))
    .map((p) => ({
      ...p,
      reason:
        p.phase === '访谈中'
          ? '访谈中'
          : data.transfers.some((t) => t.status === '待接收' && t.people.includes(p.id))
            ? '交接中'
            : '',
    }))
  const blocked = people.some((p) => p.reason)
  const valid = !blocked && people.length && username && username !== data.user.username && (!lookup || match)
  const send = () =>
    run(async () => {
      if (!valid) return
      await api('transfers', 'POST', {
        participant_ids: people.map((p) => p.id),
        target_username: username,
        note,
      })
      done()
      close()
      toast('已发起转移，可在通知中查看')
      await refresh()
    })
  return (
    <Sheet title={'转移 ' + people.length + ' 位受访者'}>
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault()
          void send()
        }}
      >
        <label>
          接收方账号
          <input
            required
            value={to}
            disabled={busy}
            autoComplete="off"
            onChange={(e) => {
              if (e.target.value.trim() !== username) {
                resolve(undefined)
                warn('')
              }
              sendTo(e.target.value)
            }}
          />
        </label>
        {username && (
          <p className="hint" role="status">
            {username === data.user.username
              ? '不能转移给自己'
              : !lookup
                ? '暂不支持预览接收方资料。请核对账号，提交时系统会验证账号是否有效。'
                : match
                  ? [match.display_name, match.organization, match.title].filter(Boolean).join(' · ')
                  : warning || '正在匹配账号…'}
          </p>
        )}
        <label>
          交接备注
          <textarea value={note} onChange={(e) => write(e.target.value)} />
        </label>
        <div className="recipients">
          {people.map((p) => (
            <button
              key={p.id}
              type="button"
              disabled={busy}
              aria-label={'移除' + personName(p)}
              data-blocked={!!p.reason}
              onClick={() => pick(selected.filter((id) => id !== p.id))}
            >
              {[personName(p), p.org || '机构未填', p.reason].filter(Boolean).join(' · ')} <X size={14} />
            </button>
          ))}
        </div>
        {blocked && <p role="alert">访谈中或交接中的受访者暂不可转移，请先移除标记的人员。</p>}
        <p className="hint">对方确认后才会变更归属。</p>
        {error && <p role="alert">{error}</p>}
        <footer className="actions">
          <button type="button" className="btn light" onClick={close}>
            取消
          </button>
          <button className="btn" disabled={busy || !valid}>
            发起转移
          </button>
        </footer>
      </form>
    </Sheet>
  )
}
