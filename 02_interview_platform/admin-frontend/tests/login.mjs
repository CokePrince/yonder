import assert from 'node:assert/strict'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { preview } from 'vite'
import { launch } from './browser.mjs'

const server = await preview({
  mode: 'platform',
  build: { outDir: 'dist/platform' },
  preview: { host: '127.0.0.1', port: 0, open: false },
})
const origin = server.resolvedUrls.local[0]
const browser = await launch()
const issues = []
const capture = (page, name) => page.screenshot({ path: 'test-results/login/' + name + '.png', fullPage: true })
const token = () => sessionStorage.getItem('yonder-platform-token')

async function checkGrowth(software) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  page.setDefaultTimeout(5500)
  page.on('pageerror', e => issues.push(e.message))
  const scans = []
  await page.route('**/*.webp', route => {
    scans.push(new URL(route.request().url()).pathname)
    return software ? route.abort() : route.continue()
  })
  if (software) await page.addInitScript(() => {
    const get = HTMLCanvasElement.prototype.getContext
    HTMLCanvasElement.prototype.getContext = function (kind, ...args) {
      return kind === 'webgl2' ? null : get.call(this, kind, ...args)
    }
  })
  const time = Date.now()
  await page.clock.install({ time })
  await page.clock.pauseAt(time + 5000)
  await page.goto(origin + 'login.html')
  const art = page.locator('.login-art[data-renderer]')
  await art.waitFor()
  assert.equal(scans.length, 1)
  assert.match(scans[0], /\/ink-[^/]+\.webp$/)
  if (software) assert.equal(await art.getAttribute('data-renderer'), 'canvas')
  assert.equal(await art.locator('canvas.login-print').count(), 3)
  await page.clock.fastForward(20) // First animation frame sets the time origin.
  let elapsed = 0
  async function sample(ms) {
    await page.clock.fastForward(ms - elapsed)
    elapsed = ms
    return art.evaluate((root, ms) => ['bloom', 'petal', 'seed'].map(name => {
      const canvas = root.querySelector('canvas.' + name)
      const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
      const prev = canvas.previousInk
      let area = 0, shared = 0, moved = 0
      for (let i = 0; i < pixels.length; i += 4) {
        if (pixels[i + 3] > 80) area++
        // Count only pigment already present in both frames. Revealing more
        // of a still image cannot change the RGB of these opaque pixels.
        if (!prev || pixels[i + 3] < 170 || prev[i + 3] < 170) continue
        shared++
        const delta = Math.abs(pixels[i] - prev[i]) + Math.abs(pixels[i + 1] - prev[i + 1]) + Math.abs(pixels[i + 2] - prev[i + 2])
        if (delta > 8) moved++
      }
      if (ms === 1020) canvas.previousInk = pixels
      return { area, shared, moved }
    }), ms)
  }
  assert.deepEqual((await sample(90)).map(p => !!p.area), [true, false, false])
  assert.deepEqual((await sample(220)).map(p => !!p.area), [true, true, false])
  const start = await sample(520)
  assert(start.every(p => p.area > 0))
  if (!software) await capture(page, 'enter')
  const middle = await sample(1020)
  assert(middle.every((p, i) => p.area > 2 * start[i].area))
  const later = await sample(1350)
  assert(later.every(p => p.shared > 500 && p.moved > p.shared * .02), JSON.stringify(later))
  assert.equal(await art.getAttribute('data-pigment'), null)
  await page.clock.fastForward(500)
  await page.clock.resume()
  await page.locator('.login-art[data-pigment=ready]').waitFor()
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 500))
  const bloom = art.locator('canvas.bloom')
  const box = await bloom.boundingBox()
  // Read the original print, excluding CSS transforms and any extra layers.
  const changed = () => bloom.evaluate(canvas => {
    const ink = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
    const dry = canvas.dryInk ??= ink
    let dye = 0, edge = 0
    for (let i = 0; i < ink.length; i += 4) {
      if ((ink[i + 3] > 120) !== (dry[i + 3] > 120)) edge++
      if (ink[i + 3] > 120 && dry[i + 3] > 120 && Math.abs(ink[i + 1] - dry[i + 1]) > 10) dye++
    }
    return { dye, edge, size: ink.length }
  })
  const dry = await changed()
  await page.mouse.move(box.x + box.width * .55, box.y + box.height * .48)
  await page.clock.fastForward(230)
  const pass = await changed()
  assert(pass.dye > 0 && pass.size === dry.size)
  await page.mouse.down()
  await page.mouse.up()
  await page.clock.fastForward(435)
  const click = await changed()
  assert(click.dye > pass.dye && click.edge > pass.edge && click.size === dry.size)
  await page.clock.fastForward(1800)
  assert.deepEqual(await changed(), dry)
  if (software) await capture(page, 'fallback')
  console.log(await art.getAttribute('data-renderer'), 'changed RGB in shared ink', later.map(p => (100 * p.moved / p.shared).toFixed(1) + '%'))
  await page.close()
}
try {
  await checkGrowth(false)
  await checkGrowth(true)
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  page.setDefaultTimeout(5500)
  page.on('pageerror', e => issues.push(e.message))
  const user = page.getByLabel('账号', { exact: true })
  const password = page.getByLabel('密码', { exact: true })
  const button = name => page.getByRole('button', { name, exact: true })
  let attempts = 0
  let fail = true
  const gate = Promise.withResolvers()
  await page.route('**/api/**', async route => {
    const request = route.request()
    const path = new URL(request.url()).pathname
    if (path === '/api/admin/login') {
      attempts++
      assert.equal(request.method(), 'POST')
      assert.deepEqual(request.postDataJSON(), { username: 'tester', password: attempts === 1 ? 'wrong' : ' valid ' })
      if (attempts === 1) return route.fulfill({ status: 400, json: { detail: '用户名或密码错误' } })
      await gate.promise
      return route.fulfill({ json: { token: 'login-test' } })
    }
    assert.equal(request.headers().authorization, 'Bearer login-test')
    if (path === '/api/admin/me') {
      if (fail) return route.fulfill({ status: 503, json: { detail: '服务暂时不可用' } })
      return route.fulfill({ json: { id: 'a', username: 'tester', display_name: '测试', role: 'admin' } })
    }
    return route.fulfill({ json: { items: [], sessions: [], unread_count: 0 } })
  })
  await page.goto(origin + 'login.html')
  await user.waitFor()
  await page.evaluate(() => document.fonts.ready)
  await page.locator('.login-art[data-pigment=ready]').waitFor()
  await capture(page, 'desktop')
  await button('登录').click()
  assert.equal(await page.getByRole('alert').count(), 2)
  assert(await user.evaluate(el => document.activeElement === el))
  await page.waitForFunction(() => getComputedStyle(document.querySelector('.login-print.petal')).rotate === '10deg')
  await user.fill(' tester ')
  await password.fill('wrong')
  await page.waitForFunction(() => getComputedStyle(document.querySelector('.login-print.bloom')).rotate === '-10deg')
  await capture(page, 'password')
  await button('显示密码').click()
  assert.equal(await password.getAttribute('type'), 'text')
  await button('隐藏密码').click()
  assert.equal(await password.getAttribute('type'), 'password')
  await password.press('Enter')
  await page.getByText('用户名或密码错误').waitFor()
  assert.equal(await page.evaluate(token), null)
  await password.fill(' valid ')
  assert.equal(await page.getByRole('alert').count(), 0)
  await password.press('Enter')
  const submitting = page.locator('.login-submit button[aria-busy="true"]')
  await submitting.waitFor()
  assert.equal(await submitting.innerText(), '登录')
  assert.equal(await page.locator('.login-submit [role=status]').innerText(), '正在登录')
  assert(await submitting.isDisabled())
  assert.equal(await submitting.locator('.spin').count(), 1)
  assert.equal(await page.locator('.login-submit .arrival').count(), 0)
  await page.locator('form').evaluate(form => form.requestSubmit())
  await page.waitForTimeout(720)
  await capture(page, 'busy')
  gate.resolve()
  await button('重新连接').waitFor()
  assert.equal(await page.evaluate(token), 'login-test')
  fail = false
  await button('重新连接').click()
  await page.locator('.side-nav').waitFor()
  assert.equal(attempts, 2)
  fail = true
  await page.goto(origin)
  await button('切换账号').click()
  await user.waitFor()
  assert.equal(await page.evaluate(token), null)
  await page.getByRole('link', { name: '注册账号' }).click()
  await page.getByRole('link', { name: '返回登录' }).click()
  await user.waitFor()

  const phone = await browser.newPage({ isMobile: true, hasTouch: true, reducedMotion: 'reduce', offline: true })
  phone.setDefaultTimeout(5500)
  phone.on('pageerror', e => issues.push(e.message))
  phone.on('request', request => {
    if (/^https?:/.test(request.url())) issues.push(request.url())
  })
  await phone.goto(pathToFileURL(resolve('dist/login.html')).href)
  await phone.locator('form').waitFor()
  await phone.locator('.login-art[data-pigment=ready]').waitFor()
  assert.equal(await phone.evaluate(() => document.getAnimations().length), 0)
  for (const [width, height] of [[390, 844], [375, 667], [320, 568]]) {
    await phone.setViewportSize({ width, height })
    await capture(phone, width)
    const sizes = await phone.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight])
    assert.deepEqual(sizes, [width, height])
    const submit = await phone.locator('.login-submit').boundingBox()
    assert(submit.height >= 48 && submit.y + submit.height <= height - 16)
  }
  await phone.getByRole('button', { name: '忘记密码？' }).tap()
  const dialog = phone.getByRole('dialog')
  const email = dialog.getByLabel('工作邮箱')
  const code = dialog.getByLabel('输入验证码')
  const send = dialog.getByRole('button', { name: '获取验证码' })
  await email.fill('lan@example.com')
  await send.tap()
  const digits = (await dialog.getByRole('status').innerText()).match(/\d{6}/)[0]
  await capture(phone, 'recovery')
  await code.fill('000000')
  await dialog.getByText(/验证码有误/).waitFor()
  await code.fill(digits)
  const newPassword = dialog.getByLabel('设置新密码', { exact: true })
  await newPassword.fill('short')
  await dialog.getByRole('button', { name: '重设密码' }).tap()
  await dialog.getByRole('alert').filter({ hasText: /密码至少 8 位/ }).waitFor()
  await email.fill('other@example.com')
  assert.equal(await newPassword.count(), 0)
  await code.fill(digits)
  await dialog.getByText('请先获取验证码').waitFor()
  await send.tap()
  await code.fill((await dialog.getByRole('status').innerText()).match(/\d{6}/)[0])
  await newPassword.fill('ExampleOnly2026')
  await capture(phone, 'new-password')
  await dialog.getByRole('button', { name: '重设密码' }).tap()
  await dialog.getByText(/未修改账号密码/).waitFor()
  await dialog.getByRole('button', { name: '返回登录' }).tap()
  await phone.getByRole('button', { name: '忘记密码？' }).tap()
  assert.equal(await email.inputValue(), '')
  await phone.keyboard.press('Escape')
  await phone.getByRole('link', { name: '注册账号' }).tap()
  await phone.getByRole('link', { name: '返回登录' }).tap()
  await phone.getByLabel('账号', { exact: true }).fill('preview')
  await phone.getByLabel('密码', { exact: true }).fill('offline')
  await phone.getByRole('button', { name: '登录', exact: true }).tap()
  await phone.waitForURL('**/Yonder.html')
  await phone.locator('.brand').first().waitFor({ state: 'attached' })
  assert.equal(await phone.evaluate(token), null)
  assert.deepEqual(issues, [])
  console.log('Login passed: validation, credentials, retry, switching, registration, offline preview and reduced motion.')
} finally {
  await browser.close()
  await server.close()
}
