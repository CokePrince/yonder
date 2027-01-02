import { preview } from 'vite'
import assert from 'node:assert/strict'
import { launch } from './browser.mjs'
const server = await preview({
  mode: 'platform',
  preview: { host: '127.0.0.1', port: 5297, strictPort: true },
})
const root = 'http://127.0.0.1:5297/'
const browser = await launch()
try {
  const p = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: 'reduce' })
  p.setDefaultTimeout(15000)
  const errors = []
  p.on('pageerror', (e) => console.log('page error', e.message.slice(0, 80)))
  p.on('pageerror', (e) => errors.push(e.message.slice(0, 100)))
  p.on('response', (r) => {
    if (r.status() === 404 && new URL(r.url()).pathname === '/api/admin/topic-analysis/latest') return
    if (r.status() >= 400)
      errors.push([r.status(), new URL(r.url()).pathname.split('/').slice(0, 4).join('/')])
  })
  const check = async (id) => {
    await p.waitForTimeout(390)
    const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)
    console.log(id, 'overflow', over)
    if (over > 1) errors.push('overflow ' + id)
    const retired = /填入示例|本地演示|体验注册流程|通知与交接|更新地图|管理员账号管理|对比三种问法/
    assert.ok(!retired.test(await p.locator('body').innerText()), '过期文案出现在 ' + id)
    if (process.env.VISUAL && ['register', 'market', 'preview', 'roadmap', 'mobilemarket'].includes(id))
      await p.screenshot({
        path: 'test-results/' + id + '.png',
        mask: [p.locator('.account,.breadcrumb,.mobile-account')],
      })
  }
  const click = async (name) => p.getByRole('button', { name, exact: true }).first().click()
  const close = async () => {
    await p.keyboard.press('Escape')
    await p.locator('dialog[open]').waitFor({ state: 'hidden' })
  }
  const nav = async (id) => {
    await p.evaluate((id) => (location.hash = id), id)
    await p.locator('.page-' + id).waitFor()
  }
  if (!process.env.YONDER_CHECK_TOKEN) {
    await p.route('**/api/public/pricing', (route) => route.fulfill({ json: {} }))
  }
  await p.goto(root + 'register.html')
  await check('register')
  await click('服务方案')
  if (process.env.YONDER_CHECK_TOKEN) await p.locator('.tier-price').first().waitFor()
  else await p.getByText('价目与额度暂不可用').waitFor()
  await p.goto(root)
  await p.locator('input[name=username]').waitFor()
  await click('忘记密码？')
  assert.match(await p.locator('body').innerText(), /暂不可用/)
  if (process.env.YONDER_CHECK_TOKEN) {
    const health = await p.request.get(root + 'api/health')
    console.log('health', health.status())
    assert.ok(health.ok())
    await p.evaluate(
      (t) => sessionStorage.setItem('yonder-platform-token', t),
      process.env.YONDER_CHECK_TOKEN,
    )
    await p.route('**/api/**', (route) =>
      route.request().method() === 'GET' ? route.continue() : route.abort(),
    )
    const me = p.waitForResponse((r) => r.url().endsWith('/api/admin/me'))
    await p.goto(root + '?workspace#market')
    const admin = await (await me).json()
    await p.locator('.sidebar').waitFor()
    assert.ok((await p.locator('.breadcrumb span').innerText()) === (admin.organization || '个人工作区'))
    await click('收起侧栏')
    await check('market')
    await click('展开侧栏')
    await click('推荐：顺序排列')
    await click('推荐：观点对比')
    const previews = p.locator('.sample-art')
    assert.equal(await previews.count(), 13)
    for (let i = 0; i < 13; i++) {
      await previews.nth(i).click()
      await p.locator('.live-component').waitFor()
      if (i === 0) {
        await check('preview')
        await p.locator('.canvas-primary').click()
        await p.getByText('重新试用').waitFor()
      }
      if (i === 1) {
        const grip = p.locator('.step-grip')
        const li = p.locator('.live-sequence li')
        const old = await li.first().innerText()
        const dest = await grip.nth(1).boundingBox()
        await grip.first().hover()
        await p.mouse.down()
        await p.mouse.move(dest.x + 8, dest.y + 8, { steps: 6 })
        await p.mouse.up()
        assert.equal(await li.nth(1).innerText(), old)
      }
      await close()
    }
    await click('通知中心')
    await p.locator('dialog h2').getByText('通知', { exact: true }).waitFor()
    await close()
    for (const id of [
      'settings',
      'roadmap',
      'books',
      'topics',
      'people',
      'records',
      'reports',
      'evidence',
      'home',
    ]) {
      await nav(id)
      await check(id)
      if (id === 'topics' && (await p.locator('.study .tools button').count())) {
        await p.locator('.study .tools button').first().click()
        await p.locator('.topic-status button').click()
        await close()
      }
      if (id === 'roadmap') {
        await p.locator('.map-terrain').waitFor()
        const next = p.locator('.map-stop[aria-pressed=true] + .map-stop')
        if (await next.count()) {
          const title = await next.locator('span').textContent()
          await next.locator('i').click()
          assert.equal(await p.locator('.map-story h2').textContent(), title)
          await click('定位')
        }
        await click('向左')
        await click('向右')
        await click('定位')
        const map = await p.locator('.map-view').boundingBox()
        await p.mouse.move(map.x + map.width * 0.7, map.y + 80)
        await p.mouse.down()
        await p.mouse.move(map.x + map.width * 0.15, map.y + 80, { steps: 10 })
        await p.mouse.up()
        await click('定位')
      }
      if (id === 'settings') {
        for (const name of ['个人信息与知情页', '模型与语音', '问题与反馈', '服务方案与用量']) {
          await p.locator('.setting-row').filter({ hasText: name }).click()
          if (name === '模型与语音') await p.locator('dialog .btn:not(:disabled)').last().waitFor()
          await close()
        }
      }
      if (id === 'books') {
        await click('下载模板')
        await p.getByText('Agent 操作指引').waitFor()
        await close()
        await click('新建知识库')
        await p.getByRole('switch').click()
        assert.equal(await p.getByRole('switch').getAttribute('aria-checked'), 'true')
        await close()
      }
      if (id === 'records' || id === 'people') {
        const checks = p.locator('.person-grid input[type=checkbox],.record-select input[type=checkbox]')
        console.log('visible rows', await checks.count())
        if (await checks.count()) {
          assert.equal(await p.locator('.batch input').count(), 0)
          await checks.first().check()
          await p.locator('.batch input').check()
          if (id === 'people') {
            await click('转移归属')
            const tags = p.locator('.recipients button')
            const count = await tags.count()
            await tags.first().click()
            assert.equal(await tags.count(), count - 1)
            await p.locator('dialog input').first().fill(' ')
            assert.ok(await p.locator('dialog button.btn:not(.light)').last().isDisabled())
            await close()
          } else {
            await p.locator('.record-row').first().click()
            await p.locator('.timeline').waitFor()
            await close()
            await click('生成报告')
            await p.locator('.topic-analysis-bar').waitFor()
            await p.waitForTimeout(750)
            await p.goBack()
          }
        }
      }
      if (id === 'people' && (await p.locator('.phase-link').count())) {
        await p.locator('.phase-link').first().click()
        await p.locator('.timeline').waitFor()
        await close()
        await nav('people')
      }
      if (id === 'reports') {
        await p.waitForTimeout(1600)
        const volumes = p.locator('.report-volume')
        console.log('volumes', await volumes.count())
        if (await volumes.count()) {
          await volumes.first().click()
          await p.locator('.report-downloads').first().waitFor()
          await p.goBack()
        }
      }
    }
    const fonts = await p.evaluate(async () => {
      await document.fonts.ready
      return Array.from(document.fonts).some(
        (s) => s.family.includes('Noto Serif SC') && s.status === 'loaded',
      )
    })
    assert.ok(fonts)
    await p.setViewportSize({ width: 390, height: 844 })
    for (const id of ['home', 'people', 'records', 'evidence', 'books', 'market', 'roadmap', 'settings']) {
      await nav(id)
      await check('mobile' + id)
    }
    await p.setViewportSize({ width: 320, height: 710 })
    await nav('home')
    await check('smallHome')
    await nav('people')
    await check('smallPeople')
    await nav('market')
    await check('smallMarket')
    assert.deepEqual(await p.locator('.bottom span').allInnerTexts(), [
      '工作台',
      '受访者',
      '记录',
      '证据',
      '更多',
    ])
    await nav('home')
    await p.locator('.mobile-account').click()
    await p.locator('.page-settings').waitFor()
  }
  assert.deepEqual(errors, [])
  console.log('OK')
} finally {
  await browser.close()
  server.httpServer.close()
}
