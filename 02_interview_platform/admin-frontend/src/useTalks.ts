import { useEffect, useMemo, useState, useRef } from 'react'
import type { Person } from './model'
import { useStudio } from './state'
import { sessionKey, sessionTalk, type Talk } from './claims'

// A workspace refresh replaces Person objects, invalidating the shared snapshot cache.
const cache = new WeakMap<Person, Promise<Talk | undefined>>()
const invalidated = new EventTarget()

function read(who: Person): Promise<Talk | undefined> {
  const cached = cache.get(who)
  if (cached) return cached
  const task: Promise<Talk | undefined> = sessionTalk(who, AbortSignal.timeout?.(18000)).catch((err) => {
    if (cache.get(who) === task) cache.delete(who)
    throw err
  })
  cache.set(who, task)
  return task
}

// Read only the selected topic, never all record exports. Drop results from an old topic or refresh.
export function useTalks(scopeId: string) {
  const { data } = useStudio()
  const [revision, request] = useState(0)
  const sessions = useMemo(
    () =>
      (data.records || data.people)
        .filter((p) => (!scopeId || p.topic === scopeId) && !p.restricted && p.phase !== '未开始')
        .sort(
          (a, b) =>
            b.time - a.time || (sessionKey(a) < sessionKey(b) ? -1 : sessionKey(a) > sessionKey(b) ? 1 : 0),
        ),
    [data.records, data.people, scopeId],
  )
  useEffect(() => {
    const refresh = (event: Event) => {
      const changed = (event as CustomEvent<Set<Person>>).detail
      if (sessions.some((who) => changed.has(who))) request((n) => n + 1)
    }
    invalidated.addEventListener('refresh', refresh)
    return () => invalidated.removeEventListener('refresh', refresh)
  }, [sessions])
  const previous = useRef<{ sessions: typeof sessions; parts: Talk[]; missing: number[] } | null>(null)
  const resume = useRef(false)
  const [remote, receive] = useState({
    sessions,
    loaded: 0,
    talks: [] as Talk[],
    failed: 0,
    loading: true,
  })
  useEffect(() => {
    const ctl = new AbortController()
    const saved = resume.current && previous.current?.sessions === sessions ? previous.current : undefined
    resume.current = false
    previous.current = null
    const work = saved ? saved.missing : sessions.map((_, i) => i)
    const missing: number[] = []
    const parts: Talk[] = saved?.parts.slice() || []
    receive({
      sessions,
      loaded: sessions.length - work.length,
      talks: parts.flat(),
      failed: 0,
      loading: !!work.length,
    })
    let cursor = 0,
      failed = 0,
      completed = sessions.length - work.length
    let timer: number | undefined
    // Keep interview order as slower sessions arrive. Limit costly regrouping to a few times a second.
    function publish() {
      timer = undefined
      if (!ctl.signal.aborted)
        receive({
          sessions,
          talks: parts.flat(),
          failed,
          loaded: completed,
          loading: completed < sessions.length,
        })
    }
    async function worker() {
      while (!ctl.signal.aborted && cursor < work.length) {
        const i = work[cursor++]
        try {
          const talk = await read(sessions[i])
          if (talk) parts[i] = talk
        } catch {
          failed++
          missing.push(i)
        }
        if (ctl.signal.aborted) return
        completed++
        timer ??= window.setTimeout(publish, 180)
      }
    }
    void Promise.all([worker(), worker(), worker()]).then(() => {
      window.clearTimeout(timer)
      if (!ctl.signal.aborted && missing.length) previous.current = { sessions, parts, missing }
      publish()
    })
    return () => {
      window.clearTimeout(timer)
      ctl.abort()
    }
  }, [sessions, revision])
  const ready = remote.sessions === sessions
  const rows = ready ? remote.talks : undefined
  const talks = useMemo(() => {
    const titles = new Map(data.topics.map((t) => [t.id, t.title]))
    return (rows ?? []).map((t) => ({
      ...t,
      cases: t.cases.map((r) => ({ ...r, topicTitle: titles.get(t.who.topic) })),
    }))
  }, [rows, data.topics])
  return {
    talks,
    loading: !ready || remote.loading,
    failed: ready ? remote.failed : 0,
    loaded: ready ? remote.loaded : 0,
    total: sessions.length,
    reload: () => {
      sessions.forEach((who) => cache.delete(who))
      invalidated.dispatchEvent(new CustomEvent('refresh', { detail: new Set(sessions) }))
    },
    retry: () => {
      resume.current = true
      request((n) => n + 1)
    },
  }
}
