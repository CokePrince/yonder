import { useState } from 'react'
import { storageKey, type Person, type Topic, type Workspace } from './model'

export const tokenKey = 'yonder-platform-token'
export const token = () => sessionStorage.getItem(tokenKey) || ''
export function logout() {
  sessionStorage.removeItem(tokenKey)
  location.replace(location.pathname)
}
export class ApiError extends Error {
  constructor(message: string, readonly status: number, readonly code?: string) {
    super(message)
  }
}
export async function api<T = unknown>(
  path: string,
  method = 'GET',
  body?: unknown,
  signal?: AbortSignal,
  optional = false,
): Promise<T> {
  const headers = new Headers()
  if (token()) headers.set('Authorization', 'Bearer ' + token())
  const form = body instanceof FormData
  if (body && !form) headers.set('Content-Type', 'application/json')
  const res = await fetch(path.startsWith('/api/') ? path : '/api/admin/' + path, {
    method,
    signal,
    cache: 'no-store',
    headers,
    body: form ? body : JSON.stringify(body),
  })
  if (res.status === 404 && optional) return undefined as T
  if (res.status === 401 && token()) logout()
  const value = await res.json().catch(() => null)
  if (!res.ok) throw new ApiError(
    typeof value?.detail === 'string' ? value.detail : '请求失败 (' + res.status + ')', res.status, value?.code,
  )
  if (!value && res.status !== 204) throw Error('请检查 02 访谈平台的 API 地址')
  return value as T
}
export function useAction() {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function run(task: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      await task()
    } catch (e) {
      setError(e instanceof Error ? e.message : '操作失败，请重试')
    } finally {
      setBusy(false)
    }
  }
  return { error, busy, run, setError }
}

interface Admin {
  id: string
  display_name: string
  username: string
  organization: string
  title: string
  role: string
  is_active: boolean
  show_in_consent: boolean
  show_org_in_consent: boolean
  show_title_in_consent: boolean
  theme_primary: string
  consent_branding?: { avatar_image: string; organization_logo: string; use_logo_watermark: boolean }
}
interface Subject {
  id: string
  name: string
  organization: string
  title: string
  allowed_topics: string[]
  default_topic: string
  allowed_topic_mode: string
  can_create_topic: boolean
  admin_display_text: string
  status: string
  used_session_id?: string
  created_at: string
}
interface Summary {
  session_id: string
  created_at: string
  status: string
  access_restricted: boolean
  analysis_unavailable_reason: string | null
  study: { title: string; participant_id?: string; participant_name?: string }
}
interface Transfer {
  id: string
  created_at: string
  sender_display_name: string
  target_display_name: string
  is_sender: boolean
  is_target: boolean
  participant_ids: string[]
  status: string
  note: string
}
interface KB {
  id: string
  name: string
  domain: string
  description: string
  interview_guide: string
  is_shared: boolean
  is_owner: boolean
  is_system: boolean
}
interface Study {
  id: string
  title: string
  description: string
  knowledge_base_id: string
  is_active: boolean
}
const list = async <T>(path: string) => (await api<{ items: T[] }>(path)).items
const prefKey = (id: string) => storageKey + ':02:' + id
type Prefs = Pick<Workspace, 'current' | 'liked'> & { palettes: Record<string, number> }
export function persist(w: Workspace) {
  const palettes = Object.fromEntries(w.topics.map((t) => [t.id, t.palette]))
  localStorage.setItem(prefKey(w.user.id!), JSON.stringify({ current: w.current, liked: w.liked, palettes }))
}
export interface SyncState {
  unread_count: number
  pending_transfers_count: number
  inbox_version: string
  workspace_version: string
  latest_notification: {
    id: string
    title: string
    content: string
    is_read: boolean
    created_at: string
  } | null
}

function mapTransfers(transfers: Transfer[]): Workspace['transfers'] {
  return transfers
    .filter((t) => t.is_sender || t.is_target)
    .map((t) => ({
      id: t.id,
      created: t.created_at,
      outgoing: t.is_sender,
      from: t.is_sender ? '我' : t.sender_display_name,
      to: t.is_sender ? t.target_display_name : '我',
      people: t.participant_ids,
      note: t.note,
      status:
        t.status === 'accepted'
          ? '已接收'
          : t.status === 'rejected'
            ? '已拒绝'
            : t.status === 'cancelled'
              ? '已撤回'
              : '待接收',
    }))
}

export async function loadSyncState(signal?: AbortSignal): Promise<SyncState> {
  return api<SyncState>('sync-state', 'GET', undefined, signal)
}

export async function loadInbox(signal?: AbortSignal): Promise<
  Pick<Workspace, 'unread' | 'read' | 'notifications' | 'transfers'>
> {
  const [notifications, transfersRes] = await Promise.all([
    api<{ unread_count: number; pending_transfers_count: number; items: Workspace['notifications'] }>(
      'notifications',
      'GET',
      undefined,
      signal,
    ),
    api<{ items: Transfer[] }>('transfers?type=all', 'GET', undefined, signal),
  ])
  return {
    unread: notifications.unread_count,
    read: !notifications.unread_count && !notifications.pending_transfers_count,
    notifications: notifications.items,
    transfers: mapTransfers(transfersRes.items),
  }
}

