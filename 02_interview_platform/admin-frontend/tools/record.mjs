// Continuous, real-time Chrome recordings of the local demo. No sample data
// is injected here. The only overlay is a pointer to show the actual input.
import { mkdir } from 'node:fs/promises'
import { record } from './capture.mjs'
import assert from 'node:assert/strict'
import { preview } from 'vite'
import { launch } from '../tests/browser.mjs'

const root = 'test-results/showcase'
await mkdir(root, { recursive: true })
const server = await preview({ preview: { host: '127.0.0.1', port: 0, open: false } })
const url = 'http://127.0.0.1:' + server.httpServer.address().port
async function tour(browser, phone) {
  const width = phone ? 390 : 1440,
    height = phone ? 844 : 900,
    scale = phone ? 2 : 1
  const page = await browser.newPage({
    viewport: { width, height },
    deviceScaleFactor: scale,
    hasTouch: phone,
    isMobile: phone,
    locale: 'zh-CN',
  })
  const c = await page.context().newCDPSession(page)
  const loc = (s) => page.locator(s).first()
  const btn = (name) => page.getByRole('button', { name, exact: true }).first()
  const wait = (t) => page.waitForTimeout(t)
  const box = async (node) => {
    await node.waitFor({ timeout: 6000 })
    return node.boundingBox()
  }
  await page.goto(url)
  await loc('.pigments[data-pigment="ready"]').waitFor({ timeout: 9000 })
  await page.evaluate(async (mobile) => {
    await document.fonts.ready
    const dots = [0, 1].map(() => {
      const dot = document.createElement('i')
      dot.style.cssText =
        'pointer-events:none;position:fixed;left:0;top:0;width:16px;height:16px;border:2px solid white;border-radius:50%;background:#161a34cc;box-shadow:0 1px 6px #161a3455;transition:opacity .18s,scale .14s;opacity:0;z-index:100000'
      document.body.append(dot)
      return dot
    })
    function update(e) {
      const dot = dots[e.isPrimary ? 0 : 1]
      const layer = document.querySelector('dialog[open]') || document.body
      if (dot.parentElement !== layer) layer.append(dot)
      const raised = e.type === 'pointerup' || e.type === 'pointercancel'
      dot.style.translate = e.clientX - 8 + 'px ' + (e.clientY - 8) + 'px'
      dot.style.opacity = mobile && raised ? '0' : '1'
      dot.style.scale = e.buttons ? (mobile ? '1.95' : '1.45') : '1'
      dot.style.background = e.buttons ? '#514cdaa0' : '#161a34cc'
    }
    for (const t of ['pointermove', 'pointerdown', 'pointerup', 'pointercancel'])
      addEventListener(t, update, true)
  }, phone)
  const file = root + '/' + (phone ? 'evidence-phone' : 'evidence-desktop') + '.mp4'
  let pos = [width * 0.86, height * 0.16]
  const touch = (type, points) =>
    c.send('Input.dispatchTouchEvent', {
      type,
      touchPoints: points.map(([x, y], i) => ({ x, y, id: i + 1, radiusX: 6, radiusY: 6 })),
    })
  const glide = async (x, y, ms = 390) => {
    const [a, b] = pos
    const t = performance.now()
    let u = 0
    while (u < 1) {
      u = Math.min(1, (performance.now() - t) / ms)
      const v = u * u * (3 - 2 * u)
      pos = [a + (x - a) * v, b + (y - b) * v]
      if (phone) await touch('touchMove', [pos])
      else await page.mouse.move(...pos)
      if (u < 1) await wait(14)
    }
  }
  const down = async (x, y) => {
    if (phone) {
      pos = [x, y]
      await touch('touchStart', [pos])
    } else {
      await glide(x, y)
      await wait(100)
      await page.mouse.down()
    }
    await wait(90)
  }
  const up = async () => {
    if (phone) await touch('touchEnd', [])
    else await page.mouse.up()
  }
  async function hit(target, linger = 640) {
    const node = typeof target === 'string' ? btn(target) : target
    let r = await box(node)
    if (r.y < 0 || r.y + r.height > height - (phone ? 67 : 0)) {
      await node.evaluate((el) => el.scrollIntoView({ behavior: 'smooth', block: 'center' }))
      await wait(820)
      r = await box(node)
    }
    const x = r.x + r.width * 0.5,
      y = r.y + r.height * 0.5
    assert(
      await node.evaluate((el, [x, y]) => el.contains(document.elementFromPoint(x, y)), [x, y]),
      'Obscured control ' + String(target),
    )
    await down(x, y)
    await up()
    await wait(linger)
  }
  const nav = (section) => hit(loc((phone ? '.bottom' : '.side-nav') + ' [href="#' + section + '"]'), 1100)
  const zoom = async () => {
    const r = await box(loc('.map-view'))
    const pair = (d) => [1, -1].map((i) => [r.x + r.width * (0.5 + i * d), r.y + r.height * 0.5])
    await touch('touchStart', pair(0.103))
    for (let i = 1; i <= 27; i++) {
      await touch('touchMove', pair(0.103 + i * 0.003))
      await wait(23)
    }
    await up()
    await wait(900)
    assert.equal(await loc('.map-view').getAttribute('data-zoomed'), 'true')
  }
  await wait(850)
  const stop = await record(c, file, width * scale, height * scale)
  try {
    await wait(1480)
    await hit('图形说明', 1500)
    await hit('按时间回看', 2400)
    await hit('暂停回看', 700)
    const track = await box(loc('.playback input'))
    const yy = track.y + track.height / 2
    await down(track.x + track.width * 0.35, yy)
    await glide(track.x + track.width * 0.88, yy, 1800)
    await up()
    await wait(850)
    await hit('回到全部访谈', 1070)
    await hit('查看时间把握的来源', 1660)
    await hit(page.locator('.facets button').filter({ hasText: '预留时间' }), 1100)
    await hit('全部来源', 940)
    await hit('对照整组证据', 1470)
    await loc('.evidence-pane h2').waitFor({ timeout: 4000 })
    await hit(loc('.summary-row'), 940)
    await hit(page.locator('.summary-row').nth(1), 1390)
    await hit(loc('.statement button'), 1690)
    if (!phone) {
      await hit(loc('.case-focus[data-selected] .utterance'), 1700)
      await loc('.timeline .notice').waitFor({ timeout: 5500 })
      await hit('关闭')
      await nav('market')
      for (const sample of ['pair', 'sequence', 'cluster']) {
        const rect = await box(loc('.sample .' + sample))
        await glide(rect.x + rect.width / 2, rect.y + rect.height / 2, 500)
        await wait(700)
      }
      await hit('预览顺序排列', 1260)
      await hit('下移通勤时间', 1200)
      await hit('确认回答', 1450)
      await hit('关闭')
      await hit('向前移动自由归类', 1240)
      await hit(loc('.profile'), 1100)
      await hit(page.locator('.setting-row').filter({ hasText: '更新地图' }), 1300)
      await hit('定位自定义组件模板', 940)
      await hit('放大地图', 1030)
      await hit('下一项功能', 1050)
      await hit('支持该功能', 1100)
    } else {
      await hit(loc('.case-focus[data-selected] .utterance'), 1680)
      await hit('关闭')
      await hit('更多')
      await hit(loc('.more-nav [href="#settings"]'), 1020)
      await hit(page.locator('.setting-row').filter({ hasText: '更新地图' }), 1400)
      await zoom()
      await hit('下一项功能', 1390)
    }
    await hit('查看全图', 1720)
  } catch (err) {
    await page.screenshot({ path: root + '/debug.png' })
    throw err
  } finally {
    await stop()
    await page.close()
  }
}

try {
  for (const phone of [false, true]) {
    if (process.argv.includes(phone ? '--desktop' : '--phone')) continue
    const browser = await launch(phone ? ['--force-device-scale-factor=2'] : [])
    try {
      await tour(browser, phone)
    } finally {
      await browser.close()
    }
  }
} finally {
  await new Promise((done) => server.httpServer.close(done))
}
