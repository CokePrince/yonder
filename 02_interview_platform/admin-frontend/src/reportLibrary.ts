import type { Report } from './LiveReport'
import { storageKey, type Person, type Workspace } from './model'
import { api } from './platform'

export type Volume = {
  id: string
  topic: string
  title: string
  created: number
  sessions: string[]
  expires?: number
  focus?: number
}

// Only identifiers and expiry times are indexed. A remembered ID grants no access.
const indexKey = (owner: string) => storageKey + ':reports:' + owner
function known(owner: string): Map<string, number> {
  try {
    const entries = JSON.parse(localStorage.getItem(indexKey(owner)) || '[]')
    return new Map<string, number>(entries)
  } catch {
    return new Map()
  }
}

export function remember(owner: string | undefined, docs: Report[], missing: string[] = []) {
  if (!owner) return
  const entries = known(owner)
  for (const doc of docs) entries.set(doc.report_id, Date.parse(doc.expires_at))
  for (const id of missing) entries.delete(id)
  for (const [id, time] of entries) if (!(time > Date.now())) entries.delete(id)
  try {
    localStorage.setItem(indexKey(owner), JSON.stringify([...entries]))
  } catch {
    // Private browsing may disable storage. Current reports still come from 02.
  }
}

export const readVolume = (id: string, signal: AbortSignal) =>
  api<Report | undefined>('topic-analysis/reports/' + encodeURIComponent(id), 'GET', undefined, signal, true)

export function authorizedRows(sessions: string[], records: Map<string, Person>) {
  const rows: Person[] = []
  for (const id of sessions) {
    const p = records.get(id)
    if (!p?.consent || p.restricted) return
    rows.push(p)
  }
  return rows
}

type Summary = Pick<Report, 'report_id' | 'title' | 'created_at' | 'expires_at'> & {
  session_ids: string[]
}

export async function loadVolumes(data: Workspace, signal: AbortSignal) {
  const owner = data.user.id!
  const records = new Map(data.records?.map((p) => [p.session || p.id, p]))
  const list = await api<{ items: Summary[] } | undefined>('topic-analysis/reports', 'GET', undefined, signal, true)
  const { items, failed } = list
    ? { items: list.items, failed: false }
    : await loadKnown(data, owner, records, signal)
  const volumes: Volume[] = []
  for (const item of items) {
    const rows = authorizedRows(item.session_ids, records)
    const expires = Date.parse(item.expires_at)
    if (!rows?.length || rows.some((p) => p.topic !== rows[0].topic) || !(expires > Date.now())) continue
    volumes.push({
      id: item.report_id,
      title: item.title,
      topic: rows[0].topic,
      sessions: item.session_ids,
      expires,
      created: Date.parse(item.created_at),
    })
  }
  return { volumes, failed }
}

// Compatibility with 02 versions without the report collection endpoint.
async function loadKnown(data: Workspace, owner: string, records: Map<string, Person>, signal: AbortSignal) {
  const names = new Map(data.topics.map((t) => [t.id, t.title]))
  const topics = new Set<string>()
  for (const p of records.values()) {
    if (p.consent && !p.restricted) topics.add(names.get(p.topic) || p.topic)
  }
  const docs = new Map<string, Report>()
  const missing: string[] = []
  let failed = false
  // Limit concurrent requests even in workspaces with many topics.
  async function collect(keys: string[], read: (key: string) => Promise<Report | undefined>, byId = false) {
    const queue = keys.values()
    async function worker() {
      for (const key of queue) {
        if (signal.aborted) return
        try {
          const doc = await read(key)
          if (doc) docs.set(doc.report_id, doc)
          else if (byId) missing.push(key)
        } catch {
          failed = true
        }
      }
    }
    await Promise.all(Array.from({ length: 4 }, worker))
  }

  await collect([...topics], (topic) =>
    api<Report | undefined>(
      'topic-analysis/latest?' + new URLSearchParams({ topic }),
      'GET',
      undefined,
      signal,
      true,
    ),
  )
  const older = [...known(owner)].filter(([id, until]) => until > Date.now() && !docs.has(id))
  await collect(
    older.map(([id]) => id),
    (id) => readVolume(id, signal),
    true,
  )
  if (!signal.aborted) remember(owner, [...docs.values()], missing)
  return {
    items: [...docs.values()].map((doc) => ({
      ...doc,
      session_ids: doc.sample.map((item) => item.session_id),
    })),
    failed,
  }
}