export async function loadPlatform(preferred?: string): Promise<Workspace> {
  const admin = await api<Admin>('me')
  const superuser = admin.role === 'super_admin'
  const [studies, kbs, subjects, sessions, notifications, transfers] = await Promise.all([
    list<Study>('topics'),
    list<KB>('knowledge-bases'),
    list<Subject>('participants'),
    api<{ sessions: Summary[] }>('/api/research/sessions?summary=true'),
    api<{ unread_count: number; pending_transfers_count: number; items: Workspace['notifications'] }>(
      'notifications',
    ),
    list<Transfer>('transfers?type=all'),
  ])
  let prefs: Partial<Prefs> = {}
  try {
    prefs = JSON.parse(localStorage.getItem(prefKey(admin.id)) || '{}') || {}
  } catch {
    /* Local preferences are optional. */
  }
  const topics = studies.map(
    (t, i): Topic => ({
      id: t.id,
      title: t.title,
      description: t.description,
      active: t.is_active,
      book: t.knowledge_base_id,
      palette: prefs.palettes?.[t.id] ?? i % 4,
    }),
  )
  const idFor = (title: string) => topics.find((t) => t.title === title)?.id || title
  const people = subjects.map(
    (p): Person => ({
      id: p.id,
      name: p.name,
      org: p.organization,
      job: p.title,
      topic: idFor(p.default_topic),
      permissions: p.allowed_topics.map(idFor),
      all: p.allowed_topic_mode === 'all',
      canCreate: p.can_create_topic,
      phase: p.status === 'unused' ? '未开始' : p.status === 'active' ? '访谈中' : '已完成',
      time: Date.parse(p.created_at),
      owner: p.admin_display_text,
      duration: 0,
      consent: false,
      session: p.used_session_id,
    }),
  )
  const byId = new Map(people.map((p) => [p.id, p]))
  const records = sessions.sessions
    .map(
      (s): Person => ({
        id: s.study.participant_id || s.session_id,
        name: s.study.participant_name || byId.get(s.study.participant_id || '')?.name || '',
        org: byId.get(s.study.participant_id || '')?.org || '',
        job: byId.get(s.study.participant_id || '')?.job || '',
        topic: idFor(s.study.title),
        session: s.session_id,
        permissions: [],
        canCreate: false,
        phase: s.status === 'ended' ? '已完成' : '访谈中',
        statusText: (
          { paused: '已暂停', awaiting_consent: '待同意', handoff: '人工接管中' } as Record<string, string>
        )[s.status],
        time: Date.parse(s.created_at),
        duration: 0,
        consent: !s.analysis_unavailable_reason && !s.access_restricted,
        reason: s.analysis_unavailable_reason || '',
        restricted: s.access_restricted,
      }),
    )
    .sort((a, b) => b.time - a.time)
  const accessible = new Set(records.map((r) => r.session))
  const recent = new Map(
    records
      .slice()
      .reverse()
      .map((r) => [r.id, r.session]),
  )
  for (const person of people) {
    if (!accessible.has(person.session)) person.session = recent.get(person.id)
  }
  const available = new Set(topics.map((t) => t.id))
  const current = [preferred, prefs.current, ...records.map((r) => r.topic)].find(
    (id) => id && available.has(id),
  )
  const branding = admin.consent_branding
  return {
    current: current || topics[0]?.id || '',
    topics,
    people,
    records,
    liked: prefs.liked || [],
    books: kbs
      .filter((k) => k.id !== 'none')
      .map((k) => ({
        id: k.id,
        title: k.name,
        guide: k.interview_guide || '',
        domain: k.domain || '',
        description: k.description,
        shared: k.is_shared,
        system: k.is_system,
        locked: !superuser && (k.is_system || !k.is_owner),
      })),
    user: {
      id: admin.id,
      username: admin.username,
      name: admin.display_name || admin.username,
      org: admin.organization,
      job: admin.title,
      showName: admin.show_in_consent,
      showOrg: admin.show_org_in_consent,
      showJob: admin.show_title_in_consent,
      color: admin.theme_primary,
      avatar: branding?.avatar_image,
      logo: branding?.organization_logo,
      watermark: branding?.use_logo_watermark,
      base: '',
      model: '',
      voice: '',
    },
    unread: notifications.unread_count,
    read: !notifications.unread_count && !notifications.pending_transfers_count,
    notifications: notifications.items,
    transfers: mapTransfers(transfers),
  }
}

type Allowance = { used: number; limit: number; remaining: number }
export type Usage = {
  plan: { api_source: 'byok' | 'platform'; billing: 'beta' | 'payg' | 'monthly' | 'quarterly' | 'yearly'; tier: string }
  breakdown: Record<string, number>
  rewards: { name: string; source_type: string; stack_mode: string; interviews: number; reports: number }[]
  interviews: Allowance
  reports: Allowance & { period: 'month' | 'lifetime' }
}
export const reportPeriod = (usage: Usage) => usage.reports.period === 'month' ? '本月' : '终身'
