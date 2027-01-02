import { sessionKey, type Case, type Talk } from './claims'
import type { Person } from './model'
import type { Report } from './LiveReport'

export type Citation = {
  who: Person
  event: string
  seq: number
  excerpt?: string
  label?: string
  row?: Case
}
export type Facet = { title: string; refs: Citation[] }
export type Finding = {
  key: string
  label: string
  title: string
  note: string
  facets: Facet[]
  refs: Citation[]
  sessions: Person[]
  evidence: Case[]
  confirmed: number
}
export type Study = {
  source: 'report' | 'topics'
  items: Finding[]
  sample: Person[]
  expires?: number
  through?: number
  confirmedOnly?: boolean
}

export function peopleOf(refs: Citation[]) {
  return [...new Map(refs.map((r) => [sessionKey(r.who), r.who])).values()].sort((a, b) => b.time - a.time)
}
function finding(key: string, label: string, title: string, note: string, facets: Facet[]): Finding {
  const unique = new Map<string, Citation>()
  for (const ref of facets.flatMap((f) => f.refs))
    unique.set(JSON.stringify([sessionKey(ref.who), ref.event]), ref)
  const refs = [...unique.values()].sort((a, b) => b.who.time - a.who.time || a.seq - b.seq)
  // One claim may cite multiple events, and one event can support several
  // claims. Count by (session,claim), deduplicate displayed citations separately.
  const evidence = [
    ...new Map(
      facets.flatMap((f) => f.refs).flatMap((r) => (r.row ? [[r.row.id, r.row] as const] : [])),
    ).values(),
  ]
  const confirmed = evidence.filter((r) => r.claim.claim_status === 'confirmed').length
  return { key, label, title, note, facets, refs, sessions: peopleOf(refs), evidence, confirmed }
}

// 02 verifies consent and availability of saved reports on read. Also intersect
// with the current, authorized list. Never infer the sample from dashboard totals.
export function fromReport(doc: Report, available: Person[]): Study | undefined {
  if (
    !(Date.parse(doc.expires_at) > Date.now()) ||
    !doc.report_id ||
    !doc.sections?.length ||
    !doc.sample?.length
  )
    return
  const byId = new Map(available.map((p) => [p.session, p]))
  const sample = doc.sample.map((s) => byId.get(s.session_id))
  if (sample.some((p) => !p?.consent || p.restricted)) return
  const allowed = new Set(sample)
  const items = doc.sections.flatMap((section, i) => {
    return section.findings.flatMap((f, j) => {
      if (!f.text?.trim() || !f.sources?.length) return []
      const refs: Citation[] = []
      for (const key of new Set(f.sources)) {
        const r = doc.references?.[key],
          who = r && byId.get(r.session_id)
        if (!who || !allowed.has(who) || !r.event_id) return []
        refs.push({ who, event: r.event_id, seq: r.sequence_no })
      }
      // A report section may contain several different claims. Never
      // attribute the entire section's sources to any one of them.
      const label = section.title + (section.findings.length > 1 ? ' · ' + (j + 1) : '')
      return [finding(JSON.stringify([doc.report_id, i, j]), label, f.text, '', [{ title: f.text, refs }])]
    })
  })
  if (items.length)
    return { source: 'report', items, sample: [...allowed] as Person[], expires: Date.parse(doc.expires_at) }
}

// Keep the full study's order and wording. Replaying the interviews changes
// which citations are accessible, without implying a historic model verdict.
export function through(
  study: Study,
  sample: Person[],
  count: number | undefined,
  confirmedOnly = false,
): Study {
  const visible = sample.slice(0, count)
  const seen = new Set(visible.map(sessionKey))
  const items = study.items.map((item) => {
    const facets = item.facets
      .map((part) => ({
        ...part,
        refs: part.refs.filter(
          (ref) =>
            seen.has(sessionKey(ref.who)) && (!confirmedOnly || ref.row?.claim.claim_status === 'confirmed'),
        ),
      }))
      .filter((part) => part.refs.length)
    const view = finding(item.key, item.label, item.title, item.note, facets)
    if (study.source !== 'report') summarize(view)
    return view
  })
  return { ...study, items, sample: visible, through: count, confirmedOnly }
}

