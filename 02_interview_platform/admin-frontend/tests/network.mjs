// A synthetic, delayed 02 via Playwright routes. No backend credentials or models.
import { mkdir } from 'node:fs/promises'
import { setTimeout as sleep } from 'node:timers/promises'
import assert from 'node:assert/strict'
import { createServer } from 'vite'
import { launch } from './browser.mjs'
import { record } from '../tools/capture.mjs'

const video = process.argv.includes('--record')
const root = 'test-results/showcase'
await mkdir(root, { recursive: true })
const server = await createServer({
  mode: 'platform',
  server: { host: '127.0.0.1', port: 0, strictPort: false, open: false },
  logLevel: 'warn',
})
await server.listen()
const b = await launch()
const page = await b.newPage({ viewport: { width: 1366, height: 810 } })
page.setDefaultTimeout(13000)
const issues = []
const images = []
page.on('request', (req) => {
  if (req.resourceType() === 'image') images.push(req.url())
})
page.on('pageerror', (err) => issues.push(err.stack || err.message))
const project = '城市通勤体验研究'
const people = Array.from({ length: 32 }, (_, j) => ({
  id: 'id-' + j,
  name: '样本 ' + String(j + 1).padStart(2, '0'),
  allowed_topics: [project],
  default_topic: project,
  created_at: new Date(Date.now() - j * 86400000).toISOString(),
  status: 'used',
  used_session_id: 'visit-' + j,
}))
const sessions = people.map((p) => ({
  session_id: p.used_session_id,
  created_at: p.created_at,
  status: 'ended',
  study: { title: project, participant_id: p.id, participant_name: p.name },
}))
const archive = '小组阅读习惯'
const groups = [
  ['上下班的耗时', '地铁时间稳，每天八点半前能到。'],
  ['出发前的安排', '出门前先看看实时到站。'],
  ['换线的体验', '直达线更好，不用换车。'],
  ['车上的活动', '我在车上听播客。'],
  ['天气变化', '下雨就改坐公交。'],
]
function response(j) {
  const [topic, text] = groups[j % groups.length]
  const id = 'answer-' + j
  return {
    session_id: 'visit-' + j,
    consent: { accepted: true },
    events: [
      {
        actor: 'participant',
        event_id: id,
        sequence_no: 1,
        event_type: 'participant.utterance.final',
        payload: { text },
      },
    ],
    claims: [
      {
        claim_id: id,
        claim_status: 'proposed',
        claim_origin: 'participant_report',
        evidence_level: 'L1_supported_claim',
        evidence_event_ids: [id],
        text,
      },
    ],
    topic_summaries: [{ topic, summary: '模拟归组', source_event_ids: [id] }],
  }
}
const fixtures = {
  '/api/admin/sync-state': { inbox_version: '1', workspace_version: '1' },
  '/api/admin/topics/metro/components': { topic_id: 'metro', enabled_ids: [], configs: {} },
  '/api/admin/topics/books/components': { topic_id: 'books', enabled_ids: [], configs: {} },
  '/api/admin/me': {
    id: 'test',
    username: '合成数据',
    display_name: '模拟研究员',
    organization: '延迟测试 · 合成访谈',
    role: 'admin',
  },
  '/api/admin/topics': {
    items: [
      {
        id: 'metro',
        title: project,
        is_active: true,
        description: '了解通勤者的出行选择、情绪变化与真实需求。',
      },
      { id: 'books', title: archive, is_active: true },
    ],
  },
  '/api/admin/knowledge-bases': { items: [] },
  '/api/admin/participants': { items: people },
  '/api/research/sessions': { sessions },
  '/api/admin/notifications': { items: [], unread_count: 0 },
  '/api/admin/transfers': { items: [] },
}
let reportRequests = 0
const stages = [
  { phase: 'preparing' },
  { phase: 'analysis', sessions: 32, completed: 3, total: 7 },
  { phase: 'rendering', sessions: 32 },
]
let saved = false,
  fail = true,
  active = 0,
  peak = 0,
  requests = 0
