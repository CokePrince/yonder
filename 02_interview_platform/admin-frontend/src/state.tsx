import { createContext, useContext, type ReactNode, type Dispatch, type SetStateAction } from 'react'
import type { Workspace, Topic, Person } from './model'

export const pages = {
  home: '工作台',
  topics: '访谈主题',
  people: '受访者',
  records: '访谈记录',
  evidence: '证据管理',
  reports: '访谈报告',
  books: '知识库',
  market: '组件市场',
  settings: '设置',
}
export type Page = keyof typeof pages
export function route() {
  const [path, param = ''] = location.hash.slice(1).split('/')
  return { page: (Object.hasOwn(pages, path) ? path : 'home') as Page, param }
}
export function go(page: Page, param = '') {
  location.hash = page + (param ? '/' + param : '')
}
// Do not write participant-derived labels to the address bar or browser history.
let readingLine:
  | { name: string; session: string; event: string; finding?: string; report?: boolean; confirmed?: boolean }
  | undefined
export function goToLine(name: string, session = '', event = '') {
  readingLine = { name, session, event }
  go('evidence', 'from-reading')
}
export function goToFinding(finding: string, report = false, confirmed = false) {
  readingLine = { name: '', session: '', event: '', finding, report, confirmed }
  go('evidence', 'from-reading')
}
export const readLine = () => readingLine
export function clearLine() {
  readingLine = undefined
  if (location.hash === '#evidence/from-reading') history.replaceState(null, '', '#evidence')
}
export interface ToastOptions {
  actionLabel?: string
  onAction?: () => void
  duration?: number
  tone?: 'info' | 'inbox'
}
interface Studio {
  data: Workspace
  set: Dispatch<SetStateAction<Workspace>>
  topic: Topic
  select: (id: string) => void
  people: Person[]
  records: Person[]
  refresh: (topicId?: string) => Promise<void>
  open: (node: ReactNode) => void
  close: () => void
  openReport: (node: ReactNode) => void
  closeReport: () => void
  reportPage: Page | null
  toast: (message: string, options?: ToastOptions) => void
}
export const Context = createContext<Studio>(null!)
export const useStudio = () => useContext(Context)
export function saveTopic(data: Workspace, topic: Topic) {
  return { ...data, topics: data.topics.map((t) => (t.id === topic.id ? topic : t)) }
}
export async function copyText(s: string, notify: (s: string) => void) {
  try {
    await navigator.clipboard.writeText(s)
    notify('已复制到剪贴板')
  } catch {
    window.prompt('复制以下内容', s)
  }
}
export function download(name: string, content: string | Blob, mime = 'text/plain') {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(
    typeof content === 'string' ? new Blob([content], { type: mime + ';charset=utf-8' }) : content,
  )
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 2000)
}
export function csv(name: string, rows: string[][]) {
  download(
    name + '.csv',
    '\ufeff' +
      rows
        .map((row) =>
          row
            .map((cell) => '"' + (/^[=+@\-\t\r]/.test(cell) ? "'" : '') + cell.replaceAll('"', '""') + '"')
            .join(','),
        )
        .join('\r\n'),
    'text/csv',
  )
}

export function workspaceScroll() {
  return matchMedia('(min-width: 901px)').matches
    ? document.querySelector<HTMLElement>('.workspace')!
    : document.documentElement
}
