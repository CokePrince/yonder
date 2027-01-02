import assert from 'node:assert/strict'
import { preview } from 'vite'
import { mkdir, readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import { inspect, launch } from './browser.mjs'
import { checkField } from './field.mjs'

const out = 'test-results/'
await mkdir(out, { recursive: true })
const server = await preview({ preview: { host: '127.0.0.1', port: 0, open: false } })
const url = 'http://127.0.0.1:' + server.httpServer.address().port
const issues = []
const browser = await launch()
const desk = { width: 1440, height: 900 }
const phone = { width: 390, height: 844 }

async function reportFiles(page) {
  for (const [label, ext, signature] of [
    ['PDF', 'pdf', '%PDF'],
    ['Word', 'docx', 'PK'],
    ['Markdown', 'md', '# '],
  ]) {
    const file = page.waitForEvent('download', { timeout: 15000 })
    await page.locator('.report-downloads').getByRole('button', { name: label, exact: true }).click()
    const downloaded = await file
    assert(downloaded.suggestedFilename().endsWith('.' + ext))
    const data = await readFile(await downloaded.path())
    assert.equal(data.subarray(0, signature.length).toString(), signature)
    if (ext === 'md') assert(data.toString().includes('关联访谈'))
  }
}

async function check(mobile) {
  const p = await browser.newPage({ viewport: mobile ? phone : desk, hasTouch: mobile, isMobile: mobile })
  const { click, show, fit } = inspect(p, issues)
  const dialog = p.locator('dialog')
  const reader = mobile ? dialog : p.locator('.page-document')
  const select = async (field, value) => {
    await field.click()
    await p.locator('[role=option][data-value="' + value + '"]').click()
    await p.getByRole('listbox').waitFor({ state: 'detached' })
  }
  const shot = async (name) => {
    await p.evaluate(() => document.fonts.ready)
    await p.waitForTimeout(450)
    await fit()
    await p.screenshot({ path: out + name + '.png' })
  }
  const nav = async (page) => {
    if (page === 'roadmap') {
      await nav('settings')
      await p.locator('.setting-row').filter({ hasText: '更新展望' }).click()
      await p.locator('.page-roadmap').waitFor()
      await fit()
      return
    }
    if (mobile && !['home', 'records', 'evidence', 'market'].includes(page)) await click('更多')
    if (!mobile && page === 'settings') {
      await p.locator('.profile').click()
      await p.locator('.page-settings').waitFor()
      return
    }
    const n = mobile ? ((await dialog.count()) ? '.more-nav' : '.bottom') : '.side-nav'
    await p.locator(n + ' [href="#' + page + '"]').click()
    await p.locator('.page-' + page).waitFor()
    await fit()
  }
  await p.goto(url)
  await p.locator('.pigments[data-pigment=ready]').waitFor()
  await p.waitForTimeout(920)
  assert.equal(await p.locator('.finding').count(), 4)
  assert.equal(await p.locator('.source-quote').count(), 0)
  assert.equal(await p.getByLabel('按访谈时间回看').getAttribute('max'), '32')
  await shot(mobile ? 'phone' : 'workbench')
  assert.equal(await p.locator('.side-nav [href="#roadmap"],.side-nav [href="#settings"]').count(), 0)
  assert.equal(await p.getByRole('switch', { name: '只看已确认' }).count(), 0)
  const help = p.getByRole('button', { name: '图形说明' })
  if (mobile) await help.tap()
  else await help.hover()
  const tip = p.getByRole('tooltip')
  await tip.waitFor()
  assert.equal(await tip.textContent(), '面积表示场数，连线表示共同提及。边缘越清晰，已确认证据占比越高。')
  if (mobile) await help.tap()
  else await p.mouse.move(0, 0)
  await tip.waitFor({ state: 'hidden' })
  await click('按时间回看')
  await p.waitForTimeout(950)
  await click('暂停回看')
  const range = p.getByLabel('按访谈时间回看')
  assert(Number(await range.inputValue()) < 32)
  await range.press('Home')
  assert.deepEqual(await p.locator('.field-label strong').allTextContents(), ['0', '0', '0', '0'])
  assert.equal(await p.locator('.finding:disabled').count(), 4)
  await range.press('ArrowRight')
  assert.match(await p.locator('.finding:enabled').first().locator(':scope > small').innerText(), /^1 场/)
  await p.locator('.finding:enabled').first().click()
  await dialog.getByText('回看前 1 场', { exact: false }).waitFor()
  assert.equal(new Set(await dialog.locator('.citation b').allTextContents()).size, 1)
  await click('关闭')
  await click('回到全部访谈')
  await click('查看时间把握的来源')
  const intersect = dialog.getByRole('combobox', { name: '筛选共同提及的访谈' })
  await select(intersect, '个人时间')
  assert((await dialog.locator('.citation').count()) > 0)
  await dialog.locator('.facets button').filter({ hasText: '预留时间' }).click()
  assert.equal(await p.locator('.citation').count(), 5)
  await click('全部来源')
  await click('下一页')
  await dialog.locator('input').first().fill('林知夏')
  await dialog.locator('.citation').filter({ hasText: '地铁上虽然' }).click()
  await p.locator('.timeline .notice').filter({ hasText: '地铁上虽然' }).waitFor()
  await click('← 返回引用来源')
  await dialog.locator('input').first().fill('')
  await click('对照整组证据')
  await p.locator('.evidence-pane h2').filter({ hasText: '时间把握' }).waitFor()
  assert.equal(await p.locator('.summary-group').count(), 2)
  await shot(mobile ? 'by-idea-phone' : 'by-idea')
  await p.locator('.summary-row').filter({ hasText: '预留时间' }).click()
  await p.locator('.statement button').first().click()
  await p.locator('.case-branch:focus .case-focus[data-selected]').waitFor()
  assert.equal(await p.locator('.case-branch').count(), 4)
  await show('共 18 场')
  if (mobile) await click('返回证据列表')
  await show('9 组证据')
  await show('79 条证据')
  await nav('home')
  if (!mobile) {
    await p.locator('.finding').first().hover()
    await shot('focus')
    await p.mouse.move(1, 1)
    for (let i = 0; i < 3; i++) await click('下一个主题')
    await show('公共阅读空间观察')
    await click('下一个主题')
    await p.locator('.metrics button').first().click()
    await p.locator('.roster').waitFor()
    assert.equal(await p.getByLabel('筛选访谈状态').getAttribute('value'), '已完成')
    await p.locator('.roster input').first().check()
    await click('转移归属')
    await select(dialog.getByRole('combobox'), '顾远')
    await click('发起转移')
    await click('通知中心')
    await click('撤回转移')
    await show('已撤回')
    await click('关闭')
    const csv = p.waitForEvent('download')
    await click('导出名单')
    assert.match((await csv).suggestedFilename(), /\.csv$/)
    await p.keyboard.press('Control+k')
    await dialog.locator('input').fill('林知夏')
    await dialog.locator('.results button').first().click()
    await p.locator('.roster').getByText('林知夏').waitFor()
    await nav('home')
    await p.locator('.record-row').first().click()
    await click('组件与工具')
    await show('component.action')
    await click('关闭')
  }
  await click('主题设置')
  const book = dialog.getByRole('combobox')
  await book.focus()
  await p.keyboard.press('Enter')
  await p.getByRole('listbox').waitFor()
  await shot(mobile ? 'choice-phone' : 'choice')
  await p.keyboard.press('Escape')
  await dialog.waitFor()
  await p.keyboard.press('ArrowDown')
  await p.keyboard.press('Enter')
  assert.equal(await book.getAttribute('value'), 'lab')
  await click('取消')
  await click('邀请受访者')
  await dialog.locator('summary').first().click()
  await shot(mobile ? 'permissions-phone' : 'permissions')
  assert(await dialog.evaluate((d) => d.scrollHeight === d.clientHeight))
  await click('取消')
  await p.locator('.finding').first().click()
  await dialog.locator('.citation-label').first().click()
  await p.locator('.origin-marker').filter({ hasText: '#2' }).waitFor()
  await p.locator('.evidence-pane h2').filter({ hasText: '时间把握' }).waitFor()
  if (mobile) await click('返回证据列表')
  await show('9 组证据')
  await show('79 条证据')
  await shot(mobile ? 'queue-phone' : 'evidence')
  await p.locator('.case-row').first().click()
  await show('模糊')
  assert.equal(await p.locator('.case-branch').count(), 4)
  await p.locator('.idea-filter button').filter({ hasText: '出门之前' }).click()
  await show('共 10 场')
  await click('下一页')
  assert(!(await p.locator('.case-branch').first().innerText()).includes('周亦然'))
  await p.locator('.idea-filter button').first().click()
  await click('带上前后文')
  assert.equal(await p.locator('.nearby').count(), 2 * (await p.locator('.utterance').count()))
  await click('收起上下文')
  await click('按内容汇总')
  await p.locator('.summary-group').first().waitFor()
  await shot(mobile ? 'summary-phone' : 'summary')
  await click('逐场查看')
  if (mobile) await shot('evidence-phone')
  assert.equal(await p.getByRole('button', { name: '只看原话' }).count(), 0)
  assert(!(await p.locator('.page-evidence').innerText()).includes('比起车厢是否拥挤'))
  await p.locator('.utterance').first().click()
  await p.locator('.timeline .notice').waitFor()
  await click('关闭')
  await click('记下追问')
  await dialog.locator('textarea').fill('平常会给换乘留出多长时间？')
  await click('保存草稿')
  await show('平常会给换乘留出多长时间？')
  await p.reload()
  await click('待追问 · 1')
  await shot(mobile ? 'follow-up-phone' : 'follow-up')
  await show('6 条证据')
  await p.locator('.case-row').first().click()
  await click('编辑草稿')
  await dialog.locator('textarea').fill('通常会预留多少时间？')
  await click('保存草稿')
  if (mobile) await click('返回待追问')
  const questionSearch = p.getByPlaceholder('搜索姓名或追问')
  await questionSearch.fill('其他问题')
  assert.equal(await p.locator('.case-row').count(), 0)
  await questionSearch.fill('预留')
  assert.equal(await p.locator('.case-row').count(), 1)
  await questionSearch.fill('')
  await p.locator('.case-row').first().click()
  await click('编辑草稿')
  await click('删除草稿')
  await p
    .getByText(/暂无待追问/)
    .first()
    .waitFor()
  await click('全部证据')
  await select(p.getByLabel('证据状态'), '模糊')
  await show('59 条证据')
  await click('生成报告')
  await show('原话汇总 · 32 场')
  await reader
    .locator('.report article')
    .filter({ hasText: '我会戴上耳机' })
    .locator('button')
    .first()
    .click()
  await p.locator('.timeline .notice').filter({ hasText: '我会戴上耳机' }).waitFor()
  await click('← 返回访谈报告')
  await click(mobile ? '关闭' : '返回证据管理')
  await select(p.getByLabel('证据层级'), 'L2')
  await show('1 条证据')
  await p.locator('.case-row').first().click()
  await p.locator('.quote-status').filter({ hasText: 'L2 假设' }).waitFor()
  if (mobile) await click('返回证据列表')
  await select(p.getByLabel('筛选证据主题'), '')
  assert((await p.locator('.case-row').count()) > 3)
  await click('生成报告')
  await click('城市通勤体验研究')
  await show('原话汇总 · 32 场')
  await click(mobile ? '关闭' : '返回证据管理')
  await nav('market')
  await shot(mobile ? 'market-phone' : 'components')
  await click('向后移动观点对比')
  assert.match(await p.locator('.enabled-component').first().innerText(), /顺序排列/)
  await click('向前移动观点对比')
  await click('对比三种问法')
  await click('时间稳定的地铁')
  await click('确认回答')
  await click('排出先后')
  await click('下移通勤时间')
  await click('确认回答')
  await p.locator('.compare-answers').filter({ hasText: '舒适程度 → 通勤时间' }).waitFor()
  await click('归入两组')
  await fit()
  await click('切换访谈主题')
  await p.locator('.pop-list').getByText('涡旋振荡器使用体验').click()
  await click('预览顺序排列')
  await show('还记得刚才的操作顺序吗？')
  await dialog.locator('.move').filter({ hasText: '放置样品' }).waitFor()
  await click('关闭')
  await click('切换访谈主题')
  await p.locator('.pop-list').getByText('城市通勤体验研究').click()
  await nav('records')
  await p.locator('.record-select input').first().check()
  await click('生成报告')
  await show('原话汇总 · 1 场')
  await reader.locator('.sources button').first().click()
  await click('← 返回访谈报告')
  await click(mobile ? '关闭' : '返回访谈记录')
  await nav('reports')
  await p.reload()
  await shot(mobile ? 'shelf-phone' : 'shelf')
  const shelf = p.locator('.report-volume')
  assert(
    await shelf.evaluateAll((buttons) =>
      buttons.every(
        (b) =>
          b.querySelectorAll('canvas').length === 1 &&
          b.querySelector('.volume-art').getBoundingClientRect().top >=
            b.querySelector('.volume-count').getBoundingClientRect().bottom - 1,
      ),
    ),
  )
  const reportSearch = p.getByPlaceholder('搜索报告或主题')
  await reportSearch.fill('林知夏的访谈原话')
  assert.equal(await shelf.count(), 1)
  await shelf.first().click()
  await show('关联记录 · 1 场')
  if (!mobile) await reportFiles(p)
  const linked = reader.locator(mobile ? '.reader-sources button' : '.report-people button')
  if (!mobile) assert.equal(await p.locator('dialog[open]').count(), 0)
  assert.equal(await linked.count(), 1)
  await linked.filter({ hasText: '林知夏' }).click()
  await click('← 返回访谈报告')
  if (mobile) await click('报告正文')
  await show('原话汇总 · 1 场')
  if (mobile) await click('关闭')
  else await p.goBack()
  await reportSearch.waitFor()
  assert.equal(await reportSearch.inputValue(), '林知夏的访谈原话')
  await reportSearch.fill('')
  await select(p.getByLabel('筛选报告主题'), 'vortex')
  assert.equal(await p.locator('.report-shelf').count(), 1)
  await shelf.first().click()
  await fit()
  await click(mobile ? '关闭' : '返回书架')
  await nav('topics')
  await click('新建主题')
  const title = '可用性试访'
  await dialog.getByLabel('主题名称').fill(title)
  await select(dialog.getByLabel('关联知识库'), 'travel')
  await click('创建主题')
  await show(title)
  await nav('market')
  await click('收藏观点对比')
  await select(p.getByLabel('按启用或收藏筛选'), '我的收藏')
  assert.equal(await p.locator('.sample').count(), 1)
  await click('预览观点对比')
  await fit()
  await click('时间稳定的地铁')
  await click('确认回答')
  await show('已确认')
  await click('编辑引导语')
  await dialog.getByLabel('引导语').fill('你的偏好是什么？')
  await dialog.getByLabel(/候选条目/).fill('相同\n相同')
  assert(await dialog.getByRole('button', { name: '在主题中启用' }).isDisabled())
  await dialog.getByLabel(/候选条目/).fill('地铁直达\n骑车换乘')
  await fit()
  await click('在主题中启用')
  await select(p.getByLabel('按启用或收藏筛选'), '全部组件')
  await click('启用顺序排列')
  await click('预览顺序排列')
  await click('下移通勤时间')
  await click('确认回答')
  await show('舒适程度 → 通勤时间 → 出行成本 → 换乘次数')
  await click('关闭')
  await select(p.getByLabel('按启用或收藏筛选'), '已启用')
  await click('向前移动顺序排列')
  assert.equal(
    await p.locator('.enabled-component button').first().getAttribute('aria-label'),
    '配置顺序排列',
  )
  assert.equal(await p.locator('.sample-art').first().getAttribute('aria-label'), '预览顺序排列')
  await select(p.getByLabel('按启用或收藏筛选'), '全部组件')
  if (!mobile) {
    for (const item of [
      '自由归类',
      '位置指认',
      '话题回顾',
      '语义核对',
      '经历编辑',
      '片段回放',
      '话题补充',
      '部位标注',
      '方向标注',
      '机型确认',
      '结束概览',
    ]) {
      await click('预览' + item)
      await fit()
      if (item === '位置指认') {
        const box = await p.locator('.drawing').boundingBox()
        await p.mouse.move(box.x + 60, box.y + 30)
        await p.mouse.down()
        await p.mouse.move(box.x + 180, box.y + 80, { steps: 8 })
        await p.mouse.up()
        await click('确认回答')
        await show('已标注 1 条轨迹')
        await click('返回修改')
        await click('撤销')
        assert(await dialog.getByRole('button', { name: '确认回答' }).isDisabled())
      } else if (item === '自由归类') {
        await select(dialog.locator('.group-row .choice').first(), '0')
        await dialog.getByLabel('分组名称 1').fill('自定义类别')
        await click('确认回答')
        await p.locator('.trial-result').filter({ hasText: '自定义类别' }).waitFor()
      } else {
        await click('跳过')
        await show('已跳过')
      }
      await p.keyboard.press('Escape')
      await dialog.waitFor({ state: 'detached' })
    }
  }
  await p.reload()
  await select(p.getByLabel('按启用或收藏筛选'), '已启用')
  assert.equal(await p.locator('.sample-art').first().getAttribute('aria-label'), '预览顺序排列')
  await click('停用顺序排列')
  await nav('home')
  await click('邀请受访者')
  await dialog.getByLabel(/生成编号数量/).fill('3')
  await click('生成邀请链接')
  await show('已生成 3 个邀请链接')
  await click('模拟访谈')
  await click('开始模拟')
  await p.locator('textarea').fill('一次测试回答')
  await click('继续')
  await show('你的偏好是什么？')
  await click('骑车换乘')
  await click('确认回答')
  await show('一次测试回答')
  await show('骑车换乘')
  await click('组件与工具')
  await show('component.action')
  const raw = p.waitForEvent('download')
  await click('导出')
  assert.match((await raw).suggestedFilename(), /\.json$/)
  await click('关闭')
  await nav('home')
  assert.deepEqual(await p.locator('.metrics strong').allTextContents(), ['1', '0', '2'])
  await nav('roadmap')
  await shot(mobile ? 'roadmap-phone' : 'roadmap')
  await p.locator('.map-terrain').waitFor()
  await click('在地图查看自定义组件模板')
  await show('2027.02.05')
  await p.locator('.map-stop:has(+ .map-stop[aria-pressed=true]) i').click()
  await show('2027.01.12')
  await click('点赞多语言实时字幕')
  assert.equal(await p.locator('.request-row').nth(3).getAttribute('data-feature'), 'f5')
  await click('提交建议')
  await p.getByLabel('功能名称').fill('新增主题归档')
  await p.getByLabel('使用场景').fill('收起结束的研究，方便查找正在进行的主题。')
  await dialog.getByRole('button', { name: '提交建议' }).click()
  await p.locator('.request-row').filter({ hasText: '新增主题归档' }).waitFor()
  await p.reload()
  await click('取消点赞多语言实时字幕')
  await nav('books')
  await click('新建知识库')
  await dialog.getByLabel('名称').fill('测试知识库')
  await dialog.getByLabel('访谈指引').fill('记录一段经历')
  await click('保存知识库')
  await show('测试知识库')
  await nav('settings')
  await p.locator('.setting-row').first().click()
  await fit()
  await click('关闭')
  if (!mobile) {
    for (const [width, height] of [
      [1366, 614],
      [1280, 634],
      [912, 790],
      [768, 1024],
      [360, 760],
      [320, 568],
      [720, 720],
    ]) {
      await p.setViewportSize({ width, height })
      for (const name of [
        'home',
        'topics',
        'market',
        'people',
        'records',
        'evidence',
        'roadmap',
        'settings',
        'books',
      ]) {
        await p.evaluate((name) => (location.hash = name), name)
        await p.locator('.page-' + name).waitFor()
        await fit()
      }
    }
  }
  await p.close()
  console.log(mobile ? 'Phone flow passed' : 'Desktop flow + layout matrix passed')
}
try {
  await checkField(browser, url, issues, out)
  await check(false)
  await check(true)
  const alt = await browser.newPage({ reducedMotion: 'reduce', viewport: phone })
  const { click } = inspect(alt, issues)
  await alt.addInitScript(() => {
    Object.defineProperty(navigator, 'hardwareConcurrency', { value: 2 })
    window.Worker = class {
      constructor() {
        throw Error('No workers available')
      }
    }
  })
  await alt.goto(url)
  await alt.locator('.field-label').first().waitFor()
  await click('查看时间把握的来源')
  assert.equal(await alt.locator('dialog .citation').count(), 5)
  await click('关闭')
  await alt.locator('.pigments[data-pigment=ready]').waitFor()
  assert.ok(await alt.locator('.bleed canvas').first().evaluate((canvas) => {
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data
    return getComputedStyle(canvas.parentElement).filter === 'none' &&
      pixels.some((a, i) => i % 4 === 3 && a > 20 && a < 200)
  }))
  await alt.locator('.bottom [href="#evidence"]').click()
  await alt.locator('.case-row').first().click()
  await click('按内容汇总')
  const key = alt.locator('.summary-row').first()
  await key.press('Enter')
  assert.equal(await key.getAttribute('aria-expanded'), 'false')
  await key.press('Enter')
  await alt.locator('.statement button').first().press('Enter')
  await alt.locator('.case-branch:focus').waitFor()
  assert.equal(
    await alt.evaluate(() => document.getAnimations().filter((a) => a.playState === 'running').length),
    0,
  )
  await alt.locator('.bottom [href="#home"]').click()
  await click('下一个主题')
  await alt.locator('h1').filter({ hasText: '涡旋振荡器' }).waitFor()
  await alt.close()
  const offline = await browser.newPage({ offline: true, viewport: desk })
  const offlineUI = inspect(offline, issues)
  await offline.goto(pathToFileURL('dist/Yonder.html').href)
  await offline.locator('.pigments[data-pigment=ready]').waitFor()
  await offline.locator('.side-nav [href="#market"]').click()
  await offlineUI.click('预览观点对比')
  await offlineUI.click('时间稳定的地铁')
  await offlineUI.click('确认回答')
  await offlineUI.show('已确认')
  await offlineUI.click('关闭')
  await offline.locator('.side-nav [href="#reports"]').click()
  await offline.locator('.report-volume').first().click()
  await reportFiles(offline)
  await offlineUI.click('返回书架')
  await offline.locator('.profile').click()
  await offline.locator('.setting-row').filter({ hasText: '更新展望' }).click()
  await offline.locator('.map-terrain').waitFor()
  await offline.close()
  const frame = await browser.newPage({ viewport: desk })
  await frame.goto(url + '/phone.html')
  const app = frame.frameLocator('iframe')
  await app.locator('.bottom [href="#market"]').click()
  await app.locator('.gallery').waitFor()
  await frame.close()
  assert.deepEqual(issues, [])
  console.log(
    'Offline file, phone preview, reduced motion, keyboard and worker fallback passed. No page errors.',
  )
} finally {
  await browser.close()
  await new Promise((resolve) => server.httpServer.close(resolve))
}