let stop
const lag = async (ms) => sleep(video ? ms : Math.max(65, ms / 4))
const home = () => page.locator('.side-nav [href="#home"]').click()
const evidence = () => page.locator('.side-nav [href="#evidence"]').click()
try {
  // The glyphs share a nominal area. Exercise collisions and palette overflow
  // even when previously registered keys drop out of the active study.
  const { assignMarks } = await server.ssrLoadModule('/src/ink/marks.ts')
  const { shapes, outline, hitBox } = await server.ssrLoadModule('/src/ink/shapes.ts')
  for (const shape of shapes) {
    const { radii } = outline(shape)
    const area = radii.reduce((sum, r) => sum + r * r, 0) / radii.length
    assert(Math.abs(area - 1) < 0.001 && Math.max(...radii) < hitBox / 2, shape)
  }
  const many = Array.from({ length: 160 }, (_, i) => ({ key: '组' + i }))
  const palette = ['#00998d', '#1b3346', '#ff6437', '#83a997', '#cc9535', '#94607a', '#407790', '#a55742']
  const first = assignMarks(new Map(), many.slice(0, 10), palette)
  const extended = assignMarks(first, many.slice(4).reverse(), palette)
  assert.equal(new Set([...extended.values()].map((m) => m.tone + m.shape)).size, many.length)
  for (const [key, mark] of first) assert.deepEqual(extended.get(key), mark)
  assert.deepEqual(assignMarks(new Map(), many.slice(0, 10).reverse(), palette), first)

  // Identical input must project the same groups on both data paths.
  // An event may back two claims and a claim may have several sources.
  const { fromTalks, statements, through, sharedSessions, rankFindings } =
    await server.ssrLoadModule('/src/findings.ts')
  const makeTalk = (session, specs) => {
    const who = { session, time: Number(session) }
    return {
      who,
      cases: specs.map(([text, label, events, status = 'proposed', guide = false], i) => ({
        id: session + '-' + i,
        who,
        guide,
        label,
        claim: { text, claim_status: status },
        sources: events.map((id) => ({ id, seq: Number(id), text, utterance: true })),
      })),
    }
  }
  const raw = [
    makeTalk('1', [
      ['需要遮光。', '光照', ['1', '2'], 'confirmed'],
      ['偏好暖光', '光照', ['1']],
      ['不需要护栏', '护栏', ['3']],
      ['甲', '体验', ['4'], 'proposed', true],
    ]),
    makeTalk('2', [
      ['需要遮光', '光照', ['1', '2']],
      ['需要护栏', '护栏', ['2']],
      ['乙', '体验', ['3'], 'proposed', true],
    ]),
    makeTalk('3', [
      ['不需要遮光', '光照', ['1']],
      ['需要护栏', '护栏', ['2'], 'rejected'],
    ]),
  ]
  const study = fromTalks(raw, false)
  assert.deepEqual(study.items, fromTalks(raw, true).items)
  assert.deepEqual(
    study.items.map((i) => i.label),
    ['光照', '护栏'],
  )
  const [light, rail] = study.items
  assert.deepEqual(
    [light.sessions.length, light.evidence.length, light.refs.length, light.confirmed],
    [3, 4, 5, 1],
  )
  assert.equal(sharedSessions(light, rail).size, 2)
  assert.deepEqual(
    statements(light.evidence).map((g) => g.sessions.size),
    [2, 1, 1],
  )
  assert.equal(through(study, study.sample, undefined, true).items[0].refs.length, 2)
  assert.equal(through(study, study.sample, 1).items[0].confirmed, 1)
  const fewerSessions = { ...rail, evidence: [...rail.evidence, ...light.evidence] }
  const contrast = { ...study, items: [light, fewerSessions] }
  assert.equal(rankFindings(contrast)[0], fewerSessions)
  assert.equal(rankFindings({ ...contrast, source: 'report' })[0], light)
  await page.addInitScript(() => sessionStorage.setItem('yonder-platform-token', 'test-only'))
  await page.route('**/api/**', async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname
    if (req.method() !== 'GET') {
      issues.push(path)
      return route.abort()
    }
    const send = (json, status = 200) => route.fulfill({ json, status }).catch(() => {})
    if (path in fixtures) {
      await lag(path === '/api/admin/me' ? 1100 : 740)
      return send(fixtures[path])
    }
    if (path === '/api/admin/topic-analysis/status') {
      return send({ running: !!stages.length, progress: stages.shift() })
    }
    if (path.endsWith('/record')) {
      await lag(1600)
      return send({ dialogue: [], events: [], api_traces: [] })
    }
    if (path === '/api/admin/topic-analysis/latest') {
      reportRequests++
      await lag(1380)
      if (!saved) return send({ detail: '尚无报告' }, 404)
      return send({
        report_id: 'saved',
        expires_at: new Date(Date.now() + 60000).toISOString(),
        sample: sessions.slice(0, 2),
        sections: [
          {
            title: '到达时间',
            findings: [{ text: '赶早班时，准点比车程更重要。', sources: ['A', 'B', 'C'] }],
          },
          { title: '无效来源', findings: [{ text: '缺少来源的结论', sources: ['D'] }] },
          ...(!video
            ? [
                {
                  title: '同节的两条发现',
                  findings: [
                    { text: '步行时间', sources: ['A'] },
                    { text: '候车时间', sources: ['B'] },
                  ],
                },
              ]
            : []),
        ],
        references: {
          A: { session_id: 'visit-0', event_id: 'answer-0', sequence_no: 1 },
          B: { session_id: 'visit-1', event_id: 'answer-1', sequence_no: 1 },
          C: { session_id: 'visit-0', event_id: 'answer-0', sequence_no: 1 },
        },
      })
    }
    const routeID = path.match(/^\/api\/research\/sessions\/visit-(\d+)$/)
    if (routeID) {
      requests++
      active++
      peak = Math.max(peak, active)
      const j = Number(routeID[1])
      await lag(340 + 90 * (j % 4))
      active--
      if (fail && j === 22) return send({ detail: '模拟超时' }, 504)
      return send(response(j))
    }
    issues.push(path)
    return route.abort()
  })

  await page.goto(server.resolvedUrls.local[0])
  await page.locator('.login .arrival[data-motion="ask"]').waitFor()
  assert(!images.some((url) => url.includes('ink.webp')), 'login requested the evidence scan')
  if (video) stop = await record(await page.context().newCDPSession(page), root + '/loading.mp4', 1366, 810)

  await page.locator('.hero .arrival[data-motion="gather"] progress').waitFor()
  await page.getByRole('heading', { name: '报告洞察' }).waitFor()
  await page.locator('.hero .arrival.compact progress').waitFor()
  await lag(1920)
  await page.screenshot({ path: root + '/progress.png' })
  await page.locator('.findings .warning').filter({ hasText: '1 场读取失败' }).waitFor()
  assert.equal(peak, 3)
  assert.equal(requests, 32)
  assert.equal(await page.locator('.playback input').getAttribute('max'), '31')
  await lag(970)
  fail = false
  await page.getByRole('button', { name: '重试' }).click()
  await page.locator('.hero .arrival.compact').waitFor()
  await page.locator('.playback input[max="32"]').waitFor()
  await page.locator('.pigments[data-pigment=ready]').waitFor()
  assert.equal(requests, 33, 'only the missing session is retried')
  assert.equal(await page.locator('.field-label strong').first().innerText(), '14')
  await lag(1480)
  await evidence()
  await page.locator('.queue-heading').filter({ hasText: '32 条证据' }).waitFor()
  await lag(1000)
  saved = true
  assert.equal(reportRequests, 1, 'latest report read once alongside native evidence')
  await page.getByRole('button', { name: '按内容汇总' }).click()
  await page.locator('.statement .all-voices').first().waitFor()
  await page.locator('.statement .all-voices').first().click()
  assert((await page.locator('.statement button').count()) >= 3)
  await home()
  await page.locator('.playback input[max="32"]').waitFor()
  await page.getByRole('button', { name: '图形说明' }).hover()
  await page.locator('.none-confirmed').waitFor()
  await page.mouse.move(0, 0)
  assert.equal(requests, 33, 'view switches reuse the dashboard evidence')
  assert.equal(reportRequests, 1)
  await page.evaluate(() => window.dispatchEvent(new Event('yonder-report-saved')))
  await page.locator('.insight').filter({ hasText: '赶早班时' }).waitFor()
  assert.equal(requests, 33, 'report changes must not reload sessions')
  assert.equal(reportRequests, 2)
  assert.equal(await page.locator('.insight').count(), video ? 1 : 3)
  await page.locator('.insight > i[aria-hidden]').first().waitFor()
  assert.equal(await page.locator('.insight b').first().evaluate(el => getComputedStyle(el).webkitLineClamp), '2')
  await page.locator('.insight').first().click()
  assert.equal(await page.locator('.citation').count(), 2)
  await lag(1450)
  if (!video) {
    await page.getByRole('button', { name: '对照整组证据' }).click()
    await page.locator('.evidence-pane h2').filter({ hasText: '时间' }).waitFor()
    await page.locator('.queue-heading').filter({ hasText: '2 条证据' }).waitFor()
    await page.getByRole('button', { name: '逐场查看' }).click()
    assert.equal(await page.locator('.case-branch').count(), 2)
    assert.equal(await page.locator('.case-row').count(), 3)
    await page.getByRole('button', { name: '全部证据', exact: true }).click()
    await page.locator('.queue-heading').filter({ hasText: '32 条证据' }).waitFor()
    await home()
    // Resume a synthetic running report via status polling. No generation request.
    saved = false
    await page.locator('.record-row').first().click()
    await page.locator('dialog .arrival[data-motion="echo"]').waitFor()
    await page.locator('dialog .timeline').waitFor()
    await page.getByRole('button', { name: '关闭', exact: true }).click()
    await page.locator('.side-nav [href="#records"]').click()
    await page.getByRole('button', { name: '生成报告', exact: true }).click()
    const progress = page.locator('.topic-progress')
    const meter = progress.locator('progress')
    await progress.locator('[data-motion="echo"]').waitFor()
    assert.equal(await meter.count(), 0)
    await progress.locator('[data-motion="link"]').waitFor()
    assert.deepEqual(await meter.evaluate((p) => [p.value, p.max]), [3, 7])
    await page.screenshot({ path: root + '/arrival-analysis.png' })
    await progress.locator('[data-motion="compose"]').waitFor()
    assert.equal(await meter.count(), 0)
    await progress.waitFor({ state: 'detached' })
    assert.equal(await page.locator('dialog[open]').count(), 0)
    await page.getByRole('button', { name: '返回访谈记录', exact: true }).click()
    await home()
    await page.locator('.page-home').waitFor()
  } else await page.getByRole('button', { name: '关闭', exact: true }).click()
  await lag(720)
  if (stop) {
    await stop()
    stop = null
  }
  // Switching topics must abort work and discard late results.
  saved = false
  await page.reload()
  await page.locator('.hero .arrival.compact progress').waitFor()
  await page.getByRole('button', { name: '下一个主题' }).click()
  await page.locator('h1').filter({ hasText: archive }).waitFor()
  await sleep(850)
  assert.equal(await page.locator('.finding').count(), 0)
  assert.equal(await page.locator('.hero .arrival').count(), 0)
  assert.deepEqual(issues, [])
  console.log(
    '32 sessions, peak concurrency 3, partial results, timeout, retry, evidence, verified report references, switch + cancellation passed.',
  )
} catch (e) {
  await page.screenshot({ path: root + '/network-debug.png' })
  throw e
} finally {
  if (stop) await stop()
  await b.close()
  await server.close()
}
