// Run a separate 02 FastAPI instance. No .env, real provider, existing database or participant.
import { spawn } from 'node:child_process'
import { mkdtemp } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { createServer } from 'vite'
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { launch, inspect } from './browser.mjs'

if (!process.env.PLATFORM_02) throw Error('Set PLATFORM_02 to the 02_interview_platform checkout')
const path = resolve(process.env.PLATFORM_02)
const python = join(path, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
const folder = await mkdtemp(join(tmpdir(), 'yonder-studio-'))
const password = crypto.randomUUID()
const bootstrap = `
import os, sys, socket, dotenv, uvicorn
dotenv.load_dotenv = lambda *a, **kw: False
sys.path.insert(0,sys.argv[1])
from backend.app.main import app
sock=socket.socket()
sock.bind(('127.0.0.1',0))
print(sock.getsockname()[1],flush=True)
uvicorn.Server(uvicorn.Config(app,log_level='warning')).run(sockets=[sock])
`
const env = {
  ...process.env,
  DATA_DIR: folder,
  DATABASE_URL: 'sqlite+aiosqlite:///' + join(folder, 'demo.db').replaceAll('\\', '/'),
  LLM_PROVIDER: 'mock',
  INTERVIEW_POLICY: 'legacy',
  LLM_API_KEY: '',
  DEEPSEEK_API_KEY: '',
  DASHSCOPE_API_KEY: '',
  SESSION_SECRET: crypto.randomUUID(),
  RESEARCHER_TOKEN: crypto.randomUUID(),
  ADMIN_JWT_SECRET: crypto.randomUUID(),
  SUPER_ADMIN_PASSWORD: password,
}
const api = spawn(python, ['-B', '-c', bootstrap, path], {
  env,
  cwd: folder,
  stdio: ['ignore', 'pipe', 'inherit'],
  windowsHide: true,
})
let server, browser
const issues = []
try {
  const [data] = await Promise.race([
    once(api.stdout, 'data'),
    once(api, 'exit').then(() => {
      throw Error('02 failed to start')
    }),
  ])
  const port = Number(data.toString().trim())
  assert(port > 0)
  const origin = 'http://127.0.0.1:' + port
  api.stdout.resume()
  for (let i = 0; i < 80; i++) {
    try {
      if ((await fetch(origin + '/openapi.json')).ok) break
    } catch {}
    await new Promise((r) => setTimeout(r, 200))
  }
  server = await createServer({
    mode: 'platform',
    server: { host: '127.0.0.1', port: 0, strictPort: false, open: false, proxy: { '/api': origin } },
    logLevel: 'warn',
  })
  await server.listen()
  browser = await launch()
  const page = await browser.newPage()
  // A brand-new topic has no saved report. The 02 API represents this empty state with 404.
  const latest = (url) => url.startsWith(server.resolvedUrls.local[0] + 'api/admin/topic-analysis/latest?')
  const collection = server.resolvedUrls.local[0] + 'api/admin/topic-analysis/reports'
  const { click, show, fit } = inspect(page, issues, (url) => latest(url) || url === collection)
  await page.goto(server.resolvedUrls.local[0])
  await page.getByLabel('账号', { exact: true }).fill('admin')
  await page.getByLabel('密码', { exact: true }).fill(password)
  await click('登录')
  // Remove the two default topics seeded in the isolated database.
  for (let i = 0; i < 2; i++) {
    await click('主题设置')
    await click('删除主题')
    await click('确认删除')
    await page.locator('dialog[open]').waitFor({ state: 'hidden' })
  }
  await page.locator('.hero h1', { hasText: '工作台' }).waitFor()
  await page.reload()
  await show('还没有访谈记录')
  assert.deepEqual(await page.locator('.hero .metrics strong').allTextContents(), ['0', '0', '0'])
  assert.equal(await page.locator('.hero .active-note').count(), 0)
  await page.locator('.side-nav [href="#topics"]').click()
  await show('新建主题后即可邀请受访者')
  await page.locator('.side-nav [href="#home"]').click()
  await page.locator('.hero').waitFor()
  await click('新建主题')
  const title = '独立接口验证'
  await page.getByLabel('主题名称').fill(title)
  await click('创建主题')
  await page
    .locator('h1')
    .getByText(title)
    .or(page.locator('h1', { hasText: title }))
    .first()
    .waitFor()
  await click('邀请受访者')
  await page.getByLabel(/生成编号数量/).fill('2')
  await click('生成邀请链接')
  await show('已生成 2 个邀请链接')
  const id = (await page.locator('.code-list button').first().innerText()).trim()
  assert.match(id, /^\d{8}$/)
  const check = await page.request.get(origin + '/api/participants/verify/' + id)
  assert.equal((await check.json()).default_topic, title)
  await click('完成')
  const session = await page.request.post(origin + '/api/sessions', {
    data: { participant_id: id, topic: title, idempotency_key: crypto.randomUUID() },
  })
  assert.equal(session.status(), 200)
  const { session_id, token } = await session.json()
  const consent = await page.request.post(origin + '/api/sessions/' + session_id + '/consent', {
    headers: { Authorization: 'Bearer ' + token },
    data: { accepted: true, third_party_model: true, idempotency_key: crypto.randomUUID() },
  })
  assert.equal(consent.status(), 200)
  const postAsParticipant = (path, body) =>
    page.request.post(origin + '/api/sessions/' + session_id + path, {
      headers: { Authorization: 'Bearer ' + token },
      data: { ...body, idempotency_key: crypto.randomUUID() },
    })
  const text = '测试原话，我在换乘地铁时总是找不到出口。'
  const message = await postAsParticipant('/messages', { text })
  assert.equal(message.status(), 200)
  const claim = (await message.json()).claims[0]
  assert.equal(claim.claim_status, 'proposed')
  const review = await postAsParticipant('/claims/' + claim.claim_id + '/review', { status: 'uncertain' })
  assert.equal(review.status(), 200)
  await page.reload()
  await page.locator('.latest .record-row').first().click()
  await click('原始记录')
  await page.locator('pre').filter({ hasText: session_id }).waitFor()
  await fit()
  await click('关闭')
  const writes = []
  const monitor = (r) => {
    if (r.url().includes('/api/') && r.method() !== 'GET') writes.push(r.url())
  }
  page.on('request', monitor)
  await page.locator('.side-nav [href="#evidence"]').click()
  await show('1 条证据')
  await show('模糊')
  await page.locator('.utterance').click()
  await page.locator('.timeline .notice').filter({ hasText: text }).waitFor()
  await click('关闭')
  await click('记下追问')
  await page.locator('dialog textarea').fill('上一次是在什么时间换乘的？')
  await click('保存草稿')
  await page.reload()
  await show('上一次是在什么时间换乘的？')
  await show('模糊')
  assert.equal(await page.getByRole('button', { name: '生成报告' }).count(), 0)
  assert.equal(await page.locator('.page-evidence h1 [aria-label="刷新证据"]').count(), 1)
  await page.locator('.side-nav [href="#home"]').click()
  await click('查看报告')
  await click('前往访谈记录')
  const empty = page.waitForResponse((r) => latest(r.url()))
  await click('生成报告')
  assert.equal((await empty).status(), 404)
  assert.equal(await page.locator('.topic-error').count(), 0)
  await show('全部可分析记录（1 场）')
  assert.equal(await page.locator('dialog[open]').count(), 0)
  assert(await page.locator('.page-document').getByRole('button', { name: '生成报告' }).isEnabled())
  assert.deepEqual(writes, [])
  // Use a synthetic report and never call a model in this test.
  const generation = '**/api/admin/topic-analysis?inline_assets=false'
  const reportPath = '/api/admin/topic-analysis/reports/sample'
  const files = { md: '# 样本', pdf: '%PDF-1.7', docx: 'PK-document' }
  const secureAssets = []
  await page.route(collection + '/sample/assets/*', (route) => {
    const key = route.request().url().split('/').pop()
    secureAssets.push([key, !!route.request().headers().authorization])
    return key === 'figure-0'
      ? route.fulfill({ path: resolve('public/mark.svg'), contentType: 'image/svg+xml' })
      : route.fulfill({ body: files[key], contentType: 'application/octet-stream' })
  })
  let payload
  const saved = {
    report_id: 'sample',
    created_at: new Date().toISOString(),
    title: '测试报告',
    subtitle: title,
    expires_at: new Date(Date.now() + 60000).toISOString(),
    description: ['报告内容仅通过授权接口读取'],
    executive_summary: '此处展示执行摘要',
    sections: [{ title: '出行体验', findings: [{ text: '换乘需要找出口', sources: ['R1-E4', 'R1-E5'] }] }],
    recommendations: [{ priority: 'P0', title: '优化出口提示', action: '核对路线', sources: ['R1-E4'] }],
    tables: [
      { title: '场景对照', headers: ['路线', '方式'], rows: [['去程', '地铁']], section_index: 0 },
      { title: '补充资料', headers: ['路线'], rows: [['返程']], section_index: 5 },
    ],
    structured_data: [
      { type: 'bar_chart', data: { total: 1, values: [{ key: 'C09', label: 'C09 观点对比', count: 1 }] } },
    ],
    figures: [
      {
        section_index: 0,
        caption: '机型参考图',
        alt: '示例',
        source: 'R1-E4',
        asset_url: reportPath + '/assets/figure-0',
      },
    ],
    limitations: [],
    sample: [{ session_id, label: '访谈一', through_sequence: 4 }],
    references: {
      'R1-E4': { session_id, event_id: 'submitted', sequence_no: 4, kind: 'C09' },
      'R1-E5': { session_id, event_id: 'newer', sequence_no: 5, kind: 'C09' },
    },
    downloads: Object.fromEntries(Object.keys(files).map((key) => [key, reportPath + '/assets/' + key])),
  }
  await page.route(generation, (route) => {
    payload = route.request().postDataJSON()
    return route.fulfill({ json: saved })
  })
  await click('生成报告')
  await page.locator('dialog').getByText(/终身剩余/).waitFor()
  await click('取消')
  assert.deepEqual(writes, [])
  await click('生成报告')
  await click('确认生成')
  await show('测试报告')
  assert.deepEqual(payload, { topic: title, session_ids: null })
  assert.equal(writes.length, 1)
  assert(writes.pop().endsWith('/api/admin/topic-analysis?inline_assets=false'))
  await page.unroute(generation)
  await click('返回访谈记录')
  // Old 02 has no collection endpoint. Recover the known ID and recheck on open.
  await page.route(collection, (route) => route.fulfill({ status: 404, json: {} }))
  await page.route(collection + '/sample', (route) => route.fulfill({ json: saved }))
  await page.locator('.side-nav [href="#reports"]').click()
  await page.locator('.report-volume').click()
  await show('关联记录 · 1 场')
  await page.locator('.report-people button').click()
  await page.locator('.report-side .timeline').waitFor()
  assert.equal(await page.locator('dialog[open]').count(), 0)
  await click('← 返回访谈报告')
  await show(saved.description[0])
  await show('此处展示执行摘要')
  await page.locator('.report-actions strong').filter({ hasText: '优化出口提示' }).waitFor()
  await page.locator('.report-section table caption').getByText('场景对照').waitFor()
  await page.locator('.report-content > .report-figures').getByText('补充资料').waitFor()
  await page.locator('.report-section .report-enlarge img').evaluate((img) => img.decode())
  await page.locator('.report-enlarge').click()
  await click('关闭大图')
  assert.equal(await page.locator('.topic-citation').filter({ hasText: 'R1-E5' }).count(), 0)
  const logUrl = '**/api/research/sessions/' + session_id + '/record'
  const actions = [
    { component_id: 'C09', data: { left: '甲', right: '乙' } },
    { component_id: 'C07m', data: { confirmed: false } },
    { component_id: 'C08', data: { items: ['A', 'B'] } },
    { component_id: 'C09', data: { left: '地铁', right: '骑行', selected_side: 'right' } },
  ]
  await page.route(logUrl, (route) =>
    route.fulfill({
      json: {
        dialogue: [],
        api_traces: [],
        events: actions.map((item, i) => ({
          event_id: i === 3 ? 'submitted' : String(i),
          actor: 'participant',
          occurred_at: saved.created_at,
          sequence_no: i + 1,
          event_type: 'component.action',
          payload: { ...item, status: 'submitted' },
        })),
      },
    }),
  )
  await page.locator('figure .topic-citation').click()
  await page.locator('.timeline .notice [data-picked="true"]').getByText('骑行').waitFor()
  await show('未选择偏好')
  await show('机型不在选项中或不确定')
  assert.deepEqual(await page.locator('.record-component li').allTextContents(), ['A', 'B'])
  await click('← 返回访谈报告')
  await page.unroute(logUrl)
  for (const [label, key] of [
    ['PDF', 'pdf'],
    ['Word', 'docx'],
    ['Markdown', 'md'],
  ]) {
    const ready = page.waitForEvent('download')
    await click(label)
    const file = await ready
    assert.equal(file.suggestedFilename(), '测试报告.' + key)
    assert.equal(await file.failure(), null)
  }
  assert.deepEqual(new Set(secureAssets.map(([k]) => k)), new Set(['figure-0', ...Object.keys(files)]))
  assert(secureAssets.every(([, ok]) => ok))
  await click('返回书架')
  assert(!(await page.evaluate(() => JSON.stringify(localStorage))).includes(saved.description[0]))
  // Future list response includes two versions and one expired report.
  const summary = {
    report_id: saved.report_id,
    title: saved.title,
    created_at: saved.created_at,
    expires_at: saved.expires_at,
    session_ids: [session_id],
  }
  await page.route(collection, (route) =>
    route.fulfill({
      json: {
        items: [
          summary,
          { ...summary, report_id: 'older', title: '历史报告' },
          { ...summary, report_id: 'expired', expires_at: '2000-01-01T00:00:00Z' },
          { ...summary, report_id: 'unavailable', session_ids: ['missing'] },
        ],
      },
    }),
  )
  await page.reload()
  await show('历史报告')
  assert.equal(await page.locator('.report-volume').count(), 2)
  await page.locator('.side-nav [href="#evidence"]').click()
  await show('1 条证据')
  const reread = await page.evaluate(async (sid) => {
    const r = await fetch('/api/research/sessions/' + sid, {
      headers: { Authorization: 'Bearer ' + sessionStorage.getItem('yonder-platform-token') },
    })
    return (await r.json()).claims.map((c) => c.claim_status)
  }, session_id)
  assert.deepEqual(reread, ['uncertain'])
  assert(!(await page.evaluate(() => JSON.stringify(localStorage))).includes(text))
  const changed = await postAsParticipant('/claims/' + claim.claim_id + '/review', { status: 'confirmed' })
  assert.equal(changed.status(), 200)
  await click('刷新证据')
  await show('确定')
  assert.equal(await page.getByRole('button', { name: '手动闭合' }).count(), 0)
  const revised = '更正一下，是在第一次经过的换乘站找不到电梯。'
  const correction = await postAsParticipant('/messages', {
    text: revised,
    correction_of: claim.evidence_event_ids[0],
  })
  assert.equal(correction.status(), 200)
  await click('刷新证据')
  await page.locator('.utterance').filter({ hasText: revised }).waitFor()
  assert.equal(await page.locator('.utterance').count(), 1)
  assert(!(await page.locator('.page-evidence').innerText()).includes(text))

  // Mock only the optional 05 summaries and a second, slow respondent for this grouping check.
  const listURL = '**/api/research/sessions?summary=true'
  const slow = 'delayed-sample'
  await page.route(listURL, async (route) => {
    const response = await route.fetch()
    const json = await response.json()
    const row = json.sessions[0]
    json.sessions.push({ ...row, session_id: slow, study: { ...row.study, participant_id: '00700000' } })
    await route.fulfill({ response, json })
  })
  let release
  const gate = new Promise((resolve) => {
    release = resolve
  })
  const snapshots = '**/api/research/sessions/*'
  const grouped = async (route) => {
    const key = route.request().url().split('/').pop()
    if (key !== session_id && key !== slow) return route.fallback()
    const response = await route.fetch({ url: origin + '/api/research/sessions/' + session_id })
    const json = await response.json()
    const fresh = json.claims.find((c) => c.text === revised)
    const ref = fresh.evidence_event_ids[0]
    json.topic_summaries = [{ topic: '换乘指引', summary: '谈及站内换乘标识。', source_event_ids: [ref] }]
    // Quarantined statements must never surface in summaries or excerpts.
    json.claims.push({ ...fresh, claim_id: 'isolated', text: '隔离的内容', quarantined: true })
    json.events.push({
      ...json.events.find((e) => e.event_id === ref),
      event_id: 'private-source',
      sequence_no: json.events.at(-1).sequence_no + 1,
      event_type: 'participant.utterance.final',
      payload: { text: '隔离的原话' },
    })
    json.claims.push({
      ...fresh,
      claim_id: 'private',
      evidence_event_ids: ['private-source'],
      text: '隔离的判断',
      quarantined: true,
    })
    if (key === slow) {
      json.session_id = slow
      const other = '站内的出口标识很清楚。'
      fresh.text = other
      json.events.find((e) => e.event_id === ref).payload.text = other
      await gate
    }
    await route.fulfill({ response, json })
  }
  await page.route(snapshots, grouped)
  await page.reload()
  try {
    await show('读取中 1 / 2')
    await page.locator('.utterance').filter({ hasText: revised }).waitFor()
    assert.equal(await page.getByRole('button', { name: '生成报告' }).count(), 0)
  } finally {
    release()
  }
  await show('2 条证据')
  await show('1 组证据')
  await page.locator('.evidence-pane h2').filter({ hasText: '换乘负担' }).waitFor()
  assert.equal(await page.locator('.session-summary').count(), 0)
  assert.equal(await page.locator('.question-note').count(), 1)
  assert(!(await page.locator('.page-evidence').innerText()).includes('隔离的内容'))
  await click('带上前后文')
  await click('按内容汇总')
  await page.locator('.statement').first().waitFor()
  await click('逐场查看')
  await page.locator('.utterance').filter({ hasText: revised }).first().waitFor()
  assert(!(await page.locator('.page-evidence').innerText()).includes('隔离的原话'))
  await page.unroute(snapshots, grouped)
  await page.unroute(listURL)
  await page.reload()
  await show('1 条证据')
  page.off('request', monitor)
  assert.deepEqual(writes, [])
  await page.locator('.side-nav [href="#people"]').click()
  await page.locator('.person-actions .quiet').filter({ hasText: '编辑' }).first().click()
  await page.getByLabel(/姓名（选填/).fill('临时样本')
  await click('保存')
  await page.locator('.roster').getByText('临时样本').waitFor()
  await page.reload()
  await page.locator('.roster').getByText('临时样本').waitFor()
  assert(!(await page.evaluate(() => JSON.stringify(localStorage))).includes('临时样本'))
  await page.locator('.side-nav [href="#market"]').click()
  await click('推荐：自由归类')
  assert.equal(await page.locator('.slots > *').count(), 15)
  await click('挂载观点对比')
  await page.locator('.slots button').waitFor()
  await page.reload()
  await page.locator('.slots button').click()
  await page.locator('.slots button').waitFor({ state: 'detached' })
  await page.locator('.profile').click()
  await page.locator('.setting-row').first().click()
  await page.getByLabel('机构', { exact: true }).fill('临时研究组')
  await page.frameLocator('.identity-preview iframe').getByText(/临时研究组/).first().waitFor()
  await click('保存设置')
  await show('临时研究组')
  // Simulate a restricted record in the list while keeping the server's generated session intact.
  await page.route('**/api/research/sessions?summary=true', async (route) => {
    const response = await route.fetch()
    const json = await response.json()
    json.sessions[0].access_restricted = true
    await route.fulfill({ response, json })
  })
  await page.setViewportSize({ width: 390, height: 844 })
  const recordURL = server.resolvedUrls.local[0] + '#records/' + session_id
  await page.reload()
  await page.locator('.page-settings').waitFor()
  await page.goto(recordURL)
  await show('访问受限，当前账号无法查看这场访谈的详情')
  assert(await page.locator('.record-row').first().isDisabled())
  assert(await page.locator('.record-select input').first().isEnabled())
  await fit()
  const read = []
  page.on('request', (r) => {
    if (r.url().endsWith('/api/research/sessions/' + session_id)) read.push(r.url())
  })
  await page.goto(server.resolvedUrls.local[0] + '#evidence')
  await show('当前范围暂无可查看的证据')
  assert.deepEqual(read, [])
  assert.equal(await page.locator('.utterance,.question-note').count(), 0)
  await page.goto(server.resolvedUrls.local[0] + '#reports')
  await show('还没有访谈报告，选择访谈记录即可生成。')
  assert.equal(await page.locator('.report-volume').count(), 0)
  await fit()
  assert.deepEqual(issues, [])
  console.log(
    '02 isolated FastAPI + Chromium passed: login, topic, two invitations, synthetic consent, record, read-only evidence, participant correction, draft, 05 fixture, progressive results, restricted access, report eligibility, participant and profile.',
  )
} finally {
  api.kill()
  await browser?.close()
  await server?.close()
}
