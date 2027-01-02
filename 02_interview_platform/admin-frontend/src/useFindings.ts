import { useEffect, useMemo, useState } from 'react'
import { api } from './platform'
import type { Report } from './LiveReport'
import { remember, type Volume } from './reportLibrary'
import { fromReport, type Study } from './findings'
import { useStudio } from './state'

type Request = { source: unknown; study?: Study; book?: Volume; error: boolean }
export function useSavedStudy(scope: string, enabled = true) {
  const { data } = useStudio()
  const title = data.topics.find((t) => t.id === scope)?.title || scope
  const [revision, bump] = useState(0)
  const source = useMemo(
    () => ({
      title,
      records: enabled
        ? data.records?.filter((r) => r.topic === scope && !r.restricted && r.consent) || []
        : [],
    }),
    [scope, title, data.records, revision, enabled],
  )
  const [reply, receive] = useState<Request>()
  const current = reply?.source === source ? reply : undefined
  const checking = source.records.length > 0 && !current
  const refresh = () => bump((v) => v + 1)
  useEffect(() => {
    if (!source.records.length) return
    const ctl = new AbortController()
    const timer = window.setTimeout(() => ctl.abort(), 12000)
    let disposed = false
    api<Report | undefined>(
      'topic-analysis/latest?' + new URLSearchParams({ topic: source.title }),
      'GET',
      undefined,
      ctl.signal,
      true,
    )
      .then((doc) => {
        if (disposed) return
        if (doc) remember(data.user.id, [doc])
        const saved = doc && fromReport(doc, source.records)
        receive({
          source,
          study: saved,
          book: doc && {
            id: doc.report_id,
            title: doc.title,
            topic: scope,
            expires: Date.parse(doc.expires_at),
            created: Date.parse(doc.created_at),
            sessions: doc.sample.map((item) => item.session_id),
          },
          error: false,
        })
      })
      .catch(() => {
        if (!disposed) receive({ source, error: true })
      })
      .finally(() => clearTimeout(timer))
    window.addEventListener('yonder-report-saved', refresh)
    return () => {
      disposed = true
      clearTimeout(timer)
      ctl.abort()
      window.removeEventListener('yonder-report-saved', refresh)
    }
  }, [source])
  useEffect(() => {
    const expiry = current?.book?.expires
    if (!expiry) return
    const expire = () => {
      if (expiry <= Date.now()) refresh()
    }
    const id = window.setInterval(expire, 15000)
    document.addEventListener('visibilitychange', expire)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', expire)
    }
  }, [current])
  return { current, checking, refresh }
}
