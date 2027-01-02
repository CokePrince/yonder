import type { WidgetID } from './catalog'

export const palettes = [
  { main: '#00998d', ink: '#1b3346', accent: '#ff6437', extra: ['#83a997', '#cc9535'] },
  { main: '#496ecc', ink: '#27283d', accent: '#f78c4c', extra: ['#759ebb', '#b88758'] },
  { main: '#e85830', ink: '#25363e', accent: '#efb82f', extra: ['#78a69a', '#8c7971'] },
  { main: '#769346', ink: '#443529', accent: '#ffa723', extra: ['#a2c5a3', '#507576'] },
]
export const phases = ['已完成', '访谈中', '未开始'] as const
export type Phase = (typeof phases)[number]
export interface Topic {
  id: string
  title: string
  description: string
  book: string
  active: boolean
  palette: number
}
export interface Person {
  id: string
  name: string
  org: string
  job: string
  topic: string
  permissions: string[]
  canCreate: boolean
  phase: Phase
  time: number
  duration: number
  consent: boolean
  owner?: string
  session?: string
  reason?: string
  restricted?: boolean
  statusText?: string
  all?: boolean
}
export interface Book {
  id: string
  title: string
  domain: string
  guide: string
  shared: boolean
  system?: boolean
  locked?: boolean
  description?: string
}
export interface Handoff {
  id: string
  created: string
  outgoing: boolean
  from: string
  to: string
  people: string[]
  note: string
  status: '待接收' | '已接收' | '已拒绝' | '已撤回'
}
export interface Workspace {
  current: string
  topics: Topic[]
  people: Person[]
  books: Book[]
  liked: WidgetID[]
  user: {
    id?: string
    username: string
    name: string
    org: string
    job: string
    showJob: boolean
    showName: boolean
    showOrg: boolean
    model: string
    voice: string
    base: string
    avatar?: string
    logo?: string
    watermark?: boolean
    color?: string
  }
  notifications: {
    id: string
    title: string
    content: string
    created_at: string
    is_read?: boolean
    payload?: { transfer_id?: string; important?: boolean; level?: string; link?: string }
  }[]
  records?: Person[]
  transfers: Handoff[]
  unread: number
  read: boolean
}
export const key = () =>
  crypto.randomUUID?.() ||
  Array.from(crypto.getRandomValues(new Uint32Array(4)), (n) => n.toString(16)).join('-')
export const two = (n: number) => n.toString().padStart(2, '0')
export const duration = (sec: number) => two(Math.floor(sec / 60)) + ':' + two(sec % 60)
export function stamp(time: number, full = false) {
  const d = new Date(time),
    today = new Date()
  const day =
    today.toDateString() === d.toDateString() ? '今天' : d.getMonth() + 1 + '月' + d.getDate() + '日'
  return (
    (full ? d.getFullYear() + '.' + two(d.getMonth() + 1) + '.' + two(d.getDate()) : day) +
    ' ' +
    two(d.getHours()) +
    ':' +
    two(d.getMinutes())
  )
}
export const storageKey = 'yonder-research-studio-v1'
export const personName = (p: Person) => p.name || '受访者 ' + p.id.slice(-4)