// Rank only after projecting the current time and confirmation filter. A
// report supplies event references, not claim statuses. Keep this ordering
// local to the desk so the evidence browser retains its original grouping.
export function rankFindings(study: Study) {
  const count = (f: Finding) => (study.source === 'report' ? f.refs.length : f.evidence.length)
  return [...study.items].sort(
    (a, b) =>
      count(b) - count(a) ||
      b.sessions.length - a.sessions.length ||
      (a.key < b.key ? -1 : a.key > b.key ? 1 : 0),
  )
}

// An open coding vocabulary. Related expressions can cross guide questions.
// These rules index mentions, not agreement, validity or evidence strength.
const vocabulary: [string, [string, RegExp][]][] = [
  [
    '天气影响',
    [
      ['雨雪', /雨天|下雨|雨大|小雨|雨一停|下雪|雨一|雨季|积水|雨伞|暴雨/],
      ['风与温度', /风太大|风向|大风天|天热|酷暑|天气太热|刮风/],
    ],
  ],
  [
    '换乘负担',
    [
      [
        '站内步行',
        /换乘.{0,12}(走|步行|距离|扶梯|楼梯|通道)|走.{0,8}换车|换乘通道|两条线之间|站台走|直达车.{0,12}天桥/,
      ],
      ['中途换车', /换乘|换车|直达线|直达公交|少换一|不换线|转车|接驳车错过|换两次/],
    ],
  ],
  [
    '时间把握',
    [
      ['预留时间', /预留|早出门|多留|留了半小时|提前.{0,5}(分钟|出门)|早了.{0,4}刻钟|余量|早走|提前两班/],
      [
        '准点',
        /准[点时]|几点[能钟]?到|时间.{0,5}(好算|稳|差不多|可控|预估|没准)|有时.{0,8}有时|谁也说不准|赌路况|迟到|延误|到站|还要多久|高架上干等|把握时间|晚点/,
      ],
    ],
  ],
  [
    '个人时间',
    [
      ['休息与放空', /睡一会|休息|补觉|打个盹|发.{0,4}呆|安静一会|勿扰|不回消息|心情放下|清掉/],
      ['阅读与听音', /耳机|听歌|听书|播客|听.{0,4}广播|看看书|打开书|小说/],
    ],
  ],
]
// Stable descriptive categories follow the terminology in 02. The first
// matching subtopic is a display index only; never infer agreement.
const general: typeof vocabulary = [
  ['操作上手', [['学习与引导', /上手|学习成本|第一次用|新手|操作引导|看不懂|使用说明/]]],
  ['价格与成本', [['费用与预算', /太贵|价格|预算|费用|成本|花费|性价比|价钱|收费/]]],
  ['隐私与授权', [['信息使用', /隐私|匿名|信息泄露|数据授权|知情同意/]]],
  ['响应速度', [['等待与卡顿', /加载慢|反应慢|延迟|卡顿|转圈|等很久|等待时间/]]],
  [
    '稳定与噪音',
    [
      ['噪音', /噪[声音]|噪点|响声|声音大|很吵|静音|低噪/],
      ['振动', /振动|震动|抖动|晃动|移位|跑偏|防滑|吸盘|不稳[定]?/],
    ],
  ],
  [
    '清洁与维护',
    [
      ['清洁', /清洁|清理|清洗|擦拭|消毒|残留/],
      ['维护', /保养|维护|维修|耐用|寿命|损坏|老化|故障/],
    ],
  ],
  [
    '操作与控制',
    [
      ['调速', /转速|调速|档位|挡位|无级变速|旋钮/],
      ['计时', /定时|倒计时|计时器/],
      ['操作方式', /按压|点动|按钮|按键|开关|控制面板|触发|启动方式|点按|操控/],
      ['读数', /刻度|读数|显示屏|数显/],
    ],
  ],
  [
    '容器与适配',
    [
      ['试管与管架', /试管|离心管|管架|EP管|冻存管/],
      ['适配', /容器|瓶子|烧杯|适配|夹具|转接头|规格|管径/],
    ],
  ],
  [
    '使用体验',
    [
      ['手部负担', /手酸|手[臂指腕]|手感|疲劳|握持|人机工学/],
      ['空间占用', /占地|占用空间|体积|占空间|工位布局|占台面/],
    ],
  ],
  [
    '混合过程',
    [
      ['样品处理', /样本处理|样品|试剂|溶剂|配液/],
      ['混合效果', /振荡|震荡|混匀|混合效果|涡旋|漩涡|气泡|飞溅/],
    ],
  ],
  ['购买意愿', [['采购与选型', /采购|购买|选购|选型|复购/]]],
]
export function normalText(text: string) {
  return text
    .normalize('NFKC')
    .trim()
    .replace(/\s+/gu, ' ')
    .replace(/[。.]$/u, '')
}
export function concept(row: Case): [string, string] | undefined {
  const quotation = row.sources
    .filter((s) => s.utterance)
    .map((s) => s.text)
    .join(' ')
  // Limit travel-specific terms such as '提前' to a transport context.
  // A guide question is useful for navigation but is not a topic expressed
  // by the participant. Only use published summary labels as evidence tags.
  const label = row.guide ? '' : (row.label?.normalize('NFKC').trim().replace(/\s+/g, ' ') ?? '')
  const commute = /通勤|上班|出门|地铁|公交|到站|早班|换乘|出发|列车|路况|骑车|骑行/.test(
    [row.topicTitle, quotation, label].join(' '),
  )
  const catalog = commute ? [...vocabulary, ...general] : general
  const matches = (value: string) => {
    for (const [name, parts] of catalog)
      for (const [part, pattern] of parts) if (pattern.test(value)) return [name, part] as [string, string]
  }
  return matches(quotation) ?? matches(label) ?? (label ? [label, label] : undefined)
}
function summarize(item: Finding) {
  const parts = item.facets.filter((f) => f.title !== item.label)
  item.title = item.label
  item.note = ''
  if (parts.length > 1) {
    item.note = parts
      .slice(0, 3)
      .map((f) => f.title + ' ' + peopleOf(f.refs).length + ' 场')
      .join('  ·  ')
  } else {
    const shared = statements(item.evidence).find((g) => g.sessions.size > 1)
    if (shared && shared.text !== item.label) item.note = shared.sessions.size + ' 场记录了同一表述'
    else if (parts.length) item.note = parts[0].title
  }
}
export function fromTalks(talks: Talk[]): Study {
  const groups = new Map<string, Map<string, Citation[]>>()
  for (const talk of talks)
    for (const row of talk.cases) {
      if (row.claim.claim_status === 'rejected') continue
      // Without any topic signal, merge exact repeated claims only.
      const exact = normalText(row.sources.find((s) => s.utterance)?.text || '')
      const [key, part] = concept(row) ?? [exact, exact]
      if (!key) continue
      const pieces = groups.get(key) ?? new Map<string, Citation[]>()
      const refs = pieces.get(part) ?? []
      for (const source of row.sources)
        refs.push({
          who: row.who,
          event: source.id,
          seq: source.seq,
          label: row.label,
          excerpt: source.text,
          row,
        })
      pieces.set(part, refs)
      groups.set(key, pieces)
    }
  const items = [...groups]
    .flatMap(([label, map]) => {
      const facets = Array.from(map, ([title, refs]) => ({ title, refs })).sort(
        (a, b) => peopleOf(b.refs).length - peopleOf(a.refs).length,
      )
      const item = finding(label, label, label, '', facets)
      summarize(item)
      // Single anecdotes are accessible in Evidence. A topic match alone does
      // not warrant promoting a statement to an inferred research finding.
      return item.sessions.length >= 2 || (talks.length === 1 && item.evidence.length > 1) ? [item] : []
    })
    .sort((a, b) => b.sessions.length - a.sessions.length || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
  return { source: 'topics', items, sample: talks.map((t) => t.who) }
}

// Exact wording only. Preserve negation, punctuation inside sentences,
// units and qualifiers. No similarity score can turn mentions into votes.
export function statements(rows: Case[]) {
  const byText = new Map<string, { text: string; sessions: Map<string, Case[]> }>()
  for (const row of rows) {
    const text = row.sources.map((s) => (s.utterance ? s.text : '原始记录 · #' + s.seq)).join('\n')
    if (!text) continue
    const id = sessionKey(row.who)
    const key = row.sources.every((s) => s.utterance)
      ? JSON.stringify(row.sources.map((s) => normalText(s.text)))
      : row.id
    const entry = byText.get(key) ?? { text, sessions: new Map<string, Case[]>() }
    const list = entry.sessions.get(id) ?? []
    list.push(row)
    entry.sessions.set(id, list)
    byText.set(key, entry)
  }
  return [...byText.values()].sort((a, b) => b.sessions.size - a.sessions.size)
}

// Membership intersection counts joint mentions, never agreement.
export function sharedSessions(a: Finding, b: Finding) {
  const other = new Set(b.sessions.map(sessionKey))
  return new Set(a.sessions.map(sessionKey).filter((id) => other.has(id)))
}
