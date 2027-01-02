import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowRight, LoaderCircle } from 'lucide-react'
import { Arrival } from '../Arrival'
import type { Workspace } from '../model'
import { api, loadPlatform, logout, token, tokenKey, useAction } from '../platform'
import { Field, Modal, ripple } from '../shared/Controls'
import { growInk, prints } from './growth'
import '../shared/fields.css'
import './login.css'

function Recovery({
  close,
}: {
  username: string
  close: () => void
  onReset: (email: string) => void
}) {
  return (
    <Modal title="找回密码" close={close}>
      <div className="login-recovery">
        <p>自部署实例请通过部署管理员或后端密码重设接口重置密码。</p>
        <button type="button" className="btn ripple" onClick={close}>
          返回登录 <ArrowRight />
        </button>
      </div>
    </Modal>
  )
}

function InkMark() {
  const mark = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => growInk(mark.current!, !token()), [])
  return (
    <div className="login-art" ref={mark} aria-hidden="true">
      {prints.map(({ name, root: [x, y] }) => (
        <canvas
          key={name}
          className={'login-print ' + name}
          style={{ transformOrigin: x + '% ' + y + '%' }}
        />
      ))}
    </div>
  )
}

export function Login({ ready }: { ready?: (workspace: Workspace) => void }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [submitted, setSubmitted] = useState(false)
  const [help, setHelp] = useState(false)
  const [restoring, setRestoring] = useState(() => !!token())
  const { run, busy, error, setError } = useAction()
  const resume = async () => {
    if (ready) ready(await loadPlatform())
  }
  useEffect(() => {
    document.title = '登录 · 远见 Yonder'
    if (restoring) void run(resume)
  }, [])

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setSubmitted(true)
    if (!username.trim() || !password) {
      const field = !username.trim() ? 'username' : 'password'
      event.currentTarget.querySelector<HTMLInputElement>(`input[name="${field}"]`)?.focus()
      return
    }
    void run(async () => {
      const result = await api<{ token: string }>('login', 'POST', { username: username.trim(), password })
      if (!result.token) throw Error('登录失败，请重试')
      sessionStorage.setItem(tokenKey, result.token)
      setSubmitted(false)
      setPassword('')
      try {
        await resume()
      } catch (err) {
        // A workspace failure can be retried without sending credentials again.
        setRestoring(true)
        throw err
      }
    })
  }

  const message = error === 'Failed to fetch' ? '无法连接到平台，请检查网络后重试。' : error
  return (
    <div className="login" onPointerDownCapture={ripple}>
      <header className="login-top">
        <div className="login-brand">
          <img src="./mark.svg" alt="远见" />
          Yonder
        </div>
      </header>
      <InkMark />
      <main className="login-panel">
        {restoring ? (
          <section className="login-resume">
            {error ? (
              <>
                <h1>工作台连接中断</h1>
                <p role="alert">{message}</p>
                <button className="btn ripple" onClick={() => void run(resume)}>
                  重新连接
                </button>
                <button className="quiet ripple" onClick={logout}>
                  切换账号
                </button>
              </>
            ) : (
              <Arrival motion="ask" label="正在连接工作区" />
            )}
          </section>
        ) : (
          <form onSubmit={submit} onInput={() => setError('')} noValidate autoComplete="on">
            <h1>欢迎回来</h1>
            <p>登录远见访谈工作台。</p>
            <fieldset disabled={busy}>
              <Field
                name="username"
                label="账号"
                autoComplete="username"
                value={username}
                onChange={setUsername}
                error={submitted && !username.trim() ? '请输入账号' : ''}
                required
              />
              <Field
                name="password"
                label="密码"
                type="password"
                autoComplete="current-password"
                value={password}
                onChange={setPassword}
                error={submitted && !password ? '请输入密码' : ''}
                required
              />
            </fieldset>
            <div className="login-assist">
              {message && <small role="alert">{message}</small>}
              <button
                className="quiet ripple"
                type="button"
                disabled={busy}
                onClick={() => {
                  setPassword('')
                  setSubmitted(false)
                  setError('')
                  setHelp(true)
                }}
              >
                忘记密码？
              </button>
            </div>
            <div className="login-submit">
              <button className="btn ripple" type="submit" disabled={busy} aria-busy={busy}>
                登录 {busy ? <LoaderCircle className="spin" aria-hidden="true" /> : <ArrowRight />}
              </button>
              <span className="sr-only" role="status">
                {busy && (token() ? '正在连接工作区' : '正在登录')}
              </span>
            </div>
          </form>
        )}
      </main>
      {help && (
        <Recovery
          username={username}
          close={() => setHelp(false)}
          onReset={(email) => {
            if (email) setUsername(email)
            setPassword('')
          }}
        />
      )}
    </div>
  )
}
